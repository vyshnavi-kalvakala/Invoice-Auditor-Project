import os 
from langchain_aws import ChatBedrockConverse,BedrockEmbeddings

from app.observability import llm_callbacks
from ragas.llms import LangchainLLMWrapper 
from ragas.embeddings import LangchainEmbeddingsWrapper


AWS_REGION = os.getenv("AWS_REGION","us-east-1")

EVALUATION_MODEL = os.getenv("RAGAS_EVALUATION_MODEL","us.anthropic.claude-haiku-4-5-20251001-v1:0")

EMBEDDING_MODEL = os.getenv("AWS_EMBEDDING_MODEL","amazon.titan-embed-text-v1")

chat_model = ChatBedrockConverse(
    model=EVALUATION_MODEL,
    region_name=AWS_REGION,
    temperature=0,
    max_tokens=2048,
    callbacks=llm_callbacks(),
)

embedding_model = BedrockEmbeddings(
    model_id=EMBEDDING_MODEL,
    region_name=AWS_REGION
)

def _bedrock_finished(response) -> bool:
    # Ragas only accepts finish_reason "stop"; Bedrock Converse reports "end_turn".
    for generations in response.generations:
        for generation in generations:
            message = getattr(generation, "message", None)
            reason = (getattr(message, "response_metadata", None) or {}).get("finish_reason")
            if reason is not None and reason not in {"end_turn", "stop", "stop_sequence"}:
                return False
    return True


evaluator_llm = LangchainLLMWrapper(chat_model, is_finished_parser=_bedrock_finished)

evaluator_embeddings = LangchainEmbeddingsWrapper(embedding_model)