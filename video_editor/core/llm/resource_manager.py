import os
import re
import sys
import time
import shutil
import ctypes
import logging
import platform
import threading
import subprocess
import urllib.request
import json
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple
from contextlib import contextmanager

from config.settings import (
    LOCAL_LLM_IDLE_UNLOAD_SECONDS,
    LOCAL_LLM_SAFETY_RESERVE_MB,
    LOCAL_LLM_MIN_FREE_RAM_MB,
    LOCAL_LLM_DEFAULT_MODEL
)

logger = logging.getLogger(__name__)

class LLMState:
    OFFLINE = "OFFLINE"
    UNLOADED = "UNLOADED"
    LOADING = "LOADING"
    READY = "READY"
    IDLE = "IDLE"
    BUSY = "BUSY"

class MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]

def get_system_ram_info() -> Dict[str, Any]:
    """
    Returns accurate current system memory metrics.
    On Windows, uses Win32 GlobalMemoryStatusEx directly (zero dependencies, fast).
    """
    if platform.system() == "Windows":
        try:
            stat = MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                total_mb = stat.ullTotalPhys / (1024 * 1024)
                avail_mb = stat.ullAvailPhys / (1024 * 1024)
                used_mb = total_mb - avail_mb
                return {
                    "total_mb": round(total_mb, 1),
                    "free_mb": round(avail_mb, 1),
                    "used_mb": round(used_mb, 1),
                    "load_percent": int(stat.dwMemoryLoad)
                }
        except Exception as e:
            logger.debug(f"GlobalMemoryStatusEx failed: {e}")

    try:
        import psutil
        v = psutil.virtual_memory()
        return {
            "total_mb": round(v.total / (1024 * 1024), 1),
            "free_mb": round(v.available / (1024 * 1024), 1),
            "used_mb": round(v.used / (1024 * 1024), 1),
            "load_percent": int(v.percent)
        }
    except Exception:
        return {
            "total_mb": 16384.0,
            "free_mb": 8192.0,
            "used_mb": 8192.0,
            "load_percent": 50
        }

def find_lms_cli() -> Optional[str]:
    """Resolves path to lms CLI executable on the host system."""
    which_path = shutil.which("lms")
    if which_path and os.path.exists(which_path):
        return which_path
    user_profile = os.environ.get("USERPROFILE") or os.path.expanduser("~")
    local_path = Path(user_profile) / ".lmstudio" / "bin" / "lms.exe"
    if local_path.exists():
        return str(local_path)
    return None

# Known initial baseline footprints in MB
DEFAULT_MODEL_FOOTPRINTS: Dict[str, int] = {
    "qwen3.5-4b-abliterated": 3200,
    "qwen2.5-coder-7b-instruct-abliterated": 5500,
    "omnicoder-qwen3.5-9b-claude-4.6-opus-uncensored-v2": 7000,
}
DEFAULT_UNKNOWN_MODEL_RAM_MB = 4000

