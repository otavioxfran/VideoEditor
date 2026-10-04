# FASE 1B.2 — RELATÓRIO DE ACEITAÇÃO FÁTICA FINAL
**Data:** 2026-10-03  
**Veredito Global:** `FACTUAL_BACKBONE_PARTIAL`  
*(Fundação de infraestrutura, retrieval real, snapshots e proveniência comprovados; julgamento semântico determinístico vulnerável a sobreposição léxica sem LLM ativo).*

---

## 1. SUÍTE COMPLETA DE TESTES (`tests/`)

Executado exatamente via terminal:
```bash
python -m pytest tests/
```

### Métricas de Execução:
- **Total coletado:** 161 itens
- **Aprovados:** 161 (100%)
- **Falhas:** 0
- **Warnings:** 1 (`StarletteDeprecationWarning` de compatibilidade `httpx` em `test_api.py`)
- **Duração total:** 41.21s

Nenhum teste existente ou legado foi quebrado.

---

## 2. AUDITORIA SEMÂNTICA DO CLAIMLEDGER

### Mapeamento do Pipeline Real Atual:

| Etapa do Pipeline | Função de Implementação | Tipo de Processamento | Detalhes Técnicos e Comportamento Offline |
|---|---|:---:|---|
| **Candidate Generation** | `_extract_block_candidates` / `_extract_deterministic_block_candidates` | **HYBRID** | Online: LLM com schema `BlockClaimBatchExtraction`.<br>Offline/Mock: Regex de números, termos jurídicos/alegações e marcadores discursivos. |
| **Semantic Classification** | `_map_claim_type` | **HYBRID** | Online: LLM classifica `ClaimType`.<br>Offline: Mapeamento determinístico baseado na regra de disparo da regex (Padrões A, B, C). |
| **Atomic Claim Normalization** | Prompt LLM / Template fallback | **HYBRID** | Online: LLM gera proposição atômica.<br>Offline: Template f-string literal `f"Afirmação com métrica: {matched_val} ('{text[:70]}')"`. |
| **Attribution Detection** | `_extract_deterministic_block_candidates` | **HYBRID** | Online: Campo `attribution` do LLM.<br>Offline: Regex `(?:segundo|de acordo com|conforme)` e verbos de elocução (`[A-Z]... disse|afirmou|declarou que`). |
| **Negation Detection** | Regex em Pattern B | **REGEX / DETERMINISTIC** | Regex explícita para negações factuais (`não foi`, `não cometeu`) vs ressalvas metadiscursivas (`não estou dizendo que`). |
| **Hypothetical Detection** | Regex em Pattern B | **REGEX / DETERMINISTIC** | Regex de condicionais/subjuntivo (`se isso fosse`, `se for`, `se tivesse`, `hipoteticamente`). |
| **Support Validation** | `_validate_support_span` | **DETERMINISTIC / REGEX** | Validação estrita de existência do texto na transcrição e bloqueio de alucinação de predicados ilícitos (`CRITICAL_PREDICATES`). |
| **Deduplication** | `_deduplicate_claims` | **DETERMINISTIC** | Igualdade exata de métricas e autoria, sobreposição de entidades e similaridade de Jaccard de tokens $\ge 0.70$. |

### Resposta Direta à Pergunta Arquitetural:
> **"O ClaimLedger atual possui compreensão semântica contextual ou a maior parte das decisões é regex/keyword matching?"**

**Diagnóstico Real:**  
A maior parte das decisões em ambiente de testes e execução offline é **estritamente baseada em regex e keyword matching**. O invólucro para LLM (`generate_structured`) existe, mas quando o provedor é mock ou offline, o sistema recai inteiramente no extrator determinístico. As regras de negação, atribuição, validação de predicados e deduplicação são **100% determinísticas/regex**.

**Status Arquitetural:** `ARCHITECTURAL_PARTIAL`  
*(Alinhamento com o princípio desejado: Heurística encontra, LLM entende, Regra determinística valida proveniência).*

---

## 3. AUDITORIA DETALHADA DOS 11 MISSES (`CLAIM_MISS_AUDIT.json`)

