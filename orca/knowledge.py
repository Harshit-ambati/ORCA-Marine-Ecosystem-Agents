"""Retrieve and assemble cited background explanations from a curated marine science corpus."""

import json
import logging
import math
import os
import re
from functools import lru_cache
from pathlib import Path

from . import workflow

PASSAGES = json.loads(
    (Path(__file__).resolve().parent.parent / "data" / "marine_references.json").read_text(encoding="utf-8")
)


EMBEDDING_MODEL = "gemini-embedding-001"
EMBEDDING_DIMENSIONS = 768
MIN_SIMILARITY = 0.50
logger = logging.getLogger(__name__)


def _embed(texts, task_type):
    with workflow._gemini_client() as client:
        response = client.models.embed_content(
            model=EMBEDDING_MODEL, contents=texts,
            config={"task_type": task_type, "output_dimensionality": EMBEDDING_DIMENSIONS},
        )
    embeddings = response.embeddings or []
    if len(embeddings) != len(texts):
        raise ValueError("Incomplete embedding response")
    vectors = []
    for embedding in embeddings:
        values = embedding.values or []
        if len(values) != EMBEDDING_DIMENSIONS:
            raise ValueError("Unexpected embedding dimensions")
        magnitude = math.hypot(*values)
        if not math.isfinite(magnitude) or magnitude == 0:
            raise ValueError("Invalid embedding vector")
        vectors.append(tuple(value / magnitude for value in values))
    return vectors


@lru_cache(maxsize=1)
def _passage_vectors():
    texts = [f"{passage['title']}\n{passage['text']}" for passage in PASSAGES]
    return _embed(texts, "RETRIEVAL_DOCUMENT")


def _semantic_passages(question):
    if not os.getenv("GEMINI_API_KEY"):
        return []
    try:
        query, = _embed([question], "RETRIEVAL_QUERY")
        scores = [
            (math.fsum(a * b for a, b in zip(query, vector, strict=True)), passage)
            for vector, passage in zip(_passage_vectors(), PASSAGES, strict=True)
        ]
    except Exception as exc:
        logger.warning("Reference embedding lookup unavailable (%s)", type(exc).__name__)
        return []
    scores.sort(key=lambda match: match[0], reverse=True)
    return [passage for score, passage in scores[:3] if score >= MIN_SIMILARITY]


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
    needs_semantic_search = use_llm and not passages
    if needs_semantic_search:
        passages = _semantic_passages(question)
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
            if needs_semantic_search:
                return {"mode": "insufficient", "passages": [],
                        "message": "ORCA could not verify a reference answer for this question."}
            mode = "fallback"
    return {"mode": mode, "passages": [references[id] for id in chosen]}
