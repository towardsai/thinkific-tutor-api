from __future__ import annotations

import json
from collections.abc import AsyncIterator
from dataclasses import replace

from fastapi.testclient import TestClient

from thinkific_tutor.bootstrap import ensure_ai_tutor_importable

ensure_ai_tutor_importable()

from app.chat_types import ChatEvent  # noqa: E402

from thinkific_tutor import api  # noqa: E402
from thinkific_tutor.rate_limiter import FixedWindowRateLimiter, RateLimit  # noqa: E402
from thinkific_tutor.settings import settings  # noqa: E402

client = TestClient(api.app)
THINKIFIC_HEADERS = {"Origin": "https://academy.towardsai.net"}


def lesson_context(
    course_url: str,
    *,
    course_id: str = "course-1",
    lesson_type: str = "video",
    user_id: str = "student-1",
) -> dict:
    return {
        "url": f"{course_url.rstrip('/')}/lessons/test-lesson",
        "pageTitle": "Test lesson",
        "course": {"id": course_id, "title": "Course"},
        "chapter": {"id": "chapter-1", "title": "Chapter"},
        "lesson": {"id": "lesson-1", "title": "Lesson", "type": lesson_type},
        "user": {"id": user_id, "email": f"{user_id}@example.com"} if user_id else None,
        "enrollment": {"id": "enrollment-1", "user_id": user_id} if user_id else {},
        "pageText": "This lesson explains retrieval augmented generation.",
    }


def parse_sse(text: str) -> list[dict | str]:
    events: list[dict | str] = []
    for frame in text.split("\n\n"):
        data = "\n".join(
            line.removeprefix("data:").strip()
            for line in frame.splitlines()
            if line.startswith("data:")
        )
        if not data:
            continue
        if data == "[DONE]":
            events.append(data)
            continue
        events.append(json.loads(data))
    return events


def reset_limiters() -> None:
    api.student_limiter = FixedWindowRateLimiter(
        (
            RateLimit("per_minute", 100, 60),
            RateLimit("per_day", 1000, 24 * 60 * 60),
        )
    )
    api.global_limiter = FixedWindowRateLimiter(
        (RateLimit("global_per_minute", 1000, 60),)
    )


def test_resolve_endpoint_accepts_every_configured_course_url() -> None:
    for course_url, expected_source in settings.course_url_source_map.items():
        response = client.post(
            "/api/thinkific/resolve",
            json={"context": lesson_context(course_url)},
            headers=THINKIFIC_HEADERS,
        )

        assert response.status_code == 200
        payload = response.json()
        assert payload["eligible"] is True
        assert payload["sourceKey"] == expected_source


def test_resolve_endpoint_rejects_anonymous_and_quiz_contexts() -> None:
    course_url = next(iter(settings.course_url_source_map))

    anonymous = client.post(
        "/api/thinkific/resolve",
        json={"context": lesson_context(course_url, user_id="")},
        headers=THINKIFIC_HEADERS,
    )
    quiz = client.post(
        "/api/thinkific/resolve",
        json={"context": lesson_context(course_url, lesson_type="quiz")},
        headers=THINKIFIC_HEADERS,
    )

    assert anonymous.status_code == 200
    assert anonymous.json() == {"eligible": False}
    assert quiz.status_code == 200
    assert quiz.json() == {"eligible": False}


def test_widget_serves_course_player_gating_script() -> None:
    response = client.get("/widget.js")

    assert response.status_code == 200
    assert "application/javascript" in response.headers["content-type"]
    assert response.headers["cache-control"] == "no-cache, max-age=0, must-revalidate"
    assert "Ask the tutor" in response.text
    assert "Towards AI Tutor" in response.text
    assert "brand-copy" in response.text
    assert "flex:0 0 38px" in response.text
    assert "renderMarkdown" in response.text
    assert "splitTrailingUrlPunctuation" in response.text
    assert "displayUrl(rawUrl)" in response.text
    assert "CoursePlayerV2" in response.text
    assert "/api/thinkific/resolve" in response.text
    assert "data-reset" in response.text
    assert "Restart conversation" in response.text
    assert "function resetConversation()" in response.text
    assert 'state.threadId = "";' in response.text
    assert "state.messages = [];" in response.text
    assert 'event.key === "Enter"' in response.text
    assert "!event.shiftKey" in response.text
    assert 'form.dispatchEvent(new Event("submit"' in response.text
    assert "quiz" in response.text
    assert "data-drag-handle" in response.text
    assert "Drag to move tutor" in response.text
    assert 'bubble.addEventListener("pointerdown"' in response.text
    assert 'dragHandle.addEventListener("pointerdown"' in response.text
    assert "function beginDrag(" in response.text
    assert "setPointerCapture(pointerId)" in response.text
    assert "releasePointerCapture(pointerId)" in response.text
    assert "function clampToViewport()" in response.text
    assert "towards-ai-thinkific-tutor-position-v3" in response.text
    assert "function rememberMinimizedAnchor()" in response.text
    assert "function restoreMinimizedAnchor()" in response.text
    assert "positionWrapAtDefault();" in response.text
    assert "if (!state.open) saveMinimizedPosition();" in response.text
    assert 'window.addEventListener("resize"' in response.text
    assert "new window.ResizeObserver" in response.text
    assert 'closeBtn.addEventListener("click"' in response.text
    assert "setOpen(false);" in response.text


