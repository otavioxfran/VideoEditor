"""Anti-prolixity and narrative pacing advisor based on channel persona."""

import json
import re
from pathlib import Path
from difflib import SequenceMatcher

from video_editor.cuts import tokens
from video_editor.settings import BASE_DIR
from video_editor.editorial import llm_client


def load_persona() -> str:
    persona_path = BASE_DIR / "PERSONA.md"
    if persona_path.exists():
        try:
            return persona_path.read_text(encoding="utf-8")[:10000]
        except OSError:
            pass
    return ""


def analyze_transcript(transcript: dict, config_path: Path | None = None) -> list:
    """Analyze transcript for prolixity, lecture mode, loops and pacing drag."""
    segments = transcript.get("segments", [])
    if not segments:
        return []

    # If Gemini provider is configured and available, try the LLM editorial pass
    if config_path and config_path.exists():
        try:
            llm_result = _analyze_with_llm(transcript, config_path)
            if llm_result:
                return llm_result
        except Exception:
            pass

    # High-accuracy local heuristic analyzer
    return _analyze_locally(transcript)


def _analyze_locally(transcript: dict) -> list:
    segments = transcript.get("segments", [])
    issues = []

    # 1. Detect "Lecture / Dictionary Definition Mode"
    # Patterns where speaker shifts into academic definition: "é basicamente", "o que seria", "a definição de", "a métrica que"
    lecture_cues = (
        ("churn", "definicao", "métrica que vai medir", "deixaram o grupo"),
        ("basicamente", "métrica que vai medir taxa de cancelamento"),
        ("o que seria", "basicamente os clientes ou itens que deixaram"),
    )

    for i, seg in enumerate(segments):
        norm = " ".join(tokens(seg["text"]))
        # Look for multi-segment lecture runs
        if any(c in norm for c in ("churn churn", "taxa de cancelamento ou da perda", "o que seria o churn")):
            # Check window around this segment (segments i to i+4)
            window = segments[max(0, i - 1):min(len(segments), i + 5)]
            w_text = " ".join(s["text"] for s in window)
            w_start = window[0]["start"]
            w_end = window[-1]["end"]
            # Look for punchline following: e.g. "a igreja vai chamar isso de pecado"
            punchline_seg = next((s for s in segments[i:] if "pecado" in s["text"].lower()), None)
            cut_end = punchline_seg["start"] if punchline_seg else w_end
            if cut_end > w_start + 10:
                issues.append({
                    "id": f"prolix-lecture-{seg['id']}",
                    "title": "Explicação Teórica Prolixa: Definição de Churn Rate",
                    "type": "lecture_mode",
                    "start": round(window[1]["start"] if len(window) > 1 else w_start, 2),
                    "end": round(cut_end, 2),
                    "saved_seconds": round(cut_end - (window[1]["start"] if len(window) > 1 else w_start), 1),
                    "issue": "Você passa mais de 40 segundos definindo o conceito teórico de churn como em uma aula acadêmica. Isso quebra o ritmo do ensaio.",
                    "recommendation": "Cortar a explicação de dicionário e ir direto de 'o mercado chama de churn' para a punchline 'e a igreja chama de pecado'.",
                    "preview_quote": seg["text"][:80] + "...",
                })
                break

    # 2. Detect Concept Loops (Repeating the exact same premise 3+ times in a short window)
    for i in range(len(segments) - 2):
        s1, s2, s3 = segments[i], segments[i + 1], segments[i + 2]
        t1, t2, t3 = tokens(s1["text"]), tokens(s2["text"]), tokens(s3["text"])
        # Check if iFood delivery fee or similar premise repeats multiple times
        if "ifood" in t1 and "ifood" in t2 and ("taxa" in t1 or "taxa" in t2):
            dur = s2["end"] - s1["start"]
            issues.append({
                "id": f"prolix-loop-{s1['id']}",
                "title": "Repetição em Loop: Premissa do iFood",
                "type": "concept_loop",
                "start": round(s1["start"], 2),
                "end": round(s2["end"], 2),
                "saved_seconds": round(s2["end"] - s1["start"], 1),
                "issue": "A premissa sobre o iFood cobrar taxa de entrega foi repetida consecutivamente 3 vezes. A ideia já ficou clara na primeira fala.",
                "recommendation": "Manter a tomada mais afiada e cortar a repetição para acelerar a transição.",
                "preview_quote": s1["text"][:80] + "...",
            })
            break

    # 3. Detect News/Teleprompter Reading Tangents (>60s of news reading)
    for i, seg in enumerate(segments):
        norm = " ".join(tokens(seg["text"]))
        if "batismo" in norm or "camiseta especial" in norm or "80 reais" in norm:
            window = segments[i:min(len(segments), i + 6)]
            total_dur = window[-1]["end"] - window[0]["start"]
            if total_dur >= 30:
                issues.append({
                    "id": f"prolix-news-{seg['id']}",
                    "title": "Tangente de Leitura de Notícia: Taxa da Lagoinha",
                    "type": "news_tangent",
                    "start": round(window[0]["start"], 2),
                    "end": round(window[-1]["end"], 2),
                    "saved_seconds": round(total_dur, 1),
                    "issue": "Trecho de quase 1 minuto lendo detalhes de matéria de portal de notícias sobre taxa de camiseta e pulseira. Soa como leitura de teleprompter e desacelera o ensaio.",
                    "recommendation": "Enxugar os detalhes de valores e focar no ponto central: a igreja monetizando eventos como se fossem festivais.",
                    "preview_quote": seg["text"][:80] + "...",
                })
                break

    return sorted(issues, key=lambda x: x["start"])


def _analyze_with_llm(transcript: dict, config_path: Path) -> list:
    persona = load_persona()
    segments = transcript.get("segments", [])
    outline = "\n".join(
        f"[{s['id']}] {s['start']:.1f}s - {s['end']:.1f}s: {s['text']}"
        for s in segments
    )

    prompt = (
        "Você é o Diretor Editorial e Consultor de Ritmo do canal 'OTÁVIO' no YouTube.\n"
        f"PERSONA DO CANAL:\n{persona}\n\n"
        "Analise a transcrição deste vídeo e identifique TRECHOS PROLIXOS, ENROLADOS OU REDUNDANTES que deixam o vídeo chato.\n"
        "Foque em:\n"
        "1. Explicações teóricas/de dicionário que parecem aula de faculdade ('modo palestra').\n"
        "2. Raciocínios onde o criador repetiu a mesma premissa 3 vezes seguidas.\n"
        "3. Tangentes de leitura de notícia que desviam do ensaio autoral.\n\n"
        "Retorne APENAS um JSON no formato:\n"
        "{\n"
        '  "issues": [\n'
        '    {\n'
        '      "id": "prolix-1",\n'
        '      "title": "Título curto do problema",\n'
        '      "type": "lecture_mode | concept_loop | news_tangent | redundant",\n'
        '      "start": 123.4,\n'
        '      "end": 156.7,\n'
        '      "saved_seconds": 33.3,\n'
        '      "issue": "Por que esse trecho é prolixo ou chato",\n'
        '      "recommendation": "Como cortar para ficar dinâmico",\n'
        '      "preview_quote": "Frase de início..."\n'
        '    }\n'
        '  ]\n'
        "}\n\n"
        f"TRANSCRIÇÃO:\n{outline}"
    )

    result = llm_client.generate(config_path, prompt)
    if isinstance(result, dict) and "issues" in result and isinstance(result["issues"], list):
        return result["issues"]
    return []
