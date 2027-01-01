import { state, hooks, el, showToast, injectAIPrompt, getActiveProjectId, withProjectQuery, formatApiError } from "./state.js";
import { VoxelViewer3D } from "./viewer3d.js";

let viewer = null;
let status3d = { blender_available: false, providers: [], entities: {} };
let status3dProjectId = "";
const ANIM_SPEEDS = [1.0, 0.5, 1.5];
let animState = {
  clips: [],
  activeId: "idle",
  parts: [],
  speedIdx: 0,
  paused: false,
};
const STYLE_CHIPSET_LABELS = {
  "sunlit-cedar-voxel": "暖阳雪松体素",
  "crisp-minecraft-voxel": "经典像素方块（MC风）",
  "cozy-storybook-lowpoly": "温馨绘本低模",
  "dark-dungeon-voxel": "暗黑地牢体素",
};

function getStyleChipsetLabel(chipsetId) {
  const cid = String(chipsetId || "sunlit-cedar-voxel");
  return STYLE_CHIPSET_LABELS[cid] || cid;
}

let promptState = {
  viewMode: "single_3d",
  manualOverride: false,
  customPrompt: "",
  chipsetId: "sunlit-cedar-voxel",
  chipsetDirty: false,
  chipsetSyncSeq: 0,
  specLoadSeq: 0,
  lastProjectId: "",
  compileTimer: null,
};

function syncStyleChipsetSelectors(chipsetId) {
  const cid = String(chipsetId || "sunlit-cedar-voxel");
  promptState.chipsetId = cid;
  const chipSel = el("ent3d-style-chipset");
  if (chipSel && Array.from(chipSel.options).some((o) => o.value === cid)) {
    chipSel.value = cid;
  }
  const step2ChipSel = el("ent3d-step2-chipset");
  if (step2ChipSel && Array.from(step2ChipSel.options).some((o) => o.value === cid)) {
    step2ChipSel.value = cid;
  }
  const artBadge = el("art-style-summary");
  if (artBadge) {
    artBadge.textContent = `风格圣经: ${getStyleChipsetLabel(cid)}`;
  }
}

async function applyStyleChipsetToProject(chipsetId) {
  const cid = String(chipsetId || "sunlit-cedar-voxel");
  const pid = currentProjectId();
  promptState.lastProjectId = pid;
  promptState.chipsetDirty = true;
  const seq = ++promptState.chipsetSyncSeq;
  syncStyleChipsetSelectors(cid);
  try {
    const res = await fetch("/api/v1/workbench/art/style-chipsets/apply", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ project_id: pid, chipset_id: cid }),
    });
    const data = await res.json().catch(() => ({}));
    if (res.ok) {
      if (seq === promptState.chipsetSyncSeq && pid === currentProjectId()) {
        promptState.chipsetDirty = false;
        showToast(`已同步项目风格圣经：${getStyleChipsetLabel(cid)}`);
        await compilePromptPreview();
      }
      return true;
    }
    showToast(`套用风格失败：${data.error?.message || data.error || res.status}（当前仅临时选中，未写入 style.md）`);
    return false;
  } catch (err) {
    showToast(`套用风格异常：${err?.message || "网络错误"}（当前仅临时选中，未写入 style.md）`);
    return false;
  }
}

function currentProjectId() {
  return getActiveProjectId();
}

function collectSpecFromUI() {
  return {
    asset_kind: "entity_concept",
    view_mode: promptState.viewMode,
    archetype: el("ent3d-spec-archetype")?.value.trim() || "",
    silhouette: el("ent3d-spec-silhouette")?.value.trim() || "",
    outfit_gear: el("ent3d-spec-outfit")?.value.trim() || "",
    palette: el("ent3d-spec-palette")?.value.trim() || "",
    materials: el("ent3d-spec-materials")?.value.trim() || "",
    signature_props: el("ent3d-spec-props")?.value.trim() || "",
    mood: el("ent3d-spec-mood")?.value.trim() || "",
    manual_override: promptState.manualOverride,
    custom_prompt: promptState.manualOverride ? (el("ent3d-concept-prompt")?.value || "") : "",
  };
}

function updateViewModeUI(warnings = []) {
  document.querySelectorAll("#ent3d-view-mode-group [data-view-mode]").forEach((btn) => {
    btn.classList.toggle("active", btn.getAttribute("data-view-mode") === promptState.viewMode);
  });
  const warnBox = el("ent3d-view-warning");
  if (warnBox) {
    if (Array.isArray(warnings) && warnings.length > 0) {
      warnBox.textContent = warnings[0];
      warnBox.hidden = false;
    } else {
      warnBox.textContent = "";
      warnBox.hidden = true;
    }
  }
  const badge = el("ent3d-prompt-source-badge");
  const resetBtn = el("btn-ent3d-reset-prompt");
  if (badge) {
    badge.textContent = promptState.manualOverride
      ? "已手动微调"
      : `自动编译 · ${getStyleChipsetLabel(promptState.chipsetId)}`;
    badge.classList.toggle("manual", promptState.manualOverride);
  }
  if (resetBtn) {
    resetBtn.hidden = !promptState.manualOverride;
  }
  updateStep2ViewWarning();
}

function updateStep2ViewWarning() {
  const warn = el("ent3d-step2-view-warn");
  const pid = el("ent3d-provider")?.value || "local_voxel_blender";
  if (!warn) return;
  const isSingleImgApi = pid === "tripo3d" || pid === "meshy" || pid === "hunyuan3d" || pid === "trellis";
  if (isSingleImgApi && promptState.viewMode === "turnaround_sheet") {
    warn.textContent = "";
    const msg = document.createElement("span");
    msg.textContent = "当前概念图处于「三视图参考」模式，直接喂给单图生 3D API 容易生成粘连模型。";
    const fixBtn = document.createElement("button");
    fixBtn.type = "button";
    fixBtn.className = "btn btn-ghost btn-sm";
    fixBtn.style.marginLeft = "8px";
    fixBtn.textContent = "切回单图 3D 模式";
    fixBtn.addEventListener("click", () => {
      promptState.viewMode = "single_3d";
      compilePromptPreview();
    });
    warn.append(msg, fixBtn);
    warn.hidden = false;
  } else {
    warn.textContent = "";
    warn.hidden = true;
  }
}

