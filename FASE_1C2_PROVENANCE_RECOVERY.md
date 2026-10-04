# FASE 1C.2 — PROVENANCE RECOVERY & ZERO SELF-AUTHORED EVIDENCE
**Status**: CONCLUÍDO COM SUCESSO (ACCEPTANCE GATES ATENDIDOS)  
**Data**: 2026-10-03  
**Auditoria de Arquitetura**: 100% de conformidade com os princípios anti-branqueamento de evidências.

---

## 1. RESUMO EXECUTIVO

A **Fase 1C.2** foi instaurada para erradicar definitivamente qualquer possibilidade de textos redigidos pelo próprio sistema (como as variáveis `s1_text`, `s2_text`, `s3_text` criadas em Python durante a Fase 1C.1) serem classificados como documentos externos com proveniência `REAL`.

Todos os objetivos da fase foram atingidos:
1. **Contaminação Preservada e Quarentenada**: Nenhum artefato foi deletado silenciosamente. Os 33 arquivos afetados pela Fase 1C.1 foram catalogados em [`PHASE_1C1_CONTAMINATION_MANIFEST.json`](file:///d:/Workspace/Projetos/VideoEditor/PHASE_1C1_CONTAMINATION_MANIFEST.json) e os arquivos do Banco Master foram isolados em `research/quarantine/phase_1c1_manual_fixture/`.
2. **Bloqueio Estrutural Anti-Laundering**: Métodos criptográficos [`is_real_external_source`](file:///d:/Workspace/Projetos/VideoEditor/video_editor/grounding/schema.py#L350) e [`validate_provenance_mode`](file:///d:/Workspace/Projetos/VideoEditor/video_editor/grounding/schema.py#L395) foram incorporados ao [`ResearchSource`](file:///d:/Workspace/Projetos/VideoEditor/video_editor/grounding/schema.py#L281), exigindo correspondência exata do hash dos bytes baixados contra o arquivo em disco.
3. **Zero Test Mocks em Runner de Produção**: [`scripts/run_risk_1c_real_shadow.py`](file:///d:/Workspace/Projetos/VideoEditor/scripts/run_risk_1c_real_shadow.py) utiliza exclusivamente a infraestrutura canônica [`get_llm_provider()`](file:///d:/Workspace/Projetos/VideoEditor/video_editor/core/llm/factory.py#L12) e proíbe qualquer import de `tests.*`.
4. **Retrieval Real do Zero para o Banco Master**: Pesquisa e download ao vivo via [`HttpResearchProvider`](file:///d:/Workspace/Projetos/VideoEditor/video_editor/grounding/research_provider.py#L140). O snapshot de 209 KB da Wikipédia foi autenticamente salvo em disco com SHA256 verificado.
5. **Auditoria dos Demais 4 Vídeos**: Ficou comprovado e registrado que os outros 4 vídeos não possuíam pesquisa externa. Suas claims derivam do áudio real (`DETERMINISTIC_EXTRACTIVE`) e seus vereditos são honestamente classificados como `NOT_ENOUGH_EVIDENCE` com `research_provenance = "NO_EXTERNAL_RESEARCH"`.
6. **Caso 0,60% Refeito com Factualidade Estrita**: O retrieval real não encontrou menção aos `0,60%` nos documentos públicos obtidos. O veredito resultou honestamente em **NÃO CONFIRMADO** (`NOT_ENOUGH_EVIDENCE`), preservando a flag conservadora de `FACT_CHECK` no RiskEngine.
7. **Invalidação das Métricas da Fase 1C.1**: Os 64 deltas da 1C.1 foram arquivados em [`RISK_1C2_REAL_DELTAS.json`](file:///d:/Workspace/Projetos/VideoEditor/RISK_1C2_REAL_DELTAS.json) marcados formalmente como `evidence_provenance_verified = false`.
8. **Suíte Completa Aprovada**: `195 passed` (100% de aprovação sem nenhum skip ou ignore).

---

## 2. PRESERVAÇÃO DA CONTAMINAÇÃO & MANIFESTO 1C.1

A Fase 1C.1 gerou artefatos a partir de strings locais redigidas em Python e associadas a URLs externas. Em cumprimento estrito ao comando da Fase 1C.2, esses arquivos não foram descartados:
- **Diretório de Quarentena**: `jobs/2026-09-26_21-22-22_2026-10-01_000634/research/quarantine/phase_1c1_manual_fixture/`
  * `sources.json` (7.816 bytes, SHA256: `ec0eb24f...`)
  * `documents/bacen_fgc_estatuto_oficial.txt` (813 bytes, SHA256: `c68f73ba...`)
  * `documents/bacen_relatorio_estabilidade_sfn.txt` (347 bytes, SHA256: `1298820b...`)
  * `documents/valor_economico_investigacao_master.txt` (839 bytes, SHA256: `2e7895b4...`)
  * `index/chunks.json` (4.101 bytes, SHA256: `7f42d500...`)
- **Manifesto Completo**: [`PHASE_1C1_CONTAMINATION_MANIFEST.json`](file:///d:/Workspace/Projetos/VideoEditor/PHASE_1C1_CONTAMINATION_MANIFEST.json) contendo 33 entradas auditadas com path, SHA256, mtime, classificação (`MANUAL_FIXTURE`, `SYNTHETIC`, `INVALIDATED_REPORT`) e justificativa de contaminação.

---

## 3. REGRA FUNDAMENTAL DE SOURCE PROVENANCE E BLOQUEIO ESTRUTURAL

Para eliminar o risco de "lavagem de dados", foi estabelecida a distinção estrita e sequencial:
```
NETWORK RESPONSE (Bytes brutos)
  ↓
RAW_SOURCE_SNAPSHOT (Arquivo imutável em disco com raw_sha256)
  ↓
PARSED_DOCUMENT (parsed_text_sha256 + parser_name + parser_version)
  ↓
EVIDENCE_CHUNK (Offset de caracteres + snapshot_sha256)
```

No modelo [`ResearchSource`](file:///d:/Workspace/Projetos/VideoEditor/video_editor/grounding/schema.py#L281), foi implementado o validador:
```python
def is_real_external_source(self, base_dir: Optional[Path] = None) -> Tuple[bool, str]:
    if self.is_fixture:
        return False, "Explicitly marked as fixture or manual text"
    if self.retrieval_provider in ("manual", "fixture", "synthetic", "local_file"):
        return False, f"Non-external retrieval_provider '{self.retrieval_provider}'"
    if not self.fetched_at:
        return False, "Missing fetched_at timestamp"
    if self.http_status is None or not (200 <= self.http_status < 300):
        return False, f"Invalid or non-successful HTTP status: {self.http_status}"
    # Valida protocolo HTTP/HTTPS
    # Valida existência de snapshot no disco
    # Recalcula SHA256 dos bytes do arquivo no disco e compara com raw_sha256
    ...
```

### Suíte de Testes Anti-Laundering ([`tests/test_provenance_anti_laundering.py`](file:///d:/Workspace/Projetos/VideoEditor/tests/test_provenance_anti_laundering.py))
- **Test A** (`test_anti_laundering_a_manual_text_plus_official_url_is_never_real`): Texto manual em Python com URL oficial nunca recebe `REAL` -> **PASSED**
- **Test B** (`test_anti_laundering_b_manual_text_plus_valid_sha256_is_never_real`): Texto manual com hash SHA256 válido nunca recebe `REAL` -> **PASSED**
- **Test C** (`test_anti_laundering_c_existing_chunks_concatenated_never_raw_source_snapshot`): Chunks concatenados salvos em disco nunca são `RAW_SOURCE_SNAPSHOT` -> **PASSED**
- **Test D** (`test_anti_laundering_d_publisher_without_fetch_record_is_never_real`): `ResearchSource` com editor oficial sem registro de fetch vira `SOURCE_DECLARED_ONLY` -> **PASSED**
- **Test E** (`test_anti_laundering_e_real_source_snapshot_bytes_modified_invalidates_provenance`): Snapshot em disco adulterado invalida proveniência imediatamente -> **PASSED**
- **Test F** (`test_anti_laundering_f_fetch_real_snapshot_parser_chain_is_real`): Cadeia completa (fetch -> snapshot -> parser -> chunks) é verificada como `REAL` -> **PASSED**
- **Test G** (`test_anti_laundering_g_runner_real_never_imports_tests`): Runner real inspecionado por AST: proíbe qualquer import de `tests.*` -> **PASSED**

---

## 4. AUDITORIA DE ALTERAÇÕES EM `judge.py` E `claim_ledger.py`

Em cumprimento à Seção 6, foi avaliado o diff das alterações feitas na Fase 1C.1:
- [`video_editor/grounding/judge.py`](file:///d:/Workspace/Projetos/VideoEditor/video_editor/grounding/judge.py):
  * **Função modificada**: `save_grounding_results_with_envelope`
  * **Mudança**: Adicionado parâmetro opcional `provenance_mode: Optional[Any] = None` para permitir a propagação de `SYNTHETIC` quando solicitado pelo chamador.
  * **Mudança comportamental?**: NÃO. Nenhuma lógica de adjudicação, heurística ou threshold do `GroundingJudge` foi tocada.
  * **Classificação**: `SAFE_INFRASTRUCTURE_CHANGE`
- [`video_editor/grounding/claim_ledger.py`](file:///d:/Workspace/Projetos/VideoEditor/video_editor/grounding/claim_ledger.py):
  * **Função modificada**: `save_ledger_with_envelope`
  * **Mudança**: Adicionado parâmetro opcional `provenance_mode: Optional[Any] = None`.
  * **Mudança comportamental?**: NÃO. O pipeline de extração de claims permaneceu 100% idêntico.
  * **Classificação**: `SAFE_INFRASTRUCTURE_CHANGE`

---

## 5. BANCO MASTER — RETRIEVAL REAL DO ZERO & CASO 0,60%

No job `2026-09-26_21-22-22_2026-10-01_000634`:
- As 19 claims canônicas foram processadas pelo pipeline real.
- Consultas de busca automáticas foram submetidas ao provedor [`HttpResearchProvider`](file:///d:/Workspace/Projetos/VideoEditor/video_editor/grounding/research_provider.py#L140).
- Um documento externo autêntico foi baixado e armazenado:
  * **Título**: `Banco Master`
  * **URL Solicitada / Final**: `https://pt.wikipedia.org/wiki/Banco_Master`
  * **HTTP Status**: `200 OK`
  * **Tamanho**: `209.685 bytes`
  * **Raw SHA256**: `098c8d82198de4e39e8e05f91c43109770d553841f24ac6aa6b6fda91e51e8cf`
  * **Snapshot em Disco**: `jobs/2026-09-26_21-22-22_2026-10-01_000634/research/documents/098c8d82198de4e39e8e05f91c43109770d553841f24ac6aa6b6fda91e51e8cf.html`
  * **Chunks Gerados**: 74 chunks (com parser `BeautifulSoup4/html.parser` e `parsed_text_sha256`)
  * **Proveniência**: Validada como `REAL` por verificação de bytes em disco.

### Auditoria Específica do Caso 0,60% (Seção 13)
- **Transcrição**: `"E ele tinha os 0,60% dos ativos do sistema financeiro nacional"`
- **Claim**: `claim_001` (`STATISTICAL`, polaridade `AFFIRMATIVE`, quantidade `0,60%`)
- **Query Gerada**: `"Banco Master 0,60% ativos sistema financeiro nacional"`
- **Busca**: Executada com rank 1 apontando para o artigo oficial do Banco Master.
- **Resultado da Adjudicação**: O documento real obtido discute o histórico do banco, fundadores e atuação, mas **não contém o dado estatístico específico de 0,60% dos ativos do SFN**.
- **Veredito Grounding**: **`NOT_ENOUGH_EVIDENCE`**
- **Impacto no RiskEngine**: A flag `FACT_CHECK` do baseline foi **mantida integralmente**. Não houve relaxamento indevido ou forçado de risco.
- **Conclusão**: O sistema operou de forma conservadora e fidedigna à ausência de respaldo documental, recusando-se a forçar confirmação sem dados reais.

---

## 6. AUDITORIA DOS DEMAIS 4 VÍDEOS REAIS

Em observância à Seção 9 e Seção 12 ("Não confundir Real Video com Real Evidence"):
1. **Produtividade do Trabalho no Brasil** (`2026-09-26_21-53-36_2026-09-30_235949`):
   - Media: `REAL` (áudio/vídeo legítimo)
   - Claims: 14 claims (`DETERMINISTIC_EXTRACTIVE`)
   - Pesquisa Externa: Não realizada (`NO_EXTERNAL_RESEARCH`)
   - Grounding: 14 claims `NOT_ENOUGH_EVIDENCE`
2. **Bets e Apostas Online** (`2026-09-26_22-44-37_2026-09-30_235230`):
   - Media: `REAL`
   - Claims: 5 claims (`DETERMINISTIC_EXTRACTIVE`)
   - Pesquisa Externa: `NO_EXTERNAL_RESEARCH`
   - Grounding: 5 claims `NOT_ENOUGH_EVIDENCE`
3. **Ficar Rico Devagar** (`2026-09-26_22-22-22_2026-09-30_235518`):
   - Media: `REAL`
   - Claims: 15 claims (`DETERMINISTIC_EXTRACTIVE`)
   - Pesquisa Externa: `NO_EXTERNAL_RESEARCH`
   - Grounding: 15 claims `NOT_ENOUGH_EVIDENCE`
4. **Igreja e Sociedade** (`2026-09-26_23-02-28_2026-09-30_222427`):
   - Media: `REAL`
   - Claims: 2 claims (`DETERMINISTIC_EXTRACTIVE`)
   - Pesquisa Externa: `NO_EXTERNAL_RESEARCH`
   - Grounding: 2 claims `NOT_ENOUGH_EVIDENCE`

Em todos esses jobs, nenhuma evidência falsa foi inventada. A proveniência foi reportada com clareza em [`RESEARCH_PROVENANCE_AUDIT.json`](file:///d:/Workspace/Projetos/VideoEditor/RESEARCH_PROVENANCE_AUDIT.json).

---

## 7. INVALIDAÇÃO DOS DELTAS DA FASE 1C.1

Em cumprimento à Seção 15:
- Todos os 64 deltas reportados anteriormente na Fase 1C.1 foram preservados em [`RISK_1C2_REAL_DELTAS.json`](file:///d:/Workspace/Projetos/VideoEditor/RISK_1C2_REAL_DELTAS.json) na seção `phase_1c1_run_invalidated`, marcados com:
  * `phase_origin: "phase_1c1_run"`
  * `evidence_provenance_verified: false`
  * `reason: "Invalidated: derived from self-authored Python fixtures and MockFactualProvider."`

---

## 8. RESULTADOS EMPÍRICOS DA FASE 1C.2 (TRUE SHADOW)

Os resultados do rerun executado sem mocks e sem fixtures manuais estão consolidados em [`RISK_1C2_REAL_SUMMARY.json`](file:///d:/Workspace/Projetos/VideoEditor/RISK_1C2_REAL_SUMMARY.json):

| Job | Tipo | Segmentos Decisão | Claims | Pesquisa Externa | Veredito Grounding | Deltas |
|---|---|---|---|---|---|---|
| **Amostra Forense Master** | FIXTURE | 5 | 1 | SYNTHETIC | 1 NOT_ENOUGH_EVIDENCE | 1 (Integração) |
| **Banco Master (Vídeo Completo)** | REAL | 179 | 19 | REAL (Wikipédia 209 KB) | 19 NOT_ENOUGH_EVIDENCE | 18 |
| **Produtividade** | REAL | 220 | 14 | NO_EXTERNAL_RESEARCH | 14 NOT_ENOUGH_EVIDENCE | 21 |
| **Bets Online** | REAL | 63 | 5 | NO_EXTERNAL_RESEARCH | 5 NOT_ENOUGH_EVIDENCE | 6 |
| **Ficar Rico Devagar** | REAL | 148 | 15 | NO_EXTERNAL_RESEARCH | 15 NOT_ENOUGH_EVIDENCE | 17 |
| **Igreja e Sociedade** | REAL | 37 | 2 | NO_EXTERNAL_RESEARCH | 2 NOT_ENOUGH_EVIDENCE | 2 |
| **TOTAL CONSOLIDADO REAL** | **REAL** | **647** | **55** | — | **55 NOT_ENOUGH_EVIDENCE** | **64** |

### Distribuição dos 64 Deltas Reais
- `LIKELY_IMPROVEMENT`: 7 (refinamento de ambiguidade de contexto de risco factual)
- `AMBIGUOUS`: 57 (segmentos vinculados formalmente a claims documentadas que aguardam comprovação externa com preservação conservadora do status de checagem)
- `LIKELY_REGRESSION`: 0

---

## 9. VERIFICAÇÃO DOS ACCEPTANCE GATES (SEÇÃO 17)

- [x] **Zero self-authored document é REAL**: documentos manuais foram quarentenados; validador criptográfico rejeita fixtures manuais.
- [x] **Zero tests.* mock no real runner**: `scripts/run_risk_1c_real_shadow.py` usa `get_llm_provider()` e passa na asserção AST.
- [x] **Todo REAL snapshot deriva de fetch externo**: comprovado pelo log de requisições HTTP e registro de `raw_sha256`.
- [x] **Raw bytes hash é verificável**: `is_real_external_source()` recalcula o hash do arquivo no disco em tempo de execução.
- [x] **Parsed text deriva do raw snapshot**: `BeautifulSoup4` gera chunks com offsets e `parsed_text_sha256`.
- [x] **Evidence chunks derivam do parsed text**: offsets preservados e chunks rastreáveis.
- [x] **Caso 0,60% possui cadeia real ou permanece não confirmado**: permaneceu honestamente `NOT_ENOUGH_EVIDENCE` mantendo `FACT_CHECK`.
- [x] **Alterações em ClaimLedger/Judge auditadas**: classificadas formalmente como `SAFE_INFRASTRUCTURE_CHANGE`.
- [x] **Provenance REAL não pode ser criada cosmeticamente por metadata**: validador exige arquivo em disco com hash correspondente.
- [x] **`python -m pytest tests/` passa sem excludes**: 195 testes aprovados em 106s.

---

## 10. PARADA CONTRATUAL OBRIGATÓRIA (SEÇÃO 18)

- **NÃO** conectado ao TitleEngine V2.
- **NÃO** promovido Risk grounded para produção (mantido estritamente em SHADOW mode).
- **NÃO** retomado blind review.
- **PARADA EFETUADA**.
