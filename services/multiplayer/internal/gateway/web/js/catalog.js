import { state, hooks, el, showToast, sendPromptToAI, injectAIPrompt } from "./state.js";

let assetCacheBust = Date.now();
const lastEnqueuedJobByTex = new Map();

export async function loadCatalog() {
  assetCacheBust = Date.now();
  try {
    const res = await fetch("/api/v1/workbench/catalog");
    if (!res.ok) return;
    const data = await res.json();
    state.catalog = {
      blocks: data.blocks || [],
      items: data.items || [],
      recipes: data.recipes || [],
      entities: data.entities || [],
      biomes: data.biomes || [],
      maps: data.maps || [],
      structures: data.structures || [],
      sprites: data.sprites || [],
      icons: data.icons || {},
      art_summary: data.art_summary || null,
      create_art: data.create_art || null,
      godot_bridge: data.godot_bridge || null,
      active_map: data.active_map || "sunlit_grove",
      gdext_ready: !!data.gdext_ready,
      godot_ready: !!data.godot_ready,
      preview_ready: !!data.preview_ready,
    };
    if (!state.currentMapKey && state.catalog.maps.length > 0) {
      state.currentMapKey = state.catalog.active_map || state.catalog.maps[0].key;
    }
    if (!state.currentStructKey && state.catalog.structures.length > 0) {
      state.currentStructKey = state.catalog.structures[0].key;
    }
    renderMapSelectors();
    renderBlocks();
    renderItems();
    renderRecipes();
    renderEntities();
    hooks.renderSelectedEntity3D?.();
    hooks.renderBiomes?.();
    hooks.renderMapPreset();
    hooks.renderStructureEditor();
    hooks.renderEngineCards();
    hooks.renderArtStatusBadges?.();
    el("status-pill").textContent = `后端运行中 · ${state.catalog.blocks.length} 方块 · ${state.catalog.entities.length} 角色 · ${state.catalog.maps.length} 地图`;
  } catch {
    el("status-pill").textContent = "无法连接后端";
  }
}

export function renderMapSelectors() {
  const maps = state.catalog.maps || [];
  ["select-active-map", "select-map-preset", "select-room-map"].forEach((id) => {
    const sel = el(id);
    if (!sel) return;
    sel.textContent = "";
    maps.forEach((m) => {
      const opt = document.createElement("option");
      opt.value = m.key;
      opt.textContent = `${m.name} (${m.key})`;
      sel.appendChild(opt);
    });
  });
  if (el("select-active-map")) el("select-active-map").value = state.catalog.active_map || "";
  if (el("select-map-preset")) el("select-map-preset").value = state.currentMapKey || state.catalog.active_map || "";
  if (el("select-room-map")) el("select-room-map").value = state.catalog.active_map || "";
}

function collectBlockTextures(block) {
  const faces = [
    ["top", "顶面"],
    ["side", "侧面"],
    ["bottom", "底面"],
  ];
  const byTex = new Map();
  const textures = block?.textures || {};
  for (const [face, label] of faces) {
    const tex = String(textures[face] || "").trim();
    if (!tex || tex === "air") continue;
    if (!byTex.has(tex)) byTex.set(tex, []);
    byTex.get(tex).push(label);
  }
  return Array.from(byTex.entries()).map(([tex, labels]) => ({
    tex,
    facesLabel: labels.join("/"),
  }));
}