def test_chat_endpoint_streams_mocked_answer_and_forces_course_source(
    monkeypatch,
) -> None:
    reset_limiters()
    captured_requests = []
    course_url, expected_source = next(iter(settings.course_url_source_map.items()))

    async def fake_stream_chat(chat_request) -> AsyncIterator[ChatEvent]:
        captured_requests.append(chat_request)
        yield ChatEvent("thread_started", {"thread_id": "thread-1"})
        yield ChatEvent("message_started", {"message_id": "message-1"})
        yield ChatEvent("text_delta", {"text": "Mock tutor answer."})
        yield ChatEvent("message_completed", {"answer": "Mock tutor answer."})

    monkeypatch.setattr(api, "stream_chat", fake_stream_chat)

    response = client.post(
        "/api/thinkific/chat",
        headers=THINKIFIC_HEADERS,
        json={
            "query": "What is RAG?",
            "threadId": "",
            "context": lesson_context(course_url, user_id="student-chat"),
        },
    )

    assert response.status_code == 200
    events = parse_sse(response.text)
    assert any(
        event != "[DONE]" and event.get("type") == "text-delta"
        and event.get("delta") == "Mock tutor answer."
        for event in events
    )
    assert events[-1] == "[DONE]"
    assert len(captured_requests) == 1
    assert captured_requests[0].source_keys == (expected_source,)
    assert captured_requests[0].model_name == settings.model_name
    assert "## Current Thinkific context" in captured_requests[0].query


def test_chat_endpoint_falls_back_when_primary_stream_fails_before_output(
    monkeypatch,
) -> None:
    reset_limiters()
    captured_requests = []
    course_url, _expected_source = next(iter(settings.course_url_source_map.items()))
    configured = replace(
        settings,
        model_name="deepseek:deepseek-v4-flash",
        fallback_model_name="google-genai:gemini-2.5-flash",
    )

    async def fake_stream_chat(chat_request) -> AsyncIterator[ChatEvent]:
        captured_requests.append(chat_request)
        if len(captured_requests) == 1:
            raise RuntimeError("primary unavailable")
        yield ChatEvent("thread_started", {"thread_id": "thread-1"})
        yield ChatEvent("message_started", {"message_id": "message-1"})
        yield ChatEvent("text_delta", {"text": "Fallback tutor answer."})
        yield ChatEvent("message_completed", {"answer": "Fallback tutor answer."})

    monkeypatch.setattr(api, "settings", configured)
    monkeypatch.setattr(api, "stream_chat", fake_stream_chat)

    response = client.post(
        "/api/thinkific/chat",
        headers=THINKIFIC_HEADERS,
        json={
            "query": "What is RAG?",
            "threadId": "",
            "context": lesson_context(course_url, user_id="student-fallback"),
        },
    )

    assert response.status_code == 200
    events = parse_sse(response.text)
    assert any(
        event != "[DONE]"
        and event.get("type") == "text-delta"
        and event.get("delta") == "Fallback tutor answer."
        for event in events
    )
    assert [request.model_name for request in captured_requests] == [
        "deepseek:deepseek-v4-flash",
        "google-genai:gemini-2.5-flash",
    ]


def test_chat_endpoint_rejects_unmapped_or_quiz_context(monkeypatch) -> None:
    reset_limiters()

    async def unexpected_stream_chat(_chat_request) -> AsyncIterator[ChatEvent]:
        raise AssertionError("stream_chat should not be called")
        yield  # pragma: no cover

    monkeypatch.setattr(api, "stream_chat", unexpected_stream_chat)

    unmapped = client.post(
        "/api/thinkific/chat",
        headers=THINKIFIC_HEADERS,
        json={
            "query": "Can you help?",
            "context": lesson_context("https://academy.towardsai.net/courses/not-real"),
        },
    )
    course_url = next(iter(settings.course_url_source_map))
    quiz = client.post(
        "/api/thinkific/chat",
        headers=THINKIFIC_HEADERS,
        json={
            "query": "What is the answer?",
            "context": lesson_context(course_url, lesson_type="quiz"),
        },
    )

    assert unmapped.status_code == 403
    assert quiz.status_code == 403


