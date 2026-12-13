# Quiz API

Backend Development assessment BE-025. A standalone FastAPI prototype for a
four-question fictional quiz. SQLite stores aggregate scores for reliable
retries. The API returns question prompts, options, and aggregate results.

## Run locally

Python 3.10 or newer is required. From the directory that contains this README:

```sh
python -m venv .venv
```

Activate with `source .venv/bin/activate` on macOS or Linux, or `.\.venv\Scripts\Activate.ps1`
in Windows PowerShell. Then run:

```sh
python -m pip install -r requirements.txt
python -m uvicorn quiz_api.main:app
```

Open the interactive API reference at <http://127.0.0.1:8000/docs>.
The machine running the server can use these examples. On Windows PowerShell,
use `curl.exe` in place of `curl`.

```sh
curl -i http://127.0.0.1:8000/quizzes/api-reasoning
curl -i -H "Content-Type: application/json" --data-binary @examples/attempt.json http://127.0.0.1:8000/quizzes/api-reasoning/attempts
```

With the bundled quiz and a fresh database, the submission returns HTTP
`201 Created` and this JSON:

```json
{
  "quiz_id": "api-reasoning",
  "attempt_id": "e3677c08-04af-4909-aa56-9aecc6c14625",
  "score": 2,
  "total_questions": 4
}
```

Run the same POST again for `200 OK` and the same result. Reordering the
answers also replays that result. Change any selection and keep the same ID
to see `409 attempt_conflict`. Use a new UUIDv4 to start another attempt.
Generate one with `python -c "from uuid import uuid4; print(uuid4())"`.

## API contract

| Method and path | Request | Response |
|---|---|---|
| `GET /quizzes/{quiz_id}` | Use `api-reasoning` as the quiz ID | `200` with the quiz ID, title, questions, and available options |
| `POST /quizzes/{quiz_id}/attempts` | UUIDv4 `attempt_id` and an `answers` array containing `question_id` and `option_id` per answer | `201` for a new attempt or `200` for a replay. Both return the aggregate score and number of questions |

Each submission must include exactly one valid option for every question.
The server awards one point for each correct selection and zero for each
incorrect selection. Public responses omit the answer key and per-question
marks. A rejected submission does not reserve the attempt ID.

All expected errors use the same envelope, for example:

```json
{
  "error": {
    "code": "duplicate_question",
    "message": "Submit only one answer per question."
  }
}
```

| HTTP | Error code | Trigger |
|---|---|---|
| 404 | `quiz_not_found` | The quiz ID is unknown |
| 409 | `attempt_conflict` | A previously used attempt ID is paired with different valid answers |
| 422 | `invalid_request` | Invalid JSON, UUID, field type, answer count, or extra field |
| 422 | `unknown_question`, `invalid_option` | A question or option ID fails catalog validation |
| 422 | `duplicate_question`, `incomplete_answers` | The request fails the one-answer-per-question rule |
| 503 | `storage_error` | SQLite cannot complete the operation |

## Implementation

- `quiz_api/catalog.py` defines the demo quiz and loads the server-side key.
- `quiz_api/schemas.py` defines request, result, public quiz, and error models.
- `quiz_api/main.py` validates submissions and calculates the score.
- `quiz_api/storage.py` stores attempt results in SQLite. The primary key is
  the combination of quiz ID and attempt ID. A single transaction handles
  concurrent retries. It compares a fingerprint of the sorted selections and
  returns the previously stored score on a match.

| Environment variable | Purpose |
|---|---|
| `QUIZ_DB_PATH` | SQLite file path. Defaults to `data/quiz.sqlite3` |
| `QUIZ_ANSWER_KEY` | Optional server-only JSON object keyed by question ID. Each value must be an option ID for its question. Omitting the variable enables the fictional demo quiz's derived key |

Provide a private key through the process environment. The repository contains
no deployed key or credentials. SQLite data and environment files are ignored.
Submitted selections are stored as a fingerprint. The SQLite file persists the
original aggregate result even if the process restarts. If the quiz or key
changes, use a fresh database or a new quiz ID for a new version of the quiz.

The prototype uses a fixed public quiz and permits new attempts with new IDs.
Account identity and attempt limits would be needed for a high-stakes quiz.

## Test

```sh
python -m pip install -r requirements-dev.txt
python -m unittest discover -v
```

The 11 tests cover public response fields, valid scoring, score boundaries,
malformed input, incomplete and duplicate answers, invalid IDs, unknown quizzes,
persistent and concurrent replays, changed answers, and environment-key handling.
