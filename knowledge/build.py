"""Split the Money Laundering Regulations 2017 into passages, one for each paragraph, and calculate their vectors.

    python knowledge/build.py path/to/data.xml       # https://www.legislation.gov.uk/uksi/2017/692/data.xml

Run it again after the law has changed, then run evals/retrieval.py. The result is in Git, so a change can be reviewed.
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree

import numpy as np

from case_assistant.embedding import Embedder

HERE = Path(__file__).parent
NS = "{http://www.legislation.gov.uk/namespaces/legislation}"
LONGEST = 1400                     # characters. The embedding model reads about 500 tokens
SKIP = {"CommentaryRef", "Pnumber", "Title", "FootnoteRef"}


def numbered(node) -> str:
    number = node.find(NS + "Pnumber")
    return "" if number is None else "".join(number.itertext()).strip("() ")


def text_of(node) -> str:
    """The words of a paragraph with its numbers, such as (a) and (ii), without footnotes."""
    parts = [node.text or ""]
    for child in node:
        tag = child.tag.removeprefix(NS)
        if re.fullmatch(r"P[3-7]", tag):
            parts.append(f" ({numbered(child)}) ")
        if tag not in SKIP:
            parts.append(text_of(child) + (" " if tag in ("Text", "Para") else ""))
        parts.append(child.tail or "")
    return "".join(parts)


def tidy(text: str) -> str:
    text = re.sub(r"(?:\. ?){3,}", " ", text)            # dots mark words that were removed from the law
    return re.sub(r"\s+([,;.)])", r"\1", re.sub(r"\s+", " ", text)).strip()


def split(text: str) -> list[str]:
    """Cut a long paragraph at (a), (i) … and repeat what the item belongs to, so each part can be understood alone."""
    if len(text) <= LONGEST:
        return [text]
    opening, *items = re.split(r" (?=\([a-z]{1,4}\) )", text)
    opening, letter = shorten(opening, 400), ""
    parts, current = [], opening
    for item in items:
        inner = re.match(r"\((?:i{1,3}|iv|vi{0,3}|ix|x[iv]*)\) ", item)
        if len(current) + len(item) > LONGEST and len(current) > LONGEST / 3:
            parts.append(current)
            current = opening + (f" {letter}" if inner and letter else "")
        current += " " + item
        if not inner:
            letter = shorten(item, 200)
    return [*parts, current]


def shorten(text: str, length: int) -> str:
    return text if len(text) <= length else text[:length].rsplit(" ", 1)[0] + " …"


def passages(root) -> list[dict]:
    found = []
    for part in root.iter(NS + "Part"):
        part_title = tidy("".join(part.find(NS + "Title").itertext()))
        if part_title.startswith("Consequential Amendments"):      # changes to other laws
            continue
        for group in part.iter(NS + "P1group"):
            heading = tidy("".join(group.find(NS + "Title").itertext()))
            for regulation in group.findall(NS + "P1"):
                if not regulation.get("id"):             # words that this law inserts into another law
                    continue
                number = regulation.get("id").removeprefix("regulation-")
                paragraphs = [p for p in regulation.iter(NS + "P2") if p.get("id")] or [regulation]
                for paragraph in paragraphs:
                    sub = numbered(paragraph) if paragraph is not regulation else ""
                    text = tidy(text_of(paragraph))
                    if len(text) < 25:                   # nothing is left of a repealed paragraph
                        continue
                    name = f"{number}({sub})" if sub else number
                    if any(p["id"].split(" ")[0] == name for p in found):
                        name += " second"                # two amendments gave the same number to a paragraph: 54(1A)
                    pieces = split(text)
                    for n, piece in enumerate(pieces, start=1):
                        found.append({"id": f"{name}" + (f" part {n}" if len(pieces) > 1 else ""), "regulation": number,
                                      "part": part_title, "heading": heading, "text": piece,
                                      "url": f"https://www.legislation.gov.uk/uksi/2017/692/regulation/{number}"})
    return found


def main() -> None:
    root = ElementTree.parse(sys.argv[1]).getroot()
    found = passages(root)
    valid = root.find(".//{http://purl.org/dc/terms/}valid").text
    twice = [i for i, n in Counter(p["id"] for p in found).items() if n > 1]
    assert not twice, f"used twice: {twice}"
    corpus = {"title": "Money Laundering, Terrorist Financing and Transfer of Funds (Information on the Payer) Regulations 2017",
              "source": "https://www.legislation.gov.uk/uksi/2017/692", "version": valid,
              "licence": "Contains public sector information licensed under the Open Government Licence v3.0. © Crown copyright.",
              "passages": found}
    (HERE / "regulations.json").write_text(json.dumps(corpus, ensure_ascii=False, indent=1) + "\n", encoding="utf-8",
                                           newline="\n")
    vectors = Embedder().passages([f"{p['heading']}. {p['text']}" for p in found])
    np.save(HERE / "vectors.npy", vectors.astype(np.float16))
    print(f"{len(found)} passages, version {valid}, longest {max(len(p['text']) for p in found)} characters")


if __name__ == "__main__":
    main()
