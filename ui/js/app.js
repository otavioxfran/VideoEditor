document.addEventListener("DOMContentLoaded", () => {
  const video = document.getElementById("main-player");
  const timeDisplay = document.getElementById("time-display");
  const toast = document.getElementById("toast");
  const renderBtn = document.getElementById("btn-render");

  let projectData = null;

  // Format seconds to MM:SS or HH:MM:SS
  function formatSeconds(secs) {
    if (isNaN(secs) || secs === null) return "00:00";
    const s = Math.floor(secs);
    const hrs = Math.floor(s / 3600);
    const mins = Math.floor((s % 3600) / 60);
    const remainingSecs = s % 60;
    const pad = (n) => String(n).padStart(2, "0");
    if (hrs > 0) {
      return `${pad(hrs)}:${pad(mins)}:${pad(remainingSecs)}`;
    }
    return `${pad(mins)}:${pad(remainingSecs)}`;
  }

  function showToast(message, duration = 3000) {
    toast.textContent = message;
    toast.style.display = "block";
    setTimeout(() => {
      toast.style.display = "none";
    }, duration);
  }

  // Elements for Source Video Modal
  const sourceModal = document.getElementById("source-modal");
  const btnOpenSourceModal = document.getElementById("btn-open-source-modal");
  const btnCloseSourceModal = document.getElementById("btn-close-source-modal");
  const sourceVideoList = document.getElementById("source-video-list");
  const btnProcessSource = document.getElementById("btn-process-source");
  const chkSha256 = document.getElementById("chk-sha256");
  const jobProgressMsg = document.getElementById("job-progress-msg");

  const urlParams = new URLSearchParams(window.location.search);
  let currentJobId = urlParams.get("job_id");
  let currentRevision = 0;
  let currentMode = urlParams.get("mode") || urlParams.get("view") || "virtual";
  if (currentMode === "roughcut") currentMode = "virtual"; // Default to virtual mode

  const btnViewVirtual = document.getElementById("btn-view-virtual");
  const btnViewSource = document.getElementById("btn-view-source");
  const btnViewRendered = document.getElementById("btn-view-rendered");
  const viewIndicator = document.getElementById("video-view-indicator");
  const versionBadge = document.getElementById("roughcut-version-badge");
  const roughTimeDisplay = document.getElementById("rough-time-display");
  const sourceTimeDisplay = document.getElementById("source-time-display");

  // Scrubber DOM elements
  const scrubberContainer = document.getElementById("virtual-scrubber-container");
  const scrubberTrack = document.getElementById("virtual-scrubber-track");
  const scrubberProgress = document.getElementById("virtual-scrubber-progress");
  const scrubberPlayhead = document.getElementById("virtual-scrubber-playhead");
  const scrubberMarkers = document.getElementById("virtual-scrubber-markers");

  // Virtual timeline state
  let skipIntervals = [];
  let keepIntervals = [];
  let virtualDuration = 0.0;
  let rawDuration = 0.0;
  let markersList = [];

  function calculateVirtualTimeline() {
    if (!projectData) return;
    const totalDur = (projectData.metadata && projectData.metadata.duration) || (video.duration || 0);
    rawDuration = totalDur;

    const rawCuts = [];

    // 1. Segments marked as CUT_AUTO or overridden to CUT
    (projectData.segments || []).forEach(seg => {
      if (seg.status === "CUT_AUTO" || seg.status === "CUT") {
        rawCuts.push({
          start: seg.start_time,
          end: seg.end_time,
          reason: seg.cut_reason || "CUT_AUTO"
        });
      }
    });

    // 2. Silences marked as COMPRESS
    (projectData.silences || []).forEach(sil => {
      if (sil.status === "COMPRESS") {
        const cs = sil.cut_start_time;
        const ce = sil.cut_end_time;
        if (cs !== null && cs !== undefined && ce !== null && ce !== undefined && ce > cs) {
          rawCuts.push({
            start: cs,
            end: ce,
            reason: sil.category || "SILENCE_COMPRESS"
          });
        }
      }
    });

    // Merge overlapping or close cuts (<50ms)
    rawCuts.sort((a, b) => a.start - b.start);
    const merged = [];
    if (rawCuts.length > 0) {
      let cur = { ...rawCuts[0] };
      for (let i = 1; i < rawCuts.length; i++) {
        const next = rawCuts[i];
        if (next.start <= cur.end + 0.05) {
          cur.end = Math.max(cur.end, next.end);
        } else {
          merged.push(cur);
          cur = { ...next };
        }
      }
      merged.push(cur);
    }
    skipIntervals = merged;

    // Build keep intervals with virtual timeline mapping
    keepIntervals = [];
    let lastEnd = 0.0;
    let cumVirtual = 0.0;

    skipIntervals.forEach(cut => {
      if (cut.start - lastEnd > 0.05) {
        const dur = cut.start - lastEnd;
        keepIntervals.push({
          sourceStart: lastEnd,
          sourceEnd: cut.start,
          duration: dur,
          virtualStart: cumVirtual,
          virtualEnd: cumVirtual + dur
        });
        cumVirtual += dur;
      }
      lastEnd = cut.end;
    });

    if (totalDur - lastEnd > 0.05) {
      const dur = totalDur - lastEnd;
      keepIntervals.push({
        sourceStart: lastEnd,
        sourceEnd: totalDur,
        duration: dur,
        virtualStart: cumVirtual,
        virtualEnd: cumVirtual + dur
      });
      cumVirtual += dur;
    }

    virtualDuration = cumVirtual;

    // Update metrics display
    const suggDurEl = document.getElementById("metric-sugg-duration");
    if (suggDurEl) suggDurEl.textContent = formatSeconds(virtualDuration);

    const removedEl = document.getElementById("metric-removed");
    if (removedEl) {
      const removed = Math.max(0, rawDuration - virtualDuration);
      removedEl.textContent = `-${formatSeconds(removed)}`;
    }
    updateScrubberMarkers();
  }

  function sourceToVirtual(sourceTime) {
    if (keepIntervals.length === 0) return sourceTime;
    for (let i = 0; i < keepIntervals.length; i++) {
      const k = keepIntervals[i];
      if (sourceTime >= k.sourceStart && sourceTime <= k.sourceEnd) {
        return k.virtualStart + (sourceTime - k.sourceStart);
      }
      if (sourceTime < k.sourceStart) {
        return k.virtualStart;
      }
    }
    return virtualDuration;
  }

  function virtualToSource(vTime) {
    if (keepIntervals.length === 0) return vTime;
    for (let i = 0; i < keepIntervals.length; i++) {
      const k = keepIntervals[i];
      if (vTime >= k.virtualStart && vTime <= k.virtualEnd) {
        return k.sourceStart + (vTime - k.virtualStart);
      }
    }
    return keepIntervals[keepIntervals.length - 1].sourceEnd;
  }

  function checkVirtualSkip() {
    if (currentMode !== "virtual" || video.paused) return;
    const cur = video.currentTime;
    for (let i = 0; i < skipIntervals.length; i++) {
      const skip = skipIntervals[i];
      if (cur >= skip.start && cur < skip.end - 0.03) {
        video.currentTime = skip.end;
        break;
      }
    }
  }

  function updateTimeDisplay() {
    if (!roughTimeDisplay || !sourceTimeDisplay) return;

    if (currentMode === "virtual") {
      const vTime = sourceToVirtual(video.currentTime);
      roughTimeDisplay.textContent = `${formatSeconds(vTime)} rough`;
      sourceTimeDisplay.textContent = `(${formatSeconds(video.currentTime)} source) / ${formatSeconds(virtualDuration)}`;

      if (scrubberProgress && scrubberPlayhead && virtualDuration > 0) {
        const pct = Math.min(100, Math.max(0, (vTime / virtualDuration) * 100));
        scrubberProgress.style.width = pct + "%";
        scrubberPlayhead.style.left = pct + "%";
      }
    } else if (currentMode === "rendered") {
      roughTimeDisplay.textContent = `${formatSeconds(video.currentTime)} rough`;
      sourceTimeDisplay.textContent = `/ ${formatSeconds(video.duration || 0)}`;

      if (scrubberProgress && scrubberPlayhead && video.duration > 0) {
        const pct = Math.min(100, Math.max(0, (video.currentTime / video.duration) * 100));
        scrubberProgress.style.width = pct + "%";
        scrubberPlayhead.style.left = pct + "%";
      }
    } else {
      // Bruto
      const dur = video.duration || rawDuration || 1;
      roughTimeDisplay.textContent = `${formatSeconds(video.currentTime)} source`;
      sourceTimeDisplay.textContent = `/ ${formatSeconds(dur)}`;

      if (scrubberProgress && scrubberPlayhead && dur > 0) {
        const pct = Math.min(100, Math.max(0, (video.currentTime / dur) * 100));
        scrubberProgress.style.width = pct + "%";
        scrubberPlayhead.style.left = pct + "%";
      }
    }
  }

  function updateScrubberMarkers() {
    if (!scrubberMarkers) return;
    scrubberMarkers.innerHTML = "";
    if (currentMode !== "virtual" || virtualDuration <= 0) return;

    (markersList || []).forEach((m, idx) => {
      const tick = document.createElement("div");
      tick.className = "virtual-marker-tick";
      const pct = Math.min(100, Math.max(0, (m.rough_time / virtualDuration) * 100));
      tick.style.left = pct + "%";
      tick.title = `[Marcador #${idx + 1}] ${formatSeconds(m.rough_time)} rough: "${m.context || ''}"`;
      scrubberMarkers.appendChild(tick);
    });
  }

  let isScrubbing = false;

  function scrubToEvent(e) {
    if (!scrubberTrack) return;
    const rect = scrubberTrack.getBoundingClientRect();
    const clickX = Math.max(0, Math.min(e.clientX - rect.left, rect.width));
    const ratio = rect.width > 0 ? clickX / rect.width : 0;

    if (currentMode === "virtual") {
      const vTarget = ratio * virtualDuration;
      const sTarget = virtualToSource(vTarget);
      video.currentTime = sTarget;
    } else if (currentMode === "rendered") {
      video.currentTime = ratio * (video.duration || 0);
    } else {
      video.currentTime = ratio * (video.duration || rawDuration || 0);
    }
    updateTimeDisplay();
  }

  if (scrubberContainer) {
    scrubberContainer.addEventListener("mousedown", (e) => {
      isScrubbing = true;
      scrubToEvent(e);
    });

    window.addEventListener("mousemove", (e) => {
      if (isScrubbing) {
        scrubToEvent(e);
      }
    });

    window.addEventListener("mouseup", () => {
      if (isScrubbing) {
        isScrubbing = false;
      }
    });
  }

  function updatePlayerSource(mode) {
    currentMode = mode;
    const activeVer = (projectData && projectData.active_version) || 0;
    const hasRendered = (projectData && projectData.versions && projectData.versions.length > 0) || activeVer > 0;

    if (btnViewRendered) {
      if (hasRendered) {
        btnViewRendered.style.display = "inline-flex";
        if (versionBadge) versionBadge.textContent = `v${activeVer || 1}`;
      } else {
        btnViewRendered.style.display = "none";
      }
    }

    [btnViewVirtual, btnViewSource, btnViewRendered].forEach(b => {
      if (b) {
        b.classList.remove("btn-primary");
        b.classList.add("btn-secondary");
      }
    });

    const streamSourceUrl = currentJobId 
      ? `/api/video/stream?job_id=${encodeURIComponent(currentJobId)}&view=source`
      : `/api/video/stream?view=source`;

    const streamRenderedUrl = currentJobId 
      ? `/api/video/stream?job_id=${encodeURIComponent(currentJobId)}&view=roughcut`
      : `/api/video/stream?view=roughcut`;

    if (currentMode === "source") {
      if (btnViewSource) {
        btnViewSource.classList.remove("btn-secondary");
        btnViewSource.classList.add("btn-primary");
      }
      if (viewIndicator) {
        viewIndicator.textContent = "▶ Reproduzindo: Vídeo Bruto Completo (Sem cortes)";
        viewIndicator.style.color = "var(--accent-yellow)";
      }
      if (!video.src.includes("view=source")) {
        video.src = streamSourceUrl;
      }
    } else if (currentMode === "rendered") {
      if (btnViewRendered) {
        btnViewRendered.classList.remove("btn-secondary");
        btnViewRendered.classList.add("btn-primary");
      }
      if (viewIndicator) {
        viewIndicator.textContent = `▶ Reproduzindo: Rough Cut Renderizado v${activeVer || 1}`;
        viewIndicator.style.color = "var(--accent-green)";
      }
      video.src = streamRenderedUrl;
    } else {
      // "virtual" mode
      currentMode = "virtual";
      if (btnViewVirtual) {
        btnViewVirtual.classList.remove("btn-secondary");
        btnViewVirtual.classList.add("btn-primary");
      }
      if (viewIndicator) {
        viewIndicator.textContent = "⚡ Reproduzindo: Virtual Rough Cut (Simulação em tempo real)";
        viewIndicator.style.color = "var(--accent-green)";
      }
      if (!video.src.includes("view=source")) {
        video.src = streamSourceUrl;
      }
    }

    updateTimeDisplay();
  }

  if (btnViewVirtual) {
    btnViewVirtual.addEventListener("click", () => updatePlayerSource("virtual"));
  }
  if (btnViewSource) {
    btnViewSource.addEventListener("click", () => updatePlayerSource("source"));
  }
  if (btnViewRendered) {
    btnViewRendered.addEventListener("click", () => updatePlayerSource("rendered"));
  }

  // Fetch project data from backend
  async function loadProject() {
    try {
      const endpoint = currentJobId ? `/api/project?job_id=${encodeURIComponent(currentJobId)}` : "/api/project";
      const res = await fetch(endpoint);
      if (res.status === 404) {
        // No project loaded yet: open source selection modal automatically!
        openSourceModal();
        return;
      }
      if (!res.ok) throw new Error("Falha ao carregar dados do projeto.");
      projectData = await res.json();
      currentJobId = projectData.job_id || currentJobId;
      currentRevision = projectData.decision_revision || 0;
      markersList = projectData.markers || [];

      calculateVirtualTimeline();
      updatePlayerSource(currentMode);
      renderUI();
    } catch (err) {
      console.error(err);
      showToast("Nenhum projeto ativo. Escolha um vídeo para iniciar.");
    }
  }


  // Source Video Modal Handlers
  async function openSourceModal() {
    sourceModal.style.display = "flex";
    btnProcessSource.disabled = true;
    selectedSourceVideoPath = null;
    jobProgressMsg.style.display = "none";
    sourceVideoList.innerHTML = '<div style="padding: 20px; color: var(--text-muted); text-align: center;">Buscando vídeos em D:\\Videos...</div>';

    try {
      const res = await fetch("/api/source/videos");
      if (!res.ok) throw new Error("Erro ao buscar filmoteca.");
      const videos = await res.json();
      renderSourceVideoList(videos);
    } catch (err) {
      sourceVideoList.innerHTML = `<div style="padding: 20px; color: var(--accent-red); text-align: center;">Erro: ${err.message}</div>`;
    }
  }

  function closeSourceModal() {
    sourceModal.style.display = "none";
  }

  function renderSourceVideoList(videos) {
    if (!videos || videos.length === 0) {
      sourceVideoList.innerHTML = '<div style="padding: 20px; color: var(--text-muted); text-align: center;">Nenhum vídeo bruto encontrado em D:\\Videos.</div>';
      return;
    }

    sourceVideoList.innerHTML = "";
    videos.forEach((v, index) => {
      const item = document.createElement("div");
      item.className = "video-list-item";
      item.innerHTML = `
        <input type="radio" name="source_video_radio" id="src_vid_${index}" value="${escapeHtml(v.path)}">
        <div class="video-item-info">
          <div class="video-item-name">${escapeHtml(v.filename)}</div>
          <div class="video-item-meta">
            <span>💾 ${v.size_formatted}</span>
            <span>📅 ${v.modified_at}</span>
          </div>
        </div>
      `;

      item.addEventListener("click", () => {
        document.querySelectorAll(".video-list-item").forEach(el => el.classList.remove("selected"));
        item.classList.add("selected");
        const radio = item.querySelector("input[type='radio']");
        radio.checked = true;
        selectedSourceVideoPath = v.path;
        btnProcessSource.disabled = false;
      });

      sourceVideoList.appendChild(item);
    });
  }

  // Review Source Modal Mode Selection
  const reviewModeRadios = document.querySelectorAll('input[name="review-job-mode"]');
  const labelReviewModeFast = document.getElementById("label-review-mode-fast");
  const labelReviewModeCopy = document.getElementById("label-review-mode-copy");
  const modalReviewOptionsSha256 = document.getElementById("modal-review-options-sha256");

  reviewModeRadios.forEach((radio) => {
    radio.addEventListener("change", () => {
      if (radio.value === "SAFE_COPY") {
        labelReviewModeCopy?.classList.add("active");
        labelReviewModeFast?.classList.remove("active");
        if (modalReviewOptionsSha256) modalReviewOptionsSha256.style.display = "block";
      } else {
        labelReviewModeFast?.classList.add("active");
        labelReviewModeCopy?.classList.remove("active");
        if (modalReviewOptionsSha256) modalReviewOptionsSha256.style.display = "none";
      }
    });
  });

  btnProcessSource.addEventListener("click", async () => {
    if (!selectedSourceVideoPath) return;

    const selectedMode = document.querySelector('input[name="review-job-mode"]:checked')?.value || "FAST_READONLY";

    btnProcessSource.disabled = true;
    jobProgressMsg.style.display = "block";
    jobProgressMsg.textContent = selectedMode === "FAST_READONLY"
      ? "⚡ Modo FAST_READONLY: iniciando extração e auditoria imediata sem cópia..."
      : "⏳ Modo SAFE_COPY: copiando arquivo para o Workspace isolado... Aguarde.";

    showToast(
      selectedMode === "FAST_READONLY"
        ? "⚡ Modo FAST_READONLY: leitura direta do original sem copiar gigabytes!"
        : "📦 Modo SAFE_COPY: copiando bruto para o workspace...",
      6000
    );

    try {
      const res = await fetch("/api/jobs/create", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          video_path: selectedSourceVideoPath,
          mode: selectedMode,
          compute_sha256: chkSha256.checked
        })
      });

      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Falha ao processar job.");

      showToast("Job inicializado e analisado com sucesso!", 5000);
      closeSourceModal();
      currentJobId = data.job_id;
      projectData = data.decisions;
      renderUI();
      // Reload video player source
      video.src = `/api/video/stream?job_id=${encodeURIComponent(data.job_id)}&t=${Date.now()}`;
      video.load();
    } catch (err) {
      console.error(err);
      jobProgressMsg.style.color = "var(--accent-red)";
      jobProgressMsg.textContent = `❌ Erro: ${err.message}`;
      btnProcessSource.disabled = false;
    }
  });

  if (btnOpenSourceModal) btnOpenSourceModal.addEventListener("click", openSourceModal);
  if (btnCloseSourceModal) btnCloseSourceModal.addEventListener("click", closeSourceModal);


  function renderUI() {
    if (!projectData) return;

    const { metadata, summary, flags, segments, auto_cuts } = projectData;

    // Header info & friendly display title
    const fileName = metadata.source_file.split(/[\\/]/).pop();
    const fileNameEl = document.getElementById("file-name");
    if (fileNameEl) fileNameEl.textContent = fileName;

    const displayTitleEl = document.getElementById("display-title");
    if (displayTitleEl) {
      if (projectData.job_metadata && projectData.job_metadata.display_title) {
        displayTitleEl.textContent = projectData.job_metadata.display_title + " • ";
      } else {
        displayTitleEl.textContent = "";
      }
    }

    const personaNameEl = document.getElementById("persona-name");
    if (personaNameEl && projectData.job_metadata && projectData.job_metadata.persona_name) {
      personaNameEl.textContent = projectData.job_metadata.persona_name;
    }

    // Metrics
    document.getElementById("metric-orig-duration").textContent = formatSeconds(rawDuration || summary.original_duration_seconds);
    document.getElementById("metric-sugg-duration").textContent = formatSeconds(virtualDuration || summary.suggested_duration_seconds);
    const removedSecs = (rawDuration && virtualDuration) ? Math.max(0, rawDuration - virtualDuration) : summary.total_removed_seconds;
    document.getElementById("metric-removed").textContent = `-${formatSeconds(removedSecs)}`;
    document.getElementById("metric-precision").textContent = `${Math.round((summary.cut_auto_precision || 1.0) * 100)}%`;
    document.getElementById("metric-possible-cuts").textContent = summary.possible_cuts_count || 0;
    document.getElementById("metric-time-saved").textContent = `${summary.minutes_saved || 0.0}m`;
    document.getElementById("metric-flags").textContent = summary.flags_count;

    // Tab badges
    document.getElementById("tab-flags-count").textContent = flags.length;
    document.getElementById("tab-cuts-count").textContent = auto_cuts.length;
    const silences = projectData.silences || [];
    const silencesBadge = document.getElementById("tab-silences-count");
    if (silencesBadge) silencesBadge.textContent = silences.length;
    document.getElementById("tab-full-count").textContent = segments.length;

    renderFlagsTab(flags);
    renderClaimsTab(projectData.claims || [], projectData.research_sources || []);
    fetchAndRenderEditorialTrimTab(projectData.job_id || currentJobId);
    renderAutoCutsTab(auto_cuts);
    renderSilencesTab(silences);
    renderFullTranscriptTab(segments);
    renderMarkersTab();

    // Render YouTube Title Suggestions Tab
    const ytTitles = (projectData.job_metadata && projectData.job_metadata.youtube_titles) || [];
    renderYouTubeTitlesTab(ytTitles);

    const staleBanner = document.getElementById("render-stale-banner");
    const isStale = projectData && (projectData.render_status === "STALE");
    if (staleBanner) {
      staleBanner.style.display = isStale ? "flex" : "none";
    }

    if (renderBtn) {
      const curV = (projectData && projectData.active_version) || 0;
      if (curV > 0) {
        if (isStale) {
          renderBtn.textContent = `⚠️ RENDER STALE — Renderizar v${curV + 1}`;
          renderBtn.title = "Decisões foram alteradas desde a última renderização.";
          renderBtn.classList.add("btn-render-stale");
        } else {
          renderBtn.textContent = `🎬 Renderizar Novamente (v${curV + 1})`;
          renderBtn.title = "Render atualizado com as decisões atuais.";
          renderBtn.classList.remove("btn-render-stale");
        }
      } else {
        renderBtn.textContent = `🎬 RENDERIZAR ROUGH CUT APROVADO`;
        renderBtn.classList.remove("btn-render-stale");
      }
    }
  }



  function renderYouTubeTitlesTab(titles) {
    const container = document.getElementById("youtube-titles-list");
    const countBadge = document.getElementById("tab-youtube-count");
    if (!container) return;

    container.innerHTML = "";

    // Containment Guard: Check if titles originate from legacy TitleGenerator V1
    const meta = (projectData && projectData.job_metadata) || {};
    const isLegacy = meta.provenance_status === "LEGACY_TITLE_ARTIFACT" || meta.engine_version !== "TitleEngineV2";
    if (isLegacy && titles && titles.length > 0) {
      const banner = document.createElement("div");
      banner.className = "badge-legacy-title";
      banner.style.cssText = "margin-bottom: 14px; padding: 10px 14px; border-radius: 6px; font-size: 0.84rem; display: flex; align-items: center; gap: 8px;";
      banner.innerHTML = "<span>⚠️</span> <div><strong>LEGACY TITLE ARTIFACT</strong>: Estes títulos foram gerados pelo <code>TitleGenerator V1</code> legado e não refletem o <code>TitleEngine V2</code>.</div>";
      container.appendChild(banner);
    }

    if (!titles || titles.length === 0) {
      container.innerHTML = '<div style="color: var(--text-muted); padding: 24px; text-align: center;">Nenhuma sugestão de título gerada para este job.</div>';
      if (countBadge) countBadge.textContent = "0";
      return;
    }

    if (countBadge) countBadge.textContent = titles.length;

    titles.forEach((item) => {
      const style = typeof item === "object" ? (item.style || "Destaque") : "Variação";
      const title = typeof item === "object" ? item.title : item;

      const card = document.createElement("div");
      card.className = "yt-title-card";
      card.innerHTML = `
        <div class="yt-title-body">
          <span class="yt-style-tag">${escapeHtml(style)}</span>
          <span class="yt-title-text">${escapeHtml(title)}</span>
        </div>
        <button class="btn-copy-yt" title="Copiar este título">📋 Copiar Título</button>
      `;

      const copyBtn = card.querySelector(".btn-copy-yt");
      copyBtn.addEventListener("click", () => {
        navigator.clipboard.writeText(title);
        copyBtn.textContent = "✓ Copiado!";
        showToast(`Título copiado: "${title}"`, 3000);
        setTimeout(() => {
          copyBtn.textContent = "📋 Copiar Título";
        }, 2000);
      });

      container.appendChild(card);
    });
  }

  // Source Detail Modal Elements & Handlers
  const sourceDetailModal = document.getElementById("source-detail-modal");
  const btnCloseSourceDetail = document.getElementById("btn-close-source-detail");
  const btnCloseSourceDetailFooter = document.getElementById("btn-close-source-detail-footer");
  const sourceDetailTitle = document.getElementById("source-detail-title");
  const sourceDetailBody = document.getElementById("source-detail-body");
  const btnViewSources = document.getElementById("btn-view-sources");

  if (btnCloseSourceDetail) btnCloseSourceDetail.addEventListener("click", () => {
    if (sourceDetailModal) sourceDetailModal.style.display = "none";
  });
  if (btnCloseSourceDetailFooter) btnCloseSourceDetailFooter.addEventListener("click", () => {
    if (sourceDetailModal) sourceDetailModal.style.display = "none";
  });

  function showSourceDetail(source) {
    if (!sourceDetailModal || !sourceDetailBody) return;
    sourceDetailTitle.textContent = `📑 ${source.title || source.source_id}`;
    const chunksHtml = (source.chunks || []).map((ch, idx) => `
      <div style="background: var(--bg-primary); padding: 10px; border-radius: 4px; margin-top: 8px; border-left: 3px solid var(--accent-blue);">
        <div style="font-size: 0.75rem; color: var(--text-muted); margin-bottom: 4px;">Trecho #${idx + 1} (${escapeHtml(ch.chunk_id)}):</div>
        <div style="font-style: italic; color: #e2e8f0;">"${escapeHtml(ch.text)}"</div>
      </div>
    `).join("");

    const isDeclaredOnly = !source.content_hash || source.provenance_status === "SOURCE_DECLARED_ONLY";
    sourceDetailBody.innerHTML = `
      <div style="margin-bottom: 12px; display: flex; gap: 8px; flex-wrap: wrap;">
        <span class="badge badge-category">Autoridade: Nível ${source.authority_level || 4}/6</span>
        <span class="badge badge-category">${escapeHtml(source.source_type || 'FONTE')}</span>
        ${isDeclaredOnly ? '<span class="badge" style="background: rgba(217, 119, 6, 0.25); color: #fbbf24; border: 1px solid #d97706; font-weight: 600;">⚠️ SOURCE_DECLARED_ONLY (Sem snapshot real)</span>' : '<span class="badge" style="background: rgba(16, 185, 129, 0.2); color: #34d399; border: 1px solid #10b981;">✓ VERIFIED_SNAPSHOT</span>'}
      </div>
      <div style="margin-bottom: 6px;"><strong>Publicador / Órgão:</strong> ${escapeHtml(source.publisher || 'N/A')}</div>
      <div style="margin-bottom: 6px;"><strong>Referência / Caminho / URL:</strong> <code>${escapeHtml(source.url_or_path || source.source_id)}</code></div>
      <div style="margin-bottom: 6px; font-size: 0.8rem; color: var(--text-muted);"><strong>SHA-256 Hash:</strong> <code>${escapeHtml(source.content_hash || 'NÃO COMPUTADO (MOCK/DECLARADO)')}</code></div>
      ${source.date ? `<div style="margin-bottom: 6px;"><strong>Data do Documento:</strong> ${escapeHtml(source.date)}</div>` : ''}
      <hr style="border: 0; border-top: 1px solid var(--border-color); margin: 14px 0;">
      <h4 style="font-size: 0.9rem; margin-bottom: 8px; color: #fff;">Trechos Documentais Indexados:</h4>
      ${chunksHtml || '<p style="color: var(--text-muted);">Nenhum trecho fragmentado.</p>'}
    `;
    sourceDetailModal.style.display = "flex";
  }


  if (btnViewSources) {
    btnViewSources.addEventListener("click", () => {
      const sources = (projectData && projectData.research_sources) || [];
      if (!sourceDetailModal || !sourceDetailBody) return;
      sourceDetailTitle.textContent = `📑 Fontes Documentais Indexadas (${sources.length})`;
      if (sources.length === 0) {
        sourceDetailBody.innerHTML = '<p style="color: var(--text-muted); padding: 20px; text-align: center;">Nenhuma fonte documental indexada para este job ainda.</p>';
      } else {
        sourceDetailBody.innerHTML = sources.map(s => `
          <div style="background: var(--bg-primary); padding: 12px; border-radius: 6px; margin-bottom: 10px; border: 1px solid var(--border-color);">
            <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px;">
              <strong style="color: #fff; font-size: 0.95rem;">${escapeHtml(s.title)}</strong>
              <span class="badge badge-category">Nível ${s.authority_level}/6 • ${escapeHtml(s.source_type)}</span>
            </div>
            <div style="font-size: 0.8rem; color: var(--text-muted); margin-bottom: 4px;">Publicador: ${escapeHtml(s.publisher)}</div>
            <div style="font-size: 0.78rem; color: var(--text-muted); margin-bottom: 8px;">Local: <code>${escapeHtml(s.url_or_path || s.source_id)}</code></div>
            <button class="btn btn-secondary btn-sm btn-inspect-source" data-sid="${escapeHtml(s.source_id)}" style="font-size: 0.78rem; padding: 3px 8px;">
              🔍 Ver ${s.chunks ? s.chunks.length : 0} Trechos
            </button>
          </div>
        `).join("");

        sourceDetailBody.querySelectorAll(".btn-inspect-source").forEach(b => {
          b.addEventListener("click", () => {
            const sid = b.dataset.sid;
            const target = sources.find(x => x.source_id === sid);
            if (target) showSourceDetail(target);
          });
        });
      }
      sourceDetailModal.style.display = "flex";
    });
  }

  // Render Claims & Fontes Tab
  function renderClaimsTab(claims, sources) {
    const container = document.getElementById("claims-list");
    const countBadge = document.getElementById("tab-claims-count");
    const sourcesBadge = document.getElementById("sources-count-badge");
    if (sourcesBadge) sourcesBadge.textContent = sources ? sources.length : 0;
    if (!container) return;

    if (!claims || claims.length === 0) {
      container.innerHTML = `
        <div style="color: var(--text-muted); padding: 40px 20px; text-align: center;">
          <div style="font-size: 2.2rem; margin-bottom: 8px;">📚</div>
          <h3 style="color: #fff; margin-bottom: 6px;">Nenhum claim extraído</h3>
          <p style="font-size: 0.88rem;">Execute a extração e grounding de claims para auditar as afirmações factuais deste vídeo.</p>
        </div>
      `;
      if (countBadge) countBadge.textContent = "0";
      return;
    }

    if (countBadge) countBadge.textContent = claims.length;
    container.innerHTML = "";

    const sourcesList = sources || [];

    claims.forEach(c => {
      const card = document.createElement("div");
      card.className = "item-card";

      let status = c.verification_status || "UNVERIFIED";
      // Containment Guard: Never show SUPPORTED or CONTRADICTED if sources lack real provenance
      const citedIds = [...(c.supporting_source_ids || []), ...(c.contradicting_source_ids || [])];
      const hasUnverifiedSource = citedIds.some(sid => {
        const s = sourcesList.find(x => x.source_id === sid);
        return !s || !s.content_hash || s.provenance_status === "SOURCE_DECLARED_ONLY";
      });
      if ((status === "SUPPORTED" || status === "CONTRADICTED" || status === "VERIFIED") && (citedIds.length === 0 || hasUnverifiedSource)) {
        status = "UNVERIFIED_PROVENANCE";
      }

      const statusClass = `badge-status-${status}`;
      const claimType = c.claim_type || "SPEAKER_CLAIM";

      const supportingSources = (c.supporting_source_ids || []).map(sid => {
        const s = sourcesList.find(x => x.source_id === sid);
        const label = s ? s.publisher : sid;
        return `<button class="btn-source-tag btn-inspect-claim-source" data-sid="${escapeHtml(sid)}">📗 ${escapeHtml(label)}</button>`;
      }).join(" ");

      const contradictingSources = (c.contradicting_source_ids || []).map(sid => {
        const s = sourcesList.find(x => x.source_id === sid);
        const label = s ? s.publisher : sid;
        return `<button class="btn-source-tag btn-inspect-claim-source" data-sid="${escapeHtml(sid)}" style="border-color: #ef4444; color: #fca5a5;">📕 ${escapeHtml(label)}</button>`;
      }).join(" ");

      card.innerHTML = `
        <div class="card-header">
          <div class="card-badges">
            <span class="badge ${statusClass}">${escapeHtml(status)}</span>
            ${status === "UNVERIFIED_PROVENANCE" ? `<span class="badge" style="background: rgba(217, 119, 6, 0.25); color: #fbbf24; border: 1px solid #d97706; font-size: 0.72rem;">⚠️ FONTE NÃO VERIFICADA (PROVENIÊNCIA INVÁLIDA)</span>` : ''}
            ${status === "INVALID_EXTRACTION" ? `<span class="badge" style="background: rgba(220, 38, 38, 0.3); color: #fca5a5; border: 1px solid #dc2626; font-size: 0.72rem;">⚠️ EXTRAÇÃO INVÁLIDA (ALUCINAÇÃO)</span>` : ''}
            <span class="badge badge-claim-type">${escapeHtml(claimType)}</span>
            ${c.risk_level ? `<span class="badge badge-risk-${c.risk_level}">RISCO ${c.risk_level}</span>` : ''}
          </div>
          <button class="timecode-btn" data-time="${c.start_time}">
            ▶ ${formatSeconds(c.start_time)} - ${formatSeconds(c.end_time)}
          </button>
        </div>

        <div class="card-transcript">"${escapeHtml(c.text)}"</div>
        <div class="card-meta-line" style="margin-bottom: 6px;">
          <strong>Normalização:</strong> <span style="color: #cbd5e1;">${escapeHtml(c.normalized_claim)}</span>
        </div>
        ${c.entities && c.entities.length > 0 ? `
          <div class="card-meta-line" style="margin-bottom: 6px; font-size: 0.8rem; color: var(--text-muted);">
            <strong>Entidades:</strong> ${escapeHtml(c.entities.join(", "))}
          </div>` : ''}
        ${c.grounding_notes ? `
          <div style="background: rgba(0,0,0,0.25); padding: 8px 10px; border-radius: 4px; font-size: 0.82rem; margin-top: 6px; border-left: 2px solid var(--accent-yellow);">
            <strong>Nota de Auditoria:</strong> ${escapeHtml(c.grounding_notes)}
          </div>` : ''}
        ${supportingSources || contradictingSources ? `
          <div style="margin-top: 8px; display: flex; gap: 8px; align-items: center; flex-wrap: wrap;">
            <strong style="font-size: 0.78rem; color: var(--text-muted);">Fontes de Evidência:</strong>
            ${supportingSources}
            ${contradictingSources}
          </div>` : ''}
      `;

      card.querySelector(".timecode-btn").addEventListener("click", () => {
        seekAndPlay(c.start_time);
      });

      card.querySelectorAll(".btn-inspect-claim-source").forEach(b => {
        b.addEventListener("click", () => {
          const sid = b.dataset.sid;
          const s = sourcesList.find(x => x.source_id === sid);
          if (s) {
            showSourceDetail(s);
          } else {
            showToast(`Fonte '${sid}' registrada sem metadados adicionais.`);
          }
        });
      });

      container.appendChild(card);
    });
  }

  // Preview Without Unit & With Unit for Virtual Rough Cut A/B Testing
  let activePreviewListener = null;

  function stopActivePreview() {
    if (activePreviewListener) {
      video.removeEventListener("timeupdate", activePreviewListener);
      activePreviewListener = null;
    }
  }

  function getActiveBaselineSkips() {
    return Array.isArray(skipIntervals) ? skipIntervals : [];
  }

  function playPreviewWithUnit(startTime, endTime) {
    stopActivePreview();
    video.currentTime = Math.max(0, startTime);
    video.play();
    const baseline = getActiveBaselineSkips();
    activePreviewListener = function() {
      const cur = video.currentTime;
      // Skip baseline Virtual Rough Cut cuts (mechanical + compressed silences)
      for (let i = 0; i < baseline.length; i++) {
        const b = baseline[i];
        if (cur >= b.start && cur < b.end - 0.03) {
          video.currentTime = b.end;
          return;
        }
      }
      if (video.currentTime >= endTime) {
        video.pause();
        stopActivePreview();
      }
    };
    video.addEventListener("timeupdate", activePreviewListener);
  }

  function playPreviewWithoutUnit(preStart, skipStart, skipEnd, postEnd) {
    stopActivePreview();
    video.currentTime = Math.max(0, preStart);
    video.play();
    const baseline = getActiveBaselineSkips();
    activePreviewListener = function() {
      const cur = video.currentTime;
      // 1. Skip candidate unit
      if (cur >= skipStart && cur < skipEnd) {
        video.currentTime = skipEnd;
        return;
      }
      // 2. Skip baseline Virtual Rough Cut cuts (mechanical + compressed silences)
      for (let i = 0; i < baseline.length; i++) {
        const b = baseline[i];
        if (cur >= b.start && cur < b.end - 0.03) {
          video.currentTime = b.end;
          return;
        }
      }
      if (video.currentTime >= postEnd) {
        video.pause();
        stopActivePreview();
      }
    };
    video.addEventListener("timeupdate", activePreviewListener);
  }

  function playPreviewShorten(unitStart, unitEnd, optionalSkips) {
    stopActivePreview();
    video.currentTime = Math.max(0, unitStart);
    video.play();
    const baseline = getActiveBaselineSkips();
    activePreviewListener = function() {
      const cur = video.currentTime;
      // 1. Skip candidate optional spans
      if (optionalSkips && optionalSkips.length > 0) {
        for (let i = 0; i < optionalSkips.length; i++) {
          const s = optionalSkips[i];
          const st = s.start || s.start_time;
          const en = s.end || s.end_time;
          if (cur >= st && cur < en) {
            video.currentTime = en;
            return;
          }
        }
      }
      // 2. Skip baseline Virtual Rough Cut cuts (mechanical + compressed silences)
      for (let i = 0; i < baseline.length; i++) {
        const b = baseline[i];
        if (cur >= b.start && cur < b.end - 0.03) {
          video.currentTime = b.end;
          return;
        }
      }
      if (video.currentTime >= unitEnd) {
        video.pause();
        stopActivePreview();
      }
    };
    video.addEventListener("timeupdate", activePreviewListener);
  }

  let activeTrimDoc = null;
  let activeQueueDoc = null;
  let currentTrimViewMode = "queue"; // "queue" | "all"
  const revealedDecisions = {}; // unit_id -> { decision, decision_mode, human_reason, notes, was_blind }

  async function fetchAndRenderEditorialTrimTab(jobId) {
    const container = document.getElementById("trim-list");
    if (!container) return;

    if (!jobId) {
      container.innerHTML = '<div style="color: var(--text-muted); padding: 30px; text-align: center;">Nenhum job ativo para análise editorial.</div>';
      return;
    }

    try {
      const [trimRes, queueRes] = await Promise.all([
        fetch(`/api/jobs/${encodeURIComponent(jobId)}/editorial_trim`),
        fetch(`/api/jobs/${encodeURIComponent(jobId)}/editorial_review_queue`)
      ]);

      if (!trimRes.ok) {
        container.innerHTML = '<div style="color: var(--text-muted); padding: 30px; text-align: center;">Análise de Trim Editorial não disponível para este vídeo.</div>';
        return;
      }

      activeTrimDoc = await trimRes.json();
      activeQueueDoc = queueRes.ok ? await queueRes.json() : null;

      // Update counters
      const queueCountEl = document.getElementById("trim-queue-count");
      const allCountEl = document.getElementById("trim-all-count");
      if (queueCountEl && activeQueueDoc) queueCountEl.textContent = activeQueueDoc.total_items || (activeQueueDoc.items || []).length;
      if (allCountEl && activeTrimDoc) allCountEl.textContent = activeTrimDoc.total_units || (activeTrimDoc.assessments || []).length;

      // Wire filter buttons
      const btnQueue = document.getElementById("btn-trim-view-queue");
      const btnAll = document.getElementById("btn-trim-view-all");
      if (btnQueue && btnAll) {
        btnQueue.onclick = () => {
          currentTrimViewMode = "queue";
          btnQueue.className = "btn btn-primary btn-sm";
          btnAll.className = "btn btn-secondary btn-sm";
          renderTrimCards(jobId);
        };
        btnAll.onclick = () => {
          currentTrimViewMode = "all";
          btnAll.className = "btn btn-primary btn-sm";
          btnQueue.className = "btn btn-secondary btn-sm";
          renderTrimCards(jobId);
        };
      }

      renderTrimCards(jobId);
    } catch (err) {
      console.warn("Could not load editorial trim:", err);
      container.innerHTML = `<div style="color: var(--text-muted); padding: 30px; text-align: center;">Erro ao carregar trim editorial: ${escapeHtml(err.message)}</div>`;
    }
  }

  function renderTrimCards(jobId) {
    const container = document.getElementById("trim-list");
    const countBadge = document.getElementById("tab-trim-count");
    const badgesContainer = document.getElementById("trim-summary-badges");
    if (!container || !activeTrimDoc) return;

    if (badgesContainer && activeTrimDoc.summary_counts) {
      badgesContainer.innerHTML = `
        <span class="badge badge-keep" style="font-size: 0.75rem;">🛡️ KEEP: ${(activeTrimDoc.summary_counts.KEEP_STRONG || 0) + (activeTrimDoc.summary_counts.KEEP_PERSONALITY || 0)}</span>
        <span class="badge" style="background: rgba(16, 185, 129, 0.2); color: #34d399; border: 1px solid rgba(16, 185, 129, 0.4); font-size: 0.75rem;">🎭 PERSONALIDADE: ${activeTrimDoc.summary_counts.KEEP_PERSONALITY || 0}</span>
        <span class="badge badge-cut" style="font-size: 0.75rem;">🔁 REDUNDÂNCIA: ${activeTrimDoc.summary_counts.REDUNDANCY_CANDIDATE || 0}</span>
        <span class="badge badge-warning" style="font-size: 0.75rem;">⏳ COMPRESSÃO: ${activeTrimDoc.summary_counts.COMPRESSION_CANDIDATE || 0}</span>
        <span class="badge badge-risk-LOW" style="font-size: 0.75rem;">🌿 TANGENTE: ${activeTrimDoc.summary_counts.TANGENT_CANDIDATE || 0}</span>
      `;
    }

    let itemsToRender = [];
    const isBlindMode = (currentTrimViewMode === "queue");
    if (isBlindMode && activeQueueDoc && activeQueueDoc.items) {
      itemsToRender = activeQueueDoc.items;
      if (countBadge) countBadge.textContent = `${itemsToRender.length} (Fila Cega)`;
    } else {
      itemsToRender = activeTrimDoc.assessments || [];
      if (countBadge) countBadge.textContent = itemsToRender.length;
    }

    if (itemsToRender.length === 0) {
      container.innerHTML = '<div style="color: var(--text-muted); padding: 30px; text-align: center;">Nenhuma unidade discursiva para exibir nesta visualização.</div>';
      return;
    }

    container.innerHTML = "";
    itemsToRender.forEach(u => {
      const card = document.createElement("div");
      card.className = "item-card";
      card.id = `trim-card-${u.unit_id}`;

      const isDecided = Boolean(revealedDecisions[u.unit_id]) || Boolean(u.user_decision);
      const isCardBlind = (isBlindMode || u.is_redacted) && !isDecided;

      // Badges
      let recBadgeClass = "badge-keep";
      if (u.recommendation === "REDUNDANCY_CANDIDATE" || u.recommendation === "TANGENT_CANDIDATE") {
        recBadgeClass = "badge-cut";
      } else if (u.recommendation === "COMPRESSION_CANDIDATE") {
        recBadgeClass = "badge-warning";
      } else if (u.recommendation === "KEEP_PERSONALITY") {
        recBadgeClass = "badge-status-SUPPORTED";
      }

      let catBadgeHtml = "";
      if (u.review_category) {
        let catColor = "#94a3b8";
        if (u.review_category === "CANDIDATE") catColor = "#f87171";
        else if (u.review_category === "CONTROL_TOP_KEEP") catColor = "#38bdf8";
        else if (u.review_category === "CONTROL_RANDOM_KEEP") catColor = "#c084fc";
        else if (u.review_category === "CONTROL_PERSONA_NON_PROTECTED") catColor = "#34d399";
        catBadgeHtml = `<span class="badge" style="background: rgba(255,255,255,0.08); border: 1px solid ${catColor}; color: ${catColor}; font-weight: 600;">🎯 ${escapeHtml(u.review_category)}</span>`;
      }

      const scoreVal = (u.removability_score !== undefined && u.removability_score !== null) ? Number(u.removability_score).toFixed(2) : "0.00";

      // Shorten preview button if optional spans exist
      const hasOptionalSpans = (u.optional_spans && u.optional_spans.length > 0) || (u.preview_info && u.preview_info.shorten_skip_intervals && u.preview_info.shorten_skip_intervals.length > 0);
      const shortenBtnHtml = hasOptionalSpans ? `
        <button class="btn btn-secondary btn-sm btn-trim-preview-shorten" style="border-color: #f59e0b; color: #f59e0b;">
          ✂️ PRÉVIA SHORTEN
        </button>
      ` : "";

      if (isCardBlind) {
        // --- BLIND STATE: HIDE MODEL RATIONALE ---
        card.innerHTML = `
          <div class="card-header">
            <div class="card-badges">
              <span class="badge" style="background: rgba(245, 158, 11, 0.2); color: #fde68a; border: 1px solid #f59e0b; font-weight: 600;">
                🔒 BLIND HUMAN REVIEW
              </span>
            </div>
            <div style="font-family: var(--font-mono); font-size: 0.85rem; color: var(--text-muted);">
              ${u.unit_id} • ⏱️ ${u.duration.toFixed(1)}s (${formatSeconds(u.start_time)} - ${formatSeconds(u.end_time)})
            </div>
          </div>

          <div class="card-transcript" style="font-size: 0.95rem; line-height: 1.45; margin: 10px 0; background: rgba(0,0,0,0.15); padding: 8px 12px; border-radius: 4px;">
            "${escapeHtml(u.text)}"
          </div>

          <!-- Playback Actions (Composed on Virtual Rough Cut) -->
          <div style="display: flex; justify-content: space-between; align-items: center; margin-top: 10px; flex-wrap: wrap; gap: 8px;">
            <div style="display: flex; gap: 6px; flex-wrap: wrap;">
              <button class="btn btn-secondary btn-sm btn-trim-preview-with" data-start="${u.start_time}" data-end="${u.end_time}">
                ▶ COM TRECHO (${u.duration.toFixed(0)}s)
              </button>
              <button class="btn btn-secondary btn-sm btn-trim-preview-without" style="border-color: #38bdf8; color: #38bdf8;">
                ⏭️ SEM TRECHO (A/B)
              </button>
              ${shortenBtnHtml}
            </div>

            <!-- Blind Decision Buttons -->
            <div style="display: flex; gap: 6px; align-items: center; flex-wrap: wrap;" class="trim-decision-group" data-unit="${u.unit_id}">
              <button class="btn btn-secondary btn-sm btn-trim-dec" data-dec="KEEP" title="Manter bloco integralmente" style="padding: 4px 10px;">✅ KEEP</button>
              <button class="btn btn-secondary btn-sm btn-trim-shorten-trigger" style="padding: 4px 10px; border-color: #f59e0b; color: #fde68a;">✂️ SHORTEN</button>
              <button class="btn btn-secondary btn-sm btn-trim-dec" data-dec="REMOVE" title="Remover bloco na edição humana" style="padding: 4px 10px;">🗑️ REMOVE</button>
              <button class="btn btn-secondary btn-sm btn-trim-dec" data-dec="UNSURE" title="Dúvida / Revisar depois" style="padding: 4px 8px;">❓</button>
            </div>
          </div>

          <!-- Inline SHORTEN Mode Selector (Hidden by default) -->
          <div class="shorten-subpanel" style="display: none; margin-top: 10px; padding: 10px; background: rgba(245, 158, 11, 0.1); border-left: 3px solid #f59e0b; border-radius: 4px;">
            <div style="font-size: 0.82rem; color: #fde68a; margin-bottom: 8px; font-weight: 600;">Defina o modo de encurtamento:</div>
            <div style="display: flex; gap: 8px; flex-wrap: wrap; align-items: center;">
              <button class="btn btn-secondary btn-sm btn-shorten-suggested" style="padding: 4px 8px; border-color: #34d399; color: #34d399;">
                ✂️ SHORTEN_AS_SUGGESTED (Aceitar cauda sugerida)
              </button>
              <button class="btn btn-secondary btn-sm btn-shorten-adjust-toggle" style="padding: 4px 8px; border-color: #60a5fa; color: #60a5fa;">
                ⚙️ SHORTEN_ADJUST (Ajustar manual)
              </button>
            </div>
            <div class="shorten-adjust-inputs" style="display: none; margin-top: 8px; gap: 8px; align-items: center; flex-wrap: wrap;">
              <span style="font-size: 0.8rem; color: #cbd5e1;">Início corte:</span>
              <input type="number" step="0.1" class="input-adj-start" value="${u.optional_spans && u.optional_spans[0] ? u.optional_spans[0].start_time : u.start_time}" style="width: 80px; padding: 2px 6px; background: #1e293b; color: white; border: 1px solid #475569; border-radius: 3px;" />
              <span style="font-size: 0.8rem; color: #cbd5e1;">Fim corte:</span>
              <input type="number" step="0.1" class="input-adj-end" value="${u.optional_spans && u.optional_spans[0] ? u.optional_spans[0].end_time : u.end_time}" style="width: 80px; padding: 2px 6px; background: #1e293b; color: white; border: 1px solid #475569; border-radius: 3px;" />
              <button class="btn btn-primary btn-sm btn-shorten-save-adj" style="padding: 3px 8px; font-size: 0.78rem;">Salvar Ajuste</button>
            </div>
          </div>
        `;
      } else {
        // --- REVEALED STATE (Model rationale unveiled after human decision or in ALL view) ---
        let flagsHtml = "";
        if (u.review_flags && u.review_flags.includes("POSSIBLE_LONG_RANGE_CALLBACK")) {
          flagsHtml = `
            <div style="margin: 6px 0; padding: 6px 10px; background: rgba(245, 158, 11, 0.15); border-left: 3px solid #f59e0b; border-radius: 4px; font-size: 0.82rem; color: #fde68a;">
              <strong>🔗 POSSIBLE_LONG_RANGE_CALLBACK:</strong> ${escapeHtml(u.review_note || '')}
            </div>
          `;
        } else if (u.review_note) {
          flagsHtml = `
            <div style="margin: 6px 0; padding: 4px 8px; background: rgba(255, 255, 255, 0.05); border-left: 2px solid #94a3b8; border-radius: 3px; font-size: 0.78rem; color: #cbd5e1;">
              ℹ️ ${escapeHtml(u.review_note)}
            </div>
          `;
        }

        const decData = revealedDecisions[u.unit_id] || {};
        const recordedDec = decData.decision || "Decisão Registrada";
        const recordedMode = decData.decision_mode || "";

        card.innerHTML = `
          <div class="card-header">
            <div class="card-badges">
              ${catBadgeHtml}
              <span class="badge ${recBadgeClass}">${escapeHtml(u.recommendation)}</span>
              <span class="badge badge-claim-type">${escapeHtml(u.semantic_role)}</span>
              <span class="badge" style="background: rgba(255,255,255,0.06); font-family: var(--font-mono); font-size: 0.75rem;">Score: ${scoreVal}</span>
              <span class="badge" style="background: rgba(255,255,255,0.06); font-size: 0.75rem;">Dano: ${escapeHtml(u.removal_damage)}</span>
            </div>
            <div style="font-family: var(--font-mono); font-size: 0.85rem; color: var(--text-muted);">
              ${u.unit_id} • ⏱️ ${u.duration.toFixed(1)}s (${formatSeconds(u.start_time)} - ${formatSeconds(u.end_time)})
            </div>
          </div>

          ${flagsHtml}

          <div class="card-transcript" style="font-size: 0.95rem; line-height: 1.45; margin: 8px 0;">
            "${escapeHtml(u.text)}"
          </div>

          <!-- Unveiled Editorial Conflict Box -->
          <div style="background: rgba(0,0,0,0.25); border-radius: 4px; padding: 10px 12px; margin: 8px 0; font-size: 0.84rem; display: flex; flex-direction: column; gap: 4px; border-left: 3px solid #3b82f6;">
            <div><strong style="color: #f87171;">WHY_REMOVE:</strong> <span style="color: #cbd5e1;">${escapeHtml(u.why_remove)}</span></div>
            <div><strong style="color: #34d399;">WHY_KEEP:</strong> <span style="color: #cbd5e1;">${escapeHtml(u.why_keep)}</span></div>
            <div style="margin-top: 2px; padding-top: 4px; border-top: 1px dashed rgba(255,255,255,0.1);"><strong style="color: #60a5fa;">⚖️ CONFLITO:</strong> <span style="color: #e2e8f0; font-weight: 500;">${escapeHtml(u.editorial_conflict)}</span></div>
          </div>

          <!-- Confirmation of Human Decision -->
          <div style="margin: 8px 0; padding: 8px 12px; background: rgba(52, 211, 153, 0.1); border-left: 3px solid #34d399; border-radius: 4px; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px;">
            <div style="font-size: 0.85rem; color: #a7f3d0;">
              ✅ <strong>Sua Decisão Humana:</strong> <span class="badge badge-keep">${recordedDec}</span> ${recordedMode ? `<span style="font-size: 0.78rem; color: #cbd5e1;">(${recordedMode})</span>` : ''} <span style="font-size: 0.75rem; color: #94a3b8;">[was_blind: true]</span>
            </div>

            <!-- Optional Human Reason Tags -->
            <div style="display: flex; gap: 4px; align-items: center; flex-wrap: wrap;">
              <span style="font-size: 0.75rem; color: var(--text-muted);">Razão Opcional:</span>
              ${['PACING', 'REDUNDANCY', 'PERSONALITY', 'CLARITY', 'CALLBACK', 'HUMOR', 'OTHER'].map(r => `
                <button class="btn btn-secondary btn-sm btn-human-reason ${decData.human_reason === r ? 'btn-primary' : ''}" data-reason="${r}" style="font-size: 0.72rem; padding: 2px 6px;">
                  ${r}
                </button>
              `).join('')}
            </div>
          </div>

          <div style="display: flex; justify-content: space-between; align-items: center; margin-top: 10px; flex-wrap: wrap; gap: 8px;">
            <div style="display: flex; gap: 6px; flex-wrap: wrap;">
              <button class="btn btn-secondary btn-sm btn-trim-preview-with" data-start="${u.start_time}" data-end="${u.end_time}">
                ▶ COM TRECHO
              </button>
              <button class="btn btn-secondary btn-sm btn-trim-preview-without" style="border-color: #38bdf8; color: #38bdf8;">
                ⏭️ SEM TRECHO
              </button>
              ${shortenBtnHtml}
            </div>
          </div>
        `;
      }

      // Wire Playback Listeners
      const btnWith = card.querySelector(".btn-trim-preview-with");
      if (btnWith) {
        btnWith.addEventListener("click", () => {
          playPreviewWithUnit(u.start_time, u.end_time);
        });
      }

      const btnWithout = card.querySelector(".btn-trim-preview-without");
      if (btnWithout) {
        btnWithout.addEventListener("click", () => {
          const preSt = u.preview_info ? u.preview_info.pre_context_start : u.start_time - 5;
          const postEn = u.preview_info ? u.preview_info.post_context_end : u.end_time + 5;
          playPreviewWithoutUnit(preSt, u.start_time, u.end_time, postEn);
        });
      }

      const btnShorten = card.querySelector(".btn-trim-preview-shorten");
      if (btnShorten) {
        btnShorten.addEventListener("click", () => {
          const skips = (u.preview_info && u.preview_info.shorten_skip_intervals) ? u.preview_info.shorten_skip_intervals : [];
          playPreviewShorten(u.start_time, u.end_time, skips);
        });
      }

      // Save Blind Decision Helper
      const saveDecisionAndReveal = async (decision, mode, adjSpans = null) => {
        revealedDecisions[u.unit_id] = {
          decision: decision,
          decision_mode: mode,
          adjusted_spans: adjSpans,
          was_blind: true
        };

        try {
          const resp = await fetch("/api/editorial_trim/feedback", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              job_id: jobId,
              unit_id: u.unit_id,
              decision: decision,
              decision_mode: mode,
              was_blind: true,
              adjusted_spans: adjSpans,
              features: u.dimensions,
              system_recommendation: u.recommendation,
              removability_score: u.removability_score
            })
          });
          const resData = await resp.json();
          if (resData && resData.revealed_item) {
            Object.assign(u, resData.revealed_item);
          }
          showToast(`Decisão [${decision}] salva às cegas para ${u.unit_id}! Análise do modelo revelada.`);
        } catch (e) {
          console.error("Erro ao salvar feedback:", e);
          showToast("Erro ao salvar decisão na memória.");
        }

        renderTrimCards(jobId);
      };

      // Wire Blind Decision Buttons
      const decButtons = card.querySelectorAll(".btn-trim-dec");
      decButtons.forEach(btn => {
        btn.addEventListener("click", () => {
          const dec = btn.dataset.dec;
          saveDecisionAndReveal(dec, "DIRECT");
        });
      });

      // Wire SHORTEN Subpanel Trigger
      const shortenTrigger = card.querySelector(".btn-trim-shorten-trigger");
      const shortenSubpanel = card.querySelector(".shorten-subpanel");
      if (shortenTrigger && shortenSubpanel) {
        shortenTrigger.addEventListener("click", () => {
          shortenSubpanel.style.display = (shortenSubpanel.style.display === "none") ? "block" : "none";
        });
      }

      const btnShortenSuggested = card.querySelector(".btn-shorten-suggested");
      if (btnShortenSuggested) {
        btnShortenSuggested.addEventListener("click", () => {
          saveDecisionAndReveal("SHORTEN", "SHORTEN_AS_SUGGESTED");
        });
      }

      const btnShortenAdjToggle = card.querySelector(".btn-shorten-adjust-toggle");
      const shortenAdjInputs = card.querySelector(".shorten-adjust-inputs");
      if (btnShortenAdjToggle && shortenAdjInputs) {
        btnShortenAdjToggle.addEventListener("click", () => {
          shortenAdjInputs.style.display = (shortenAdjInputs.style.display === "none") ? "flex" : "none";
        });
      }

      const btnSaveAdj = card.querySelector(".btn-shorten-save-adj");
      if (btnSaveAdj) {
        btnSaveAdj.addEventListener("click", () => {
          const stInput = card.querySelector(".input-adj-start");
          const enInput = card.querySelector(".input-adj-end");
          const adjStart = parseFloat(stInput ? stInput.value : u.start_time);
          const adjEnd = parseFloat(enInput ? enInput.value : u.end_time);
          const adj = [{ start: adjStart, end: adjEnd, reason: "Manual adjustment" }];
          saveDecisionAndReveal("SHORTEN", "SHORTEN_ADJUST", adj);
        });
      }

      // Wire Post-Reveal Human Reason Tags
      const reasonBtns = card.querySelectorAll(".btn-human-reason");
      reasonBtns.forEach(rBtn => {
        rBtn.addEventListener("click", async () => {
          const reasonVal = rBtn.dataset.reason;
          reasonBtns.forEach(b => b.classList.remove("btn-primary"));
          rBtn.classList.add("btn-primary");
          if (revealedDecisions[u.unit_id]) {
            revealedDecisions[u.unit_id].human_reason = reasonVal;
          }

          try {
            await fetch("/api/editorial_trim/feedback", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({
                job_id: jobId,
                unit_id: u.unit_id,
                decision: revealedDecisions[u.unit_id] ? revealedDecisions[u.unit_id].decision : "KEEP",
                decision_mode: revealedDecisions[u.unit_id] ? revealedDecisions[u.unit_id].decision_mode : "DIRECT",
                was_blind: true,
                human_reason: reasonVal,
                system_recommendation: u.recommendation,
                removability_score: u.removability_score
              })
            });
            showToast(`Razão humana [${reasonVal}] salva para ${u.unit_id}`);
          } catch (e) {
            console.error("Erro ao atualizar razão:", e);
          }
        });
      });

      container.appendChild(card);
    });
  }

  // 1. Flags Tab (Sorted by HIGH, MEDIUM, LOW)
  function renderFlagsTab(flags) {
    const container = document.getElementById("flags-list");
    container.innerHTML = "";

    const riskWeight = { HIGH: 3, MEDIUM: 2, LOW: 1 };
    const sorted = [...flags].sort((a, b) => (riskWeight[b.risk_level] || 0) - (riskWeight[a.risk_level] || 0));

    if (sorted.length === 0) {
      container.innerHTML = '<div style="color: var(--text-muted); padding: 20px;">Nenhum risco detectado. Conteúdo pronto para publicação!</div>';
      return;
    }

    sorted.forEach((flag) => {
      const card = document.createElement("div");
      card.className = "item-card";

      const saferHtml = flag.optional_safer_wording
        ? `<div class="safer-wording-box">
             <strong>Sugestão de Redação Mais Segura:</strong><br>
             "${escapeHtml(flag.optional_safer_wording)}"
           </div>`
        : "";

      card.innerHTML = `
        <div class="card-header">
          <div class="card-badges">
            <span class="badge badge-risk-${flag.risk_level}">RISCO ${flag.risk_level}</span>
            <span class="badge badge-category">${flag.category}</span>
          </div>
          <button class="timecode-btn" data-time="${flag.start_time}">
            ▶ ${formatSeconds(flag.start_time)} - ${formatSeconds(flag.end_time)}
          </button>
        </div>
        <div class="card-transcript">"${escapeHtml(flag.transcript)}"</div>
        <div class="card-meta-line"><strong>Motivo:</strong> ${escapeHtml(flag.reason)}</div>
        <div class="card-meta-line"><strong>Ação Sugerida:</strong> ${escapeHtml(flag.suggested_action)}</div>
        ${saferHtml}
        <div class="card-actions">
          <button class="btn btn-secondary btn-override-flag" data-flag="${flag.flag_id}" data-action="KEEP">Manter Trecho (KEEP)</button>
          <button class="btn btn-danger btn-override-flag" data-flag="${flag.flag_id}" data-action="CUT">Cortar Trecho (CUT)</button>
        </div>
      `;

      container.appendChild(card);
    });

    // Attach listeners
    container.querySelectorAll(".timecode-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const t = parseFloat(btn.dataset.time);
        seekAndPlay(t);
      });
    });

    container.querySelectorAll(".btn-override-flag").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const flagId = btn.dataset.flag;
        const action = btn.dataset.action;
        await sendOverride({ flag_id: flagId, action });
      });
    });
  }

  // 2. Auto-Cuts Tab with 4 Human Actions
  function renderAutoCutsTab(autoCuts) {
    const container = document.getElementById("cuts-list");
    container.innerHTML = "";

    if (autoCuts.length === 0) {
      container.innerHTML = '<div style="color: var(--text-muted); padding: 20px;">Nenhum corte mecânico automático pendente.</div>';
      return;
    }

    autoCuts.forEach((cut) => {
      const card = document.createElement("div");
      card.className = "item-card";

      card.innerHTML = `
        <div class="card-header">
          <div class="card-badges">
            <span class="badge badge-cut">CORTE SUGERIDO (-${cut.duration}s)</span>
            <span class="badge ${cut.rule && (cut.rule.startsWith('RETAKE') || cut.rule.startsWith('INTENTIONAL') || cut.rule.startsWith('SEMANTIC')) ? 'badge-' + cut.rule : 'badge-category'}">${cut.rule || 'MECÂNICO'}</span>
          </div>
          <button class="timecode-btn" data-time="${cut.start_time}">
            ▶ ${formatSeconds(cut.start_time)} - ${formatSeconds(cut.end_time)}
          </button>
        </div>
        <div class="card-transcript">"${escapeHtml(cut.transcript)}"</div>
        <div class="card-meta-line"><strong>Justificativa do Algoritmo:</strong> ${escapeHtml(cut.reason)}</div>
        <div class="card-actions" style="display: flex; gap: 8px; flex-wrap: wrap;">
          <button class="btn btn-success btn-action-cut" data-seg="${cut.segment_id}" data-action="KEEP">
            Manter (KEEP)
          </button>
          <button class="btn btn-danger btn-action-cut" data-seg="${cut.segment_id}" data-action="CUT">
            Confirmar Corte (CUT)
          </button>
          <button class="btn btn-primary btn-action-cut" data-seg="${cut.segment_id}" data-action="CREATIVE_PAUSE">
            Pausa Criativa (CREATIVE_PAUSE)
          </button>
          <button class="btn btn-secondary btn-action-cut" data-seg="${cut.segment_id}" data-action="WRONG_DETECTION">
            Falso Positivo (WRONG_DETECTION)
          </button>
        </div>
      `;

      container.appendChild(card);
    });

    container.querySelectorAll(".timecode-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        seekAndPlay(parseFloat(btn.dataset.time));
      });
    });

    container.querySelectorAll(".btn-action-cut").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const segId = parseInt(btn.dataset.seg, 10);
        const action = btn.dataset.action;
        let reason = null;
        if (action === "CREATIVE_PAUSE") {
          reason = prompt("Motivo da pausa criativa (opcional, ex: silêncio cômico, suspense):") || "Pausa criativa validada pelo editor";
        } else if (action === "WRONG_DETECTION") {
          reason = prompt("Por que foi um falso positivo? (opcional):") || "Falso positivo descartado pelo editor";
        }
        await sendOverride({ segment_id: segId, action, reason });
      });
    });
  }

  // 2.5. Silences Tab (Conservative Silence Compression)
  function renderSilencesTab(silences) {
    const container = document.getElementById("silences-list");
    if (!container) return;
    container.innerHTML = "";

    if (!silences || silences.length === 0) {
      container.innerHTML = '<div style="color: var(--text-muted); padding: 20px; text-align: center;">Nenhum intervalo de silêncio relevante detectado.</div>';
      return;
    }

    silences.forEach((silence) => {
      const card = document.createElement("div");
      card.className = "item-card";

      let badgeClass = "badge-silence-candidate";
      let categoryLabel = "CANDIDATO A COMPRESSÃO";

      if (silence.category === "CREATIVE_PAUSE") {
        badgeClass = "badge-keep";
        categoryLabel = "PAUSA CRIATIVA (PROTEGIDA)";
      } else if (silence.category === "RETAKE_SILENCE") {
        badgeClass = "badge-cut";
        categoryLabel = "SILÊNCIO DE RETAKE";
      } else if (silence.category === "POSSIBLE_SILENCE_CUT") {
        badgeClass = "badge-risk-MEDIUM";
        categoryLabel = "PAUSA NATURAL (KEEP)";
      }

      const isCompressed = silence.status === "COMPRESS";
      const suggText = silence.suggested_action === "COMPRESS" 
        ? `Comprimir para ~${silence.suggested_duration}s` 
        : `Manter (${silence.original_duration}s)`;

      card.innerHTML = `
        <div class="card-header">
          <div class="card-badges">
            <span class="badge ${badgeClass}">${categoryLabel}</span>
            <span class="badge badge-category">Original: ${silence.original_duration}s</span>
            <span class="badge ${isCompressed ? 'badge-cut' : 'badge-keep'}">
              ${isCompressed ? `COMPRIMIDO (~${silence.suggested_duration}s)` : suggText}
            </span>
          </div>
          <button class="timecode-btn" data-time="${silence.start_time}">
            ▶ ${formatSeconds(silence.start_time)} - ${formatSeconds(silence.end_time)}
          </button>
        </div>
        <div class="card-transcript" style="font-size: 0.9rem; color: var(--text-muted); line-height: 1.4;">
          <strong>Contexto:</strong> "...${escapeHtml(silence.prev_transcript ? silence.prev_transcript.slice(-45) : 'Início do vídeo')}" 
          <span style="display: inline-block; background: rgba(245, 158, 11, 0.2); color: #fbbf24; padding: 1px 6px; border-radius: 4px; font-weight: 700; margin: 0 4px;">
            🔇 ${silence.original_duration}s
          </span> 
          "${escapeHtml(silence.next_transcript ? silence.next_transcript.slice(0, 45) : 'Fim do vídeo')}..."
        </div>
        <div class="card-meta-line" style="margin-top: 6px;">
          <strong>Justificativa do Algoritmo:</strong> ${escapeHtml(silence.reason)}
        </div>
        <div class="card-meta-line" style="margin-top: 4px; font-size: 0.85rem;">
          <strong>Status Atual:</strong> 
          <span class="badge ${isCompressed ? 'badge-cut' : 'badge-keep'}">
            ${isCompressed ? 'COMPRIMIR (APROVADO)' : 'MANTER (KEEP)'}
          </span>
          ${silence.cut_start_time ? ` &bull; <em>Corte proposto: ${formatSeconds(silence.cut_start_time)} até ${formatSeconds(silence.cut_end_time)} (-${silence.time_saved_if_compressed}s)</em>` : ''}
        </div>
        <div class="card-actions" style="display: flex; gap: 8px; flex-wrap: wrap; margin-top: 10px;">
          <button class="btn btn-secondary btn-action-silence" data-id="${silence.id}" data-action="KEEP">
            Manter (KEEP)
          </button>
          <button class="btn btn-danger btn-action-silence" data-id="${silence.id}" data-action="COMPRESS">
            Comprimir (COMPRESS)
          </button>
          <button class="btn btn-primary btn-action-silence" data-id="${silence.id}" data-action="CREATIVE_PAUSE">
            Pausa Criativa (CREATIVE_PAUSE)
          </button>
          <button class="btn btn-secondary btn-action-silence" data-id="${silence.id}" data-action="WRONG_DETECTION">
            Falso Positivo (WRONG_DETECTION)
          </button>
        </div>
      `;

      container.appendChild(card);
    });

    container.querySelectorAll(".timecode-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        seekAndPlay(parseFloat(btn.dataset.time));
      });
    });

    container.querySelectorAll(".btn-action-silence").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const silId = parseInt(btn.dataset.id, 10);
        const action = btn.dataset.action;
        let reason = null;
        if (action === "CREATIVE_PAUSE") {
          reason = prompt("Motivo da pausa criativa (opcional, ex: silêncio cômico, suspense):") || "Pausa criativa validada pelo editor";
        } else if (action === "WRONG_DETECTION") {
          reason = prompt("Por que foi um falso positivo? (opcional):") || "Falso positivo descartado pelo editor";
        }
        await sendOverride({ silence_id: silId, action, reason });
      });
    });
  }

  // 3. Full Transcript Tab

  function renderFullTranscriptTab(segments) {
    const container = document.getElementById("full-list");
    container.innerHTML = "";

    segments.forEach((seg) => {
      const card = document.createElement("div");
      card.className = "item-card";
      const isCut = seg.status === "CUT_AUTO";

      card.innerHTML = `
        <div class="card-header">
          <div class="card-badges">
            <span class="badge ${isCut ? 'badge-cut' : 'badge-keep'}">${seg.status}</span>
            <span class="badge badge-category">#${seg.id}</span>
          </div>
          <button class="timecode-btn" data-time="${seg.start_time}">
            ▶ ${formatSeconds(seg.start_time)} - ${formatSeconds(seg.end_time)}
          </button>
        </div>
        <div class="card-transcript" style="${isCut ? 'opacity: 0.6; text-decoration: line-through;' : ''}">
          "${escapeHtml(seg.transcript)}"
        </div>
        <div class="card-actions">
          <button class="btn ${isCut ? 'btn-success' : 'btn-danger'} btn-toggle-seg" data-seg="${seg.id}" data-action="${isCut ? 'KEEP' : 'CUT'}">
            ${isCut ? 'Restaurar para KEEP' : 'Cortar este Trecho'}
          </button>
        </div>
      `;

      container.appendChild(card);
    });

    container.querySelectorAll(".timecode-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        seekAndPlay(parseFloat(btn.dataset.time));
      });
    });

    container.querySelectorAll(".btn-toggle-seg").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const segId = parseInt(btn.dataset.seg, 10);
        const action = btn.dataset.action;
        await sendOverride({ segment_id: segId, action });
      });
    });
  }

  // Send override to API (with optimistic concurrency and revision tracking)
  async function sendOverride(payload) {
    const activeJob = currentJobId || (projectData && projectData.job_id);
    if (!activeJob) {
      showToast("Nenhum job ativo selecionado.");
      return;
    }
    payload.job_id = activeJob;
    payload.expected_revision = currentRevision;

    if (payload.segment_id && projectData && projectData.segments) {
      const seg = projectData.segments.find(s => s.id === payload.segment_id);
      if (seg) seg.status = payload.action;
    }
    if (payload.silence_id && projectData && projectData.silences) {
      const sil = projectData.silences.find(s => s.id === payload.silence_id);
      if (sil) sil.status = payload.action;
    }
    calculateVirtualTimeline();
    renderUI();

    try {
      const res = await fetch("/api/project/override", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });
      if (res.status === 409) {
        showToast("⚠️ Conflito de edição simultânea detectado! Recarregando projeto...");
        await loadProject();
        return;
      }
      if (!res.ok) throw new Error("Erro ao salvar decisão.");
      const data = await res.json();
      if (data.decision_revision !== undefined) {
        currentRevision = data.decision_revision;
      }
      if (projectData && data.render_status) {
        projectData.render_status = data.render_status;
        renderUI();
      }
      showToast("Decisão atualizada na timeline virtual!");
    } catch (err) {
      console.error(err);
      showToast("Falha ao salvar decisão no servidor.");
      await loadProject();
    }
  }

  // Render Rough Cut Action
  renderBtn.addEventListener("click", async () => {
    const curV = (projectData && projectData.active_version) || 0;
    const nextVer = curV + 1;
    if (!confirm(`Deseja renderizar o Rough Cut final aprovado (v${nextVer}) via FFmpeg NVENC?`)) {
      return;
    }

    const activeJob = currentJobId || (projectData && projectData.job_id);
    if (!activeJob) {
      alert("Nenhum job ativo selecionado para renderização.");
      return;
    }

    renderBtn.disabled = true;
    renderBtn.textContent = `⏳ Renderizando v${nextVer}...`;
    showToast(`Renderizando Rough Cut v${nextVer} via FFmpeg NVENC. Aguarde...`, 6000);

    try {
      const renderPayload = { job_id: activeJob };
      const res = await fetch("/api/render", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(renderPayload)
      });

      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Erro na renderização.");

      showToast(`Rough cut v${data.version} renderizado com sucesso!`, 8000);
      await loadProject();
      updatePlayerSource("rendered");
    } catch (err) {
      console.error(err);
      alert("Falha na renderização: " + err.message);
    } finally {
      renderBtn.disabled = false;
      const curV = (projectData && projectData.active_version) || 1;
      renderBtn.textContent = `🎬 Renderizar Novamente (v${curV + 1})`;
    }
  });


  // Video player controls
  function seekAndPlay(time) {
    video.currentTime = Math.max(0, time);
    video.play();
  }

  // Fast animation loop for responsive frame-accurate virtual skipping
  let animFrameId = null;
  function playbackLoop() {
    if (!video.paused && !video.ended) {
      checkVirtualSkip();
      updateTimeDisplay();
      animFrameId = requestAnimationFrame(playbackLoop);
    }
  }

  video.addEventListener("play", () => {
    if (animFrameId) cancelAnimationFrame(animFrameId);
    animFrameId = requestAnimationFrame(playbackLoop);
  });
  video.addEventListener("pause", () => {
    if (animFrameId) cancelAnimationFrame(animFrameId);
    updateTimeDisplay();
  });
  video.addEventListener("timeupdate", () => {
    checkVirtualSkip();
    updateTimeDisplay();
  });
  video.addEventListener("seeked", () => {
    checkVirtualSkip();
    updateTimeDisplay();
  });

  document.querySelectorAll(".btn-speed").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".btn-speed").forEach(b => b.classList.remove("btn-primary"));
      btn.classList.add("btn-primary");
      video.playbackRate = parseFloat(btn.dataset.speed);
    });
  });

  document.getElementById("btn-skip-back").addEventListener("click", () => {
    video.currentTime = Math.max(0, video.currentTime - 2.0);
  });

  document.getElementById("btn-skip-fwd").addEventListener("click", () => {
    video.currentTime = Math.min(video.duration || 0, video.currentTime + 2.0);
  });

  // Tab switching
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tab-btn").forEach(b => b.classList.remove("active"));
      document.querySelectorAll(".tab-pane").forEach(p => p.classList.remove("active"));

      btn.classList.add("active");
      const targetPane = document.getElementById(btn.dataset.tab);
      if (targetPane) targetPane.classList.add("active");
    });
  });

  // Markers implementation
  async function saveMarkersToBackend() {
    if (!currentJobId) return;
    try {
      await fetch(`/api/jobs/${encodeURIComponent(currentJobId)}/markers`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ markers: markersList })
      });
    } catch (err) {
      console.error("Erro ao salvar marcadores:", err);
    }
  }

  function addMarkerAtCurrentTime() {
    const sTime = Math.round(video.currentTime * 100) / 100;
    const rTime = Math.round(sourceToVirtual(sTime) * 100) / 100;

    let context = "";
    if (projectData && projectData.segments) {
      for (const seg of projectData.segments) {
        if (sTime >= seg.start_time - 0.5 && sTime <= seg.end_time + 0.5) {
          context = seg.transcript;
          break;
        }
      }
    }
    if (!context) context = `Ponto em ${formatSeconds(rTime)} do rough cut`;

    const marker = {
      id: "m_" + Date.now(),
      source_time: sTime,
      rough_time: rTime,
      context: context,
      created_at: new Date().toLocaleTimeString("pt-BR")
    };

    if (!markersList) markersList = [];
    markersList.push(marker);

    renderMarkersTab();
    saveMarkersToBackend();
    showToast(`📌 Marcador adicionado em ${formatSeconds(rTime)} rough!`);
  }

  function renderMarkersTab() {
    const container = document.getElementById("markers-list");
    const countBadge = document.getElementById("tab-markers-count");
    if (countBadge) countBadge.textContent = markersList.length;
    updateScrubberMarkers();
    if (!container) return;

    if (!markersList || markersList.length === 0) {
      container.innerHTML = `
        <div style="color: var(--text-muted); padding: 40px 20px; text-align: center;">
          <div style="font-size: 2.2rem; margin-bottom: 8px;">📌</div>
          <h3 style="color: #fff; margin-bottom: 6px;">Nenhum marcador criado</h3>
          <p style="font-size: 0.88rem;">Pressione a tecla <kbd style="color: var(--accent-yellow); font-weight: 700; background: var(--bg-card); padding: 2px 6px; border: 1px solid var(--border-color); border-radius: 3px;">M</kbd> durante o playback para marcar pontos de atenção que exigem revisão.</p>
        </div>
      `;
      return;
    }

    container.innerHTML = "";
    markersList.forEach((m, idx) => {
      const card = document.createElement("div");
      card.className = "decision-card";
      card.innerHTML = `
        <div class="card-header">
          <div class="card-time">
            <span class="badge" style="background: rgba(245, 158, 11, 0.2); color: var(--accent-yellow); border: 1px solid rgba(245, 158, 11, 0.4);">
              📌 MARCADOR #${idx + 1}
            </span>
            <span style="font-family: var(--font-mono); font-size: 0.9rem; color: #fff; margin-left: 8px;">
              ${formatSeconds(m.rough_time)} rough <span style="color: var(--text-muted); font-size: 0.8rem;">(${formatSeconds(m.source_time)} source)</span>
            </span>
          </div>
          <span style="font-size: 0.75rem; color: var(--text-muted);">🕒 ${m.created_at || ""}</span>
        </div>
        <div class="card-body">
          <div class="card-transcript">"${escapeHtml(m.context)}"</div>
        </div>
        <div class="card-actions">
          <button class="btn btn-primary btn-sm btn-seek-marker" data-time="${m.source_time}">
            ▶ Pular para este ponto
          </button>
          <button class="btn btn-secondary btn-sm btn-delete-marker" data-id="${m.id}" style="color: var(--accent-red);">
            🗑️ Excluir
          </button>
        </div>
      `;

      card.querySelector(".btn-seek-marker").addEventListener("click", () => {
        seekAndPlay(m.source_time);
      });
      card.querySelector(".btn-delete-marker").addEventListener("click", () => {
        markersList = markersList.filter(item => item.id !== m.id);
        renderMarkersTab();
        saveMarkersToBackend();
        showToast("Marcador removido.");
      });

      container.appendChild(card);
    });
  }

  window.addEventListener("keydown", (e) => {
    if (e.target.tagName === "INPUT" || e.target.tagName === "TEXTAREA") return;
    if (e.key === "m" || e.key === "M") {
      e.preventDefault();
      addMarkerAtCurrentTime();
    }
  });

  const btnAddMarkerNow = document.getElementById("btn-add-marker-now");
  if (btnAddMarkerNow) {
    btnAddMarkerNow.addEventListener("click", () => addMarkerAtCurrentTime());
  }

  function escapeHtml(str) {
    if (!str) return "";
    return str
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#039;");
  }

  // Initial load
  loadProject();
});
