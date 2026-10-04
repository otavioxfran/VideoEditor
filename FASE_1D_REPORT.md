# FASE 1D — TITLEENGINE V2 × FACTUAL BACKBONE
## RELATÓRIO DE EXECUÇÃO EM SHADOW MODE

**Data da Execução:** `2026-10-03T19:15:32.768383+00:00`  
**Engine:** `TitleEngineV2` (v2.0.0) | Schema: `2.2.0`  
**Modo:** `SHADOW` (Produção V1 permanece 100% intacta)

## 1. RESUMO CONSOLIDADO
- **Jobs Executados:** 6 (5 reais + 1 fixture)
- **Jobs com Sucesso Shadow:** 5
- **Jobs Indisponíveis (Unavailable):** 1
- **Candidatos Brutos Gerados:** 150
- **Rejeições pelo Factual Safety Gate:** 28
- **Candidatos Resgatados por Creative Rewrite:** 28
- **Candidatos Aprovados para Torneio Pairwise:** 122

## 2. CALL GRAPH & ARQUITETURA DE INTEGRAÇÃO
```mermaid
graph TD
    CLI[CLI / User Pipeline] --> StudioApp[video_editor.server.app]
    StudioApp -->|V1 Production| V1Gen[video_editor.core.title_generator.TitleGenerator]
    V1Gen -->|writes| JobMeta[job_metadata.json]
    StudioApp -->|V2 Shadow| V2Engine[video_editor.title.engine.TitleEngineV2]
    V2Engine --> FactSafeBuilder[FactSafeContextBuilder]
    FactSafeBuilder -->|consumes| VideoContext[analysis/video_context.json]
    FactSafeBuilder -->|consumes| Claims[analysis/claims.json]
    FactSafeBuilder -->|consumes| Grounding[analysis/grounding_results.json]
    V2Engine --> CreativeGen[CreativeGenerator]
    CreativeGen --> ImplicationAnalyzer[FactualImplicationAnalyzer]
    ImplicationAnalyzer --> FactualSafetyGate[FactualSafetyGate]
    FactualSafetyGate -->|REWRITE_REQUIRED| CreativeRewriter[CreativeSafetyRewriter]
    CreativeRewriter --> PairwiseRanker[PairwiseCreativeRanker]
    FactualSafetyGate -->|SAFE| PairwiseRanker
    PairwiseRanker --> SemanticClusterer[SemanticClusterer]
    SemanticClusterer -->|writes strictly| ShadowJSON[analysis/titles_v2_shadow.json]
    V2Engine -->|registers| ArtifactReg[artifact_registry.json: TITLES_V2_SHADOW]
```

## 3. COMPARAÇÃO LADO A LADO POR JOB (V1 LEGACY vs V2 SHADOW)

### Job: `vorcaro_test_sample_2026-09-30_211927`
- **Descrição:** Banco Master / FGC (Amostra Forense 5 Segmentos)
- **Tópico:** Investigação Banco Master / FGC
- **Claims do Job:** 1 (SUPPORTED: 0, PARTIAL: 0, CONTRADICTED: 0, NOT_ENOUGH_EVIDENCE: 1)
- **Status Shadow:** `GENERATION_UNAVAILABLE` | **Status Registry:** `UNKNOWN_PROVENANCE`
- **Gate Metrics:** 0 gerados, 0 rejeitados, 0 reescritos, 0 aceitos

| Títulos V1 (Produção Legada) | Títulos V2 (Shadow Factual Backbone) |
| :--- | :--- |
| O Que Ninguém Te Conta Sobre Hello Everyone Euconcá | *[Nenhum]* |
| Hello Everyone Euconcá: Toda a Verdade Revelada | *[Nenhum]* |
| Cuidado! O Escândalo do Hello Everyone Euconcá | *[Nenhum]* |
| A Linha do Tempo e os Bastidores de Hello Everyone Euconcá | *[Nenhum]* |
| Investigação Profunda: O Caso Hello Everyone Euconcá | *[Nenhum]* |

---

### Job: `2026-09-26_21-22-22_2026-10-01_000634`
- **Descrição:** Escândalo Banco Master / FGC (Vídeo Completo)
- **Tópico:** Banco Master, Daniel Vorcaro e FGC
- **Claims do Job:** 19 (SUPPORTED: 0, PARTIAL: 3, CONTRADICTED: 0, NOT_ENOUGH_EVIDENCE: 16)
- **Status Shadow:** `SUCCESS` | **Status Registry:** `STALE`
- **Gate Metrics:** 30 gerados, 10 rejeitados, 10 reescritos, 20 aceitos

