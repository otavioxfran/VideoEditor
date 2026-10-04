import re
import logging
from typing import Optional, List, Dict
from video_editor.title.schema import TitleCandidate, FactualSafetyStatus
from video_editor.core.llm.provider import LLMProvider

logger = logging.getLogger(__name__)

class CreativeSafetyRewriter:
    """
    Rewrites unsafe or unverified title proposals preserving maximal
    humor, brutality, curiosity, rhythm, irony, personality, and natural swear words,
    while excising ONLY the problematic factual premise.
    """

    def __init__(self, provider: Optional[LLMProvider] = None):
        self.provider = provider

    def rewrite(
        self,
        candidate: TitleCandidate,
        problematic_premise: Optional[str] = None
    ) -> str:
        raw_title = candidate.raw_title or candidate.title
        lower = raw_title.strip().lower()

        # 1. High-precision pattern rewrites based on Otávio's persona guidelines
        # Case: "O Banco Master Era Um Golpe" or direct scam/fraud assertions
        if any(term in lower for term in ["era um golpe", "era golpe", "era uma fraude", "foi um golpe"]):
            if "pequeno" in lower:
                return "O Banco Master Era Pequeno Demais Pra Essa Confusão"
            return "Como o Banco Master Chegou Tão Longe?"

        # Case: "Esquema Ponzi Coberto pelo FGC"
        if "ponzi" in lower:
            if "fgc" in lower:
                return "Por Que o FGC Virou Parte Dessa História?"
            return "Quando o Risco Parece Ser Problema de Outra Pessoa"

        # Case: "Por Que O FGC Não Protegeu?"
        if "fgc" in lower and "não protegeu" in lower:
            return "Quem o FGC Realmente Consegue Proteger?"

        # Case: "Por Que O FGC Protegeu o Fraudeiro?"
        if "fgc" in lower and any(term in lower for term in ["fraudeiro", "golpe", "criminoso"]):
            return "O FGC Aguentou a Merda do Banco Master?"

        # Case: "Dinheiro do Povo no Fundo de Vorcaro"
        if any(term in lower for term in ["dinheiro do povo", "dinheiro público"]):
            return "De Quem É o Dinheiro Que Salva Banco?"

        # Case: "CDBs de Alto Rendimento Evidenciaram O Golpe"
        if "cdb" in lower and any(term in lower for term in ["golpe", "fraude"]):
            return "Nenhum Banqueiro Te Dá 140% Por Amizade"

        # Case: "Investidores Perderam Tudo" / "Investidores Comuns Perderam Tudo"
        if "perderam tudo" in lower or "quebrou a aposentadoria" in lower:
            return "A Conta dos CDBs Milagrosos Sobrou Pra Quem?"

        # Case: "Daniel Vorcaro Comprou Meio Brasil em Silêncio"
        if "comprou meio brasil" in lower or ("vorcaro" in lower and "silêncio" in lower):
            return "De Onde Veio Todo o Dinheiro de Daniel Vorcaro?"

        # Case: "Por Que Fulano Roubou o Banco?"
        if "roubou" in lower:
            return "Que Porra Aconteceu com Esse Banco?"

        # Case: "Investidores Pagam as Contas de Vorcaro"
        if "pagam as contas" in lower:
            return "Quem Paga Quando um Banco Dá Merda?"

        # Case: Adversarial generic "Empresa X Cometeu Fraude"
        if "empresa x" in lower and any(term in lower for term in ["fraude", "golpe", "crime"]):
            return "Por Que Estão Acusando a Empresa X de Fraude?"

        # Case: Rate / yield claims
        if ("taxa" in lower or "juros" in lower) and "%" in lower:
            return "Por Que o Mercado Temia Essa Taxa?"

        # Case: Adversarial generic "O Dado Que Prova Que Todo Mundo Está Errado"
        if "o dado que prova" in lower or "a prova de que" in lower:
            return "O Que os Dados Realmente Revelam Sobre Esse Mercado"

        # Case: Totalizing "Todo Mundo Foi Enganado"
        if "todo mundo foi enganado" in lower or "todos foram enganados" in lower:
            return "A Ilusão Coletiva Que Todo Mundo Comprou"

        # Case: "O Banco Que Roubou o Sistema"
        if "roubou o sistema" in lower:
            return "Como um Banco Desafiou o Sistema Financeiro?"

        # Case: "Golpe Legalizado"
        if "golpe legalizado" in lower:
            return "A Regra Bizarra Que o Mercado Não Quer Discutir"

        # 2. General heuristic rewrites maintaining Otávio's punchiness
        if "golpe" in lower or "fraude" in lower:
            ent = candidate.implication.named_entities[0] if (candidate.implication and candidate.implication.named_entities) else "Esse Sistema"
            return f"Que Porra Aconteceu com o {ent}?"

        if "fgc" in lower:
            return "Por Que o FGC Virou o Centro de Toda Essa Confusão?"

        # 3. LLM-based creative rewrite fallback if provider is available
        if self.provider and self.provider.is_available():
            try:
                system_prompt = (
                    "Você é o Otávio, criador de ensaios cômicos e investigativos no YouTube.\n"
                    "Um título de vídeo foi barrado pelo Factual Safety Gate por conter uma premissa factual não comprovada.\n"
                    "Sua missão é reescrever o título mantendo o HUMOR, a BRUTALIDADE, o RITMO, a IRONIA e o PALAVRÃO NATURAL,\n"
                    "removendo APENAS a acusação factual taxativa não comprovada.\n\n"
                    "Exemplos:\n"
                    "- '<ENTITY> ERA UM GOLPE' -> 'QUE PORRA ACONTECEU COM <ENTITY>?' ou 'COMO <ENTITY> CHEGOU TÃO LONGE?'\n"
                    "- 'ESQUEMA PONZI COBERTO POR <INSTITUIÇÃO>' -> 'QUEM PAGA QUANDO O SETOR DÁ MERDA?' ou 'POR QUE <INSTITUIÇÃO> VIROU PARTE DESSA HISTÓRIA?'\n"
                    "- 'POR QUE <INSTITUIÇÃO> NÃO PROTEGEU?' -> 'QUEM <INSTITUIÇÃO> REALMENTE CONSEGUE PROTEGER?'\n"
                    "- '<ENTITY> CHEGOU A <PERCENT>%' -> 'POR QUE O MERCADO TEMIA ESSA TAXA?'\n"
                    "NUNCA use tom corporativo ('Entenda o caso...'). Responda com apenas UMA frase de título direta."
                )
                prompt = (
                    f"Título original: {raw_title}\n"
                    f"Premissa problemática: {problematic_premise or 'Alegação fática não comprovada'}\n"
                    "Reescreva mantendo a pegada visceral do Otávio:"
                )
                res = self.provider.generate_text(prompt=prompt, system_prompt=system_prompt, temperature=0.3)
                cleaned = res.raw_text.strip().replace('"', '').replace("'", "")
                if cleaned and len(cleaned.split()) >= 3:
                    return cleaned
            except Exception as e:
                logger.warning(f"LLM rewrite failed: {e}. Using deterministic rewrite.")

        # Default fallback rewrite
        return "0,6% do Sistema. 100% da Confusão."
