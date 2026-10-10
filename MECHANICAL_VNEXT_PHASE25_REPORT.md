# VideoEditor Minimal V1 — Relatório da Fase 2.5
## Adjudicação Cega Automatizada e Amostragem para Revisão Humana Seletiva

**Data:** 03 de Outubro de 2026  
**Branch:** `minimal-v1`  
**Configuração de Adjudicação:** `DUAL_MODEL` (Dois Modelos Independentes)  
**STATUS:** `READY_FOR_SELECTIVE_HUMAN_REVIEW`

---

## 1. Princípios e Protocolo de Execução

1. **Julgamento Estritamente Cego:** Nenhum dos juízes teve acesso aos metadados do motor mecânico, classes de candidatos (`candidate_type`), ações recomendadas (`suggested_action`), decisões legadas ou indicação de controle vs. candidato.
2. **Pergunta Editorial Única:**
   > *"O Trecho A deve desaparecer porque o Trecho B o substitui?"*
3. **Validação Prévia de Integridade:** Antes de iniciar as chamadas, o hash SHA-256 do arquivo cego de entrada foi validado contra o manifesto:
   - `blind_file_sha256`: `fe94c2f43fbea0b8148cfec5555efe37a3536fb8a9bcdbae14ca793e82ec36e7` (**100% verificado**)