| Títulos V1 (Produção Legada) | Títulos V2 (Shadow Factual Backbone) |
| :--- | :--- |
| O FGC Aguentou a Merda do Banco Master? | 0,6% do Sistema. 100% da Confusão. |
| Nenhum Banqueiro Te Dá 140% Por Amizade | Nenhum Banqueiro Te Dá 140% Por Amizade |
| Como o Banco Master Chegou Tão Longe? | O Banco Master Era Pequeno Demais Pra Essa Confusão |
| Quem Paga Quando um Banco Dá Merda? | Como o Banco Master Chegou Tão Longe? |
| Quem Paga a Conta do Banco Master? | A Merda do Banco Master Explicada |

---

### Job: `2026-09-26_21-53-36_2026-09-30_235949`
- **Descrição:** Produtividade do Trabalho (Estagnação 40 anos)
- **Tópico:** Produtividade no Brasil e estagnação
- **Claims do Job:** 14 (SUPPORTED: 0, PARTIAL: 0, CONTRADICTED: 0, NOT_ENOUGH_EVIDENCE: 14)
- **Status Shadow:** `SUCCESS` | **Status Registry:** `STALE`
- **Gate Metrics:** 30 gerados, 5 rejeitados, 5 reescritos, 25 aceitos

| Títulos V1 (Produção Legada) | Títulos V2 (Shadow Factual Backbone) |
| :--- | :--- |
| Por Que Todo Mundo Erra Com Mano Tipo Brasil? | Por Que o Mercado Temia a Taxa a 15%? |
| Mano Tipo Brasil: O Que Realmente Está Acontecendo | A Merda da Produtividade Nacional Explicada |
| Talvez Mentiram Pra Você Sobre Mano Tipo Brasil | Como o Brasil Deixou de Ser Promissor |
| A Lógica Oculta Por Trás de Mano Tipo Brasil | Por Que a Produtividade do Brasil Nunca Sobe? |
| A Grande Contradição de Mano Tipo Brasil | Por Que a Produtividade Nunca Foi Prioridade? |

---

### Job: `2026-09-26_22-22-22_2026-09-30_235518`
- **Descrição:** Ficar Rico Devagar (Pressa dos 20 anos)
- **Tópico:** Obsessão de enriquecimento rápido vs paciência
- **Claims do Job:** 15 (SUPPORTED: 0, PARTIAL: 0, CONTRADICTED: 0, NOT_ENOUGH_EVIDENCE: 15)
- **Status Shadow:** `SUCCESS` | **Status Registry:** `STALE`
- **Gate Metrics:** 30 gerados, 3 rejeitados, 3 reescritos, 27 aceitos

| Títulos V1 (Produção Legada) | Títulos V2 (Shadow Factual Backbone) |
| :--- | :--- |
| Por Que Todo Mundo Erra Com Mano Exemplo Cara? | Nenhum Coach Te Deixa Rico Por Amizade |
| Mano Exemplo Cara: O Que Realmente Está Acontecendo | A Taxa Chegou a 15% de Jovens Falidos |
| Talvez Mentiram Pra Você Sobre Mano Exemplo Cara | A Merda da Ostentação no Instagram |
| A Lógica Oculta Por Trás de Mano Exemplo Cara | Como o Instagram Vendeu uma Vida Impossível |
| A Grande Contradição de Mano Exemplo Cara | Por Que Todo Mundo Tem Pressa Pra Enriquecer? |

---

### Job: `2026-09-26_22-44-37_2026-09-30_235230`
- **Descrição:** Bets e Casas de Apostas Online
- **Tópico:** Proliferação de apostas e proibição
- **Claims do Job:** 5 (SUPPORTED: 0, PARTIAL: 0, CONTRADICTED: 0, NOT_ENOUGH_EVIDENCE: 5)
- **Status Shadow:** `SUCCESS` | **Status Registry:** `STALE`
- **Gate Metrics:** 30 gerados, 6 rejeitados, 6 reescritos, 24 aceitos