async function loadStyleChipsets() {
  try {
    const res = await fetch("/api/v1/workbench/art/style-chipsets");
    if (!res.ok) return;
    const data = await res.json();
    const sel = el("ent3d-style-chipset");
    const step2Sel = el("ent3d-step2-chipset");
    if (!sel || !Array.isArray(data.chipsets)) return;
    const prev = promptState.chipsetId || step2Sel?.value || sel.value;
    sel.textContent = "";
    if (step2Sel) step2Sel.textContent = "";
    data.chipsets.forEach((c) => {
      if (c.id && c.title) STYLE_CHIPSET_LABELS[c.id] = c.title;
      const opt = document.createElement("option");
      opt.value = c.id;
      opt.textContent = c.title || getStyleChipsetLabel(c.id);
      if (c.summary) opt.title = c.summary;
      sel.appendChild(opt);
      if (step2Sel) {
        step2Sel.appendChild(opt.cloneNode(true));
      }
    });
    if (prev && Array.from(sel.options).some((o) => o.value === prev)) {
      sel.value = prev;
      if (step2Sel) step2Sel.value = prev;
    }
    updateStep2BlueprintBanner();
  } catch (err) {
    console.debug("loadStyleChipsets failed", err);
  }
}

async function loadEntityPromptSpec(ent) {
  if (!ent) return;
  const pid = currentProjectId();
  if (!pid) return;
  if (pid !== promptState.lastProjectId) {
    promptState.lastProjectId = pid;
    promptState.chipsetDirty = false;
  }
  const reqSeq = ++promptState.specLoadSeq;
  try {
    const url = `/api/v1/workbench/art/prompt/specs?project_id=${encodeURIComponent(pid)}&asset_id=${encodeURIComponent(ent.key)}&kind=entity_concept`;
    const res = await fetch(url);
    if (!res.ok) return;
    const data = await res.json();
    if (!data || !data.ok || reqSeq !== promptState.specLoadSeq) return;
    const spec = data.spec || {};
    promptState.viewMode = data.view_mode || spec.view_mode || "single_3d";
    promptState.manualOverride = !!data.manual_override;
    promptState.customPrompt = spec.custom_prompt || "";
    if (!promptState.chipsetDirty) {
      syncStyleChipsetSelectors(data.style_bible?.chipset_id || "sunlit-cedar-voxel");
    }
    if (el("ent3d-spec-archetype")) el("ent3d-spec-archetype").value = spec.archetype || "";
    if (el("ent3d-spec-silhouette")) el("ent3d-spec-silhouette").value = spec.silhouette || "";
    if (el("ent3d-spec-outfit")) el("ent3d-spec-outfit").value = spec.outfit_gear || "";
    if (el("ent3d-spec-palette")) el("ent3d-spec-palette").value = spec.palette || "";
    if (el("ent3d-spec-materials")) el("ent3d-spec-materials").value = spec.materials || "";
    if (el("ent3d-spec-props")) el("ent3d-spec-props").value = spec.signature_props || "";
    if (el("ent3d-spec-mood")) el("ent3d-spec-mood").value = spec.mood || "";

    const promptEl = el("ent3d-concept-prompt");
    if (promptEl && document.activeElement !== promptEl) {
      promptEl.value = data.prompt || "";
    }
    updateViewModeUI(data.warnings || []);
  } catch (err) {
    console.debug("loadEntityPromptSpec failed", err);
  }
}

async function compilePromptPreview() {
  const ent = getSelectedEntity();
  if (!ent) return;
  try {
    const res = await fetch("/api/v1/workbench/art/prompt/compile", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        project_id: currentProjectId(),
        asset_id: ent.key,
        kind: "entity_concept",
        view_mode: promptState.viewMode,
        spec: collectSpecFromUI(),
      }),
    });
    if (!res.ok) return;
    const data = await res.json();
    if (!data || !data.ok) return;
    if (!promptState.chipsetDirty) {
      promptState.chipsetId = data.style_bible?.chipset_id || promptState.chipsetId;
    }
    const promptEl = el("ent3d-concept-prompt");
    if (promptEl && !promptState.manualOverride) {
      promptEl.value = data.prompt || "";
    }
    updateViewModeUI(data.warnings || []);
  } catch (err) {
    console.debug("compilePromptPreview failed", err);
  }
}

function scheduleCompilePreview() {
  if (promptState.compileTimer) clearTimeout(promptState.compileTimer);
  promptState.compileTimer = setTimeout(() => compilePromptPreview(), 220);
}

function getSelectedEntity() {
  const list = state.catalog.entities || [];
  if (!list.length) return null;
  let ent = list.find((e) => e.key === state.selectedEntityKey);
  if (!ent) {
    ent = list[0];
    state.selectedEntityKey = ent.key;
  }
  return ent;
}

function getEntitySlug(ent) {
  return (ent && (ent.model || ent.sprite || ent.key)) || "hero";
}

function updateProviderUI() {
  const sel = el("ent3d-provider");
  const hint = el("ent3d-provider-hint");
  const voxelOpts = el("ent3d-voxel-options");
  if (!sel) return;
  const pid = sel.value || "local_voxel_blender";
  const prov = (status3d.providers || []).find((p) => p.id === pid);
  if (voxelOpts) voxelOpts.hidden = pid !== "local_voxel_blender";
  if (hint) {
    if (!prov) {
      hint.textContent = "";
      hint.hidden = true;
    } else if (prov.configured) {
      hint.textContent = prov.hint || "";
      hint.className = "provider-hint-box ok";
      hint.hidden = false;
    } else {
      const req = (prov.required_env || []).join(", ");
      hint.textContent = `未配置 (${req})：${prov.hint || ""}`;
      hint.className = "provider-hint-box warn";
      hint.hidden = false;
    }
  }
  updateStep2ViewWarning();
}

