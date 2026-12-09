from pydantic import Field

from app.contracts.base import ContractModel


class TranslationRequest(ContractModel):
    raw_text: str = Field(min_length=1)


class TranslationResult(ContractModel):
    source_language: str = Field(min_length=2, max_length=8)
    translated_text: str = Field(min_length=1)
    translation_confidence: float = Field(ge=0.0, le=1.0)
    translation_was_performed: bool
    translation_cache_hit: bool = False
