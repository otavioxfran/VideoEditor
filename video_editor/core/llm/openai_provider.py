import os
import re
import json
import time
import logging
from typing import Type, TypeVar, Optional
from pydantic import BaseModel

from video_editor.core.llm.provider import LLMProvider, LLMResponse

T = TypeVar("T", bound=BaseModel)
logger = logging.getLogger(__name__)

class OpenAIProvider(LLMProvider):
    """
    OpenAI-compatible implementation of LLMProvider.
    Supports official OpenAI API or any compatible proxy.
    """

    def __init__(
        self,
        model_name: str = "gpt-4o",
        api_key: Optional[str] = None,
        base_url: Optional[str] = None
    ):
        super().__init__(model_name=model_name)
        self.api_key = api_key or os.getenv("OPENAI_API_KEY")
        self.base_url = base_url or os.getenv("OPENAI_BASE_URL")
        self.client = None
        if self.api_key:
            try:
                import openai
                self.client = openai.OpenAI(api_key=self.api_key, base_url=self.base_url)
            except Exception as e:
                logger.warning(f"Could not initialize openai client: {e}")

    def is_available(self) -> bool:
        return self.client is not None

    def generate_text(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.2
    ) -> LLMResponse:
        if not self.client:
            raise RuntimeError("OpenAIProvider: OPENAI_API_KEY is not configured or client failed to initialize.")

        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        t0 = time.time()
        completion = self.client.chat.completions.create(
            model=self.model_name,
            messages=messages,
            temperature=temperature
        )
        duration_ms = round((time.time() - t0) * 1000, 2)
        raw_text = completion.choices[0].message.content or ""

        return LLMResponse(
            raw_text=raw_text,
            provider="openai",
            model=self.model_name,
            prompt_tokens=completion.usage.prompt_tokens if completion.usage else 0,
            completion_tokens=completion.usage.completion_tokens if completion.usage else 0,
            duration_ms=duration_ms
        )

    def generate_structured(
        self,
        prompt: str,
        schema: Type[T],
        system_prompt: Optional[str] = None,
        temperature: float = 0.1
    ) -> T:
        if not self.client:
            raise RuntimeError("OpenAIProvider: OPENAI_API_KEY is not configured or client failed to initialize.")

        schema_json = json.dumps(schema.model_json_schema(), ensure_ascii=False, indent=2)
        instructions = (
            f"Responda EXCLUSIVAMENTE em formato JSON rigorosamente compatível com este schema:\n"
            f"{schema_json}\n\n"
        )
        full_system = f"{system_prompt}\n\n{instructions}" if system_prompt else instructions

        messages = [
            {"role": "system", "content": full_system},
            {"role": "user", "content": prompt}
        ]

        t0 = time.time()
        completion = self.client.chat.completions.create(
            model=self.model_name,
            messages=messages,
            temperature=temperature,
            response_format={"type": "json_object"}
        )
        raw_text = completion.choices[0].message.content or ""
        parsed_data = json.loads(raw_text.strip())
        return schema.model_validate(parsed_data)
