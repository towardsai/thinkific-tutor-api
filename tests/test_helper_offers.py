from __future__ import annotations

import json
from urllib.parse import urlparse

import pytest

from thinkific_tutor import helper_llm as llm
from thinkific_tutor.academy_hosts import ACADEMY_HOSTS
from thinkific_tutor.helper_catalog import HELPER_DATA_DIR, pages, retrieve

CURRENT_COM_URLS = {
    "https://towardsai.com/",
    "https://towardsai.com/academy/",
    "https://towardsai.com/academy/full-stack-ai-engineering/",
    "https://towardsai.com/academy/agent-engineering/",
    "https://towardsai.com/academy/llm-primer/",
    "https://towardsai.com/academy/python-for-ai-engineering/",
    "https://towardsai.com/academy/ai-for-work/",
    "https://towardsai.com/academy/building-llms-for-production/",
    "https://towardsai.com/academy/bundles/",
    "https://towardsai.com/academy/mentorship/",
    "https://towardsai.com/academy/about/",
    "https://towardsai.com/academy/contact/",
    "https://towardsai.com/contribute/",
    "https://towardsai.com/enterprise/software-developer-to-ai-engineer/",
    "https://towardsai.com/enterprise/agentic-developer-conversion/",
    "https://towardsai.com/academy/affiliate/",
    "https://towardsai.com/academy/agent-engineering-free-preview/",
    "https://towardsai.com/academy/full-stack-ai-engineering-free-preview/",
    "https://towardsai.com/academy/book/",
    "https://towardsai.com/academy/bundles/get-it-all/",
    (
        "https://towardsai.com/academy/bundles/"
        "from-coding-novice-to-advanced-llm-developer/"
    ),
    (
        "https://towardsai.com/academy/bundles/"
        "10-hour-crash-course-into-llm-developer-expert/"
    ),
    "https://towardsai.com/enterpriseenablement/",
    "https://towardsai.com/valuecreation/",
    "https://towardsai.com/valuecreation/careers/",
    "https://towardsai.com/valuecreation/deployment-strategist/",
    "https://towardsai.com/valuecreation/junior-ai-engineer/",
    "https://towardsai.com/valuecreation/senior-ai-engineer/",
    "https://towardsai.com/theaitastegap/",
    "https://towardsai.com/webinars/agentengineering/",
}


def _catalog(name: str) -> dict:
    return json.loads((HELPER_DATA_DIR / name).read_text())


def _page_text(url: str) -> str:
    matching = [page for page in pages() if page["url"] == url]
    assert len(matching) == 1, f"expected one active canonical page for {url}"
    return matching[0]["text"].lower()


def test_live_refresh_scans_every_current_towardsai_com_page() -> None:
    catalog = _catalog("towardsai_com_pages.json")

    # Legitimate sitemap additions must not block a catalog refresh.
    discovered_urls = {page["discovered_url"] for page in catalog["pages"]}
    assert CURRENT_COM_URLS <= discovered_urls
    assert CURRENT_COM_URLS <= {page["url"] for page in catalog["pages"]}
    assert len(discovered_urls) == len(catalog["pages"])
    assert catalog["status_counts"] == {
        "excluded": 3,
        "included": len(catalog["pages"]) - 3,
    }
    excluded_urls = {
        page["url"] for page in catalog["pages"] if not page["retrieval_eligible"]
    }
    assert excluded_urls == {
        "https://towardsai.com/",
        "https://towardsai.com/academy/",
        "https://towardsai.com/academy/bundles/",
    }


def test_academy_refresh_scans_sitemap_and_excludes_unsafe_pages() -> None:
    catalog = _catalog("pages.json")
    academy_pages = [
        page
        for page in catalog["pages"]
        if urlparse(page["discovered_url"]).hostname in ACADEMY_HOSTS
    ]
    excluded_paths = {
        urlparse(page["discovered_url"]).path.rstrip("/") or "/"
        for page in academy_pages
        if not page["retrieval_eligible"]
    }

    assert len(academy_pages) >= 28
    assert {
        "/",
        "/pages/agent-course-landing-page",
        "/pages/towards-ai-insider",
        "/pages/agent-course-new-page-cro",
        "/pages/webinar",
        "/pages/new-home-page",
        "/pages/landing-page-free-email-course",
        "/pages/choose-your-course",
        "/collections",
        "/collections/products",
        "/collections/developers",
        "/collections/professionals",
        "/pages/free-resources",
    } <= excluded_paths
    assert not any(
        page["retrieval_eligible"]
        for page in catalog["pages"]
        if page["authority"] == "curated_external"
    )


