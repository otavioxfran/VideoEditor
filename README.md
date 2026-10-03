# VideoEditor (MVP Local)

Assistente local de pré-edição e auditoria preventiva de vídeos para Windows.

O objetivo **não** é ser um editor de vídeo completo (NLE), mas sim:
1. Receber um vídeo longo de *talking head*.
2. Gerar automaticamente um primeiro corte (*rough cut*), eliminando o refugo mecânico com conservadorismo.
3. Produzir um relatório interativo de auditoria (`review.html`) e log estruturado (`decisions.json`) sinalizando trechos que exigem revisão humana antes da publicação no YouTube.

---

## ⚡ Princípio Fundamental

- **Automatizar decisões mecânicas** (reinícios verbais, falsos começos abandonados, retakes imediatos, silêncios mecânicos vazios).
- **Sinalizar decisões editoriais, jurídicas e de políticas**.
- **NUNCA remover automaticamente conteúdo apenas porque ele parece arriscado!** Casos com risco recebem flags para decisão humana.

---

## 🚀 Como Executar

### 1. Requisitos
- Windows 10/11
- Python 3.11+
- FFmpeg instalado no PATH
- GPU NVIDIA recomendada (com fallback automático para CPU)

### 2. Processamento de Vídeo e Abertura do Painel de Revisão
```powershell
python cli.py process input.mp4
```
Este comando executa a extração de áudio, transcrição com timestamps palavra por palavra (`faster-whisper`), análise mecânica e de riscos, gera `decisions.json` e abre automaticamente a interface local no navegador em `http://127.0.0.1:8765`.

### 3. Opções da Linha de Comando
```powershell
# Renderizar rough cut diretamente (sem abrir navegador)
python cli.py process input.mp4 --render-now --no-browser

# Escolher modelo do Whisper (tiny, base, small, medium, large-v3)
python cli.py process input.mp4 --model medium

# Abrir servidor de revisão para um decisions.json já existente
python cli.py serve input.mp4 --decisions decisions.json
```

---

## 📁 Arquivos Gerados na Saída

| Arquivo | Descrição |
| :--- | :--- |
| `output_roughcut.mp4` | Primeiro corte montado pelo FFmpeg com micro-fades de áudio anti-clique. |
| `transcript.srt` | Legendas no formato padrão SRT sincronizadas com a nova timeline cortada. |
| `transcript_original.srt` | Legenda da gravação bruta original. |
| `decisions.json` | Contrato de dados com todos os segmentos, timestamps, justificativas e flags. |
| `review.html` | Interface interativa com player HTML5, toggles de KEEP/CUT e botão de render. |

---

## 🛡️ Categorias de Análise

- `KEEP`: Conteúdo mantido.
- `CUT_AUTO`: Cortes mecânicos seguros (falsos começos, marcadores "não pera", retakes imediatos).
- `POSSIBLE_RETAKE`: Regravação com formulação diferente (mantido para validação humana).
- `ACCIDENTAL_SILENCE`: Silêncio morto superior a 1.5s sem função dramática.
- `CREATIVE_PAUSE`: Pausas reflexivas/cômicas protegidas de corte.
- `YT_POLICY_REVIEW`: Ameaças, assédio, termos de violência ou automutilação.
- `MONETIZATION_REVIEW`: Palavrões (alerta crítico nos primeiros 30s) e temas sensíveis para anunciantes.
- `COPYRIGHT_REVIEW`: Menção a músicas de terceiros, clipes ou citações longas ("revisar copyright").
- `LEGAL_REVIEW`: Acusações diretas de crimes/fraudes sem fontes (gera `optional_safer_wording`).
- `PRIVACY_REVIEW`: Exposição de CPF, telefone celular, e-mail privado ou endereço residencial.
- `FACT_CHECK`: Estatísticas, datas e números específicos que demandam checagem prévia.
- `SHORT_CANDIDATE`: Ganchos de alta retenção para reaproveitamento em formato vertical.

---

## ⚙️ Customização de Regras

Todas as listas de palavras e padrões estão na pasta `config/rules/` em formato JSON e podem ser editadas diretamente sem alterar o código-fonte:
- `verbal_resets.json`: Expressões de reinício ("não pera", "vou de novo", "corta isso").
- `privacy_patterns.json`: Expressões regulares para CPF, telefone, e-mail e endereços.
- `legal_keywords.json`: Verbos acusatórios e termos atenuadores de fonte/processo.
- `yt_policy.json`: Políticas do YouTube, regras dos 30s de monetização e copyright.
- `creative_pauses.json`: Marcadores sintáticos e temporais que protegem silêncios criativos.

---

## 🧪 Testes Automatizados

Para rodar a suíte completa de testes:
```powershell
python -m pytest tests/
```
