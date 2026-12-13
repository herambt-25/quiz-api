import hashlib
import json
import logging
import os
from contextlib import asynccontextmanager
from http import HTTPStatus
from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.docs import get_swagger_ui_html, get_swagger_ui_oauth2_redirect_html
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from .catalog import OPTIONS_BY_QUESTION, QUIZ, load_answer_key
from .schemas import ErrorDetail, ErrorResponse, Quiz, Result, Submission
from .storage import AttemptConflict, AttemptStore, StorageError

logger = logging.getLogger(__name__)
DOCS_THEME = Path(__file__).with_name("docs.css")


class APIError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code


def error_body(code: str, message: str) -> dict:
    return ErrorResponse(error=ErrorDetail(code=code, message=message)).model_dump()


def require_quiz(quiz_id: str) -> Quiz:
    if quiz_id != QUIZ.id:
        raise APIError(404, "quiz_not_found", "The requested quiz does not exist.")
    return QUIZ


def validate_answers(submission: Submission) -> dict[str, str]:
    selected: dict[str, str] = {}
    for answer in submission.answers:
        allowed = OPTIONS_BY_QUESTION.get(answer.question_id)
        if allowed is None:
            raise APIError(422, "unknown_question", "Each question ID must belong to the quiz.")
        if answer.question_id in selected:
            raise APIError(422, "duplicate_question", "Submit only one answer per question.")
        if answer.option_id not in allowed:
            raise APIError(422, "invalid_option", "Each option ID must belong to its question.")
        selected[answer.question_id] = answer.option_id

    if selected.keys() != OPTIONS_BY_QUESTION.keys():
        raise APIError(422, "incomplete_answers", "Submit an answer for every question.")
    return selected


def create_app(database_path: Path | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(application: FastAPI):
        path = database_path or Path(os.environ.get("QUIZ_DB_PATH", "data/quiz.sqlite3"))
        database_url = os.environ.get("DATABASE_URL") if database_path is None else None
        if database_path is None and os.environ.get("VERCEL_ENV") in {"production", "preview"}:
            if not database_url:
                raise RuntimeError("Connect a PostgreSQL database and set DATABASE_URL on Vercel.")

        application.state.answer_key = load_answer_key(os.environ.get("QUIZ_ANSWER_KEY"))
        store = AttemptStore(path, database_url)
        await run_in_threadpool(store.initialize)
        application.state.attempts = store
        yield

    app = FastAPI(
        title="Quiz API",
        description="Retrieve a quiz and submit one answer per question for aggregate scoring.",
        version="1.0.0",
        lifespan=lifespan,
        docs_url=None,
    )

    @app.get("/", include_in_schema=False)
    async def home(request: Request) -> RedirectResponse:
        return RedirectResponse(request.url_for("docs").path)

    @app.get("/docs", include_in_schema=False)
    async def docs(request: Request) -> HTMLResponse:
        return get_swagger_ui_html(
            openapi_url=request.url_for("openapi").path,
            title=f"{app.title} - Swagger UI",
            swagger_css_url=request.url_for("docs_theme").path,
            oauth2_redirect_url=request.url_for("docs_oauth2_redirect").path,
        )

    @app.get("/docs/theme.css", include_in_schema=False)
    async def docs_theme() -> FileResponse:
        return FileResponse(DOCS_THEME, media_type="text/css")

    @app.get("/docs/oauth2-redirect", include_in_schema=False)
    async def docs_oauth2_redirect() -> HTMLResponse:
        return get_swagger_ui_oauth2_redirect_html()

    @app.exception_handler(APIError)
    async def api_error(request: Request, error: APIError) -> JSONResponse:
        return JSONResponse(error_body(error.code, str(error)), status_code=error.status)

    @app.exception_handler(RequestValidationError)
    async def request_error(request: Request, error: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            error_body(
                "invalid_request",
                "Send a UUIDv4 attempt_id and a non-empty list of question_id and option_id pairs.",
            ),
            status_code=422,
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, error: StarletteHTTPException) -> JSONResponse:
        phrase = HTTPStatus(error.status_code).phrase
        code = phrase.lower().replace(" ", "_")
        return JSONResponse(
            error_body(code, phrase), status_code=error.status_code, headers=error.headers
        )

    @app.exception_handler(StorageError)
    async def database_error(request: Request, error: StorageError) -> JSONResponse:
        logger.error("%s", error)
        return JSONResponse(
            error_body("storage_error", "The result could not be stored. Retry with the same attempt ID."),
            status_code=503,
        )

    @app.get(
        "/quizzes/{quiz_id}",
        response_model=Quiz,
        responses={404: {"model": ErrorResponse, "description": "Unknown quiz"}},
    )
    def get_quiz(quiz_id: str) -> Quiz:
        return require_quiz(quiz_id)

    @app.post(
        "/quizzes/{quiz_id}/attempts",
        response_model=Result,
        status_code=201,
        responses={
            200: {"model": Result, "description": "Previously scored identical attempt"},
            404: {"model": ErrorResponse, "description": "Unknown quiz"},
            409: {"model": ErrorResponse, "description": "Attempt ID already used"},
            422: {"model": ErrorResponse, "description": "Invalid request or answers"},
            503: {"model": ErrorResponse, "description": "Attempt storage unavailable"},
        },
    )
    def submit_attempt(
        quiz_id: str, submission: Submission, request: Request, response: Response
    ) -> Result:
        quiz = require_quiz(quiz_id)
        selected = validate_answers(submission)
        canonical = json.dumps(selected, sort_keys=True, separators=(",", ":"))
        fingerprint = hashlib.sha256(canonical.encode()).hexdigest()
        key = request.app.state.answer_key
        result = Result(
            quiz_id=quiz.id,
            attempt_id=submission.attempt_id,
            score=sum(option_id == key[question_id] for question_id, option_id in selected.items()),
            total_questions=len(quiz.questions),
        )
        try:
            stored, created = request.app.state.attempts.save(result, fingerprint)
        except AttemptConflict:
            raise APIError(
                409,
                "attempt_conflict",
                "This attempt ID already belongs to a different answer set.",
            ) from None
        response.status_code = 201 if created else 200
        return stored

    return app


app = create_app()
