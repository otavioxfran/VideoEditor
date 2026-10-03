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

class GeminiProvider(LLMProvider):
    """
    Google Gemini implementation of LLMProvider via google-genai SDK.
    """

    def __init__(self, model_name: str = "gemini-2.5-flash", api_key: Optional[str] = None):
        super().__init__(model_name=model_name)
        self.api_key = api_key or os.getenv("GEMINI_API_KEY")
        self.client = None
        if self.api_key:
            try:
                from google import genai
                self.client = genai.Client(api_key=self.api_key)
            except Exception as e:
                logger.warning(f"Could not initialize google-genai client: {e}")

    def is_available(self) -> bool:
        return self.client is not None

    def generate_text(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.2
    ) -> LLMResponse:
        if not self.client:
            raise RuntimeError("GeminiProvider: GEMINI_API_KEY is not configured or client failed to initialize.")

        full_prompt = f"{system_prompt}\n\n{prompt}" if system_prompt else prompt
        t0 = time.time()
        response = self.client.models.generate_content(
            model=self.model_name,
            contents=full_prompt,
            config={"temperature": temperature}
        )
        duration_ms = round((time.time() - t0) * 1000, 2)
        raw_text = response.text or ""

        return LLMResponse(
            raw_text=raw_text,
            provider="gemini",
            model=self.model_name,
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
            raise RuntimeError("GeminiProvider: GEMINI_API_KEY is not configured or client failed to initialize.")

        schema_json = json.dumps(schema.model_json_schema(), ensure_ascii=False, indent=2)
        instructions = (
            f"Responda EXCLUSIVAMENTE em formato JSON rigorosamente compatível com este schema:\n"
            f"{schema_json}\n\n"
        )
        full_prompt = f"{system_prompt}\n\n{instructions}{prompt}" if system_prompt else f"{instructions}{prompt}"

        t0 = time.time()
        response = self.client.models.generate_content(
            model=self.model_name,
            contents=full_prompt,
            config={"temperature": temperature}
        )
        raw_text = response.text or ""
        clean_json = re.sub(r"^```json\s*", "", raw_text.strip())
        clean_json = re.sub(r"^```\s*", "", clean_json)
        clean_json = re.sub(r"\s*```$", "", clean_json)

        parsed_data = json.loads(clean_json.strip())
        return schema.model_validate(parsed_data)
