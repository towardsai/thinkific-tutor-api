import pytest

from thinkific_tutor import course_reference as ref


@pytest.mark.parametrize("question", [
    "Where is the FunctionAgent example?", "Which notebook builds a FunctionAgent?",
])
def test_cross_lesson_example(question):
    answer, links = ref.reference_answer(question, "full_stack_ai_engineering", [])
    assert "Create the FunctionAgent" in answer
    assert "agent.run(query)" in answer
    assert ref.ROUTER == links[0]["url"]


def test_different_symbol_and_scope():
    assert ref.notebook_answer("Where is RouterQueryEngine?", "full_stack_ai_engineering")
    assert not ref.notebook_answer("Where is FunctionAgent?", "llm_primer")


def test_scope_and_redirect(monkeypatch):
    root = "https://docs.langchain.com/"
    for url in ("https://docs.langchain.com.evil.org/", "https://evil.org/", "https://docs.langchain.com:999/"):
        assert not ref.approved(url, [root])
    assert not ref.approved("https://huggingface.co/random", ["https://huggingface.co/docs/"])


def test_search_reads_result(monkeypatch):
    root = "https://docs.langchain.com/"
    page = root + "checkpointers"
    pages = {root + "llms.txt": f"[Checkpointers]({page})", page: "Checkpointers persist LangGraph state."}
    monkeypatch.setattr(ref, "fetch", lambda url, *_: (url, pages.get(url, "")))
    assert page in ref.official_evidence("How do LangGraph checkpointers work?", [])
    assert ref.official_evidence("What is my learner account balance?", []) == ""


def test_token_clarification_and_registry():
    assert "Which model" in ref.tokenizer_answer('first token of "how"?', [])[0]
    answer, links = ref.reference_answer("Where do I discover MCP servers?", "llm_primer", [])
    assert links[0]["url"] == ref.REGISTRY and "permissions" in answer
