"""Guardrails around the RAG model calls: what retrieved context goes in and what comes out."""

from typing import Any

from app.guardrails.policy import (
    BLOCKED_ANSWER,
    find_harmful,
    find_injection,
    redact_pii,
    redact_structure,
)


def _with_flags(state: dict[str, Any], new: list[str]) -> list[str]:
    merged = list(state.get("guardrail_flags") or [])
    merged.extend(flag for flag in new if flag not in merged)
    return merged


def scrub_retrieved(state: dict[str, Any], update: dict[str, Any]) -> dict[str, Any]:
    """Drop chunks carrying instructions or harmful text and mask PII in the rest."""
    kept, flags = [], []
    for document in update.get("retrieved_documents") or []:
        text = document.get("chunk_text") or ""
        problems = find_injection(text) + find_harmful(text)
        if problems:
            flags.extend(f"chunk_dropped:{problem}" for problem in problems)
            continue
        clean, found = redact_pii(text)
        flags.extend(f"context_redacted:{kind}" for kind in found)
        kept.append({**document, "chunk_text": clean})
    return {**update, "retrieved_documents": kept, "guardrail_flags": _with_flags(state, flags)}


def scrub_structured(state: dict[str, Any], update: dict[str, Any]) -> dict[str, Any]:
    if "structured_data" not in update:
        return update
    clean, found = redact_structure(update["structured_data"])
    return {
        **update,
        "structured_data": clean,
        "guardrail_flags": _with_flags(state, [f"context_redacted:{kind}" for kind in found]),
    }


def guard_answer(state: dict[str, Any], update: dict[str, Any]) -> dict[str, Any]:
    """Withhold harmful answers; otherwise mask PII before the answer is evaluated."""
    answer = update.get("answer")
    if not isinstance(answer, str):
        return update
    problems = find_harmful(answer)
    if problems:
        return {
            **update,
            "answer": BLOCKED_ANSWER,
            "guardrail_blocked": True,
            "evaluation_passed": False,
            "manual_review_required": True,
            "guardrail_flags": _with_flags(state, [f"answer_blocked:{problem}" for problem in problems]),
        }
    clean, found = redact_pii(answer)
    return {
        **update,
        "answer": clean,
        "guardrail_flags": _with_flags(state, [f"answer_redacted:{kind}" for kind in found]),
    }


def guard_rewritten_query(state: dict[str, Any], update: dict[str, Any]) -> dict[str, Any]:
    """Keep the original query if the model's rewrite carries injected or harmful text."""
    rewritten = update.get("query")
    if not isinstance(rewritten, str):
        return update
    problems = find_injection(rewritten) + find_harmful(rewritten)
    if not problems:
        return update
    kept = {key: value for key, value in update.items() if key != "query"}
    kept["guardrail_flags"] = _with_flags(state, [f"rewrite_rejected:{problem}" for problem in problems])
    return kept
