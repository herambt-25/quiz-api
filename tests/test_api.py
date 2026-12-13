import os
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from quiz_api.catalog import OPTIONS_BY_QUESTION, load_answer_key
from quiz_api.main import create_app

QUIZ_URL = "/quizzes/api-reasoning"
ATTEMPTS_URL = f"{QUIZ_URL}/attempts"


class QuizAPITest(unittest.TestCase):
    def setUp(self) -> None:
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.db_path = Path(temp) / "quiz.sqlite3"
        self.enterContext(patch.dict(os.environ))
        os.environ.pop("QUIZ_ANSWER_KEY", None)
        self.client = self.enterContext(TestClient(create_app(self.db_path)))
        self.key = load_answer_key(None)

    def answers(self, *, correct: bool = True) -> list[dict[str, str]]:
        return [
            {
                "question_id": question_id,
                "option_id": self.key[question_id] if correct else next(
                    item for item in sorted(options) if item != self.key[question_id]
                ),
            }
            for question_id, options in OPTIONS_BY_QUESTION.items()
        ]

    def submission(self, *, correct: bool = True) -> dict:
        return {"attempt_id": str(uuid4()), "answers": self.answers(correct=correct)}

    def assert_error(self, response, status: int, code: str) -> None:
        self.assertEqual(response.status_code, status)
        self.assertEqual(set(response.json()), {"error"})
        self.assertEqual(set(response.json()["error"]), {"code", "message"})
        self.assertEqual(response.json()["error"]["code"], code)

    def test_public_quiz_contains_only_question_and_option_fields(self) -> None:
        response = self.client.get(QUIZ_URL)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.json()), {"id", "title", "questions"})
        self.assertEqual(len(response.json()["questions"]), 4)
        for question in response.json()["questions"]:
            self.assertEqual(set(question), {"id", "prompt", "options"})
            self.assertEqual(len(question["options"]), 4)
            for option in question["options"]:
                self.assertEqual(set(option), {"id", "text"})

    def test_create_attempt_returns_aggregate_score_only(self) -> None:
        body = self.submission()
        body["answers"][0] = self.answers(correct=False)[0]
        response = self.client.post(ATTEMPTS_URL, json=body)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json(), {
            "quiz_id": "api-reasoning",
            "attempt_id": body["attempt_id"],
            "score": 3,
            "total_questions": 4,
        })

    def test_score_boundaries(self) -> None:
        for correct, score in [(False, 0), (True, 4)]:
            with self.subTest(score=score):
                response = self.client.post(ATTEMPTS_URL, json=self.submission(correct=correct))
                self.assertEqual(response.status_code, 201)
                self.assertEqual(response.json()["score"], score)

    def test_bad_payload_uses_controlled_errors_and_does_not_echo_values(self) -> None:
        for body in [
            {},
            {"attempt_id": "do-not-echo", "answers": self.answers()},
            {**self.submission(), "answers": []},
            {**self.submission(), "score": 4},
        ]:
            with self.subTest(body=body):
                response = self.client.post(ATTEMPTS_URL, json=body)
                self.assert_error(response, 422, "invalid_request")
                self.assertNotIn("do-not-echo", response.text)
        malformed = self.client.post(
            ATTEMPTS_URL, content="{", headers={"Content-Type": "application/json"}
        )
        self.assert_error(malformed, 422, "invalid_request")

    def test_answer_rules_and_no_row_on_failure(self) -> None:
        body = self.submission()
        first, second, third, fourth = body["answers"]
        for answers, code in [
            ([first, first, third, fourth], "duplicate_question"),
            ([first, second, third], "incomplete_answers"),
            ([{**first, "question_id": "q99"}, second, third, fourth], "unknown_question"),
            ([{**first, "option_id": "z"}, second, third, fourth], "invalid_option"),
        ]:
            with self.subTest(code=code):
                response = self.client.post(ATTEMPTS_URL, json={**body, "answers": answers})
                self.assert_error(response, 422, code)
        with closing(sqlite3.connect(self.db_path)) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM attempts").fetchone(), (0,))
        self.assertEqual(self.client.post(ATTEMPTS_URL, json=body).status_code, 201)

    def test_unknown_quiz_and_wrong_method(self) -> None:
        self.assert_error(self.client.get("/quizzes/missing"), 404, "quiz_not_found")
        self.assert_error(
            self.client.post("/quizzes/missing/attempts", json=self.submission()),
            404,
            "quiz_not_found",
        )
        wrong_method = self.client.delete(QUIZ_URL)
        self.assert_error(wrong_method, 405, "method_not_allowed")
        self.assertIn("GET", wrong_method.headers["allow"])

    def test_identical_retry_survives_restart_and_answer_reordering(self) -> None:
        body = self.submission()
        created = self.client.post(ATTEMPTS_URL, json=body)
        replay = {**body, "answers": list(reversed(body["answers"]))}
        with TestClient(create_app(self.db_path)) as restarted:
            response = restarted.post(ATTEMPTS_URL, json=replay)
        self.assertEqual(created.status_code, 201)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(created.json(), response.json())
        with closing(sqlite3.connect(self.db_path)) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM attempts").fetchone(), (1,))

    def test_changed_answers_conflict_without_altering_the_result(self) -> None:
        body = self.submission()
        created = self.client.post(ATTEMPTS_URL, json=body)
        changed = {**body, "answers": self.answers(correct=False)}
        self.assert_error(self.client.post(ATTEMPTS_URL, json=changed), 409, "attempt_conflict")
        self.assertEqual(self.client.post(ATTEMPTS_URL, json=body).json(), created.json())

    def test_concurrent_retries_create_exactly_one_attempt(self) -> None:
        body = self.submission()
        with ThreadPoolExecutor(max_workers=6) as pool:
            responses = list(pool.map(
                lambda _: self.client.post(ATTEMPTS_URL, json=body), range(6)
            ))
        self.assertEqual(sorted(response.status_code for response in responses), [200] * 5 + [201])
        self.assertTrue(all(response.json() == responses[0].json() for response in responses))

    def test_environment_key_is_used_for_scoring(self) -> None:
        import json

        selected = self.answers(correct=False)
        alternate = {answer["question_id"]: answer["option_id"] for answer in selected}
        os.environ["QUIZ_ANSWER_KEY"] = json.dumps(alternate)
        with TestClient(create_app(self.db_path)) as client:
            response = client.post(ATTEMPTS_URL, json={
                "attempt_id": str(uuid4()), "answers": selected,
            })
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["score"], 4)

    def test_invalid_environment_key_fails_startup_without_echoing_value(self) -> None:
        os.environ["QUIZ_ANSWER_KEY"] = "key-value-should-not-appear"
        with self.assertRaises(ValueError) as raised:
            with TestClient(create_app(self.db_path)):
                pass
        self.assertIn("QUIZ_ANSWER_KEY", str(raised.exception))
        self.assertNotIn(os.environ["QUIZ_ANSWER_KEY"], str(raised.exception))


if __name__ == "__main__":
    unittest.main()
