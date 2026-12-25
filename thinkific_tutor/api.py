from __future__ import annotations

import asyncio
import logging
import re
from difflib import SequenceMatcher
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from typing import Any, AsyncIterator
from uuid import uuid4


from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from .academy_hosts import browser_url_is_allowed
from .academy_guidance import guidance_answer
from .bootstrap import ensure_ai_tutor_importable, repo_root
from .course_mapper import ResolvedLesson, build_augmented_query, resolve_lesson_context
from .course_reference import reference_answer
from .lesson_visuals import lesson_visuals, wants_visual
from .helper_router import router as helper_router
from .helper_settings import helper_settings
from .monitoring import OpikRateLimitMonitor, OpikTurnMonitor, record_daily_sender
from .lesson_rag import evidence_prompt, is_lesson_overview, retrieve_lesson_evidence
from .rate_limiter import FixedWindowRateLimiter, RateLimit
from .schemas import LessonEngagement, ChatTurnIn, ResolveRequest, ThinkificChatRequest
from .settings import settings

ensure_ai_tutor_importable()

from app.api import UIMessageStreamEncoder, sse_frame  # noqa: E402
from app.chat_service import stream_chat, warm_up_retriever  # noqa: E402
from app.chat_types import ChatEvent, ChatRequest, ChatTurn  # noqa: E402

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    await asyncio.to_thread(warm_up_retriever)
    yield


app = FastAPI(
    title="Towards AI Thinkific Tutor API",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=sorted({*settings.cors_origins(), *helper_settings.cors_origins()}),
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)
app.include_router(helper_router)


@app.middleware("http")
async def reject_oversized_bodies(request: Request, call_next):
    content_length = request.headers.get("content-length")
    try:
        too_large = (
            content_length is not None and int(content_length) > settings.max_body_bytes
        )
    except ValueError:
        too_large = False
    if too_large:
        return JSONResponse({"detail": "Request body too large"}, status_code=413)
    return await call_next(request)


STATIC_DIR = repo_root() / "static"
if STATIC_DIR.is_dir():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


student_limiter = FixedWindowRateLimiter(
    (
        RateLimit("per_minute", settings.rate_limit_per_minute, 60),
        RateLimit("per_day", settings.rate_limit_per_day, 24 * 60 * 60),
    )
)
global_limiter = FixedWindowRateLimiter(
    (RateLimit("global_per_minute", settings.rate_limit_global_per_minute, 60),)
)


class _ThreadRunSlot:
    __slots__ = ("lock", "refs")

    def __init__(self) -> None:
        self.lock = asyncio.Lock()
        self.refs = 0


_THREAD_RUN_SLOTS: dict[str, _ThreadRunSlot] = {}
_THREAD_RUN_SLOTS_LOCK = asyncio.Lock()
SSE_HEARTBEAT_SECONDS = 15.0


async def _claim_thread_slot(thread_id: str) -> _ThreadRunSlot | None:
    if not thread_id:
        return None
    async with _THREAD_RUN_SLOTS_LOCK:
        slot = _THREAD_RUN_SLOTS.setdefault(thread_id, _ThreadRunSlot())
        slot.refs += 1
        return slot


async def _release_thread_slot(thread_id: str, slot: _ThreadRunSlot) -> None:
    async with _THREAD_RUN_SLOTS_LOCK:
        slot.refs -= 1
        if slot.refs <= 0 and _THREAD_RUN_SLOTS.get(thread_id) is slot:
            del _THREAD_RUN_SLOTS[thread_id]


def _client_ip(request: Request) -> str:
    forwarded_for = request.headers.get("x-forwarded-for", "")
    if forwarded_for:
        return forwarded_for.split(",", 1)[0].strip()
    return request.client.host if request.client else "unknown"


def _require_allowed_browser_origin(request: Request) -> None:
    origin = request.headers.get("origin", "")
    referer = request.headers.get("referer", "")
    if browser_url_is_allowed(origin or referer, settings.allowed_hosts, settings.allowed_origins):
        return
    raise HTTPException(
        status_code=403,
        detail="Requests must come from the configured Thinkific site.",
    )


