import os
import logging
from typing import Optional

from video_editor.core.llm.provider import LLMProvider
from video_editor.core.llm.gemini_provider import GeminiProvider
from video_editor.core.llm.openai_provider import OpenAIProvider
from video_editor.core.llm.local_provider import LocalProvider

logger = logging.getLogger(__name__)

def get_llm_provider(
    provider_name: Optional[str] = None,
    model_name: Optional[str] = None
) -> LLMProvider:
    """
    Factory function resolving the active LLMProvider.
    Selection order:
    1. Explicit provider_name argument
    2. LLM_PROVIDER environment variable
    3. Auto-detection:
       - If GEMINI_API_KEY exists -> GeminiProvider
       - If OPENAI_API_KEY exists -> OpenAIProvider
       - Else -> LocalProvider
    """
    p_name = (provider_name or os.getenv("LLM_PROVIDER", "")).lower()

    if not p_name:
        if os.getenv("GEMINI_API_KEY"):
            p_name = "gemini"
        elif os.getenv("OPENAI_API_KEY"):
            p_name = "openai"
        else:
            p_name = "local"

    if p_name == "gemini":
        model = model_name or os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
        return GeminiProvider(model_name=model)
    elif p_name in ["openai", "chatgpt"]:
        model = model_name or os.getenv("OPENAI_MODEL", "gpt-4o")
        return OpenAIProvider(model_name=model)
    elif p_name in ["local", "ollama", "vllm", "lmstudio"]:
        return LocalProvider(model_name=model_name)
    else:
        logger.warning(f"Unknown LLM_PROVIDER '{p_name}'. Falling back to LocalProvider.")
        return LocalProvider(model_name="local_fallback")