def test_chat_endpoint_applies_rate_limit(monkeypatch) -> None:
    api.student_limiter = FixedWindowRateLimiter((RateLimit("per_minute", 1, 60),))
    api.global_limiter = FixedWindowRateLimiter(
        (RateLimit("global_per_minute", 100, 60),)
    )
    rate_limit_monitors = []
    course_url = next(iter(settings.course_url_source_map))

    async def fake_stream_chat(_chat_request) -> AsyncIterator[ChatEvent]:
        yield ChatEvent("thread_started", {"thread_id": "thread-1"})
        yield ChatEvent("message_started", {"message_id": "message-1"})
        yield ChatEvent("text_delta", {"text": "ok"})
        yield ChatEvent("message_completed", {"answer": "ok"})

    monkeypatch.setattr(api, "stream_chat", fake_stream_chat)
    monkeypatch.setattr(
        api,
        "_flush_rate_limit_monitor_later",
        lambda monitor: rate_limit_monitors.append(monitor),
    )
    payload = {
        "query": "What is RAG?",
        "context": lesson_context(course_url, user_id="rate-limited-student"),
    }

    first = client.post("/api/thinkific/chat", json=payload, headers=THINKIFIC_HEADERS)
    second = client.post("/api/thinkific/chat", json=payload, headers=THINKIFIC_HEADERS)

    assert first.status_code == 200
    assert second.status_code == 429
    assert int(second.headers["retry-after"]) > 0
    assert len(rate_limit_monitors) == 1
    assert rate_limit_monitors[0].limit_name == "per_minute"
    assert rate_limit_monitors[0].scope == "student"
    assert rate_limit_monitors[0].resolved.student_id == (
        "thinkific-user:rate-limited-student"
    )


def test_thinkific_post_endpoints_require_allowed_browser_origin() -> None:
    course_url = next(iter(settings.course_url_source_map))
    payload = {"context": lesson_context(course_url)}

    response = client.post("/api/thinkific/resolve", json=payload)

    assert response.status_code == 403

def test_daily_sender_only_reuses_successful_receipts(monkeypatch):
    from types import SimpleNamespace
    from contextlib import nullcontext
    from thinkific_tutor import monitoring

    calls = []
    def write(**kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            raise RuntimeError("collector unavailable")
        return nullcontext()
    monkeypatch.setattr(monitoring, "settings", SimpleNamespace(opik_enabled=True, opik_api_key="test"))
    monkeypatch.setattr(monitoring, "_configure_opik", lambda *args: None)
    monkeypatch.setattr(monitoring, "_import_opik", lambda: SimpleNamespace(start_as_current_span=write))
    store = monitoring.record_daily_sender
    store.cache_clear()
    args = ("2026-11-30", "00000000-0000-4000-8000-000000000002")
    try:
        store(*args)
    except RuntimeError:
        pass
    store(*args)
    store(*args)
    assert len(calls) == 2
    assert calls[-1]["input"] == dict(zip(("day", "visitor"), args))
    store.cache_clear()


def test_lesson_forum_invitation_for_unresolved_followups():
    from thinkific_tutor.api import _forum_footer, _needs_forum_invitation
    from thinkific_tutor.schemas import ChatTurnIn

    first = 'How do I score an answer that leaves out a detail?'
    history = [ChatTurnIn(role='user', content=first), ChatTurnIn(role='assistant', content='Compare its substance.')]
    assert _needs_forum_invitation('Could you explain again how to score it?', history)
    assert _needs_forum_invitation(first, history)
    assert not _needs_forum_invitation(first, [])
    assert not _needs_forum_invitation('What is the next lesson?', history)
    assert '48 hours' in _forum_footer('An example in English.')
    assert '48 heures' in _forum_footer('Voici une réponse.')
    assert not _forum_footer('Comment in the lesson forum for a reply in 48 hours.')


def test_chat_endpoint_sends_capability_and_resource_guardrails_with_prior_history(
    monkeypatch,
) -> None:
    reset_limiters()
    captured_requests = []
    course_url = next(iter(settings.course_url_source_map))

    async def fake_stream_chat(chat_request) -> AsyncIterator[ChatEvent]:
        captured_requests.append(chat_request)
        yield ChatEvent("thread_started", {"thread_id": "thread-guardrails"})
        yield ChatEvent("message_started", {"message_id": "message-guardrails"})
        yield ChatEvent("text_delta", {"text": "Mock tutor answer."})
        yield ChatEvent("message_completed", {"answer": "Mock tutor answer."})

    monkeypatch.setattr(api, "guidance_answer", lambda *_args: None)
    monkeypatch.setattr(api, "reference_answer", lambda *_args: None)
    monkeypatch.setattr(api, "settings", replace(settings, lesson_prefetch_enabled=False))
    monkeypatch.setattr(api, "stream_chat", fake_stream_chat)

    response = client.post(
        "/api/thinkific/chat",
        headers=THINKIFIC_HEADERS,
        json={
            "query": "Can you expedite my review and send the Session 2 slides?",
            "history": [
                {"role": "user", "content": "What is my project review status?"},
                {"role": "assistant", "content": "Your project is under review."},
            ],
            "context": lesson_context(course_url, user_id="student-guardrails"),
        },
    )

    assert response.status_code == 200
    assert parse_sse(response.text)[-1] == "[DONE]"
    assert len(captured_requests) == 1
    prompt = captured_requests[0].query
    assert "answer questions grounded in the selected course content" in prompt
    assert "You cannot inspect private student dashboards" in prompt
    assert "or promise to do so later" in prompt
    assert "Do not infer private status from lesson context or a prior assistant reply" in prompt
    assert "verify its exact course, lesson and type" in prompt
    assert "A notebook, code sample or recording is not a slide deck" in prompt