def _history(turns: list[ChatTurnIn]) -> tuple[ChatTurn, ...]:
    return tuple(
        ChatTurn(role=turn.role, content=turn.content.strip())
        for turn in turns
        if turn.role in {"user", "assistant"} and turn.content.strip()
    )


def _needs_forum_invitation(query: str, history: list[ChatTurnIn]) -> bool:
    if not any(turn.role == "assistant" for turn in history):
        return False
    if re.search(
        r"\b(?:unclear|not clear|not being clear|still (?:unclear|confused|don.t understand|cannot tell)"
        r"|repeat(?:ing|ed) (?:yourself|the same|same)|explain (?:that |it )?again"
        r"|pas clair|toujours pas compris|réexpliqu\w*)\b",
        query, re.IGNORECASE,
    ):
        return True
    question = " ".join(query.casefold().split())
    return len(question.split()) >= 4 and any(
        turn.role == "user"
        and SequenceMatcher(None, question, " ".join(turn.content.casefold().split())).ratio() >= 0.85
        for turn in history[-8:]
    )


def _forum_footer(answer: str) -> str:
    if "48" in answer and re.search(r"forum|discussion", answer, re.IGNORECASE):
        return ""
    if re.search(r"\b(?:vous|pour|dans|avec|cette|une|les)\b", answer, re.IGNORECASE):
        return "\n\nVous pouvez laisser un commentaire dans le forum de discussion de cette leçon. Notre équipe vous répondra sous 48 heures."
    return "\n\nYou can leave a comment in the discussion forum on this lesson page. Our team will reply within 48 hours."


def _rate_key(request: Request, payload: ThinkificChatRequest, student_id: str) -> str:
    student = student_id or payload.studentId.strip()
    if student:
        return student
    return f"ip:{_client_ip(request)}"


def _check_rate_limits(
    request: Request,
    payload: ThinkificChatRequest,
    resolved: ResolvedLesson,
) -> None:
    global_result = global_limiter.check("global")
    if not global_result.allowed:
        _flush_rate_limit_monitor_later(
            OpikRateLimitMonitor(
                resolved=resolved,
                user_query=payload.query,
                limit_name=global_result.limit_name,
                retry_after_seconds=global_result.retry_after_seconds,
                rate_key="global",
                client_ip=_client_ip(request),
                scope="global",
                origin=request.headers.get("origin", ""),
                referer=request.headers.get("referer", ""),
            )
        )
        raise HTTPException(
            status_code=429,
            detail=f"Global rate limit exceeded: {global_result.limit_name}",
            headers={"Retry-After": str(global_result.retry_after_seconds)},
        )
    rate_key = _rate_key(request, payload, resolved.student_id)
    student_result = student_limiter.check(rate_key)
    if not student_result.allowed:
        _flush_rate_limit_monitor_later(
            OpikRateLimitMonitor(
                resolved=resolved,
                user_query=payload.query,
                limit_name=student_result.limit_name,
                retry_after_seconds=student_result.retry_after_seconds,
                rate_key=rate_key,
                client_ip=_client_ip(request),
                scope="student",
                origin=request.headers.get("origin", ""),
                referer=request.headers.get("referer", ""),
            )
        )
        raise HTTPException(
            status_code=429,
            detail=f"Rate limit exceeded: {student_result.limit_name}",
            headers={"Retry-After": str(student_result.retry_after_seconds)},
        )


def _flush_monitor_later(monitor: OpikTurnMonitor, error_message: str = "") -> None:
    if not monitor.enabled:
        return

    task = asyncio.create_task(asyncio.to_thread(monitor.flush, error_message))

    def log_failure(done: asyncio.Task) -> None:
        try:
            done.result()
        except Exception:
            logger.warning("Background Opik monitor flush failed.", exc_info=True)

    task.add_done_callback(log_failure)


