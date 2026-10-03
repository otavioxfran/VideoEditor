from abc import ABC, abstractmethod
from typing import Type, TypeVar, Optional, Any, Dict
from pydantic import BaseModel, Field

T = TypeVar("T", bound=BaseModel)

class LLMResponse(BaseModel):
    data: Optional[Any] = None
    raw_text: str = ""
    provider: str
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    duration_ms: float = 0.0

class LLMOfflineError(RuntimeError):
    """Raised when an LLM provider is offline or unreachable."""
    pass

class LLMSchemaValidationError(ValueError):
    """Raised when an LLM provider response fails structured schema validation."""
    pass

class LLMProvider(ABC):
    """
    Abstract contract for LLM inference providers.
    Editorial components (VideoBrain, TitleEngine, Adjudicator) depend strictly
    on this interface, never directly on third-party vendor SDKs.
    """

    def __init__(self, model_name: str):
        self.model_name = model_name

    def is_available(self) -> bool:
        """Returns True if the provider is reachable and ready to process requests."""
        return True

    @abstractmethod
    def generate_text(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.2
    ) -> LLMResponse:
        """Executes freeform text completion."""
        pass

    @abstractmethod
    def generate_structured(
        self,
        prompt: str,
        schema: Type[T],
        system_prompt: Optional[str] = None,
        temperature: float = 0.1
    ) -> T:
        """Executes structured inference with strict Pydantic schema validation."""
        pass

