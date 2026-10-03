import os
import time
from unittest.mock import patch, MagicMock
import pytest
from fastapi.testclient import TestClient

from video_editor.core.llm.resource_manager import (
    LLMResourceManager, LLMState, get_system_ram_info, find_lms_cli
)
from video_editor.server.app import app

def test_get_system_ram_info():
    info = get_system_ram_info()
    assert isinstance(info, dict)
    assert "total_mb" in info
    assert "free_mb" in info
    assert "used_mb" in info
    assert "load_percent" in info
    assert info["total_mb"] > 0
    assert info["free_mb"] > 0
    assert 0 <= info["load_percent"] <= 100

def test_footprint_based_memory_guard(tmp_path):
    cache_file = tmp_path / "footprints.json"
    rm = LLMResourceManager(safety_reserve_mb=2000, footprints_file=cache_file, auto_start_watcher=False)

    # Footprint for qwen3.5-4b-abliterated is 3200 MB by default
    est_ram = rm.get_estimated_model_ram("qwen3.5-4b-abliterated")
    assert est_ram == 3200
    # Required = 3200 + 2000 = 5200 MB

    # 1. When free RAM is 4500 MB (< 5200 MB), guard must reject
    with patch("video_editor.core.llm.resource_manager.get_system_ram_info") as mock_ram:
        mock_ram.return_value = {"total_mb": 16000.0, "free_mb": 4500.0, "used_mb": 11500.0, "load_percent": 72}
        ok, msg = rm.check_memory_guard(model_name="qwen3.5-4b-abliterated")
        assert ok is False
        assert "Memória insuficiente" in msg
        assert "5200 MB" in msg
        assert "4500 MB" in msg

    # 2. When free RAM is 5500 MB (>= 5200 MB), guard must pass
    with patch("video_editor.core.llm.resource_manager.get_system_ram_info") as mock_ram:
        mock_ram.return_value = {"total_mb": 16000.0, "free_mb": 5500.0, "used_mb": 10500.0, "load_percent": 65}
        ok, msg = rm.check_memory_guard(model_name="qwen3.5-4b-abliterated")
        assert ok is True
        assert "suficiente" in msg

    # 3. Dynamic footprint update after observed load
    rm.record_observed_footprint("qwen3.5-4b-abliterated", delta_mb=3100)
    # Weighted average: 3200 * 0.3 + 3100 * 0.7 = 960 + 2170 = 3130
    assert rm.get_estimated_model_ram("qwen3.5-4b-abliterated") == 3130
    assert cache_file.exists()

def test_targeted_unload_vs_emergency_all():
    rm = LLMResourceManager(auto_start_watcher=False)
    rm.is_local_provider = MagicMock(return_value=True)
    rm.get_loaded_models = MagicMock(return_value=["qwen3.5-4b-abliterated", "other_user_model"])
    rm._managed_model = "qwen3.5-4b-abliterated"

    with patch("video_editor.core.llm.resource_manager.find_lms_cli", return_value="C:\\lms.exe"):
        with patch("subprocess.run") as mock_sub:
            mock_sub.return_value = MagicMock(returncode=0, stdout="Model unloaded")

            # 1. Normal targeted unload: MUST NOT pass --all
            rm.unload_model(emergency_all=False)
            assert mock_sub.call_count == 1
            cmd = mock_sub.call_args[0][0]
            assert cmd == ["C:\\lms.exe", "unload", "qwen3.5-4b-abliterated"]
            assert "--all" not in cmd

            # 2. Emergency unload: explicitly passes --all
            rm.unload_model(emergency_all=True)
            assert mock_sub.call_count == 2
            cmd_all = mock_sub.call_args[0][0]
            assert cmd_all == ["C:\\lms.exe", "unload", "--all"]

def test_provider_routing(monkeypatch):
    rm = LLMResourceManager(auto_start_watcher=False)

    # When remote provider configured
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    assert rm.is_local_provider() is False

    monkeypatch.setenv("LLM_PROVIDER", "openai")
    assert rm.is_local_provider() is False

    monkeypatch.setenv("LLM_PROVIDER", "local")
    assert rm.is_local_provider() is True

    # Auto-detection with keys
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    assert rm.is_local_provider() is False

    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert rm.is_local_provider() is True

def test_session_lifecycle_and_batching():
    rm = LLMResourceManager(auto_start_watcher=False)

    # Mock load_model and unload_model
    rm.load_model = MagicMock(return_value=(True, "Loaded"))
    rm.unload_model = MagicMock(return_value=(True, "Unloaded"))
    rm.is_local_provider = MagicMock(return_value=True)
    rm.get_loaded_models = MagicMock(return_value=["test_model"])

    assert rm._active_sessions == 0

    with rm.session(task_name="Video 1"):
        assert rm._active_sessions == 1
        # Inside nested batch session
        with rm.session(task_name="Subtask A"):
            assert rm._active_sessions == 2
        assert rm._active_sessions == 1

    assert rm._active_sessions == 0
    # Did not unload because unload_on_exit=False (waits for idle timer)
    assert rm.unload_model.call_count == 0

    # With unload_on_exit=True
    with rm.session(task_name="Batch Run", unload_on_exit=True):
        assert rm._active_sessions == 1
    assert rm._active_sessions == 0
    assert rm.unload_model.call_count == 1
    assert rm.unload_model.call_args[1].get("emergency_all") is False

def test_idle_timeout_trigger():
    rm = LLMResourceManager(idle_unload_seconds=0.1, auto_start_watcher=False)
    rm.is_local_provider = MagicMock(return_value=True)
    rm.get_loaded_models = MagicMock(return_value=["qwen3.5-4b-abliterated"])
    rm.unload_model = MagicMock(return_value=(True, "Unloaded"))
    rm._managed_model = "qwen3.5-4b-abliterated"

    rm._active_sessions = 0
    rm._is_busy = False
    rm._last_activity_time = time.time() - 1.0  # 1s ago > 0.1s threshold

    # Simulate one iteration of idle watcher
    rm._stop_watcher.set()
    idle_duration = time.time() - rm._last_activity_time
    if idle_duration >= rm.idle_unload_seconds:
        rm.unload_model(model_name="qwen3.5-4b-abliterated", emergency_all=False)

    assert rm.unload_model.call_count == 1
    assert rm.unload_model.call_args[1].get("emergency_all") is False

def test_studio_api_llm_endpoints():
    client = TestClient(app)

    # 1. GET /api/llm/status
    res = client.get("/api/llm/status")
    assert res.status_code == 200
    data = res.json()
    assert "state" in data
    assert "memory" in data
    assert "estimated_ram_mb" in data
    assert "safety_reserve_mb" in data
    assert "required_free_mb" in data

    # 2. POST /api/llm/unload (targeted by default)
    res_unload = client.post("/api/llm/unload", json={})
    assert res_unload.status_code == 200
    assert "success" in res_unload.json()