def _flush_rate_limit_monitor_later(monitor: OpikRateLimitMonitor) -> None:
    if not monitor.enabled:
        return

    task = asyncio.create_task(asyncio.to_thread(monitor.flush))

    def log_failure(done: asyncio.Task) -> None:
        try:
            done.result()
        except Exception:
            logger.warning(
                "Background Opik rate-limit monitor flush failed.",
                exc_info=True,
            )

    task.add_done_callback(log_failure)


def _chat_request(
    payload: ThinkificChatRequest,
    query: str,
    source_key: str,
    student_id: str,
    model_name: str | None = None,
    grounded_lesson: bool = False,
) -> ChatRequest:
    return ChatRequest(
        query=query,
        history=_history(payload.history),
        source_keys=() if grounded_lesson or source_key == "production_blueprints" else (source_key,),
        model_name=model_name or settings.model_name,
        include_reasoning=False,
        thread_id=payload.threadId.strip(),
        enabled_tools=settings.enabled_tools,
        memory_preset=settings.memory_preset,
        student_id=student_id,
        disable_kb=settings.disable_kb,
        retrieval_budget=settings.retrieval_budget,
    )


@app.get("/healthz")
def healthcheck() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/thinkific/config")
def public_config() -> dict[str, Any]:
    opik_ready = bool(settings.opik_enabled and settings.opik_api_key)
    return {
        "allowedHosts": list(settings.allowed_hosts),
        "model": settings.model_name,
        "fallbackModel": settings.fallback_model_name,
        "monitoring": {
            "opikEnabled": opik_ready,
            "opikProject": settings.opik_project_name if opik_ready else "",
        },
        "courses": settings.public_course_sources(),
    }


@app.post("/api/thinkific/resolve")
def resolve_context(payload: ResolveRequest, request: Request) -> dict[str, Any]:
    _require_allowed_browser_origin(request)
    resolved = resolve_lesson_context(payload.context)
    if not resolved:
        return {"eligible": False}
    return {
        "eligible": True,
        "sourceKey": resolved.source_key,
        "sourceLabel": resolved.source_label,
        "lessonId": resolved.lesson_id,
        "lessonTitle": resolved.lesson_title,
    }


@app.get("/widget.js")
def widget() -> FileResponse:
    path = STATIC_DIR / "thinkific-widget.js"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Widget not found")
    return FileResponse(
        path,
        media_type="application/javascript",
        headers={"Cache-Control": "no-cache, max-age=0, must-revalidate"},
    )


def record_lesson_sender(event: LessonEngagement) -> str:
    now = datetime.now(ZoneInfo("America/Toronto"))
    edition = now.date() + timedelta(days=int(now.hour >= 4))
    if event.day != edition.isoformat():
        return "unconfirmed"
    try:
        record_daily_sender(event.day, event.visitor)
        return "recorded"
    except Exception:
        logger.warning("Could not record anonymous lesson funnel receipt", exc_info=False)
        return "unconfirmed"


def retired_fine_tuning_lesson_answer(query: str, lesson: ResolvedLesson):
    """Time-sensitive provider notice for the exact reported retired lab error."""
    if lesson.source_key != "full_stack_ai_engineering" or lesson.lesson_id != "59791721":
        return None
    if not re.search(
        r"fine.tuning training is no longer available for new organizations?\b",
        query,
        re.IGNORECASE,
    ):
        return None
    return (
        "OpenAI shut down self-serve fine-tuning on December 15, 2026. "
        "You can no longer start or monitor a training job for this lab. "
        "Continue with the dataset preparation exercise: format the training "
        "and evaluation JSONL files separately. Skip upload, job creation, and "
        "checkpoint steps. You do not need the instructor checkpoint. The "
        "original GPT-4o and GPT-4o mini API baselines are scheduled to retire "
        "on January 14, 2027. See the [OpenAI deprecation notice]"
        "(https://developers.openai.com/api/docs/deprecations#update-to-openais-self-serve-fine-tuning).",
        [{"url": lesson.current_url, "title": lesson.lesson_title}],
    )