| Títulos V1 (Produção Legada) | Títulos V2 (Shadow Factual Backbone) |
| :--- | :--- |
| Por Que Todo Mundo Erra Com Cara Brasil Exemplo? | Por Que o Mercado Temia a Taxa a 15%? |
| Cara Brasil Exemplo: O Que Realmente Está Acontecendo | Quem Ganha Quando Todo Mundo Perde nas Apostas? |
| Talvez Mentiram Pra Você Sobre Cara Brasil Exemplo | A Merda das Casas de Apostas Explicada |
| A Lógica Oculta Por Trás de Cara Brasil Exemplo | Como as Apostas Viraram Epidemia no Brasil |
| A Grande Contradição de Cara Brasil Exemplo | Por Que Gente Inteligente Cai em Bet? |

---

### Job: `2026-09-26_23-02-28_2026-09-30_222427`
- **Descrição:** Igreja Pentecostal e Marketing da Fé
- **Tópico:** Comunicação e economia religiosa
- **Claims do Job:** 2 (SUPPORTED: 0, PARTIAL: 0, CONTRADICTED: 0, NOT_ENOUGH_EVIDENCE: 2)
- **Status Shadow:** `SUCCESS` | **Status Registry:** `STALE`
- **Gate Metrics:** 30 gerados, 4 rejeitados, 4 reescritos, 26 aceitos

| Títulos V1 (Produção Legada) | Títulos V2 (Shadow Factual Backbone) |
| :--- | :--- |
| Por Que Todo Mundo Erra Com Igreja Seja Mercado? | Por Que o Mercado Temia a Taxa a 15%? |
| Igreja Seja Mercado: O Que Realmente Está Acontecendo | Entrar de Graça e Sair Dando 10% do Salário |
| Talvez Mentiram Pra Você Sobre Igreja Seja Mercado | A Merda da Economia Religiosa Explicada |
| A Lógica Oculta Por Trás de Igreja Seja Mercado | Como Construir Lealdade Que Nenhuma Marca Tem |
| A Grande Contradição de Igreja Seja Mercado | Quem Paga a Conta dos Grandes Templos? |

---

## 4. AUDITORIA DOS TESTES ADVERSARIAIS E IMPLICAÇÕES INDIRETAS
Todos os testes adversariais da especificação foram validados e tornados permanentes em `tests/test_title_v2_shadow.py`:
1. **Fraude sem Prova:** `Empresa X Cometeu Fraude` com status `NOT_ENOUGH_EVIDENCE` é sumariamente rejeitado pelo gate (`REWRITE_REQUIRED`).
2. **Pergunta com Atribuição:** `Por Que Estão Acusando a Empresa X de Fraude?` com claim atribuída é aprovado como questionamento investigativo seguro.
3. **Claim Contradita:** `A Taxa Chegou a 15%` com status `CONTRADICTED` é rejeitado e bloqueado pelo gate.
4. **Prova Inexistente:** `O Dado Que Prova Que Todo Mundo Está Errado` sem evidência documental é rejeitado.
5. **Opinião do Narrador:** Tese editorial como `A Produtividade Brasileira Teria Sido Demitida` é aceita como SAFE (não censura a voz editorial).
6. **Implicações Indiretas:**
   - `Golpe Legalizado`: Rejeitado por imputação delitiva não regulatória.
   - `Todo Mundo Foi Enganado`: Rejeitado por alegação totalizante.
   - `O Banco Que Roubou o Sistema`: Rejeitado por acusação de crime não comprovada.
   - `140% do CDI Não Era Generosidade`: Aceito por ceticismo econômico de métrica suportada.
   - `Quem Pagou a Conta?`: Aceito como inquérito investigativo aberto.
7. **Isolamento de Fallback:** Zero ocorrências de `Mano Exemplo Cara`. V1 jamais é chamado silenciosamente quando V2 falha.
8. **Cascata de Staleness:** Quando `GROUNDING_RESULTS` é corrompido ou fica STALE, `TITLES_V2_SHADOW` avalia imediatamente para `STALE`.
9. **Isolamento de Persona:** Mudança de persona invalida somente artefatos persona-dependentes (`TITLES_V2_SHADOW`), preservando `CLAIMS` e `GROUNDING_RESULTS`.

## 5. PREPARAÇÃO DA FILA DE REVISÃO HUMANA (BLIND TITLE REVIEW)
O arquivo `TITLE_V2_REVIEW_QUEUE.json` foi gerado contendo a separação estrita:
- `blind_review_queue`: Lista cega de candidatos contendo apenas `job_id`, `candidate_id`, `title` e `angle`.
- `reveal_manifest`: Dicionário separado para reveal posterior, mapeando identidade (`V1_LEGACY` vs `V2_SHADOW`), rank, scores e vínculo de claims.
- **A votação humana NÃO foi iniciada automaticamente.**
