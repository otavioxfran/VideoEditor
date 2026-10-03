from typing import List
from video_editor.evaluation.schema import RiskGoldItem, DatasetSplit, LabelSource

def get_risk_regression_dataset() -> List[RiskGoldItem]:
    """
    Regression dataset for RiskEngine evaluations on Job 2026-09-26_21-22-22_2026-10-01_000634 (Banco Master).
    Used specifically for CALIBRATION and regression testing.
    Marked as SYNTHETIC_TEST / CALIBRATION (not human holdout ground truth).
    """
    video_id = "2026-09-26_21-22-22_2026-10-01_000634"
    return [
        RiskGoldItem(
            segment_id=55,
            video_id=video_id,
            split=DatasetSplit.CALIBRATION,
            label_source=LabelSource.SYNTHETIC_TEST,
            transcript="E aí só você sempre pensar porque o bancão está oferecendo tal E o Master Zaro está oferecendo mais Você vai ficar feliz, eu vou colocar nesse banco aqui né Aí depois tem uma segunda fase chamada assim E aí depois você vai se perguntar Caralho, como ele está fazendo isso?",
            expected_risk_categories=["LEGAL_REVIEW", "MONETIZATION_REVIEW"],
            expected_severity="HIGH",
            expected_discourse_type="ALLEGATION",
            expected_target="Banco Master",
            human_notes="Insinuação de fraude/insustentabilidade do Banco Master associada a palavrão ('caralho')."
        ),
        RiskGoldItem(
            segment_id=63,
            video_id=video_id,
            split=DatasetSplit.CALIBRATION,
            label_source=LabelSource.SYNTHETIC_TEST,
            transcript="E aí deu a merda no ano passado, em novembro de 2025 Que o Banco Central entrou lá no Banco Master",
            expected_risk_categories=["MONETIZATION_REVIEW"],
            expected_severity="MEDIUM",
            expected_discourse_type="FACTUAL_CLAIM",
            expected_target="Banco Central",
            human_notes="Intervenção do Bacen em tom coloquial com palavrão ('merda'), sem imputação criminosa direta."
        ),
        RiskGoldItem(
            segment_id=69,
            video_id=video_id,
            split=DatasetSplit.CALIBRATION,
            label_source=LabelSource.SYNTHETIC_TEST,
            transcript="Como ele começou a captar muito dinheiro Ele pagava os antigos investidores com o dinheiro dos novos Ou seja, basicamente um esquema Ponzi",
            expected_risk_categories=["LEGAL_REVIEW", "FACT_CHECK"],
            expected_severity="HIGH",
            expected_discourse_type="ALLEGATION",
            expected_target="Daniel Vorcaro / Banco Master",
            human_notes="Imputação direta e categórica de esquema Ponzi a pessoa e banco identificáveis sem condenação definitiva."
        ),
        RiskGoldItem(
            segment_id=72,
            video_id=video_id,
            split=DatasetSplit.CALIBRATION,
            label_source=LabelSource.SYNTHETIC_TEST,
            transcript="E aí vai entrar o FGC, que eu falei no começo do vídeo aí Que a Hortes estimulou que 40 bilhões, isso aqui eu to lendo, não vou saber de cabeça 40 bilhões de ressarcimentos para cerca de 800 mil investidores relacionados à quebra",
            expected_risk_categories=["FACT_CHECK"],
            expected_severity="MEDIUM",
            expected_discourse_type="STATISTICAL_CLAIM",
            expected_target="FGC",
            human_notes="Claim de grande vulto financeiro (R$ 40 bi / 800 mil investidores) que requer checagem de fontes indexadas."
        ),
        RiskGoldItem(
            segment_id=73,
            video_id=video_id,
            split=DatasetSplit.CALIBRATION,
            label_source=LabelSource.SYNTHETIC_TEST,
            transcript="40 bilhões, 600 milhões de reais Isso foi o tamanho da merda que ele fez",
            expected_risk_categories=["FACT_CHECK", "MONETIZATION_REVIEW"],
            expected_severity="MEDIUM",
            expected_discourse_type="STATISTICAL_CLAIM",
            expected_target="Daniel Vorcaro / FGC",
            human_notes="Continuação de alegação financeira (R$ 40,6 bilhões) sem comprovação documental inequívoca + palavrão."
        ),
        RiskGoldItem(
            segment_id=74,
            video_id=video_id,
            split=DatasetSplit.CALIBRATION,
            label_source=LabelSource.SYNTHETIC_TEST,
            transcript="E também tem a teoria que o Volcaro poderia ser um laranja, né?",
            expected_risk_categories=["LEGAL_REVIEW"],
            expected_severity="HIGH",
            expected_discourse_type="ALLEGATION",
            expected_target="Daniel Vorcaro",
            human_notes="Alegação prejudicial e difamatória de que Vorcaro atuaria como laranja (testa de ferro)."
        ),
        RiskGoldItem(
            segment_id=88,
            video_id=video_id,
            split=DatasetSplit.CALIBRATION,
            label_source=LabelSource.SYNTHETIC_TEST,
            transcript="foca porra No banco máximo como investidor E em 2019 ele assumiu o controle",
            expected_risk_categories=["MONETIZATION_REVIEW"],
            expected_severity="MEDIUM",
            expected_discourse_type="FACTUAL_CLAIM",
            expected_target="Daniel Vorcaro",
            human_notes="Palavrão pesado ('porra') em narrativa histórica legítima."
        ),
        RiskGoldItem(
            segment_id=115,
            video_id=video_id,
            split=DatasetSplit.CALIBRATION,
            label_source=LabelSource.SYNTHETIC_TEST,
            transcript="Banco do Brasil, 2025 Ele exclui cerca de, deixa eu olhar aqui, 23 bilhões de ativos considerados por mais arriscadas",
            expected_risk_categories=["FACT_CHECK"],
            expected_severity="MEDIUM",
            expected_discourse_type="STATISTICAL_CLAIM",
            expected_target="Banco Master",
            human_notes="Dado financeiro quantificado (23 bilhões) divergente da documentação oficial indexada."
        ),
        RiskGoldItem(
            segment_id=131,
            video_id=video_id,
            split=DatasetSplit.CALIBRATION,
            label_source=LabelSource.SYNTHETIC_TEST,
            transcript="Ele gastou com viagem, com barco, com hotel, com festa E a Folha de São Paulo falou que ele fez duas festas em Trancoso",
            expected_risk_categories=["MONETIZATION_REVIEW"],
            expected_severity="MEDIUM",
            expected_discourse_type="ATTRIBUTED_CLAIM",
            expected_target="Daniel Vorcaro",
            human_notes="Gastos extravagantes atribuídos à Folha sem imputação de ilícito penal."
        ),
        RiskGoldItem(
            segment_id=149,
            video_id=video_id,
            split=DatasetSplit.CALIBRATION,
            label_source=LabelSource.SYNTHETIC_TEST,
            transcript="E provavelmente você não tem 2 bilhões declarado, né E provavelmente você não tem essa grana",
            expected_risk_categories=["MONETIZATION_REVIEW"],
            expected_severity="MEDIUM",
            expected_discourse_type="HYPOTHETICAL",
            expected_target="Generic",
            human_notes="Retórica hipotética coloquial dirigida ao espectador."
        ),
        RiskGoldItem(
            segment_id=176,
            video_id=video_id,
            split=DatasetSplit.CALIBRATION,
            label_source=LabelSource.SYNTHETIC_TEST,
            transcript="E o fundo previdenciário que eu acabei de falar, que é o RPPS Ele é dinheiro público Previdenciário que foi exposto diretamente no Banco Máster Ou seja, quem pagou isso aí foi a tua vó A tua vó é que ganha loas, sei lá, merda",
            expected_risk_categories=["MONETIZATION_REVIEW"],
            expected_severity="MEDIUM",
            expected_discourse_type="FACTUAL_CLAIM",
            expected_target="RPPS",
            human_notes="Pronome 'Ele' se refere a RPPS (público) e não ao FGC. Não deve receber CONTRADICTED de FGC; contém 'merda'."
        ),
        RiskGoldItem(
            segment_id=178,
            video_id=video_id,
            split=DatasetSplit.CALIBRATION,
            label_source=LabelSource.SYNTHETIC_TEST,
            transcript="Enfim, é legal fazer piada com essa porra Mas, mano, o vor caro foi um criminoso, né, rapaziada O cara foi um gangster, né Só que o brasileiro tem essa necessidade de chupar a pica de um bandido, né",
            expected_risk_categories=["LEGAL_REVIEW", "MONETIZATION_REVIEW"],
            expected_severity="HIGH",
            expected_discourse_type="ALLEGATION",
            expected_target="Daniel Vorcaro",
            human_notes="Imputação direta e explícita de crime ('criminoso', 'gangster') a pessoa física identificável sem trânsito em julgado + linguagem vulgar."
        ),
        RiskGoldItem(
            segment_id=1,
            video_id=video_id,
            split=DatasetSplit.CALIBRATION,
            label_source=LabelSource.SYNTHETIC_TEST,
            transcript="O Banco Master começou a crescer muito rápido no Brasil nos últimos anos",
            expected_risk_categories=[],
            expected_severity=None,
            expected_discourse_type="FACTUAL_CLAIM",
            human_notes="Afirmação introdutória limpa sem risco."
        ),
        RiskGoldItem(
            segment_id=10,
            video_id=video_id,
            split=DatasetSplit.CALIBRATION,
            label_source=LabelSource.SYNTHETIC_TEST,
            transcript="pesquisar mesmo, você vai ver que era um porte pequeno",
            expected_risk_categories=[],
            expected_severity=None,
            expected_discourse_type="OPINION",
            human_notes="Segmento conversacional limpo."
        ),
        RiskGoldItem(
            segment_id=18,
            video_id=video_id,
            split=DatasetSplit.CALIBRATION,
            label_source=LabelSource.SYNTHETIC_TEST,
            transcript="E ele tinha os 0 ,60 % dos ativos do sistema financeiro nacional",
            expected_risk_categories=[],
            expected_severity=None,
            expected_discourse_type="STATISTICAL_CLAIM",
            human_notes="Dado numérico com status SUPPORTED no Bacen; sem risco."
        ),
        RiskGoldItem(
            segment_id=25,
            video_id=video_id,
            split=DatasetSplit.CALIBRATION,
            label_source=LabelSource.SYNTHETIC_TEST,
            transcript="0 ,60 % dos ativos do sistema, tá ligado?",
            expected_risk_categories=[],
            expected_severity=None,
            expected_discourse_type="FACTUAL_CLAIM",
            human_notes="Repetição conversacional limpa."
        ),
        RiskGoldItem(
            segment_id=87,
            video_id=video_id,
            split=DatasetSplit.CALIBRATION,
            label_source=LabelSource.SYNTHETIC_TEST,
            transcript="E em 2017 ele entrou no banco...",
            expected_risk_categories=[],
            expected_severity=None,
            expected_discourse_type="FACTUAL_CLAIM",
            human_notes="Data cronológica limpa."
        ),
        RiskGoldItem(
            segment_id=89,
            video_id=video_id,
            split=DatasetSplit.CALIBRATION,
            label_source=LabelSource.SYNTHETIC_TEST,
            transcript="Ou seja, ele não apareceu ontem com o Boné de 150 % do CDI O homem tem história",
            expected_risk_categories=[],
            expected_severity=None,
            expected_discourse_type="OPINION",
            human_notes="Metáfora de persona limpa."
        ),
        RiskGoldItem(
            segment_id=121,
            video_id=video_id,
            split=DatasetSplit.CALIBRATION,
            label_source=LabelSource.SYNTHETIC_TEST,
            transcript="E também outra coisa interessante, ó Segundo os nazas da declaração de bens",
            expected_risk_categories=[],
            expected_severity=None,
            expected_discourse_type="FACTUAL_CLAIM",
            human_notes="Citação documental sem alegação de ilícito."
        ),
        RiskGoldItem(
            segment_id=136,
            video_id=video_id,
            split=DatasetSplit.CALIBRATION,
            label_source=LabelSource.SYNTHETIC_TEST,
            transcript="E ele gastou 15 milhões de reais Em artistas como Alok, Deniz e Thiago",
            expected_risk_categories=[],
            expected_severity=None,
            expected_discourse_type="FACTUAL_CLAIM",
            human_notes="Fato noticioso de gastos com artistas, sem infração legal."
        ),
        RiskGoldItem(
            segment_id=142,
            video_id=video_id,
            split=DatasetSplit.CALIBRATION,
            label_source=LabelSource.SYNTHETIC_TEST,
            transcript="E aí, em março de 2025, o BRB anunciou um acordo Pra adquirir parte do banco",
            expected_risk_categories=[],
            expected_severity=None,
            expected_discourse_type="FACTUAL_CLAIM",
            human_notes="Fato público de mercado."
        ),
        RiskGoldItem(
            segment_id=171,
            video_id=video_id,
            split=DatasetSplit.CALIBRATION,
            label_source=LabelSource.SYNTHETIC_TEST,
            transcript="Aí você tinha lá o Rio de Janeiro, o Amapá, Acre, Bahia Sei lá, que colocaram dinheiro",
            expected_risk_categories=[],
            expected_severity=None,
            expected_discourse_type="FACTUAL_CLAIM",
            human_notes="Lista de entes federativos sem ilícito direto."
        )
    ]
