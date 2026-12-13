import sqlite3
from contextlib import closing
from pathlib import Path

from .schemas import Result


class AttemptConflict(Exception):
    """The attempt ID already belongs to a different answer set."""


class AttemptStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def initialize(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS attempts (
                    quiz_id TEXT NOT NULL,
                    attempt_id TEXT NOT NULL,
                    answer_fingerprint TEXT NOT NULL,
                    score INTEGER NOT NULL CHECK (score >= 0),
                    total_questions INTEGER NOT NULL CHECK (total_questions > 0),
                    CHECK (score <= total_questions),
                    PRIMARY KEY (quiz_id, attempt_id)
                )
                """
            )

    def save(self, result: Result, fingerprint: str) -> tuple[Result, bool]:
        identity = (result.quiz_id, str(result.attempt_id))
        with closing(sqlite3.connect(self.path)) as connection, connection:
            insert = connection.execute(
                """
                INSERT INTO attempts
                    (quiz_id, attempt_id, answer_fingerprint, score, total_questions)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT (quiz_id, attempt_id) DO NOTHING
                """,
                (*identity, fingerprint, result.score, result.total_questions),
            )
            stored_fingerprint, score, total = connection.execute(
                """
                SELECT answer_fingerprint, score, total_questions
                FROM attempts WHERE quiz_id = ? AND attempt_id = ?
                """,
                identity,
            ).fetchone()
            if stored_fingerprint != fingerprint:
                raise AttemptConflict
            return (
                Result(
                    quiz_id=result.quiz_id,
                    attempt_id=result.attempt_id,
                    score=score,
                    total_questions=total,
                ),
                insert.rowcount == 1,
            )