function updateStep2BlueprintBanner() {
  const ent = getSelectedEntity();
  const guard = el("ent3d-blueprint-guard");
  const genBtn = el("btn-ent3d-generate");
  const pid = el("ent3d-provider")?.value || "local_voxel_blender";
  const entInfo = ent ? ((status3d.entities || {})[ent.key] || {}) : {};
  const hasProjectBp = !!(entInfo.has_blueprint && entInfo.blueprint_scope === "project");
  const authoredBy = String(entInfo.blueprint_authored_by || "").toLowerCase();
  const isAICustom = hasProjectBp && (authoredBy === "agent" || authoredBy === "ai");
  const boxCount = Number(entInfo.blueprint_box_count || 0);
  const bpStyle = entInfo.blueprint_style_chipset ? ` · ${getStyleChipsetLabel(entInfo.blueprint_style_chipset)}` : "";

  if (guard) {
    if (pid === "local_voxel_blender" && hasProjectBp) {
      if (isAICustom) {
        guard.className = "provider-hint-box warn";
        guard.textContent = `当前角色已是 AI 精修蓝图（${boxCount} 块${bpStyle}）。保留造型请点「仅重编当前蓝图」，改风格或调细节请点「让左侧 AI 按当前风格精修 3D」；「用内置模板重置」会用通用占位模板整份覆盖。`;
      } else {
        guard.className = "provider-hint-box ok";
        guard.textContent = `当前项目已有 3D 蓝图（${boxCount} 块${bpStyle}）。保留现有蓝图重新导出请点「仅重编当前蓝图」。`;
      }
      guard.hidden = false;
    } else {
      guard.textContent = "";
      guard.hidden = true;
    }
  }

  if (genBtn && !genBtn.disabled) {
    if (pid !== "local_voxel_blender") {
      genBtn.className = "btn btn-amber";
      genBtn.textContent = "用当前引擎生成 3D";
      genBtn.title = "使用选定的外部 3D 生成服务生成模型";
    } else if (isAICustom) {
      genBtn.className = "btn btn-ghost btn-sm";
      genBtn.textContent = "用内置模板重置（覆盖蓝图）";
      genBtn.title = "不经过 AI，使用固定程序化模板整份覆盖当前 AI 精修蓝图（覆盖前会自动保存快照）";
    } else {
      genBtn.className = "btn btn-amber";
      genBtn.textContent = "用内置模板一键生成";
      genBtn.title = "使用内置风格模板快速生成占位 3D 角色";
    }
  }
}

export async function refresh3DStatus({ rerender = true } = {}) {
  try {
    const pid = currentProjectId();
    const res = await fetch(withProjectQuery("/api/v1/workbench/entities/3d/status"));
    if (!res.ok) return;
    const data = await res.json();
    if (data && data.ok) {
      status3d = data;
      status3dProjectId = pid;
      const sel = el("ent3d-provider");
      if (sel) {
        const prev = sel.value || "local_voxel_blender";
        sel.textContent = "";
        (data.providers || []).forEach((p) => {
          const opt = document.createElement("option");
          opt.value = p.id;
          opt.textContent = p.configured ? `${p.label} · 已就绪` : `${p.label} · 待配置`;
          sel.appendChild(opt);
        });
        if (Array.from(sel.options).some((o) => o.value === prev)) sel.value = prev;
      }
      updateProviderUI();
      updateStep2BlueprintBanner();
      if (rerender) {
        renderSelectedEntity3D();
      }
    }
  } catch (err) {
    console.debug("refresh3DStatus failed", err);
  }
}

function renderAnimPills() {
  const bar = el("ent3d-anim-pills");
  if (!bar) return;
  const clips = animState.clips.length
    ? animState.clips
    : [
        { id: "idle", label: "待机", source: "builtin" },
        { id: "walk", label: "行走", source: "builtin" },
        { id: "jump", label: "跳跃", source: "builtin" },
        { id: "swim", label: "游泳", source: "builtin" },
        { id: "tread", label: "漂浮", source: "builtin" },
        { id: "attack", label: "攻击", source: "builtin" },
        { id: "hurt", label: "受击", source: "builtin" },
      ];
  if (!clips.some((c) => c.id === animState.activeId)) {
    animState.activeId = clips[0]?.id || "idle";
  }
  bar.textContent = "";
  clips.forEach((clip) => {
    const isCustom = clip.source === "project" || clip.source === "custom";
    const wrap = document.createElement("span");
    wrap.className = `anim-pill-wrap${isCustom ? " is-custom" : ""}`;

    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `pill${clip.id === animState.activeId ? " active" : ""}${isCustom ? " anim-pill-custom" : ""}`;
    btn.setAttribute("data-anim-mode", clip.id);
    btn.textContent = clip.label || clip.id;
    btn.title = isCustom
      ? `${clip.id} (${clip.duration || "?"}s · 自定义动作)`
      : `${clip.id} (${clip.duration || "?"}s)`;
    btn.addEventListener("click", () => {
      animState.activeId = clip.id;
      bar.querySelectorAll("[data-anim-mode]").forEach((b) => {
        b.classList.toggle("active", b.getAttribute("data-anim-mode") === clip.id);
      });
      viewer?.setAnimation(clip.id);
    });
    wrap.appendChild(btn);

    if (isCustom) {
      const del = document.createElement("button");
      del.type = "button";
      del.className = "anim-pill-del";
      del.textContent = "×";
      del.title = clip.overrides_builtin ? `恢复内置「${clip.label || clip.id}」动作` : `删除自定义动作「${clip.label || clip.id}」`;
      del.addEventListener("click", async (e) => {
        e.stopPropagation();
        const ent = getSelectedEntity();
        if (!ent) return;
        const res = await fetch(
          withProjectQuery(`/api/v1/workbench/entities/${encodeURIComponent(ent.key)}/animations/${encodeURIComponent(clip.id)}`),
          {
            method: "DELETE",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ project_id: currentProjectId() }),
          }
        );
        const data = await res.json().catch(() => ({}));
        if (res.ok) {
          showToast(clip.overrides_builtin ? `已恢复默认动作：${clip.label || clip.id}` : `已删除动作：${clip.label || clip.id}`);
          await loadEntityAnimations(ent);
          await renderSelectedEntity3D();
        } else {
          showToast(`删除动作失败：${formatApiError(data, res.status)}`);
        }
      });
      wrap.appendChild(del);
    }

    bar.appendChild(wrap);
  });
}

async function loadEntityAnimations(ent) {
  if (!ent) return;
  try {
    const res = await fetch(withProjectQuery(`/api/v1/workbench/entities/${encodeURIComponent(ent.key)}/animations`));
    if (!res.ok) return;
    const data = await res.json();
    if (!data || !data.ok || !Array.isArray(data.clips)) return;
    animState.clips = data.clips;
    animState.parts = Array.isArray(data.parts) ? data.parts : [];
    viewer?.setClips(data.clips);
    renderAnimPills();
    viewer?.setAnimation(animState.activeId);
  } catch (err) {
    console.debug("loadEntityAnimations failed", err);
  }
}