class LLMResourceManager:
    """
    Manages local LLM lifecycle, lazy loading, session batching,
    RAM footprint memory guards, and idle auto-unloading.
    """

    def __init__(
        self,
        idle_unload_seconds: int = LOCAL_LLM_IDLE_UNLOAD_SECONDS,
        safety_reserve_mb: int = LOCAL_LLM_SAFETY_RESERVE_MB,
        default_model: str = LOCAL_LLM_DEFAULT_MODEL,
        footprints_file: Optional[Path] = None,
        auto_start_watcher: bool = True
    ):
        self.idle_unload_seconds = idle_unload_seconds
        self.safety_reserve_mb = safety_reserve_mb
        self.min_free_ram_mb = safety_reserve_mb  # compatibility alias
        self.default_model = default_model

        base_dir = Path(__file__).resolve().parent.parent.parent.parent
        self.footprints_file = footprints_file or (base_dir / "config" / "model_footprints.json")
        self.footprints: Dict[str, int] = dict(DEFAULT_MODEL_FOOTPRINTS)
        self.default_unknown_model_ram_mb = DEFAULT_UNKNOWN_MODEL_RAM_mb = 4000
        self._load_footprints()

        self._managed_model: Optional[str] = None  # tracks which model VideoEditor loaded
        self._lock = threading.RLock()
        self._active_sessions = 0
        self._is_busy = False
        self._is_loading = False
        self._last_activity_time = time.time()
        self._cached_loaded_models: List[str] = []
        self._last_loaded_check = 0.0

        self._stop_watcher = threading.Event()
        self._watcher_thread: Optional[threading.Thread] = None

        if auto_start_watcher:
            self.start_idle_watcher()

    def _load_footprints(self) -> None:
        """Loads cached model footprints from JSON file."""
        if self.footprints_file and self.footprints_file.exists():
            try:
                with open(self.footprints_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, dict):
                        for k, v in data.items():
                            if isinstance(v, (int, float)):
                                self.footprints[k] = int(v)
            except Exception as e:
                logger.debug(f"Failed to load model footprints from {self.footprints_file}: {e}")

    def _save_footprints(self) -> None:
        """Persists model footprints to JSON file."""
        if not self.footprints_file:
            return
        try:
            self.footprints_file.parent.mkdir(parents=True, exist_ok=True)
            with open(self.footprints_file, "w", encoding="utf-8") as f:
                json.dump(self.footprints, f, indent=2, ensure_ascii=False)
        except Exception as e:
            logger.debug(f"Failed to save model footprints to {self.footprints_file}: {e}")

    def get_estimated_model_ram(self, model_name: Optional[str] = None) -> int:
        """Returns estimated RAM consumption in MB for the model."""
        target = model_name or self.default_model
        return self.footprints.get(target, self.default_unknown_model_ram_mb)

    def record_observed_footprint(self, model_name: str, delta_mb: int) -> None:
        """Records observed RAM delta after a real load to improve future estimates."""
        if delta_mb < 500:
            return
        current = self.footprints.get(model_name)
        if current:
            # Weighted average: 70% observed, 30% prior
            new_est = int(current * 0.3 + delta_mb * 0.7)
        else:
            new_est = int(delta_mb)
        self.footprints[model_name] = new_est
        logger.info(f"Footprint de RAM atualizado para '{model_name}': {new_est} MB (delta observado: {delta_mb} MB).")
        self._save_footprints()

    def start_idle_watcher(self) -> None:
        """Starts background daemon thread that auto-unloads model after idle period."""
        if self._watcher_thread and self._watcher_thread.is_alive():
            return
        self._stop_watcher.clear()
        self._watcher_thread = threading.Thread(
            target=self._idle_watcher_loop,
            name="LLMIdleWatcher",
            daemon=True
        )
        self._watcher_thread.start()
        logger.info(f"LLMResourceManager idle watcher started (timeout: {self.idle_unload_seconds}s).")

    def stop_idle_watcher(self) -> None:
        """Stops background idle watcher thread."""
        self._stop_watcher.set()
        if self._watcher_thread and self._watcher_thread.is_alive():
            self._watcher_thread.join(timeout=2.0)

    def is_local_provider(self) -> bool:
        """
        Returns True if the current configuration uses a local LLM provider.
        If a remote provider (Gemini, OpenAI) is configured, returns False.
        """
        p_name = os.getenv("LLM_PROVIDER", "").lower()
        if p_name:
            return p_name in ["local", "lmstudio", "ollama", "vllm"]
        # Auto-detection hierarchy: remote keys take precedence
        if os.getenv("GEMINI_API_KEY") or os.getenv("OPENAI_API_KEY"):
            return False
        return True

    def check_memory_guard(
        self,
        model_name: Optional[str] = None,
        required_mb: Optional[int] = None
    ) -> Tuple[bool, str]:
        """
        Verifies that system has sufficient free RAM before loading local LLM.
        Formula: required_free_ram = estimated_model_ram_mb + safety_reserve_mb
        Prevents Windows thrashing and extreme memory pressure.
        """
        target_model = model_name or self.default_model
        if required_mb is not None:
            required_free = required_mb
            est_ram = max(0, required_mb - self.safety_reserve_mb)
        else:
            est_ram = self.get_estimated_model_ram(target_model)
            required_free = est_ram + self.safety_reserve_mb

        ram_info = get_system_ram_info()
        free_mb = ram_info["free_mb"]

        if free_mb < required_free:
            msg = (
                f"Memória insuficiente para carregar o LLM local com segurança. "
                f"O modelo '{target_model}' requer ~{est_ram} MB + {self.safety_reserve_mb} MB de reserva "
                f"(total necessário: {required_free} MB). "
                f"Disponível no sistema: {free_mb:.0f} MB."
            )
            return False, msg
        return True, f"Memória suficiente para carga segura ({free_mb:.0f} MB livres >= {required_free} MB requeridos)."

    def get_loaded_models(self, force_refresh: bool = False) -> List[str]:
        """
        Queries LM Studio for currently loaded models in RAM/VRAM via 'lms ps'.
        Caches result for 2 seconds to avoid excessive CLI calls.
        """
        now = time.time()
        if not force_refresh and (now - self._last_loaded_check < 2.0):
            return list(self._cached_loaded_models)

        lms_bin = find_lms_cli()
        if not lms_bin:
            return []

        try:
            res = subprocess.run(
                [lms_bin, "ps"],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=5.0
            )
            out = res.stdout or ""
            if "No models are currently loaded" in out:
                self._cached_loaded_models = []
            else:
                models = []
                lines = [line.strip() for line in out.strip().splitlines() if line.strip()]
                header_found = False
                for line in lines:
                    if "IDENTIFIER" in line and "MODEL" in line:
                        header_found = True
                        continue
                    if header_found:
                        parts = line.split()
                        if parts:
                            models.append(parts[0])
                self._cached_loaded_models = models

            self._last_loaded_check = now
            return list(self._cached_loaded_models)
        except Exception as e:
            logger.debug(f"Failed to query loaded models via lms ps: {e}")
            return []

    def is_server_reachable(self) -> bool:
        """Checks if local LM Studio API endpoint (port 1234) is reachable."""
        try:
            req = urllib.request.Request("http://localhost:1234/v1/models", method="GET")
            with urllib.request.urlopen(req, timeout=1.0) as resp:
                return resp.status == 200
        except Exception:
            return False

    def get_status(self) -> Dict[str, Any]:
        """
        Returns full lifecycle status dictionary suitable for Studio UI.
        States: OFFLINE, UNLOADED, LOADING, READY, BUSY, IDLE
        """
        ram = get_system_ram_info()
        is_local = self.is_local_provider()

        if not is_local:
            return {
                "state": "REMOTE",
                "is_local": False,
                "provider": os.getenv("LLM_PROVIDER", "gemini"),
                "model": "cloud_model",
                "loaded_models": [],
                "managed_model": None,
                "memory": ram,
                "idle_seconds": 0.0,
                "active_sessions": self._active_sessions,
                "message": "Provider remoto em uso (não requer gerenciamento local de RAM)."
            }

        server_ok = self.is_server_reachable()
        if not server_ok:
            target_model = self._managed_model or self.default_model
            est_ram = self.get_estimated_model_ram(target_model)
            req_free = est_ram + self.safety_reserve_mb
            return {
                "state": LLMState.OFFLINE,
                "is_local": True,
                "provider": "lmstudio",
                "model": self.default_model,
                "managed_model": None,
                "loaded_models": [],
                "estimated_ram_mb": est_ram,
                "safety_reserve_mb": self.safety_reserve_mb,
                "required_free_mb": req_free,
                "memory": ram,
                "idle_seconds": 0.0,
                "active_sessions": 0,
                "message": "Servidor LM Studio não detectado na porta 1234."
            }

        target_model = self._managed_model or self.default_model
        est_ram = self.get_estimated_model_ram(target_model)
        req_free = est_ram + self.safety_reserve_mb

        if self._is_loading:
            state = LLMState.LOADING
        else:
            loaded = self.get_loaded_models()
            if not loaded:
                state = LLMState.UNLOADED
            elif self._is_busy:
                state = LLMState.BUSY
            elif self._active_sessions > 0:
                state = LLMState.READY
            else:
                state = LLMState.IDLE

        idle_sec = max(0.0, round(time.time() - self._last_activity_time, 1))

        return {
            "state": state,
            "is_local": True,
            "provider": "lmstudio",
            "model": target_model,
            "managed_model": self._managed_model,
            "loaded_models": self._cached_loaded_models,
            "estimated_ram_mb": est_ram,
            "safety_reserve_mb": self.safety_reserve_mb,
            "required_free_mb": req_free,
            "memory": ram,
            "idle_seconds": idle_sec,
            "idle_unload_seconds": self.idle_unload_seconds,
            "active_sessions": self._active_sessions,
            "message": "Pronto para inferência." if state in [LLMState.READY, LLMState.IDLE] else None
        }

    def load_model(self, model_name: Optional[str] = None) -> Tuple[bool, str]:
        """
        Loads the specified model into RAM/VRAM.
        Enforces Memory Guard based on footprint and safety reserve.
        Tracks the loaded model in self._managed_model.
        """
        if not self.is_local_provider():
            return True, "Provider é remoto. Carregamento local ignorado."

        target_model = model_name or self.default_model

        with self._lock:
            # 1. Check if already loaded
            loaded = self.get_loaded_models(force_refresh=True)
            if target_model in loaded:
                self._managed_model = target_model
                self.mark_activity()
                return True, f"Modelo '{target_model}' já está carregado e pronto."

            # 2. Check Memory Guard based on model footprint + safety reserve
            ok, msg = self.check_memory_guard(model_name=target_model)
            if not ok:
                return False, msg

            # 3. If another model was previously loaded by VideoEditor, unload only that model first
            if self._managed_model and self._managed_model != target_model:
                logger.info(f"Descarregando modelo gerenciado anterior ('{self._managed_model}') antes de carregar '{target_model}'...")
                self.unload_model(model_name=self._managed_model, emergency_all=False)

            # 4. Execute load via lms CLI
            lms_bin = find_lms_cli()
            if not lms_bin:
                return False, "Executável 'lms' do LM Studio não encontrado no sistema."

            self._is_loading = True
            logger.info(f"Carregando modelo local '{target_model}' via lms load...")

        t0 = time.time()
        ram_before = get_system_ram_info()

        try:
            res = subprocess.run(
                [lms_bin, "load", target_model],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=90.0
            )
            elapsed = time.time() - t0
            out = res.stdout or ""

            if res.returncode == 0 or "Model loaded successfully" in out or "already loaded" in out:
                ram_after = get_system_ram_info()
                delta_ram = int(ram_after["used_mb"] - ram_before["used_mb"])
                if delta_ram >= 500:
                    self.record_observed_footprint(target_model, delta_ram)

                with self._lock:
                    self._is_loading = False
                    self._managed_model = target_model
                    self.mark_activity()
                    self.get_loaded_models(force_refresh=True)
                logger.info(f"Modelo '{target_model}' carregado com sucesso em {elapsed:.1f}s.")
                return True, f"Modelo '{target_model}' carregado com sucesso ({elapsed:.1f}s)."
            else:
                with self._lock:
                    self._is_loading = False
                err_msg = f"Falha ao carregar modelo '{target_model}': {out.strip()}"
                logger.error(err_msg)
                return False, err_msg
        except subprocess.TimeoutExpired:
            with self._lock:
                self._is_loading = False
            return False, f"Timeout de 90s ao carregar modelo '{target_model}'."
        except Exception as e:
            with self._lock:
                self._is_loading = False
            return False, f"Erro inesperado ao carregar modelo: {e}"

    def unload_model(
        self,
        model_name: Optional[str] = None,
        emergency_all: bool = False
    ) -> Tuple[bool, str]:
        """
        Unloads local model from memory.
        By default, unloads ONLY the specific model loaded by VideoEditor,
        avoiding interference with other models loaded by other projects in LM Studio.
        'lms unload --all' is only executed if emergency_all is explicitly True.
        """
        if not self.is_local_provider():
            return True, "Provider é remoto. Descarregamento local ignorado."

        lms_bin = find_lms_cli()
        if not lms_bin:
            return False, "Executável 'lms' do LM Studio não encontrado."

        target_model = model_name or self._managed_model or self.default_model

        with self._lock:
            loaded = self.get_loaded_models(force_refresh=True)
            if not emergency_all and target_model not in loaded:
                self._managed_model = None
                return True, f"Modelo '{target_model}' não está carregado."
            if emergency_all and not loaded:
                self._managed_model = None
                return True, "Nenhum modelo estava carregado."

        if emergency_all:
            logger.info("Executando emergency cleanup: descarregando TODOS os modelos do LM Studio...")
            cmd = [lms_bin, "unload", "--all"]
        else:
            logger.info(f"Descarregando modelo gerenciado '{target_model}' do LM Studio...")
            cmd = [lms_bin, "unload", target_model]

        try:
            res = subprocess.run(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30.0
            )
            with self._lock:
                if not emergency_all and self._managed_model == target_model:
                    self._managed_model = None
                elif emergency_all:
                    self._managed_model = None
                self.get_loaded_models(force_refresh=True)
            logger.info(f"Modelo {'(todos)' if emergency_all else target_model} descarregado com sucesso. RAM liberada.")
            return True, f"Modelo {'(todos)' if emergency_all else target_model} descarregado com sucesso."
        except Exception as e:
            logger.error(f"Erro ao descarregar modelo: {e}")
            return False, f"Erro ao descarregar: {e}"

    def ensure_loaded(self, model_name: Optional[str] = None) -> None:
        """
        Ensures model is loaded before an inference call.
        Raises RuntimeError with helpful message if RAM is insufficient or load fails.
        """
        if not self.is_local_provider():
            return

        target_model = model_name or self.default_model
        loaded = self.get_loaded_models()
        if target_model in loaded:
            self._managed_model = target_model
            self.mark_activity()
            return

        success, msg = self.load_model(target_model)
        if not success:
            raise RuntimeError(msg)

    def mark_activity(self) -> None:
        """Updates last activity timestamp."""
        with self._lock:
            self._last_activity_time = time.time()

    def mark_busy(self, busy: bool = True) -> None:
        """Marks inference task as actively executing."""
        with self._lock:
            self._is_busy = busy
            if not busy:
                self._last_activity_time = time.time()

    @contextmanager
    def session(
        self,
        task_name: str = "LLM Session",
        model_name: Optional[str] = None,
        unload_on_exit: bool = False
    ):
        """
        Session context manager for batching LLM operations.
        Ensures model is loaded once at session start, keeps it active across
        sequential tasks, and starts idle timer upon exit.
        """
        logger.info(f"=== BEGIN LLM SESSION: '{task_name}' ===")
        if self.is_local_provider():
            self.ensure_loaded(model_name)

        with self._lock:
            self._active_sessions += 1

        try:
            yield self
        finally:
            with self._lock:
                self._active_sessions = max(0, self._active_sessions - 1)
                self._last_activity_time = time.time()
            logger.info(f"=== END LLM SESSION: '{task_name}' (Active sessions: {self._active_sessions}) ===")
            if unload_on_exit and self._active_sessions == 0:
                self.unload_model(emergency_all=False)

    def _idle_watcher_loop(self) -> None:
        """Background loop monitoring idle timeout and unloading managed model."""
        while not self._stop_watcher.is_set():
            time.sleep(5.0)
            if not self.is_local_provider():
                continue

            with self._lock:
                if self._active_sessions > 0 or self._is_busy or self._is_loading:
                    continue

                idle_duration = time.time() - self._last_activity_time
                if idle_duration >= self.idle_unload_seconds:
                    loaded = self.get_loaded_models()
                    target = self._managed_model or self.default_model
                    if target in loaded:
                        logger.info(
                            f"LLM ocioso por {idle_duration:.1f}s (limite: {self.idle_unload_seconds}s). "
                            f"Descarregando modelo gerenciado '{target}' para liberar RAM..."
                        )
                        self.unload_model(model_name=target, emergency_all=False)

# Global Singleton Accessor
_RESOURCE_MANAGER: Optional[LLMResourceManager] = None

def get_llm_resource_manager() -> LLMResourceManager:
    global _RESOURCE_MANAGER
    if _RESOURCE_MANAGER is None:
        _RESOURCE_MANAGER = LLMResourceManager()
    return _RESOURCE_MANAGER
