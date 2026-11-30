"""Find published figures for the current lesson without generating images."""

import re
from html.parser import HTMLParser

import requests

SUPER_HOSTS = {
    "agentic_ai_engineering": "agent-engineering.super.site",
    "full_stack_ai_engineering": "test-rag-site.super.site",
}
INTRO = "https://agent-engineering.super.site/lesson-0-build-a-research-and-writing-agent-with-mcp-1"
CAPABILITY = "I can retrieve existing course visuals, but I can’t generate new images."
VISUAL = r"(?:diagrams?|images?|figures?|visuals?|pictures?|illustrations?|flowcharts?|schematics?|screenshots?)"
REQUEST = r"(?:show|draw|make|create|generate|retrieve|find|see|display|give|link|want|need|provide|share|have|using|with|as|where|use|sketch|render|get)"


def wants_visual(query):
    text = query.lower().strip(" .?!")
    return bool(
        re.search(r"\b(?:visually|viasully|visualize|visualise)\b", text)
        or re.fullmatch(
            r"(?:an? |the )?(?:architecture |system |course )?"
            + VISUAL
            + r"(?: please)?",
            text,
        )
        or re.search(
            r"\b"
            + REQUEST
            + r"\b.{0,85}\b"
            + VISUAL
            + r"\b(?!\s+(?:model|encoder|embedding|generation|classification|recognition|processing))",
            text,
        )
        or re.search(r"\b(?:draw|sketch|show me)\b.{0,50}\barchitecture\b", text)
    )


class Figures(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows = []

    def handle_starttag(self, tag, attrs):
        if tag != "img":
            return
        image = dict(attrs)
        src = image.get("src") or ""
        label = (image.get("alt") or "").strip()
        if (
            len(label) > 3
            and label.lower() not in {"image", "logo"}
            and re.fullmatch(
                r"https://assets\.super\.so/[\w-]+/images/[\w-]+/[^\s<>]+", src
            )
            and len(self.rows) < 100
        ):
            self.rows.append({"caption": label[:300], "url": src})


def lesson_visuals(query, lesson, captions):
    figures = [
        {"caption": caption, "index": i}
        for i, caption in enumerate(captions)
        if caption.strip()
    ]
    host = SUPER_HOSTS.get(lesson.source_key)
    urls = (
        [INTRO]
        if host == SUPER_HOSTS["agentic_ai_engineering"]
        and lesson.lesson_id == "74998057"
        else []
    )
    for url in lesson.content_urls:
        if host and re.fullmatch(
            r"https://" + re.escape(host) + r"/[a-zA-Z0-9_-]+/?", url
        ):
            urls.append(url)
    for url in dict.fromkeys(urls):
        try:
            with requests.get(
                url, timeout=(2, 4), allow_redirects=False, stream=True
            ) as response:
                if (
                    response.status_code != 200
                    or "text/html" not in response.headers.get("Content-Type", "")
                ):
                    continue
                body = response.raw.read(3_000_001, decode_content=True)
                if len(body) > 3_000_000:
                    continue
            parser = Figures()
            parser.feed(body.decode("utf-8", errors="replace"))
            figures.extend(parser.rows)
            if parser.rows:
                break
        except requests.RequestException:
            continue
    generic = set(
        "show draw create generate make please image images figure figures diagram diagrams this lesson course want need existing would could about system".split()
    )
    words = set(re.findall(r"[a-z]{3,}", query.lower())) - generic

    def score(figure):
        caption = figure["caption"].lower()
        return len(words.intersection(re.findall(r"[a-z]{3,}", caption))) + (
            5 if "architecture" in words and "architecture" in caption else 0
        )

    ordered = sorted(figures, key=score, reverse=True)
    selected = []
    best = score(ordered[0]) if ordered else 0
    for figure in ordered:
        if score(figure) < best or len(selected) == 3:
            break
        if not any(f["caption"] == figure["caption"] for f in selected):
            selected.append(figure)
    if not selected:
        return (
            CAPABILITY + " I couldn’t retrieve a labeled figure from this lesson.",
            [],
        )
    answer = CAPABILITY + " Here’s what I found in this lesson:"
    if lesson.lesson_id == "74998057" and any(
        "whole multi-agent system" in f["caption"].lower() for f in selected
    ):
        answer += " The orchestrator calls the research agent through MCP. Its research feeds the writing workflow, which drafts, reviews and edits the article."
    for f in selected:
        answer += "\n\n" + f["caption"]
    return answer, selected
