let STATE = {
  settings: {},
  anchors: [],
  jobs: [],
  series: [],
  genres: [],
  mixer_preview: [],
  youtube: {},
  git: {},
  env_keys: {},
  scheduler: {},
  disk: {},
};

const byId = (id) => document.getElementById(id);
const on = (id, ev, fn) => {
  const el = byId(id);
  if (el) el.addEventListener(ev, fn);
};
const setVal = (id, val) => {
  const el = byId(id);
  if (el) el.value = val;
};
const setText = (id, txt) => {
  const el = byId(id);
  if (el) el.textContent = txt;
};
const setChecked = (id, flag) => {
  const el = byId(id);
  if (el) el.checked = !!flag;
};

function showToast(msg, ok = true) {
  const el = byId("toast");
  if (!el) return;
  el.textContent = msg;
  el.className = `fixed bottom-5 right-5 z-50 max-w-md rounded-xl px-4 py-3 text-sm font-medium shadow-2xl ${
    ok ? "bg-emerald-600 text-white" : "bg-red-600 text-white"
  }`;
  el.classList.remove("hidden");
  clearTimeout(window.__toastTimer);
  window.__toastTimer = setTimeout(() => el.classList.add("hidden"), 4800);
}

async function api(url, opts = {}) {
  const res = await fetch(url, {
    cache: "no-store",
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

function getSeriesById(gid) {
  return (STATE.series || []).find((s) => s.genre_id === gid) || null;
}

function visualStyleShort(vs) {
  if (vs === "animated_100") return "🎬 100% AI-Animated + Lip-Sync";
  if (vs === "realistic_lipsync") return "Realistic + Lip-Sync";
  if (vs === "stylized_3d_cinema") return "3D Cinema";
  return "Realistic Cinema";
}

function normalizeStyleAndFormat(settings) {
  const rawStyle = settings?.visual_style || "realistic_cinema";
  const rawFmt = settings?.episode_format || "auto_by_genre";
  if (rawFmt === "animated_short_100") {
    return { visualStyle: "animated_100", episodeFormat: "shorts_focused" };
  }
  return { visualStyle: rawStyle, episodeFormat: rawFmt };
}

function populateGenreDropdowns() {
  const series = STATE.series || [];
  const s = STATE.settings || {};

  // Tab 1 Run Dropdown: Auto-Mixer first + all 10 genres with icons & Part #!
  const runSel = byId("run-content-mode");
  if (runSel) {
    const prev = runSel.value;
    const nextMix = (STATE.mixer_preview || [])[0];
    const mixLabel = nextMix
      ? `🎲 Auto-Mixer (Next: ${nextMix.icon} ${nextMix.short_name}${nextMix.episode_number ? ` Part ${nextMix.episode_number}` : ""})`
      : "🎲 Auto-Mixer (Next in Queue)";
    const opts = [
      `<option value="__mixer__">${escapeHtml(mixLabel)}</option>`,
      ...series.map((g) => {
        const part = g.is_series ? ` [Next: Part ${g.next_episode_number}]` : "";
        return `<option value="${escapeHtml(g.genre_id)}">${escapeHtml(g.icon)} ${escapeHtml(g.name)}${escapeHtml(part)}</option>`;
      }),
    ];
    runSel.innerHTML = opts.join("");
    if (prev && Array.from(runSel.options).some((o) => o.value === prev)) {
      runSel.value = prev;
    } else {
      runSel.value = s.mixer_mode && s.mixer_mode !== "single" ? "__mixer__" : (s.content_mode || "pov_life_finance");
    }
  }

  // Tab 4 Default Single-Genre Dropdown
  const setSel = byId("set-content-mode");
  if (setSel) {
    setSel.innerHTML = series
      .map((g) => `<option value="${escapeHtml(g.genre_id)}">${escapeHtml(g.icon)} ${escapeHtml(g.name)}</option>`)
      .join("");
    setSel.value = s.content_mode || "pov_life_finance";
  }
}

function renderOverview() {
  const { settings = {}, anchors = [], jobs = [], scheduler = {}, disk = {}, git = {}, youtube = {}, env_keys = {}, mixer_preview = [], series = [] } = STATE;
  const activeVoice = anchors.find((a) => a.id === settings.selected_anchor_id) || anchors[0];

  const schedEl = byId("stat-scheduler");
  if (schedEl) {
    schedEl.innerHTML = scheduler.enabled
      ? `<span class="text-emerald-400">Active</span> <span class="text-xs font-mono text-slate-400">(${escapeHtml(scheduler.cron)})</span>`
      : `<span class="text-amber-400">Paused</span>`;
  }
  setText(
    "stat-next-run",
    scheduler.next_run ? `Next run: ${new Date(scheduler.next_run).toLocaleString()}` : "Enable auto-schedule in Tab 4"
  );

  // KPI 2: Mixer Next Up + Visual Style
  const nextSlot = mixer_preview[0];
  const enabledCount = series.filter((x) => x.enabled_in_mixer).length;
  if (nextSlot) {
    setText(
      "stat-anchor",
      `Next: ${nextSlot.icon} ${nextSlot.short_name}${nextSlot.episode_number ? ` Part ${nextSlot.episode_number}` : ""}`
    );
  } else {
    setText("stat-anchor", activeVoice ? activeVoice.name : "—");
  }
  const mixTag = settings.mixer_mode === "single" ? "Single Genre" : `Mixer (${enabledCount} genres)`;
  setText("stat-mode", `${mixTag} • ${visualStyleShort(settings.visual_style)} • ${settings.video_mode || "both"}`);

  const ytEl = byId("stat-youtube");
  if (ytEl) {
    ytEl.innerHTML = youtube.connected
      ? `<span class="text-emerald-400">${escapeHtml(youtube.channel_title)}</span>`
      : `<span class="text-amber-400">Not Connected</span>`;
  }
  const plBadge = youtube.connected
    ? (youtube.has_playlist_scope ? "Playlists: ✓ Ready" : "Playlists: Reconnect OAuth")
    : "Connect OAuth in Tab 5";
  setText("stat-privacy", `Privacy: ${settings.youtube_privacy || "private"} • ${plBadge}`);
  setText("stat-disk", `${disk.free_gb ?? "—"} GB free / ${disk.total_gb ?? "—"} GB (${disk.used_percent ?? 0}% used)`);

  setText(
    "hdr-git-badge",
    git.is_git_repo
      ? `${git.branch}@${git.commit}${git.behind_count > 0 ? ` (${git.behind_count} behind)` : " (up-to-date)"}`
      : "git: local"
  );

  const hdrPullBtn = byId("btn-hdr-git-pull");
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
  populateGenreDropdowns();
  const normRun = normalizeStyleAndFormat(settings);
  setVal("run-visual-style", normRun.visualStyle);
  setVal("run-episode-format", normRun.episodeFormat);
  setVal("run-video-mode", settings.video_mode || "both");
  setVal("run-backend", settings.execution_backend || "github_actions");
  const anchorSelect = byId("run-anchor-id");
  if (anchorSelect) {
    anchorSelect.innerHTML = anchors
      .map((a) => `<option value="${escapeHtml(a.id)}" ${a.id === settings.selected_anchor_id ? "selected" : ""}>${escapeHtml(a.name)}</option>`)
      .join("");
  }

  // Jobs table
  const tbody = byId("jobs-tbody");
  if (tbody) {
    if (!jobs.length) {
      tbody.innerHTML = `<tr><td colspan="7" class="py-6 text-center text-slate-400">No jobs yet. Pick a genre above or click "Trigger Next Mixer Video"!</td></tr>`;
    } else {
      tbody.innerHTML = jobs
        .map((j) => {
          const links = [];
          if (j.youtube_long_url) links.push(`<a href="${escapeHtml(j.youtube_long_url)}" target="_blank" class="text-purple-400 hover:underline font-medium">Long 16:9</a>`);
          if (j.youtube_short_url) links.push(`<a href="${escapeHtml(j.youtube_short_url)}" target="_blank" class="text-pink-400 hover:underline font-medium">Short 9:16</a>`);
          if (j.playlist_url) links.push(`<a href="${escapeHtml(j.playlist_url)}" target="_blank" class="text-emerald-400 hover:underline font-medium">📋 Playlist</a>`);
          if (j.github_run_url) {
            if (j.dry_run && j.status === "completed") {
              links.push(`<a href="${escapeHtml(j.github_run_url)}#artifacts" target="_blank" class="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-md bg-amber-500/20 text-amber-300 border border-amber-500/40 hover:bg-amber-500/30 font-semibold">📥 Preview</a>`);
            } else {
              links.push(`<a href="${escapeHtml(j.github_run_url)}" target="_blank" class="text-sky-400 hover:underline">GH Run</a>`);
            }
          }
          const gMeta = getSeriesById(j.content_mode);
          const gLabel = gMeta ? `${gMeta.icon} ${gMeta.short_name}` : (j.content_mode || "POV Finance");
          const epPill = Number(j.episode_number || 0) > 0
            ? `<span class="text-[10px] px-1.5 py-0.5 rounded bg-amber-500/20 text-amber-300 ml-1">Part ${j.episode_number}</span>`
            : "";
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
                <div class="text-slate-200 font-medium">${escapeHtml(gLabel)}${epPill}</div>
                <div class="text-slate-400">${escapeHtml(visualStyleShort(j.visual_style))} • ${escapeHtml(j.video_mode)}</div>
              </td>
              <td class="py-3 pr-3 max-w-xs truncate text-xs text-slate-300" title="${escapeHtml(j.story_title || j.custom_topic)}">${escapeHtml(j.story_title || j.custom_topic || "Auto-discovering...")}</td>
              <td class="py-3 pr-3 text-xs space-x-2">${links.join(" ") || '<span class="text-slate-500">—</span>'}</td>
              <td class="py-3 pr-3">${cleanupBadge}</td>
              <td class="py-3"><button onclick="viewJobLogs('${escapeHtml(j.id)}')" class="text-xs px-2.5 py-1 rounded-lg border border-slate-700 hover:bg-slate-800">View</button></td>
            </tr>`;
        })
        .join("");
    }
  }

  // Env keys badges
  const envWrap = byId("env-keys-badges");
  if (envWrap) {
    envWrap.innerHTML = Object.entries(env_keys || {})
      .map(([k, ok]) => `<span class="text-xs px-2.5 py-1 rounded-full ${ok ? "badge-ok" : "badge-warn"}">${ok ? "✓" : "○"} ${escapeHtml(k)}</span>`)
      .join("");
  }
}

function renderSeriesAndMixer() {
  const { settings = {}, series = [], mixer_preview = [], youtube = {} } = STATE;

  setVal("mix-mode", settings.mixer_mode || "round_robin");
  const normMix = normalizeStyleAndFormat(settings);
  setVal("mix-visual-style", normMix.visualStyle);
  setVal("mix-episode-format", normMix.episodeFormat);
  setChecked("mix-auto-playlist", settings.auto_add_to_playlist !== false);

  // Playlist scope banner
  const plBanner = byId("playlist-scope-banner");
  if (plBanner) {
    if (!youtube.connected) {
      plBanner.className = "rounded-xl border border-amber-500/50 bg-amber-950/35 px-4 py-3 text-xs text-amber-200";
      plBanner.innerHTML = `⚠️ <strong>YouTube Not Connected:</strong> Connect your channel in <strong>Tab 5</strong> to upload videos and auto-create genre playlists.`;
    } else if (!youtube.has_playlist_scope) {
      plBanner.className = "rounded-xl border border-amber-500/60 bg-amber-950/40 px-4 py-3 text-xs text-amber-200 flex flex-wrap items-center justify-between gap-2";
      plBanner.innerHTML = `<span>⚠️ <strong>1-Click Playlist Upgrade Needed:</strong> Your existing YouTube token can upload videos, but needs the <code>youtube</code> scope to auto-create &amp; add videos to playlists. Click reconnect once (takes 10s, auto-syncs to GitHub!):</span>
        <a href="/oauth/youtube/start" class="px-3 py-1.5 rounded-lg bg-red-600 hover:bg-red-500 text-white font-bold">🔄 Reconnect YouTube for Auto-Playlists</a>`;
    } else {
      plBanner.className = "rounded-xl border border-emerald-600/40 bg-emerald-950/30 px-4 py-3 text-xs text-emerald-200";
      plBanner.innerHTML = `✅ <strong>Auto-Playlists Active for "${escapeHtml(youtube.channel_title)}":</strong> Every uploaded video (Long &amp; Short) will automatically be added to its matching genre YouTube Playlist (missing playlists are created automatically!).`;
    }
  }

  // Mixer queue preview strip
  const strip = byId("mixer-preview-strip");
  if (strip) {
    strip.innerHTML = (mixer_preview || [])
      .map(
        (slot) => `
        <div class="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-slate-900 border border-slate-800 text-xs">
          <span class="font-mono text-slate-500">#${slot.slot}</span>
          <span>${escapeHtml(slot.icon)}</span>
          <strong class="text-slate-100">${escapeHtml(slot.short_name)}</strong>
          ${slot.episode_number ? `<span class="px-1.5 py-0.5 rounded bg-amber-500/20 text-amber-300 text-[10px] font-bold">Part ${slot.episode_number}</span>` : ""}
        </div>`
      )
      .join("");
  }

  // Render all 10 genre/series cards
  const grid = byId("series-grid");
  if (!grid) return;
  grid.innerHTML = series
    .map((g) => {
      const voiceBadge = g.multi_speaker
        ? `<span class="text-[10px] px-2 py-0.5 rounded-full bg-purple-500/20 text-purple-300 border border-purple-500/30 font-semibold">🎭 Multi-Speaker Cast</span>`
        : `<span class="text-[10px] px-2 py-0.5 rounded-full bg-sky-500/20 text-sky-300 border border-sky-500/30 font-semibold">🎙️ Natural Narrator</span>`;
      const seriesBadge = g.is_series
        ? `<span class="text-[10px] px-2 py-0.5 rounded-full bg-amber-500/20 text-amber-300 border border-amber-500/30 font-semibold">📺 Series (Part ${g.next_episode_number})</span>`
        : `<span class="text-[10px] px-2 py-0.5 rounded-full bg-slate-800 text-slate-300 font-semibold">🎞️ Standalone / Episodic</span>`;
      const plLink = g.playlist_url
        ? `<a href="${escapeHtml(g.playlist_url)}" target="_blank" class="text-[11px] text-emerald-400 hover:underline font-semibold">Open YT Playlist ↗</a>`
        : `<span class="text-[11px] text-slate-500">Auto-creates on 1st upload</span>`;
      const pastCount = (g.past_episodes || []).length;
      const pastHtml = pastCount
        ? g.past_episodes
            .slice(-5)
            .map((e) => `<div class="text-[11px] text-slate-400">• Part ${escapeHtml(e.episode)}: ${escapeHtml(e.title)}</div>`)
            .join("")
        : `<div class="text-[11px] text-slate-500 italic">No completed episodes yet.</div>`;

      return `
        <div class="series-card glass-card rounded-2xl p-5 space-y-3 border ${g.enabled_in_mixer ? "border-amber-500/50" : "border-slate-800/80"}" data-genre-id="${escapeHtml(g.genre_id)}">
          <div class="flex flex-wrap items-start justify-between gap-2">
            <label class="flex items-start gap-2.5 cursor-pointer flex-1 min-w-[200px]">
              <input type="checkbox" class="sc-enabled w-5 h-5 mt-0.5 rounded" ${g.enabled_in_mixer ? "checked" : ""} />
              <div>
                <div class="font-bold text-white text-sm flex items-center gap-1.5">
                  <span class="text-base">${escapeHtml(g.icon)}</span>
                  <span>${escapeHtml(g.name)}</span>
                </div>
                <p class="text-xs text-slate-400 mt-0.5">${escapeHtml(g.description)}</p>
              </div>
            </label>
            <button type="button" onclick="quickRunGenre('${escapeHtml(g.genre_id)}')" class="px-3 py-1.5 rounded-lg bg-amber-500 hover:bg-amber-400 text-slate-950 text-xs font-bold shrink-0">▶ Run Now</button>
          </div>

          <div class="flex flex-wrap items-center gap-1.5">
            ${voiceBadge}
            ${seriesBadge}
            <span class="text-[10px] px-2 py-0.5 rounded-full bg-slate-900 border border-slate-700 text-slate-300">BGM: ${escapeHtml(g.bgm_mood)}</span>
          </div>

          <div class="grid grid-cols-3 gap-2 pt-1">
            <div>
              <label class="block text-[11px] text-slate-400 mb-0.5">Mixer Weight</label>
              <select class="sc-weight w-full rounded-lg px-2 py-1.5 text-xs">
                ${[1, 2, 3, 4, 5].map((w) => `<option value="${w}" ${Number(g.mixer_weight) === w ? "selected" : ""}>${w}x ${w >= 3 ? "(Boost)" : ""}</option>`).join("")}
              </select>
            </div>
            <div>
              <label class="block text-[11px] text-slate-400 mb-0.5">Next Part #</label>
              <input type="number" min="1" max="999" class="sc-next-ep w-full rounded-lg px-2 py-1.5 text-xs" value="${Number(g.next_episode_number || 1)}" />
            </div>
            <div>
              <label class="block text-[11px] text-slate-400 mb-0.5">YT Category</label>
              <select class="sc-cat w-full rounded-lg px-2 py-1.5 text-xs">
                <option value="23" ${g.youtube_category_id === "23" ? "selected" : ""}>23 Comedy</option>
                <option value="24" ${g.youtube_category_id === "24" ? "selected" : ""}>24 Entertainment</option>
                <option value="27" ${g.youtube_category_id === "27" ? "selected" : ""}>27 Education</option>
                <option value="28" ${g.youtube_category_id === "28" ? "selected" : ""}>28 Sci &amp; Tech</option>
              </select>
            </div>
          </div>

          <div class="grid grid-cols-1 sm:grid-cols-5 gap-2">
            <div class="sm:col-span-3">
              <label class="block text-[11px] text-slate-400 mb-0.5">YouTube Playlist Title (auto-created if new)</label>
              <input type="text" class="sc-pl-title w-full rounded-lg px-2.5 py-1.5 text-xs" value="${escapeHtml(g.playlist_title)}" />
            </div>
            <div class="sm:col-span-2">
              <label class="block text-[11px] text-slate-400 mb-0.5">Playlist ID (optional)</label>
              <input type="text" class="sc-pl-id w-full rounded-lg px-2.5 py-1.5 text-xs font-mono" value="${escapeHtml(g.playlist_id)}" placeholder="Auto (PL...)" />
            </div>
          </div>

          <div class="flex flex-wrap items-center justify-between gap-2 pt-1 border-t border-slate-800/70">
            <label class="inline-flex items-center gap-1.5 text-xs text-slate-300 cursor-pointer">
              <input type="checkbox" class="sc-auto-pl rounded" ${g.auto_playlist ? "checked" : ""} />
              <span>Auto-add uploads to playlist</span>
            </label>
            ${plLink}
          </div>

          <details class="text-xs text-slate-400">
            <summary class="cursor-pointer hover:text-slate-200 select-none">Recurring Character &amp; Set Bible + Episode History (${pastCount})</summary>
            <div class="mt-2 space-y-2">
              <textarea rows="3" class="sc-char-bible w-full rounded-lg px-2.5 py-1.5 text-xs text-slate-200">${escapeHtml(g.character_bible)}</textarea>
              <div class="rounded-lg bg-slate-950/70 border border-slate-800 p-2 space-y-1">
                <div class="text-[10px] uppercase tracking-wider text-slate-500">Completed Episodes Log</div>
                ${pastHtml}
              </div>
            </div>
          </details>
        </div>`;
    })
    .join("");
}

function collectSeriesCards() {
  return Array.from(document.querySelectorAll(".series-card")).map((card) => ({
    genre_id: card.dataset.genreId,
    enabled_in_mixer: !!card.querySelector(".sc-enabled")?.checked,
    mixer_weight: Number(card.querySelector(".sc-weight")?.value || 1),
    next_episode_number: Number(card.querySelector(".sc-next-ep")?.value || 1),
    youtube_category_id: card.querySelector(".sc-cat")?.value || "27",
    playlist_title: (card.querySelector(".sc-pl-title")?.value || "").trim(),
    playlist_id: (card.querySelector(".sc-pl-id")?.value || "").trim(),
    auto_playlist: !!card.querySelector(".sc-auto-pl")?.checked,
    character_bible: (card.querySelector(".sc-char-bible")?.value || "").trim(),
  }));
}

async function saveSeriesAndMixer() {
  try {
    await api("/api/series", {
      method: "PUT",
      body: JSON.stringify({
        mixer_mode: byId("mix-mode")?.value || "round_robin",
        visual_style: byId("mix-visual-style")?.value || "realistic_cinema",
        episode_format: byId("mix-episode-format")?.value || "auto_by_genre",
        auto_add_to_playlist: !!byId("mix-auto-playlist")?.checked,
        series: collectSeriesCards(),
      }),
    });
    showToast("Saved all 10 genres, mixer queue, visual style & playlist settings!");
    await loadOverview();
  } catch (err) {
    showToast(err.message, false);
  }
}

async function applyMixPreset(preset) {
  try {
    await api("/api/series/preset", { method: "POST", body: JSON.stringify({ preset }) });
    showToast("Applied mixer preset & updated queue!");
    await loadOverview();
  } catch (err) {
    showToast(err.message, false);
  }
}

async function quickRunGenre(genreId) {
  try {
    const res = await api("/api/jobs/trigger", {
      method: "POST",
      body: JSON.stringify({
        content_mode: genreId,
        visual_style: byId("mix-visual-style")?.value || STATE.settings?.visual_style || "realistic_cinema",
        episode_format: byId("mix-episode-format")?.value || STATE.settings?.episode_format || "auto_by_genre",
        video_mode: byId("run-video-mode")?.value || STATE.settings?.video_mode || "both",
        anchor_id: byId("run-anchor-id")?.value || STATE.settings?.selected_anchor_id || "arjun_normal_male",
        backend: byId("run-backend")?.value || STATE.settings?.execution_backend || "github_actions",
        dry_run: !!byId("run-dry-run")?.checked,
      }),
    });
    showToast(`Launched ${genreId} job ${res.job.id} (${res.job.status})!`);
    switchTab("overview");
    await loadOverview();
  } catch (err) {
    showToast(err.message, false);
  }
}

let ACTIVE_AUDIO = null;
let ACTIVE_BTN = null;
function playVoiceSample(url, btnEl) {
  const sameBtn = ACTIVE_BTN === btnEl && ACTIVE_AUDIO !== null;
  if (ACTIVE_AUDIO) {
    ACTIVE_AUDIO.pause();
    ACTIVE_AUDIO.currentTime = 0;
    ACTIVE_AUDIO = null;
    if (ACTIVE_BTN) ACTIVE_BTN.textContent = "🔊 Play Tamil Voice Sample";
    ACTIVE_BTN = null;
  }
  if (sameBtn) return;

  const audio = new Audio(url);
  ACTIVE_AUDIO = audio;
  ACTIVE_BTN = btnEl;
  btnEl.textContent = "⏹️ Playing Voice Sample (Click to Stop)";
  audio.onended = () => {
    btnEl.textContent = "🔊 Play Tamil Voice Sample";
    ACTIVE_AUDIO = null;
    ACTIVE_BTN = null;
  };
  audio.onerror = () => {
    btnEl.textContent = "🔊 Play Tamil Voice Sample";
    ACTIVE_AUDIO = null;
    ACTIVE_BTN = null;
    showToast("Voice sample unavailable.", false);
  };
  audio.play().catch(() => {
    btnEl.textContent = "🔊 Play Tamil Voice Sample";
    ACTIVE_AUDIO = null;
    ACTIVE_BTN = null;
  });
}

function renderVoiceModels() {
  const { anchors = [], settings = {} } = STATE;
  const grid = byId("anchors-grid");
  if (!grid) return;

  if (!anchors.length) {
    grid.innerHTML = `<div class="col-span-full text-center py-8 text-slate-400 text-sm">No voice models found. Click "+ Add Custom Voice Model" above.</div>`;
    return;
  }

  grid.innerHTML = anchors
    .map((a) => {
      const selected = a.id === settings.selected_anchor_id;
      const isMale = (a.gender || "male").toLowerCase() === "male";
      const bassDb = Number(a.bass_boost_db ?? 0);
      const accent = a.accent_color || "#f5d033";
      return `
        <div class="anchor-card glass-card rounded-2xl p-5 flex flex-col justify-between gap-4 border-l-4 ${selected ? "selected ring-1 ring-amber-400/50" : ""}" style="border-left-color:${escapeHtml(accent)}">
          <div class="space-y-2.5">
            <div class="flex items-center justify-between gap-2">
              <span class="text-[11px] px-2.5 py-0.5 rounded-full font-bold tracking-wide ${isMale ? "bg-sky-500/20 text-sky-300 border border-sky-500/30" : "bg-purple-500/20 text-purple-300 border border-purple-500/30"}">
                🎙️ ${isMale ? "MALE • NATURAL VOICE" : "FEMALE • NATURAL VOICE"} ${bassDb > 0 ? `+${bassDb}dB` : ""}
              </span>
              ${selected ? '<span class="text-[10px] px-2 py-0.5 rounded-full bg-emerald-600/95 text-white font-bold">✓ ACTIVE</span>' : ""}
            </div>

            <div>
              <h3 class="font-bold text-white text-base leading-snug">${escapeHtml(a.name)}</h3>
              <p class="text-xs text-slate-400 mt-1">${escapeHtml(a.tagline)}</p>
            </div>

            <div class="rounded-xl bg-slate-900/75 border border-slate-800 px-3 py-2 text-[11px] font-mono text-slate-300 flex flex-wrap gap-x-3 gap-y-1">
              <span>Gemini: <strong class="text-amber-300">${escapeHtml(a.gemini_voice || "Orus")}</strong></span>
              <span>Pitch: <strong>${escapeHtml(a.tts_pitch || "+0Hz")}</strong></span>
              <span>Rate: <strong>${escapeHtml(a.tts_rate || "+5%")}</strong></span>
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

const SCHEDULE_PRESET_CRONS = {
  "6x_daily": "0 2,6,10,14,18,22 * * *",
  "4x_daily": "0 0,6,12,18 * * *",
  "3x_daily": "0 6,14,22 * * *",
  "2x_daily": "0 9,19 * * *",
  "daily": "0 18 * * *",
  "every_2_days": "0 18 */2 * *",
  "3x_week": "0 18 * * 1,3,5",
  "weekly": "0 18 * * 0",
};

const SCHEDULE_RUNS_PER_DAY = {
  "6x_daily": 6,
  "4x_daily": 4,
  "3x_daily": 3,
  "2x_daily": 2,
  "daily": 1,
  "every_2_days": 0.5,
  "3x_week": 0.43,
  "weekly": 0.14,
};

function updateScheduleQuotaBanner() {
  const box = byId("schedule-quota-banner");
  if (!box) return;
  const preset = byId("set-schedule-preset")?.value || "every_2_days";
  const epFmt = byId("set-episode-format")?.value || "auto_by_genre";
  const mode = byId("set-video-mode")?.value || (epFmt === "shorts_focused" ? "short" : "both");
  const runsDay = SCHEDULE_RUNS_PER_DAY[preset];
  if (!runsDay) {
    box.className = "rounded-xl border border-slate-800 bg-slate-900/70 px-4 py-2.5 text-xs text-slate-300";
    box.innerHTML = `<strong>Custom Cron:</strong> Free YouTube Data API v3 cap is <strong>10,000 units/day</strong> (max <strong>5-6 uploaded videos/day</strong> with playlists).`;
    return;
  }
  const vidsPerRun = mode === "both" ? 2 : 1;
  const vidsPerDay = Math.round(runsDay * vidsPerRun * 10) / 10;
  const ytUnits = Math.round(vidsPerDay * 1700);
  const minsPerRun = mode === "both" ? 26 : mode === "long" ? 22 : 5;
  const ghMinsMonth = Math.round(runsDay * minsPerRun * 30);

  if (ytUnits > 10000) {
    box.className = "rounded-xl border border-amber-500/60 bg-amber-950/40 px-4 py-2.5 text-xs text-amber-200";
    box.innerHTML = `⚠️ <strong>Near/Over Free YouTube API Cap (~${ytUnits.toLocaleString()} / 10,000 units/day = ${vidsPerDay} videos/day):</strong> Use <strong>2x–3x / Day</strong> in <em>Both</em> mode or <strong>4x–5x / Day</strong> in Single mode to stay comfortably inside 10,000 free daily units including playlist inserts.`;
  } else {
    const ghNote = ghMinsMonth > 2000
      ? `<span class="text-amber-300">~${ghMinsMonth.toLocaleString()} GitHub min/mo (use 2x/day or Focused 3-4m episodes to fit 2,000 free private min/mo).</span>`
      : `<span class="text-emerald-400">Fits 100% inside Free Private GitHub Actions (~${ghMinsMonth.toLocaleString()} / 2,000 min/mo)!</span>`;
    box.className = "rounded-xl border border-emerald-600/40 bg-emerald-950/30 px-4 py-2.5 text-xs text-slate-200";
    box.innerHTML = `✅ <strong>Estimated Output:</strong> ${vidsPerDay} video(s)/day • <strong>YouTube API (+Playlists):</strong> ~${ytUnits.toLocaleString()} / 10,000 free units/day • ${ghNote}`;
  }
}

function renderSettingsForms() {
  const s = STATE.settings || {};
  setChecked("set-scheduler-enabled", s.scheduler_enabled);
  setVal("set-schedule-preset", s.schedule_preset || "every_2_days");
  setVal("set-schedule-cron", s.schedule_cron || "0 18 */2 * *");
  setVal("set-schedule-tz", s.schedule_timezone || "Asia/Kolkata");
  setVal("set-video-mode", s.video_mode || "both");
  setVal("set-mixer-mode", s.mixer_mode || "round_robin");
  const normSet = normalizeStyleAndFormat(s);
  setVal("set-visual-style", normSet.visualStyle);
  setVal("set-episode-format", normSet.episodeFormat);
  updateScheduleQuotaBanner();
  setVal("set-content-mode", s.content_mode || "pov_life_finance");
  setVal("set-caption-style", s.caption_style || "tanglish_karaoke");
  setVal("set-voice-modulation", s.voice_modulation_style || "natural_storyteller");
  setVal("set-execution-backend", s.execution_backend || "github_actions");
  setVal("set-language", s.language || "ta");

  setVal("set-long-min", s.target_long_minutes || 10);
  setText("lbl-long-min", s.target_long_minutes || 10);
  setVal("set-broll-count", s.ai_broll_clip_count ?? 5);
  setText("lbl-broll-count", s.ai_broll_clip_count ?? 5);

  setVal("set-topic-niche", s.topic_niche || "");
  setVal("set-blocked-keywords", s.blocked_keywords || "");

  renderRssList(s.rss_feeds || []);

  // YouTube tab
  const yt = STATE.youtube || {};
  setText(
    "yt-status-detail",
    yt.connected
      ? `Connected to "${yt.channel_title}" (${yt.channel_id}) — last updated ${new Date(yt.updated_at).toLocaleString()}`
      : "Not connected yet. Configure YOUTUBE_CLIENT_ID & YOUTUBE_CLIENT_SECRET in .env, then click Connect YouTube OAuth."
  );
  const plScopeEl = byId("yt-playlist-scope-detail");
  if (plScopeEl) {
    if (!yt.connected) {
      plScopeEl.textContent = "";
    } else if (yt.has_playlist_scope) {
      plScopeEl.className = "text-xs mt-1 text-emerald-400 font-semibold";
      plScopeEl.textContent = "✓ YouTube Playlist Write Permission Active (auto-creates & adds videos to genre playlists)";
    } else {
      plScopeEl.className = "text-xs mt-1 text-amber-300 font-semibold";
      plScopeEl.textContent = "⚠ Playlist permission missing on old token — click 'Connect / Reconnect YouTube OAuth' once to enable automatic playlist creation & assignment!";
    }
  }
  setVal("set-yt-privacy", s.youtube_privacy || "private");
  setVal("set-yt-category", s.youtube_category_id || "27");
  setVal("set-channel-name", s.channel_display_name || "QuantumFacts");
  setChecked("set-synthetic-media", s.contains_synthetic_media);
  setChecked("set-delete-after", s.delete_source_after_upload);
  setVal("set-hashtags", s.default_hashtags || "");
  setVal("set-desc-footer", s.description_footer || "");

  // Providers & GitHub tab
  const g = STATE.git || {};
  setText(
    "git-status-summary",
    g.is_git_repo
      ? `Branch: ${g.branch} | Commit: ${g.commit} — ${g.commit_message} | Remote updates behind: ${g.behind_count}`
      : g.commit_message || "git status unavailable"
  );
  setVal("set-gh-owner", s.github_owner || "");
  setVal("set-gh-repo", s.github_repo || "");
  setVal("set-gh-branch", s.github_branch || "main");
  setVal("set-gh-workflow", s.github_workflow_file || "render_and_upload.yml");

  setVal("set-llm-primary", s.llm_primary || "gemini");
  setVal("set-gemini-model", s.gemini_model || "gemini-3.1-flash-lite");
  setVal("set-groq-model", s.groq_model || "qwen/qwen3.8-27b");
  setVal("set-tts-provider", s.tts_provider || "gemini_tts");
  setVal("set-image-provider", s.image_provider || "cloudflare_flux_realistic");
  setVal("set-hf-video-space", s.hf_video_space || "zerogpu-aoti/wan2-2-fp8da-aoti-faster");
  setVal("set-modal-video-url", s.modal_video_url || "");
  setVal("set-hf-lipsync-space", s.hf_lipsync_space || "fffiloni/EchoMimic");
  setVal("set-hf-timeout", s.hf_space_timeout_sec || 145);

  const gw = STATE.gpu_worker || {};
  const gwEl = byId("gpu-worker-status");
  if (gwEl) {
    if (gw.video_url) {
      const infoBits = [gw.gpu_name, gw.model_id].filter(Boolean).join(" • ");
      gwEl.className = "text-xs mt-1 text-emerald-300 font-semibold";
      gwEl.textContent = `🟢 GPU Video Endpoint Configured: ${gw.video_url}${infoBits ? ` (${infoBits})` : ""} — click 'Test Live GPU Ping' to verify it is awake.`;
    } else {
      gwEl.className = "text-xs mt-1 text-slate-300";
      gwEl.textContent = "⚪ No GPU video server connected yet — download the 1-click notebook below to animate EVERY scene for $0 (no card needed)!";
    }
  }
}

function renderRssList(feeds) {
  const wrap = byId("rss-list");
  if (!wrap) return;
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
    try { renderOverview(); } catch (e) { console.error("renderOverview error:", e); }
    try { renderSeriesAndMixer(); } catch (e) { console.error("renderSeriesAndMixer error:", e); }
    try { renderVoiceModels(); } catch (e) { console.error("renderVoiceModels error:", e); }
    try { renderSettingsForms(); } catch (e) { console.error("renderSettingsForms error:", e); }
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
  const editor = byId("anchor-editor");
  if (!editor) return;
  const existing = (STATE.anchors || []).find((a) => a.id === id);
  setText("anchor-editor-title", existing ? `Customize Voice: ${existing.name}` : "Add New Natural Voice Model");
  setVal("edit-anchor-id", existing ? existing.id : "");
  setVal("edit-anchor-name", existing ? existing.name : "");
  setVal("edit-anchor-gender", existing ? (existing.gender || "male") : "male");
  setVal("edit-anchor-tagline", existing ? existing.tagline : "");
  setVal("edit-anchor-gemini-voice", existing ? (existing.gemini_voice || "Orus") : "Orus");
  setVal("edit-anchor-voice", existing ? existing.tts_voice : "ta-IN-ValluvarNeural");
  setVal("edit-anchor-bass", existing ? Number(existing.bass_boost_db ?? 0) : 0);
  setVal("edit-anchor-style", existing ? (existing.voice_style || "") : "Natural everyday South Indian Tamil storyteller");
  setVal("edit-anchor-color", existing ? existing.accent_color : "#f5d033");
  setVal("edit-anchor-rate", existing ? existing.tts_rate : "+5%");
  setVal("edit-anchor-pitch", existing ? existing.tts_pitch : "+0Hz");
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
    setText("logs-modal-title", `${j.id} — ${j.status}`);
    setText("logs-modal-body", (j.error_message ? `ERROR: ${j.error_message}\n\n` : "") + (j.logs || "No logs reported yet."));
    byId("logs-modal")?.classList.remove("hidden");
  } catch (err) {
    showToast(err.message, false);
  }
}

async function launchPipeline(forceMixer = false) {
  try {
    const selectedMode = forceMixer ? "__mixer__" : (byId("run-content-mode")?.value || "pov_life_finance");
    const res = await api("/api/jobs/trigger", {
      method: "POST",
      body: JSON.stringify({
        content_mode: selectedMode,
        use_mixer: forceMixer || selectedMode === "__mixer__",
        visual_style: byId("run-visual-style")?.value || "realistic_cinema",
        episode_format: byId("run-episode-format")?.value || "auto_by_genre",
        video_mode: byId("run-video-mode")?.value || "both",
        anchor_id: byId("run-anchor-id")?.value || "arjun_normal_male",
        backend: byId("run-backend")?.value || "github_actions",
        custom_topic: (byId("run-custom-topic")?.value || "").trim(),
        dry_run: !!byId("run-dry-run")?.checked,
      }),
    });
    const gm = getSeriesById(res.job.content_mode);
    const label = gm ? `${gm.icon} ${gm.short_name}` : res.job.content_mode;
    showToast(`Launched ${label} — Job ${res.job.id} (${res.job.status})!`);
    await loadOverview();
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
    if (byId(`tab-${t}`)) switchTab(t);
  }

  ["set-long-min:lbl-long-min", "set-broll-count:lbl-broll-count"].forEach((pair) => {
    const [inp, lbl] = pair.split(":");
    on(inp, "input", (e) => setText(lbl, e.target.value));
  });

  on("btn-refresh-overview", "click", loadOverview);
  on("btn-close-logs", "click", () => byId("logs-modal")?.classList.add("hidden"));
  on("btn-new-anchor", "click", () => openAnchorEditor(""));
  on("btn-cancel-anchor", "click", () => byId("anchor-editor")?.classList.add("hidden"));

  on("btn-add-rss", "click", () => {
    const feeds = collectRssFeeds();
    feeds.push({ enabled: true, name: "", url: "" });
    renderRssList(feeds);
  });

  on("btn-trigger-run", "click", () => launchPipeline(false));
  on("btn-trigger-mixer", "click", () => launchPipeline(true));
  on("btn-trigger-mixer-tab2", "click", () => {
    switchTab("overview");
    launchPipeline(true);
  });

  on("btn-save-series-top", "click", saveSeriesAndMixer);
  on("btn-save-series-bottom", "click", saveSeriesAndMixer);

  on("btn-load-yt-playlists", "click", async () => {
    try {
      const data = await api("/api/youtube/playlists");
      const panel = byId("yt-playlists-panel");
      const list = byId("yt-playlists-list");
      if (panel && list) {
        panel.classList.remove("hidden");
        const pls = data.playlists || [];
        if (!pls.length) {
          list.innerHTML = `<div class="text-slate-400">No playlists created on this channel yet — they will be auto-created on your first upload!</div>`;
        } else {
          list.innerHTML = pls
            .map(
              (p) => `
              <div class="p-2.5 rounded-lg bg-slate-900 border border-slate-800 flex items-center justify-between gap-2">
                <div>
                  <div class="font-semibold text-slate-100">${escapeHtml(p.title)}</div>
                  <div class="font-mono text-[11px] text-slate-400">${escapeHtml(p.id)} • ${escapeHtml(p.item_count)} video(s) • ${escapeHtml(p.privacy)}</div>
                </div>
                <a href="${escapeHtml(p.url)}" target="_blank" class="text-sky-400 hover:underline shrink-0">Open ↗</a>
              </div>`
            )
            .join("");
        }
      }
      showToast(`Loaded ${(data.playlists || []).length} channel playlist(s)!`);
    } catch (err) {
      showToast(err.message, false);
    }
  });

  on("btn-save-anchor", "click", async () => {
    try {
      await api("/api/anchors", {
        method: "POST",
        body: JSON.stringify({
          id: byId("edit-anchor-id")?.value || "",
          name: byId("edit-anchor-name")?.value || "",
          gender: byId("edit-anchor-gender")?.value || "male",
          tagline: byId("edit-anchor-tagline")?.value || "",
          gemini_voice: byId("edit-anchor-gemini-voice")?.value || "Orus",
          voice_style: byId("edit-anchor-style")?.value || "",
          tts_voice: byId("edit-anchor-voice")?.value || "ta-IN-ValluvarNeural",
          bass_boost_db: Number(byId("edit-anchor-bass")?.value ?? 0),
          accent_color: byId("edit-anchor-color")?.value || "#f5d033",
          tts_rate: byId("edit-anchor-rate")?.value || "+5%",
          tts_pitch: byId("edit-anchor-pitch")?.value || "+0Hz",
        }),
      });
      byId("anchor-editor")?.classList.add("hidden");
      showToast("Voice model saved!");
      await loadOverview();
    } catch (err) {
      showToast(err.message, false);
    }
  });

  on("set-schedule-preset", "change", (e) => {
    const p = e.target.value;
    if (SCHEDULE_PRESET_CRONS[p]) {
      setVal("set-schedule-cron", SCHEDULE_PRESET_CRONS[p]);
    }
    updateScheduleQuotaBanner();
  });
  on("set-video-mode", "change", updateScheduleQuotaBanner);
  on("set-visual-style", "change", updateScheduleQuotaBanner);
  on("set-episode-format", "change", updateScheduleQuotaBanner);

  on("btn-enable-all-100-animated", "click", async () => {
    try {
      await api("/api/series/preset", { method: "POST", body: JSON.stringify({ preset: "enable_all" }) });
      await api("/api/settings", {
        method: "PUT",
        body: JSON.stringify({
          mixer_mode: "round_robin",
          visual_style: "animated_100",
          episode_format: "shorts_focused",
          video_mode: "short",
          ai_broll_clip_count: 10,
        }),
      });
      showToast("Enabled 🎬 100% AI-Animated + Lip-Sync Visual Style across ALL 10 Genres!");
      await loadOverview();
    } catch (err) {
      showToast(err.message, false);
    }
  });

  on("btn-save-schedule", "click", async () => {
    try {
      await api("/api/settings", {
        method: "PUT",
        body: JSON.stringify({
          scheduler_enabled: !!byId("set-scheduler-enabled")?.checked,
          schedule_preset: byId("set-schedule-preset")?.value,
          schedule_cron: (byId("set-schedule-cron")?.value || "").trim(),
          schedule_timezone: (byId("set-schedule-tz")?.value || "Asia/Kolkata").trim(),
          video_mode: byId("set-video-mode")?.value,
          mixer_mode: byId("set-mixer-mode")?.value,
          visual_style: byId("set-visual-style")?.value,
          episode_format: byId("set-episode-format")?.value,
          content_mode: byId("set-content-mode")?.value,
          caption_style: byId("set-caption-style")?.value,
          voice_modulation_style: byId("set-voice-modulation")?.value,
          execution_backend: byId("set-execution-backend")?.value,
          language: byId("set-language")?.value,
          target_long_minutes: Number(byId("set-long-min")?.value || 10),
          ai_broll_clip_count: Number(byId("set-broll-count")?.value ?? 4),
          topic_niche: (byId("set-topic-niche")?.value || "").trim(),
          blocked_keywords: (byId("set-blocked-keywords")?.value || "").trim(),
          rss_feeds: collectRssFeeds(),
        }),
      });
      showToast("Schedule, style & RSS feeds saved!");
      await loadOverview();
    } catch (err) {
      showToast(err.message, false);
    }
  });

  on("btn-save-youtube", "click", async () => {
    try {
      await api("/api/settings", {
        method: "PUT",
        body: JSON.stringify({
          youtube_privacy: byId("set-yt-privacy")?.value,
          youtube_category_id: byId("set-yt-category")?.value,
          channel_display_name: (byId("set-channel-name")?.value || "").trim(),
          contains_synthetic_media: !!byId("set-synthetic-media")?.checked,
          delete_source_after_upload: !!byId("set-delete-after")?.checked,
          default_hashtags: (byId("set-hashtags")?.value || "").trim(),
          description_footer: (byId("set-desc-footer")?.value || "").trim(),
        }),
      });
      showToast("YouTube & cleanup settings saved!");
      await loadOverview();
    } catch (err) {
      showToast(err.message, false);
    }
  });

  on("btn-export-yt-secret", "click", async () => {
    try {
      const data = await api("/api/youtube/export-secret");
      await navigator.clipboard.writeText(data.value);
      showToast(`Copied YOUTUBE_TOKEN_JSON for "${data.channel_title}"! Paste it in GitHub Repo Secrets.`);
    } catch (err) {
      showToast(err.message, false);
    }
  });

  on("btn-ping-gpu", "click", async () => {
    const gwEl = byId("gpu-worker-status");
    if (gwEl) {
      gwEl.className = "text-xs mt-1 text-amber-300 font-semibold";
      gwEl.textContent = "⏳ Pinging Free GPU Video Server...";
    }
    try {
      const res = await api("/api/gpu-worker/ping", { method: "POST" });
      if (res.online) {
        const msg = `🟢 LIVE & READY (${res.latency_ms}ms) — ${res.gpu || "Free GPU"} • ${res.model || "Video AI"} • Clips animated: ${res.clips_served ?? 0}`;
        if (gwEl) {
          gwEl.className = "text-xs mt-1 text-emerald-400 font-bold";
          gwEl.textContent = msg;
        }
        showToast("Free GPU Video Server is ONLINE and ready to animate!");
      } else {
        const msg = `🔴 GPU Server Offline (${res.error || "unreachable"}) — start Cell 3 in Google Colab / Kaggle to reconnect.`;
        if (gwEl) {
          gwEl.className = "text-xs mt-1 text-amber-300 font-semibold";
          gwEl.textContent = msg;
        }
        showToast("GPU Video Server is offline — run the Colab/Kaggle notebook to reconnect.", false);
      }
    } catch (err) {
      if (gwEl) {
        gwEl.className = "text-xs mt-1 text-red-400";
        gwEl.textContent = `Ping failed: ${err.message}`;
      }
      showToast(err.message, false);
    }
  });

  on("btn-save-providers", "click", async () => {
    try {
      await api("/api/settings", {
        method: "PUT",
        body: JSON.stringify({
          github_owner: (byId("set-gh-owner")?.value || "").trim(),
          github_repo: (byId("set-gh-repo")?.value || "").trim(),
          github_branch: (byId("set-gh-branch")?.value || "main").trim(),
          github_workflow_file: (byId("set-gh-workflow")?.value || "render_and_upload.yml").trim(),
          llm_primary: byId("set-llm-primary")?.value,
          gemini_model: (byId("set-gemini-model")?.value || "").trim(),
          groq_model: (byId("set-groq-model")?.value || "").trim(),
          tts_provider: byId("set-tts-provider")?.value,
          image_provider: byId("set-image-provider")?.value,
          hf_video_space: (byId("set-hf-video-space")?.value || "").trim(),
          modal_video_url: (byId("set-modal-video-url")?.value || "").trim(),
          hf_lipsync_space: (byId("set-hf-lipsync-space")?.value || "").trim(),
          hf_space_timeout_sec: Number(byId("set-hf-timeout")?.value || 140),
        }),
      });
      showToast("Free AI & GitHub settings saved!");
      await loadOverview();
    } catch (err) {
      showToast(err.message, false);
    }
  });

  on("btn-git-check", "click", async () => {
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
    const outEl = byId("git-pull-output");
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

  on("btn-git-pull", "click", triggerGitPullFromUI);
  on("btn-hdr-git-pull", "click", triggerGitPullFromUI);

  loadOverview();
});
