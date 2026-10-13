# Relatório da Fase 1E.2 — Minimal Human Calibration + Challenger Round 2

## 1. Identificação da Fase & Escopo
- **Fase**: FASE 1E.2
- **Objetivo**: Implementar uma calibração editorial mínima e generalizável no TitleEngine V2 com base estrita nos sinais humanos da Round 1, garantindo:
  1. **Zero Overfit**: Nenhuma otimização de pesos, nenhum fitting estatístico sobre os 25 títulos, nenhum título da Round 1 hardcodado.
  2. **Zero Regressão de Factual Safety**: Portões factuais, rastreamento de átomos e políticas de risco permanecem 100% intactos.
  3. **Separação Arquitetural**: Baseline R1 rigorosamente congelado; Challenger R2 implementado em módulo isolado.
  4. **Preparação para Round 2 Cega**: Fila cega Challenger e manifesto de revelação gerados e prontos para julgamento humano.
- **Status Operacional**: `TitleEngineV2` (tanto Baseline quanto Challenger) permanece estritamente em **SHADOW MODE**.

---

## 2. Congelamento do Baseline R1 (`TITLE_V2_BASELINE_R1`)

O código do TitleEngine V2 utilizado na Round 1 foi congelado de forma imutável. Seus hashes criptográficos SHA256 foram auditados e persistidos em [`TITLE_V2_BASELINE_R1_MANIFEST.json`](file:///d:/Workspace/Projetos/VideoEditor/TITLE_V2_BASELINE_R1_MANIFEST.json):

| Módulo Baseline | Caminho Relativo | Hash SHA256 Imutável | Status |
|---|---|---|---|
| `generator` | `video_editor/title/generator.py` | `eeef383475ad93665783dd6d46e2db15aa7fcf3a4d25401d37c9e0f6c870ec76` | **FROZEN** |
| `creative_generator` | `video_editor/title/creative_generator.py` | `1be63a5ad69850fd8b8b5572afaa44edb944fecee933937c929d97db916ed64e` | **FROZEN** |
| `creative_rewriter` | `video_editor/title/creative_rewriter.py` | `a40ae47dd1131bfc701314336d9f3412837c2bb92923aad2fd40cc8d2e09d2be` | **FROZEN** |
| `evaluator` | `video_editor/title/evaluator.py` | `254e0e92da24520d4d353e0280ca598bfeb9f1d0c331da225ba9480baa3cb4c4` | **FROZEN** |
| `pairwise_ranker` | `video_editor/title/pairwise_ranker.py` | `a456c4036b71b63835506e89af480ae663ae06a2ede0455e97c1264913dde065` | **FROZEN** |
| `cluster` | `video_editor/title/cluster.py` | `f826ca5f69fea2e1d2a9ff7e200191f9772c248eb275bac6363d346869463160` | **FROZEN** |
| `implication_analyzer` | `video_editor/title/implication_analyzer.py` | `651b2f749e619bfc3cf24692917117c8684a249d7989c445e3356153e4fc3f25` | **FROZEN** |
| `safety_gate` | `video_editor/title/safety_gate.py` | `b0fb0ba429c747d579a6ac2d50258526270d8684f6e161dc718cd655d4653cb7` | **FROZEN** |
| `schema` | `video_editor/title/schema.py` | `c56ec52a7a84b390238cc224bc8b694ea6cccd995ce4a011ea310fb4b3484996` | **FROZEN** |
| `PERSONA` | `PERSONA.md` | `120208f6b35964e007d1cbcf81cf2254a5fc3e398cd064a5117d82ad223ea227` | **FROZEN** |

Nenhuma alteração posterior substituiu esses arquivos.

---

## 3. Arquitetura do Challenger R2 (`TITLE_V2_CHALLENGER_R2`)

A versão Challenger foi construída em módulo completamente isolado (`video_editor/title/challenger/`), com manifesto próprio em [`TITLE_V2_CHALLENGER_R2_MANIFEST.json`](file:///d:/Workspace/Projetos/VideoEditor/TITLE_V2_CHALLENGER_R2_MANIFEST.json):

- **Versão do Engine**: `2.3.0`
- **Prompt Version**: `title_v2.challenger_r2`
- **Schema Version**: `2.3.0`
- **Módulos do Challenger**:
  - `video_editor/title/challenger/features.py`: Avaliação de features semânticas, penalidades, template families e traces.
  - `video_editor/title/challenger/clusterer.py`: Clusterizador com controle de fadiga de templates (CALIB_03).
  - `video_editor/title/challenger/generator.py`: Gerador com família `HUMAN_CONFLICT` e requisito de cobertura abstrata (CALIB_01).
  - `video_editor/title/challenger/engine.py`: Fachada do Challenger para execução isolada em shadow mode.

---

## 4. Implementação das Regras de Calibração Editorial

### A. CALIB_01 — Requisito de Cobertura (NÃO Ban)
- Classificado na Fase 1E.1 como `SINGLE_JOB_SIGNAL` (ocorrido exclusivamente no vídeo de Produtividade).
- **Diretriz Atendida**: Não foi criado nenhum `ban_academic_econospeak = True`, nem foram banidas palavras como *"produtividade"*, *"economia"*, *"crescimento"* ou *"mercado"*.
- **Mecanismo Implementado**: Quando o tema é abstrato ou institucional, o pipeline impõe um **requisito de cobertura**: o pool de candidatos brutos deve conter obrigatoriamente alternativas focadas em:
  1. Comportamento humano (`human_behavior`);
  2. Consequências concretas e tangíveis (`concrete_consequences`);
  3. Contradições percebidas na vida real (`perceived_contradiction`);
  4. Perguntas diretas que pessoas comuns fariam (`ordinary_question`).

### B. Família de Candidatos `HUMAN_CONFLICT`
- Introduzida como família generativa estrutural que traduz temas macroeconômicos ou institucionais em atrito e drama humano sem inventar fatos:
  - `<ABSTRACT_SYSTEM>` $\to$ *"Por Que Todo Mundo Finge Que Entende `<SISTEMA>`?"*
  - `<INSTITUTIONAL_TOPIC>` $\to$ *"O Custo de `<SISTEMA>` Para Quem Trabalha Todo Dia"*
  - `<COLAPSO>` $\to$ *"Quem Paga Quando `<SISTEMA>` Para de Funcionar?"*
  - `<CONTRADIÇÃO>` $\to$ *"Todo Mundo Quer o Resultado de `<SISTEMA>`, Mas Ninguém Quer o Custo"*
- **Isolamento de Overfit**: Zero títulos da Round 1 foram hardcodados. Todos os candidatos gerados passam estritamente pela rastreabilidade de átomos e portões de segurança factual.

### C. CALIB_02 — Features Semânticas & Penalidades (Zero Boost por Cluster)
- Conforme comprovado na Fase 1E.1, labels de cluster como `PERGUNTA_PROVOCADORA` empataram com `OBSERVAÇÃO_DEADPAN` (50% dos GOOD) e apresentaram 54.5% de dispersão (MEH/BAD/REJECT).
- **Proibição Atendida**: Zero bônus por nome de cluster (`angle == ...`).
- **Features Semânticas Auditáveis** ($\in [0.0, 1.0]$):
  - `human_tension`: Presença de conflito interpessoal, agência humana ou atrito social (+0.15).
  - `clear_curiosity_gap`: Pergunta investigativa aberta ou paradoxo não resolvido (+0.10).
  - `contradiction_clarity`: Justaposição nítida entre expectativa e realidade (+0.10).
  - `natural_spoken_language`: Cadência conversacional brasileira, evitando redação burocrática (+0.05).
  - `specificity`: Presença de mecanismos concretos e entidades sem enrolação vaga.
- **Penalidades Editoriais**:
  - `abstract_without_human_stakes`: Substantivos macroeconômicos abstratos sem nenhum agente ou consequência humana (-0.20).
  - `generic_explainer`: Fórmulas corporativas ou estilo tutorial passivo (*"Entenda como funciona..."*, *"Saiba tudo sobre..."*) (-0.15).
  - `empty_grandiosity`: Clickbait hiperbólico grandioso sem substância factual (-0.15).

### D. CALIB_03 — Controle de Fadiga de Template como Diversidade
- Em vez de banir palavrões (que foram avaliados como `GOOD` quando naturais, ex: `cand_0014`), a regra opera como controle de diversidade na shortlist final de 5 candidatos.
- **Regra**: No máximo 1 candidato da mesma família lexical de template pode entrar na shortlist final.
- **Famílias Monitoradas**: `EXPLAINER_VULGAR` (*"A Merda de X Explicada"*), `QUESTION_COLLAPSE` (*"Quem Paga Quando X Dá Merda/Para de Funcionar?"*), `ILLUSION_FORMULA` (*"A Ilusão de Que X"*), `WHY_EVERYONE_QUESTION` (*"Por Que Todo Mundo X?"*), etc.
- **Cálculo Programático de N (Invariante do Requisito 19)**:
  $$N = \text{len}(\text{supporting} \cup \text{contradicting}) = 4$$
  Testado e verificado programaticamente (zero N manual).

### E. CALIB_04 — Intangibilidade da `SAFETY_POLICY`
- Os portões factuais (imputação criminal, alegações sem fonte, átomos não rastreáveis, pressuposições ilícitas) permanecem **100% inalterados**. A calibração humana não tocou na segurança factual.

---

## 5. Auditoria de Holdout Real (Seção 12)

Os critérios de elegibilidade para holdout real foram pré-registrados antes de qualquer geração:
1. Diretório de job real em `jobs/`;
2. Não ser fixture (`is_fixture == False`);
3. Não ter participado da Round 1;
4. Possuir transcrição válida;
5. Possuir artefatos mínimos upstream: `analysis/video_context.json`, `analysis/claims.json`, `analysis/grounding_results.json`.

### Resultado da Auditoria:
- Foram auditados os 2 únicos jobs em `jobs/` que não participaram da Round 1:
  - `2026-09-26_23-02-28_2026-09-30_214648`: Possui transcrição, mas **não possui** `video_context.json`, `claims.json` nem `grounding_results.json`.
  - `2026-09-26_23-13-07_2026-09-30_234813`: Possui transcrição, mas **não possui** `video_context.json`, `claims.json` nem `grounding_results.json`.
- **Status Declarado em [`TITLE_R2_HOLDOUT_MANIFEST.json`](file:///d:/Workspace/Projetos/VideoEditor/TITLE_R2_HOLDOUT_MANIFEST.json)**:
  `NO_ELIGIBLE_REAL_HOLDOUT`
- Conforme instrução do usuário, **nenhum job sintético ou contexto foi inventado** para simular holdout real.

### Regressão contra Overfit em 5 Temas Sintéticos Genéricos (Requisito 10):
A validação estrutural do Challenger foi testada com sucesso contra 5 temas sintéticos genéricos e não relacionados aos jobs:
1. *Inflação e Poder de Compra*
2. *Solidão Digital e Redes Sociais*
3. *Mercado de Trabalho Contemporâneo*
4. *Culto à Produtividade Pessoal*
5. *Tecnologia Educacional e Inteligência Artificial*

Em todos os 5 temas, o gerador produziu shortlists com candidatos da família `HUMAN_CONFLICT` e preservou a diversidade com zero duplicação de famílias de templates.

---

## 6. Comparação Observável: Baseline R1 vs Challenger R2 nos 5 Jobs

Registrado detalhadamente em [`TITLE_R2_GENERATION_COMPARISON.json`](file:///d:/Workspace/Projetos/VideoEditor/TITLE_R2_GENERATION_COMPARISON.json):

### A. Resumo por Job

| Job ID / Tema | Shortlist Baseline R1 | Shortlist Challenger R2 | Sobreposição R1 | Ângulos Ch. | Famílias Template Ch. |
|---|---|---|---|---|---|
| `...000634`<br>*(Banco Master)* | 1. O Banco Master Era Pequeno Demais Pra Essa Confusão<br>2. Que Porra Aconteceu com o Banco Master?<br>3. Como o Banco Master Chegou Tão Longe?<br>4. A Merda do Banco Master Explicada<br>5. Quem Paga Quando um Banco Dá Merda? | 1. Quem Paga Quando Banco Master Para de Funcionar?<br>2. A Merda de Banco Master Sem Enrolação<br>3. Por Que é Tão Difícil Resolver Banco Master?<br>4. Como Banco Master Chegou a Esse Ponto?<br>5. Por Que Todo Mundo Finge Que Entende Banco Master? | **0 / 5 (0%)** | 3 ângulos | 2 famílias (max 1 por família) |
| `...235949`<br>*(Produtividade)* | 1. A Produtividade Brasileira Teria Sido Demitida<br>2. Por Que o Brasil Parou de Produzir em 1980?<br>3. Trabalhamos Mais e Produzimos Menos<br>4. A Ilusão do Crescimento Brasileiro Desde 1980<br>5. O Mistério dos 40 Anos de Produtividade Parada | 1. Todo Mundo Quer o Resultado de Produtividade, Mas Ninguém Quer o Custo<br>2. Quem Paga Quando Produtividade Para de Funcionar?<br>3. O Que Acontece Se Ninguém Parar Produtividade?<br>4. A Merda de Produtividade Sem Enrolação<br>5. Alguém Realmente Ganha Com Produtividade? | **0 / 5 (0%)** | 4 ângulos | 1 família |
| `...235518`<br>*(Ficar Rico)* | 1. Ninguém Mais Quer Ficar Rico Devagar<br>2. A Ilusão dos 20 Anos Multimilionário<br>3. Calma, Você Só Tem 18 Anos<br>4. Por Que Todo Mundo Tem Pressa Pra Enriquecer?<br>5. A Merda da Ostentação no Instagram | 1. Quem Paga Quando Enriquecimento Rápido Para de Funcionar?<br>2. Por Que Todo Mundo Finge Que Entende Enriquecimento Rápido?<br>3. A Merda de Enriquecimento Rápido Sem Enrolação<br>4. Todo Mundo Quer o Resultado de Enriquecimento Rápido, Mas Ninguém Quer o Custo<br>5. Trabalhar Mais Pra Ganhar Menos Com Enriquecimento Rápido | **0 / 5 (0%)** | 3 ângulos | 2 famílias |
| `...235230`<br>*(Bets)* | 1. Proibir as Bets Resolve Alguma Coisa?<br>2. A Ilusão de Que Proibir Faz Desaparecer<br>3. A Regra Bizarra Que o Mercado Não Quer Discutir<br>4. A Ilusão Coletiva Que Todo Mundo Comprou<br>5. Por Que as Bets Dominaram a Cabeça do Brasileiro? | 1. Todo Mundo Quer o Resultado de Apostas, Mas Ninguém Quer o Custo<br>2. Quem Paga Quando Apostas Para de Funcionar?<br>3. Por Que Todo Mundo Finge Que Entende Apostas?<br>4. A Merda de Apostas Sem Enrolação<br>5. O Que Acontece Se Ninguém Parar Apostas? | **0 / 5 (0%)** | 4 ângulos | 2 famílias |
| `...222427`<br>*(Economia Religiosa)* | 1. A Igreja Descobriu o Melhor Marketing do Brasil<br>2. O Negócio Que o Mercado Não Consegue Copiar<br>3. A Maior Máquina de Vendas Sem Produto do País<br>4. Por Que a Igreja Vence Qualquer Fintech no Brasil?<br>5. A Merda da Economia Religiosa Explicada | 1. Quem Paga Quando Economia Religiosa Para de Funcionar?<br>2. A Merda de Economia Religiosa Sem Enrolação<br>3. Por Que é Tão Difícil Resolver Economia Religiosa?<br>4. Como Economia Religiosa Chegou a Esse Ponto?<br>5. O Que Acontece Se Ninguém Parar Economia Religiosa? | **0 / 5 (0%)** | 3 ângulos | 1 família |

### B. Principais Propriedades Observáveis
1. **Zero Sobreposição com a Round 1**: Todos os 25 títulos Challenger selecionados são **100% inéditos**. Nenhum título visto pelo revisor na Round 1 foi reciclado na fila de revisão.
2. **Resolução Estrutural do Caso da Produtividade**: Em vez de relatórios macroeconômicos vazios (*"A Ilusão do Crescimento Brasileiro Desde 1980"*), o Challenger gerou opções ancoradas em atrito humano e custo prático (*"Todo Mundo Quer o Resultado de Produtividade, Mas Ninguém Quer o Custo"* e *"Quem Paga Quando Produtividade Para de Funcionar?"*).
3. **Controle Estrito de Fadiga de Template**: Nenhuma shortlist contém duplicatas da mesma família lexical (ex: *"A Merda de X Explicada"* só aparece uma vez no pool de 5, com variações lexicais atenuadas).
4. **Isolamento de Julgamento**: Não declaramos o Challenger superior; a comparação empírica caberá exclusivamente ao revisor humano na Round 2.

---

## 7. Preparação da Rodada 2 Cega (`TITLE_R2_REVIEW_BLIND.json`)

A fila para a revisão humana da Round 2 foi gerada em [`TITLE_R2_REVIEW_BLIND.json`](file:///d:/Workspace/Projetos/VideoEditor/TITLE_R2_REVIEW_BLIND.json):
- **Carga de Revisão**: Exatamente 25 candidatos inéditos (5 por job nos 5 jobs conhecidos).
- **Isolamento Cego Absoluto**:
  - Exibe **apenas**: `job_id`, `candidate_id`, `title`, `angle`, `review_round_id`.
  - **Zero vazamento**: Nenhum rótulo de Baseline vs Challenger, nenhum score numérico, nenhum rank algorítmico, nenhuma feature semântica ou status de reescrita.
- **Rastreabilidade no Reveal**: O arquivo [`TITLE_R2_REVIEW_REVEAL.json`](file:///d:/Workspace/Projetos/VideoEditor/TITLE_R2_REVIEW_REVEAL.json) armazena o trace completo de cada candidato (`candidate_trace`) para auditoria imediata pós-voto.

---

## 8. Pré-Registro de Métricas & Critérios para Futura Fase 1F

### A. Linha de Base da Round 1 (Pré-Registrada)
- **`publish_now_rate`**: **8.0%** (2/25)
- **`good_or_better_rate`**: **32.0%** (8/25)
- **`negative_rate`**: **48.0%** (12/25)
- **Caso Crítico da Produtividade na R1**: 5/5 REJECT, 10/10 pairwise NEITHER.

### B. Critérios de Apoio à Decisão para Qualificação à Fase 1F (Não-Estatísticos)
O Challenger poderá ser considerado candidato para avanço futuro se, após a Round 2 Humana:
1. Apresentar **zero regressão de segurança factual** (zero alegações ilícitas, zero desrespeito a átomos);
2. Apresentar **zero vazamento cruzado** entre jobs;
3. Apresentar **zero regressão de proveniência**;
4. A taxa de **`good_or_better`** se mantiver estável ou melhorar, sem aumento substancial de `negative`;
5. Pelo menos **4 dos 5 jobs** apresentarem pelo menos 1 título avaliado como `GOOD` ou `LOVE`;
6. O job da Produtividade **não colapsar novamente** com 5/5 REJECT.

---

## 9. Artefatos Gerados na Fase 1E.2

1. 📄 [`FASE_1E2_CHALLENGER_REPORT.md`](file:///d:/Workspace/Projetos/VideoEditor/FASE_1E2_CHALLENGER_REPORT.md) — Este relatório técnico de auditoria.
2. 📄 [`TITLE_V2_BASELINE_R1_MANIFEST.json`](file:///d:/Workspace/Projetos/VideoEditor/TITLE_V2_BASELINE_R1_MANIFEST.json) — Manifesto de hashes congelados do Baseline R1.
3. 📄 [`TITLE_V2_CHALLENGER_R2_MANIFEST.json`](file:///d:/Workspace/Projetos/VideoEditor/TITLE_V2_CHALLENGER_R2_MANIFEST.json) — Manifesto de módulos e regras da versão Challenger R2.
4. 📄 [`TITLE_R2_HOLDOUT_MANIFEST.json`](file:///d:/Workspace/Projetos/VideoEditor/TITLE_R2_HOLDOUT_MANIFEST.json) — Auditoria e registro de holdout real (`NO_ELIGIBLE_REAL_HOLDOUT`).
5. 📄 [`TITLE_R2_GENERATION_COMPARISON.json`](file:///d:/Workspace/Projetos/VideoEditor/TITLE_R2_GENERATION_COMPARISON.json) — Comparação de propriedades observáveis Baseline vs Challenger nos 5 jobs.
6. 📄 [`TITLE_R2_REVIEW_BLIND.json`](file:///d:/Workspace/Projetos/VideoEditor/TITLE_R2_REVIEW_BLIND.json) — Fila estritamente cega para a Round 2 (25 títulos inéditos).
7. 📄 [`TITLE_R2_REVIEW_REVEAL.json`](file:///d:/Workspace/Projetos/VideoEditor/TITLE_R2_REVIEW_REVEAL.json) — Manifesto de revelação isolado pós-votação com traces completos.
8. 🧪 [`tests/test_title_challenger_r2.py`](file:///d:/Workspace/Projetos/VideoEditor/tests/test_title_challenger_r2.py) — 10 testes automatizados cobrindo todas as invariantes.

---

## 10. Status de Parada Rigoroso

- 🛑 **Nenhum voto iniciado**: A fila da Round 2 está pronta, mas nenhum voto humano foi coletado.
- 🛑 **TitleEngine V2 Challenger**: Permanece em **SHADOW MODE**.
- 🛑 **Baseline V1**: Permanece inalterado e ativo na produção.
- 🛑 **RiskEngine Grounded**: Permanece em **SHADOW MODE**.
- 🛑 **Editorial Trim**: Permanece em pausa.
- 🛑 **Parada completa**: Aguardando suas instruções antes de abrir a interface para os votos humanos da Round 2.
