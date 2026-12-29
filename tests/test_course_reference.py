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


@pytest.mark.parametrize("question,history", [
    ("Why did the Gemini example fail?", []),
    ("Can you explain why the Gemini example did not work?", []),
    ("This is unhelpful; what went wrong?", ["Why did the Gemini example fail?"]),
    ("Could you show me a Gemini example?", []),
    ("How does Gemini work in this notebook?", []),
    ("Which Gemini model is current?", []),
    ("Why is this FunctionAgent example wrong?", []),
    ("I still don't understand.", ["Where is the FunctionAgent example?"]),
    ("Where does the Gemini example fail?", []),
    ("Where is the problem with this Gemini example?", []),
    ("Where is the issue in the Gemini notebook?", []),
    ("Which notebook caused this Gemini error?", []),
    ("Which cell is incorrect in the Gemini example?", []),
    ("Which Gemini notebook triggers this error?", []),
    ("Pourquoi cet exemple Gemini ne marche-t-il pas ?", []),
    ("¿Por qué falla este ejemplo de Gemini?", []),
    ("Warum ist dieses Gemini-Beispiel fehlgeschlagen?", []),
])
def test_explanation_and_frustration_do_not_redirect_to_notebook(question, history):
    assert ref.reference_answer(question, "full_stack_ai_engineering", history) is None


@pytest.mark.parametrize("question", [
    "Where is the FunctionAgent example?",
    "Which notebook builds a FunctionAgent?",
    "Can I find the FunctionAgent notebook?",
    "Can you link to FunctionAgent?",
])
def test_explicit_notebook_location_retains_fast_path(question):
    answer, links = ref.reference_answer(question, "full_stack_ai_engineering", [])
    assert "Create the FunctionAgent" in answer
    assert ref.ROUTER == links[0]["url"]


def test_only_explicit_referential_location_uses_history():
    answer, links = ref.reference_answer(
        "Where is it?", "full_stack_ai_engineering", ["I mean the FunctionAgent example."]
    )
    assert "FunctionAgent" in answer
    assert ref.ROUTER == links[0]["url"]
    for question in ("Where is that notebook?", "Which notebook is it in?"):
        answer, links = ref.reference_answer(question, "full_stack_ai_engineering", ["I mean the FunctionAgent example."])
        assert "FunctionAgent" in answer
        assert ref.ROUTER == links[0]["url"]
    assert ref.reference_answer(
        "Where is it?", "llm_primer", ["I mean the FunctionAgent example."]
    ) is None


def test_new_location_not_overridden_by_previous_symbols():
    question = "Where is RouterQueryEngine?"
    expected = ref.reference_answer(question, "full_stack_ai_engineering", [])
    actual = ref.reference_answer(question, "full_stack_ai_engineering", ["Where is the FunctionAgent example?"])
    assert expected is not None and actual == expected
