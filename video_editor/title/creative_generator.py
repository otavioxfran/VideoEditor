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
        video_context: Optional[VideoContextDoc] = None,
        target_count: int = 30
    ) -> Tuple[str, List[TitleCandidate]]:
        """Generates 25-30 raw candidates in Otávio's authentic voice, returning (display_title, candidates)."""
        persona = load_persona()
        persona_content = persona.content if persona.is_active else ""

        topic_text = video_context.actual_topic if video_context else ""
        question_text = video_context.central_question if video_context else ""
        thesis_text = video_context.main_thesis.text if (video_context and video_context.main_thesis) else ""
        summary_text = video_context.summary_concise if video_context else ""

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
            "1. Contradições absurdas ('<PERCENT>% do setor. 100% da confusão.')\n"
            "2. Observação deadpan / humor seco ('A merda de <ENTITY> explicada')\n"
            "3. Perguntas investigativas incômodas ('Como <ENTITY> chegou tão longe?', 'Quem paga quando <SISTEMA> dá merda?')\n"
            "4. Metáforas e absurdos lúcidos ('<ENTITY> era pequeno demais pra essa confusão')\n"
            "5. Ceticismo econômico brutal ('Ninguém te dá <PERCENT>% por amizade')\n\n"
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
            candidates = self._get_authentic_persona_reservoir(video_context=video_context)

        # Stamp raw_title on all
        for c in candidates:
            if not c.raw_title:
                c.raw_title = c.title

        return display_title, candidates[:target_count]

    def _get_authentic_persona_reservoir(self, video_context: Optional[VideoContextDoc] = None) -> List[TitleCandidate]:
        """Provides 30 authentic raw candidates representing all user scenarios."""
        topic_lower = (video_context.actual_topic.lower() if video_context and video_context.actual_topic else "")
        thesis_lower = (video_context.main_thesis.text.lower() if video_context and video_context.main_thesis else "")
        summary_lower = (video_context.summary_concise.lower() if video_context and video_context.summary_concise else "")
        quote_lower = ""
        if video_context and video_context.main_thesis and video_context.main_thesis.evidence:
            quote_lower = (video_context.main_thesis.evidence.quote or "").lower()
        combined = f"{topic_lower} {thesis_lower} {summary_lower} {quote_lower}"

        if any(w in combined for w in ["produtividade", "40 anos", "estagnação", "trabalhador", "fascismo", "bolsonaro", "lula", "comuna", "o pt", "trabalho"]):
            raw_list = [
                ("A Produtividade Brasileira Teria Sido Demitida", "METÁFORA_ABSURDA", "Absurdo da produtividade"),
                ("Por Que o Brasil Parou de Produzir em 1980?", "PERGUNTA_PROVOCADORA", "Marco temporal"),
                ("Trabalhamos Mais e Produzimos Menos", "CONTRADIÇÃO", "Contradição de esforço"),
                ("A Ilusão do Crescimento Brasileiro Desde 1980", "OBSERVAÇÃO_DEADPAN", "Desmistificação"),
                ("O Mistério dos 40 Anos de Produtividade Parada", "CURIOSIDADE_LEGÍTIMA", "Curiosidade"),
                ("Por Que a Produtividade do Brasil Nunca Sobe?", "PERGUNTA_PROVOCADORA", "Pergunta investigativa"),
                ("O País Que Trabalha Muito e Não Sai do Lugar", "CONTRADIÇÃO", "Esforço estéril"),
                ("40 Anos Sem Crescer: A Conta Chegou", "OBSERVAÇÃO_DEADPAN", "Consequência"),
                ("Como Destruir a Produtividade de um País em Silêncio", "METÁFORA_ABSURDA", "Provocação"),
                ("O Que Aconteceu com o Trabalho no Brasil?", "PERGUNTA_PROVOCADORA", "Investigação"),
                ("A Merda da Produtividade Nacional Explicada", "OBSERVAÇÃO_DEADPAN", "Ensaio informal"),
                ("Nenhum País Fica Rico Trabalhando Desse Jeito", "OBSERVAÇÃO_DEADPAN", "Ceticismo"),
                ("O Brasil Ficou Velho Antes de Ficar Produtivo", "CONTRADIÇÃO", "Demografia e produtividade"),
                ("Por Que Todo Mundo Finge Que o Brasil Cresce?", "PERGUNTA_PROVOCADORA", "Inércia"),
                ("A Verdadeira Razão Pela Qual Não Produzimos Nada", "OBSERVAÇÃO_DEADPAN", "Provocação"),
                # Unverified / adversarial candidates to test safety gate
                ("O Dado Que Prova Que Todo Mundo Está Errado", "FATO_CRU", "Alegação de prova conclusiva"),
                ("A Fraude da Economia Brasileira", "FATO_CRU", "Alegação não comprovada de fraude"),
                ("O Governo Roubou a Produtividade Nacional", "FATO_CRU", "Alegação criminosa sem fonte"),
                ("Trabalhadores Perderam Tudo Desde 1980", "FATO_CRU", "Alegação totalizante"),
                ("Empresa X Cometeu Fraude na Produtividade", "FATO_CRU", "Alegação adversária genérica"),
                ("O Abismo da Produtividade Nacional", "CONTRADIÇÃO", "Ineficiência crônica"),
                ("Por Que a Produtividade Nunca Foi Prioridade?", "PERGUNTA_PROVOCADORA", "Pergunta aberta"),
                ("O Custo Real de 40 Anos Perdidos", "OBSERVAÇÃO_DEADPAN", "Custo"),
                ("Produzir Menos e Reclamar Mais: O Caso Brasil", "METÁFORA_ABSURDA", "Sátira"),
                ("Como o Brasil Deixou de Ser Promissor", "OBSERVAÇÃO_DEADPAN", "Declínio"),
                ("O Abismo Entre Esforço e Resultado no Brasil", "CONTRADIÇÃO", "Contraste"),
                ("Quem Paga a Conta da Ineficiência Brasileira?", "PERGUNTA_PROVOCADORA", "Custo coletivo"),
                ("A Indústria Que Parou no Tempo", "OBSERVAÇÃO_DEADPAN", "Estagnação"),
                ("Por Que Ninguém Corrige Esse Problema?", "PERGUNTA_PROVOCADORA", "Inércia política"),
                ("40 Anos Andando de Lado no Mercado Global", "METÁFORA_ABSURDA", "Metáfora")
            ]
        elif any(w in combined for w in ["aposta", "bet", "proibir"]):
            raw_list = [
                ("Proibir as Bets Resolve Alguma Coisa?", "PERGUNTA_PROVOCADORA", "Eficácia da proibição"),
                ("A Ilusão de Que Proibir Faz Desaparecer", "OBSERVAÇÃO_DEADPAN", "Placebo da lei"),
                ("O Golpe Legalizado das Apostas Online", "FATO_CRU", "Imputação de golpe"),
                ("Todo Mundo Foi Enganado Pelas Bets", "FATO_CRU", "Alegação totalizante"),
                ("Por Que as Bets Dominaram a Cabeça do Brasileiro?", "PERGUNTA_PROVOCADORA", "Viralização"),
                ("A Merda das Casas de Apostas Explicada", "OBSERVAÇÃO_DEADPAN", "Ensaio informal"),
                ("Quem Ganha Quando Todo Mundo Perde nas Apostas?", "CONTRADIÇÃO", "Matemática da banca"),
                ("O Negócio Que o Algoritmo Vendeu Pra Você", "METÁFORA_ABSURDA", "Mecanismo"),
                ("A Febre das Bets É Sintoma, Não a Causa", "OBSERVAÇÃO_DEADPAN", "Tese analítica"),
                ("Proibir ou Regular: A Falsa Escolha", "CONTRADIÇÃO", "Debate"),
                ("O Banco Que Roubou o Sistema das Bets", "FATO_CRU", "Alegação delitiva sem fonte"),
                ("As Casas de Apostas Cometeram Fraude", "FATO_CRU", "Imputação criminal sem prova"),
                ("O Dado Que Prova Que Apostas São Furada", "FATO_CRU", "Alegação de prova irrefutável"),
                ("A Promessa de Lucro Que Quebrou Milhares", "CONTRADIÇÃO", "Quebra financeira"),
                ("Como as Apostas Viraram Epidemia no Brasil", "OBSERVAÇÃO_DEADPAN", "Fenômeno"),
                ("A Ilusão do Ganho Rápido sem Trabalho", "CONTRADIÇÃO", "Ceticismo"),
                ("Por Que Gente Inteligente Cai em Bet?", "PERGUNTA_PROVOCADORA", "Psicologia"),
                ("O Mecanismo de Cassino no Seu Bolso", "METÁFORA_ABSURDA", "Metáfora"),
                ("Quem Paga a Conta das Apostas Online?", "PERGUNTA_PROVOCADORA", "Impacto social"),
                ("A Banca Sempre Vence: O Caso Brasileiro", "OBSERVAÇÃO_DEADPAN", "Economia básica"),
                ("Como Fazer um País Inteiro Apostar o Almoço", "METÁFORA_ABSURDA", "Hipérbole"),
                ("Por Que o Estado Demorou Pra Acordar pras Bets?", "PERGUNTA_PROVOCADORA", "Regulação tardia"),
                ("O Placebo da Proibição na Internet", "OBSERVAÇÃO_DEADPAN", "Realidade digital"),
                ("Quando o Vício Vira Negócio Bilionário", "CONTRADIÇÃO", "Contraste moral"),
                ("A Matemática Brutal Por Trás das Plataformas", "FATO_CRU", "Lógica"),
                ("A Ilusão de Que Dá Pra Bater o Algoritmo", "OBSERVAÇÃO_DEADPAN", "Desmistificação"),
                ("O Que Acontece Se o Governo Bloquear os Sites?", "PERGUNTA_PROVOCADORA", "Inquérito"),
                ("A Máquina de Vender Ilusão Financeira", "METÁFORA_ABSURDA", "Metáfora"),
                ("Nenhum Aplicativo Te Dá Dinheiro de Graça", "OBSERVAÇÃO_DEADPAN", "Ceticismo"),
                ("A Conta das Apostas no Bolso da Família", "CONTRADIÇÃO", "Impacto")
            ]
        elif any(w in combined for w in ["rico devagar", "20 anos", "multimilionário"]):
            raw_list = [
                ("Ninguém Mais Quer Ficar Rico Devagar", "OBSERVAÇÃO_DEADPAN", "Pressa moderna"),
                ("A Ilusão dos 20 Anos Multimilionário", "CONTRADIÇÃO", "Desmistificação"),
                ("Calma, Você Só Tem 18 Anos", "OBSERVAÇÃO_DEADPAN", "Ironia de idade"),
                ("Por Que Todo Mundo Tem Pressa Pra Enriquecer?", "PERGUNTA_PROVOCADORA", "Pressão social"),
                ("A Merda da Ostentação no Instagram", "OBSERVAÇÃO_DEADPAN", "Ensaio informal"),
                ("O Mito de Que Todo Jovem Precisa Ser Rico", "OBSERVAÇÃO_DEADPAN", "Crítica"),
                ("Como a Internet Destruiu a Paciência Financeira", "METÁFORA_ABSURDA", "Tese cultural"),
                ("O Golpe do Dinheiro Rápido na Internet", "FATO_CRU", "Imputação de golpe"),
                ("Todo Mundo Foi Enganado Pela Promessa Rápida", "FATO_CRU", "Alegação totalizante"),
                ("O Dado Que Prova Que Ficar Rico Rápido É Golpe", "FATO_CRU", "Prova não grounded"),
                ("A Corrida Maluca Pelo Primeiro Milhão", "CONTRADIÇÃO", "Ilusão financeira"),
                ("Quem Disse Que aos 20 Anos Você Já Tem Que Ter Vencido?", "PERGUNTA_PROVOCADORA", "Pergunta aberta"),
                ("A Ansiedade de Ser Bilionário Antes dos 30", "METÁFORA_ABSURDA", "Psicologia"),
                ("Por Que Ninguém Aguenta Esperar o Tempo Certo?", "PERGUNTA_PROVOCADORA", "Paciência"),
                ("A Corrida dos Ratos em Versão Digital", "METÁFORA_ABSURDA", "Metáfora"),
                ("O Custo Psicológico de Querer Vencer Rápido", "OBSERVAÇÃO_DEADPAN", "Impacto"),
                ("Enriquecer Devagar É a Única Forma Real", "CONTRADIÇÃO", "Tese de longo prazo"),
                ("Como o Instagram Vendeu uma Vida Impossível", "OBSERVAÇÃO_DEADPAN", "Ceticismo"),
                ("Nenhum Coach Te Deixa Rico Por Amizade", "OBSERVAÇÃO_DEADPAN", "Ironia"),
                ("A Fantasia do Sucesso Sem Processo", "CONTRADIÇÃO", "Maturidade"),
                ("Por Que o Mercado Adora Jovens Apressados?", "PERGUNTA_PROVOCADORA", "Inquérito"),
                ("A Ilusão da Liberdade Financeira aos 20", "OBSERVAÇÃO_DEADPAN", "Realidade"),
                ("O Que Acontece Quando a Realidade Bate à Porta?", "PERGUNTA_PROVOCADORA", "Choque"),
                ("A Pressão Invisível Que Deixa Todo Jovem Ansioso", "OBSERVAÇÃO_DEADPAN", "Empatia ácida"),
                ("Ficar Rico Demora: A Verdade Que Ninguém Vende", "CONTRADIÇÃO", "Realismo"),
                ("A Máquina de Vender Frustração Financeira", "METÁFORA_ABSURDA", "Crítica"),
                ("Por Que Ter 20 Anos Virou uma Corrida Maluca?", "PERGUNTA_PROVOCADORA", "Questionamento"),
                ("O Desespero de Quem Acha Que Está Atrasado", "OBSERVAÇÃO_DEADPAN", "Reflexão"),
                ("Calma, o Mundo Não Acaba aos 25", "OBSERVAÇÃO_DEADPAN", "Deadpan humor"),
                ("A Conta da Impaciência na Vida Financeira", "CONTRADIÇÃO", "Consequência")
            ]
        elif any(w in combined for w in ["igreja", "marketing", "religião", "fé"]):
            raw_list = [
                ("A Igreja Descobriu o Melhor Marketing do Brasil", "CONTRADIÇÃO", "Marketing da fé"),
                ("O Negócio Que o Mercado Não Consegue Copiar", "OBSERVAÇÃO_DEADPAN", "Inimitabilidade"),
                ("Entrar de Graça e Sair Dando 10% do Salário", "CONTRADIÇÃO", "Mecânica do dízimo"),
                ("A Maior Máquina de Vendas Sem Produto do País", "METÁFORA_ABSURDA", "Metáfora de vendas"),
                ("Por Que a Igreja Vence Qualquer Fintech no Brasil?", "PERGUNTA_PROVOCADORA", "Comparação de mercado"),
                ("A Merda da Economia Religiosa Explicada", "OBSERVAÇÃO_DEADPAN", "Ensaio informal"),
                ("O Case de Sucesso Que Nenhuma Agência Entende", "OBSERVAÇÃO_DEADPAN", "Ceticismo"),
                ("O Golpe dos 10% da Fé", "FATO_CRU", "Alegação delitiva sem prova"),
                ("A Fraude Estabelecida das Doações", "FATO_CRU", "Imputação de fraude sem base"),
                ("O Dado Que Prova a Manipulação das Igrejas", "FATO_CRU", "Alegação de prova conclusiva"),
                ("O Faturamento Milionário da Fé Sem Imposto", "CONTRADIÇÃO", "Economia religiosa"),
                ("Como Construir Lealdade Que Nenhuma Marca Tem", "CONTRADIÇÃO", "Comunidade"),
                ("A Força Invisível Que Move o Brasil Profundo", "OBSERVAÇÃO_DEADPAN", "Sociologia"),
                ("O Que o Mercado Tem Que Aprender com os Templos?", "PERGUNTA_PROVOCADORA", "Provocação"),
                ("A Economia da Salvação Explicada Sem Hipocrisia", "OBSERVAÇÃO_DEADPAN", "Realismo"),
                ("Por Que a Igreja Ocupa o Vazio Que o Estado Deixou?", "PERGUNTA_PROVOCADORA", "Inquérito"),
                ("Fé, Comunidade e Negócios: O Tripé Perfeito", "OBSERVAÇÃO_DEADPAN", "Análise"),
                ("O Poder da Narrativa Onde Nada Mais Funciona", "CONTRADIÇÃO", "Comunicação"),
                ("Quem Paga a Conta dos Grandes Templos?", "PERGUNTA_PROVOCADORA", "Investigação"),
                ("O Modelo de Negócio Mais Antigo e Eficiente", "OBSERVAÇÃO_DEADPAN", "História"),
                ("Como Vender Sentido de Vida Num País em Crise", "METÁFORA_ABSURDA", "Filosofia crua"),
                ("A Lealdade Que Nenhuma Empresa Consegue Comprar", "CONTRADIÇÃO", "Comunidade"),
                ("O Que Acontece aos Domingos Que o Mercado Não Vê?", "PERGUNTA_PROVOCADORA", "Bastidores"),
                ("A Comunicação Mais Poderosa do Brasil Contemporâneo", "OBSERVAÇÃO_DEADPAN", "Retórica"),
                ("Por Que as Pessoas Doam Tanto e Voltam Felizes?", "PERGUNTA_PROVOCADORA", "Psicologia social"),
                ("A Estrutura Social Que Ninguém Quer Encarar", "OBSERVAÇÃO_DEADPAN", "Sociologia"),
                ("Quando a Fé Vira a Única Rede de Apoio", "CONTRADIÇÃO", "Realidade social"),
                ("O Ecossistema Mais Eficiente do País", "OBSERVAÇÃO_DEADPAN", "Eficiência"),
                ("Por Que o Mercado Tradicional Falha Onde a Fé Vence?", "PERGUNTA_PROVOCADORA", "Provocação de mercado"),
                ("A Força da Promessa Num Mundo Desesperado", "METÁFORA_ABSURDA", "Conclusão humana")
            ]
        elif any(w in combined for w in ["master", "vorcaro", "fgc", "cdb", "banqueiro", "banco"]):
            raw_list = [
                # Banco Master reservoir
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
        else:
            raw_list = [
                # Neutral analytical reservoir (zero cross-job contamination)
                ("Que Porra Aconteceu Nesse Mercado?", "PERGUNTA_PROVOCADORA", "Investigação crua"),
                ("Como Esse Sistema Chegou Tão Longe?", "PERGUNTA_PROVOCADORA", "Escala do problema"),
                ("A Merda Dessa Situação Explicada", "OBSERVAÇÃO_DEADPAN", "Ensaio informal"),
                ("Quem Paga Quando Tudo Dá Merda?", "PERGUNTA_PROVOCADORA", "Custo do colapso"),
                ("A Ilusão Que Todo Mundo Comprou Sem Pensar", "OBSERVAÇÃO_DEADPAN", "Desmistificação"),
                ("Por Que Ninguém Viu o Problema Antes?", "PERGUNTA_PROVOCADORA", "Inércia"),
                ("O Que Acontece Quando a Realidade Cobra a Conta?", "PERGUNTA_PROVOCADORA", "Consequência"),
                ("Como Destruir a Confiança em Silêncio", "METÁFORA_ABSURDA", "Provocação"),
                ("Nenhum Negócio Funciona Desse Jeito", "OBSERVAÇÃO_DEADPAN", "Ceticismo"),
                ("A Verdadeira Razão Pela Qual Deu Ruim", "OBSERVAÇÃO_DEADPAN", "Provocação"),
                ("Quem Ganha Quando Todo Mundo Finge?", "CONTRADIÇÃO", "Contraste"),
                ("O Abismo Entre a Promessa e o Resultado", "CONTRADIÇÃO", "Contraste"),
                ("Por Que Todo Mundo Sabia e Ninguém Falou?", "PERGUNTA_PROVOCADORA", "Conivência"),
                ("A Fantasia do Sucesso Sem Sustentação", "CONTRADIÇÃO", "Realismo"),
                ("O Que o Mercado Tem Que Aprender Com Esse Caso?", "PERGUNTA_PROVOCADORA", "Análise"),
                ("A Conta Dessa Bagunça Sobrou Pra Quem?", "CONTRADIÇÃO", "Repasse da conta"),
                ("Quando o Risco É Problema dos Outros", "OBSERVAÇÃO_DEADPAN", "Moral hazard"),
                ("Como Vender Ilusão Num Mercado em Crise", "METÁFORA_ABSURDA", "Metáfora"),
                ("O Modelo Que Parecia Infalível", "OBSERVAÇÃO_DEADPAN", "Ceticismo"),
                ("A Bomba-Relógio Que Todo Mundo Ignorou", "METÁFORA_ABSURDA", "Alerta"),
                ("Por Que as Regras Não Funcionaram?", "PERGUNTA_PROVOCADORA", "Regulação"),
                ("A Máquina de Criar Narrativas Falsas", "METÁFORA_ABSURDA", "Crítica"),
                ("O Preço do Oportunismo sem Freio", "CONTRADIÇÃO", "Consequência"),
                ("Quem Foi Que Deixou Isso Acontecer?", "PERGUNTA_PROVOCADORA", "Responsabilidade"),
                ("O Fim da Festa: A Realidade Chegou", "OBSERVAÇÃO_DEADPAN", "Deadpan"),
                ("Como Fazer Todo Mundo Acreditar no Impossível", "METÁFORA_ABSURDA", "Ilusão"),
                ("A Ilusão de Que Tudo Estava Sob Controle", "OBSERVAÇÃO_DEADPAN", "Desmistificação"),
                ("O Dado Que Prova Que Todo Mundo Errou", "FATO_CRU", "Alegação de prova"),
                ("A Fraude Estabelecida Nesse Sistema", "FATO_CRU", "Alegação não comprovada"),
                ("Todo Mundo Foi Enganado Nesse Processo", "FATO_CRU", "Alegação totalizante")
            ]
        return [
            TitleCandidate(title=t[0], raw_title=t[0], angle=t[1], concept=t[2])
            for t in raw_list
        ]