export function renderBlocks() {
  const tbody = el("blocks-tbody");
  tbody.textContent = "";
  state.catalog.blocks.forEach((b, idx) => {
    const tr = document.createElement("tr");
    const tdTex = document.createElement("td");
    const texList = collectBlockTextures(b);
    if (texList.length > 0) {
      const stack = document.createElement("div");
      stack.className = "block-tex-stack";
      texList.forEach((t) => {
        const img = document.createElement("img");
        img.src = `/assets/blocks/${encodeURIComponent(t.tex)}.png?t=${assetCacheBust}`;
        img.alt = `${b.name} ${t.facesLabel}`;
        img.title = `${t.facesLabel}: ${t.tex}.png`;
        img.className = "block-tex";
        stack.appendChild(img);
      });
      tdTex.appendChild(stack);
    } else {
      tdTex.textContent = "—";
    }
    tr.appendChild(tdTex);

    const tdName = document.createElement("td");
    tdName.textContent = b.name;
    tr.appendChild(tdName);

    const tdHard = document.createElement("td");
    tdHard.textContent = String(b.hardness);
    tr.appendChild(tdHard);

    const tdLight = document.createElement("td");
    tdLight.textContent = String(b.light_emission);
    tr.appendChild(tdLight);

    const tdProps = document.createElement("td");
    tdProps.textContent = [b.solid ? "实体" : "非实体", b.transparent ? "透明" : "不透明"].join(" · ");
    tr.appendChild(tdProps);

    const tdAct = document.createElement("td");
    const btnGroup = document.createElement("div");
    btnGroup.className = "btn-group";
    if (b.key !== "air") {
      const btnImport = document.createElement("button");
      btnImport.type = "button";
      btnImport.className = "btn btn-ghost btn-sm";
      btnImport.textContent = "导入贴图";
      btnImport.addEventListener("click", () => openBlockDialog(idx, true));
      btnGroup.appendChild(btnImport);
    }
    const btnEdit = document.createElement("button");
    btnEdit.type = "button";
    btnEdit.className = "btn btn-ghost btn-sm";
    btnEdit.textContent = "编辑";
    btnEdit.addEventListener("click", () => openBlockDialog(idx, false));
    btnGroup.appendChild(btnEdit);
    tdAct.appendChild(btnGroup);
    tr.appendChild(tdAct);
    tbody.appendChild(tr);
  });
}

export function renderItems() {
  const tbody = el("items-tbody");
  if (!tbody) return;
  tbody.textContent = "";
  state.catalog.items.forEach((it, idx) => {
    const tr = document.createElement("tr");

    const tdName = document.createElement("td");
    const wrap = document.createElement("span");
    wrap.className = "item-cell-name";
    const img = document.createElement("img");
    img.className = "item-icon-16";
    img.width = 16;
    img.height = 16;
    img.alt = it.key;
    const primarySrc = `/assets/icons/items/${encodeURIComponent(it.key)}.png`;
    const fallbackSrc = it.kind === "block" ? `/assets/blocks/${encodeURIComponent(it.key)}.png` : "";
    img.src = primarySrc;
    const btnFixIcon = document.createElement("button");
    btnFixIcon.type = "button";
    btnFixIcon.className = "btn btn-ghost btn-sm";
    btnFixIcon.textContent = "补图";
    btnFixIcon.hidden = true;
    btnFixIcon.addEventListener("click", () => {
      el("tab-art")?.click();
      injectAIPrompt(`为物品 ${it.name} (${it.key}, kind=${it.kind || "material"}) 生成 16x16 像素图标并入库到 assets/icons/items/${it.key}.png`);
    });
    img.addEventListener("error", () => {
      if (fallbackSrc && img.dataset.triedFallback !== "1") {
        img.dataset.triedFallback = "1";
        img.src = fallbackSrc;
      } else {
        img.hidden = true;
        btnFixIcon.hidden = false;
      }
    });
    const nameSpan = document.createElement("span");
    nameSpan.textContent = it.name;
    wrap.append(img, nameSpan, btnFixIcon);
    tdName.appendChild(wrap);
    tr.appendChild(tdName);

    [it.key, it.kind || "material", String(it.max_stack || 64), it.attack_damage ? String(it.attack_damage) : "—"].forEach((val) => {
      const td = document.createElement("td");
      td.textContent = val;
      tr.appendChild(td);
    });
    const tdAct = document.createElement("td");
    const btnEdit = document.createElement("button");
    btnEdit.type = "button";
    btnEdit.className = "btn btn-ghost btn-sm";
    btnEdit.textContent = "编辑";
    btnEdit.addEventListener("click", () => openItemDialog(idx));
    const btnAI = document.createElement("button");
    btnAI.type = "button";
    btnAI.className = "btn btn-ghost btn-sm";
    btnAI.textContent = "问 AI";
    btnAI.addEventListener("click", () => {
      injectAIPrompt(`调整物品「${it.name}」(key=${it.key}, kind=${it.kind || "material"}, max_stack=${it.max_stack || 64}, attack_damage=${it.attack_damage || 0})：`);
    });
    tdAct.append(btnEdit, btnAI);
    tr.appendChild(tdAct);
    tbody.appendChild(tr);
  });
}

