import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

from .schemas import Result


class AttemptConflict(Exception):
    """The attempt ID already belongs to a different answer set."""


class StorageError(Exception):
    """The database could not complete the operation."""


class AttemptStore:
    def __init__(self, path: Path, database_url: str | None = None) -> None:
        self.path = path
        self.database_url = database_url
        self._parameter = "%s" if database_url else "?"

    @contextmanager
    def _connect(self):
        if self.database_url:
            import psycopg

            try:
                with psycopg.connect(
                    self.database_url, connect_timeout=8, prepare_threshold=None
                ) as connection:
                    yield connection
            except psycopg.Error:
                raise StorageError("PostgreSQL operation failed.") from None
            return

        try:
            with closing(sqlite3.connect(self.path)) as connection, connection:
                yield connection
        except sqlite3.Error:
            raise StorageError("SQLite operation failed.") from None

    def initialize(self) -> None:
        if not self.database_url:
            self.path.parent.mkdir(parents=True, exist_ok=True)

        with self._connect() as connection:
            if self.database_url:
                # Several function instances can start against the same database.
                connection.execute("SELECT pg_advisory_xact_lock(25025)")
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
        markers = ", ".join((self._parameter,) * 5)
        with self._connect() as connection:
            insert = connection.execute(
                f"""
                INSERT INTO attempts
                    (quiz_id, attempt_id, answer_fingerprint, score, total_questions)
                VALUES ({markers})
                ON CONFLICT (quiz_id, attempt_id) DO NOTHING
                """,
                (*identity, fingerprint, result.score, result.total_questions),
            )
            stored_fingerprint, score, total = connection.execute(
                f"""
                SELECT answer_fingerprint, score, total_questions
                FROM attempts WHERE quiz_id = {self._parameter} AND attempt_id = {self._parameter}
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
