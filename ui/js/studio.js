document.addEventListener("DOMContentLoaded", () => {
  const container = document.getElementById("studio-library-container");
  const searchInput = document.getElementById("studio-search");
  const sortSelect = document.getElementById("sort-select");
  const chkGroupDay = document.getElementById("chk-group-day");
  const btnRefresh = document.getElementById("btn-refresh-library");
  const toast = document.getElementById("toast");

  // Filter Pill buttons
  const pillBtns = document.querySelectorAll(".pill-btn");
  const countAll = document.getElementById("count-all");
  const countUnprocessed = document.getElementById("count-unprocessed");
  const countVirtual = document.getElementById("count-virtual") || document.getElementById("count-processed");
  const countReviewed = document.getElementById("count-reviewed");
  const countRendered = document.getElementById("count-rendered") || document.getElementById("count-roughcut");

  // Modal elements
  const processModal = document.getElementById("process-modal");
  const btnCloseModal = document.getElementById("btn-close-process-modal");
  const btnCancelProcess = document.getElementById("btn-cancel-process");
  const btnStartProcess = document.getElementById("btn-start-process");
  const modalVideoFilename = document.getElementById("modal-video-filename");
  const modalVideoMeta = document.getElementById("modal-video-meta");
  const chkModalSha256 = document.getElementById("chk-modal-sha256");
  const progressBox = document.getElementById("process-progress-box");
  const progressStepTitle = document.getElementById("progress-step-title");

  let rawVideos = [];
  let currentFilter = "all";
  let targetProcessVideo = null;

  function showToast(msg, duration = 3500) {
    if (!toast) return;
    toast.textContent = msg;
    toast.style.display = "block";
    setTimeout(() => {
      toast.style.display = "none";
    }, duration);
  }

  // Fetch library data from backend
  async function loadLibrary() {
    container.innerHTML = `
      <div class="studio-loading">
        <div class="spinner"></div>
        <p>Escaneando filmoteca de D:\\Videos...</p>
      </div>
    `;

    try {
      const res = await fetch("/api/studio/library");
      if (!res.ok) throw new Error("Falha ao comunicar com o servidor.");
      rawVideos = await res.json();
      updateCounts();
      renderLibrary();
    } catch (err) {
      container.innerHTML = `
        <div class="studio-error">
          <h3>Erro ao carregar vídeos</h3>
          <p>${err.message}</p>
          <button class="btn btn-primary" onclick="location.reload()">Tentar Novamente</button>
        </div>
      `;
    }
  }

  function updateCounts() {
    let unproc = 0;
    let virtualCount = 0;
    let reviewedCount = 0;
    let renderedCount = 0;

    rawVideos.forEach((v) => {
      if (v.status === "RENDERIZADO" || v.status === "ROUGH CUT GERADO") {
        renderedCount++;
      } else if (v.status === "REVISADO") {
        reviewedCount++;
      } else if (v.status === "VIRTUAL ROUGH CUT PRONTO" || v.status === "ROUGH CUT PRONTO") {
        virtualCount++;
      } else {
        unproc++;
      }
    });

    if (countAll) countAll.textContent = rawVideos.length;
    if (countUnprocessed) countUnprocessed.textContent = unproc;
    if (countVirtual) countVirtual.textContent = virtualCount;
    if (countReviewed) countReviewed.textContent = reviewedCount;
    if (countRendered) countRendered.textContent = renderedCount;
  }

  function filterAndSortVideos() {
    let filtered = [...rawVideos];

    // Filter by quick pill tab
    if (currentFilter === "unprocessed") {
      filtered = filtered.filter((v) => v.status === "NÃO PROCESSADO");
    } else if (currentFilter === "virtual") {
      filtered = filtered.filter((v) => v.status === "VIRTUAL ROUGH CUT PRONTO" || v.status === "ROUGH CUT PRONTO");
    } else if (currentFilter === "reviewed") {
      filtered = filtered.filter((v) => v.status === "REVISADO");
    } else if (currentFilter === "rendered") {
      filtered = filtered.filter((v) => v.status === "RENDERIZADO" || v.status === "ROUGH CUT GERADO");
    }

    // Filter by text search
    const query = (searchInput.value || "").trim().toLowerCase();
    if (query) {
      filtered = filtered.filter((v) => {
        const nameMatch = v.filename.toLowerCase().includes(query);
        const titleMatch = (v.display_title || "").toLowerCase().includes(query);
        const dayMatch = (v.recorded_day_label || "").toLowerCase().includes(query);
        return nameMatch || titleMatch || dayMatch;
      });
    }

    // Sort videos
    const sortVal = sortSelect.value;
    filtered.sort((a, b) => {
      if (sortVal === "newest") {
        return (b.recorded_timestamp || 0) - (a.recorded_timestamp || 0);
      } else if (sortVal === "oldest") {
        return (a.recorded_timestamp || 0) - (b.recorded_timestamp || 0);
      } else if (sortVal === "name") {
        return a.filename.localeCompare(b.filename);
      } else if (sortVal === "size") {
        return (b.size_bytes || 0) - (a.size_bytes || 0);
      } else if (sortVal === "duration") {
        return (b.duration_seconds || 0) - (a.duration_seconds || 0);
      }
      return 0;
    });

    return filtered;
  }

  function renderLibrary() {
    const videos = filterAndSortVideos();
    if (videos.length === 0) {
      container.innerHTML = `
        <div class="empty-state">
          <div class="empty-icon">📁</div>
          <h3>Nenhuma gravação encontrada</h3>
          <p>Tente ajustar os filtros ou verificar se novos vídeos foram gravados em D:\\Videos.</p>
        </div>
      `;
      return;
    }

    const groupByDay = chkGroupDay.checked && (sortSelect.value === "newest" || sortSelect.value === "oldest");

    if (!groupByDay) {
      // Flat grid render
      let html = '<div class="video-cards-grid">';
      videos.forEach((v) => {
        html += renderVideoCard(v);
      });
      html += "</div>";
      container.innerHTML = html;
      bindCardActions();
      return;
    }

    // Grouped by recorded_day_label
    const groups = {};
    videos.forEach((v) => {
      const dayKey = v.recorded_day_label || "Data Indefinida";
      if (!groups[dayKey]) groups[dayKey] = [];
      groups[dayKey].push(v);
    });

    let html = "";
    Object.keys(groups).forEach((day) => {
      const dayVideos = groups[day];
      html += `
        <div class="day-group">
          <div class="day-group-header">
            <div class="day-group-title">
              <span class="day-calendar-icon">📅</span>
              <span class="day-name">${escapeHtml(day)}</span>
              <span class="day-count-badge">${dayVideos.length} vídeo${dayVideos.length > 1 ? "s" : ""}</span>
            </div>
          </div>
          <div class="video-cards-grid">
            ${dayVideos.map((v) => renderVideoCard(v)).join("")}
          </div>
        </div>
      `;
    });

    container.innerHTML = html;
    bindCardActions();
  }

  function renderVideoCard(v) {
    const statusClass = {
      "NÃO PROCESSADO": "status-unprocessed",
      "ANALISANDO": "status-review",
      "PROCESSANDO": "status-review",
      "VIRTUAL ROUGH CUT PRONTO": "status-virtual",
      "ROUGH CUT PRONTO": "status-virtual",
      "REVISADO": "status-review",
      "RENDERIZADO": "status-roughcut",
      "ROUGH CUT GERADO": "status-roughcut"
    }[v.status] || "status-unprocessed";

    const hasJob = v.job_id && v.status !== "NÃO PROCESSADO";
    const friendlyTitle = v.display_title ? escapeHtml(v.display_title) : null;
    const timeDisplay = v.recorded_time_str ? `🕒 ${v.recorded_time_str}` : "";

    // Stats snippet if processed
    let statsSnippet = "";
    if (v.job_stats) {
      const removed = v.job_stats.total_removed_seconds ? `${v.job_stats.total_removed_seconds}s` : "0s";
      const cuts = v.job_stats.auto_cuts_count || 0;
      const flags = v.job_stats.flags_count || 0;
      statsSnippet = `
        <div class="card-stats-strip">
          <span class="stat-pill" title="Cortes mecânicos detectados">✂️ ${cuts} cortes (-${removed})</span>
          <span class="stat-pill ${flags > 0 ? 'pill-warning' : ''}" title="Trechos que exigem revisão humana">⚠️ ${flags} alerta${flags !== 1 ? 's' : ''}</span>
        </div>
      `;
    }

    // Top YouTube title suggestion preview
    let ytPreview = "";
    if (v.youtube_titles && v.youtube_titles.length > 0) {
      const topTitle = typeof v.youtube_titles[0] === "string" ? v.youtube_titles[0] : v.youtube_titles[0].title;
      ytPreview = `
        <div class="card-yt-preview" title="Sugestão de título para o YouTube">
          <span class="yt-icon">💡</span>
          <span class="yt-text">"${escapeHtml(topTitle)}"</span>
        </div>
      `;
    }

    // Buttons
    let actionsHtml = "";
    if (hasJob) {
      let openLabel = "⚡ VIRTUAL ROUGH CUT";
      if (v.status === "RENDERIZADO" || v.status === "ROUGH CUT GERADO") {
        openLabel = "🎬 ASSISTIR ROUGH CUT";
      } else if (v.status === "REVISADO") {
        openLabel = "📂 CONTINUAR REVISÃO";
      }

      actionsHtml = `
        <button class="btn btn-primary btn-card-action btn-open-job" data-job-id="${escapeHtml(v.job_id)}">
          ${openLabel}
        </button>
        <button class="btn btn-secondary btn-card-action btn-reprocess" data-path="${escapeHtml(v.path)}" data-filename="${escapeHtml(v.filename)}" data-meta="${escapeHtml(v.duration_formatted)} • ${escapeHtml(v.size_formatted)}">
          🔄 REPROCESSAR
        </button>
      `;
    } else {
      actionsHtml = `
        <button class="btn btn-primary btn-card-action btn-process" data-path="${escapeHtml(v.path)}" data-filename="${escapeHtml(v.filename)}" data-meta="${escapeHtml(v.duration_formatted)} • ${escapeHtml(v.size_formatted)}">
          🚀 PROCESSAR VÍDEO
        </button>
      `;
    }

    return `
      <div class="video-card ${hasJob ? 'card-has-job' : ''}">
        <div class="card-top-bar">
          <span class="card-time-badge">${timeDisplay}</span>
          <span class="card-status-badge ${statusClass}">${v.status}</span>
        </div>

        <div class="card-main">
          ${friendlyTitle ? `<h3 class="card-display-title">${friendlyTitle}</h3>` : ''}
          <div class="card-original-filename" title="${escapeHtml(v.filename)}">${escapeHtml(v.filename)}</div>

          <div class="card-chips">
            <span class="chip">⏱️ ${v.duration_formatted}</span>
            <span class="chip">💾 ${v.size_formatted}</span>
          </div>

          ${statsSnippet}
          ${ytPreview}
        </div>

        <div class="card-actions-bar">
          ${actionsHtml}
        </div>
      </div>
    `;
  }

  function bindCardActions() {
    // Open existing job
    document.querySelectorAll(".btn-open-job").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const jobId = btn.dataset.jobId;
        if (!jobId) return;

        btn.disabled = true;
        btn.textContent = "Carregando...";
        try {
          await fetch(`/api/jobs/${encodeURIComponent(jobId)}/select`, { method: "POST" });
          window.location.href = `/review.html?job_id=${encodeURIComponent(jobId)}&view=roughcut`;
        } catch (err) {
          showToast("Erro ao abrir job: " + err.message);
          btn.disabled = false;
          btn.textContent = "🎬 ASSISTIR ROUGH CUT";
        }
      });
    });

    // Process new or reprocess
    document.querySelectorAll(".btn-process, .btn-reprocess").forEach((btn) => {
      btn.addEventListener("click", () => {
        targetProcessVideo = {
          path: btn.dataset.path,
          filename: btn.dataset.filename,
          meta: btn.dataset.meta
        };
        openProcessModal();
      });
    });
  }

  // Radio Mode Selection
  const modeRadios = document.querySelectorAll('input[name="job-mode"]');
  const labelModeFast = document.getElementById("label-mode-fast");
  const labelModeCopy = document.getElementById("label-mode-copy");
  const modalOptionsSha256 = document.getElementById("modal-options-sha256");

  modeRadios.forEach((radio) => {
    radio.addEventListener("change", () => {
      if (radio.value === "SAFE_COPY") {
        labelModeCopy?.classList.add("active");
        labelModeFast?.classList.remove("active");
        if (modalOptionsSha256) modalOptionsSha256.style.display = "block";
      } else {
        labelModeFast?.classList.add("active");
        labelModeCopy?.classList.remove("active");
        if (modalOptionsSha256) modalOptionsSha256.style.display = "none";
      }
    });
  });

  function openProcessModal() {
    if (!targetProcessVideo) return;
    modalVideoFilename.textContent = targetProcessVideo.filename;
    modalVideoMeta.textContent = targetProcessVideo.meta;
    progressBox.style.display = "none";
    btnStartProcess.disabled = false;
    btnCancelProcess.disabled = false;

    // Reset default to FAST_READONLY
    const fastRadio = document.querySelector('input[name="job-mode"][value="FAST_READONLY"]');
    if (fastRadio) fastRadio.checked = true;
    labelModeFast?.classList.add("active");
    labelModeCopy?.classList.remove("active");
    if (modalOptionsSha256) modalOptionsSha256.style.display = "none";

    processModal.style.display = "flex";
  }

  function closeProcessModal() {
    processModal.style.display = "none";
    targetProcessVideo = null;
  }

  btnCloseModal.addEventListener("click", closeProcessModal);
  btnCancelProcess.addEventListener("click", closeProcessModal);

  btnStartProcess.addEventListener("click", async () => {
    if (!targetProcessVideo) return;

    const selectedMode = document.querySelector('input[name="job-mode"]:checked')?.value || "FAST_READONLY";

    btnStartProcess.disabled = true;
    btnCancelProcess.disabled = true;
    progressBox.style.display = "block";

    // Visual step progression
    const stepCopyText = selectedMode === "FAST_READONLY"
      ? "1. Criando workspace e vinculando origem (FAST_READONLY)"
      : "1. Copiando bruto para workspace seguro e validando integridade";

    document.getElementById("step-copy").textContent = stepCopyText;

    const steps = [
      { id: "step-copy", text: selectedMode === "FAST_READONLY" ? "Iniciando Job sem cópia (FAST_READONLY)..." : "Copiando bruto para workspace seguro..." },
      { id: "step-audio", text: "Extraindo áudio WAV 16kHz..." },
      { id: "step-vad", text: "Detectando pausas acústicas..." },
      { id: "step-whisper", text: "Transcrevendo áudio localmente com faster-whisper..." },
      { id: "step-audit", text: "Classificando cortes e auditoria de riscos..." },
      { id: "step-titles", text: "Gerando títulos estratégicos para YouTube..." }
    ];

    let currentStepIdx = 0;
    progressStepTitle.textContent = steps[0].text;
    document.getElementById(steps[0].id).classList.add("step-active");

    const stepInterval = setInterval(() => {
      if (currentStepIdx < steps.length - 1) {
        document.getElementById(steps[currentStepIdx].id).classList.remove("step-active");
        document.getElementById(steps[currentStepIdx].id).classList.add("step-done");
        currentStepIdx++;
        document.getElementById(steps[currentStepIdx].id).classList.add("step-active");
        progressStepTitle.textContent = steps[currentStepIdx].text;
      }
    }, 4500);

    try {
      showToast(
        selectedMode === "FAST_READONLY"
          ? "⚡ Modo FAST_READONLY: iniciando processamento imediato sem cópia!"
          : "📦 Modo SAFE_COPY: copiando arquivo para workspace isolado...",
        6000
      );
      const res = await fetch("/api/jobs/create", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          video_path: targetProcessVideo.path,
          mode: selectedMode,
          compute_sha256: chkModalSha256.checked
        })
      });

      clearInterval(stepInterval);

      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Erro durante o processamento.");


      // Mark all steps done
      steps.forEach((s) => {
        const el = document.getElementById(s.id);
        el.classList.remove("step-active");
        el.classList.add("step-done");
      });
      progressStepTitle.textContent = "✨ Processamento concluído com sucesso! Redirecionando...";

      setTimeout(() => {
        window.location.href = `/review.html?job_id=${encodeURIComponent(data.job_id)}&view=roughcut`;
      }, 1000);

    } catch (err) {
      clearInterval(stepInterval);
      progressStepTitle.textContent = `❌ Falha: ${err.message}`;
      progressStepTitle.style.color = "var(--accent-red)";
      btnCancelProcess.disabled = false;
      btnStartProcess.disabled = false;
      showToast("Erro: " + err.message, 6000);
    }
  });

  // Filter Pill clicks
  pillBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      pillBtns.forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      currentFilter = btn.dataset.filter;
      renderLibrary();
    });
  });

  // Search input & sort changes
  searchInput.addEventListener("input", () => renderLibrary());
  sortSelect.addEventListener("change", () => renderLibrary());
  chkGroupDay.addEventListener("change", () => renderLibrary());
  btnRefresh.addEventListener("click", () => loadLibrary());

  function escapeHtml(str) {
    if (!str) return "";
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#039;");
  }

  // Persona Management
  async function loadPersonaStatus() {
    try {
      const res = await fetch("/api/persona");
      if (!res.ok) return;
      const data = await res.json();
      renderPersonaBadge(data);
    } catch (err) {
      console.debug("Could not load persona:", err);
    }
  }

  function renderPersonaBadge(data) {
    const nameEl = document.getElementById("persona-name");
    const dotEl = document.getElementById("persona-dot");
    const widgetEl = document.getElementById("persona-widget");
    if (!nameEl) return;

    nameEl.textContent = data.name || "Neutro";
    if (data.is_active) {
      if (dotEl) {
        dotEl.className = "persona-dot active";
        dotEl.title = `Status: Ativa • Última mod: ${data.last_modified || ''}`;
      }
      if (widgetEl) {
        widgetEl.title = `Persona ativa: ${data.name}\nArquivo: ${data.file_path || 'PERSONA.md'}\nÚltima mod: ${data.last_modified || ''}\nHash: ${data.file_hash ? data.file_hash.substring(0, 8) : ''}`;
      }
    } else {
      if (dotEl) {
        dotEl.className = "persona-dot inactive";
        dotEl.title = "Status: Neutro (PERSONA.md não encontrado)";
      }
      if (widgetEl) {
        widgetEl.title = "PERSONA.md não encontrado no projeto. Operando em modo neutro.";
      }
    }
  }

  const btnReloadPersona = document.getElementById("btn-reload-persona");
  if (btnReloadPersona) {
    btnReloadPersona.addEventListener("click", async (e) => {
      e.stopPropagation();
      btnReloadPersona.disabled = true;
      btnReloadPersona.textContent = "Recarregando...";
      try {
        const res = await fetch("/api/persona/reload", { method: "POST" });
        const data = await res.json();
        renderPersonaBadge(data);
        showToast(`🧠 Persona recarregada: ${data.name} (${data.status})`, 4000);
      } catch (err) {
        showToast("Erro ao recarregar persona: " + err.message, 5000);
      } finally {
        btnReloadPersona.disabled = false;
        btnReloadPersona.textContent = "RECARREGAR PERSONA";
      }
    });
  }

  // LLM Local Lifecycle Management
  const llmStatusBadge = document.getElementById("llm-status-badge");
  const llmRamInfo = document.getElementById("llm-ram-info");
  const btnLlmLoad = document.getElementById("btn-llm-load");
  const btnLlmUnload = document.getElementById("btn-llm-unload");
  const llmWidget = document.getElementById("llm-widget");

  async function loadLlmStatus() {
    try {
      const res = await fetch("/api/llm/status");
      if (!res.ok) return;
      const data = await res.json();
      renderLlmStatus(data);
    } catch (err) {
      console.warn("Falha ao consultar status do LLM:", err);
    }
  }

  function renderLlmStatus(data) {
    if (!llmStatusBadge) return;
    const state = data.state || "OFFLINE";
    llmStatusBadge.textContent = state;
    llmStatusBadge.className = `llm-status-badge ${state.toLowerCase()}`;

    if (llmRamInfo && data.memory) {
      const freeGb = (data.memory.free_mb / 1024).toFixed(1);
      const totalGb = (data.memory.total_mb / 1024).toFixed(1);
      llmRamInfo.textContent = `RAM: ${freeGb}G livre / ${totalGb}G`;
      llmRamInfo.title = `Uso de RAM: ${data.memory.load_percent}% (${data.memory.used_mb} MB usados)`;
    }

    if (llmWidget) {
      const model = data.model || "Nenhum";
      const idleInfo = data.idle_seconds !== undefined ? `\nOcioso: ${data.idle_seconds}s (Unload auto em ${data.idle_unload_seconds}s)` : "";
      llmWidget.title = `Estado: ${state}\nModelo: ${model}\nSessões ativas: ${data.active_sessions || 0}${idleInfo}\n${data.message || ''}`;
    }

    if (btnLlmLoad) {
      btnLlmLoad.disabled = (state === "READY" || state === "BUSY" || state === "LOADING");
    }
    if (btnLlmUnload) {
      btnLlmUnload.disabled = (state === "UNLOADED" || state === "OFFLINE" || state === "LOADING");
    }
  }

  if (btnLlmLoad) {
    btnLlmLoad.addEventListener("click", async (e) => {
      e.stopPropagation();
      btnLlmLoad.disabled = true;
      llmStatusBadge.textContent = "LOADING";
      llmStatusBadge.className = "llm-status-badge loading";
      showToast("⏳ Carregando modelo no LM Studio...", 4000);

      try {
        const res = await fetch("/api/llm/load", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({})
        });
        const data = await res.json();
        if (data.status) renderLlmStatus(data.status);
        if (data.success) {
          showToast("🧠 Modelo local carregado com sucesso!", 4000);
        } else {
          showToast(`⚠️ ${data.message || 'Erro ao carregar modelo'}`, 6000);
        }
      } catch (err) {
        showToast("Erro ao conectar ao servidor: " + err.message, 5000);
        loadLlmStatus();
      }
    });
  }

  if (btnLlmUnload) {
    btnLlmUnload.addEventListener("click", async (e) => {
      e.stopPropagation();
      btnLlmUnload.disabled = true;
      showToast("⏳ Descarregando modelo e liberando RAM...", 3000);

      try {
        const res = await fetch("/api/llm/unload", { method: "POST" });
        const data = await res.json();
        if (data.status) renderLlmStatus(data.status);
        showToast("🍃 Modelo descarregado da memória! RAM liberada.", 4000);
      } catch (err) {
        showToast("Erro ao descarregar modelo: " + err.message, 5000);
        loadLlmStatus();
      }
    });
  }

  // Initial load
  loadPersonaStatus();
  loadLibrary();
  loadLlmStatus();
  setInterval(loadLlmStatus, 6000);
});