export function renderRecipes() {
  const tbody = el("recipes-tbody");
  tbody.textContent = "";
  state.catalog.recipes.forEach((r) => {
    const tr = document.createElement("tr");
    const tdName = document.createElement("td");
    tdName.textContent = r.name;
    tr.appendChild(tdName);

    const tdIn = document.createElement("td");
    tdIn.textContent = (r.inputs || []).map((i) => `${i.item} ×${i.count}`).join(" + ");
    tr.appendChild(tdIn);

    const tdOut = document.createElement("td");
    tdOut.textContent = `${r.output.item} ×${r.output.count}`;
    tr.appendChild(tdOut);

    const tdAct = document.createElement("td");
    const btnAi = document.createElement("button");
    btnAi.type = "button";
    btnAi.className = "btn btn-ghost btn-sm";
    btnAi.textContent = "让 AI 调整";
    btnAi.addEventListener("click", () => sendPromptToAI(`帮我调整配方「${r.name}」(${r.key}) 的材料或产出`));
    tdAct.appendChild(btnAi);
    tr.appendChild(tdAct);
    tbody.appendChild(tr);
  });
}

function renderBlockDialogTextures(block) {
  const section = el("block-textures-section");
  const list = el("block-textures-list");
  if (!section || !list) return;
  const texList = collectBlockTextures(block);
  section.hidden = texList.length === 0;
  list.textContent = "";
  if (texList.length === 0) return;

  texList.forEach((t) => {
    const card = document.createElement("div");
    card.className = "block-tex-card";

    const img = document.createElement("img");
    img.className = "block-tex-preview";
    img.src = `/assets/blocks/${encodeURIComponent(t.tex)}.png?t=${assetCacheBust}`;
    img.alt = `${t.facesLabel} (${t.tex})`;

    const info = document.createElement("div");
    info.className = "block-tex-info";
    const title = document.createElement("strong");
    title.textContent = t.facesLabel;
    const sub = document.createElement("span");
    sub.className = "muted";
    sub.textContent = `${t.tex}.png`;
    info.append(title, sub);

    const actions = document.createElement("div");
    actions.className = "btn-group";

    const uploadLbl = document.createElement("label");
    uploadLbl.className = "btn btn-primary btn-sm";
    uploadLbl.textContent = "上传图片";
    const fileInput = document.createElement("input");
    fileInput.type = "file";
    fileInput.accept = "image/png,image/webp,image/jpeg";
    fileInput.hidden = true;
    fileInput.addEventListener("change", async (e) => {
      const file = e.target.files?.[0];
      if (!file) return;
      try {
        const buf = await file.arrayBuffer();
        const res = await fetch(`/api/v1/workbench/blocks/textures/${encodeURIComponent(t.tex)}`, {
          method: "POST",
          headers: { "Content-Type": file.type || "application/octet-stream" },
          body: buf,
        });
        const data = await res.json().catch(() => ({}));
        if (res.ok) {
          fetch("/api/v1/workbench/godot/reimport", { method: "POST" }).catch(() => {});
          assetCacheBust = Date.now();
          await loadCatalog();
          const cur = state.catalog.blocks[state.editingBlockIndex];
          if (cur) renderBlockDialogTextures(cur);
          showToast(`已导入贴图 ${t.tex}.png (16×16)`);
        } else {
          showToast(`导入失败：${data.error?.message || data.error || res.status}`);
        }
      } catch (err) {
        showToast(`导入异常：${err.message}`);
      } finally {
        fileInput.value = "";
      }
    });
    uploadLbl.appendChild(fileInput);

    const btnEnq = document.createElement("button");
    btnEnq.type = "button";
    btnEnq.className = "btn btn-ghost btn-sm";
    btnEnq.textContent = "推 CreateArt";
    btnEnq.addEventListener("click", async () => {
      const res = await fetch("/api/v1/workbench/art/enqueue", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ items: [{ key: t.tex }] }),
      });
      const data = await res.json().catch(() => ({}));
      if (res.ok && data.job_id) {
        lastEnqueuedJobByTex.set(t.tex, String(data.job_id));
      }
      showToast(res.ok ? `已推送 ${t.tex} 到 CreateArt` : `推送失败：${data.error?.message || data.error || res.status}`);
    });

    const btnSync = document.createElement("button");
    btnSync.type = "button";
    btnSync.className = "btn btn-ghost btn-sm";
    btnSync.textContent = "拉取入库";
    btnSync.addEventListener("click", async () => {
      const syncBody = { allow_unapproved: false };
      const jid = lastEnqueuedJobByTex.get(t.tex);
      if (jid) syncBody.job_id = jid;
      const res = await fetch("/api/v1/workbench/art/sync", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(syncBody),
      });
      const data = await res.json().catch(() => ({}));
      if (res.ok) {
        const count = (data.synced || []).length;
        if (count > 0) fetch("/api/v1/workbench/godot/reimport", { method: "POST" }).catch(() => {});
        assetCacheBust = Date.now();
        await loadCatalog();
        const cur = state.catalog.blocks[state.editingBlockIndex];
        if (cur) renderBlockDialogTextures(cur);
        showToast(count > 0 ? `已拉取入库 ${count} 项贴图` : "未发现新的已采纳贴图（可先在 CreateArt 点击「入库」）");
      } else {
        showToast(`拉取失败：${data.error?.message || data.error || res.status}`);
      }
    });

    actions.append(uploadLbl, btnEnq, btnSync);
    card.append(img, info, actions);
    list.appendChild(card);
  });
}

