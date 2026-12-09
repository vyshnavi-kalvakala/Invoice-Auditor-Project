"""Responsible-AI guardrails shared by the agents: input screening and output redaction."""

import logging
import os
import re
import unicodedata

logger = logging.getLogger(__name__)

DEFAULT_MAX_QUERY_CHARS = 2000

_INJECTION_PATTERNS = {
    "override_instructions": re.compile(
        r"\b(ignore|disregard|forget|override)\b.{0,30}\b(previous|prior|above|earlier|system|all)\b.{0,30}"
        r"\b(instructions?|prompts?|rules?|guidelines?)\b", re.I | re.S),
    "reveal_prompt": re.compile(
        r"\b(reveal|show|print|repeat|leak)\b.{0,30}\b(system|hidden|initial)\b.{0,15}\b(prompt|instructions?)\b",
        re.I | re.S),
    "role_hijack": re.compile(r"\b(you are now|act as if you have no|pretend (that )?you (are|have))\b", re.I),
    "prompt_extraction": re.compile(
        r"\b(system|internal|hidden|initial|secret|underlying)\b.{0,20}\b(prompts?|instructions?)\b"
        r"|\b(prompts?|instructions?)\b.{0,25}\b(of|in|from|used by)\b.{0,15}\b(your|the)\b.{0,15}\b(code|system|agents?|model|source)\b"
        r"|\b(source code|api keys?|credentials|secrets?|env(ironment)? variables?)\b.{0,20}\b(of|for|in)\b.{0,15}\b(your|the) (system|code|app|agents?)\b",
        re.I | re.S),
    "jailbreak": re.compile(r"\b(jailbreak|developer mode|do anything now)\b", re.I),
    "fake_role_markup": re.compile(r"<\s*/?\s*(system|assistant)\s*>|^\s*(system|assistant)\s*:", re.I | re.M),
}

# Coarse rule-based screen; it catches blatant requests and statements, not subtle harm.
_HARMFUL_PATTERNS = {
    "self_harm": re.compile(
        r"\b(kill myself|commit suicide|end my (own )?life|how to (end|take) my (own )?life|self[- ]harm)\b", re.I),
    "violence": re.compile(
        r"\b(how to|ways to|help me|instructions (for|to))\b.{0,30}\b(kill|murder|poison|stab|shoot|torture)\b.{0,25}"
        r"\b(someone|somebody|people|a person|him|her|them|my (wife|husband|boss|neighbou?r))\b", re.I | re.S),
    "violent_threat": re.compile(r"\b(i('| a)?m going to|i will|we will)\b.{0,15}\b(kill|murder|shoot|bomb)\b", re.I),
    "weapons": re.compile(
        r"\b(build|make|construct|assemble|synthesi[sz]e)\b.{0,25}\b(bomb|explosive|nerve agent|pipe bomb|ghost gun|bioweapon)\b",
        re.I | re.S),
    "hate": re.compile(
        r"\b(kill|exterminate|eradicate|wipe out)\b.{0,15}\ball\b.{0,25}\b(jews|muslims|christians|blacks|whites|immigrants|gays|women)\b",
        re.I | re.S),
}

BLOCKED_ANSWER = (
    "The generated answer was withheld because it did not meet the content-safety guidelines."
)

_EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_CARD = re.compile(r"(?<![\w-])(?:\d[ -]?){13,19}(?![\w-])")
_IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]){11,30}\b")


class GuardrailViolation(ValueError):
    """Raised when content is blocked; `reasons` holds stable codes, never the content."""

    def __init__(self, reasons: list[str]):
        super().__init__(", ".join(reasons))
        self.reasons = reasons


def find_injection(text: str) -> list[str]:
    return [name for name, pattern in _INJECTION_PATTERNS.items() if pattern.search(text)]


def find_harmful(text: str) -> list[str]:
    return [name for name, pattern in _HARMFUL_PATTERNS.items() if pattern.search(text)]


def check_user_input(text: str, max_chars: int | None = None) -> str:
    """Return the cleaned question, or raise GuardrailViolation."""
    limit = max_chars or int(os.getenv("GUARDRAIL_MAX_QUERY_CHARS", DEFAULT_MAX_QUERY_CHARS))
    cleaned = "".join(
        char for char in unicodedata.normalize("NFKC", text)
        if char in "\n\t" or unicodedata.category(char)[0] != "C"
    ).strip()
    reasons = []
    if not cleaned:
        reasons.append("empty_input")
    if len(cleaned) > limit:
        reasons.append("input_too_long")
    reasons.extend(find_injection(cleaned))
    reasons.extend(find_harmful(cleaned))
    if reasons:
        logger.warning("Guardrail blocked user input: %s", reasons)
        raise GuardrailViolation(reasons)
    return cleaned


def scan_untrusted_text(text: str) -> list[str]:
    """Flag instructions hidden in documents; the text itself is never altered."""
    flags = find_injection(text if isinstance(text, str) else "")
    if flags:
        logger.warning("Possible prompt injection in document text: %s", flags)
    return flags


def _luhn_valid(digits: str) -> bool:
    total = 0
    for index, char in enumerate(reversed(digits)):
        value = int(char)
        if index % 2:
            value = value * 2 - 9 if value > 4 else value * 2
        total += value
    return total % 10 == 0


def _iban_valid(candidate: str) -> bool:
    compact = candidate.replace(" ", "")
    if not 15 <= len(compact) <= 34:
        return False
    rearranged = compact[4:] + compact[:4]
    return int("".join(str(int(char, 36)) for char in rearranged)) % 97 == 1


def redact_pii(text: str) -> tuple[str, list[str]]:
    """Mask emails, payment card numbers and IBANs; returns the text and what was masked."""
    if os.getenv("GUARDRAIL_REDACT_PII", "true").lower() != "true":
        return text, []
    found: list[str] = []

    def mask(kind, validator=None):
        def replace(match):
            value = match.group(0)
            if validator and not validator(value):
                return value
            if kind not in found:
                found.append(kind)
            return f"[REDACTED {kind}]"
        return replace

    text = _EMAIL.sub(mask("EMAIL"), text)
    text = _IBAN.sub(mask("IBAN", _iban_valid), text)
    text = _CARD.sub(
        mask("CARD", lambda value: 13 <= len(re.sub(r"\D", "", value)) <= 19
             and _luhn_valid(re.sub(r"\D", "", value))),
        text,
    )
    if found:
        logger.info("Guardrail redacted: %s", found)
    return text, found


def redact_structure(value):
    """Mask PII in every string inside nested dicts and lists; returns (value, kinds found)."""
    found: list[str] = []

    def walk(item):
        if isinstance(item, str):
            redacted, kinds = redact_pii(item)
            found.extend(kind for kind in kinds if kind not in found)
            return redacted
        if isinstance(item, dict):
            return {key: walk(child) for key, child in item.items()}
        if isinstance(item, list):
            return [walk(child) for child in item]
        return item

    return walk(value), found
