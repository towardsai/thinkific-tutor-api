"""Find published figures for the current lesson without generating images."""

import re
import xml.etree.ElementTree as ET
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


def read_source(url, max_bytes):
    try:
        with requests.get(
            url, timeout=(2, 4), allow_redirects=False, stream=True
        ) as response:
            if response.status_code != 200:
                return b""
            data = bytearray()
            for block in response.iter_content(65536):
                data.extend(block)
                if len(data) > max_bytes:
                    return b""
            return bytes(data)
    except requests.RequestException:
        return b""


def numbered_lesson_urls(host, number):
    if not host:
        return []
    if host == SUPER_HOSTS["agentic_ai_engineering"] and number == "0":
        return [INTRO]
    try:
        sitemap = ET.fromstring(read_source(f"https://{host}/sitemap.xml", 1_000_000))
    except ET.ParseError:
        return []
    pattern = rf"https://{re.escape(host)}/lesson-{number}-[a-z0-9-]+/?"
    return [
        node.text
        for node in sitemap.findall(".//{*}loc")
        if node.text and re.fullmatch(pattern, node.text)
    ][:3]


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
    requested = re.search(r"\blesson\s*#?\s*(\d{1,3})\b", query, re.I)
    other = requested and not re.search(
        rf"\blesson\s*0*{requested[1]}\b", lesson.lesson_title, re.I
    )
    where = f"Lesson {requested[1]}" if other else "this lesson"
    if other:
        figures = []
        urls = numbered_lesson_urls(host, requested[1])
    source_url = None
    for url in dict.fromkeys(urls[:3]):
        parser = Figures()
        parser.feed(read_source(url, 3_000_000).decode("utf-8", errors="replace"))
        if parser.rows:
            figures.extend(parser.rows)
            source_url = url
            break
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
            CAPABILITY
            + f" I couldn’t retrieve a labeled figure from {where}."
            + (
                " Open that lesson and ask again so I can check its visible figures."
                if other
                else ""
            ),
            [],
        )
    answer = CAPABILITY + f" Here’s what I found in {where}:"
    if lesson.lesson_id == "74998057" and any(
        "whole multi-agent system" in f["caption"].lower() for f in selected
    ):
        answer += " The orchestrator calls the research agent through MCP. Its research feeds the writing workflow, which drafts, reviews and edits the article."
    for f in selected:
        answer += "\n\n" + f["caption"]
    if source_url and any("url" in f for f in selected):
        answer += f"\n\n[Open the source lesson]({source_url})"
    return answer, selected