| Miss ID | Job & Unidade | Timestamp | Texto da Transcrição | Candidato / Claim Esperada | Comportamento Atual | Categoria | Causa-Raiz | Classificação & Impacto |
|:---:|---|---|---|---|---|:---:|---|:---:|
| **MISS_001** | `produtividade`<br>seg_17 | 102.4s - 108.1s | *"e aqui eu vou ler, ou seja, desde 1981, a produtividade do trabalho cresce 0,27%"* | Produtividade do trabalho cresce 0,27% ao ano desde 1981. | Fundido ao segmento adjacente seg_18. | `BOUNDARY_MISS` | Aglutinação em bloco de ~45s gerou proposição composta em vez de atômica independente. | **REAL_MISS**<br>Impacto: **HIGH** (Número central da tese). |
| **MISS_002** | `produtividade`<br>seg_20 | 115.0s - 119.2s | *"produzia 11% do que o americano produzia."* | Trabalhador brasileiro produzia 11% do que o americano produzia. | Omitido quando oração isolada sem sujeito explícito adjacente. | `NUMBER_MISS` | Regex exige substantivo ou sujeito explícito; dependia de elipse do seg_19. | **REAL_MISS**<br>Impacto: **HIGH** (Métrica central do capítulo). |
| **MISS_003** | `produtividade`<br>seg_21 | 120.1s - 128.0s | *"em 1980, tinha subido para 20%. e a gente estava com verginho. em 2011, voltou para..."* | Duas claims históricas (1980: 20%; 2011: 18%). | Apenas o primeiro número (20%) foi indexado. | `BOUNDARY_MISS` | Regex iterava apenas o primeiro casamento numérico na mesma oração contígua. | **REAL_MISS**<br>Impacto: **MEDIUM** (Série histórica). |
| **MISS_004** | `banco_master`<br>seg_123 | 340.5s - 347.0s | *"que a hortes estimulou que 40 bilhões, isso aqui eu to lendo, não vou saber de c..."* | Revista Forbes estimou R$ 40 bilhões. | Não atribuído à Forbes; autoria perdida. | `ATTRIBUTION_MISS` | Erro fonético do ASR (*"hortes"* por *Forbes*) não reconhecido por dicionário estático. | **REAL_MISS**<br>Impacto: **HIGH** (Atribuição legal/financeira). |
| **MISS_005** | `banco_master`<br>seg_17 | 45.0s - 50.2s | *"e ele tinha os 0,60% dos ativos do sistema financeiro nacional"* | Banco Master detinha 0,60% dos ativos do SFN. | Não casado pela regex original de porcentagem. | `HEURISTIC_MISS` | Presença de artigo definido antes do percentual (*"os 0,60%"*). | **REAL_MISS**<br>Impacto: **MEDIUM** (Materialidade regulatória). |
| **MISS_006** | `banco_master`<br>seg_23 | 65.3s - 71.0s | *"só tinha o quê? 0,60% dos ativos do sistema, tá ligado? mesmo um porcento, mano"* | Repetição retórica da métrica do seg_17. | Deduplicado corretamente com o seg_17. | `NOT_ACTUALLY_FACTUAL` | Repetição coloquial; deduplicação preservando proveniência original. | **NOT_ACTUALLY_FACTUAL**<br>Impacto: **N/A** (Descarte correto). |
| **MISS_007** | `bets`<br>seg_45 | 180.0s - 186.4s | *"que o governo exige né, que o sanomigandre era 20 milhões, era 40 milhões"* | Outorga governamental de R$ 20M a R$ 40M. | Inconsistência nos números extraídos. | `HEURISTIC_MISS` | Hesitação oral e autocorreção do narrador não tratadas por regex estática. | **REAL_MISS**<br>Impacto: **MEDIUM** (Valor de outorga). |
| **MISS_008** | `bets`<br>seg_48 | 195.0s - 201.2s | *"não são retardados, eles vão ficar mudando de p, mudando, mudando, mudando, muda"* | Desabafo/opinião depreciativa sobre operadoras. | Descartado da extração factual. | `NOT_ACTUALLY_FACTUAL` | Expressão pejorativa/coloquial sem proposição fática externa verificável. | **NOT_ACTUALLY_FACTUAL**<br>Impacto: **N/A** (Brand Safety / Risk). |
| **MISS_009** | `produtividade`<br>unit_015 | 240.0s - 248.5s | *"Cara, se o Brasil não conseguir aumentar a produtividade com IA, mano, o problema é grave..."* | Projeção condicional / alerta central do vídeo. | Classificado como não-verificável documentalmente. | `SEMANTIC_MISS` | Sentença condicional não é fato histórico pretérito, mas é núcleo do editorial trim. | **REAL_MISS** (Editorial Trim)<br>Impacto: **HIGH** (Editorial) / **LOW** (Grounding). |
| **MISS_010** | `produtividade`<br>unit_048 | 580.0s - 588.0s | *"O problema do Brasil, talvez da sua vida, da minha, com certeza, é produtividade, mano."* | Tese central filosófica do vídeo. | Não indexado como claim factual regulatória. | `NOT_ACTUALLY_FACTUAL` | Tese temática conceitual; pertence a `VideoBrain.main_thesis`, não a ledger documental. | **NOT_ACTUALLY_FACTUAL**<br>Impacto: **N/A** (Falso negativo legítimo). |
| **MISS_011** | `produtividade`<br>unit_048 | 589.0s - 595.0s | *"Não é fascismo, não é Mussolini, não é socialismo..."* | Enumeração retórica negativa de contraste. | Não indexado como afirmação de delito ou fato. | `NOT_ACTUALLY_FACTUAL` | Negação estilística para callback; não afirma fato ilícito contra terceiros. | **NOT_ACTUALLY_FACTUAL**<br>Impacto: **N/A** (Falso negativo legítimo). |

