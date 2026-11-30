from types import SimpleNamespace

from thinkific_tutor.lesson_visuals import Figures, lesson_visuals, wants_visual


def test_visual_requests_and_technical_questions():
    for request in (
        "Show me an architecture diagram",
        "Can you draw it visually?",
        "Generate an image of the workflow",
        "show me viasully how this system will be built",
    ):
        assert wants_visual(request)
    for question in (
        "What is an image embedding?",
        "How can I use image classification?",
        "Explain the architecture",
    ):
        assert not wants_visual(question)


def test_retrieves_local_figure_without_publicizing_its_address():
    lesson = SimpleNamespace(
        source_key="production_blueprints", lesson_id="123", content_urls=()
    )
    answer, figures = lesson_visuals(
        "show the architecture diagram",
        lesson,
        ["Billing dashboard", "System architecture"],
    )
    assert figures == [{"index": 1, "caption": "System architecture"}]
    assert "can’t generate" in answer
    answer, figures = lesson_visuals("draw a diagram", lesson, [])
    assert not figures and "couldn’t retrieve" in answer


def test_only_labelled_published_media_can_be_previewed():
    parser = Figures()
    trusted = "https://assets.super.so/site/images/block/diagram.png?width=800"
    parser.feed(
        f'<img alt="Diagram" src="{trusted}"><img alt="Logo" src="https://other.test/logo.png"><img alt="Figure" src="https://other.test/figure.png">'
    )
    assert parser.rows == [{"caption": "Diagram", "url": trusted}]


def test_named_lesson_never_uses_current_page_images(monkeypatch):
    from thinkific_tutor import lesson_visuals as module

    lesson = SimpleNamespace(
        source_key="agentic_ai_engineering",
        lesson_id="1",
        lesson_title="Lesson 12: Scope",
        content_urls=[],
    )
    asset = "https://assets.super.so/site/images/block/diagram.png"
    monkeypatch.setattr(
        module,
        "read_source",
        lambda url, limit: (
            f'<img alt="Whole system architecture" src="{asset}">'.encode()
        ),
    )
    answer, figures = lesson_visuals(
        "Show the architecture diagram from Lesson 0", lesson, ["Unrelated page figure"]
    )
    assert figures == [{"caption": "Whole system architecture", "url": asset}]
    assert "Lesson 0" in answer and module.INTRO in answer
