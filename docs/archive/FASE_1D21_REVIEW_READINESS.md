# Relatório de Prontidão da Revisão — Fase 1D.2.1

## 1. Semântica do Ciclo de Vida de Artefatos (Artifact Lifecycle Semantics)

O ciclo de vida de um artefato gerado no pipeline é estritamente desacoplado do seu modo de geração/proveniência (`provenance_mode`). A dimensão de ciclo de vida (`ArtifactStatus`) expressa exclusivamente o estado operacional, integridade e frescor dos bytes:

- `CURRENT`: O artefato existe em disco, seu hash SHA256 bate perfeitamente com o envelope no registro, possui estrutura válida conforme seu schema e todas as suas dependências upstream estão presentes e avaliadas como `CURRENT`.
- `STALE`: O artefato é válido internamente, mas uma ou mais dependências de entrada (ex: transcript, claims, video context) foram modificadas após sua geração (hash mismatch upstream).
- `INVALID`: O arquivo está corrompido, não conforma com o schema esperado ou possui envelope com checksum inconsistente.
- `MISSING`: O arquivo registrado não foi encontrado no sistema de arquivos.

---

## 2. Semântica de Proveniência (Provenance Semantics)

A proveniência (`ProvenanceMode` e `GenerationMode`) declara como e por quem o artefato foi produzido. Um artefato pode ser operacionalmente `CURRENT` sem ter sido gerado por um modelo de linguagem:

- `LLM`: Gerado dinamicamente por provider LLM ativo e verificado via inferência canônica.
- `DETERMINISTIC_FALLBACK`: Gerado deterministicamente por algoritmo de fallback estruturado (ex: heurísticas, extração léxica, reservoir sampling) na ausência de provider LLM ou em modo offline. Possui `GenerationRecord` canônico com hash exato do transcript de entrada, engine e versão registrados, e ausência comprovada de edição manual. É proveniência **conhecida, legítima e auditável** (não é `LLM_VERIFIED`, mas **não é** `UNKNOWN`).
- `MANUAL_FIXTURE`: Texto ou payload sintético escrito manualmente por humanos ou agentes. Permitido estritamente em testes unitários controlados; expressamente proibido em qualquer rodada de revisão real ou produção.
- `SYNTHETIC`: Dados gerados sinteticamente para benchmarks ou testes de estresse.
- `UNKNOWN`: Provedor sem rastreabilidade, ausência de `GenerationRecord`, hash de entrada inverificável ou cadeia de custódia violada.

---

## 3. Estado Atual dos Jobs (Current Jobs Status & Mode)

Todos os 6 jobs da rodada canônica limpa foram auditados sob a nova semântica desacoplada:

| Job ID | Upstream `video_context` | Lifecycle Status | Provenance Mode | Context Quality | `titles_v2_shadow` Status | Title Gen Mode |
|---|---|---|---|---|---|---|
| `vorcaro_test_sample_2026-09-30_211927` | `5344a2019773...` | **CURRENT** | `DETERMINISTIC_FALLBACK` | `FALLBACK` | **CURRENT** | `HEURISTIC_RESERVOIR_FALLBACK` |
| `2026-09-26_21-22-22_2026-10-01_000634` | `eb714badd224...` | **CURRENT** | `DETERMINISTIC_FALLBACK` | `FALLBACK` | **CURRENT** | `HEURISTIC_RESERVOIR_FALLBACK` |
| `2026-09-26_21-53-36_2026-09-30_235949` | `68bd967072bc...` | **CURRENT** | `DETERMINISTIC_FALLBACK` | `FALLBACK` | **CURRENT** | `HEURISTIC_RESERVOIR_FALLBACK` |
| `2026-09-26_22-22-22_2026-09-30_235518` | `2fabeed40877...` | **CURRENT** | `DETERMINISTIC_FALLBACK` | `FALLBACK` | **CURRENT** | `HEURISTIC_RESERVOIR_FALLBACK` |
| `2026-09-26_22-44-37_2026-09-30_235230` | `bc4a2114c0ec...` | **CURRENT** | `DETERMINISTIC_FALLBACK` | `FALLBACK` | **CURRENT** | `HEURISTIC_RESERVOIR_FALLBACK` |
| `2026-09-26_23-02-28_2026-09-30_222427` | `4a21b739b985...` | **CURRENT** | `DETERMINISTIC_FALLBACK` | `FALLBACK` | **CURRENT** | `HEURISTIC_RESERVOIR_FALLBACK` |