def test_every_evidence_page_has_fresh_provenance_and_real_chunks() -> None:
    for filename in ("towardsai_com_pages.json", "pages.json"):
        for page in _catalog(filename)["pages"]:
            if not page["retrieval_eligible"]:
                continue
            assert page["status"] == "included"
            assert page["fetched_at"]
            assert len(page["content_hash"]) == 64
            assert page["http_status"] == 200
            assert page["chunks"]
            assert all(chunk["chunk_id"] and chunk["text"] for chunk in page["chunks"])
            assert all(len(chunk["text"]) <= 1800 for chunk in page["chunks"])


@pytest.mark.parametrize(
    ("url", "facts"),
    [
        (
            "https://towardsai.com/academy/full-stack-ai-engineering/",
            ("$499 one-time", "92 lessons", "60+ hrs"),
        ),
        (
            "https://towardsai.com/academy/agent-engineering/",
            ("$499 one-time", "37 lessons", "two production agents"),
        ),
        (
            "https://towardsai.com/academy/llm-primer/",
            ("$199 one-time", "5 in-depth 2-hour video sessions"),
        ),
        (
            "https://towardsai.com/academy/python-for-ai-engineering/",
            ("$149 one-time", "38 lessons", "complete beginners welcome"),
        ),
        (
            "https://towardsai.com/academy/ai-for-work/",
            ("$399 one-time", "98 lessons", "no code required"),
        ),
        (
            "https://towardsai.com/academy/building-llms-for-production/",
            ("$29.99", "470-page", "84 lessons"),
        ),
        (
            "https://towardsai.com/academy/mentorship/",
            (
                "10-hour ai engineering fundamentals video course",
                "included from day one",
                "25% off, always",
                "while your mentorship is active",
                "remaining $100 fee",
            ),
        ),
        (
            "https://towardsai.com/academy/bundles/get-it-all/",
            ("6 products in the bundle", "$1,774.99 combined price"),
        ),
        (
            (
                "https://towardsai.com/academy/bundles/"
                "from-coding-novice-to-advanced-llm-developer/"
            ),
            ("$749 bundle price, was $876.99", "4 products"),
        ),
        (
            (
                "https://towardsai.com/academy/bundles/"
                "10-hour-crash-course-into-llm-developer-expert/"
            ),
            ("$1,098 bundle price, was $1,226.99", "4 products"),
        ),
        (
            "https://towardsai.com/academy/agent-engineering-free-preview/",
            ("free preview · 7 full lessons",),
        ),
        (
            "https://towardsai.com/academy/full-stack-ai-engineering-free-preview/",
            ("free preview lessons · no card required", "instant access"),
        ),
    ],
)
def test_current_course_and_bundle_facts_are_present(
    url: str, facts: tuple[str, ...]
) -> None:
    text = _page_text(url)

    for fact in facts:
        assert fact in text


@pytest.mark.parametrize(
    ("query", "expected_url"),
    [
        (
            "What is included in the Full Stack AI Engineering course and what does it cost?",
            "https://towardsai.com/academy/full-stack-ai-engineering/",
        ),
        (
            "How many lessons and what price is the Agent Engineering course?",
            "https://towardsai.com/academy/agent-engineering/",
        ),
        (
            "What is the 10-Hour LLM Fundamentals course price?",
            "https://towardsai.com/academy/llm-primer/",
        ),
        (
            "Is Beginner Python for AI Engineering for non-coders?",
            "https://towardsai.com/academy/python-for-ai-engineering/",
        ),
        (
            "What is Master AI for Work for professionals?",
            "https://towardsai.com/academy/ai-for-work/",
        ),
        (
            "What is the Building LLMs for Production course and ebook?",
            "https://towardsai.com/academy/building-llms-for-production/",
        ),
        (
            "Where are the Building LLMs book companion resources?",
            "https://towardsai.com/academy/book/",
        ),
        (
            "What course is included in mentorship?",
            "https://towardsai.com/academy/mentorship/",
        ),
        (
            "What does the Get It All bundle include?",
            "https://towardsai.com/academy/bundles/get-it-all/",
        ),
        (
            "What is in the From Non-Coder to AI Engineer bundle?",
            (
                "https://towardsai.com/academy/bundles/"
                "from-coding-novice-to-advanced-llm-developer/"
            ),
        ),
        (
            "What is in the From Developer to Advanced AI Engineer bundle?",
            (
                "https://towardsai.com/academy/bundles/"
                "10-hour-crash-course-into-llm-developer-expert/"
            ),
        ),
        (
            "How many Full Stack free preview lessons are there?",
            "https://towardsai.com/academy/full-stack-ai-engineering-free-preview/",
        ),
        (
            "How many Agent Engineering free preview lessons are there?",
            "https://towardsai.com/academy/agent-engineering-free-preview/",
        ),
        (
            "Where is the free Agent Engineering webinar?",
            "https://towardsai.com/webinars/agentengineering/",
        ),
        (
            "Where can I get the free agents cheatsheet?",
            (
                "https://academy.towardsai.net/products/"
                "digital_downloads/agents-cheatsheet"
            ),
        ),
        (
            "Where can I get the Anti-Slop Framework?",
            (
                "https://academy.towardsai.net/products/"
                "digital_downloads/anti-slop-framework"
            ),
        ),
        (
            "What enterprise AI enablement and training do you offer?",
            "https://towardsai.com/enterpriseenablement/",
        ),
        (
            "Can you convert software developers into AI engineers?",
            ("https://towardsai.com/enterprise/software-developer-to-ai-engineer/"),
        ),
        (
            "Do you offer Claude Code and Codex training?",
            ("https://towardsai.com/enterprise/agentic-developer-conversion/"),
        ),
        (
            "Do you do AI deployment value creation consulting?",
            "https://towardsai.com/valuecreation/",
        ),
    ],
)
def test_every_current_offer_routes_to_its_canonical_page(
    query: str, expected_url: str
) -> None:
    selected = retrieve(query)

    assert selected, query
    assert selected[0]["url"] in {
        expected_url,
        expected_url.replace(
            "https://academy.towardsai.net/", "https://academy.towardsai.com/", 1
        ),
    }