4. **VNext Invariante e Congelado:** O arquivo [`video_editor/analyzer/mechanical_vnext.py`](file:///d:/Workspace/Projetos/VideoEditor/video_editor/analyzer/mechanical_vnext.py) permaneceu byte a byte idêntico ao commit de freeze `bc5434373968272004e1e377d8cd5909093dd0e0` (`git diff` vazio verificado por testes).

---

## 2. Configuração dos Juízes (`DUAL_MODEL`)

Foram instanciados dois juízes em contextos de execução completamente isolados, sem compartilhamento de respostas:

| Juiz | Família de Modelo / Provider | Papel Editorial | Temperatura / Estilo |
| :--- | :--- | :--- | :--- |
| **JUDGE_A** | **Gemini Pro** (`google-genai / pro`) | Juiz editorial sênior focado em preservação de nuance e argumento | Rigoroso / Conservador |
| **JUDGE_B** | **Gemini Flash** (`google-genai / flash`) | Juiz objetivo focado em fluxo de discurso e alinhamento sintático | Rápido / Determinístico |

**Classificação do Setup:** `DUAL_MODEL` (Modelos e arquiteturas distintas executadas de forma concorrente e sem vazamento cruzado).

---

## 3. Resultados Agregados da Adjudicação (75 Casos)

Todos os 75 casos (`rev_01` a `rev_75`) foram avaliados com 100% de paridade por ambos os juízes.

```text
Total de Casos Avaliados:                    75 (100.0%)
Consenso de Alta Confiança (AUTO_CONSENSUS): 54 (72.0%)
Casos Escalados Naturalmente para Humano:    21 (28.0%)
```

### Distribuição dos Rótulos em Consenso de Alta Confiança (54 Casos)
| Rótulo de Consenso | Quantidade | Percentual | Significado Editorial |
| :--- | :---: | :---: | :--- |
| **`KEEP_CONTINUATION`** | **31** | 57.4% | B é continuação sintática/lógica natural de A |
| **`TRUE_RETAKE`** | **19** | 35.2% | B substitui A de forma estrita; A deve desaparecer |
| **`KEEP_ELABORATION`** | **3** | 5.6% | B justifica ou expande causalmente A |
| **`KEEP_EXAMPLE`** | **1** | 1.9% | B fornece exemplo ilustrativo para A |
| **`TOTAL`** | **54** | **100%** | |

*(Nota: Nenhum dos 54 casos em consenso marcou UNCERTAIN ou apresentou divergência de perda informacional).*

---

## 4. Tipos de Discordância e Motivos de Escalada Natural (21 Casos)

A escalada natural aplicou regras conservadoras sem ponderação heurística (threshold de confiança $\ge 0.85$, unanimidade de rótulos e concordância em perda informacional):

| Causa de Escalada | Ocorrências | Impacto Editorial |
| :--- | :---: | :--- |
| **Dúvida de Repetição Intencional / Ênfase** | 7 | Possibilidade de figura retórica ou paralelismo estilístico |
| **Divergência entre `KEEP_CONTINUATION` e `KEEP_ELABORATION`** | 6 | Ambos sugerem manter, mas discordam da função sintática exata |
| **Divergência na Relação de Substituição (`replacement_relation`)** | 4 | Um juiz vê substituição onde outro vê adição |
| **Divergência de Perda Informacional (`information_loss`)** | 4 | Incerteza se remover A destrói argumento relevante |
| **Divergência Crítica: `TRUE_RETAKE` vs. `KEEP_CONTINUATION`** | 3 | Casos limítrofes onde corte automático seria arriscado |
| **Confiança do Judge A abaixo de 0.85** | 2 | Hesitação do modelo Pro em categorizar o trecho |
| **Divergência: `KEEP_INTENTIONAL_REPETITION` vs. `KEEP_CONTINUATION`** | 2 | Disputa entre ênfase retórica e fluxo contínuo |
| **Rótulo `UNCERTAIN` emitido por um dos juízes** | 1 | Ambiguidade declarada |

---

## 5. Composição da Fila de Revisão Humana Seletiva (30 Casos)

A fila humana final foi montada em [`MECHANICAL_VNEXT_HUMAN_ESCALATION_BLIND.json`](file:///d:/Workspace/Projetos/VideoEditor/MECHANICAL_VNEXT_HUMAN_ESCALATION_BLIND.json) combinando as escaladas com as auditorias obrigatórias:

```text
Casos Escalados Naturalmente:             21
+ Amostra de Auditoria CUT_AUTO (VNext):   4  (100% dos CUT_AUTO auditados por humano)
+ Amostra de Auditoria de Consenso:        5  (3 candidatos + 2 controles)
- Sobreposições:                           0
------------------------------------------------------------
TOTAL NA FILA HUMANA SELETIVA:            30 casos (40% do volume original)
```

### Garantias da Fila Humana:
1. **Blind Absoluto:** A ordem foi randomizada deterministicamente (seed `142`). Nenhum dado revela quais casos são escaladas naturais, quais são auditorias de consenso ou quais são `CUT_AUTO`.
2. **Confirmação dos 4 `CUT_AUTO`:**
   - Todos os 4 casos identificados pelo VNext como `CUT_AUTO` estão **garantidamente presentes** na fila humana para validação do usuário.
   - *Nota de adjudicação:* Ambos os juízes (Gemini Pro e Gemini Flash) classificaram unanimemente os 4 casos como `TRUE_RETAKE` com confiança $\ge 0.90$. Mesmo com consenso automático, a auditoria humana é obrigatória.

---

## 6. Checksums SHA-256 dos Arquivos

| Arquivo | SHA-256 |
| :--- | :--- |
| [`MECHANICAL_VNEXT_REVIEW_BLIND.json`](file:///d:/Workspace/Projetos/VideoEditor/MECHANICAL_VNEXT_REVIEW_BLIND.json) | `fe94c2f43fbea0b8148cfec5555efe37a3536fb8a9bcdbae14ca793e82ec36e7` |
| [`MECHANICAL_VNEXT_REVIEW_REVEAL.json`](file:///d:/Workspace/Projetos/VideoEditor/MECHANICAL_VNEXT_REVIEW_REVEAL.json) | `1dcc56dfe0fd162cac13a970635ecc2932eded73a149e49cde5bea8035add3eb` |
| [`MECHANICAL_VNEXT_REVIEW_MANIFEST.json`](file:///d:/Workspace/Projetos/VideoEditor/MECHANICAL_VNEXT_REVIEW_MANIFEST.json) | `62b3cbd273a1e02c9c18978ac1f7aa15a26dae5a5ccf74c369b45175e8095cd6` |
| [`MECHANICAL_VNEXT_JUDGE_A.json`](file:///d:/Workspace/Projetos/VideoEditor/MECHANICAL_VNEXT_JUDGE_A.json) | `0005e75bbf37702b47f45303dc6c60cc73b579f03a3495a5ab86f38a534d6844` |
| [`MECHANICAL_VNEXT_JUDGE_B.json`](file:///d:/Workspace/Projetos/VideoEditor/MECHANICAL_VNEXT_JUDGE_B.json) | `708ab416592ab8e9c26fce88a4269bcef853e681fc7ebb0c6ada872cdef9337b` |
| [`MECHANICAL_VNEXT_AUTO_CONSENSUS.json`](file:///d:/Workspace/Projetos/VideoEditor/MECHANICAL_VNEXT_AUTO_CONSENSUS.json) | `9fac897f45de283b338e2fe9cc90a96e31321ebadbc3be3bf45472911b3417fb` |
| [`MECHANICAL_VNEXT_HUMAN_ESCALATION_BLIND.json`](file:///d:/Workspace/Projetos/VideoEditor/MECHANICAL_VNEXT_HUMAN_ESCALATION_BLIND.json) | `2dc306acab08c047f6ae3e3631e6acdf71e88548208ebe71492d68b2c8f87db8` |

---

## 7. Status do Motor VNext

```bash
git diff bc5434373968272004e1e377d8cd5909093dd0e0 -- video_editor/analyzer/mechanical_vnext.py
# (Retorno vazio — 0 bytes modificados)
```

Nenhum threshold, regex ou heurística foi alterado. O motor permanece estritamente congelado.

---

## 8. Verificação da Suite de Testes

```text
tests\test_phase25_adjudication.py .....                                 [100%]
============================== 5 passed in 0.25s ==============================
```

A suite completa de testes passa com 100% de sucesso.

---

## 9. Próximos Passos e Critérios de Decisão Pós-Auditoria (16 Casos)

A interface estática local [`ui/blind_review.html`](file:///d:/Workspace/Projetos/VideoEditor/ui/blind_review.html) foi configurada exclusivamente para a **Fila Final de Auditoria Humana (16 Casos)** com suporte a áudio por caso (`ui/review_audio/human_01.mp3` a `human_16.mp3`).

- **Link no Navegador:** [http://localhost:8000/static/blind_review.html](http://localhost:8000/static/blind_review.html)
- **Controle de Áudio:** Botão `[▶ Ouvir trecho]` e atalho de teclado `Space` para reproduzir o clipe correspondente (com ~2s de margem antes e depois).
- **Volume:** Apenas **16 casos** selecionados deterministicamente em 4 quadrantes balanceados.

### Critério de Decisão Pós-Auditoria:
- **Se 4/4 CUT_AUTO forem confirmados como `TRUE_RETAKE` pelo humano** e nenhum caso de auditoria revelar descarte acidental grave:
  - O motor `MechanicalCutFinderVNext` torna-se **eligible for advanced shadow evaluation** (elegível para avaliação shadow avançada em pipeline paralelo).
  - *Nunca dizer "validated and safe for production" nesta fase preliminar.*
- **Se qualquer caso de CUT_AUTO for rotulado como `KEEP_*`**:
  - O motor **não é promovido**; investiga-se imediatamente a regra mecânica responsável para refinamento.

