import os
import logging
from typing import List
from video_editor.analyzer.base import Flag, SegmentCategory, RiskLevel

logger = logging.getLogger(__name__)

class LLMEnricher:
    """
    Optional LLM pass (using Google Gemini API if GEMINI_API_KEY is available)
    to enrich legal review flags with high-quality, legally defensive alternative phrasing.
    Works completely offline if no API key is present.
    """

    def __init__(self):
        self.api_key = os.getenv("GEMINI_API_KEY")
        self.client = None
        if self.api_key:
            try:
                from google import genai
                self.client = genai.Client(api_key=self.api_key)
                logger.info("Gemini API client initialized for flag enrichment.")
            except Exception as e:
                logger.warning(f"Could not initialize Gemini API: {e}")

    def enrich_flags(self, flags: List[Flag]) -> List[Flag]:
        if not self.client:
            return flags

        legal_flags = [f for f in flags if f.category == SegmentCategory.LEGAL_REVIEW and f.risk_level == RiskLevel.HIGH]
        if not legal_flags:
            return flags

        for flag in legal_flags:
            try:
                prompt = (
                    f"Atue como um consultor editorial e jurídico sênior de canais do YouTube no Brasil.\n"
                    f"O criador falou a seguinte frase em um vídeo:\n"
                    f"\"{flag.transcript}\"\n\n"
                    f"Reescreva esta frase em uma única sentença (em português brasileiro), mantendo o sentido do comentário mas "
                    f"de forma juridicamente defensável, atribuindo as alegações a fontes ou investigações e preservando a presunção de inocência.\n"
                    f"Responda APENAS com a frase reformulada, sem introdução ou aspas extras."
                )
                response = self.client.models.generate_content(
                    model="gemini-2.5-flash",
                    contents=prompt
                )
                if response and response.text:
                    flag.optional_safer_wording = response.text.strip()
                    logger.info(f"Enriched {flag.flag_id} with Gemini safer wording.")
            except Exception as e:
                logger.warning(f"Gemini enrichment failed for {flag.flag_id}: {e}")

        return flags
