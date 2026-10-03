import pytest
from pathlib import Path
from starlette.testclient import TestClient
from video_editor.server.app import app
from video_editor.core.persona import load_persona, get_persona_context, reload_persona
from video_editor.core.title_generator import TitleGenerator

@pytest.fixture
def client():
    return TestClient(app)

def test_load_persona_from_file():
    persona = load_persona()
    assert persona.is_active is True
    assert persona.name == "OTÁVIO"
    assert persona.file_hash is not None
    assert len(persona.file_hash) == 64
    assert persona.last_modified is not None
    assert "OTÁVIO" in persona.content

def test_get_persona_context():
    ctx = get_persona_context()
    assert ctx["is_active"] is True
    assert ctx["name"] == "OTÁVIO"
    assert ctx["status"] == "Ativa"
    assert ctx["file_hash"] is not None

def test_load_persona_missing_file(tmp_path):
    missing_path = tmp_path / "NON_EXISTENT_PERSONA.md"
    persona = load_persona(force_reload=True, file_path=missing_path)
    assert persona.is_active is False
    assert persona.name == "Neutro"
    assert persona.file_hash is None
    # Reset back to default
    load_persona(force_reload=True)

def test_title_generator_embeds_persona_metadata():
    tg = TitleGenerator()
    res = tg.generate_titles(
        "A gente inventou reuniões para parecer que estamos trabalhando duro enquanto nada acontece.",
        "reuniao.mp4"
    )
    assert res["persona_name"] == "OTÁVIO"
    assert res["persona_hash"] is not None
    assert res["persona_file"] is not None
    assert res["persona_last_modified"] is not None

    # Check that forbidden cliches from PERSONA.md are avoided
    forbidden = ["A VERDADE SOBRE", "NINGUÉM TE CONTA", "VOCÊ PRECISA SABER", "CHOCANTE", "REVELADO", "INVESTIGAÇÃO PROFUNDA"]
    for t in res["youtube_titles"]:
        title_text = t["title"].upper()
        for f in forbidden:
            assert f not in title_text, f"Forbidden phrase '{f}' found in title: {t['title']}"

def test_persona_endpoints(client):
    res = client.get("/api/persona")
    assert res.status_code == 200
    data = res.json()
    assert data["name"] == "OTÁVIO"
    assert data["is_active"] is True

    res_reload = client.post("/api/persona/reload")
    assert res_reload.status_code == 200
    data_reload = res_reload.json()
    assert data_reload["name"] == "OTÁVIO"
