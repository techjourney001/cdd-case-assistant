"""The search in the law. A small fake embedder stands in for the model, so these tests need no download."""
import json
import os

import numpy as np
import pytest

from case_assistant import knowledge, tools
from case_assistant.checks import check_answer
from case_assistant.embedding import Embedder
from case_assistant.knowledge import InMemory, Knowledge, PgVector, Words, combine, in_words_of_the_law, load_passages, words
from case_assistant.schemas import Answer, Statement
from case_assistant.tools import Toolbox

PASSAGES = load_passages()


@pytest.fixture(autouse=True)
def by_words(monkeypatch):
    """The same result with and without the downloaded model."""
    monkeypatch.setattr(tools, "load_knowledge", lambda: Knowledge(PASSAGES, None, None))


class FakeEmbedder:
    def __init__(self, position: int):
        self.position = position

    def question(self, _):
        return np.eye(len(PASSAGES), dtype=np.float32)[self.position]


def test_the_passages_and_their_vectors_belong_together():
    vectors = np.load(knowledge.KNOWLEDGE / "vectors.npy")
    assert vectors.shape == (len(PASSAGES), 384) and np.allclose(np.linalg.norm(vectors.astype(float), axis=1), 1, atol=0.01)
    assert len({p.id for p in PASSAGES}) == len(PASSAGES) and all(p.text and p.url.startswith("https://") for p in PASSAGES)


def test_words_keep_the_number_of_a_paragraph():
    assert words("What does regulation 33(6)(a) say on records?") == ["regulation", "33(6)(a)", "say", "record"]


def test_a_paragraph_is_found_by_its_number():
    assert Knowledge(PASSAGES, None, None).search("40(3)")[0].paragraph == "40(3)"


def test_words_of_an_analyst_become_words_of_the_law():
    assert "politically exposed person" in in_words_of_the_law("Is a politician allowed?")
    assert in_words_of_the_law("Is a tenant allowed?") == "Is a tenant allowed?"


def test_an_unknown_word_finds_nothing():
    assert Words(["one text"]).nearest("zebra", 5) == []


def test_a_passage_that_is_high_in_both_lists_comes_first():
    assert combine([[1, 2, 3], [4, 2, 5]])[0] == 2


def test_hybrid_uses_both_searches():
    target = next(n for n, p in enumerate(PASSAGES) if p.id == "86(1)")
    searched = Knowledge(PASSAGES, InMemory(np.eye(len(PASSAGES), dtype=np.float32)), FakeEmbedder(target))
    found = [p.paragraph for p in searched.search("40(3)")]
    assert searched.mode == "hybrid" and {"40(3)", "86(1)"} <= set(found[:3])


def test_without_the_model_the_words_are_used(monkeypatch):
    monkeypatch.setattr(Embedder, "available", staticmethod(lambda: False))
    knowledge.load_knowledge.cache_clear()
    assert knowledge.load_knowledge().mode == "words"
    knowledge.load_knowledge.cache_clear()


@pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="needs PostgreSQL with pgvector")
def test_postgresql_gives_the_same_passages_as_memory():
    vectors = np.load(knowledge.KNOWLEDGE / "vectors.npy").astype(np.float32)
    memory, store = InMemory(vectors), PgVector(vectors, os.environ["TEST_DATABASE_URL"])
    again = PgVector(vectors, os.environ["TEST_DATABASE_URL"])               # a second start does not write the table again
    for n in range(0, len(vectors), 40):
        assert store.nearest(vectors[n], 10) == memory.nearest(vectors[n], 10) == again.nearest(vectors[n], 10)


# ---------- The tool and its evidence ----------

@pytest.fixture
def toolbox(cases):
    return Toolbox(cases["CUS-000664"], cases)


def test_passages_become_evidence_and_keep_their_number(toolbox):
    first = json.loads(toolbox.call("search_regulations", {"query": "40(3)"}))["passages"]
    second = json.loads(toolbox.call("search_regulations", {"query": "40(3)"}))["passages"]
    assert first == second and first[0]["id"] == "R1" and first[0]["fact"].startswith("Regulation 40(3), Record-keeping")
    assert sum(e.kind == "regulation" for e in toolbox.evidence) == len(first)
    assert toolbox.calls[0]["found"]["R1"] == "Regulation 40(3)"


@pytest.mark.parametrize("text, wrong", [
    ("Regulation 40(3) demands five years.", None),
    ("Under regulation 40, the period is 5 years.", None),
    ("Under regulation 40(4), this can be longer than five years.", None),        # 40(3) refers to "paragraph (4)"
    ("Regulation 41(3) demands five years.", "regulation 41(3)"),
    ("Regulation 40(8) demands five years.", "regulation 40(8)"),
    ("Regulation 40(3) demands seven years.", "7"),
])
def test_an_answer_about_the_law_is_checked(toolbox, text, wrong):
    toolbox.call("search_regulations", {"query": "40(3)"})
    problems = check_answer(Answer(answered=True, statements=[Statement(text=text, evidence=["R1"])]), toolbox.evidence)
    assert (not problems) if wrong is None else any(wrong in p for p in problems)


def test_a_search_for_the_law_does_not_change_the_numbers_of_other_searches(toolbox):
    toolbox.call("search_regulations", {"query": "record keeping"})
    assert json.loads(toolbox.call("payment_totals", {"group_by": "month", "direction": None}))["id"] == "T1"
