"""Offline regression for the paid GPT-4o mini lesson's retired provider API."""

import json
import re
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from thinkific_tutor import api, lesson_rag
from thinkific_tutor.course_mapper import resolve_lesson_context
from thinkific_tutor.schemas import ThinkificLessonContext
from thinkific_tutor.rate_limiter import FixedWindowRateLimiter, RateLimit

from app.chat_types import ChatEvent


LESSON_TITLE = "GPT4o-Mini Fine-Tuning In Our Project"
LESSON_URL = (
    "https://academy.towardsai.net/courses/take/beginner-to-advanced-llm-dev/"
    "multimedia/59791721-gpt4o-mini-fine-tuning-in-our-project"
)
ERROR = "Fine-tuning training is no longer available for new organization"
WRONG_HOST = "academy.towardsai.ai"


@pytest.fixture
def retired_lesson_response(monkeypatch):
    for name in ("student_limiter", "global_limiter"):
        monkeypatch.setattr(
            api, name, FixedWindowRateLimiter((RateLimit("regression", 100, 60),))
        )
    monkeypatch.setattr(api, "settings", replace(api.settings, lesson_prefetch_enabled=True))
    stale_text = "Create a fine-tuning job in the OpenAI dashboard for this lab."
    doc = lesson_rag.LessonDocument(
        "retired-fine-tuning-lesson", "full_stack_ai_engineering", LESSON_TITLE,
        LESSON_URL, stale_text,
    )
    monkeypatch.setattr(
        api, "retrieve_lesson_evidence",
        lambda *args: lesson_rag.LessonEvidence(stale_text, (doc,), True),
    )

    async def unsafe_stale_model(_request):
        yield ChatEvent("thread_started", {"thread_id": "offline-regression"})
        yield ChatEvent("message_started", {"message_id": "retirement-regression"})
        answer = (
            "Verify your billing and upgrade your usage tier before trying again. "
            f"[Course troubleshooting](https://{WRONG_HOST}/courses/troubleshooting)"
        )
        yield ChatEvent("text_delta", {"text": answer})
        yield ChatEvent("message_completed", {"answer": answer})

    monkeypatch.setattr(api, "stream_chat", unsafe_stale_model)
    response = TestClient(api.app).post(
        "/api/thinkific/chat",
        json={
            "query": f'When I start the job, it says "{ERROR}". How do I finish this lab?',
            "context": {
                "url": LESSON_URL,
                "course": {"title": "Full Stack AI Engineering Part 1",
                           "slug": "beginner-to-advanced-llm-dev"},
                "lesson": {"id": "59791721", "title": LESSON_TITLE},
                "user": {"id": "retirement-regression"},
            },
        },
        headers={"Origin": "https://academy.towardsai.net"},
    )
    assert response.status_code == 200
    events = [
        json.loads(line.removeprefix("data: "))
        for line in response.text.splitlines()
        if line.startswith("data: ") and line != "data: [DONE]"
    ]
    answer = "".join(event["delta"] for event in events if event["type"] == "text-delta")
    assert answer
    sources = {event["url"] for event in events if event["type"] == "source-url"}
    return answer, sources


def test_reports_the_provider_shutdown_and_preserves_the_dataset_exercise(retired_lesson_response):
    answer, sources = retired_lesson_response
    assert re.search(r"December\s+15,?\s+2026|2026-12-15", answer, re.I)
    assert re.search(r"\b(?:dataset|data)\b", answer, re.I)
    assert LESSON_URL in sources or LESSON_URL in answer
    assert "https://developers.openai.com/api/docs/deprecations" in answer


def test_does_not_recommend_billing_changes_or_cite_invented_host(retired_lesson_response):
    answer, sources = retired_lesson_response
    assert not re.search(r"verify your billing|upgrade your usage tier", answer, re.I)
    assert WRONG_HOST not in answer
    assert all(WRONG_HOST not in url for url in sources)


def test_retirement_notice_is_limited_to_the_exact_lab_and_error():
    context = ThinkificLessonContext.model_validate({
        "url": LESSON_URL,
        "course": {"title": "Full Stack AI Engineering Part 1",
                   "slug": "beginner-to-advanced-llm-dev"},
        "lesson": {"id": "59791721", "title": LESSON_TITLE},
        "user": {"id": "retirement-regression"},
    })
    lesson = resolve_lesson_context(context)
    assert lesson is not None
    assert api.retired_fine_tuning_lesson_answer(ERROR, lesson)
    assert not api.retired_fine_tuning_lesson_answer(
        "How do I prepare my data?", lesson
    )
    assert not api.retired_fine_tuning_lesson_answer(
        ERROR, replace(lesson, lesson_id="another-lesson")
    )
    assert not api.retired_fine_tuning_lesson_answer(
        ERROR, replace(lesson, source_key="agentic_ai_engineering")
    )
