import { state, hooks, el, showToast, injectAIPrompt } from "./state.js";

const MIRLI_STORAGE_KEY = "eg_workbench_mirli_url";

let audioItems = [];
let soundGroups = [];
let audioFilter = "all";
let audioBusy = false;
let previewAudio = null;
let mirliOnline = false;

function randomVariationSeed() {
  const buf = new Uint32Array(1);
  crypto.getRandomValues(buf);
  return (buf[0] % 2147483646) + 1;
}

const CATEGORY_LABELS = {
  sfx: "动作音效",
  ui: "界面提示",
  ambient: "环境风声",
};

const SOURCE_LABELS = {
  procedural_sfx: "程序化合成",
  hybrid_mirli_procedural: "AI + 程序化混合",
  mirli_stable_audio_3: "Mirli AI",
  uploaded: "本地上传",
};

const SCOPE_LABELS = {
  project: "项目覆盖",
  base: "基础包",
  missing: "待生成",
};

function formatErr(data, status) {
  return data?.error?.message || (typeof data?.error === "string" ? data.error : "") || `HTTP ${status}`;
}

function getMirliUrl() {
  const input = el("audio-mirli-url");
  return (input ? input.value : localStorage.getItem(MIRLI_STORAGE_KEY) || "http://127.0.0.1:17494").trim();
}

function getDefaultProvider() {
  return el("audio-default-provider")?.value || "auto";
}

function getFallbackProcedural() {
  const cb = el("audio-fallback-procedural");
  return cb ? cb.checked : true;
}

function renderAudioStatus(data) {
  const bMirli = el("audio-badge-mirli");
  const bFfmpeg = el("audio-badge-ffmpeg");
  const bSummary = el("audio-badge-summary");

  mirliOnline = Boolean(data?.mirli?.reachable);
  if (bMirli) {
    const ok = mirliOnline;
    bMirli.textContent = ok
      ? `Mirli AI (${data.mirli.url || "本地"}) · 在线`
      : "Mirli AI · 离线（可用程序化合成 / 自动回退）";
    bMirli.className = `art-badge ${ok ? "ok" : "warn"}`;
  }
  if (bFfmpeg) {
    const ok = Boolean(data?.ffmpeg);
    bFfmpeg.textContent = ok ? "OGG Vorbis 编码 · 就绪" : "音频编码 · WAV 模式";
    bFfmpeg.className = `art-badge ${ok ? "ok" : ""}`;
  }
  if (bSummary) {
    const total = Number(data?.total || 0);
    const present = Number(data?.present_count || 0);
    bSummary.textContent = `已就绪音效: ${present} / ${total}`;
    bSummary.className = `art-badge ${present >= total && total > 0 ? "ok" : "warn"}`;
  }
}

