import logging
from langchain_core.language_models import BaseChatModel

from app.core.config import settings

logger = logging.getLogger(__name__)

# Model fallback chain - try these in order if primary fails
FALLBACK_CHAIN = {
    "omniroute": [
        "kiro/claude-haiku-4.5",
        "kiro/claude-sonnet-4.5",
        "kiro/deepseek-3.2",
        "kiro/minimax-m2.5",
    ],
    "ollama": [
        settings.OLLAMA_MODEL,
    ],
    "anthropic": [
        settings.ANTHROPIC_MODEL,
    ],
    "nvidia": [
        settings.NVIDIA_MODEL,
    ],
}


def get_llm(temperature: float = 0.7, provider_override: str | None = None) -> BaseChatModel:
    """Get LLM with automatic fallback to working models."""
    provider = provider_override or settings.LLM_PROVIDER

    if provider == "deterministic":
        raise ValueError("Deterministic parser does not use LLM. Use parse_resume_deterministic() instead.")

    # Get fallback chain for this provider
    fallback_models = FALLBACK_CHAIN.get(provider, [])

    # Try each model in the chain
    for model in fallback_models:
        if not model:  # Skip empty model names
            continue
        try:
            llm = _create_llm(provider, model, temperature)
            # Quick test to verify model works
            _test_llm(llm)
            logger.info(f"Using model: {model} ({provider})")
            return llm
        except Exception as e:
            logger.warning(f"Model {model} failed: {e}")
            continue

    # All models failed - raise clear error
    raise ValueError(
        f"All models for provider '{provider}' failed. "
        f"Tried: {fallback_models}. "
        f"Check your model configuration and network connection."
    )


def _create_llm(provider: str, model: str, temperature: float) -> BaseChatModel:
    """Create an LLM instance for the given provider and model."""
    if provider == "anthropic":
        if not settings.ANTHROPIC_API_KEY:
            raise ValueError("ANTHROPIC_API_KEY not set")
        from langchain_anthropic import ChatAnthropic
        return ChatAnthropic(
            model=model,
            api_key=settings.ANTHROPIC_API_KEY,
            temperature=temperature,
        )

    if provider == "nvidia":
        if not settings.NVIDIA_API_KEY:
            raise ValueError("NVIDIA_API_KEY not set")
        from langchain_openai import ChatOpenAI
        return ChatOpenAI(
            model=model,
            api_key=settings.NVIDIA_API_KEY,
            base_url=settings.NVIDIA_BASE_URL,
            temperature=temperature,
        )

    if provider == "omniroute":
        from langchain_openai import ChatOpenAI
        return ChatOpenAI(
            model=model,
            base_url=settings.OMNIROUTE_BASE_URL,
            api_key=settings.OMNIROUTE_API_KEY or "not-needed",
            temperature=temperature,
        )

    if provider == "ollama":
        from langchain_ollama import ChatOllama
        return ChatOllama(
            model=model,
            base_url=settings.OLLAMA_BASE_URL,
            temperature=temperature,
        )

    raise ValueError(f"Unknown provider: {provider}")


def _test_llm(llm: BaseChatModel) -> bool:
    """Quick test to verify LLM works."""
    from langchain_core.messages import HumanMessage
    response = llm.invoke([HumanMessage(content="Say hi")])
    return bool(response.content)


def _create_omniroute(temperature: float, model: str | None = None) -> BaseChatModel:
    """Create an OpenAI-compatible client for Omniroute gateway."""
    try:
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(
            model=model or settings.OMNIROUTE_MODEL,
            base_url=settings.OMNIROUTE_BASE_URL,
            api_key=settings.OMNIROUTE_API_KEY or "not-needed",
            temperature=temperature,
        )
    except Exception as e:
        raise ConnectionError(
            f"Omniroute not reachable at {settings.OMNIROUTE_BASE_URL}. "
            f"Start it with: omniroute serve\nError: {e}"
        )


def _create_ollama(temperature: float) -> BaseChatModel:
    try:
        from langchain_ollama import ChatOllama

        return ChatOllama(
            model=settings.OLLAMA_MODEL,
            base_url=settings.OLLAMA_BASE_URL,
            temperature=temperature,
        )
    except Exception as e:
        raise ConnectionError(
            f"Ollama not reachable at {settings.OLLAMA_BASE_URL}. "
            f"Start it with: ollama serve\nError: {e}"
        )