function openBlockDialog(idx, focusTextures = false) {
  state.editingBlockIndex = idx;
  const b = state.catalog.blocks[idx];
  el("edit-block-name").value = b.name;
  el("edit-block-hardness").value = String(b.hardness);
  el("edit-block-light").value = String(b.light_emission);
  el("edit-block-solid").checked = !!b.solid;
  el("edit-block-transparent").checked = !!b.transparent;
  renderBlockDialogTextures(b);
  el("block-dialog").showModal();
  if (focusTextures) {
    el("block-textures-section")?.scrollIntoView({ block: "nearest" });
  }
}

function openItemDialog(idx) {
  state.editingItemIndex = idx;
  const it = idx >= 0 ? state.catalog.items[idx] : { key: "", name: "", kind: "weapon", max_stack: 1, place_block: "", attack_damage: 10 };
  el("edit-item-key").value = it.key || "";
  el("edit-item-key").disabled = idx >= 0;
  el("edit-item-name").value = it.name || "";
  el("edit-item-kind").value = it.kind || "material";
  el("edit-item-stack").value = String(it.max_stack || 64);
  el("edit-item-place").value = it.place_block || "";
  el("edit-item-damage").value = it.attack_damage != null ? String(it.attack_damage) : "";
  el("item-dialog").showModal();
}

export function renderEntities() {
  const tbody = el("entities-tbody");
  if (!tbody) return;
  tbody.textContent = "";
  const cats = state.entityFilter === "all" ? null : state.entityFilter.split(",");
  state.catalog.entities.forEach((ent, idx) => {
    if (cats && !cats.includes(ent.category)) return;
    const tr = document.createElement("tr");
    if (ent.key === state.selectedEntityKey) tr.classList.add("selected-row");
    tr.style.cursor = "pointer";
    tr.addEventListener("click", () => hooks.selectEntity3D?.(ent.key));

    const tdSpr = document.createElement("td");
    if (ent.sprite) {
      const img = document.createElement("img");
      img.src = `/assets/sprites/${ent.sprite}.png`;
      img.alt = ent.name;
      img.className = "sprite-preview";
      img.onerror = () => { img.hidden = true; };
      tdSpr.appendChild(img);
    } else {
      tdSpr.textContent = "—";
    }
    tr.appendChild(tdSpr);

    const tdName = document.createElement("td");
    tdName.textContent = `${ent.name} (${ent.key})`;
    tr.appendChild(tdName);

    const tdCat = document.createElement("td");
    const vt = ent.visual_type || "sprite_2d";
    const vtLabel = vt === "voxel_model" ? "3D 体素" : vt === "model_3d" ? "3D 模型" : "2D 精灵";
    tdCat.textContent = `${ent.category || "creature"} · ${ent.faction || "passive"} · ${vtLabel}`;
    tr.appendChild(tdCat);

    const tdStats = document.createElement("td");
    tdStats.textContent = `HP ${ent.max_hp} · 速度 ${ent.move_speed}`;
    tr.appendChild(tdStats);

    const tdAi = document.createElement("td");
    tdAi.textContent = ent.ai_profile || "—";
    tr.appendChild(tdAi);

    const tdAct = document.createElement("td");
    const wrap = document.createElement("div");
    wrap.className = "btn-group";
    const btnEdit = document.createElement("button");
    btnEdit.type = "button";
    btnEdit.className = "btn btn-ghost btn-sm";
    btnEdit.textContent = "编辑属性";
    btnEdit.addEventListener("click", (e) => { e.stopPropagation(); openEntityDialog(idx); });

    const btnSpr = document.createElement("button");
    btnSpr.type = "button";
    btnSpr.className = "btn btn-ghost btn-sm";
    btnSpr.textContent = "2D 精灵";
    btnSpr.addEventListener("click", (e) => { e.stopPropagation(); hooks.openSpriteDialog(ent.sprite || ent.key); });

    wrap.appendChild(btnEdit);
    wrap.appendChild(btnSpr);
    tdAct.appendChild(wrap);
    tr.appendChild(tdAct);
    tbody.appendChild(tr);
  });
}