function renderAudioCues() {
  const box = el("audio-cues-list");
  if (!box) return;
  box.textContent = "";

  const filtered = audioItems.filter((item) => audioFilter === "all" || item.category === audioFilter);
  if (filtered.length === 0) {
    const empty = document.createElement("p");
    empty.className = "muted";
    empty.textContent = "当前分类下暂无音效条目。";
    box.appendChild(empty);
    return;
  }

  filtered.forEach((item) => {
    const card = document.createElement("div");
    card.className = "audio-cue-card";
    card.dataset.cueId = item.id;

    const head = document.createElement("div");
    head.className = "audio-cue-head";

    const titleWrap = document.createElement("div");
    titleWrap.className = "audio-cue-title-wrap";

    const titleStrong = document.createElement("strong");
    titleStrong.textContent = item.title && item.title !== item.id ? `${item.title}` : item.id;
    const idCode = document.createElement("code");
    idCode.className = "audio-cue-id";
    idCode.textContent = item.id;
    titleWrap.append(titleStrong, idCode);

    const badges = document.createElement("div");
    badges.className = "audio-cue-badges";

    const catBadge = document.createElement("span");
    catBadge.className = "art-badge";
    catBadge.textContent = CATEGORY_LABELS[item.category] || item.category || "音效";

    const scopeBadge = document.createElement("span");
    scopeBadge.className = `art-badge ${item.exists ? "ok" : "warn"}`;
    scopeBadge.textContent = SCOPE_LABELS[item.scope] || (item.exists ? "已就绪" : "待生成");
    badges.append(catBadge, scopeBadge);

    if (item.source) {
      const srcBadge = document.createElement("span");
      srcBadge.className = "art-badge";
      srcBadge.textContent = SOURCE_LABELS[item.source] || item.source;
      badges.appendChild(srcBadge);
    }

    if (item.duration_sec > 0) {
      const qaBadge = document.createElement("span");
      qaBadge.className = "audio-cue-metrics";
      const durText = `${Number(item.duration_sec).toFixed(2)}s`;
      const peakText = typeof item.peak_db === "number" && item.peak_db !== 0 ? ` · 峰值 ${Number(item.peak_db).toFixed(1)} dB` : "";
      qaBadge.textContent = durText + peakText;
      badges.appendChild(qaBadge);
    }

    head.append(titleWrap, badges);
    card.appendChild(head);

    const boundList = Array.isArray(item.bound_to) ? item.bound_to : [];
    const boundRow = document.createElement("div");
    boundRow.className = "audio-bound-row";
    if (boundList.length > 0) {
      const boundLbl = document.createElement("span");
      boundLbl.className = "audio-bound-label";
      boundLbl.textContent = "绑定对象：";
      boundRow.appendChild(boundLbl);
      boundList.forEach((refText) => {
        const badge = document.createElement("span");
        badge.className = "audio-bound-badge";
        badge.textContent = refText;
        boundRow.appendChild(badge);
      });
      card.appendChild(boundRow);
    } else if (item.category !== "ambient") {
      const hint = document.createElement("span");
      hint.className = "muted";
      hint.textContent = "未直接绑定到材质组或单个对象（可作为全局默认回退，或在方块/物品/角色中选用）";
      boundRow.appendChild(hint);
      card.appendChild(boundRow);
    }

    if (item.source === "procedural_sfx" || !item.exists) {
      const hint = document.createElement("p");
      hint.className = "audio-procedural-hint muted";
      if (mirliOnline) {
        hint.textContent =
          item.layer === "transient"
            ? "当前文件来自程序化合成。Mirli AI 已在线：将「方式」选为「AI + 程序化混合」或「纯 Mirli AI」即可按提示词生成。"
            : "当前文件来自程序化合成。Mirli AI 已在线：直接点击「重新生成」即可按下方提示词用 AI 重新生成。";
      } else {
        hint.textContent = "Mirli AI 未连接，将使用程序化合成：它不读取提示词，每次「重新生成」会随机出一个新的音高 / 明暗 / 衰减变体。";
      }
      card.appendChild(hint);
    }

    if (item.exists && item.audio_url) {
      const playerRow = document.createElement("div");
      playerRow.className = "audio-player-row";
      const audioEl = document.createElement("audio");
      audioEl.controls = true;
      audioEl.preload = "metadata";
      audioEl.src = item.audio_url;
      audioEl.className = "audio-inline-player";
      playerRow.appendChild(audioEl);
      card.appendChild(playerRow);
    }

    const promptInput = document.createElement("textarea");
    promptInput.className = "art-gap-prompt";
    promptInput.rows = 2;
    promptInput.value = item.prompt || "";
    promptInput.placeholder = "输入声音风格与材质描述（英文提示词用于 Mirli AI 生成，程序化合成无需 AI 也可秒出）";
    promptInput.setAttribute("aria-label", `${item.id} 音效生成提示词`);
    card.appendChild(promptInput);

    const controls = document.createElement("div");
    controls.className = "audio-cue-controls";

    const durLabel = document.createElement("label");
    durLabel.className = "control-label";
    const durSpan = document.createElement("span");
    durSpan.textContent = "时长(秒)";
    const durInput = document.createElement("input");
    durInput.type = "number";
    durInput.min = "0.08";
    durInput.max = "30";
    durInput.step = "0.05";
    durInput.value = String(item.duration || 0.4);
    durInput.className = "audio-duration-input";
    durLabel.append(durSpan, durInput);

    const provLabel = document.createElement("label");
    provLabel.className = "control-label";
    const provSpan = document.createElement("span");
    provSpan.textContent = "方式";
    const provSelect = document.createElement("select");
    [
      ["", "跟随顶部默认"],
      ["procedural", "纯程序化波形合成 (免 AI)"],
      ["hybrid", "AI + 程序化起音混合"],
      ["mirli", "纯 Mirli AI 生成"],
    ].forEach(([val, text]) => {
      const opt = document.createElement("option");
      opt.value = val;
      opt.textContent = text;
      provSelect.appendChild(opt);
    });
    provLabel.append(provSpan, provSelect);

    const actions = document.createElement("div");
    actions.className = "audio-cue-btn-group";

    const genBtn = document.createElement("button");
    genBtn.type = "button";
    genBtn.className = "btn btn-primary btn-sm";
    genBtn.textContent = item.exists ? "重新生成" : "立即生成";
    genBtn.addEventListener("click", async () => {
      const chosenProvider = provSelect.value || getDefaultProvider();
      const durVal = Number.parseFloat(durInput.value);
      await generateSingleCue({
        asset_id: item.id,
        title: item.title || "",
        category: item.category || "sfx",
        loop: Boolean(item.loop),
        duration: Number.isFinite(durVal) && durVal > 0 ? durVal : item.duration || 0.4,
        prompt: promptInput.value.trim(),
        provider: chosenProvider,
        variation: item.exists ? randomVariationSeed() : 0,
        button: genBtn,
      });
    });

    const uploadLabel = document.createElement("label");
    uploadLabel.className = "btn btn-ghost btn-sm audio-upload-btn";
    uploadLabel.textContent = "上传 .ogg/.wav";
    const fileInput = document.createElement("input");
    fileInput.type = "file";
    fileInput.accept = ".ogg,.wav,audio/ogg,audio/wav";
    fileInput.hidden = true;
    fileInput.addEventListener("change", async () => {
      if (fileInput.files && fileInput.files[0]) {
        await uploadAudioFile(item.id, item.category || "sfx", Boolean(item.loop), fileInput.files[0]);
        fileInput.value = "";
      }
    });
    uploadLabel.appendChild(fileInput);

    actions.append(genBtn, uploadLabel);
    controls.append(durLabel, provLabel, actions);
    card.appendChild(controls);
    box.appendChild(card);
  });
}