def test_canonical_offer_pages_suppress_lower_authority_mirrors() -> None:
    com_offer_ids = {
        page["offer_id"]
        for page in _catalog("towardsai_com_pages.json")["pages"]
        if page.get("offer_id")
    }

    for page in pages():
        if page.get("offer_id") in com_offer_ids:
            assert page["authority"] == "official_site"


def test_mentorship_incident_is_answered_only_from_exact_current_evidence() -> None:
    selected = retrieve(
        "The chatbot mentioned access to 2 courses of our choice as part of "
        "mentorship. Is that true?",
        current_url="https://towardsai.com/academy/mentorship/",
    )

    assert selected[0]["url"] == "https://towardsai.com/academy/mentorship/"
    offer = next(
        chunk for chunk in selected
        if chunk["url"] == "https://towardsai.com/academy/mentorship/"
        and "Included from day one" in chunk["text"]
    )
    quote = (
        "10-hour AI Engineering Fundamentals video course Five in-depth 2-hour video "
        "sessions, from a basic prompt to a full production rollout $199 "
        "Included from day one"
    )
    claim = f"{quote}."
    raw = json.dumps(
        {
            "status": "answered",
            "claims": [
                {
                    "text": claim,
                    "chunk_id": offer["chunk_id"],
                    "quote": quote,
                }
            ],
        }
    )

    result = llm.validate_grounded_result(raw, selected)

    assert result.is_answered
    assert result.answer == claim
    assert "two courses" not in result.answer.lower()


def test_regular_mentorship_cancellation_returns_exact_access_terms() -> None:
    selected = retrieve(
        "If I cancel mentorship can I keep the course for life or do I lose access?",
        current_url="https://towardsai.com/academy/mentorship/",
    )

    assert selected[0]["url"] == "https://towardsai.com/academy/mentorship/"
    assert "While your mentorship is active" in selected[0]["text"]
    assert "keep access for life by paying only the remaining $100 fee" in selected[0]["text"]
    assert "all 5 courses" not in selected[0]["text"].lower()
    assert all(chunk["url"] != "https://towardsai.com/academy/holiday/" for chunk in selected)
    switched = retrieve(
        "What is the holiday sale?\nWhat about regular monthly mentorship course access?",
        current_url="https://towardsai.com/academy/holiday/",
    )
    assert switched[0]["url"] == "https://towardsai.com/academy/mentorship/"
    assert all(chunk["url"] != "https://towardsai.com/academy/holiday/" for chunk in switched)
    neutral = retrieve(
        "What is the holiday sale?\nWhat about regular monthly mentorship course access?\nCan I cancel and keep the course?",
        current_url="https://towardsai.com/academy/holiday/",
    )
    assert neutral[0]["url"] == "https://towardsai.com/academy/mentorship/"
    assert all(chunk["url"] != "https://towardsai.com/academy/holiday/" for chunk in neutral)