export async function renderSelectedEntity3D() {
  const ent = getSelectedEntity();
  if (!ent) return;
  const slug = getEntitySlug(ent);
  const title = el("ent3d-selected-title");
  if (title) title.textContent = `${ent.name} (${ent.key}) · ${slug}.glb`;

  const promptEl = el("ent3d-concept-prompt");
  if (promptEl && document.activeElement !== promptEl && !promptEl.value) {
    promptEl.value =
      ent.art_prompt ||
      `Single isolated full-body 3D game character '${ent.name}' (${ent.key}), centered, front 3/4 view, neutral A-pose, clean solid light-grey background.`;
  }
  loadEntityPromptSpec(ent);
  loadEntityAnimations(ent);
  const pid = currentProjectId();
  if (pid && pid !== status3dProjectId) {
    refresh3DStatus({ rerender: false });
  }
  updateStep2BlueprintBanner();

  const normH = el("ent3d-norm-height");
  if (normH) normH.value = String(ent.height ?? 1.6);

  const actSlug = el("ent3d-activate-slug");
  if (actSlug) actSlug.textContent = `${slug}.glb`;

  const vt = ent.visual_type || "sprite_2d";
  document.querySelectorAll('input[name="ent3d-visual-mode"]').forEach((r) => {
    r.checked = r.value === vt;
  });

  // Concept preview
  const conceptImg = el("ent3d-concept-img");
  const pipImg = el("ent3d-pip-img");
  const conceptUrl = withProjectQuery(`/assets/concepts/entities/${encodeURIComponent(slug)}.png`, { t: Date.now() });
  const fallbackSpr = withProjectQuery(`/assets/sprites/${encodeURIComponent(ent.sprite || slug)}.png`, { t: Date.now() });
  if (conceptImg) {
    conceptImg.dataset.fallback = "0";
    conceptImg.onerror = () => {
      if (conceptImg.dataset.fallback === "0") {
        conceptImg.dataset.fallback = "1";
        conceptImg.src = fallbackSpr;
      }
    };
    conceptImg.src = conceptUrl;
  }
  if (pipImg) {
    pipImg.dataset.fallback = "0";
    pipImg.onerror = () => {
      if (pipImg.dataset.fallback === "0") {
        pipImg.dataset.fallback = "1";
        pipImg.src = fallbackSpr;
      }
    };
    pipImg.src = conceptUrl;
  }

  if (viewer) {
    viewer.setCollisionBox(ent.width ?? 0.6, ent.height ?? 1.6);
    const statsEl = el("ent3d-viewport-stats");
    try {
      const info = await viewer.loadGlb(withProjectQuery(`/assets/models/entities/${encodeURIComponent(slug)}.glb`, { t: Date.now() }));
      if (statsEl) {
        statsEl.textContent = `${info.triangles} 三角面 · ${info.parts.length} 部件 (${info.parts.join(", ") || "整模"})`;
      }
    } catch {
      if (statsEl) statsEl.textContent = "暂无 .glb 模型，可在右侧 Step 2 一键生成或上传";
    }
  }
}

export function selectEntity3D(entityKey) {
  state.selectedEntityKey = entityKey;
  hooks.renderEntities?.();
  renderSelectedEntity3D();
}

export function setEntity3DVisible(on) {
  if (!on) {
    viewer?.setVisible(false);
    return;
  }
  requestAnimationFrame(() => {
    viewer?.setVisible(true);
    renderSelectedEntity3D();
  });
}

