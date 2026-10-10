"""
scripts/generate_blind_review_ui.py
===================================
Generates a standalone, zero-dependency static HTML interface (ui/blind_review.html)
strictly dedicated to the 16 final human audit cases (MECHANICAL_VNEXT_FINAL_HUMAN_AUDIT_BLIND.json).
Simplified to exactly 3 human decision buttons:
[1] SIM — A pode sumir (DELETE_A)
[2] NÃO — A precisa ficar (KEEP_A)
[3] INCERTO (UNCERTAIN)
Includes audio playback [▶ Ouvir trecho] and Space key shortcut.
"""

import json
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
FINAL_BLIND_PATH = PROJECT_ROOT / "MECHANICAL_VNEXT_FINAL_HUMAN_AUDIT_BLIND.json"
OUTPUT_HTML = PROJECT_ROOT / "ui" / "blind_review.html"


def generate_html():
    with open(FINAL_BLIND_PATH, "r", encoding="utf-8") as f:
        audit_data = json.load(f)

    audit_json_str = json.dumps(audit_data, ensure_ascii=False)

    html_content = f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Revisão Final — Casos de Fala</title>
  <style>
    :root {{
      --bg: #0f1117;
      --card-bg: #1a1d27;
      --border: #2e3346;
      --text: #e2e8f0;
      --text-muted: #94a3b8;
      --accent: #3b82f6;
      --delete-color: #ef4444;
      --keep-color: #10b981;
      --uncertain-color: #64748b;
    }}
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.5;
      padding: 24px;
    }}
    .header {{
      max-width: 900px;
      margin: 0 auto 20px;
      display: flex;
      justify-content: space-between;
      align-items: center;
      border-bottom: 1px solid var(--border);
      padding-bottom: 16px;
    }}
    .header h1 {{ font-size: 1.25rem; font-weight: 700; color: #fff; }}
    .header .stats {{ font-size: 0.9rem; color: var(--text-muted); }}
    .container {{
      max-width: 900px;
      margin: 0 auto;
    }}
    .card {{
      background: var(--card-bg);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 24px;
      margin-bottom: 20px;
      box-shadow: 0 4px 12px rgba(0,0,0,0.3);
    }}
    .meta-bar {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      margin-bottom: 16px;
      font-size: 0.85rem;
      color: var(--text-muted);
    }}
    .meta-left {{
      display: flex;
      gap: 8px;
      align-items: center;
    }}
    .meta-right {{
      display: flex;
      gap: 8px;
      align-items: center;
    }}
    .badge {{
      background: #232736;
      padding: 4px 10px;
      border-radius: 6px;
      border: 1px solid var(--border);
      font-weight: 600;
    }}
    .badge-primary {{
      background: rgba(59, 130, 246, 0.2);
      border-color: #3b82f6;
      color: #93c5fd;
    }}
    .btn-audio {{
      background: #2563eb;
      color: #ffffff;
      border: 1px solid #3b82f6;
      padding: 6px 14px;
      border-radius: 6px;
      font-size: 0.85rem;
      font-weight: 700;
      cursor: pointer;
      display: inline-flex;
      align-items: center;
      gap: 6px;
      transition: all 0.15s ease;
    }}
    .btn-audio:hover {{
      background: #1d4ed8;
      box-shadow: 0 0 10px rgba(59, 130, 246, 0.4);
    }}
    .btn-audio.playing {{
      background: #10b981;
      border-color: #34d399;
    }}
    .context-block {{
      background: rgba(0,0,0,0.25);
      border-left: 3px solid #4b5563;
      padding: 8px 12px;
      margin-bottom: 14px;
      font-size: 0.9rem;
      color: #94a3b8;
      font-style: italic;
    }}
    .context-label {{
      font-size: 0.75rem;
      text-transform: uppercase;
      font-weight: 700;
      color: #64748b;
      margin-bottom: 4px;
    }}
    .text-box {{
      border-radius: 8px;
      padding: 14px;
      margin-bottom: 14px;
    }}
    .box-a {{
      background: rgba(239, 68, 68, 0.1);
      border: 1px solid rgba(239, 68, 68, 0.3);
    }}
    .box-b {{
      background: rgba(16, 185, 129, 0.1);
      border: 1px solid rgba(16, 185, 129, 0.3);
    }}
    .box-header {{
      font-size: 0.75rem;
      font-weight: 700;
      text-transform: uppercase;
      margin-bottom: 6px;
      display: flex;
      justify-content: space-between;
    }}
    .box-a .box-header {{ color: #f87171; }}
    .box-b .box-header {{ color: #34d399; }}
    .box-text {{
      font-size: 1.05rem;
      font-weight: 500;
      color: #f8fafc;
    }}
    .question-box {{
      background: #1e2433;
      border: 1px solid #3b82f6;
      border-radius: 8px;
      padding: 16px 20px;
      margin: 20px 0;
      text-align: center;
    }}
    .question-box h3 {{
      font-size: 1.15rem;
      color: #93c5fd;
      font-weight: 700;
      line-height: 1.4;
    }}
    .question-box p {{
      font-size: 0.85rem;
      color: var(--text-muted);
      margin-top: 6px;
    }}
    .options-grid-3 {{
      display: grid;
      grid-template-columns: repeat(3, 1fr);
      gap: 14px;
      margin-bottom: 20px;
    }}
    @media (max-width: 640px) {{
      .options-grid-3 {{
        grid-template-columns: 1fr;
      }}
    }}
    .opt-btn-3 {{
      background: #232736;
      border: 2px solid var(--border);
      color: var(--text);
      padding: 16px 14px;
      border-radius: 10px;
      cursor: pointer;
      text-align: left;
      font-size: 0.9rem;
      transition: all 0.15s ease;
      display: flex;
      flex-direction: column;
      gap: 6px;
    }}
    .opt-btn-3:hover {{
      transform: translateY(-2px);
    }}
    .opt-key-3 {{
      font-size: 0.75rem;
      background: #374151;
      padding: 2px 8px;
      border-radius: 4px;
      width: fit-content;
      font-family: monospace;
      font-weight: 700;
    }}
    .btn-delete {{
      border-color: rgba(239, 68, 68, 0.4);
    }}
    .btn-delete:hover {{
      border-color: #ef4444;
      background: rgba(239, 68, 68, 0.15);
    }}
    .btn-delete.active {{
      border-color: #ef4444;
      background: rgba(239, 68, 68, 0.3);
      box-shadow: 0 0 12px rgba(239, 68, 68, 0.3);
    }}
    .btn-delete strong {{ color: #fca5a5; }}

    .btn-keep {{
      border-color: rgba(16, 185, 129, 0.4);
    }}
    .btn-keep:hover {{
      border-color: #10b981;
      background: rgba(16, 185, 129, 0.15);
    }}
    .btn-keep.active {{
      border-color: #10b981;
      background: rgba(16, 185, 129, 0.3);
      box-shadow: 0 0 12px rgba(16, 185, 129, 0.3);
    }}
    .btn-keep strong {{ color: #6ee7b7; }}

    .btn-uncertain {{
      border-color: rgba(148, 163, 184, 0.4);
    }}
    .btn-uncertain:hover {{
      border-color: #94a3b8;
      background: rgba(148, 163, 184, 0.15);
    }}
    .btn-uncertain.active {{
      border-color: #94a3b8;
      background: rgba(148, 163, 184, 0.3);
      box-shadow: 0 0 12px rgba(148, 163, 184, 0.3);
    }}
    .btn-uncertain strong {{ color: #cbd5e1; }}

    .opt-desc {{
      font-size: 0.8rem;
      color: var(--text-muted);
      line-height: 1.3;
    }}

    .notes-field {{
      width: 100%;
      background: #131620;
      border: 1px solid var(--border);
      border-radius: 6px;
      color: #e2e8f0;
      padding: 8px 12px;
      font-size: 0.9rem;
      margin-bottom: 20px;
    }}
    .nav-bar {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      margin-top: 10px;
    }}
    .btn {{
      background: #2b3042;
      border: 1px solid var(--border);
      color: #fff;
      padding: 10px 18px;
      border-radius: 6px;
      font-size: 0.9rem;
      font-weight: 600;
      cursor: pointer;
    }}
    .btn:hover {{ background: #373e54; }}
    .btn-primary {{
      background: #2563eb;
      border-color: #3b82f6;
    }}
    .btn-primary:hover {{ background: #1d4ed8; }}
    .progress-bar-container {{
      width: 100%;
      height: 6px;
      background: #232736;
      border-radius: 3px;
      margin-bottom: 20px;
      overflow: hidden;
    }}
    .progress-bar-fill {{
      height: 100%;
      background: #3b82f6;
      width: 0%;
      transition: width 0.2s ease;
    }}
    .case-pills {{
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
      margin-bottom: 20px;
      padding: 8px;
      background: #131620;
      border-radius: 8px;
      border: 1px solid var(--border);
    }}
    .pill {{
      width: 42px;
      height: 32px;
      display: flex;
      align-items: center;
      justify-content: center;
      font-size: 0.8rem;
      border-radius: 6px;
      background: #1e2230;
      color: #94a3b8;
      cursor: pointer;
      font-weight: 600;
    }}
    .pill.current {{
      border: 2px solid #60a5fa;
      font-weight: 700;
      color: #fff;
    }}
    .pill.labeled {{
      background: #1e3a5f;
      color: #93c5fd;
    }}
    .pill.labeled.delete {{
      background: #7f1d1d;
      color: #fca5a5;
    }}
    .pill.labeled.keep {{
      background: #065f46;
      color: #6ee7b7;
    }}
    .pill.labeled.uncertain {{
      background: #374151;
      color: #d1d5db;
    }}
    .actions-footer {{
      display: flex;
      gap: 12px;
      justify-content: flex-end;
      margin-top: 20px;
    }}
  </style>
</head>
<body>
  <div class="header">
    <div>
      <h1>Revisão Final — Casos de Fala</h1>
      <div class="stats">Fila de Auditoria Humana (16 Casos Selecionados)</div>
    </div>
    <div id="progressText" class="badge badge-primary">Progresso: 0 / 16 (0%)</div>
  </div>

  <div class="container">
    <div class="progress-bar-container">
      <div id="progressFill" class="progress-bar-fill"></div>
    </div>

    <div class="case-pills" id="pillsContainer"></div>

    <div class="card">
      <div class="meta-bar">
        <div class="meta-left">
          <span class="badge" id="caseTitle">Caso 1 de 16</span>
          <span class="badge" id="caseId">human_01</span>
          <span class="badge" id="videoBadge">video_1</span>
          <span class="badge" id="timeBadge">00:00 - 00:00</span>
        </div>
        <div class="meta-right">
          <button class="btn-audio" id="btnAudio" onclick="toggleAudio()">
            <span id="audioIcon">&#9654;</span> <span id="audioText">Ouvir trecho (Space)</span>
          </button>
          <audio id="audioElement" preload="auto"></audio>
        </div>
      </div>

      <div class="context-block" id="beforeContainer" style="display: none;">
        <div class="context-label">Contexto Anterior</div>
        <div id="contextBefore"></div>
      </div>

      <div class="text-box box-a">
        <div class="box-header">
          <span>Trecho A (Primeiro Trecho)</span>
        </div>
        <div class="box-text" id="textA"></div>
      </div>

      <div class="text-box box-b">
        <div class="box-header">
          <span>Trecho B (Trecho Imediatamente Seguinte)</span>
        </div>
        <div class="box-text" id="textB"></div>
      </div>

      <div class="context-block" id="afterContainer" style="display: none;">
        <div class="context-label">Contexto Posterior</div>
        <div id="contextAfter"></div>
      </div>

      <div class="question-box">
        <h3>"Se eu apagar o Trecho A e deixar o Trecho B, o resultado fica editorialmente correto?"</h3>
        <p>Responda com as teclas 1, 2 ou 3. O caso avança automaticamente.</p>
      </div>

      <div class="options-grid-3">
        <button class="opt-btn-3 btn-delete" onclick="setLabel('DELETE_A')" id="btn_DELETE_A">
          <span class="opt-key-3">[1]</span>
          <strong>SIM — A pode sumir</strong>
          <span class="opt-desc">Trecho A foi gagueira, repetição ou tentativa abandonada que B substitui.</span>
        </button>
        <button class="opt-btn-3 btn-keep" onclick="setLabel('KEEP_A')" id="btn_KEEP_A">
          <span class="opt-key-3">[2]</span>
          <strong>NÃO — A precisa ficar</strong>
          <span class="opt-desc">Trecho A contém informação, nuance, ênfase ou raciocínio necessário.</span>
        </button>
        <button class="opt-btn-3 btn-uncertain" onclick="setLabel('UNCERTAIN')" id="btn_UNCERTAIN">
          <span class="opt-key-3">[3]</span>
          <strong>INCERTO</strong>
          <span class="opt-desc">Não consigo decidir com segurança ou o contexto é ambíguo.</span>
        </button>
      </div>

      <div>
        <label style="font-size: 0.8rem; color: #94a3b8; display: block; margin-bottom: 4px;">Notas / Observações (opcional):</label>
        <input type="text" id="notesInput" class="notes-field" placeholder="Comentário sobre a decisão..." oninput="updateNotes(this.value)">
      </div>

      <div class="nav-bar">
        <button class="btn" onclick="prevCase()" id="btnPrev">&larr; Anterior (A)</button>
        <div>
          <span id="currentStatusIndicator" style="font-size: 0.85rem; color: var(--text-muted); margin-right: 12px;"></span>
        </div>
        <button class="btn btn-primary" onclick="nextCase()" id="btnNext">Próximo (D) &rarr;</button>
      </div>
    </div>

    <div class="actions-footer">
      <button class="btn" onclick="copyJsonToClipboard()">Copiar JSON Completo</button>
      <button class="btn btn-primary" onclick="downloadJson()">Baixar MECHANICAL_VNEXT_FINAL_HUMAN_AUDIT_BLIND.json</button>
    </div>
  </div>

  <script>
    const INITIAL_DATA = {audit_json_str};
    let reviewData = JSON.parse(localStorage.getItem('blind_review_final_16_cases')) || INITIAL_DATA;
    let currentIndex = 0;
    const audioEl = document.getElementById('audioElement');
    let isPlaying = false;

    const LABELS = ['DELETE_A', 'KEEP_A', 'UNCERTAIN'];

    audioEl.addEventListener('ended', () => {{
      setAudioPlayingState(false);
    }});

    audioEl.addEventListener('pause', () => {{
      setAudioPlayingState(false);
    }});

    audioEl.addEventListener('play', () => {{
      setAudioPlayingState(true);
    }});

    function setAudioPlayingState(playing) {{
      isPlaying = playing;
      const btn = document.getElementById('btnAudio');
      const icon = document.getElementById('audioIcon');
      const txt = document.getElementById('audioText');
      if (playing) {{
        btn.classList.add('playing');
        icon.innerHTML = '&#9208;';
        txt.innerText = 'Pausar (Space)';
      }} else {{
        btn.classList.remove('playing');
        icon.innerHTML = '&#9654;';
        txt.innerText = 'Ouvir trecho (Space)';
      }}
    }}

    function toggleAudio() {{
      if (isPlaying) {{
        audioEl.pause();
      }} else {{
        audioEl.currentTime = 0;
        audioEl.play().catch(e => console.log('Audio play error:', e));
      }}
    }}

    function saveState() {{
      localStorage.setItem('blind_review_final_16_cases', JSON.stringify(reviewData));
      updateProgress();
      renderPills();
    }}

    function updateProgress() {{
      const total = reviewData.length;
      const completed = reviewData.filter(d => d.human_label !== null).length;
      const pct = Math.round((completed / total) * 100);
      document.getElementById('progressText').innerText = `Progresso: ${{completed}} / ${{total}} (${{pct}}%)`;
      document.getElementById('progressFill').style.width = `${{pct}}%`;
    }}

    function renderPills() {{
      const container = document.getElementById('pillsContainer');
      container.innerHTML = '';
      reviewData.forEach((item, idx) => {{
        const pill = document.createElement('div');
        pill.className = 'pill';
        if (idx === currentIndex) pill.classList.add('current');
        if (item.human_label !== null) {{
          pill.classList.add('labeled');
          if (item.human_label === 'DELETE_A') pill.classList.add('delete');
          else if (item.human_label === 'KEEP_A') pill.classList.add('keep');
          else if (item.human_label === 'UNCERTAIN') pill.classList.add('uncertain');
        }}
        pill.innerText = idx + 1;
        pill.onclick = () => {{ currentIndex = idx; renderCurrentCase(); }};
        container.appendChild(pill);
      }});
    }}

    function renderCurrentCase() {{
      const item = reviewData[currentIndex];
      document.getElementById('caseTitle').innerText = `Caso ${{currentIndex + 1}} de ${{reviewData.length}}`;
      document.getElementById('caseId').innerText = item.human_review_id;
      document.getElementById('videoBadge').innerText = item.neutral_video_id;
      document.getElementById('timeBadge').innerText = `${{item.timestamp_start}} - ${{item.timestamp_end}}`;

      // Update audio source
      audioEl.pause();
      audioEl.src = `review_audio/${{item.human_review_id}}.mp3`;
      setAudioPlayingState(false);

      const beforeDiv = document.getElementById('beforeContainer');
      if (item.context_before && item.context_before.trim() !== '') {{
        document.getElementById('contextBefore').innerText = item.context_before;
        beforeDiv.style.display = 'block';
      }} else {{
        beforeDiv.style.display = 'none';
      }}

      document.getElementById('textA').innerText = item.text_a;
      document.getElementById('textB').innerText = item.text_b;

      const afterDiv = document.getElementById('afterContainer');
      if (item.context_after && item.context_after.trim() !== '') {{
        document.getElementById('contextAfter').innerText = item.context_after;
        afterDiv.style.display = 'block';
      }} else {{
        afterDiv.style.display = 'none';
      }}

      document.getElementById('notesInput').value = item.human_notes || '';

      // Reset options
      LABELS.forEach(lbl => {{
        const btn = document.getElementById('btn_' + lbl);
        if (btn) btn.classList.remove('active');
      }});

      if (item.human_label) {{
        const activeBtn = document.getElementById('btn_' + item.human_label);
        if (activeBtn) activeBtn.classList.add('active');
        const displayLabel = item.human_label === 'DELETE_A' ? 'SIM — A pode sumir (DELETE_A)'
                           : item.human_label === 'KEEP_A' ? 'NÃO — A precisa ficar (KEEP_A)'
                           : 'INCERTO (UNCERTAIN)';
        document.getElementById('currentStatusIndicator').innerText = `Rótulo atual: ${{displayLabel}}`;
      }} else {{
        document.getElementById('currentStatusIndicator').innerText = 'Pendente de rótulo';
      }}

      document.getElementById('btnPrev').disabled = (currentIndex === 0);
      document.getElementById('btnNext').innerText = (currentIndex === reviewData.length - 1) ? 'Finalizar' : 'Próximo (D) →';

      renderPills();
    }}

    function setLabel(label) {{
      reviewData[currentIndex].human_label = label;
      saveState();
      renderCurrentCase();
      // Auto-advance after vote
      if (currentIndex < reviewData.length - 1) {{
        setTimeout(() => {{
          currentIndex++;
          renderCurrentCase();
        }}, 180);
      }}
    }}

    function updateNotes(val) {{
      reviewData[currentIndex].human_notes = val.trim() === '' ? null : val;
      saveState();
    }}

    function prevCase() {{
      if (currentIndex > 0) {{
        currentIndex--;
        renderCurrentCase();
      }}
    }}

    function nextCase() {{
      if (currentIndex < reviewData.length - 1) {{
        currentIndex++;
        renderCurrentCase();
      }}
    }}

    window.addEventListener('keydown', (e) => {{
      if (e.target.tagName === 'INPUT' || e.target.tagName === 'TEXTAREA') return;
      if (e.code === 'Space') {{
        e.preventDefault();
        toggleAudio();
        return;
      }}
      if (e.key === '1') setLabel('DELETE_A');
      else if (e.key === '2') setLabel('KEEP_A');
      else if (e.key === '3') setLabel('UNCERTAIN');
      else if (e.key === 'ArrowLeft' || e.key.toLowerCase() === 'a') prevCase();
      else if (e.key === 'ArrowRight' || e.key.toLowerCase() === 'd') nextCase();
    }});

    function downloadJson() {{
      const jsonStr = JSON.stringify(reviewData, null, 2);
      const blob = new Blob([jsonStr], {{ type: 'application/json' }});
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = 'MECHANICAL_VNEXT_FINAL_HUMAN_AUDIT_BLIND.json';
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
    }}

    function copyJsonToClipboard() {{
      const jsonStr = JSON.stringify(reviewData, null, 2);
      navigator.clipboard.writeText(jsonStr).then(() => {{
        alert('JSON copiado para a área de transferência!');
      }}).catch(err => {{
        alert('Erro ao copiar: ' + err);
      }});
    }}

    // Init
    updateProgress();
    renderCurrentCase();
  </script>
</body>
</html>
"""
    OUTPUT_HTML.write_text(html_content, encoding="utf-8")
    print(f"3-button static review UI strictly generated at {OUTPUT_HTML}")


if __name__ == "__main__":
    generate_html()