@app.post("/api/thinkific/chat")
async def chat(request: Request, payload: ThinkificChatRequest, background_tasks: BackgroundTasks) -> StreamingResponse:
    _require_allowed_browser_origin(request)
    resolved = resolve_lesson_context(
        payload.context,
        student_id=payload.studentId.strip(),
    )
    if not resolved:
        raise HTTPException(
            status_code=403,
            detail="Tutor is only available from a mapped Thinkific course lesson.",
        )
    _check_rate_limits(request, payload, resolved)
    retired_lab_guide = retired_fine_tuning_lesson_answer(payload.query, resolved)
    guide = retired_lab_guide
    if not guide:
        guide = await asyncio.to_thread(guidance_answer, payload.query, [t.content for t in payload.history if t.role == "user"])
    reference_guide = not guide
    if reference_guide:
        guide = await asyncio.to_thread(reference_answer, payload.query, resolved.source_key,
                                        [t.content for t in payload.history if t.role == "user"])
    visuals = []
    visual_request = wants_visual(payload.query)
    if visual_request:
        answer, visuals = await asyncio.to_thread(lesson_visuals, payload.query, resolved, payload.visualCaptions)
        guide = answer, [{"url": resolved.current_url, "title": resolved.lesson_title}]
    evidence = None
    if not guide and settings.lesson_prefetch_enabled:
        try:
            evidence = await asyncio.to_thread(
                retrieve_lesson_evidence, payload.query, resolved
            )
        except Exception as exc:
            logger.warning("Lesson retrieval failed (%s).", type(exc).__name__)
            raise HTTPException(503, "Lesson retrieval is unavailable. Please try again.") from exc
        if not evidence.text or (
            is_lesson_overview(payload.query) and not evidence.current_lesson_found
        ):
            raise HTTPException(
                409,
                "I don't have an indexed copy of this lesson yet, so I can't "
                "summarize it reliably. The course material needs to be synced.",
            )
    augmented_query = build_augmented_query(payload.query, resolved)
    if evidence and evidence.text:
        augmented_query += evidence_prompt(evidence)
        augmented_query += "\n\n## Student question to answer now\n" + payload.query.strip()
    chat_request = _chat_request(
        payload,
        augmented_query,
        resolved.source_key,
        resolved.student_id,
        grounded_lesson=bool(evidence and evidence.text),
    )
    chat_requests = [chat_request]
    if (
        settings.fallback_model_name
        and settings.fallback_model_name != settings.model_name
    ):
        chat_requests.append(
            _chat_request(
                payload,
                augmented_query,
                resolved.source_key,
                resolved.student_id,
                model_name=settings.fallback_model_name,
                grounded_lesson=bool(evidence and evidence.text),
            )
        )
    monitor = OpikTurnMonitor(
        resolved=resolved,
        user_query=payload.query,
        chat_request=chat_request,
        origin=request.headers.get("origin", ""),
        referer=request.headers.get("referer", ""),
    )

    monitor.conversation_id = payload.conversationId
    monitor.engagement_status = "unmeasured"
    sender_check = None
    if payload.engagement and request.headers.get("dnt") != "1" and request.headers.get("sec-gpc") != "1":
        sender_check = asyncio.create_task(asyncio.to_thread(
            record_lesson_sender, payload.engagement
        ))

    async def program_events():
        answer, links = guide
        yield ChatEvent("thread_started", {"thread_id": chat_request.thread_id or uuid4().hex})
        yield ChatEvent("message_started", {"message_id": uuid4().hex})
        yield ChatEvent("text_delta", {"text": answer})
        for link in links:
            yield ChatEvent("source_match", {**link, "doc_id": link["url"], "source_key": resolved.source_key if visual_request or reference_guide or retired_lab_guide else "academy_guidance", "source_label": "Towards AI Academy", "score": 1.0})
        yield ChatEvent("message_completed", {"answer": answer})

    async def event_stream():
        encoder = UIMessageStreamEncoder()
        slot = await _claim_thread_slot(chat_request.thread_id)
        holds_lock = False
        active_chat_request = chat_requests[0]
        events = program_events() if guide else stream_chat(active_chat_request)
        next_event: asyncio.Task | None = None
        error_message = ""
        emitted_payload = False
        can_try_fallback = len(chat_requests) > 1
        emitted_lesson_sources = False
        try:
            if slot is not None:
                acquire = asyncio.ensure_future(slot.lock.acquire())
                try:
                    while True:
                        done, _pending = await asyncio.wait(
                            {acquire}, timeout=SSE_HEARTBEAT_SECONDS
                        )
                        if done:
                            acquire.result()
                            holds_lock = True
                            break
                        yield ": ping\n\n"
                finally:
                    if not holds_lock:
                        acquire.cancel()

            next_event = asyncio.ensure_future(anext(events))
            while True:
                done, _pending = await asyncio.wait(
                    {next_event}, timeout=SSE_HEARTBEAT_SECONDS
                )
                if not done:
                    yield ": ping\n\n"
                    continue
                task, next_event = next_event, None
                try:
                    event = task.result()
                except StopAsyncIteration:
                    break
                except Exception:
                    if can_try_fallback and not emitted_payload:
                        can_try_fallback = False
                        active_chat_request = chat_requests[1]
                        monitor.chat_request = active_chat_request
                        logger.warning(
                            "Thinkific primary chat stream failed before output; "
                            "retrying with fallback model %s.",
                            active_chat_request.model_name,
                            exc_info=True,
                        )
                        events = stream_chat(active_chat_request)
                        next_event = asyncio.ensure_future(anext(events))
                        continue
                    raise
                if event.type == "message_completed" and _needs_forum_invitation(payload.query, payload.history):
                    answer = event.data.get("answer", "")
                    footer = _forum_footer(answer) if answer else ""
                    if footer:
                        if encoder.emitted_text:
                            extra = ChatEvent("text_delta", {"text": footer})
                            monitor.observe_event(extra)
                            for part in encoder.encode(extra):
                                yield sse_frame(part)
                        event = ChatEvent(event.type, {**event.data, "answer": answer + footer})
                monitor.observe_event(event)
                if visuals and event.type == "text_delta":
                    yield sse_frame({"type": "data-course-visuals", "data": visuals})
                if event.type == "text_delta" and evidence and not emitted_lesson_sources:
                    emitted_lesson_sources = True
                    for document in evidence.documents:
                        source_event = ChatEvent("source_match", {
                            "doc_id": document.doc_id,
                            "title": document.title,
                            "url": document.url,
                            "source_key": document.source_key,
                            "source_label": resolved.source_label,
                            "score": 1.0,
                            "group": "courses",
                        })
                        monitor.observe_event(source_event)
                        for part in encoder.encode(source_event):
                            yield sse_frame(part)
                parts = list(encoder.encode(event))
                if parts:
                    emitted_payload = True
                for part in parts:
                    yield sse_frame(part)
                next_event = asyncio.ensure_future(anext(events))
        except asyncio.CancelledError:
            error_message = "client disconnected before the tutor stream completed"
            raise
        except Exception:
            ref = encoder.message_id or uuid4().hex
            error_message = f"chat stream failed ref={ref}"
            logger.exception("thinkific chat stream failed ref=%s", ref)
            message = (
                "Something went wrong while answering. Please try again. "
                f"Reference: {ref}"
            )
            for part in encoder.finish_error(message):
                yield sse_frame(part)
        else:
            if not encoder.closed:
                error_message = "stream ended without completion"
                for part in encoder.finish_error("stream ended without completion"):
                    yield sse_frame(part)
        finally:
            if next_event is not None:
                next_event.cancel()
            if holds_lock:
                slot.lock.release()
            if slot is not None:
                await _release_thread_slot(chat_request.thread_id, slot)
            if sender_check is None:
                _flush_monitor_later(monitor, error_message)
            elif error_message == "client disconnected before the tutor stream completed":
                _flush_monitor_later(monitor, error_message)
            else:
                async def finish_monitor():
                    monitor.engagement_status = await sender_check
                    await asyncio.to_thread(monitor.flush, error_message)
                background_tasks.add_task(finish_monitor)
        yield sse_frame("[DONE]")

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "x-vercel-ai-ui-message-stream": "v1",
        },
    )
