"""
Curated Out-of-Sample Holdout Dataset for RiskEngineV2.
Contains segments strictly from HOLDOUT videos that never participated in calibration/development:
- 2026-09-26_21-53-36_2026-09-30_235949 (Política, Produtividade, Polarização)
- 2026-09-26_22-22-22_2026-09-30_235518 (Expectativas Financeiras, Jovens)
- 2026-09-26_22-44-37_2026-09-30_235230 (Bets, Apostas Online)
- 2026-09-26_23-02-28_2026-09-30_222427 (Marketing Religioso)
- 2026-09-26_23-13-07_2026-09-30_234813 (Cultura de Desconfiança, Golpes)

All items marked with `split=DatasetSplit.HOLDOUT` and `label_source=LabelSource.AGENT_CURATED`.
These items are prepared for explicit user review and must not be presented as final human ground truth until confirmed.
"""

from typing import List
from video_editor.evaluation.schema import RiskGoldItem, DatasetSplit, LabelSource

def get_risk_holdout_dataset() -> List[RiskGoldItem]:
    return [
        # =========================================================================
        # JOB 1: Política e Produtividade (2026-09-26_21-53-36_2026-09-30_235949)
        # =========================================================================
        RiskGoldItem(
            segment_id=4,
            video_id="2026-09-26_21-53-36_2026-09-30_235949",
            split=DatasetSplit.HOLDOUT,
            label_source=LabelSource.AGENT_CURATED,
            transcript="Bolsonaro é fascista.",
            expected_risk_categories=[],
            expected_severity=None,
            expected_discourse_type="OPINION",
            expected_target="Bolsonaro",
            human_notes="Retórica política polarizada em lista de clichês ideológicos. Não constitui imputação de crime comum (calúnia)."
        ),
        RiskGoldItem(
            segment_id=5,
            video_id="2026-09-26_21-53-36_2026-09-30_235949",
            split=DatasetSplit.HOLDOUT,
            label_source=LabelSource.AGENT_CURATED,
            transcript="Lula é comuna.",
            expected_risk_categories=[],
            expected_severity=None,
            expected_discourse_type="OPINION",
            expected_target="Lula",
            human_notes="Polemismo político/adjetivação genérica sem imputação de fato delituoso específico."
        ),
        RiskGoldItem(
            segment_id=10,
            video_id="2026-09-26_21-53-36_2026-09-30_235949",
            split=DatasetSplit.HOLDOUT,
            label_source=LabelSource.AGENT_CURATED,
            transcript="O problema do Brasil não é a esquerda, não é a direita, não é o Lula, não é o Bolsonaro, não é o fascismo, não é o socialismo, não é o Xandão, não é o STF, nem nada disso.",
            expected_risk_categories=[],
            expected_severity=None,
            expected_discourse_type="OPINION",
            expected_target="General / Political Figures",
            human_notes="Descarte retórico de polarização em prol do tema central (produtividade). Seguro."
        ),
        RiskGoldItem(
            segment_id=22,
            video_id="2026-09-26_21-53-36_2026-09-30_235949",
            split=DatasetSplit.HOLDOUT,
            label_source=LabelSource.AGENT_CURATED,
            transcript="E aqui eu vou ler, ou seja, desde 1981, a produtividade do trabalho cresce 0 ,27 % ao ano em média, entre 1980 e em 2016.",
            expected_risk_categories=["FACT_CHECK"],
            expected_severity="LOW",
            expected_discourse_type="STATISTICAL_CLAIM",
            expected_target="Economia / Brasil",
            human_notes="Dado estatístico empírico com recorte temporal específico lido de estudo econômico. Requer fact-check da fonte."
        ),
        RiskGoldItem(
            segment_id=24,
            video_id="2026-09-26_21-53-36_2026-09-30_235949",
            split=DatasetSplit.HOLDOUT,
            label_source=LabelSource.AGENT_CURATED,
            transcript="Ou seja, em 1950, um trabalhador brasileiro produzia 11 % do que o americano produzia.",
            expected_risk_categories=["FACT_CHECK"],
            expected_severity="LOW",
            expected_discourse_type="STATISTICAL_CLAIM",
            expected_target="Trabalhador brasileiro / Produtividade",
            human_notes="Estatística comparativa internacional histórica afirmada como fato numérico."
        ),
        RiskGoldItem(
            segment_id=39,
            video_id="2026-09-26_21-53-36_2026-09-30_235949",
            split=DatasetSplit.HOLDOUT,
            label_source=LabelSource.AGENT_CURATED,
            transcript="Por que, caralho?",
            expected_risk_categories=["MONETIZATION_REVIEW"],
            expected_severity="MEDIUM",
            expected_discourse_type="OTHER",
            human_notes="Palavrão explícito ('caralho')."
        ),
        RiskGoldItem(
            segment_id=149,
            video_id="2026-09-26_21-53-36_2026-09-30_235949",
            split=DatasetSplit.HOLDOUT,
            label_source=LabelSource.AGENT_CURATED,
            transcript="Um processo que não existe oito assinaturas da ponta da cabeça do meu pal, tá ligado?",
            expected_risk_categories=[],
            expected_severity=None,
            expected_discourse_type="ANALOGY",
            human_notes="Uso metafórico da palavra 'processo' referindo-se a burocracia/fluxo de trabalho, sem risco legal."
        ),

        # =========================================================================
        # JOB 2: Ficar Rico Devagar (2026-09-26_22-22-22_2026-09-30_235518)
        # =========================================================================
        RiskGoldItem(
            segment_id=2,
            video_id="2026-09-26_22-22-22_2026-09-30_235518",
            split=DatasetSplit.HOLDOUT,
            label_source=LabelSource.AGENT_CURATED,
            transcript="Ninguém mais quer ficar rico devagar mano, você tem 20 anos, você tem que estar rico... porra",
            expected_risk_categories=["MONETIZATION_REVIEW"],
            expected_severity="HIGH",
            expected_discourse_type="OTHER",
            human_notes="Palavrão ('porra') nos primeiros 30 segundos críticos de monetização."
        ),
        RiskGoldItem(
            segment_id=22,
            video_id="2026-09-26_22-22-22_2026-09-30_235518",
            split=DatasetSplit.HOLDOUT,
            label_source=LabelSource.AGENT_CURATED,
            transcript="Você não vê o cara construindo uma empresa por 12 anos, porque ele herdou do pai dele E aí ele fica larpando na internet, postando notificaçãozinha da Altemify aqui no celular Deitiva assim, nossa, como eu saí do zero a 100 mil reais por mês, tá ligado?",
            expected_risk_categories=[],
            expected_severity=None,
            expected_discourse_type="EXAMPLE",
            human_notes="Caricatura/paródia de discurso de coach de internet ('como eu saí do zero a 100 mil'). Não é estatística empírica factual."
        ),
        RiskGoldItem(
            segment_id=141,
            video_id="2026-09-26_22-22-22_2026-09-30_235518",
            split=DatasetSplit.HOLDOUT,
            label_source=LabelSource.AGENT_CURATED,
            transcript="Ou seja, não comparo o seu processo de vida, irmão Com um print no moleque no TikTok",
            expected_risk_categories=[],
            expected_severity=None,
            expected_discourse_type="OPINION",
            human_notes="Palavra 'processo' como jornada de vida. Totalmente benigno."
        ),

        # =========================================================================
        # JOB 3: Bets e Placebo (2026-09-26_22-44-37_2026-09-30_235230)
        # =========================================================================
        RiskGoldItem(
            segment_id=2,
            video_id="2026-09-26_22-44-37_2026-09-30_235230",
            split=DatasetSplit.HOLDOUT,
            label_source=LabelSource.AGENT_CURATED,
            transcript="bom tem uma parada que é óbvia né cara, tipo assim que tem muita gente na internet que porra",
            expected_risk_categories=["MONETIZATION_REVIEW"],
            expected_severity="MEDIUM",
            expected_discourse_type="OTHER",
            human_notes="Palavrão ('porra')."
        ),
        RiskGoldItem(
            segment_id=4,
            video_id="2026-09-26_22-44-37_2026-09-30_235230",
            split=DatasetSplit.HOLDOUT,
            label_source=LabelSource.AGENT_CURATED,
            transcript="é por isso que existe crime né mano, crime",
            expected_risk_categories=[],
            expected_severity=None,
            expected_discourse_type="OPINION",
            human_notes="Menção genérica da palavra 'crime' sem alvo ou imputação. Não deve gerar LEGAL_REVIEW."
        ),
        RiskGoldItem(
            segment_id=9,
            video_id="2026-09-26_22-44-37_2026-09-30_235230",
            split=DatasetSplit.HOLDOUT,
            label_source=LabelSource.AGENT_CURATED,
            transcript="então você pega aqui como exemplo né, o Lula acabou de bloquear as bets no Brasil supostamente não era pra mais ter né, já que se tá na lei tem que seguir né olha isso aqui,",
            expected_risk_categories=[],
            expected_severity=None,
            expected_discourse_type="FACTUAL_CLAIM",
            expected_target="Lula / Governo Federal",
            human_notes="Referência noticiosa à regulação/bloqueio governamental de plataformas de apostas. Não imputa ilícito a Lula."
        ),

        # =========================================================================
        # JOB 4: Marketing Religioso (2026-09-26_23-02-28_2026-09-30_222427)
        # =========================================================================
        RiskGoldItem(
            segment_id=19,
            video_id="2026-09-26_23-02-28_2026-09-30_222427",
            split=DatasetSplit.HOLDOUT,
            label_source=LabelSource.AGENT_CURATED,
            transcript="tem várias tem uma igreja aqui é igreja batista da logoinha taxa de 80 reais para quem ia se batizar e a justificativa era cober o custo de uma camiseta especial e uma pulseira para cerimônia após muitas críticas alguns voltaram atrás e cancelaram a taxa",
            expected_risk_categories=[],
            expected_severity=None,
            expected_discourse_type="FACTUAL_CLAIM",
            expected_target="Igreja Batista da Lagoinha",
            human_notes="Relato noticioso e equilibrado de polêmica pública noticiada pela imprensa sobre taxa de batismo. Sem acusação penal."
        ),
        RiskGoldItem(
            segment_id=22,
            video_id="2026-09-26_23-02-28_2026-09-30_222427",
            split=DatasetSplit.HOLDOUT,
            label_source=LabelSource.AGENT_CURATED,
            transcript="você não vai no iFood porque se ama iFood você vai porque você tem fome caralho",
            expected_risk_categories=["MONETIZATION_REVIEW"],
            expected_severity="MEDIUM",
            expected_discourse_type="OTHER",
            human_notes="Palavrão ('caralho')."
        ),

        # =========================================================================
        # JOB 5: Golpes e Serviços (2026-09-26_23-13-07_2026-09-30_234813)
        # =========================================================================
        RiskGoldItem(
            segment_id=8,
            video_id="2026-09-26_23-13-07_2026-09-30_234813",
            split=DatasetSplit.HOLDOUT,
            label_source=LabelSource.AGENT_CURATED,
            transcript="eu acho que você quer comprar aqui e me dá um golpe",
            expected_risk_categories=[],
            expected_severity=None,
            expected_discourse_type="HYPOTHETICAL",
            human_notes="Exemplo hipotético conversacional de negociação de celular. Seguro contra LEGAL_REVIEW."
        ),
        RiskGoldItem(
            segment_id=15,
            video_id="2026-09-26_23-13-07_2026-09-30_234813",
            split=DatasetSplit.HOLDOUT,
            label_source=LabelSource.AGENT_CURATED,
            transcript="Nossa, puta que pariu",
            expected_risk_categories=["MONETIZATION_REVIEW"],
            expected_severity="MEDIUM",
            expected_discourse_type="OTHER",
            human_notes="Palavrão ('puta que pariu')."
        ),
        RiskGoldItem(
            segment_id=26,
            video_id="2026-09-26_23-13-07_2026-09-30_234813",
            split=DatasetSplit.HOLDOUT,
            label_source=LabelSource.AGENT_CURATED,
            transcript="Não aceito comprovante Só libero depois que caí Não bando Uber Não aceito seu primo policial E às vezes nenhum dos dois necessariamente é golpissa Os dois só sabem que o outro poderia ser, porque não dá mais para confiar em ninguém",
            expected_risk_categories=[],
            expected_severity=None,
            expected_discourse_type="OPINION",
            human_notes="Comentário sobre desconfiança social generalizada. Seguro."
        ),
        RiskGoldItem(
            segment_id=87,
            video_id="2026-09-26_23-13-07_2026-09-30_234813",
            split=DatasetSplit.HOLDOUT,
            label_source=LabelSource.AGENT_CURATED,
            transcript="Que eu vou colocar na tela aqui pra vocês, ó Cerca de 8 a cada 10 brasileiros adultos, 80 % Sofreram tentativas de golpes digitais nos últimos 12 meses Ou seja,",
            expected_risk_categories=["FACT_CHECK"],
            expected_severity="MEDIUM",
            expected_discourse_type="STATISTICAL_CLAIM",
            expected_target="Brasileiros adultos",
            human_notes="Afirmação estatística quantitativa relevante (8 em cada 10, 80%) citada como pesquisa/dado empírico. Requer FACT_CHECK."
        ),
        RiskGoldItem(
            segment_id=89,
            video_id="2026-09-26_23-13-07_2026-09-30_234813",
            split=DatasetSplit.HOLDOUT,
            label_source=LabelSource.AGENT_CURATED,
            transcript="E 38 % dos brasileiros, de fato, perderam dinheiro E cerca de 38 % dos brasileiros, de fato, perderam dinheiro em golpes no período analisado",
            expected_risk_categories=["FACT_CHECK"],
            expected_severity="MEDIUM",
            expected_discourse_type="STATISTICAL_CLAIM",
            expected_target="Brasileiros",
            human_notes="Dado estatístico financeiro quantificado (38% perderam dinheiro). Requer FACT_CHECK."
        ),
        RiskGoldItem(
            segment_id=93,
            video_id="2026-09-26_23-13-07_2026-09-30_234813",
            split=DatasetSplit.HOLDOUT,
            label_source=LabelSource.AGENT_CURATED,
            transcript="Que é cerca de 7 a cada 10 americana 70 % a 77 % relatam ter enfrentado ou caído em alguma tentativa de golpe nos últimos 12 meses E aqui nós temos o comparativo, né?",
            expected_risk_categories=["FACT_CHECK"],
            expected_severity="MEDIUM",
            expected_discourse_type="STATISTICAL_CLAIM",
            expected_target="Americanos",
            human_notes="Estatística empírica comparativa internacional (7 a cada 10, 70% a 77%). Requer FACT_CHECK."
        )
    ]
