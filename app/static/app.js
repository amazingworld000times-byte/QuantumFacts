let STATE = { settings: {}, anchors: [], jobs: [], youtube: {}, git: {}, env_keys: {} };

function showToast(msg, ok = true) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.className = `fixed bottom-5 right-5 z-50 max-w-md rounded-xl px-4 py-3 text-sm font-medium shadow-2xl ${
    ok ? "bg-emerald-600 text-white" : "bg-red-600 text-white"
  }`;
  el.classList.remove("hidden");
  clearTimeout(window.__toastTimer);
  window.__toastTimer = setTimeout(() => el.classList.add("hidden"), 4500);
}

async function api(url, opts = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
    ...opts,
  });
  if (res.status === 401) {
    window.location.href = "/login";
    return null;
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || data.output || `HTTP ${res.status}`);
  return data;
}

function escapeHtml(s) {
  return String(s || "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function switchTab(tabName) {
  document.querySelectorAll(".tab-btn").forEach((b) => b.classList.toggle("active", b.dataset.tab === tabName));
  document.querySelectorAll(".tab-panel").forEach((p) => p.classList.toggle("hidden", p.id !== `tab-${tabName}`));
}

function statusBadge(status) {
  const s = (status || "").toLowerCase();
  let cls = "badge-info";
  if (s === "completed") cls = "badge-ok";
  else if (s === "failed") cls = "badge-err";
  else if (s.includes("dispatch") || s.includes("running") || s.includes("render")) cls = "badge-warn";
  return `<span class="inline-flex px-2.5 py-0.5 rounded-full text-xs font-semibold ${cls}">${escapeHtml(status)}</span>`;
}

function renderOverview() {
  const { settings, anchors, jobs, scheduler, disk, git, youtube, env_keys } = STATE;
  const activeVoice = anchors.find((a) => a.id === settings.selected_anchor_id) || anchors[0];

  document.getElementById("stat-scheduler").innerHTML = scheduler.enabled
    ? `<span class="text-emerald-400">Active</span> <span class="text-xs font-mono text-slate-400">(${escapeHtml(scheduler.cron)})</span>`
    : `<span class="text-amber-400">Paused</span>`;
  document.getElementById("stat-next-run").textContent = scheduler.next_run
    ? `Next run: ${new Date(scheduler.next_run).toLocaleString()}`
    : "Enable auto-schedule in Tab 3";

  document.getElementById("stat-anchor").textContent = activeVoice ? activeVoice.name : "—";
  const cmLabel = settings.content_mode === "world_amazing_comic" ? "World Comic" : "POV Life & Finance";
  document.getElementById("stat-mode").textContent = `${cmLabel} • ${settings.video_mode} • Zero Anchor Photo`;

  document.getElementById("stat-youtube").innerHTML = youtube.connected
    ? `<span class="text-emerald-400">${escapeHtml(youtube.channel_title)}</span>`
    : `<span class="text-amber-400">Not Connected</span>`;
  document.getElementById("stat-privacy").textContent = `Privacy: ${settings.youtube_privacy} • AI tag: ${settings.contains_synthetic_media ? "ON" : "OFF"}`;

  document.getElementById("stat-disk").textContent = `${disk.free_gb} GB free / ${disk.total_gb} GB (${disk.used_percent}% used)`;

  const gitBadge = document.getElementById("hdr-git-badge");
  gitBadge.textContent = git.is_git_repo
    ? `${git.branch}@${git.commit}${git.behind_count > 0 ? ` (${git.behind_count} behind)` : " (up-to-date)"}`
    : "git: local";

  const hdrPullBtn = document.getElementById("btn-hdr-git-pull");
  if (hdrPullBtn) {
    if (git.behind_count > 0) {
      hdrPullBtn.textContent = `⬇️ Update Available (${git.behind_count})`;
      hdrPullBtn.classList.add("animate-pulse");
    } else {
      hdrPullBtn.textContent = "⬇️ Update from GitHub";
      hdrPullBtn.classList.remove("animate-pulse");
    }
  }

  // Quick-run dropdowns
  document.getElementById("run-content-mode").value = settings.content_mode || "pov_life_finance";
  document.getElementById("run-video-mode").value = settings.video_mode || "both";
  document.getElementById("run-backend").value = settings.execution_backend || "github_actions";
  const anchorSelect = document.getElementById("run-anchor-id");
  anchorSelect.innerHTML = anchors
    .map((a) => `<option value="${escapeHtml(a.id)}" ${a.id === settings.selected_anchor_id ? "selected" : ""}>${escapeHtml(a.name)}</option>`)
    .join("");

  // Jobs table
  const tbody = document.getElementById("jobs-tbody");
  if (!jobs.length) {
    tbody.innerHTML = `<tr><td colspan="7" class="py-6 text-center text-slate-400">No jobs yet. Click "Generate 2D Comic Video" above to test!</td></tr>`;
  } else {
    tbody.innerHTML = jobs
      .map((j) => {
        const links = [];
        if (j.youtube_long_url) links.push(`<a href="${escapeHtml(j.youtube_long_url)}" target="_blank" class="text-purple-400 hover:underline font-medium">Long 16:9</a>`);
        if (j.youtube_short_url) links.push(`<a href="${escapeHtml(j.youtube_short_url)}" target="_blank" class="text-pink-400 hover:underline font-medium">Short 9:16</a>`);
        if (j.github_run_url) {
          if (j.dry_run && j.status === "completed") {
            links.push(`<a href="${escapeHtml(j.github_run_url)}#artifacts" target="_blank" class="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-md bg-amber-500/20 text-amber-300 border border-amber-500/40 hover:bg-amber-500/30 font-semibold">📥 Preview Video (GitHub)</a>`);
          } else {
            links.push(`<a href="${escapeHtml(j.github_run_url)}" target="_blank" class="text-sky-400 hover:underline">GH Run</a>`);
          }
        }
        const cleanupBadge = j.source_deleted
          ? `<span class="text-xs text-emerald-400">Deleted (${j.freed_mb} MB)</span>`
          : `<span class="text-xs text-slate-500">—</span>`;
        return `
          <tr class="hover:bg-slate-800/30">
            <td class="py-3 pr-3">
              <div class="font-mono text-xs text-slate-200">${escapeHtml(j.id)}</div>
              <div class="text-xs text-slate-500">${new Date(j.created_at).toLocaleString()}</div>
            </td>
            <td class="py-3 pr-3">${statusBadge(j.status)} ${j.dry_run ? '<span class="text-[10px] px-1.5 py-0.5 rounded bg-slate-800 text-amber-300 ml-1">DRY</span>' : ""}</td>
            <td class="py-3 pr-3 text-xs">
              <div class="text-slate-200 font-medium">${escapeHtml(j.video_mode)} (${escapeHtml(j.backend)})</div>
              <div class="text-slate-400">${escapeHtml(j.anchor_id)}</div>
            </td>
            <td class="py-3 pr-3 max-w-xs truncate text-xs text-slate-300" title="${escapeHtml(j.story_title || j.custom_topic)}">${escapeHtml(j.story_title || j.custom_topic || "Auto-discovering...")}</td>
            <td class="py-3 pr-3 text-xs space-x-2">${links.join(" ") || '<span class="text-slate-500">—</span>'}</td>
            <td class="py-3 pr-3">${cleanupBadge}</td>
            <td class="py-3"><button onclick="viewJobLogs('${escapeHtml(j.id)}')" class="text-xs px-2.5 py-1 rounded-lg border border-slate-700 hover:bg-slate-800">View</button></td>
          </tr>`;
      })
      .join("");
  }

  // Env keys badges
  const envWrap = document.getElementById("env-keys-badges");
  envWrap.innerHTML = Object.entries(env_keys || {})
    .map(([k, ok]) => `<span class="text-xs px-2.5 py-1 rounded-full ${ok ? "badge-ok" : "badge-warn"}">${ok ? "✓" : "○"} ${escapeHtml(k)}</span>`)
    .join("");
}

let ACTIVE_AUDIO = null;
let ACTIVE_BTN = null;
function playVoiceSample(url, btnEl) {
  if (ACTIVE_AUDIO) {
    ACTIVE_AUDIO.pause();
    ACTIVE_AUDIO = null;
    if (ACTIVE_BTN) ACTIVE_BTN.textContent = "🔊 Play Tamil Voice Sample";
  }
  const audio = new Audio(url);
  ACTIVE_AUDIO = audio;
  ACTIVE_BTN = btnEl;
  btnEl.textContent = "🔊 Playing Deep Bass Sample...";
  audio.onended = () => {
    btnEl.textContent = "🔊 Play Tamil Voice Sample";
    ACTIVE_AUDIO = null;
  };
  audio.onerror = () => {
    btnEl.textContent = "🔊 Play Tamil Voice Sample";
    showToast("Voice sample unavailable.", false);
  };
  audio.play().catch(() => {
    btnEl.textContent = "🔊 Play Tamil Voice Sample";
  });
}

function renderVoiceModels() {
  const { anchors, settings } = STATE;
  const grid = document.getElementById("anchors-grid");
  grid.innerHTML = anchors
    .map((a) => {
      const selected = a.id === settings.selected_anchor_id;
      const isMale = (a.gender || "male").toLowerCase() === "male";
      const bassDb = Number(a.bass_boost_db ?? 7);
      const accent = a.accent_color || "#f5d033";
      return `
        <div class="anchor-card glass-card rounded-2xl p-5 flex flex-col justify-between gap-4 border-l-4 ${selected ? "selected ring-1 ring-amber-400/50" : ""}" style="border-left-color:${escapeHtml(accent)}">
          <div class="space-y-2.5">
            <div class="flex items-center justify-between gap-2">
              <span class="text-[11px] px-2.5 py-0.5 rounded-full font-bold tracking-wide ${isMale ? "bg-amber-500/20 text-amber-300 border border-amber-500/30" : "bg-purple-500/20 text-purple-300 border border-purple-500/30"}">
                🎙️ ${isMale ? "MALE • DEEP BASS" : "FEMALE • VOICE ONLY"} ${bassDb > 0 ? `+${bassDb}dB` : ""}
              </span>
              ${selected ? '<span class="text-[10px] px-2 py-0.5 rounded-full bg-emerald-600/95 text-white font-bold">✓ ACTIVE</span>' : ""}
            </div>

            <div>
              <h3 class="font-bold text-white text-base leading-snug">${escapeHtml(a.name)}</h3>
              <p class="text-xs text-slate-400 mt-1">${escapeHtml(a.tagline)}</p>
            </div>

            <div class="rounded-xl bg-slate-900/75 border border-slate-800 px-3 py-2 text-[11px] font-mono text-slate-300 flex flex-wrap gap-x-3 gap-y-1">
              <span>Gemini: <strong class="text-amber-300">${escapeHtml(a.gemini_voice || "Charon")}</strong></span>
              <span>Pitch: <strong>${escapeHtml(a.tts_pitch || "-8Hz")}</strong></span>
              <span>Rate: <strong>${escapeHtml(a.tts_rate || "+6%")}</strong></span>
            </div>

            ${
              a.voice_sample_url
                ? `<button type="button" onclick="playVoiceSample('${escapeHtml(a.voice_sample_url)}', this)" class="w-full py-2.5 px-3 rounded-xl bg-slate-900 hover:bg-amber-500 hover:text-slate-950 text-xs font-bold text-amber-300 border border-amber-500/35 transition">🔊 Play Tamil Voice Sample</button>`
                : `<div class="text-xs text-slate-500 italic py-1">Custom voice model (synthesized live during render)</div>`
            }
          </div>

          <div class="flex items-center justify-between pt-2 border-t border-slate-800/80">
            <button onclick="selectAnchor('${escapeHtml(a.id)}')" class="px-3.5 py-1.5 rounded-lg text-xs font-bold ${
              selected ? "bg-emerald-600/20 text-emerald-300 border border-emerald-500/40" : "bg-amber-500 hover:bg-amber-400 text-slate-950"
            }">${selected ? "Active Default" : "Use This Voice"}</button>
            <div class="flex gap-2">
              <button onclick="openAnchorEditor('${escapeHtml(a.id)}')" class="px-3 py-1.5 rounded-lg border border-slate-700 hover:bg-slate-800 text-xs">Customize</button>
              ${!a.is_builtin ? `<button onclick="removeAnchor('${escapeHtml(a.id)}')" class="px-3 py-1.5 rounded-lg border border-red-800 text-red-400 hover:bg-red-950 text-xs">Delete</button>` : ""}
            </div>
          </div>
        </div>`;
    })
    .join("");
}

function renderSettingsForms() {
  const s = STATE.settings;
  document.getElementById("set-scheduler-enabled").checked = !!s.scheduler_enabled;
  document.getElementById("set-schedule-preset").value = s.schedule_preset || "every_2_days";
  document.getElementById("set-schedule-cron").value = s.schedule_cron || "0 18 */2 * *";
  document.getElementById("set-schedule-tz").value = s.schedule_timezone || "Asia/Kolkata";
  document.getElementById("set-video-mode").value = s.video_mode || "both";
  document.getElementById("set-content-mode").value = s.content_mode || "pov_life_finance";
  document.getElementById("set-caption-style").value = s.caption_style || "tanglish_karaoke";
  document.getElementById("set-voice-modulation").value = s.voice_modulation_style || "pov_deep_storyteller";
  document.getElementById("set-execution-backend").value = s.execution_backend || "github_actions";
  document.getElementById("set-language").value = s.language || "ta";

  document.getElementById("set-long-min").value = s.target_long_minutes || 10;
  document.getElementById("lbl-long-min").textContent = s.target_long_minutes || 10;
  document.getElementById("set-broll-count").value = s.ai_broll_clip_count ?? 2;
  document.getElementById("lbl-broll-count").textContent = s.ai_broll_clip_count ?? 2;

  document.getElementById("set-topic-niche").value = s.topic_niche || "";
  document.getElementById("set-blocked-keywords").value = s.blocked_keywords || "";

  renderRssList(s.rss_feeds || []);

  // YouTube tab
  const yt = STATE.youtube;
  document.getElementById("yt-status-detail").textContent = yt.connected
    ? `Connected to "${yt.channel_title}" (${yt.channel_id}) — last updated ${new Date(yt.updated_at).toLocaleString()}`
    : "Not connected yet. Configure YOUTUBE_CLIENT_ID & YOUTUBE_CLIENT_SECRET in .env, then click Connect YouTube OAuth.";
  document.getElementById("set-yt-privacy").value = s.youtube_privacy || "private";
  document.getElementById("set-yt-category").value = s.youtube_category_id || "27";
  document.getElementById("set-channel-name").value = s.channel_display_name || "QuantumFacts";
  document.getElementById("set-synthetic-media").checked = !!s.contains_synthetic_media;
  document.getElementById("set-delete-after").checked = !!s.delete_source_after_upload;
  document.getElementById("set-hashtags").value = s.default_hashtags || "";
  document.getElementById("set-desc-footer").value = s.description_footer || "";

  // Providers & GitHub tab
  const g = STATE.git;
  document.getElementById("git-status-summary").textContent = g.is_git_repo
    ? `Branch: ${g.branch} | Commit: ${g.commit} — ${g.commit_message} | Remote updates behind: ${g.behind_count}`
    : g.commit_message;
  document.getElementById("set-gh-owner").value = s.github_owner || "";
  document.getElementById("set-gh-repo").value = s.github_repo || "";
  document.getElementById("set-gh-branch").value = s.github_branch || "main";
  document.getElementById("set-gh-workflow").value = s.github_workflow_file || "render_and_upload.yml";

  document.getElementById("set-llm-primary").value = s.llm_primary || "gemini";
  document.getElementById("set-gemini-model").value = s.gemini_model || "gemini-3.1-flash-lite";
  document.getElementById("set-groq-model").value = s.groq_model || "qwen/qwen3.8-27b";
  document.getElementById("set-tts-provider").value = s.tts_provider || "gemini_tts";
  document.getElementById("set-image-provider").value = s.image_provider || "cloudflare_flux_comic";
  document.getElementById("set-hf-video-space").value = s.hf_video_space || "multimodalart/wan2-1-fast";
  document.getElementById("set-hf-timeout").value = s.hf_space_timeout_sec || 140;
}

function renderRssList(feeds) {
  const wrap = document.getElementById("rss-list");
  wrap.innerHTML = feeds
    .map(
      (f) => `
      <div class="rss-row flex flex-wrap items-center gap-2 p-2.5 rounded-xl bg-slate-900/60 border border-slate-800">
        <input type="checkbox" class="rss-enabled w-4 h-4" ${f.enabled ? "checked" : ""} />
        <input type="text" class="rss-name flex-1 min-w-[160px] rounded-lg px-2.5 py-1.5 text-xs" value="${escapeHtml(f.name)}" placeholder="Feed name" />
        <input type="text" class="rss-url flex-[2] min-w-[240px] rounded-lg px-2.5 py-1.5 text-xs font-mono" value="${escapeHtml(f.url)}" placeholder="https://..." />
        <button type="button" onclick="this.closest('.rss-row').remove()" class="text-xs px-2 py-1 rounded-lg border border-red-900 text-red-400 hover:bg-red-950">✕</button>
      </div>`
    )
    .join("");
}

function collectRssFeeds() {
  return Array.from(document.querySelectorAll(".rss-row"))
    .map((row) => ({
      enabled: row.querySelector(".rss-enabled").checked,
      name: row.querySelector(".rss-name").value.trim() || "Custom Feed",
      url: row.querySelector(".rss-url").value.trim(),
    }))
    .filter((f) => f.url.startsWith("http"));
}

async function loadOverview() {
  try {
    const data = await api("/api/overview");
    if (!data) return;
    STATE = data;
    renderOverview();
    renderVoiceModels();
    renderSettingsForms();
  } catch (err) {
    showToast(`Failed to load dashboard: ${err.message}`, false);
  }
}

async function selectAnchor(id) {
  try {
    await api("/api/settings", { method: "PUT", body: JSON.stringify({ selected_anchor_id: id }) });
    showToast("Active narrator voice updated!");
    await loadOverview();
  } catch (err) {
    showToast(err.message, false);
  }
}

function openAnchorEditor(id = "") {
  const editor = document.getElementById("anchor-editor");
  const existing = STATE.anchors.find((a) => a.id === id);
  document.getElementById("anchor-editor-title").textContent = existing ? `Customize Voice: ${existing.name}` : "Add New Deep Bass Voice Model";
  document.getElementById("edit-anchor-id").value = existing ? existing.id : "";
  document.getElementById("edit-anchor-name").value = existing ? existing.name : "";
  document.getElementById("edit-anchor-gender").value = existing ? (existing.gender || "male") : "male";
  document.getElementById("edit-anchor-tagline").value = existing ? existing.tagline : "";
  document.getElementById("edit-anchor-gemini-voice").value = existing ? (existing.gemini_voice || "Charon") : "Charon";
  document.getElementById("edit-anchor-voice").value = existing ? existing.tts_voice : "ta-IN-ValluvarNeural";
  document.getElementById("edit-anchor-bass").value = existing ? Number(existing.bass_boost_db ?? 7) : 7;
  document.getElementById("edit-anchor-style").value = existing ? (existing.voice_style || "") : "Deep bass resonant South Indian male Tamil storyteller";
  document.getElementById("edit-anchor-color").value = existing ? existing.accent_color : "#f5d033";
  document.getElementById("edit-anchor-rate").value = existing ? existing.tts_rate : "+6%";
  document.getElementById("edit-anchor-pitch").value = existing ? existing.tts_pitch : "-8Hz";
  editor.classList.remove("hidden");
  editor.scrollIntoView({ behavior: "smooth" });
}

async function removeAnchor(id) {
  if (!confirm("Delete this custom voice model?")) return;
  try {
    await api(`/api/anchors/${encodeURIComponent(id)}`, { method: "DELETE" });
    showToast("Custom voice model deleted.");
    await loadOverview();
  } catch (err) {
    showToast(err.message, false);
  }
}

async function viewJobLogs(jobId) {
  try {
    const data = await api(`/api/jobs/${encodeURIComponent(jobId)}`);
    const j = data.job;
    document.getElementById("logs-modal-title").textContent = `${j.id} — ${j.status}`;
    document.getElementById("logs-modal-body").textContent =
      (j.error_message ? `ERROR: ${j.error_message}\n\n` : "") + (j.logs || "No logs reported yet.");
    document.getElementById("logs-modal").classList.remove("hidden");
  } catch (err) {
    showToast(err.message, false);
  }
}

document.addEventListener("DOMContentLoaded", () => {
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  if (window.location.hash) {
    const t = window.location.hash.replace("#", "");
    if (document.getElementById(`tab-${t}`)) switchTab(t);
  }

  ["set-long-min:lbl-long-min", "set-broll-count:lbl-broll-count"].forEach((pair) => {
    const [inp, lbl] = pair.split(":");
    document.getElementById(inp).addEventListener("input", (e) => {
      document.getElementById(lbl).textContent = e.target.value;
    });
  });

  document.getElementById("btn-refresh-overview").addEventListener("click", loadOverview);
  document.getElementById("btn-close-logs").addEventListener("click", () => document.getElementById("logs-modal").classList.add("hidden"));
  document.getElementById("btn-new-anchor").addEventListener("click", () => openAnchorEditor(""));
  document.getElementById("btn-cancel-anchor").addEventListener("click", () => document.getElementById("anchor-editor").classList.add("hidden"));

  document.getElementById("btn-add-rss").addEventListener("click", () => {
    const feeds = collectRssFeeds();
    feeds.push({ enabled: true, name: "", url: "" });
    renderRssList(feeds);
  });

  document.getElementById("btn-trigger-run").addEventListener("click", async () => {
    try {
      const res = await api("/api/jobs/trigger", {
        method: "POST",
        body: JSON.stringify({
          content_mode: document.getElementById("run-content-mode").value,
          video_mode: document.getElementById("run-video-mode").value,
          anchor_id: document.getElementById("run-anchor-id").value,
          backend: document.getElementById("run-backend").value,
          custom_topic: document.getElementById("run-custom-topic").value.trim(),
          dry_run: document.getElementById("run-dry-run").checked,
        }),
      });
      showToast(`Job ${res.job.id} launched (${res.job.status})!`);
      await loadOverview();
    } catch (err) {
      showToast(err.message, false);
    }
  });

  document.getElementById("btn-save-anchor").addEventListener("click", async () => {
    try {
      await api("/api/anchors", {
        method: "POST",
        body: JSON.stringify({
          id: document.getElementById("edit-anchor-id").value,
          name: document.getElementById("edit-anchor-name").value,
          gender: document.getElementById("edit-anchor-gender").value,
          tagline: document.getElementById("edit-anchor-tagline").value,
          gemini_voice: document.getElementById("edit-anchor-gemini-voice").value,
          voice_style: document.getElementById("edit-anchor-style").value,
          tts_voice: document.getElementById("edit-anchor-voice").value,
          bass_boost_db: Number(document.getElementById("edit-anchor-bass").value || 7),
          accent_color: document.getElementById("edit-anchor-color").value,
          tts_rate: document.getElementById("edit-anchor-rate").value,
          tts_pitch: document.getElementById("edit-anchor-pitch").value,
        }),
      });
      document.getElementById("anchor-editor").classList.add("hidden");
      showToast("Voice model saved!");
      await loadOverview();
    } catch (err) {
      showToast(err.message, false);
    }
  });

  document.getElementById("btn-save-schedule").addEventListener("click", async () => {
    try {
      await api("/api/settings", {
        method: "PUT",
        body: JSON.stringify({
          scheduler_enabled: document.getElementById("set-scheduler-enabled").checked,
          schedule_preset: document.getElementById("set-schedule-preset").value,
          schedule_cron: document.getElementById("set-schedule-cron").value.trim(),
          schedule_timezone: document.getElementById("set-schedule-tz").value.trim(),
          video_mode: document.getElementById("set-video-mode").value,
          content_mode: document.getElementById("set-content-mode").value,
          caption_style: document.getElementById("set-caption-style").value,
          voice_modulation_style: document.getElementById("set-voice-modulation").value,
          execution_backend: document.getElementById("set-execution-backend").value,
          language: document.getElementById("set-language").value,
          target_long_minutes: Number(document.getElementById("set-long-min").value),
          ai_broll_clip_count: Number(document.getElementById("set-broll-count").value),
          topic_niche: document.getElementById("set-topic-niche").value.trim(),
          blocked_keywords: document.getElementById("set-blocked-keywords").value.trim(),
          rss_feeds: collectRssFeeds(),
        }),
      });
      showToast("Schedule, POV style & RSS feeds saved!");
      await loadOverview();
    } catch (err) {
      showToast(err.message, false);
    }
  });

  document.getElementById("btn-save-youtube").addEventListener("click", async () => {
    try {
      await api("/api/settings", {
        method: "PUT",
        body: JSON.stringify({
          youtube_privacy: document.getElementById("set-yt-privacy").value,
          youtube_category_id: document.getElementById("set-yt-category").value,
          channel_display_name: document.getElementById("set-channel-name").value.trim(),
          contains_synthetic_media: document.getElementById("set-synthetic-media").checked,
          delete_source_after_upload: document.getElementById("set-delete-after").checked,
          default_hashtags: document.getElementById("set-hashtags").value.trim(),
          description_footer: document.getElementById("set-desc-footer").value.trim(),
        }),
      });
      showToast("YouTube & cleanup settings saved!");
      await loadOverview();
    } catch (err) {
      showToast(err.message, false);
    }
  });

  document.getElementById("btn-export-yt-secret").addEventListener("click", async () => {
    try {
      const data = await api("/api/youtube/export-secret");
      await navigator.clipboard.writeText(data.value);
      showToast(`Copied YOUTUBE_TOKEN_JSON for "${data.channel_title}"! Paste it in GitHub Repo Secrets.`);
    } catch (err) {
      showToast(err.message, false);
    }
  });

  document.getElementById("btn-save-providers").addEventListener("click", async () => {
    try {
      await api("/api/settings", {
        method: "PUT",
        body: JSON.stringify({
          github_owner: document.getElementById("set-gh-owner").value.trim(),
          github_repo: document.getElementById("set-gh-repo").value.trim(),
          github_branch: document.getElementById("set-gh-branch").value.trim(),
          github_workflow_file: document.getElementById("set-gh-workflow").value.trim(),
          llm_primary: document.getElementById("set-llm-primary").value,
          gemini_model: document.getElementById("set-gemini-model").value.trim(),
          groq_model: document.getElementById("set-groq-model").value.trim(),
          tts_provider: document.getElementById("set-tts-provider").value,
          image_provider: document.getElementById("set-image-provider").value,
          hf_video_space: document.getElementById("set-hf-video-space").value.trim(),
          hf_space_timeout_sec: Number(document.getElementById("set-hf-timeout").value),
        }),
      });
      showToast("Free AI & GitHub settings saved!");
      await loadOverview();
    } catch (err) {
      showToast(err.message, false);
    }
  });

  document.getElementById("btn-git-check").addEventListener("click", async () => {
    try {
      const g = await api("/api/system/git-status");
      STATE.git = g;
      renderSettingsForms();
      renderOverview();
      showToast(g.behind_count > 0 ? `${g.behind_count} new commit(s) available on GitHub!` : "Already up to date with GitHub.");
    } catch (err) {
      showToast(err.message, false);
    }
  });

  async function triggerGitPullFromUI() {
    const outEl = document.getElementById("git-pull-output");
    if (outEl) {
      outEl.classList.remove("hidden");
      outEl.textContent = "Pulling latest code from GitHub...";
    }
    showToast("Pulling latest code from GitHub & restarting GCP VM...");
    try {
      const res = await api("/api/system/git-pull", { method: "POST", body: JSON.stringify({ restart: true }) });
      if (outEl) outEl.textContent = res.output || "Done.";
      showToast(res.restarted ? "Updated from GitHub! Reloading dashboard..." : "Updated from GitHub!");
      setTimeout(() => window.location.reload(), 4000);
    } catch (err) {
      if (outEl) outEl.textContent = err.message;
      showToast(`Git pull failed: ${err.message}`, false);
    }
  }

  document.getElementById("btn-git-pull").addEventListener("click", triggerGitPullFromUI);
  const hdrPull = document.getElementById("btn-hdr-git-pull");
  if (hdrPull) hdrPull.addEventListener("click", triggerGitPullFromUI);

  loadOverview();
});