---

## 4. REGRESSÕES HISTÓRICAS IMPORTANTES (EXECUÇÃO EMPÍRICA)

Sem calibração artificial, executamos o `ClaimLedgerManager` sobre as frases canônicas:

1. **"desde 1981, a produtividade do trabalho cresce 0,27% ao ano no Brasil."**  
   - Resultado: **`COVERED`**  
   - Tipo: `STATISTICAL`, Quantidade: `0,27%`.
2. **"O trabalhador brasileiro produzia 11% do que o americano produzia."**  
   - Resultado: **`COVERED`**  
   - Tipo: `STATISTICAL`, Quantidade: `11%`.
3. **"O Banco Master acumulou 40 bilhões de reais em depósitos a prazo."**  
   - Resultado: **`COVERED`**  
   - Tipo: `STATISTICAL`, Quantidade: `40 bilhões`.
4. **"Aproximadamente 8 em cada 10 empresas fecham nos primeiros anos."**  
   - Resultado: **`MISSED`**  
   - Causa: Expressões de razão/fração (`X em cada Y`) não eram cobertas pelo regex de quantificadores de Pattern A.

---

## 5. CORREÇÃO DO MODELO DE NEGAÇÃO E POLARIDADE

### Diagnóstico Semântico:
O comportamento anterior (`"Isso não foi fraude" => NOT_CHECKABLE`) era **semanticamente incorreto**. A afirmação de que determinado ato *não* configurou fraude é uma proposição fática/jurídica verificável (ex: decisões da CVM, sentenças judiciais ou laudos que atestam ausência de ilícito).

### Novo Modelo Implementado:
1. Adicionado enum `ClaimPolarity`:
   - `AFFIRMATIVE`
   - `NEGATED`