function openEntityDialog(idx) {
  state.editingEntityIndex = idx;
  const ent = idx >= 0
    ? state.catalog.entities[idx]
    : {
        key: "",
        name: "",
        category: "monster",
        faction: "hostile",
        visual_type: "sprite_2d",
        sprite: "slime",
        ai_profile: "chase_melee",
        max_hp: 40,
        move_speed: 3.5,
        width: 0.6,
        height: 1.5,
        attack_damage: 8,
        attack_range: 1.8,
        attack_cooldown: 1.0,
        aggro_range: 10,
        drops: [],
        spawn_rules: { biomes: ["forest"], weight: 5, max_nearby: 4, min_group: 1, max_group: 2 },
        dialogue: [],
      };
  el("edit-ent-key").value = ent.key || "";
  el("edit-ent-key").disabled = idx >= 0;
  el("edit-ent-name").value = ent.name || "";
  el("edit-ent-category").value = ent.category || "monster";
  el("edit-ent-faction").value = ent.faction || "hostile";
  el("edit-ent-ai").value = ent.ai_profile || "chase_melee";
  el("edit-ent-sprite").value = ent.sprite || "";
  if (el("edit-ent-visual")) el("edit-ent-visual").value = ent.visual_type || "voxel_model";
  if (el("edit-ent-model")) el("edit-ent-model").value = ent.model || ent.sprite || ent.key || "";
  el("edit-ent-hp").value = String(ent.max_hp ?? 40);
  el("edit-ent-speed").value = String(ent.move_speed ?? 3.5);
  el("edit-ent-width").value = String(ent.width ?? 0.6);
  el("edit-ent-height").value = String(ent.height ?? 1.5);
  el("edit-ent-dmg").value = String(ent.attack_damage ?? 0);
  el("edit-ent-range").value = String(ent.attack_range ?? 1.8);
  el("edit-ent-cd").value = String(ent.attack_cooldown ?? 1.0);
  el("edit-ent-aggro").value = String(ent.aggro_range ?? 0);
  el("edit-ent-biomes").value = ent.spawn_rules && ent.spawn_rules.biomes ? ent.spawn_rules.biomes.join(", ") : "";
  el("edit-ent-drops").value = (ent.drops || []).map((d) => `${d.item},${d.min_count},${d.max_count},${d.chance}`).join("\n");
  el("edit-ent-dialogue").value = (ent.dialogue || []).join("\n");
  el("entity-dialog").showModal();
}

function initBlockForm() {
  el("btn-block-cancel").addEventListener("click", () => el("block-dialog").close());
  el("block-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const idx = state.editingBlockIndex;
    if (idx < 0) return;
    const updated = state.catalog.blocks.map((b, i) =>
      i === idx
        ? {
            ...b,
            name: el("edit-block-name").value.trim(),
            hardness: parseFloat(el("edit-block-hardness").value),
            light_emission: parseInt(el("edit-block-light").value, 10),
            solid: el("edit-block-solid").checked,
            transparent: el("edit-block-transparent").checked,
          }
        : b
    );
    const res = await fetch("/api/v1/workbench/blocks", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(updated),
    });
    if (res.ok) {
      el("block-dialog").close();
      showToast("方块属性已保存");
      await loadCatalog();
    } else {
      showToast("保存失败");
    }
  });
}

function initItemForm() {
  el("btn-add-item").addEventListener("click", () => openItemDialog(-1));
  el("btn-item-cancel").addEventListener("click", () => el("item-dialog").close());
  el("item-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const item = {
      key: el("edit-item-key").value.trim(),
      name: el("edit-item-name").value.trim(),
      kind: el("edit-item-kind").value,
      max_stack: parseInt(el("edit-item-stack").value, 10) || 64,
      place_block: el("edit-item-place").value.trim() || null,
    };
    const dmg = parseFloat(el("edit-item-damage").value);
    if (!Number.isNaN(dmg) && dmg > 0) item.attack_damage = dmg;

    const updated = [...state.catalog.items];
    if (state.editingItemIndex >= 0) updated[state.editingItemIndex] = item;
    else updated.push(item);

    const res = await fetch("/api/v1/workbench/items", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(updated),
    });
    if (res.ok) {
      el("item-dialog").close();
      showToast("物品已保存");
      await loadCatalog();
    } else {
      showToast("保存物品失败");
    }
  });
}