function buildCueOptionLabel(it) {
  return it.title && it.title !== it.id ? `${it.title} (${it.id})` : it.id;
}

function populateGroupActionSelect(sel, currentVal, fallbackCue) {
  sel.textContent = "";
  const defOpt = document.createElement("option");
  defOpt.value = "";
  defOpt.textContent = fallbackCue ? `— 全局默认 (${fallbackCue}) —` : "— 不触发 / 全局默认 —";
  sel.appendChild(defOpt);

  let seenCurrent = !currentVal;
  audioItems.forEach((it) => {
    if (it.category === "ambient") return;
    const opt = document.createElement("option");
    opt.value = it.id;
    opt.textContent = buildCueOptionLabel(it);
    if (it.id === currentVal) seenCurrent = true;
    sel.appendChild(opt);
  });
  if (!seenCurrent && currentVal) {
    const customOpt = document.createElement("option");
    customOpt.value = currentVal;
    customOpt.textContent = currentVal;
    sel.appendChild(customOpt);
  }
  sel.value = currentVal || "";
}

async function saveSoundGroupRecord(key, payload, button) {
  const origText = button ? button.textContent : "";
  if (button) {
    button.disabled = true;
    button.textContent = "保存中...";
  }
  try {
    const res = await fetch(`/api/v1/workbench/sound-groups/${encodeURIComponent(key)}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        project_id: state.activeProjectId || "",
        ...payload,
      }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      showToast(`保存材质音色组失败：${formatErr(data, res.status)}`);
      return false;
    }
    showToast(`已保存材质音色组「${payload.name || key}」`);
    await Promise.all([loadAudioCatalog(), hooks.loadCatalog?.()]);
    return true;
  } catch (err) {
    showToast(`保存材质音色组异常：${err.message}`);
    return false;
  } finally {
    if (button) {
      button.disabled = false;
      button.textContent = origText;
    }
  }
}

function renderSoundGroups() {
  const box = el("audio-groups-list");
  if (!box) return;
  box.textContent = "";

  if (!Array.isArray(soundGroups) || soundGroups.length === 0) {
    const empty = document.createElement("p");
    empty.className = "muted";
    empty.textContent = "当前暂无材质音色组，可点击右上角新增。";
    box.appendChild(empty);
    return;
  }

  const actionsMeta = [
    ["break", "挖掘破碎", "block_break"],
    ["place", "放置落定", "block_place"],
    ["step", "行走脚步", "player_footstep"],
    ["interact", "右键交互", ""],
  ];

  soundGroups.forEach((g) => {
    const card = document.createElement("div");
    card.className = "sound-group-card";

    const head = document.createElement("div");
    head.className = "sound-group-head";

    const titleWrap = document.createElement("div");
    titleWrap.className = "audio-cue-title-wrap";
    const nameInput = document.createElement("input");
    nameInput.type = "text";
    nameInput.className = "sound-group-name-input";
    nameInput.value = g.name || g.key;
    nameInput.setAttribute("aria-label", `${g.key} 材质组名称`);
    const keyCode = document.createElement("code");
    keyCode.className = "audio-cue-id";
    keyCode.textContent = g.key;
    titleWrap.append(nameInput, keyCode);

    const saveBtn = document.createElement("button");
    saveBtn.type = "button";
    saveBtn.className = "btn btn-primary btn-sm";
    saveBtn.textContent = "保存材质组";

    head.append(titleWrap, saveBtn);
    card.appendChild(head);

    const grid = document.createElement("div");
    grid.className = "sound-overrides-grid";
    const selectsByAction = {};

    actionsMeta.forEach(([actKey, actLabel, fallbackCue]) => {
      const field = document.createElement("div");
      field.className = "sound-field";

      const lbl = document.createElement("label");
      const selId = `sg-${g.key}-${actKey}`;
      lbl.setAttribute("for", selId);
      lbl.textContent = actLabel;

      const row = document.createElement("div");
      row.className = "sound-select-row";

      const sel = document.createElement("select");
      sel.id = selId;
      populateGroupActionSelect(sel, g[actKey] || "", fallbackCue);
      selectsByAction[actKey] = sel;

      const playBtn = document.createElement("button");
      playBtn.type = "button";
      playBtn.className = "btn btn-ghost btn-sm btn-sfx-preview";
      playBtn.textContent = "▶";
      playBtn.title = `试听${actLabel}音效`;
      playBtn.setAttribute("aria-label", `试听 ${g.name || g.key} ${actLabel}音效`);
      playBtn.addEventListener("click", () => {
        const chosen = sel.value || fallbackCue;
        if (!chosen) {
          showToast("该动作未绑定音效");
          return;
        }
        playAudioCuePreview(chosen);
      });

      row.append(sel, playBtn);
      field.append(lbl, row);
      grid.appendChild(field);
    });

    saveBtn.addEventListener("click", async () => {
      await saveSoundGroupRecord(
        g.key,
        {
          name: nameInput.value.trim() || g.key,
          break: selectsByAction.break.value,
          place: selectsByAction.place.value,
          step: selectsByAction.step.value,
          interact: selectsByAction.interact.value,
        },
        saveBtn
      );
    });

    card.appendChild(grid);
    box.appendChild(card);
  });
}

export async function ensureAudioCatalogLoaded(force = false) {
  const pid = state.activeProjectId || "";
  if (!force && state.audioCatalog.loaded && state.audioCatalog.projectId === pid && state.audioCatalog.items.length > 0) {
    return state.audioCatalog;
  }
  await loadAudioCatalog();
  return state.audioCatalog;
}

export async function playAudioCuePreview(cueId) {
  const id = String(cueId || "").trim();
  if (!id) {
    showToast("当前未选择音效");
    return;
  }
  await ensureAudioCatalogLoaded();
  const item = audioItems.find((it) => it.id === id);
  if (!item || !item.exists || !item.audio_url) {
    showToast(`音效 ${id} 尚未生成音频文件，可前往「音效工坊」一键生成`);
    return;
  }
  try {
    if (previewAudio) {
      previewAudio.pause();
      previewAudio.currentTime = 0;
    }
    previewAudio = new Audio(item.audio_url);
    await previewAudio.play();
  } catch (err) {
    showToast(`试听播放失败：${err.message}`);
  }
}

export async function focusAudioCueInWorkshop(cueId = "") {
  document.querySelectorAll("dialog[open]").forEach((dlg) => dlg.close());
  if (audioFilter !== "all") {
    audioFilter = "all";
    document.querySelectorAll("#audio-filter-pills .pill").forEach((p) => {
      p.classList.toggle("active", (p.getAttribute("data-audio-filter") || "all") === "all");
    });
  }
  el("tab-audio")?.click();
  await ensureAudioCatalogLoaded(true);
  const id = String(cueId || "").trim();
  if (id) {
    const targetCard = Array.from(document.querySelectorAll(".audio-cue-card")).find((c) => c.dataset.cueId === id);
    if (targetCard) {
      targetCard.scrollIntoView({ behavior: "smooth", block: "center" });
      targetCard.classList.add("audio-cue-highlight");
      setTimeout(() => targetCard.classList.remove("audio-cue-highlight"), 2200);
      return;
    }
  }
  const drawer = el("audio-groups-drawer");
  if (drawer) {
    drawer.open = true;
    drawer.scrollIntoView({ behavior: "smooth", block: "start" });
  }
}

export async function loadAudioCatalog() {
  const pid = state.activeProjectId || "";
  const mirliUrl = getMirliUrl();
  const q = new URLSearchParams();
  if (pid) q.set("project_id", pid);
  if (mirliUrl) q.set("mirli_url", mirliUrl);

  try {
    const res = await fetch(`/api/v1/workbench/audio/catalog?${q.toString()}`);
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      showToast(`加载音效清单失败：${formatErr(data, res.status)}`);
      return;
    }
    audioItems = Array.isArray(data.items) ? data.items : [];
    soundGroups = Array.isArray(data.sound_groups) ? data.sound_groups : [];
    state.audioCatalog = {
      loaded: true,
      projectId: pid,
      items: audioItems,
      soundGroups,
    };
    renderAudioStatus(data);
    renderSoundGroups();
    renderAudioCues();
  } catch (err) {
    showToast(`加载音效清单异常：${err.message}`);
  }
}

async function generateSingleCue({ asset_id, title, category, loop, duration, prompt, provider, variation = 0, button }) {
  if (audioBusy) {
    showToast("正在执行上一项音效任务，请稍候...");
    return;
  }
  audioBusy = true;
  const origText = button ? button.textContent : "";
  if (button) {
    button.disabled = true;
    button.textContent = "生成中...";
  }
  try {
    const res = await fetch("/api/v1/workbench/audio/generate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        project_id: state.activeProjectId || "",
        asset_id,
        title,
        category,
        loop,
        duration,
        prompt,
        provider: provider || "auto",
        fallback_procedural: getFallbackProcedural(),
        mirli_url: getMirliUrl(),
        variation,
      }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      showToast(`生成 ${asset_id} 失败：${formatErr(data, res.status)}`);
      return;
    }
    const srcLabel = SOURCE_LABELS[data.source] || data.source || "已完成";
    const variantNote = data.source === "procedural_sfx" && variation > 0 ? `，新变体 #${String(variation).slice(-4)}` : "";
    showToast(`已生成音效 ${asset_id}（${srcLabel}${variantNote}），正在自动试听`);
    await loadAudioCatalog();
    await playAudioCuePreview(asset_id);
  } catch (err) {
    showToast(`生成请求异常：${err.message}`);
  } finally {
    audioBusy = false;
    if (button) {
      button.disabled = false;
      button.textContent = origText;
    }
  }
}

async function generateStarterPack() {
  if (audioBusy) {
    showToast("正在执行上一项音效任务，请稍候...");
    return;
  }
  const btn = el("btn-audio-generate-starter");
  audioBusy = true;
  if (btn) {
    btn.disabled = true;
    btn.textContent = "批量生成中...";
  }
  try {
    const res = await fetch("/api/v1/workbench/audio/generate-starter", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        project_id: state.activeProjectId || "",
        provider: getDefaultProvider(),
        fallback_procedural: getFallbackProcedural(),
        mirli_url: getMirliUrl(),
      }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      showToast(`批量生成失败：${formatErr(data, res.status)}`);
      return;
    }
    showToast(`已生成 ${data.count || 0} 条项目音效，可直接点击试听`);
    await loadAudioCatalog();
  } catch (err) {
    showToast(`批量生成请求异常：${err.message}`);
  } finally {
    audioBusy = false;
    if (btn) {
      btn.disabled = false;
      btn.textContent = "一键生成全套项目音效";
    }
  }
}

