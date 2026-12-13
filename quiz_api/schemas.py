from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, UUID4

Identifier = Annotated[
    str, StringConstraints(strict=True, pattern=r"^[a-z0-9][a-z0-9-]{0,39}$")
]


class Option(BaseModel):
    id: Identifier
    text: str


class Question(BaseModel):
    id: Identifier
    prompt: str
    options: list[Option]


class Quiz(BaseModel):
    id: Identifier
    title: str
    questions: list[Question]


class Answer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question_id: Identifier
    option_id: Identifier


class Submission(BaseModel):
    model_config = ConfigDict(extra="forbid")

    attempt_id: UUID4
    answers: Annotated[list[Answer], Field(min_length=1, max_length=50)]


class Result(BaseModel):
    quiz_id: Identifier
    attempt_id: UUID4
    score: int = Field(ge=0)
    total_questions: int = Field(gt=0)


class ErrorDetail(BaseModel):
    code: str
    message: str


class ErrorResponse(BaseModel):
    error: ErrorDetail
