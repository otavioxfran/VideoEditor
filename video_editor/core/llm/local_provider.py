import os
import re
import json
import time
import urllib.request
import logging
from typing import Type, TypeVar, Optional, Dict, Any, List
from pydantic import BaseModel

from video_editor.core.llm.provider import (
    LLMProvider, LLMResponse, LLMOfflineError, LLMSchemaValidationError
)
from video_editor.core.llm.resource_manager import get_llm_resource_manager

T = TypeVar("T", bound=BaseModel)
logger = logging.getLogger(__name__)

class LocalProvider(LLMProvider):
    """
    Local implementation of LLMProvider.
    Supports LM Studio (OpenAI-compatible /v1 API) and Ollama (/api/generate).
    Auto-detects running local services and strictly raises explicit errors when offline
    or when schema validation fails. Never masks failures silently.
    """

    def __init__(
        self,
        model_name: Optional[str] = None,
        endpoint: Optional[str] = None
    ):
        self.endpoint_override = endpoint or os.getenv("LOCAL_LLM_ENDPOINT")
        self._detected_type: Optional[str] = None  # "lmstudio" | "ollama" | None
        self._active_endpoint: Optional[str] = None
        self._active_model: Optional[str] = model_name or os.getenv("LOCAL_LLM_MODEL")
        
        # Probe and resolve service
        self._resolve_server()
        super().__init__(model_name=self._active_model or "local_model")

    def _resolve_server(self) -> None:
        """Probes LM Studio (port 1234) and Ollama (port 11434)."""
        if self.endpoint_override:
            self._active_endpoint = self.endpoint_override
            self._detected_type = "custom"
            return

        # 1. Probe LM Studio
        try:
            req = urllib.request.Request("http://localhost:1234/v1/models", method="GET")
            with urllib.request.urlopen(req, timeout=1.0) as resp:
                if resp.status == 200:
                    data = json.loads(resp.read().decode("utf-8"))
                    self._detected_type = "lmstudio"
                    self._active_endpoint = "http://localhost:1234/v1/chat/completions"
                    # Auto-detect loaded model if none specified
                    if not self._active_model:
                        models = data.get("data", [])
                        if models:
                            self._active_model = models[0].get("id")
                    return
        except Exception:
            pass

        # 2. Probe Ollama
        try:
            req = urllib.request.Request("http://localhost:11434/api/tags", method="GET")
            with urllib.request.urlopen(req, timeout=1.0) as resp:
                if resp.status == 200:
                    data = json.loads(resp.read().decode("utf-8"))
                    self._detected_type = "ollama"
                    self._active_endpoint = "http://localhost:11434/api/generate"
                    if not self._active_model:
                        models = data.get("models", [])
                        if models:
                            self._active_model = models[0].get("name")
                    return
        except Exception:
            pass

        self._detected_type = None
        self._active_endpoint = None

    def is_available(self) -> bool:
        """Returns True if a local LLM server is reachable."""
        self._resolve_server()
        return self._detected_type is not None

    def generate_text(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.2
    ) -> LLMResponse:
        t0 = time.time()
        if not self.is_available():
            raise LLMOfflineError("LLM_OFFLINE: Nenhum servidor de inferência local (LM Studio na porta 1234 ou Ollama na porta 11434) está ativo.")

        rm = get_llm_resource_manager()
        try:
            rm.ensure_loaded(self._active_model)
        except Exception as e:
            raise LLMOfflineError(f"Falha ao carregar modelo local: {e}")

        model = self._active_model or "local_model"
        rm.mark_busy(True)

        try:
            if self._detected_type == "lmstudio":
                messages = []
                if system_prompt:
                    messages.append({"role": "system", "content": system_prompt})
                messages.append({"role": "user", "content": prompt})

                payload = {
                    "model": model,
                    "messages": messages,
                    "temperature": temperature,
                    "max_tokens": 2048
                }
                req = urllib.request.Request(
                    self._active_endpoint,
                    data=json.dumps(payload).encode("utf-8"),
                    headers={"Content-Type": "application/json"}
                )
                with urllib.request.urlopen(req, timeout=120.0) as resp:
                    res_data = json.loads(resp.read().decode("utf-8"))
                    raw_text = res_data["choices"][0]["message"]["content"]
                    usage = res_data.get("usage", {})
                    duration_ms = round((time.time() - t0) * 1000, 2)
                    return LLMResponse(
                        raw_text=raw_text,
                        provider="lmstudio",
                        model=model,
                        prompt_tokens=usage.get("prompt_tokens", 0),
                        completion_tokens=usage.get("completion_tokens", 0),
                        duration_ms=duration_ms
                    )
            elif self._detected_type == "ollama":
                payload = {
                    "model": model,
                    "prompt": f"{system_prompt}\n\n{prompt}" if system_prompt else prompt,
                    "stream": False,
                    "options": {"temperature": temperature}
                }
                req = urllib.request.Request(
                    self._active_endpoint,
                    data=json.dumps(payload).encode("utf-8"),
                    headers={"Content-Type": "application/json"}
                )
                with urllib.request.urlopen(req, timeout=120.0) as resp:
                    res_data = json.loads(resp.read().decode("utf-8"))
                    raw_text = res_data.get("response", "")
                    duration_ms = round((time.time() - t0) * 1000, 2)
                    return LLMResponse(
                        raw_text=raw_text,
                        provider="ollama",
                        model=model,
                        duration_ms=duration_ms
                    )
            else:
                raise LLMOfflineError(f"Provedor local desconhecido: {self._detected_type}")
        except LLMOfflineError:
            raise
        except Exception as e:
            logger.error(f"Erro na chamada de inferência local: {e}")
            raise LLMOfflineError(f"Falha de comunicação com servidor local: {e}")
        finally:
            rm.mark_busy(False)

    def generate_structured(
        self,
        prompt: str,
        schema: Type[T],
        system_prompt: Optional[str] = None,
        temperature: float = 0.1
    ) -> T:
        if not self.is_available():
            raise LLMOfflineError("LLM_OFFLINE: Nenhum servidor de inferência local (LM Studio na porta 1234 ou Ollama na porta 11434) está ativo.")

        rm = get_llm_resource_manager()
        try:
            rm.ensure_loaded(self._active_model)
        except Exception as e:
            raise LLMOfflineError(f"Falha ao carregar modelo local: {e}")

        schema_json = json.dumps(schema.model_json_schema(), ensure_ascii=False, indent=2)
        instructions = (
            f"Você DEVE responder EXCLUSIVAMENTE em formato JSON estrito, sem texto antes ou depois, "
            f"aderente ao seguinte schema JSON Schema:\n{schema_json}\n\n"
        )
        full_prompt = f"{instructions}{prompt}"
        model = self._active_model or "local_model"
        rm.mark_busy(True)

        try:
            if self._detected_type == "lmstudio":
                messages = []
                sys_msg = (system_prompt or "") + "\n\nResponda estritamente com JSON válido em conformidade com o schema solicitado."
                messages.append({"role": "system", "content": sys_msg.strip()})
                messages.append({"role": "user", "content": full_prompt})

                payload = {
                    "model": model,
                    "messages": messages,
                    "temperature": temperature,
                    "max_tokens": 8192
                }
                req = urllib.request.Request(
                    self._active_endpoint,
                    data=json.dumps(payload).encode("utf-8"),
                    headers={"Content-Type": "application/json"}
                )
                with urllib.request.urlopen(req, timeout=300.0) as resp:
                    res_data = json.loads(resp.read().decode("utf-8"))

                msg = res_data["choices"][0]["message"]
                raw_text = msg.get("content") or ""
                if not raw_text.strip() and msg.get("reasoning_content"):
                    raw_text = msg.get("reasoning_content", "")
            elif self._detected_type == "ollama":
                payload = {
                    "model": model,
                    "prompt": f"{system_prompt}\n\n{full_prompt}" if system_prompt else full_prompt,
                    "format": "json",
                    "stream": False,
                    "options": {"temperature": temperature}
                }
                req = urllib.request.Request(
                    self._active_endpoint,
                    data=json.dumps(payload).encode("utf-8"),
                    headers={"Content-Type": "application/json"}
                )
                with urllib.request.urlopen(req, timeout=300.0) as resp:
                    res_data = json.loads(resp.read().decode("utf-8"))
                    raw_text = res_data.get("response", "")
            else:
                raise LLMOfflineError(f"Provedor local desconhecido: {self._detected_type}")
        except LLMOfflineError:
            raise
        except Exception as e:
            logger.error(f"Erro na requisição local: {e}")
            raise LLMOfflineError(f"Falha de comunicação com servidor local: {e}")
        finally:
            rm.mark_busy(False)

        # Parse JSON and validate against schema
        cleaned_text = raw_text.strip()
        # Strip potential markdown code fences ```json ... ```
        if "```" in cleaned_text:
            match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", cleaned_text)
            if match:
                cleaned_text = match.group(1).strip()

        # If text still has commentary before JSON, extract from first { to last }
        if not cleaned_text.startswith("{") and "{" in cleaned_text:
            s_idx = cleaned_text.find("{")
            e_idx = cleaned_text.rfind("}")
            if s_idx != -1 and e_idx != -1 and e_idx > s_idx:
                cleaned_text = cleaned_text[s_idx:e_idx + 1].strip()

        try:
            parsed = json.loads(cleaned_text)
        except json.JSONDecodeError as err:
            logger.error(f"LLM_SCHEMA_VALIDATION_FAILED: Falha ao decodificar JSON retornado pelo modelo: {err}\nTexto bruto: {raw_text[:500]}")
            raise LLMSchemaValidationError(f"LLM_SCHEMA_VALIDATION_FAILED: Resposta do modelo não é JSON válido: {err}")

        try:
            return schema.model_validate(parsed)
        except Exception as err:
            logger.error(f"LLM_SCHEMA_VALIDATION_FAILED: Erro de validação de schema Pydantic: {err}")
            raise LLMSchemaValidationError(f"LLM_SCHEMA_VALIDATION_FAILED: Falha na validação do schema Pydantic: {err}")