def test_holiday_mentorship_offer_evidence_is_distinct_from_regular_membership() -> None:
    from datetime import UTC, datetime

    # Exercise the expiry guard deterministically. After the campaign expires,
    # a scheduled refresh is allowed to remove the retired campaign page.
    query = "What does the holiday $899 mentorship bundle include?"
    url = "https://towardsai.com/academy/holiday/"
    deadline = datetime(2027, 1, 11, 5, tzinfo=UTC)
    assert not retrieve(query, current_url=url, instant=deadline)
    if datetime.now(UTC) >= deadline:
        return

    selected = retrieve(query, current_url=url, instant=datetime(2026, 12, 25, tzinfo=UTC))
    assert selected[0]["url"] == url
    assert any("all 5 courses" in chunk["text"].lower() for chunk in selected)
    assert all(chunk["url"] != "https://towardsai.com/academy/mentorship/" for chunk in selected)
    # The HTML catalog also captures hidden post-expiry and order confirmation
    # UI. Those chunks must never be treated as active offer evidence.
    all_selected = retrieve(
        "holiday course upgrade pay the difference $884",
        current_url=url, instant=datetime(2026, 12, 25, tzinfo=UTC), limit=20,
    )
    assert all_selected
    assert any("pay only the difference: $884" in chunk["text"] for chunk in all_selected)
    for chunk in all_selected:
        assert "the holiday offers have ended" not in chunk["text"].lower()
        assert "order confirmed" not in chunk["text"].lower()
        assert "thank you for your order" not in chunk["text"].lower()


def test_holiday_evidence_unavailable_does_not_fall_back_to_regular_prices(monkeypatch) -> None:
    from datetime import UTC, datetime
    from thinkific_tutor import helper_catalog

    regular_only = tuple(
        chunk for chunk in helper_catalog.chunks()
        if chunk["url"] != "https://towardsai.com/academy/holiday/"
    )
    monkeypatch.setattr(helper_catalog, "chunks", lambda: regular_only)
    assert not retrieve(
        "What does the holiday mentorship bundle include?",
        current_url="https://towardsai.com/academy/holiday/",
        instant=datetime(2026, 12, 25, tzinfo=UTC),
    )


def test_no_active_chunk_contains_the_retired_two_course_offer() -> None:
    retired_phrases = (
        "two courses included",
        "pick one from these options",
        "ai coding: a fixed course",
    )
    active_text = "\n".join(
        chunk["text"] for page in pages() for chunk in page["chunks"]
    ).lower()

    assert not any(phrase in active_text for phrase in retired_phrases)
    assert not any(
        page["url"] == "https://towardsai.com/academy/membership/" for page in pages()
    )


def test_stale_academy_summaries_are_not_retrieval_evidence() -> None:
    blocked_urls = {
        "https://towardsai.com/",
        "https://towardsai.com/academy/",
        "https://towardsai.com/academy/bundles/",
    }
    for host in ACADEMY_HOSTS:
        blocked_urls.update(
            f"https://{host}{path}"
            for path in (
                "/collections",
                "/collections/products",
                "/collections/developers",
                "/collections/professionals",
                "/pages/free-resources",
            )
        )
    active_pages = pages()
    active_urls = {page["url"] for page in active_pages}
    active_text = "\n".join(page["text"] for page in active_pages).lower()

    assert blocked_urls.isdisjoint(active_urls)
    assert "124 lessons" not in active_text
    assert "free resources from 8-hour llm primer" not in active_text
    assert "465-page reference" not in active_text


def test_navigation_and_announcement_boilerplate_is_not_evidence() -> None:
    active_text = "\n".join(page["text"] for page in pages()).lower()

    assert "new: towards ai mentorship" not in active_text
    assert "skip to main content" not in active_text
    assert "toggle menu" not in active_text


@pytest.mark.parametrize(
    ("query", "expected_url", "retired_fact"),
    [
        (
            "How many lessons are in Full Stack AI Engineering?",
            "https://towardsai.com/academy/full-stack-ai-engineering/",
            "124 lessons",
        ),
        (
            "How many lessons are in Agent Engineering?",
            "https://towardsai.com/academy/agent-engineering/",
            "50 lessons",
        ),
        (
            "Do you have an 8-hour LLM Primer?",
            "https://towardsai.com/academy/llm-primer/",
            "8-hour llm primer",
        ),
    ],
)
def test_named_offer_queries_use_current_canonical_evidence(
    query: str, expected_url: str, retired_fact: str
) -> None:
    selected = retrieve(query)

    assert selected
    assert selected[0]["url"] == expected_url
    assert retired_fact not in "\n".join(page["text"] for page in selected).lower()