export function initEntity3D() {
  hooks.selectEntity3D = selectEntity3D;
  hooks.renderSelectedEntity3D = renderSelectedEntity3D;
  hooks.refresh3DStatus = refresh3DStatus;
  hooks.setEntity3DVisible = setEntity3DVisible;

  const canvas = el("ent3d-canvas");
  const wrap = el("ent3d-canvas-wrap");
  if (canvas) viewer = new VoxelViewer3D(canvas, wrap);

  // 4-step pipeline tabs
  const stepTabs = Array.from(document.querySelectorAll('[data-ent3d-step]'));
  stepTabs.forEach((tab) => {
    tab.addEventListener("click", () => {
      const target = tab.getAttribute("data-ent3d-step");
      stepTabs.forEach((t) => t.setAttribute("aria-selected", String(t === tab)));
      ["ent3d-step-1", "ent3d-step-2", "ent3d-step-3", "ent3d-step-4"].forEach((id) => {
        const p = el(id);
        if (p) p.hidden = id !== target;
      });
    });
  });

  // Viewport controls
  document.querySelectorAll("[data-cam-preset]").forEach((btn) => {
    btn.addEventListener("click", () => viewer?.setCameraPreset(btn.getAttribute("data-cam-preset")));
  });
  renderAnimPills();
  el("btn-ent3d-anim-play")?.addEventListener("click", (e) => {
    animState.paused = !animState.paused;
    viewer?.setPaused(animState.paused);
    e.currentTarget.textContent = animState.paused ? "播放" : "暂停";
  });
  el("btn-ent3d-anim-speed")?.addEventListener("click", (e) => {
    animState.speedIdx = (animState.speedIdx + 1) % ANIM_SPEEDS.length;
    const spd = ANIM_SPEEDS[animState.speedIdx];
    viewer?.setPlaybackSpeed(spd);
    e.currentTarget.textContent = `${spd}×`;
  });
  el("btn-ent3d-ai-anim")?.addEventListener("click", () => {
    const ent = getSelectedEntity();
    if (!ent) return;
    const slug = getEntitySlug(ent);
    const partsTxt = animState.parts.length ? animState.parts.join(", ") : "Root, Head, Torso, ArmL, ArmR, LegL, LegR";
    const existingTxt = animState.clips.length ? animState.clips.map((c) => c.id).join(", ") : "idle, walk, jump, swim, tread, attack, hurt";
    injectAIPrompt(
      `请先调用 entity_list_animations(entity_key="${ent.key}") 查看当前部件与动作，再用 entity_upsert_animation 为角色「${ent.name}」(${ent.key}, ${slug}.glb) 新增或调整关键帧动作并自动烘焙进 .glb。当前可用部件：${partsTxt}；已有动作：${existingTxt}。我想要的动作效果：`,
      "entities_3d",
      ent.key
    );
  });
  el("btn-ent3d-wireframe")?.addEventListener("click", (e) => {
    const on = !e.currentTarget.classList.contains("active");
    e.currentTarget.classList.toggle("active", on);
    viewer?.setWireframe(on);
  });
  el("btn-ent3d-collision")?.addEventListener("click", (e) => {
    const on = !e.currentTarget.classList.contains("active");
    e.currentTarget.classList.toggle("active", on);
    viewer?.setShowCollision(on);
  });
  el("btn-ent3d-pip-toggle")?.addEventListener("click", (e) => {
    const pip = el("ent3d-pip");
    if (!pip) return;
    pip.hidden = !pip.hidden;
    e.currentTarget.classList.toggle("active", !pip.hidden);
  });

  // Step 1: Style Bible, View Mode, Slots & CreateArt Concept
  document.querySelectorAll("#ent3d-view-mode-group [data-view-mode]").forEach((btn) => {
    btn.addEventListener("click", () => {
      promptState.viewMode = btn.getAttribute("data-view-mode") || "single_3d";
      compilePromptPreview();
    });
  });

  [
    "ent3d-spec-archetype",
    "ent3d-spec-silhouette",
    "ent3d-spec-outfit",
    "ent3d-spec-palette",
    "ent3d-spec-materials",
    "ent3d-spec-props",
    "ent3d-spec-mood",
  ].forEach((id) => {
    el(id)?.addEventListener("input", scheduleCompilePreview);
  });

  el("ent3d-concept-prompt")?.addEventListener("input", () => {
    promptState.manualOverride = true;
    updateViewModeUI();
  });

  el("btn-ent3d-reset-prompt")?.addEventListener("click", () => {
    promptState.manualOverride = false;
    compilePromptPreview();
  });

  el("btn-ent3d-apply-style")?.addEventListener("click", async () => {
    const chipset_id = el("ent3d-style-chipset")?.value || "sunlit-cedar-voxel";
    await applyStyleChipsetToProject(chipset_id);
  });

  el("btn-ent3d-save-spec")?.addEventListener("click", async () => {
    const ent = getSelectedEntity();
    if (!ent) return;
    const res = await fetch(`/api/v1/workbench/art/prompt/specs/${encodeURIComponent(ent.key)}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        project_id: currentProjectId(),
        spec: collectSpecFromUI(),
        sync_entity: currentProjectId() === "__repo__",
      }),
    });
    const data = await res.json().catch(() => ({}));
    if (res.ok) {
      showToast(`已保存 ${ent.name} 的角色设定`);
      await loadEntityPromptSpec(ent);
    } else {
      showToast(`保存设定失败：${data.error?.message || data.error || res.status}`);
    }
  });

  el("btn-ent3d-ai-style")?.addEventListener("click", () => {
    injectAIPrompt(
      "请使用 art-prompt-direction 技能的 Workflow A：先读取当前项目 style.md 与可选风格芯片，向我提 1 轮 3-4 个带默认值的问题，确认后写入 workspace/context/style.md。",
      "art",
      "style"
    );
  });

  el("btn-ent3d-ai-grill")?.addEventListener("click", () => {
    const ent = getSelectedEntity();
    if (!ent) return;
    injectAIPrompt(
      `请使用 art-prompt-direction 技能的 Workflow B：先调用 art_get_prompt_spec 读取角色「${ent.name}」(${ent.key}) 的当前设定与风格圣经，向我提 1 轮 2-4 个带默认值的问题，确认后调用 art_upsert_prompt_spec 更新该角色的结构化提示词设定。`,
      "entities_3d",
      ent.key
    );
  });

  el("btn-ent3d-concept-enqueue")?.addEventListener("click", async () => {
    const ent = getSelectedEntity();
    if (!ent) return;
    const prompt = el("ent3d-concept-prompt")?.value || "";
    const res = await fetch(`/api/v1/workbench/entities/${encodeURIComponent(ent.key)}/concept/enqueue`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ project_id: currentProjectId(), prompt, view_mode: promptState.viewMode }),
    });
    const data = await res.json().catch(() => ({}));
    showToast(res.ok ? `已推送 ${ent.name} 概念图到 CreateArt 伴随队列` : `推送失败：${formatApiError(data, res.status)}`);
  });

  el("btn-ent3d-concept-sync")?.addEventListener("click", async () => {
    const ent = getSelectedEntity();
    if (!ent) return;
    const res = await fetch(`/api/v1/workbench/entities/${encodeURIComponent(ent.key)}/concept/sync`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ project_id: currentProjectId(), allow_unapproved: false }),
    });
    const data = await res.json().catch(() => ({}));
    showToast(res.ok ? `已拉取入库 ${(data.synced || []).length} 项` : `拉取失败：${formatApiError(data, res.status)}`);
    await renderSelectedEntity3D();
  });

  el("btn-ent3d-concept-gen")?.addEventListener("click", async (e) => {
    const ent = getSelectedEntity();
    if (!ent) return;
    const btn = e.currentTarget;
    const prompt = el("ent3d-concept-prompt")?.value || "";
    btn.disabled = true;
    showToast("正在通过 CreateArt 网关生成概念图...");
    try {
      const res = await fetch(`/api/v1/workbench/entities/${encodeURIComponent(ent.key)}/concept/generate`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ project_id: currentProjectId(), prompt, view_mode: promptState.viewMode }),
      });
      const data = await res.json().catch(() => ({}));
      showToast(res.ok ? "概念图已生成并入库" : `生成失败：${formatApiError(data, res.status)}`);
      await renderSelectedEntity3D();
    } catch (err) {
      showToast(`生成异常：${err.message}`);
    } finally {
      btn.disabled = false;
    }
  });

  el("ent3d-concept-upload")?.addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    const ent = getSelectedEntity();
    if (!file || !ent) return;
    const buf = await file.arrayBuffer();
    const res = await fetch(withProjectQuery(`/api/v1/workbench/entities/${encodeURIComponent(ent.key)}/concept/upload`), {
      method: "POST",
      headers: { "Content-Type": "image/png" },
      body: buf,
    });
    const data = await res.json().catch(() => ({}));
    showToast(res.ok ? "概念图已上传" : `概念图上传失败：${formatApiError(data, "需 PNG")}`);
    await renderSelectedEntity3D();
  });

  const activeStyleChipset = () =>
    el("ent3d-step2-chipset")?.value || el("ent3d-style-chipset")?.value || promptState.chipsetId || "sunlit-cedar-voxel";

  const injectAIDesignPrompt = () => {
    const ent = getSelectedEntity();
    if (!ent) return;
    const slug = getEntitySlug(ent);
    const cid = activeStyleChipset();
    const label = getStyleChipsetLabel(cid);
    injectAIPrompt(
      `请按当前风格圣经「${label}」(${cid}) 为角色「${ent.name}」(${ent.key}) 设计精细 3D 造型，先读取 workspace/context/style.md 和 art_specs.json，再编辑 assets/models/entities/${slug}.blueprint.json（可使用 Blender 原语：box/bevel/cylinder/cone/sphere/capsule/wedge/top_scale/rotation_deg/metallic）并调用 entity_upsert_blueprint_and_build 通过 Blender 5.3 编译并验收：`,
      "entities_3d",
      ent.key
    );
  };

  el("btn-ent3d-ai-design")?.addEventListener("click", injectAIDesignPrompt);
  el("btn-ent3d-step2-ai")?.addEventListener("click", injectAIDesignPrompt);

  el("ent3d-step2-chipset")?.addEventListener("change", async (e) => {
    const cid = e.currentTarget.value || "sunlit-cedar-voxel";
    await applyStyleChipsetToProject(cid);
  });

  // Step 2: 3D Generation & GLB Upload
  el("ent3d-provider")?.addEventListener("change", () => {
    updateProviderUI();
    updateStep2BlueprintBanner();
  });

  const GEN_STAGE_ORDER = ["blueprint", "build", "inspect", "bake_anim"];
  let genInFlight = false;
  let genUndoSnapshotId = "";
  let genUndoProjectId = "";

  const setGenButtonsDisabled = (busy, label = "") => {
    const genBtn = el("btn-ent3d-generate");
    const recompBtn = el("btn-ent3d-recompile");
    const aiBtn = el("btn-ent3d-step2-ai");
    if (genBtn) {
      if (busy) {
        genBtn.dataset.busyOrigText = genBtn.textContent;
        genBtn.disabled = true;
        genBtn.textContent = label || "生成中...";
      } else {
        genBtn.disabled = false;
        if (genBtn.dataset.busyOrigText) {
          genBtn.textContent = genBtn.dataset.busyOrigText;
          delete genBtn.dataset.busyOrigText;
        }
        updateStep2BlueprintBanner();
      }
    }
    if (recompBtn) recompBtn.disabled = busy;
    if (aiBtn) aiBtn.disabled = busy;
  };

  const updateGenProgressUI = ({ percent = 0, stage = "", message = "", elapsedSec = 0, mode = "running", summary = "", snapshotId = "" }) => {
    const card = el("ent3d-gen-progress");
    if (!card) return;
    card.hidden = false;
    card.classList.toggle("is-done", mode === "done");
    card.classList.toggle("is-error", mode === "error");

    const pct = Math.max(0, Math.min(100, Math.round(Number(percent) || 0)));
    const stageEl = el("ent3d-gen-stage");
    const metaEl = el("ent3d-gen-meta");
    const barEl = el("ent3d-gen-progressbar");
    const fillEl = el("ent3d-gen-bar-fill");
    if (stageEl && message) stageEl.textContent = message;
    if (metaEl) metaEl.textContent = `${pct}% · ${elapsedSec.toFixed(1)}s`;
    if (barEl) barEl.setAttribute("aria-valuenow", String(pct));
    if (fillEl) fillEl.style.transform = `scaleX(${(pct / 100).toFixed(3)})`;

    const activeIdx = mode === "done" ? GEN_STAGE_ORDER.length : GEN_STAGE_ORDER.indexOf(stage);
    document.querySelectorAll("#ent3d-gen-steps .gen-step-chip").forEach((chip) => {
      const idx = GEN_STAGE_ORDER.indexOf(chip.getAttribute("data-stage") || "");
      chip.classList.toggle("is-done", idx !== -1 && (mode === "done" || (activeIdx !== -1 && idx < activeIdx)));
      chip.classList.toggle("is-active", mode === "running" && idx !== -1 && idx === activeIdx);
    });

    const footer = el("ent3d-gen-footer");
    const sumEl = el("ent3d-gen-summary");
    const undoBtn = el("btn-ent3d-gen-undo");
    if (footer) footer.hidden = mode === "running";
    if (sumEl && summary) sumEl.textContent = summary;
    if (undoBtn) {
      undoBtn.hidden = !(mode === "done" && snapshotId && genUndoProjectId && genUndoProjectId !== "__repo__");
    }
  };

  const runModelGenerateWithProgress = async (ent, payload, { busyLabel, styleLabel }) => {
    if (genInFlight) {
      showToast("已有 3D 生成任务在进行中，请稍候...");
      return;
    }
    genInFlight = true;
    genUndoSnapshotId = "";
    genUndoProjectId = payload.project_id || "";
    const startedAt = performance.now();
    let curPercent = 5;
    let curStage = "snapshot";
    let curMsg = `正在启动「${styleLabel}」构建任务...`;

    setGenButtonsDisabled(true, busyLabel);
    updateGenProgressUI({ percent: curPercent, stage: curStage, message: curMsg, elapsedSec: 0, mode: "running" });

    const tickTimer = window.setInterval(() => {
      const elapsedSec = (performance.now() - startedAt) / 1000;
      updateGenProgressUI({ percent: curPercent, stage: curStage, message: curMsg, elapsedSec, mode: "running" });
    }, 100);

    const stopTimer = () => window.clearInterval(tickTimer);

    try {
      const res = await fetch(`/api/v1/workbench/entities/${encodeURIComponent(ent.key)}/model/generate?stream=1`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Accept: "text/event-stream, application/json",
        },
        body: JSON.stringify(payload),
      });

      const contentType = (res.headers.get("content-type") || "").toLowerCase();
      let finalData = null;
      let finalError = null;

      if (contentType.includes("text/event-stream") && res.body) {
        const reader = res.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";

        const handleBlock = (block) => {
          let evName = "message";
          const dataLines = [];
          for (const rawLine of block.split(/\r?\n/)) {
            if (rawLine.startsWith("event:")) evName = rawLine.slice(6).trim();
            else if (rawLine.startsWith("data:")) dataLines.push(rawLine.slice(5).trim());
          }
          if (!dataLines.length) return;
          let parsed = null;
          try {
            parsed = JSON.parse(dataLines.join("\n"));
          } catch {
            return;
          }
          const elapsedSec = (performance.now() - startedAt) / 1000;
          if (evName === "progress") {
            if (typeof parsed.percent === "number") curPercent = Math.max(curPercent, parsed.percent);
            if (parsed.stage) curStage = parsed.stage;
            if (parsed.message) curMsg = parsed.message;
            if (parsed.snapshot_id) genUndoSnapshotId = parsed.snapshot_id;
            updateGenProgressUI({ percent: curPercent, stage: curStage, message: curMsg, elapsedSec, mode: "running" });
          } else if (evName === "result") {
            finalData = parsed;
          } else if (evName === "error") {
            finalError = parsed;
          }
        };

        while (true) {
          const { value, done } = await reader.read();
          if (value) buffer += decoder.decode(value, { stream: !done });
          let sepIdx = buffer.indexOf("\n\n");
          while (sepIdx !== -1) {
            const block = buffer.slice(0, sepIdx);
            buffer = buffer.slice(sepIdx + 2);
            if (block.trim()) handleBlock(block);
            sepIdx = buffer.indexOf("\n\n");
          }
          if (done) {
            if (buffer.trim()) handleBlock(buffer);
            break;
          }
        }
      } else {
        const data = await res.json().catch(() => ({}));
        if (res.ok) finalData = data;
        else finalError = data;
      }

      stopTimer();
      const elapsedSec = (performance.now() - startedAt) / 1000;

      if (finalData && finalData.ok !== false) {
        const snapId = finalData.snapshot_id || genUndoSnapshotId || "";
        genUndoSnapshotId = snapId;
        if (snapId) {
          state.lastSnapshotId = snapId;
          if (state.fileActivity) state.fileActivity.snapshotId = snapId;
        }
        const tris = finalData.triangles ?? 0;
        const defectsCount = finalData.inspection?.counts?.error ?? 0;
        const builtStyle = getStyleChipsetLabel(finalData.style_chipset || payload.style_chipset || "");
        const summary = `${tris} 三角面 · ${builtStyle} · ${defectsCount === 0 ? "质检通过" : `${defectsCount} 个错误`} · 用时 ${elapsedSec.toFixed(1)}s`;
        updateGenProgressUI({
          percent: 100,
          stage: "done",
          message: payload.recompile_existing ? "现有蓝图重新编译完成" : `已按「${builtStyle}」生成 3D 模型`,
          elapsedSec,
          mode: "done",
          summary,
          snapshotId: snapId,
        });
        showToast(`${payload.recompile_existing ? "重新编译完成" : `已按「${builtStyle}」生成 3D 模型`} (${tris} 三角面，用时 ${elapsedSec.toFixed(1)}s)`);
        await refresh3DStatus();
        await hooks.loadCatalog();
        await renderSelectedEntity3D();
      } else {
        const errText = finalError?.hint || formatApiError(finalError || {}, res.status || "生成失败");
        updateGenProgressUI({
          percent: Math.max(curPercent, 15),
          stage: curStage,
          message: `生成失败：${errText}`,
          elapsedSec,
          mode: "error",
          summary: `用时 ${elapsedSec.toFixed(1)}s · 如有问题可检查风格或快照状态`,
        });
        showToast(errText);
      }
    } catch (err) {
      stopTimer();
      const elapsedSec = (performance.now() - startedAt) / 1000;
      const errMsg = err?.message || "网络异常";
      updateGenProgressUI({
        percent: Math.max(curPercent, 15),
        stage: curStage,
        message: `生成请求异常：${errMsg}`,
        elapsedSec,
        mode: "error",
        summary: `用时 ${elapsedSec.toFixed(1)}s`,
      });
      showToast(`生成异常：${errMsg}`);
    } finally {
      stopTimer();
      genInFlight = false;
      setGenButtonsDisabled(false);
    }
  };

  el("btn-ent3d-gen-undo")?.addEventListener("click", async () => {
    if (!genUndoSnapshotId || !genUndoProjectId) return;
    const btn = el("btn-ent3d-gen-undo");
    if (btn) btn.disabled = true;
    showToast("正在回滚到生成前快照...");
    try {
      const res = await fetch(
        `/api/v1/projects/${encodeURIComponent(genUndoProjectId)}/snapshots/${encodeURIComponent(genUndoSnapshotId)}/restore`,
        { method: "POST" }
      );
      const data = await res.json().catch(() => ({}));
      if (res.ok) {
        genUndoSnapshotId = "";
        if (btn) btn.hidden = true;
        const sumEl = el("ent3d-gen-summary");
        if (sumEl) sumEl.textContent = "已回滚恢复到生成前的角色蓝图与 3D 模型";
        showToast("已恢复到生成前的角色形象");
        await refresh3DStatus();
        await hooks.loadCatalog();
        await renderSelectedEntity3D();
      } else {
        showToast(`回滚失败：${formatApiError(data, res.status)}`);
      }
    } catch (err) {
      showToast(`回滚异常：${err.message}`);
    } finally {
      if (btn) btn.disabled = false;
    }
  });

  el("btn-ent3d-generate")?.addEventListener("click", async () => {
    const ent = getSelectedEntity();
    if (!ent) return;
    if (!status3d.entities || !status3d.entities[ent.key] || status3dProjectId !== currentProjectId()) {
      await refresh3DStatus({ rerender: false });
    }
    const provider = el("ent3d-provider")?.value || "local_voxel_blender";
    const style = el("ent3d-style")?.value || "auto";
    const styleChipset = activeStyleChipset();
    const styleLabel = getStyleChipsetLabel(styleChipset);
    const useConcept = !!el("ent3d-use-concept-palette")?.checked;
    const prompt = el("ent3d-concept-prompt")?.value || "";
    const entInfo = (status3d.entities || {})[ent.key] || {};
    if (provider === "local_voxel_blender" && entInfo.has_blueprint && entInfo.blueprint_scope === "project") {
      const boxCount = Number(entInfo.blueprint_box_count || 0);
      const authoredBy = String(entInfo.blueprint_authored_by || "").toLowerCase();
      const isAICustom = authoredBy === "agent" || authoredBy === "ai";
      const confirmMsg = isAICustom
        ? `当前角色「${ent.name}」是 AI 精修的自定义 3D 蓝图（${boxCount} 个部件块）。\n\n「用内置模板重置」不会调用 AI，而是直接用写死的通用占位模板整份覆盖当前精细造型（覆盖前系统会自动保存快照以便随时回滚）。\n- 保留当前造型重新编译：请点「仅重编当前蓝图」\n- 按「${styleLabel}」改版或微调：请点「让左侧 AI 按当前风格精修 3D」\n\n确认仍要用「${styleLabel}」通用模板覆盖吗？`
        : `当前角色「${ent.name}」已有项目 3D 蓝图（${boxCount} 个部件块）。\n\n用「${styleLabel}」内置模板重置会替换当前蓝图（覆盖前系统会自动保存快照以便随时回滚）。\n如果只想保留当前蓝图并重新编译，请点「仅重编当前蓝图」；如果想精修造型，请点「让左侧 AI 按当前风格精修 3D」。\n\n确认按「${styleLabel}」内置模板重置吗？`;
      const ok = window.confirm(confirmMsg);
      if (!ok) return;
    }
    await runModelGenerateWithProgress(
      ent,
      {
        project_id: currentProjectId(),
        provider,
        style,
        style_chipset: styleChipset,
        prompt,
        use_palette_from_concept: useConcept,
        target_tris: parseInt(el("ent3d-norm-tris")?.value || "3000", 10) || 3000,
        activate: true,
      },
      { busyLabel: "Blender 构建中...", styleLabel }
    );
  });

  el("btn-ent3d-recompile")?.addEventListener("click", async () => {
    const ent = getSelectedEntity();
    if (!ent) return;
    await runModelGenerateWithProgress(
      ent,
      {
        project_id: currentProjectId(),
        provider: "local_voxel_blender",
        recompile_existing: true,
        activate: true,
      },
      { busyLabel: "重编 .glb 中...", styleLabel: "当前蓝图" }
    );
  });

  const bytesToBase64 = (bytes) => {
    let bin = "";
    const chunk = 0x8000;
    for (let i = 0; i < bytes.length; i += chunk) {
      bin += String.fromCharCode(...bytes.subarray(i, i + chunk));
    }
    return btoa(bin);
  };

  const handleGlbFile = async (file) => {
    const ent = getSelectedEntity();
    if (!file || !ent) return;
    const buf = await file.arrayBuffer();
    const b64 = bytesToBase64(new Uint8Array(buf));
    showToast("正在上传并标准化 .glb...");
    const res = await fetch(`/api/v1/workbench/entities/${encodeURIComponent(ent.key)}/model/upload`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        project_id: currentProjectId(),
        glb_base64: b64,
        normalize: true,
        target_tris: parseInt(el("ent3d-norm-tris")?.value || "3000", 10) || 3000,
        yaw_deg: parseFloat(el("ent3d-norm-yaw")?.value || "0") || 0,
        activate: true,
      }),
    });
    const data = await res.json().catch(() => ({}));
    showToast(res.ok ? "外部 .glb 已入库并标准化" : `上传失败：${formatApiError(data, res.status)}`);
    await hooks.loadCatalog();
    await renderSelectedEntity3D();
  };

  el("ent3d-glb-upload")?.addEventListener("change", (e) => {
    if (e.target.files?.[0]) handleGlbFile(e.target.files[0]);
  });
  const dropzone = el("ent3d-glb-dropzone");
  if (dropzone) {
    dropzone.addEventListener("dragover", (e) => { e.preventDefault(); dropzone.classList.add("dragover"); });
    dropzone.addEventListener("dragleave", () => dropzone.classList.remove("dragover"));
    dropzone.addEventListener("drop", (e) => {
      e.preventDefault();
      dropzone.classList.remove("dragover");
      if (e.dataTransfer?.files?.[0]) handleGlbFile(e.dataTransfer.files[0]);
    });
  }

  // Step 3: Blender Normalize
  el("btn-ent3d-normalize")?.addEventListener("click", async () => {
    const ent = getSelectedEntity();
    if (!ent) return;
    showToast("正在用 Blender 标准化模型...");
    const res = await fetch(`/api/v1/workbench/entities/${encodeURIComponent(ent.key)}/model/normalize`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        project_id: currentProjectId(),
        target_height: parseFloat(el("ent3d-norm-height")?.value || "1.6") || 1.6,
        target_tris: parseInt(el("ent3d-norm-tris")?.value || "3000", 10) || 3000,
        yaw_deg: parseFloat(el("ent3d-norm-yaw")?.value || "0") || 0,
      }),
    });
    const data = await res.json().catch(() => ({}));
    showToast(res.ok ? `标准化完成 (${data.triangles ?? 0} 三角面)` : `标准化失败：${formatApiError(data, res.status)}`);
    await renderSelectedEntity3D();
  });

  // Step 4: Activate in Game
  el("btn-ent3d-activate")?.addEventListener("click", async () => {
    const ent = getSelectedEntity();
    if (!ent) return;
    const checked = document.querySelector('input[name="ent3d-visual-mode"]:checked');
    const visual_type = checked ? checked.value : "voxel_model";
    const slug = getEntitySlug(ent);
    const art_prompt = el("ent3d-concept-prompt")?.value || "";
    const pid = currentProjectId();
    const res = await fetch(`/api/v1/workbench/entities/${encodeURIComponent(ent.key)}/visual`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ project_id: pid, visual_type, model: slug, art_prompt }),
    });
    const data = await res.json().catch(() => ({}));
    if (res.ok) {
      await fetch("/api/v1/workbench/godot/reimport", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ project_id: pid }),
      }).catch(() => {});
      showToast(`已启用 ${visual_type} 并通知 Godot 重导素材`);
      await hooks.loadCatalog();
    } else {
      showToast(`启用失败：${formatApiError(data, res.status)}`);
    }
  });

  loadStyleChipsets();
  refresh3DStatus();
}
