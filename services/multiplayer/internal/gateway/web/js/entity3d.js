import { state, hooks, el, showToast, injectAIPrompt } from "./state.js";
import { VoxelViewer3D } from "./viewer3d.js";

let viewer = null;
let status3d = { blender_available: false, providers: [], entities: {} };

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
}

export async function refresh3DStatus() {
  try {
    const res = await fetch("/api/v1/workbench/entities/3d/status");
    if (!res.ok) return;
    const data = await res.json();
    if (data && data.ok) {
      status3d = data;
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
      renderSelectedEntity3D();
    }
  } catch (err) {
    console.debug("refresh3DStatus failed", err);
  }
}

export async function renderSelectedEntity3D() {
  const ent = getSelectedEntity();
  if (!ent) return;
  const slug = getEntitySlug(ent);
  const title = el("ent3d-selected-title");
  if (title) title.textContent = `${ent.name} (${ent.key}) · ${slug}.glb`;

  const promptEl = el("ent3d-concept-prompt");
  if (promptEl && document.activeElement !== promptEl) {
    promptEl.value =
      ent.art_prompt ||
      `Voxel / blocky low-poly 3D character turnaround concept sheet for '${ent.name}' (${ent.key}), front and 3/4 view, neutral A-pose, crisp blocky proportions, clean solid background, no text.`;
  }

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
  const conceptUrl = `/assets/concepts/entities/${encodeURIComponent(slug)}.png?t=${Date.now()}`;
  const fallbackSpr = `/assets/sprites/${encodeURIComponent(ent.sprite || slug)}.png?t=${Date.now()}`;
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
      const info = await viewer.loadGlb(`/assets/models/entities/${encodeURIComponent(slug)}.glb?t=${Date.now()}`);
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
  document.querySelectorAll("[data-anim-mode]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-anim-mode]").forEach((b) => b.classList.toggle("active", b === btn));
      viewer?.setAnimation(btn.getAttribute("data-anim-mode"));
    });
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

  // Step 1: CreateArt Concept
  el("btn-ent3d-concept-enqueue")?.addEventListener("click", async () => {
    const ent = getSelectedEntity();
    if (!ent) return;
    const prompt = el("ent3d-concept-prompt")?.value || "";
    const res = await fetch(`/api/v1/workbench/entities/${encodeURIComponent(ent.key)}/concept/enqueue`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ prompt }),
    });
    const data = await res.json().catch(() => ({}));
    showToast(res.ok ? `已推送 ${ent.name} 概念图到 CreateArt 伴随队列` : `推送失败：${data.error?.message || data.error || res.status}`);
  });

  el("btn-ent3d-concept-sync")?.addEventListener("click", async () => {
    const ent = getSelectedEntity();
    if (!ent) return;
    const res = await fetch(`/api/v1/workbench/entities/${encodeURIComponent(ent.key)}/concept/sync`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ allow_unapproved: false }),
    });
    const data = await res.json().catch(() => ({}));
    showToast(res.ok ? `已拉取入库 ${(data.synced || []).length} 项` : `拉取失败：${data.error?.message || res.status}`);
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
        body: JSON.stringify({ prompt }),
      });
      const data = await res.json().catch(() => ({}));
      showToast(res.ok ? "概念图已生成并入库" : `生成失败：${data.error?.message || data.error || res.status}`);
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
    const res = await fetch(`/api/v1/workbench/entities/${encodeURIComponent(ent.key)}/concept/upload`, {
      method: "POST",
      headers: { "Content-Type": "image/png" },
      body: buf,
    });
    showToast(res.ok ? "概念图已上传" : "概念图上传失败（需 PNG）");
    await renderSelectedEntity3D();
  });

  el("btn-ent3d-ai-design")?.addEventListener("click", () => {
    const ent = getSelectedEntity();
    if (!ent) return;
    const slug = getEntitySlug(ent);
    injectAIPrompt(`请为角色「${ent.name}」(${ent.key}) 设计体素 3D 造型，编辑 assets/models/entities/${slug}.blueprint.json 并调用 entity_generate_3d_voxel 重新编译为 3D 模型：`, "entities_3d", ent.key);
  });

  // Step 2: 3D Generation & GLB Upload
  el("ent3d-provider")?.addEventListener("change", updateProviderUI);

  el("btn-ent3d-generate")?.addEventListener("click", async () => {
    const ent = getSelectedEntity();
    if (!ent) return;
    const provider = el("ent3d-provider")?.value || "local_voxel_blender";
    const style = el("ent3d-style")?.value || "auto";
    const useConcept = !!el("ent3d-use-concept-palette")?.checked;
    const prompt = el("ent3d-concept-prompt")?.value || "";
    showToast("正在生成 3D 模型...");
    const res = await fetch(`/api/v1/workbench/entities/${encodeURIComponent(ent.key)}/model/generate`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        provider,
        style,
        prompt,
        use_palette_from_concept: useConcept,
        target_tris: parseInt(el("ent3d-norm-tris")?.value || "3000", 10) || 3000,
        activate: true,
      }),
    });
    const data = await res.json().catch(() => ({}));
    if (res.ok) {
      showToast(`3D 模型已生成 (${data.triangles ?? 0} 三角面)`);
      await hooks.loadCatalog();
      await renderSelectedEntity3D();
    } else {
      showToast(data.hint || data.error?.message || data.error || "生成失败");
    }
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
        glb_base64: b64,
        normalize: true,
        target_tris: parseInt(el("ent3d-norm-tris")?.value || "3000", 10) || 3000,
        yaw_deg: parseFloat(el("ent3d-norm-yaw")?.value || "0") || 0,
        activate: true,
      }),
    });
    const data = await res.json().catch(() => ({}));
    showToast(res.ok ? "外部 .glb 已入库并标准化" : `上传失败：${data.error?.message || data.error || res.status}`);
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
        target_height: parseFloat(el("ent3d-norm-height")?.value || "1.6") || 1.6,
        target_tris: parseInt(el("ent3d-norm-tris")?.value || "3000", 10) || 3000,
        yaw_deg: parseFloat(el("ent3d-norm-yaw")?.value || "0") || 0,
      }),
    });
    const data = await res.json().catch(() => ({}));
    showToast(res.ok ? `标准化完成 (${data.triangles ?? 0} 三角面)` : `标准化失败：${data.error?.message || res.status}`);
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
    const res = await fetch(`/api/v1/workbench/entities/${encodeURIComponent(ent.key)}/visual`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ visual_type, model: slug, art_prompt }),
    });
    if (res.ok) {
      await fetch("/api/v1/workbench/godot/reimport", { method: "POST" }).catch(() => {});
      showToast(`已启用 ${visual_type} 并通知 Godot 重导素材`);
      await hooks.loadCatalog();
    } else {
      showToast("启用失败");
    }
  });

  refresh3DStatus();
}
