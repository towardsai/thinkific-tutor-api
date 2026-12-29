"""Course-wide example lookup and bounded live search of first-party documentation."""
import json
import math
import re
import time
from functools import lru_cache
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote, urljoin, urlsplit

import requests

DATA = Path(__file__).with_name("course_resources")
PUBLISHERS = json.loads((DATA / "publishers.json").read_text())
BOOKS = json.loads((DATA / "notebooks.json").read_text())
GAP = ("This might not be discussed in the course. Feel free to leave a comment "
       "in the forum on this lesson page, and our team will reply within 48 hours.")
ROUTER = "https://test-rag-site.super.site/adding-question-validation-and-routing-to-the-system-prompt"
REGISTRY = "https://registry.modelcontextprotocol.io/"
STOP = set("a an are as at be by can do does for from how i in into is it me of official on or page show that the their this to use using what where which with you docs documentation find about".split())


def terms(text):
    return set(re.findall(r"[a-z0-9_]{2,}", text.casefold())) - STOP


def wants_course_resource_location(query):
    """Only bypass retrieval for explicit location requests, not explanations."""
    if re.search(
        r"\b(?:why|explain|clarify|unhelpful|not helpful|not clear|unclear|"
        r"what (?:went wrong|failed|happened)|what (?:is|are|was|were) wrong|"
        r"where\s+(?:is|are|was|were)\s+(?:(?:the|this|that|my|our|a)\s+)?"
        r"(?:problem|issue|error|mistake|bug|failure)|"
        r"(?:where|which|what|how|find)\b[^?!.]{0,90}\b(?:failed|fails|broke|breaks|"
        r"incorrect|wrong|buggy|not working|doesn.t work|didn.t work|"
        r"(?:caused|causes|triggered|triggers|produced|produces)\b[^?!.]{0,50}\b"
        r"(?:error|issue|problem|failure))|"
        r"where (?:does|did) .{0,70}(?:fail|break)|still (?:confused|don.t understand))\b",
        query, re.I,
    ):
        return False
    return bool(re.search(
        r"\b(?:where\s+(?:(?:can|could|should|do|would)\s+(?:i|we)\s+"
        r"(?:find|locate|see|access|open|look)|is|are|was|were)|"
        r"which\s+(?:notebook|lesson|file|cell|page|chapter)|"
        r"(?:find|locate|open)\b[^?!.]{0,90}\b(?:example|notebook|lesson|file|cell)|"
        r"show\s+me\s+(?:where|(?:the|a|this|that)\s+(?:notebook|file|cell))|"
        r"link\s+(?:to|for|me\s+to)|(?:give|send|share)\b[^?!.]{0,50}\blink)\b",
        query, re.I,
    ))


def notebook_answer(query, source, *, intent_query=None):
    if source != "full_stack_ai_engineering" or not wants_course_resource_location(
        query if intent_query is None else intent_query
    ):
        return None
    words = terms(query)
    hits = []
    for path, cells in BOOKS["notebooks"].items():
        for number, symbols, comments in cells:
            matched = [s for s in symbols if s.lower() in words]
            if matched:
                heading = next((c for c in comments if any(s.lower() in c.lower() for s in matched)), "")
                score = (len(matched), bool(heading), len(words & terms(path)))
                hits.append((score, path, number, ", ".join(matched), heading))
    if not hits:
        return None
    _, path, number, symbol, heading = sorted(hits, key=lambda h: h[0], reverse=True)[0]
    url = f"https://github.com/towardsai/ai-tutor-rag-system/blob/{BOOKS['revision']}/{quote(path)}"
    title = Path(path).stem.replace("_", " ")
    location = f"the **{heading}** code cell" if heading else f"cell {number} (counting from the top)"
    answer = f"Open [{title}]({url}) and search for `{symbol}` in {location}."
    links = [{"title": title, "url": url}]
    if path == "notebooks/13-Adding_Router.ipynb":
        answer = f"In Full Stack AI Engineering, open [Adding Question Validation and Routing]({ROUTER}). " + answer
        links.insert(0, {"title": "Adding Question Validation and Routing", "url": ROUTER})
        if symbol == "FunctionAgent" and heading == "Create the FunctionAgent":
            answer += " It passes ai_tutor_knowledge_tool and llm_tool to FunctionAgent, then calls await agent.run(query)."
    return answer, links


def tokenizer_answer(query, history):
    model_pattern = r"\b(gpt-[a-z0-9.-]+|o[134](?:-mini)?)\b"
    if not re.search(r"first token", query, re.I):
        if not (history and re.search(r"first token", history[-1], re.I)
                and re.search(model_pattern, query, re.I)):
            return None
        query += " " + history[-1]
    import tiktoken
    model = re.search(model_pattern, query + " " + " ".join(reversed(history)), re.I)
    literal = re.search(r"""["“`']([^"”`']{1,300})["”`']""", query)
    if model and literal:
        try:
            name = model.group().lower()
            if name not in tiktoken.model.MODEL_TO_ENCODING:
                raise KeyError(name)
            enc = tiktoken.encoding_for_model(name)
            token = enc.encode_ordinary(literal[1])[0]
            value = enc.decode_single_token_bytes(token)
            return (f"For the exact text {literal[1]!r} with {name}, its {enc.name} tokenizer "
                    f"returns first token ID **{token}**, with bytes `{value!r}`. Leading spaces can change it.",
                    [{"title": "OpenAI tiktoken", "url": "https://github.com/openai/tiktoken"}])
        except (KeyError, OSError, requests.RequestException):
            return (f"I couldn’t verify the tokenizer for {model.group()}. " + GAP, [])
    if literal and re.search(r"\b(claude|gemini|llama|mistral|deepseek)\b", query, re.I):
        return ("I can’t verify the first token for that model here. " + GAP, [])
    return ("Which model and exact text are you tokenizing? Put the text in backticks, including any leading space. "
            "The first token depends on both. I can give an exact ID when I can run the matching tokenizer.", [])


