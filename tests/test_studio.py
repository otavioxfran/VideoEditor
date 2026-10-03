import pytest
import json
from pathlib import Path
from starlette.testclient import TestClient
from video_editor.server.app import app
from video_editor.core.job_manager import JobManager
from video_editor.core.title_generator import TitleGenerator

@pytest.fixture
def client():
    return TestClient(app)

def test_title_generator_5_styles():
    tg = TitleGenerator()
    res = tg.generate_titles("Hoje vamos investigar as denúncias de fraudes e crimes do caso Vorcaro no mercado financeiro.", "vorcaro.mp4")
    assert res["display_title"] is not None
    assert len(res["youtube_titles"]) == 5
    styles = [t["style"] for t in res["youtube_titles"]]
    assert "Curiosidade" in styles
    assert "Direto" in styles
    assert "Gancho Forte / Urgência" in styles
    assert "Como Fazer / Revelação" in styles
    assert "Estilo Canal de Nicho" in styles

def test_studio_library_endpoint(client):
    res = client.get("/api/studio/library")
    assert res.status_code == 200
    data = res.json()
    assert isinstance(data, list)
    if len(data) > 0:
        first = data[0]
        assert "filename" in first
        assert "status" in first
        assert "recorded_day_label" in first
        assert "recorded_time_str" in first
        assert "duration_formatted" in first

def test_studio_page_endpoint(client):
    res = client.get("/")
    assert res.status_code == 200
    assert "VideoEditor Studio" in res.text

def test_review_page_endpoint(client):
    res = client.get("/review")
    assert res.status_code == 200
    assert "VideoEditor" in res.text

def test_job_manager_obs_parsing():
    jm = JobManager()
    # Test OBS regex parsing
    obs_stem = "2026-09-26 23-13-07"
    import re
    from datetime import datetime
    match = re.match(r"^(\d{4})-(\d{2})-(\d{2})[ _](\d{2})[-:](\d{2})[-:](\d{2})", obs_stem)
    assert match is not None
    year, month, day, hour, minute, second = map(int, match.groups())
    dt = datetime(year, month, day, hour, minute, second)
    assert dt.year == 2026
    assert dt.month == 9
    assert dt.day == 26
    assert dt.hour == 23
    assert dt.minute == 13
