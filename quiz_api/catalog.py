import json

from .schemas import Option, Question, Quiz


def question(
    question_id: str, prompt: str, choices: list[str], correct: str
) -> tuple[Question, str]:
    options = [
        Option(id=option_id, text=text)
        for option_id, text in zip(("a", "b", "c", "d"), choices, strict=True)
    ]
    return (
        Question(id=question_id, prompt=prompt, options=options),
        next(option.id for option in options if option.text == correct),
    )


demo_questions = [
    question(
        "q1",
        "A service handles 40 requests each minute for 3 minutes. "
        "How many requests does it handle?",
        ["80", "120", "160", "240"],
        str(40 * 3),
    ),
    question(
        "q2",
        "A cache handles 9 of 12 requests. What is its hit rate?",
        ["25%", "50%", "60%", "75%"],
        f"{9 / 12:.0%}",
    ),
    question(
        "q3",
        "A response contains three pages of 4 KiB each. What is its total size?",
        ["12 KiB", "7 KiB", "16 KiB", "24 KiB"],
        f"{3 * 4} KiB",
    ),
    question(
        "q4",
        "A client makes one initial request and up to two retries. "
        "What is the maximum number of requests it can make?",
        ["1", "2", "3", "4"],
        str(1 + 2),
    ),
]
QUIZ = Quiz(
    id="api-reasoning",
    title="API Reasoning",
    questions=[item for item, _ in demo_questions],
)
OPTIONS_BY_QUESTION = {
    item.id: {option.id for option in item.options} for item in QUIZ.questions
}


def load_answer_key(raw_key: str | None) -> dict[str, str]:
    if raw_key is None:
        return {item.id: correct for item, correct in demo_questions}

    error = (
        "QUIZ_ANSWER_KEY must be a JSON object with one valid option ID "
        "per quiz question."
    )
    try:
        key = json.loads(raw_key)
    except json.JSONDecodeError:
        raise ValueError(error) from None

    if not isinstance(key, dict) or key.keys() != OPTIONS_BY_QUESTION.keys():
        raise ValueError(error)
    for question_id, option_id in key.items():
        if not isinstance(option_id, str) or option_id not in OPTIONS_BY_QUESTION[question_id]:
            raise ValueError(error)
    return key
