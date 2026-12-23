from __future__ import annotations

from thinkific_tutor.course_mapper import build_augmented_query, resolve_lesson_context
from thinkific_tutor.schemas import (
    ThinkificEntity,
    ThinkificLessonContext,
    ThinkificUser,
)


def logged_in_user() -> ThinkificUser:
    return ThinkificUser(id="student-1", email="student@example.com")


def test_resolves_course_from_academy_url() -> None:
    context = ThinkificLessonContext(
        url="https://academy.towardsai.net/courses/beginner-to-advanced-llm-dev/lessons/intro",
        course=ThinkificEntity(id="123", title="Full Stack AI Engineering"),
        lesson=ThinkificEntity(id="456", title="Welcome"),
        user=logged_in_user(),
    )

    resolved = resolve_lesson_context(context)

    assert resolved is not None
    assert resolved.source_key == "full_stack_ai_engineering"
    assert resolved.lesson_id == "456"


def test_resolves_blueprint_course_and_embedded_source_url() -> None:
    context = ThinkificLessonContext(
        url="https://academy.towardsai.net/courses/take/production-blueprint/multimedia/test-lesson",
        course=ThinkificEntity(title="Production Blueprints"),
        lesson=ThinkificEntity(id="test-lesson", title="Production Blueprint #1"),
        user=logged_in_user(),
        extra={"lessonContentUrls": ["https://magnetic-koi.super.site/example-blueprint"]},
    )
    resolved = resolve_lesson_context(context)
    assert resolved is not None
    assert resolved.source_key == "production_blueprints"
    assert resolved.source_label == "Production Blueprints"
    assert resolved.content_urls == ("https://magnetic-koi.super.site/example-blueprint",)


def test_resolves_llm_primer_from_course_player_url() -> None:
    # Real Thinkific Course Player URLs use the /courses/take/<slug>/lessons/...
    # form, so resolution relies on slug matching against the ai-tutor-app
    # `llm-primer` course URL rather than a path prefix.
    context = ThinkificLessonContext(
        url="https://academy.towardsai.net/courses/take/llm-primer/lessons/65266782-foundational-knowledge-and-using-llms",
        course=ThinkificEntity(
            id="999", title="10-Hour Video-based Crash Course on LLM Fundamentals"
        ),
        lesson=ThinkificEntity(
            id="65266782", title="Foundational Knowledge and Using LLMs", type="video"
        ),
        user=logged_in_user(),
    )

    resolved = resolve_lesson_context(context)

    assert resolved is not None
    assert resolved.source_key == "llm_primer"
    assert (
        resolved.source_label == "10-Hour Video-based Crash Course on LLM Fundamentals"
    )


def test_rejects_domain_without_lesson() -> None:
    context = ThinkificLessonContext(
        url="https://academy.towardsai.net/",
        course=ThinkificEntity(id="123", title="Full Stack AI Engineering"),
        user=logged_in_user(),
    )

    assert resolve_lesson_context(context) is None


def test_rejects_anonymous_lesson_context() -> None:
    context = ThinkificLessonContext(
        url="https://academy.towardsai.net/courses/beginner-to-advanced-llm-dev/lessons/intro",
        course=ThinkificEntity(id="123", title="Full Stack AI Engineering"),
        lesson=ThinkificEntity(id="456", title="Welcome"),
    )

    assert resolve_lesson_context(context) is None


def test_rejects_quiz_lesson_context() -> None:
    context = ThinkificLessonContext(
        url="https://academy.towardsai.net/courses/beginner-to-advanced-llm-dev/quizzes/final",
        course=ThinkificEntity(id="123", title="Full Stack AI Engineering"),
        lesson=ThinkificEntity(id="456", title="Final quiz", type="quiz"),
        user=logged_in_user(),
    )

    assert resolve_lesson_context(context) is None


def test_augmented_query_includes_lesson_context() -> None:
    context = ThinkificLessonContext(
        url="https://academy.towardsai.net/courses/agent-engineering/lessons/tools",
        course=ThinkificEntity(id="1", title="Agentic AI Engineering"),
        chapter=ThinkificEntity(id="2", title="Tool use"),
        lesson=ThinkificEntity(id="3", title="Calling tools", type="video"),
        user=logged_in_user(),
        pageText="Visible lesson content",
    )
    resolved = resolve_lesson_context(context)

    assert resolved is not None
    prompt = build_augmented_query("How does tool calling work?", resolved)

    assert "Agentic AI Engineering" in prompt
    assert "Calling tools" in prompt
    assert f"- Current URL: {context.url}" in prompt
    assert "copy its exact Current URL below" in prompt
    assert "How does tool calling work?" in prompt


def test_augmented_query_limits_tutor_to_grounded_course_answers() -> None:
    context = ThinkificLessonContext(
        url="https://academy.towardsai.net/courses/agent-engineering/lessons/tools",
        course=ThinkificEntity(title="Agentic AI Engineering"),
        lesson=ThinkificEntity(title="Final project"),
        user=logged_in_user(),
    )
    resolved = resolve_lesson_context(context)

    assert resolved is not None
    prompt = build_augmented_query("Can you check and expedite my project review?", resolved)

    assert "answer questions grounded in the selected course content" in prompt
    assert "You cannot inspect private student dashboards" in prompt
    assert "never claim to have checked, submitted, reviewed" in prompt
    assert "or promise to do so later" in prompt
    assert "Do not infer private status from lesson context or a prior assistant reply" in prompt
    assert "not an assignment-review deadline" in prompt


def test_augmented_query_requires_exact_resource_evidence() -> None:
    context = ThinkificLessonContext(
        url="https://academy.towardsai.net/courses/agent-engineering/lessons/tools",
        course=ThinkificEntity(title="Agentic AI Engineering"),
        lesson=ThinkificEntity(title="Session 2"),
        user=logged_in_user(),
        pageText="Session 2 notebook",
    )
    resolved = resolve_lesson_context(context)

    assert resolved is not None
    prompt = build_augmented_query("Where are the Session 2 slides?", resolved)

    assert "verify its exact course, lesson and type" in prompt
    assert "A notebook, code sample or recording is not a slide deck" in prompt
    assert "If the requested resource is not confirmed, state that limitation" in prompt
