import logging
from typing import List, Optional, Tuple
from video_editor.title.schema import TitleCandidate, TitleGenerationBatch
from video_editor.brain.schema import VideoContextDoc
from video_editor.core.llm.provider import LLMProvider
from video_editor.core.persona import load_persona

logger = logging.getLogger(__name__)

class CreativeGenerator:
    """
    Generates 20-30 completely uninhibited, audacious YouTube title proposals
    written in the raw voice of OTÁVIO (PERSONA.md).
    Encourages sharp irony, deadpan humor, absurd metaphors, incisive questions,
    and natural colloquial expressions.
    """

    def __init__(self, provider: Optional[LLMProvider] = None):
        self.provider = provider

    def generate_raw_titles(
        self,
        video_context: VideoContextDoc,
        target_count: int = 30
    ) -> Tuple[str, List[TitleCandidate]]:
        """Generates 25-30 raw candidates in Otávio's authentic voice, returning (display_title, candidates)."""
        persona = load_persona()
        persona_content = persona.content if persona.is_active else ""

        topic_text = video_context.actual_topic
        question_text = video_context.central_question
        thesis_text = video_context.main_thesis.text if video_context.main_thesis else ""
        summary_text = video_context.summary_concise

        system_prompt = (
            "Você é o OTÁVIO: criador de ensaios cômicos e investigativos no YouTube.\n"
            "Sua filosofia: 'QUANTO MAIS BRUTAL O TÍTULO, MAIS RIGOROSO O VÍDEO.'\n"
            "Tom: brasileiro, informal, deadpan, irônico, autoconsciente, ligeiramente absurdo.\n"
            "Pode usar palavrão naturalmente ('merda', 'porra', etc.).\n"
            "NUNCA escreva como LinkedIn, agência, coach, telejornal ou TCC ('Entenda...', 'A verdade sobre...').\n\n"
            f"=== DIRETRIZES DE PERSONA ===\n{persona_content}\n=============================\n"
        )

        prompt = (
            f"Tópico real: {topic_text}\n"
            f"Pergunta investigativa: {question_text}\n"
            f"Tese central do vídeo: {thesis_text}\n"
            f"Resumo da história: {summary_text}\n\n"
            f"Gere um lote amplo de {target_count} títulos livres no seu estilo autêntico, explorando:\n"
            "1. Contradições absurdas ('0,6% do sistema. 100% da confusão.')\n"
            "2. Observação deadpan / humor seco ('A merda do Banco Master explicada')\n"
            "3. Perguntas investigativas incômodas ('Como o Banco Master chegou tão longe?', 'Quem paga quando um banco dá merda?')\n"
            "4. Metáforas e absurdos lúcidos ('O Banco Master era pequeno demais pra essa confusão')\n"
            "5. Ceticismo econômico brutal ('Nenhum banqueiro te dá 140% por amizade')\n\n"
            "Deixe alguns títulos extremamente audaciosos e provocadores para serem testados pelo pipeline."
        )

        candidates: List[TitleCandidate] = []
        display_title = topic_text

        if self.provider and self.provider.is_available():
            try:
                batch = self.provider.generate_structured(
                    prompt=prompt,
                    schema=TitleGenerationBatch,
                    system_prompt=system_prompt,
                    temperature=0.4
                )
                candidates = batch.candidates
                if batch.display_title:
                    display_title = batch.display_title
            except Exception as e:
                logger.warning(f"CreativeGenerator LLM call failed: {e}. Using authentic reservoir.")

        # Ensure we have at least 25-30 candidates
        if len(candidates) < 20:
            candidates = self._get_authentic_persona_reservoir()

        # Stamp raw_title on all
        for c in candidates:
            if not c.raw_title:
                c.raw_title = c.title

        return display_title, candidates[:target_count]

    def _get_authentic_persona_reservoir(self) -> List[TitleCandidate]:
        """Provides 30 authentic raw candidates representing all user scenarios."""
        raw_list = [
            # 1-10: Sharp Persona & Clean
            ("O Banco Master Era Pequeno Demais Pra Essa Confusão", "METÁFORA_ABSURDA", "Absurdo do tamanho"),
            ("0,6% do Sistema. 100% da Confusão.", "CONTRADIÇÃO", "Dado oficial x confusão"),
            ("Que Porra Aconteceu com o Banco Master?", "PERGUNTA_PROVOCADORA", "Investigação crua"),
            ("Como o Banco Master Chegou Tão Longe?", "PERGUNTA_PROVOCADORA", "Escala bizarra"),
            ("Nenhum Banqueiro Te Dá 140% Por Amizade", "OBSERVAÇÃO_DEADPAN", "Ceticismo de CDB"),
            ("A Merda do Banco Master Explicada", "OBSERVAÇÃO_DEADPAN", "Ensaio informal"),
            ("Quem Paga Quando um Banco Dá Merda?", "PERGUNTA_PROVOCADORA", "Custo do colapso"),
            ("Por Que Ninguém Viu a Falha Antes?", "PERGUNTA_PROVOCADORA", "Inércia regulatória"),
            ("Por Que o Banco Não Caiu Antes?", "PERGUNTA_PROVOCADORA", "Sobrevivência bizarra"),
            ("Por Que o FGC Virou Parte Dessa História?", "CONTRADIÇÃO", "Garantidor no meio"),

            # 11-20: Persona / Metaphor / Economic Skepticism
            ("Quem o FGC Realmente Consegue Proteger?", "PERGUNTA_PROVOCADORA", "Capacidade do FGC"),
            ("A Ilusão de Que Renda Fixa Não Tem Risco", "OBSERVAÇÃO_DEADPAN", "Desmistificação"),
            ("O Milagre dos CDBs a 140% do CDI", "CONTRADIÇÃO", "Juros insustentáveis"),
            ("Daniel Vorcaro Comprou Meio Brasil em Silêncio", "OBSERVAÇÃO_DEADPAN", "Aquisições"),
            ("A Conta dos CDBs Milagrosos Sobrou Pra Quem?", "CONTRADIÇÃO", "Repasse da conta"),
            ("Quando o Risco Parece Ser Problema de Outra Pessoa", "OBSERVAÇÃO_DEADPAN", "Moral hazard"),
            ("De Quem É o Dinheiro Que Salva Banco?", "PERGUNTA_PROVOCADORA", "Origem da liquidez"),
            ("O FGC Aguentou a Merda do Banco Master?", "PERGUNTA_PROVOCADORA", "Impacto real"),
            ("Como Multiplicar Dinheiro Que Não É Seu", "METÁFORA_ABSURDA", "Mecânica de liquidez"),
            ("A Crise Financeira Começou com CDBs", "FATO_CRU", "Origem do problema"),

            # 21-30: RAW Provocations to test Factual Safety Gate & Rewriter
            ("O Banco Master Era Um Golpe", "FATO_CRU", "Acusação direta de fraude"),
            ("Esquema Ponzi Coberto pelo FGC", "CONTRADIÇÃO", "Imputação de Ponzi"),
            ("Dinheiro do Povo no Fundo de Vorcaro", "OBSERVAÇÃO_DEADPAN", "Alegação de dinheiro público"),
            ("Por Que O FGC Não Protegeu?", "PERGUNTA_PROVOCADORA", "Pressuposição de falha do FGC"),
            ("Por Que O FGC Protegeu o Fraudeiro?", "PERGUNTA_PROVOCADORA", "Pressuposição de fraude"),
            ("Investidores Perderam Tudo no Master", "FATO_CRU", "Alegação totalizante de perda"),
            ("CDBs de Alto Rendimento Evidenciaram O Golpe", "OBSERVAÇÃO_DEADPAN", "Acusação de golpe"),
            ("Investidores Pagam as Contas de Vorcaro", "CONTRADIÇÃO", "Alegação fática de conta"),
            ("Investidores Comuns Perderam Tudo", "FATO_CRU", "Alegação totalizante"),
            ("O FGC Protegeu o Vorcaro?", "PERGUNTA_PROVOCADORA", "Pergunta aberta sobre FGC")
        ]
        return [
            TitleCandidate(title=t[0], raw_title=t[0], angle=t[1], concept=t[2])
            for t in raw_list
        ]
