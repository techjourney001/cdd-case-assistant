"""Does the search find the right paragraph of the law? No language model is used, so it is free and repeatable.

    python evals/retrieval.py

The questions are written in the words of an analyst, and the paragraphs that answer them were chosen by reading the law.
The search was improved with the development questions only. The test questions show how good it is on questions that it was
not adjusted to. A question counts as found if one of its paragraphs is among the first results.
"""
from __future__ import annotations

import json
from pathlib import Path

from case_assistant.knowledge import CANDIDATES, RESULTS, load_knowledge

HERE = Path(__file__).parent


def measure(knowledge, questions: list[dict], mode: str) -> dict:
    places = []
    for q in questions:
        found = [p.paragraph for p in knowledge.search(q["question"], CANDIDATES, mode)]
        places.append(next((n for n, p in enumerate(found, start=1) if p in q["paragraphs"]), None))
    share = {f"found_in_first_{k}": sum(p is not None and p <= k for p in places) for k in (1, 3, 5, RESULTS)}
    return {**share, "mean_reciprocal_rank": round(sum(1 / p for p in places if p) / len(places), 3),
            f"not_in_first_{RESULTS}": [{"question": q["question"], "expected": q["paragraphs"], "place": p}
                               for q, p in zip(questions, places, strict=True) if p is None or p > RESULTS]}


def main() -> None:
    sets = json.loads((HERE / "regulation_questions.json").read_text(encoding="utf-8"))
    del sets["not_in_the_law"]                 # for evals/run.py: only a language model can say that there is no answer
    knowledge = load_knowledge()
    known = {p.paragraph for p in knowledge.passages}
    wrong = [p for questions in sets.values() for q in questions for p in q["paragraphs"] if p not in known]
    if wrong:
        raise SystemExit(f"These paragraphs do not exist: {wrong}")
    if knowledge.mode != "hybrid":
        raise SystemExit("The embedding model is missing: python -m case_assistant.embedding")
    result: dict = {"passages": len(knowledge.passages)}
    # A question that names its paragraph, for every tenth paragraph of the law
    sets["by_number"] = [{"question": f"What does regulation {p} say?", "paragraphs": [p]} for p in sorted(known)[::10]]
    for name, questions in sets.items():
        result[name] = {"questions": len(questions)}
        for mode in ("words", "vectors", "hybrid"):
            r = result[name][mode] = measure(knowledge, questions, mode)
            places = ", ".join(f"first {k}: {r[f'found_in_first_{k}']}" for k in (1, 3, 5, RESULTS))
            print(f"{name:12} {mode:8} {places} of {len(questions)}, MRR {r['mean_reciprocal_rank']}")
    (HERE / "results" / "retrieval.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