Nenhum byte ou hash de contexto ou título foi regerado. A integridade canônica dos artefatos da Fase 1D.2 é 100% preservada.

---

## 4. Cohort de Revisão (Review Cohort)

A rodada ativa está explicitamente catalogada e vinculada à sua coorte de origem:
- `review_round_id`: `round_2_clean_shadow_fase_1d2`
- `review_cohort`: `DETERMINISTIC_CONTEXT`

Esta categorização impede falsa equivalência com títulos derivados de contexto LLM:
- A avaliação humana avalia candidatos gerados sobre contexto determinístico/fallback.
- Não é rotulada como `LLM_TITLE_QUALITY_REVIEW`.
- Métricas e labels serão segregados para garantir que testes com LLM ativa sejam comparados em sua própria coorte futura (`LLM_CONTEXT`).

---

## 5. Rodada Válida Aceita? (Valid Round Accepted?)

**SIM. O resultado da validação é ACCEPT (`REVIEW_VALIDATION_OK`).**

Execução empírica comprovada via `scripts/prove_phase_1d21_readiness.py`:
- `validate_title_review_round(...)` executado sobre todos os 6 jobs da rodada atual retornou `is_valid=True`, `reason="ACCEPT"`.
- TestClient HTTP sobre `POST /api/title_review/vote` com candidato legítimo da rodada retornou **`HTTP 200 OK`**:
  ```json
  {
    "status": "success",
    "job_id": "vorcaro_test_sample_2026-09-30_211927",
    "review_round_id": "round_2_clean_shadow_fase_1d2",
    "candidate_id": "cand_0001",
    "vote": "APPROVED"
  }
  ```

---

## 6. Rodadas Inválidas / Upstream Adulterado Rejeitados? (Stale Round Rejected?)

**SIM. Todos os vetores de falha, adulteração e incoerência são rejeitados:**

1. **Round ID Mismatch**:
   - Voto submetido com `review_round_id = "round_invalid_tampered_id"`
   - Resultado: **`HTTP 409 Conflict`** (`ROUND_MISMATCH_ERROR`).
2. **Candidate Job Mismatch**:
   - Voto associando candidato de um job a outro job da rodada.
   - Resultado: **`HTTP 409 Conflict`** (`CANDIDATE_JOB_MISMATCH`).
3. **Upstream Hash Tamper**:
   - Hash do `video_context` alterado no manifesto em relação ao disco.
   - Resultado: **`REJECT`** (`UPSTREAM_HASH_MISMATCH`).
4. **Upstream Desatualizado ou Ausente**:
   - Artefato upstream com status `STALE`, `INVALID` ou `MISSING`.
   - Resultado: **`HTTP 409 Conflict`** (`STALE_UPSTREAM_ERROR`).
5. **Proveniência Indesejada / MANUAL_FIXTURE**:
   - Artefato marcado como `MANUAL_FIXTURE` ou `SYNTHETIC` em rodada real.
   - Resultado: **`HTTP 409 Conflict`** (`MANUAL_FIXTURE_PROHIBITED`).

---

## 7. Testes Automatizados (Tests)

### A. Testes Dedicados da Fase 1D.2.1 (`tests/test_title_review_readiness.py`)

Todos os 7 testes obrigatórios foram implementados e passaram com 100% de sucesso:
- **Test A**: `test_a_current_deterministic_fallback_accepted_in_deterministic_cohort` -> **PASSED** (ACCEPT).
- **Test B**: `test_b_current_with_unknown_provenance_rejected` -> **PASSED** (REJECT).
- **Test C**: `test_c_stale_upstream_with_known_provenance_rejected` -> **PASSED** (REJECT).
- **Test D**: `test_d_manual_fixture_rejected_in_real_review` -> **PASSED** (REJECT).
- **Test E**: `test_e_round_hash_mismatch_rejected` -> **PASSED** (REJECT).
- **Test F**: `test_f_llm_verified_valid_accepted` -> **PASSED** (ACCEPT).
- **Test G**: `test_g_deterministic_fallback_cannot_masquerade_as_llm_verified` -> **PASSED** (REJECT).

### B. Suíte Completa de Regressão

Execução de `python -m pytest tests/` sem exclusões:
- **234 testes executados e aprovados** (`234 passed, 1 warning`).
- Zero falhas, zero quebras em fases anteriores (Fase 1A, 1B, 1C, 1D).
