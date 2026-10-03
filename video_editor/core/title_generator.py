import os
import re
import json
import logging
from datetime import datetime
from pathlib import Path
from typing import List, Dict, Any, Optional

from video_editor.core.persona import load_persona, PersonaContext

logger = logging.getLogger(__name__)

class TitleGenerator:
    """
    Generates friendly job display titles and 3-5 clickable YouTube title suggestions
    from the video transcript using the channel's PERSONA.md context when available,
    without ever touching the source video file name.
    """

    def __init__(self):
        self.api_key = os.getenv("GEMINI_API_KEY")
        self.client = None
        if self.api_key:
            try:
                from google import genai
                self.client = genai.Client(api_key=self.api_key)
                logger.info("Gemini client ready for title generation.")
            except Exception as e:
                logger.warning(f"Could not initialize Gemini for titles: {e}")

    def generate_titles(
        self,
        transcript_text: str,
        source_filename: str,
        job_dir: Optional[Path] = None
    ) -> Dict[str, Any]:
        """
        Generates display_title and 3-5 youtube_titles incorporating PERSONA.md context.
        Saves to job_metadata.json with persona provenance if job_dir is provided.
        """
        persona = load_persona()
        clean_text = re.sub(r"\s+", " ", transcript_text).strip()
        first_chunk = clean_text[:2500] if clean_text else ""

        display_title = None
        youtube_titles = []

        # 1. Try LLM if available, injecting PERSONA.md
        if self.client and first_chunk:
            try:
                persona_guidance = ""
                if persona.is_active:
                    persona_guidance = (
                        "Você deve seguir RIGOROSAMENTE a seguinte persona editorial do canal:\n"
                        "=== PERSONA EDITORIAL ===\n"
                        f"{persona.content}\n"
                        "=========================\n"
                        "DIRETRIZES FUNDAMENTAIS DE TÍTULO DA PERSONA:\n"
                        "- NUNCA use clichês proibidos como: 'A verdade sobre', 'Ninguém te conta', 'Você precisa saber', 'Chocante', 'Revelado', 'Investigação profunda'.\n"
                        "- Prefira frases simples, perguntas fortes, contradições humanas ou observações de 4 a 12 palavras.\n"
                        "- Quanto mais brutal o título, mais rigoroso o vídeo.\n"
                        "- Tom: brasileiro, informal, inteligente, irônico, deadpan, sem parecer copywriter genérico.\n\n"
                    )

                prompt = (
                    f"{persona_guidance}"
                    "Com base na seguinte transcrição inicial do vídeo:\n"
                    f"\"{first_chunk}\"\n\n"
                    "Gere:\n"
                    "1. display_title: Um nome descritivo e amigável para o projeto no editor (máx 6 palavras, em Title Case).\n"
                    "2. youtube_titles: Uma lista com 5 títulos nos seguintes estilos específicos:\n"
                    "   - Curiosidade (sem clichês óbvios)\n"
                    "   - Direto\n"
                    "   - Gancho forte / urgência\n"
                    "   - Como fazer / revelação\n"
                    "   - Estilo canal de nicho\n\n"
                    "Responda EXCLUSIVAMENTE em formato JSON:\n"
                    "{\n"
                    "  \"display_title\": \"...\",\n"
                    "  \"youtube_titles\": [\n"
                    "    {\"style\": \"Curiosidade\", \"title\": \"...\"},\n"
                    "    {\"style\": \"Direto\", \"title\": \"...\"},\n"
                    "    {\"style\": \"Gancho Forte / Urgência\", \"title\": \"...\"},\n"
                    "    {\"style\": \"Como Fazer / Revelação\", \"title\": \"...\"},\n"
                    "    {\"style\": \"Estilo Canal de Nicho\", \"title\": \"...\"}\n"
                    "  ]\n"
                    "}"
                )
                response = self.client.models.generate_content(
                    model="gemini-2.5-flash",
                    contents=prompt
                )
                if response and response.text:
                    text_res = response.text.strip()
                    # Strip markdown code fences if present
                    text_res = re.sub(r"^```json\s*", "", text_res)
                    text_res = re.sub(r"^```\s*", "", text_res)
                    text_res = re.sub(r"\s*```$", "", text_res)
                    parsed = json.loads(text_res)
                    display_title = parsed.get("display_title")
                    raw_y_titles = parsed.get("youtube_titles", [])
                    # Normalize titles into list of dicts
                    norm_titles = []
                    styles_default = ["Curiosidade", "Direto", "Gancho Forte / Urgência", "Como Fazer / Revelação", "Estilo Canal de Nicho"]
                    for idx, item in enumerate(raw_y_titles):
                        if isinstance(item, dict):
                            norm_titles.append(item)
                        elif isinstance(item, str):
                            style = styles_default[idx] if idx < len(styles_default) else "Destaque"
                            norm_titles.append({"style": style, "title": item})
                    youtube_titles = norm_titles
                    logger.info("Titles generated via Gemini with Persona context successfully.")
            except Exception as e:
                logger.warning(f"Gemini title generation failed: {e}. Falling back to heuristic generator.")

        # 2. Heuristic fallback (fast, offline, respects PERSONA.md style)
        if not display_title or not youtube_titles:
            h_display, h_youtube = self._generate_heuristic_titles(clean_text, source_filename, persona=persona)
            if not display_title:
                display_title = h_display
            if not youtube_titles:
                youtube_titles = h_youtube

        result = {
            "display_title": display_title,
            "source_filename": source_filename,
            "youtube_titles": youtube_titles,
            "persona_file": str(persona.file_path) if persona.file_path else None,
            "persona_hash": persona.file_hash,
            "persona_name": persona.name,
            "persona_last_modified": persona.last_modified,
            "generated_at": datetime.now().isoformat()
        }

        # Save job_metadata.json
        if job_dir:
            meta_path = Path(job_dir) / "job_metadata.json"
            try:
                with open(meta_path, "w", encoding="utf-8") as f:
                    json.dump(result, f, ensure_ascii=False, indent=2)
                logger.info(f"Saved job_metadata.json to {meta_path}")
            except Exception as e:
                logger.warning(f"Could not save job_metadata.json: {e}")

        return result

    def _generate_heuristic_titles(
        self,
        text: str,
        source_filename: str,
        persona: Optional[PersonaContext] = None
    ) -> tuple[str, List[Dict[str, str]]]:
        """Extracts key themes from transcript offline, adapting style to Persona."""
        stem = Path(source_filename).stem
        is_persona = persona and persona.is_active

        if not text:
            clean_name = stem.replace("_", " ").replace("-", " ")
            if is_persona:
                return f"{clean_name.title()}", [
                    {"style": "Curiosidade", "title": f"Por Que Todo Mundo Continua Falando de {clean_name.title()}?"},
                    {"style": "Direto", "title": f"{clean_name.title()}: O Que Realmente Acontece"},
                    {"style": "Gancho Forte / Urgência", "title": f"Talvez Mentiram Pra Você Sobre {clean_name.title()}"},
                    {"style": "Como Fazer / Revelação", "title": f"Como Funciona na Prática: {clean_name.title()}"},
                    {"style": "Estilo Canal de Nicho", "title": f"A Grande Contradição de {clean_name.title()}"}
                ]
            else:
                return f"Vídeo {clean_name}", [
                    {"style": "Curiosidade", "title": f"O Que Aconteceu Com {clean_name.title()}?"},
                    {"style": "Direto", "title": f"{clean_name.title()}: Toda a História"},
                    {"style": "Gancho Forte / Urgência", "title": f"Atenção Sobre {clean_name.title()}"},
                    {"style": "Como Fazer / Revelação", "title": f"Como Funciona: {clean_name.title()}"},
                    {"style": "Estilo Canal de Nicho", "title": f"Análise Completa: {clean_name.title()}"}
                ]

        # Extract meaningful words (skip common Portuguese stopwords)
        stopwords = {
            "o", "a", "os", "as", "um", "uma", "de", "do", "da", "em", "no", "na",
            "por", "para", "com", "não", "que", "se", "eu", "você", "ele", "ela",
            "nós", "eles", "esse", "essa", "isso", "este", "esta", "isto", "mais",
            "muito", "aqui", "então", "gente", "pessoal", "falar", "vídeo", "hoje",
            "quero", "olá", "bem-vindos", "canal", "vamos", "sobre", "como", "porque",
            "para", "todo", "toda", "todos", "todas"
        }

        words = re.findall(r"\b[A-Za-zÀ-ÿ]{4,}\b", text.lower())
        meaningful = [w for w in words if w not in stopwords]

        # Find most frequent keywords
        freq: Dict[str, int] = {}
        for w in meaningful:
            freq[w] = freq.get(w, 0) + 1

        top_words = sorted(freq.keys(), key=lambda w: freq[w], reverse=True)[:3]
        topic = " ".join(top_words).title() if top_words else "Conteúdo Sem Título"

        # Check for strong punchline or question in the first 2 sentences
        sentences = re.split(r"[.?!]\s+", text[:400])
        display_title = topic
        if sentences and len(sentences[0].split()) >= 3 and len(sentences[0].split()) <= 8:
            display_title = sentences[0].strip().title()

        if is_persona:
            # Persona style: avoids generic cliches, prefers direct observation, contradiction or strong question
            youtube_titles = [
                {"style": "Curiosidade", "title": f"Por Que Todo Mundo Erra Com {topic}?"},
                {"style": "Direto", "title": f"{topic}: O Que Realmente Está Acontecendo"},
                {"style": "Gancho Forte / Urgência", "title": f"Talvez Mentiram Pra Você Sobre {topic}"},
                {"style": "Como Fazer / Revelação", "title": f"A Lógica Oculta Por Trás de {topic}"},
                {"style": "Estilo Canal de Nicho", "title": f"A Grande Contradição de {topic}"}
            ]
        else:
            youtube_titles = [
                {"style": "Curiosidade", "title": f"O Que Aconteceu no Caso {topic}?"},
                {"style": "Direto", "title": f"{topic}: Toda a História Explicada"},
                {"style": "Gancho Forte / Urgência", "title": f"O Que Você Precisa Saber Sobre {topic}"},
                {"style": "Como Fazer / Revelação", "title": f"A Linha do Tempo e os Fatos de {topic}"},
                {"style": "Estilo Canal de Nicho", "title": f"Análise Completa: O Caso {topic}"}
            ]

        return display_title, youtube_titles