def approved(url, roots):
    try:
        u = urlsplit(url)
        return (u.scheme == "https" and not u.username and not u.password and u.port in (443, None)
                and not re.search(r"%|\\|(?:^|/)\.\.(?:/|$)", u.path)
                and any(u.hostname == urlsplit(r).hostname and (u.path.rstrip("/") + "/").startswith(urlsplit(r).path)
                        for r in roots))
    except ValueError:
        return False


class PageText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.skip = 0
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "nav", "footer"):
            self.skip += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style", "nav", "footer"):
            self.skip = max(0, self.skip - 1)

    def handle_data(self, data):
        if not self.skip and data.strip():
            self.parts.append(data.strip())


@lru_cache(maxsize=256)
def fetch(url, root, hour):
    for _ in range(3):
        if not approved(url, [root]):
            return "", ""
        try:
            with requests.get(url, stream=True, timeout=(2, 4), allow_redirects=False) as r:
                if r.is_redirect:
                    url = urljoin(url, r.headers["Location"])
                    continue
                r.raise_for_status()
                buf = bytearray()
                for block in r.iter_content(16384):
                    buf.extend(block)
                    if len(buf) >= 320000:
                        break
                return url, buf.decode("utf-8", "replace")
        except (requests.RequestException, KeyError):
            break
    return "", ""


def _publisher_roots(query):
    return [roots for aliases, roots in PUBLISHERS.items()
            if any(re.search(r"(?<!\w)" + re.escape(a) + r"(?!\w)", query, re.I)
                   for a in aliases.split("|"))]


def official_evidence(query, documents):
    """Search current official documentation indexes plus official links cited in class."""
    matched = _publisher_roots(query)
    return "\n\n".join(filter(None, (_search_publisher(query, documents, roots) for roots in matched[:2])))


def _search_publisher(query, documents, roots):
    words = terms(query)
    root = roots[0]
    candidates = set()
    for doc in documents:
        for url in re.findall(r'https://[^\s<>"\]\)]+', doc.content):
            if approved(url, roots):
                candidates.add(url.split("#")[0].split("?")[0])
    hour = int(time.time() // 3600)
    def extract(listing):
        return {unescape(url) for url in re.findall(r'https://[^\s<>"\]\)]+', listing)
                if approved(url, roots)}

    _, listing = fetch(urljoin(root, "llms.txt"), root, hour)
    candidates.update(extract(listing))
    indexes = {u for u in candidates if u.endswith(".txt")}
    descriptions = {u: line for line in listing.splitlines() for u in extract(line)}
    if indexes:
        best_index = max(sorted(indexes), key=lambda u: (
            len(words & terms(descriptions[u])), "python" in u, -len(u)))
        _, nested = fetch(best_index, root, hour)
        candidates.update(extract(nested))
        for line in nested.splitlines():
            for u in extract(line):
                descriptions[u] = line
    if not candidates - indexes:
        _, sitemap = fetch(urljoin(root, "sitemap.xml"), root, hour)
        candidates.update(extract(sitemap))
    candidates = {u for u in candidates if not u.endswith((".txt", ".xml", ".json"))}
    # Project names occur on almost every page. Weight distinctive terms
    # higher so a matching API or feature wins over generic navigation.
    page_terms = {u: words & terms(urlsplit(u).path + " " + descriptions.get(u, "")) for u in candidates}
    weights = {w: math.log1p(len(candidates) / (1 + sum(w in v for v in page_terms.values()))) for w in words}
    ranked = sorted(candidates, key=lambda u: (
        -sum(weights[w] for w in page_terms[u]),
        -len(words & terms(urlsplit(u).path)), len(u), u))
    for url in list(dict.fromkeys(ranked[:2] + [root])):
        base = next(r for r in roots if approved(url, [r]))
        target, body = fetch(url, base, hour)
        if not body:
            continue
        body = re.sub(r"^---.*?^---\s*", "", body, count=1, flags=re.S | re.M)
        parser = PageText()
        parser.feed(body)
        content = " ".join(parser.parts)
        chunks = [content[i:i+1400] for i in range(0, len(content), 1200)]
        best = sorted(chunks, key=lambda c: len(words & terms(c)), reverse=True)[:2]
        if best and any(words & terms(s) for s in best):
            return f"Official external documentation: {target}\n" + "\n".join(best)
    return ""


def reference_answer(query, source, history):
    result = notebook_answer(query, source)
    # Only borrow history for an explicit, referential location request. Prefer
    # the current question's symbols, never revive a stale answer on frustration.
    if (not result and history and wants_course_resource_location(query)
            and re.search(r"\b(?:it|this|that|the (?:example|notebook|lesson|file|cell))\b", query, re.I)):
        result = notebook_answer(query + " " + history[-1], source, intent_query=query)
    result = result or tokenizer_answer(query, history)
    if result:
        return result
    if re.search(r"\bMCP\b|model context protocol", query, re.I) and re.search(
        r"discover|directory|directories|registry|where.{0,30}(find|look)|list of.{0,15}servers", query, re.I
    ):
        return (f"Search the [official MCP Registry]({REGISTRY}) by server name. "
                "A listing helps you discover a server. Before connecting it, check the publisher, "
                "source repository, and the permissions and data access it requests.",
                [{"title": "Official MCP Registry", "url": REGISTRY}])
    return None