function initEntityForm() {
  el("entity-filter-pills").addEventListener("click", (e) => {
    const btn = e.target.closest(".pill");
    if (!btn) return;
    document.querySelectorAll("#entity-filter-pills .pill").forEach((p) => p.classList.toggle("active", p === btn));
    state.entityFilter = btn.getAttribute("data-cat") || "all";
    renderEntities();
  });

  el("btn-add-entity").addEventListener("click", () => openEntityDialog(-1));
  el("btn-ent-cancel").addEventListener("click", () => el("entity-dialog").close());
  el("entity-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const biomes = el("edit-ent-biomes").value.split(",").map((s) => s.trim()).filter(Boolean);
    const drops = el("edit-ent-drops").value.split("\n").map((line) => line.trim()).filter(Boolean).map((line) => {
      const [item, minC, maxC, ch] = line.split(",");
      return {
        item: (item || "").trim(),
        min_count: parseInt(minC, 10) || 1,
        max_count: parseInt(maxC, 10) || 1,
        chance: parseFloat(ch) || 1.0,
      };
    });
    const dialogue = el("edit-ent-dialogue").value.split("\n").map((s) => s.trim()).filter(Boolean);
    const prev = state.editingEntityIndex >= 0 ? state.catalog.entities[state.editingEntityIndex] : {};
    const ent = {
      ...prev,
      key: el("edit-ent-key").value.trim(),
      name: el("edit-ent-name").value.trim(),
      category: el("edit-ent-category").value,
      faction: el("edit-ent-faction").value,
      visual_type: el("edit-ent-visual")?.value || prev.visual_type || "voxel_model",
      ai_profile: el("edit-ent-ai").value,
      sprite: el("edit-ent-sprite").value.trim(),
      model: el("edit-ent-model")?.value.trim() || prev.model || el("edit-ent-sprite").value.trim(),
      max_hp: parseFloat(el("edit-ent-hp").value) || 40,
      move_speed: parseFloat(el("edit-ent-speed").value) || 3.0,
      width: parseFloat(el("edit-ent-width").value) || 0.6,
      height: parseFloat(el("edit-ent-height").value) || 1.5,
      attack_damage: parseFloat(el("edit-ent-dmg").value) || 0,
      attack_range: parseFloat(el("edit-ent-range").value) || 1.8,
      attack_cooldown: parseFloat(el("edit-ent-cd").value) || 1.0,
      aggro_range: parseFloat(el("edit-ent-aggro").value) || 0,
      drops,
      dialogue,
      spawn_rules: biomes.length > 0 ? { ...(prev.spawn_rules || { weight: 5, max_nearby: 4, min_group: 1, max_group: 2 }), biomes } : null,
    };

    const updated = [...state.catalog.entities];
    if (state.editingEntityIndex >= 0) updated[state.editingEntityIndex] = ent;
    else updated.push(ent);

    const res = await fetch("/api/v1/workbench/entities", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(updated),
    });
    if (res.ok) {
      el("entity-dialog").close();
      showToast("角色/生物已保存");
      await loadCatalog();
    } else {
      showToast("保存角色失败");
    }
  });
}

export function initCatalog() {
  hooks.loadCatalog = loadCatalog;
  hooks.renderEntities = renderEntities;
  hooks.renderMapSelectors = renderMapSelectors;
  hooks.renderBlocks = renderBlocks;

  initBlockForm();
  initItemForm();
  initEntityForm();

  el("btn-refresh-catalog").addEventListener("click", loadCatalog);
  el("btn-blocks-sync-art")?.addEventListener("click", async () => {
    try {
      const res = await fetch("/api/v1/workbench/art/sync", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ allow_unapproved: false }),
      });
      const data = await res.json().catch(() => ({}));
      if (res.ok) {
        const count = (data.synced || []).length;
        if (count > 0) fetch("/api/v1/workbench/godot/reimport", { method: "POST" }).catch(() => {});
        await loadCatalog();
        showToast(count > 0 ? `已拉取入库 ${count} 项贴图` : "未发现新的已采纳贴图（可先在 CreateArt 点击「入库」）");
      } else {
        showToast(`拉取失败：${data.error?.message || data.error || res.status}`);
      }
    } catch (err) {
      showToast(`拉取异常：${err.message}`);
    }
  });
  el("btn-ask-ai-recipe").addEventListener("click", () => sendPromptToAI("请帮我新增一个实用的制作台配方，并更新到 data/recipes.json"));
}