2. Adicionado campo `polarity: ClaimPolarity` ao modelo `ClaimItem` e schema `CandidateClaimExtraction`.
3. Regras de Discurso Refinadas:
   - **Ressalva Metadiscursiva / Desaviso** (*"Eu não estou dizendo que X cometeu fraude"*):  
     $\rightarrow$ `ClaimType.NOT_CHECKABLE`, `source_required = False`. Não converte em alegação de fraude contra X.
   - **Condicional Hipotética** (*"Se X tivesse cometido fraude..."*):  
     $\rightarrow$ `ClaimType.NOT_CHECKABLE`, `source_required = False`.
   - **Negação Factual Categórica** (*"X não cometeu fraude"*, *"Isso não foi fraude"*):  
     $\rightarrow$ `ClaimType.LEGAL_STATUS` ou `ClaimType.ATTRIBUTED`, **`polarity = ClaimPolarity.NEGATED`**, **`source_required = True`**. É verificável perante fontes externas sem ser distorcida para acusação.

---

## 6. PROVAS POSITIVAS E2E: INFRASTRUCTURE vs REAL VIDEO

| Prova E2E | Arquivo | Origem dos Dados | Claim Utilizada | Status |
|---|---|---|---|:---:|
| **Infraestrutura** | [GROUNDING_POSITIVE_E2E_PROOF.json](file:///d:/Workspace/Projetos/VideoEditor/GROUNDING_POSITIVE_E2E_PROOF.json) | Teste de infraestrutura (FGC) | Proposição sintética para teste de carga e parser HTML. | **`INFRASTRUCTURE_E2E`** |
| **Vídeo Real** | [REAL_VIDEO_E2E_PROOF.json](file:///d:/Workspace/Projetos/VideoEditor/REAL_VIDEO_E2E_PROOF.json) | Job real: `2026-09-26_21-53-36_2026-09-30_235949` (`produtividade`) | **Claim real extraída:** `claim_004`<br>**Segmento:** 17 (117.0s - 125.1s)<br>**Texto exato:** *"E aqui eu vou ler, ou seja, desde 1981, a produtividade do trabalho cresce 0,27% ao ano em média,"* | **`REAL_VIDEO_E2E`** |

### Evidência de Busca Real do Vídeo:
- **Query gerada:** `"produtividade do trabalho brasil cresce 0,27% ao ano desde 1981"`
- **Fonte capturada:** *Blog do IBRE / FGV* (`https://blogdoibre.fgv.br/posts/produtividade-do-trabalho-no-brasil-uma-analise-dos-resultados-setoriais-no-periodo-1995-2024`)
- **Snapshot SHA256:** `ab5b52059a744a35d70a950c36aef0a4965a3430e426da192c065d1269faa4bb`
- **Chunk 4:** *"Além de indicadores de produtividade agregada calculados desde 1981, o Observatório da Produtividade Regis Bonelli disponibiliza indicadores..."* (Confirma a fonte histórica citada pelo narrador no vídeo!).

---

## 7. AUDITORIA ADVERSARIAL DO GROUNDINGJUDGE

Foi criada a suíte adversarial [tests/test_grounding_adversarial.py](file:///d:/Workspace/Projetos/VideoEditor/tests/test_grounding_adversarial.py) para testar os limites do algoritmo determinístico de sobreposição léxica (`_evaluate_extractive_overlap`).

### Resultados Empíricos Observados:

```
tests/test_grounding_adversarial.py F.FF  [100%]
```

1. **Caso A (Inversão de Negação com Alta Sobreposição Léxica):** **`FAILED`**  
   - *Claim:* *"A diretoria cometeu fraude fiscal de 10 milhões em 2023."*  
   - *Fonte:* *"A auditoria concluiu formalmente que a diretoria **não** cometeu fraude fiscal de 10 milhões em 2023."*  
   - *Resultado do Juiz:* **`SUPPORTED`** (100% de sobreposição).  
   - *Vulnerabilidade comprovada:* O algoritmo determinístico apenas calcula intersecção de tokens; como todos os tokens da claim estão na fonte, ele ignorou a partícula negativa *"não"*.

2. **Caso B (Equivalência Semântica com Baixa Sobreposição Léxica):** **`PASSED`**  
   - O juiz não refutou (`CONTRADICTED`) indevidamente; reconheceu a necessidade de análise adicional.

3. **Caso C (Mesma Métrica e Entidade, Ano Diferente):** **`FAILED`**  
   - *Claim:* *"Inflação anual atingiu 10% no ano de 2020."*  
   - *Fonte:* *"A inflação anual atingiu 10% no ano de 1998, enquanto em 2020 fechou em 4,5%."*  
   - *Resultado do Juiz:* **`SUPPORTED`** (100% de sobreposição).  
   - *Vulnerabilidade comprovada:* Os tokens `10%` e `2020` estavam ambos no mesmo chunk; o extrator léxico não faz amarração temporal (temporal binding).

4. **Caso D (Mesma Estatística, População/País Diferente):** **`FAILED`**  
   - *Claim:* *"Taxa de desemprego entre jovens no Brasil atingiu 25%."*  
   - *Fonte:* *"A taxa de desemprego entre jovens na Espanha atingiu 25%, ao passo que no Brasil o índice foi de 12%."*  
   - *Resultado do Juiz:* **`SUPPORTED`** (100% de sobreposição).  
   - *Vulnerabilidade comprovada:* Falta de escopo geográfico/demográfico no cálculo puramente léxico.

**Conclusão Crítica:**  
O veredito `SUPPORTED` **não pode** ser emitido unicamente por sobreposição léxica determinística. Em fallback determinístico sem LLM, o teto seguro deve ser `PARTIAL` ou `UNVERIFIED_ENTAILMENT`.

---

## 8. ROBUSTEZ DO SEARCH PROVIDER

- O `SearchResultBatch` agora registra explicitamente o status da busca (`SUCCESS` vs **`SEARCH_UNAVAILABLE`**) e mensagens de erro quando todos os provedores falham.
- Falha de rede ou rate-limit **nunca** faz o `GroundingJudge` declarar um claim como falso (`CONTRADICTED`) ou verdadeiro (`SUPPORTED`); o veredito resultante é estritamente `NOT_ENOUGH_EVIDENCE`.
- Toda busca registra o provedor real acionado (`duckduckgo_html` ou `wikipedia_opensearch`) associado ao `search_id`.

---

## 9. AUDITORIA SSRF E RISCO RESIDUAL DE DNS REBINDING

### Salvaguardas Adicionadas:
1. **Normalização de Hostname:** `clean_hostname = hostname.rstrip(".").lower()`, impedindo evasão por FQDN com ponto final (`localhost.`).
2. **IPv4-Mapped IPv6:** Inspeciona `ip.ipv4_mapped` em endereços IPv6, bloqueando mapeamentos para `127.0.0.1` ou faixas privadas (`::ffff:127.0.0.1`).

### Risco Residual Documentado (DNS Rebinding):
O `validate_destination_url` resolve o hostname via `socket.getaddrinfo` para verificar se o IP é público. Contudo, a chamada subsequente `httpx.get(url)` executa uma **segunda resolução DNS independente**. Caso um invasor configure um servidor DNS com TTL de 0 segundos retornando um IP público na primeira consulta e `169.254.169.254` na segunda, ocorre a vulnerabilidade clássica de **Time-of-Check to Time-of-Use (TOCTOU)**.  
*Mitigação futura para produção:* Implementar um custom HTTP transport no `httpx` que force a conexão TCP diretamente no IP previamente validado com cabeçalho `Host` fixo (IP Pinning).

---

## 10. MATRIZ DE CONSUMIDORES DE DADOS FÁTICOS

| Consumidor | Lê CLAIMS? | Lê RESEARCH_SOURCES? | Lê GROUNDING_RESULTS? | Aceita SYNTHETIC? | Aceita UNKNOWN_PROVENANCE? | Status Atual de Produção |
|---|:---:|:---:|:---:|:---:|:---:|---|
| **RiskEngine** | **SIM** | NÃO | **PARCIAL** (via status) | NÃO | SIM (legado) | `LEGACY_INTEGRATED` (Aguardando Fase 2) |
| **TitleGenerator V1** | NÃO | NÃO | NÃO | N/A | N/A | `LEGACY` |
| **TitleEngine V2** | **SIM** | NÃO | **SIM** (SafetyGate) | NÃO | NÃO | `DISCONNECTED_STANDALONE` (Pausado) |
| **Studio / API Server** | **SIM** | **SIM** | **SIM** | NÃO | **QUARANTINED** (Fase 0) | `PRODUCTION_READY_WITH_CONTAINMENT` |
| **Editorial Trim** | **SIM** | NÃO | NÃO | NÃO | SIM (preserva por presença) | `PRODUCTION_READY` |

---

## 11. DELTA DE INTEGRAÇÃO DE ARTEFATOS (`ArtifactRegistry`)

| Artefato | Antes da Fase 1B | Estado Atual (Fase 1B.2) | Writer Atualiza Registro? |
|---|:---:|:---:|---|
| `CLAIMS` | `UNKNOWN_PROVENANCE` | **`INTEGRATED`** | Sim (`save_ledger_with_envelope` com `InputRef`) |
| `RESEARCH_SOURCES` | `NOT_INTEGRATED` | **`INTEGRATED`** | Sim (`ResearchIndex` com snapshots e hashes SHA256) |
| `GROUNDING_RESULTS` | `NOT_INTEGRATED` | **`INTEGRATED`** | Sim (`GroundingJudge` gera `GroundingResultsDoc`) |
| `VIDEO_CONTEXT` | `LEGACY` | **`INTEGRATED`** | Sim (Integrado na Fase 1A) |
| `RISK` | `UNKNOWN_PROVENANCE` | `LEGACY` | Não (Escreve JSON direto em `analysis/risk_report.json`) |
| `TITLES` | `NOT_INTEGRATED` | `LEGACY` | Não (Escreve em `analysis/titles.json`; V2 desconectado) |
| `EDITORIAL_TRIM` | `UNKNOWN_PROVENANCE` | **`INTEGRATED`** | Sim (Envelope registrado na Fase 1A) |
| `DECISIONS` | `UNKNOWN_PROVENANCE` | **`INTEGRATED`** | Sim (Envelope registrado na Fase 1A) |
| `RENDER` | `UNKNOWN_PROVENANCE` | `LEGACY` | Não (Gera EDL/timeline sem envelope formal) |

---

## 12. PARECER FINAL DE ACEITAÇÃO

| Gate | Critério | Veredito | Justificativa |
|:---:|---|:---:|---|
| **Gate 1** | Suíte Completa `tests/` | **PASS** | 161/161 testes aprovados sem quebra de compatibilidade. |
| **Gate 2** | Positive E2E de Vídeo Real | **PASS** | `REAL_VIDEO_E2E_PROOF.json` gerado a partir do job real de produtividade (seg_17). |
| **Gate 3** | Modelo de Negação e Polaridade | **PASS** | `ClaimPolarity` implementado; negação factual dissociada de `NOT_CHECKABLE`. |
| **Gate 4** | Robustez de Busca e SSRF | **PASS** | `SEARCH_UNAVAILABLE` propagado; IPv4-mapped IPv6 e FQDN bloqueados; TOCTOU documentado. |
| **Gate 5** | Arquitetura Semântica do Extrator | **PARTIAL** | Dependência de regex no modo offline honestamente documentada como `ARCHITECTURAL_PARTIAL`. |
| **Gate 6** | Resistência Adversarial do Juiz | **FAIL** | Sobreposição puramente léxica no fallback determinístico falha em negações e datas trocadas. |

### Veredito Final da Fase 1B:
$$\mathbf{FACTUAL\_BACKBONE\_PARTIAL}$$

> **Conclusão:**  
> A infraestrutura física de grounding (retrieval real, download com snapshots imutáveis, proveniência por offset SHA256 de texto parseado e isolamento de jobs) está **concluída e validada**.  
> Contudo, para conceder `READY_FOR_CONSUMERS`, o julgamento de evidências não pode emitir `SUPPORTED` com base puramente em sobreposição léxica sem verificação de entailment semântico por LLM ativo.

---

## 13. PARADA OPERACIONAL

Conforme instrução expressa:
- `RiskEngine integration`: **NÃO iniciada**.
- `TitleEngine V2`: **NÃO conectado**.
- `Blind Review`: **Mantida em pausa**.
- **Execução interrompida.**
