"""Translator MCP tool implementation."""

import hashlib
import json
import logging
import os
from typing import Any

import redis
from litellm import completion

from app.observability import llm_metadata

from app.connections.redis_config import get_redis_client

logger = logging.getLogger(__name__)


def translate_invoice(state: dict[str, Any]) -> dict[str, Any]:
    # Support the text keys used by the extraction pipeline.
    raw = (
        state.get("raw_text")
        or state.get("extracted_text")
        or state.get("raw_extracted_text")
        or ""
    )

    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(
            "Translation input is empty. Expected raw_text, "
            "extracted_text, or raw_extracted_text."
        )

    raw = raw.strip()

    # Use the common Redis client from connections/redis_config.py.
    try:
        cache = get_redis_client()
        cache.ping()
    except redis.RedisError:
        logger.warning("Redis unavailable; translation cache disabled.")
        cache = None

    model_id = os.getenv(
        "BEDROCK_TRANSLATION_MODEL_ID",
        "bedrock/us.anthropic.claude-haiku-4-5-20251001-v1:0",
    )
    region = os.getenv("AWS_REGION", "us-east-1")

    # Include model and prompt version to prevent incompatible cache reuse.
    cache_identity = {
        "text": raw,
        "model": model_id,
        "region": region,
        "prompt_version": "v1",
    }
    key = "invoice-translation:v1:" + hashlib.sha256(
        json.dumps(
            cache_identity,
            sort_keys=True,
            ensure_ascii=False,
        ).encode("utf-8")
    ).hexdigest()

    # Redis cache lookup.
    if cache is not None:
        try:
            cached = cache.get(key)
            if cached:
                result = json.loads(cached)
                result["translation_cache_hit"] = True
                logger.info("Translation cache hit.")
                return result
        except (redis.RedisError, json.JSONDecodeError, TypeError):
            logger.warning("Could not read translation cache.")

    prompt = """
You process invoice text for an invoice auditing system.

Detect the source language.
If the text is already English, preserve it unchanged.
Otherwise, translate it into English.

Preserve invoice numbers, dates, vendor names, vendor IDs,
purchase order numbers, currency codes, quantities, prices,
tax amounts, SKU codes, and line-item boundaries exactly.
Do not invent missing values or correct questionable values.

Return only a valid JSON object with:
{
  "source_language": "ISO 639-1 language code where possible",
  "translated_text": "English text, or unchanged English text",
  "translation_confidence": 0.0,
  "translation_was_performed": false
}

Confidence must be between 0 and 1.
translation_was_performed must be true only when translation
was actually performed.
"""

    try:
        response = completion(
            model=model_id,
            messages=[
                {"role": "system", "content": prompt},
                {"role": "user", "content": raw},
            ],
            temperature=0,
            aws_region_name=region,
            metadata=llm_metadata("translator-agent", "translate"),
            response_format={
                "type": "json_schema",
                "json_schema": {
                    "name": "invoice_translation",
                    "schema": {
                        "type": "object",
                        "properties": {
                            "source_language": {"type": "string"},
                            "translated_text": {"type": "string"},
                            "translation_confidence": {"type": "number"},
                            "translation_was_performed": {"type": "boolean"},
                        },
                        "required": [
                            "source_language",
                            "translated_text",
                            "translation_confidence",
                            "translation_was_performed",
                        ],
                        "additionalProperties": False,
                    },
                    "strict": True,
                },
            },
        )

        content = response.choices[0].message.content

        if isinstance(content, list):
            content = "".join(
                part.get("text", "")
                if isinstance(part, dict)
                else str(part)
                for part in content
            )

        if not isinstance(content, str):
            raise ValueError("Model returned no JSON content.")

        result = json.loads(content)

        translated_text = result.get("translated_text")
        if not isinstance(translated_text, str) or not translated_text.strip():
            raise ValueError("Model returned empty translated_text.")

        confidence = float(result.get("translation_confidence", 0.75))
        if not 0.0 <= confidence <= 1.0:
            raise ValueError("Invalid translation confidence.")

        source_language = str(
            result.get("source_language") or "unknown"
        )[:8]

        performed = result.get("translation_was_performed")
        if not isinstance(performed, bool):
            performed = result.get("was_translated")

        if not isinstance(performed, bool):
            performed = source_language.lower() not in {"en", "eng"}

        output = {
            "translated_text": translated_text.strip(),
            "source_language": source_language,
            "translation_confidence": confidence,
            "translation_was_performed": performed,
            "translation_cache_hit": False,
        }

    except Exception:
        logger.exception("Invoice translation failed.")
        raise

    # Cache successful results without request-specific cache metadata.
    if cache is not None:
        try:
            cache_output = {
                k: v
                for k, v in output.items()
                if k != "translation_cache_hit"
            }
            cache.setex(
                key,
                int(os.getenv("TRANSLATION_CACHE_TTL", "86400")),
                json.dumps(cache_output, ensure_ascii=False),
            )
        except (redis.RedisError, TypeError, ValueError):
            logger.warning("Could not write translation cache.")

    logger.info(
        "Translation completed: language=%s, translated=%s, cache_hit=False",
        output["source_language"],
        output["translation_was_performed"],
    )
    return output
