"""Retrieve and assemble cited background explanations from a curated marine science corpus."""

import json
import re
from pathlib import Path

from . import workflow

PASSAGES = json.loads(
    (Path(__file__).resolve().parent.parent / "data" / "marine_references.json").read_text(encoding="utf-8")
)


def retrieve_passages(question):
    words = " " + " ".join(re.findall(r"[^\W_]+", question.casefold())) + " "
    ranked = []
    for passage in PASSAGES:
        score = sum(len(phrase.split()) ** 2 for phrase in passage["keywords"] if f" {phrase} " in words)
        if score:
            ranked.append((score, passage))
    ranked.sort(key=lambda match: match[0], reverse=True)
    return [passage for _, passage in ranked[:3]]


def answer_question(question, use_llm=False):
    if not question.strip():
        raise workflow.DataError("Enter a question about coral heat stress or bleaching.")

    passages = retrieve_passages(question)
    if not passages:
        return {"mode": "insufficient", "passages": [],
                "message": "The reference library has no matching passage for this question."}

    references = {row["id"]: {k: row[k] for k in ("id", "title", "text", "url")} for row in passages}
    chosen = list(references)
    mode = "sources"
    if use_llm:
        schema = {
            "type": "object",
            "properties": {"passage_ids": {"type": "array", "items": {"type": "string", "enum": chosen}}},
            "required": ["passage_ids"],
            "additionalProperties": False,
        }
        try:
            draft = workflow._llm("reference_editor", {
                "question": question,
                "instruction": "Select and order the passages that answer the question. Return an empty list if none answer it.",
                "passages": list(references.values()),
            }, schema)
            ids = draft["passage_ids"]
            valid = (isinstance(ids, list) and all(isinstance(id, str) and id in references for id in ids)
                     and len(set(ids)) == len(ids))
            if not valid:
                raise ValueError("Invalid passage selection")
            if not ids:
                return {"mode": "insufficient", "passages": [],
                        "message": "The retrieved references did not answer this question."}
            chosen, mode = ids, "llm"
        except Exception:
            mode = "fallback"
    return {"mode": mode, "passages": [references[id] for id in chosen]}