async function uploadAudioFile(assetId, category, loop, file) {
  const q = new URLSearchParams();
  if (state.activeProjectId) q.set("project_id", state.activeProjectId);
  if (category) q.set("category", category);
  q.set("loop", loop ? "true" : "false");

  const form = new FormData();
  form.append("file", file);

  try {
    const res = await fetch(`/api/v1/workbench/audio/upload/${encodeURIComponent(assetId)}?${q.toString()}`, {
      method: "POST",
      body: form,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      showToast(`上传 ${assetId} 失败：${formatErr(data, res.status)}`);
      return;
    }
    showToast(`已上传音频 ${assetId}.${data.format || "ogg"}`);
    await loadAudioCatalog();
  } catch (err) {
    showToast(`上传异常：${err.message}`);
  }
}

export function initAudio() {
  hooks.loadAudioCatalog = loadAudioCatalog;
  hooks.ensureAudioCatalogLoaded = ensureAudioCatalogLoaded;
  hooks.playAudioCuePreview = playAudioCuePreview;
  hooks.focusAudioCueInWorkshop = focusAudioCueInWorkshop;

  const newGroupCard = el("audio-new-group-card");
  el("btn-audio-group-toggle-new")?.addEventListener("click", () => {
    if (newGroupCard) {
      newGroupCard.hidden = !newGroupCard.hidden;
      if (!newGroupCard.hidden) el("audio-group-new-key")?.focus();
    }
  });
  el("btn-audio-group-cancel-new")?.addEventListener("click", () => {
    if (newGroupCard) newGroupCard.hidden = true;
  });
  el("btn-audio-group-create-btn")?.addEventListener("click", async () => {
    const key = (el("audio-group-new-key")?.value || "").trim();
    const name = (el("audio-group-new-name")?.value || "").trim() || key;
    if (!/^[a-z0-9_]+$/.test(key)) {
      showToast("材质组标识只能包含小写字母、数字和下划线（例如 crystal）");
      el("audio-group-new-key")?.focus();
      return;
    }
    const ok = await saveSoundGroupRecord(
      key,
      { name, break: "block_break", place: "block_place", step: "player_footstep", interact: "" },
      el("btn-audio-group-create-btn")
    );
    if (ok) {
      if (newGroupCard) newGroupCard.hidden = true;
      if (el("audio-group-new-key")) el("audio-group-new-key").value = "";
      if (el("audio-group-new-name")) el("audio-group-new-name").value = "";
    }
  });

  const mirliInput = el("audio-mirli-url");
  if (mirliInput) {
    const saved = localStorage.getItem(MIRLI_STORAGE_KEY);
    if (saved) mirliInput.value = saved;
    mirliInput.addEventListener("change", () => {
      const val = mirliInput.value.trim();
      if (val) localStorage.setItem(MIRLI_STORAGE_KEY, val);
    });
  }

  el("btn-audio-probe")?.addEventListener("click", () => {
    const val = getMirliUrl();
    if (val) localStorage.setItem(MIRLI_STORAGE_KEY, val);
    loadAudioCatalog();
  });

  el("btn-audio-refresh")?.addEventListener("click", loadAudioCatalog);
  el("btn-audio-generate-starter")?.addEventListener("click", generateStarterPack);

  el("btn-audio-ask-ai")?.addEventListener("click", () => {
    injectAIPrompt(
      "请使用 game-audio-workflow 技能扫描当前项目的音效缺口，结合游戏风格给出音效设计建议，并在确认后生成试听候选。",
      "audio",
      "catalog"
    );
  });

  const newFormCard = el("audio-new-cue-card");
  el("btn-audio-toggle-new")?.addEventListener("click", () => {
    if (newFormCard) {
      newFormCard.hidden = !newFormCard.hidden;
      if (!newFormCard.hidden) el("audio-new-id")?.focus();
    }
  });
  el("btn-audio-cancel-new")?.addEventListener("click", () => {
    if (newFormCard) newFormCard.hidden = true;
  });

  el("audio-new-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const asset_id = (el("audio-new-id")?.value || "").trim();
    const title = (el("audio-new-title")?.value || "").trim();
    const category = el("audio-new-category")?.value || "sfx";
    const duration = Number.parseFloat(el("audio-new-duration")?.value || "0.45") || 0.45;
    const loop = Boolean(el("audio-new-loop")?.checked);
    const prompt = (el("audio-new-prompt")?.value || "").trim();
    if (!/^[a-z0-9_]+$/.test(asset_id)) {
      showToast("音效标识只能包含小写字母、数字和下划线（例如 magic_chime）");
      return;
    }
    const submitBtn = el("btn-audio-create-submit");
    await generateSingleCue({
      asset_id,
      title,
      category,
      loop,
      duration,
      prompt,
      provider: getDefaultProvider(),
      button: submitBtn,
    });
    if (newFormCard) newFormCard.hidden = true;
    el("audio-new-form")?.reset();
  });

  document.querySelectorAll("#audio-filter-pills .pill").forEach((pill) => {
    pill.addEventListener("click", () => {
      document.querySelectorAll("#audio-filter-pills .pill").forEach((p) => p.classList.toggle("active", p === pill));
      audioFilter = pill.getAttribute("data-audio-filter") || "all";
      renderAudioCues();
    });
  });
}
