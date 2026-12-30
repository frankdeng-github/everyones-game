import { state, hooks, el, showToast } from "./state.js";

function getCurrentMap() {
  return state.catalog.maps.find((m) => m.key === state.currentMapKey) || state.catalog.maps[0] || null;
}

export function renderMapPreset() {
  const m = getCurrentMap();
  if (!m) return;
  const gen = m.gen || {};
  el("map-seed").value = String(m.seed ?? 42);
  el("map-sea-level").value = String(gen.sea_level ?? 0);
  el("map-cave-threshold").value = String(gen.cave_threshold ?? 0.42);
  el("map-ore-threshold").value = String(gen.ore_threshold ?? 0.48);
  el("map-biome-scale").value = String(gen.biome_scale ?? 0.008);
  el("map-terrain-scale").value = String(gen.terrain_scale ?? 0.02);
  el("map-tree-mult").value = String(gen.tree_multiplier ?? 1.0);
  el("map-enable-caves").checked = gen.enable_caves !== false;
  el("map-enable-trees").checked = gen.enable_trees !== false;
  el("map-enable-structures").checked = gen.enable_structures !== false;
  renderBiomes();
  renderMapLists();
}

export function renderBiomes() {
  const tbody = el("biomes-tbody");
  if (!tbody) return;
  tbody.textContent = "";
  const m = getCurrentMap();
  const enabled = new Set(m && m.enabled_biomes ? m.enabled_biomes : []);
  const brushSel = el("map-brush-biome");
  if (brushSel) brushSel.textContent = "";

  state.catalog.biomes.forEach((b, idx) => {
    if (brushSel) {
      const opt = document.createElement("option");
      opt.value = b.key;
      opt.textContent = b.name;
      brushSel.appendChild(opt);
    }
    const tr = document.createElement("tr");
    const tdEn = document.createElement("td");
    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.checked = enabled.has(b.key);
    cb.addEventListener("change", () => {
      if (!m) return;
      m.enabled_biomes = m.enabled_biomes || [];
      if (cb.checked && !m.enabled_biomes.includes(b.key)) m.enabled_biomes.push(b.key);
      if (!cb.checked) m.enabled_biomes = m.enabled_biomes.filter((k) => k !== b.key);
    });
    tdEn.appendChild(cb);
    tr.appendChild(tdEn);

    const tdName = document.createElement("td");
    tdName.textContent = `${b.name} (${b.key})`;
    tr.appendChild(tdName);

    const tdH = document.createElement("td");
    tdH.textContent = `${b.base_height} ± ${b.height_amplitude}`;
    tr.appendChild(tdH);

    const tdB = document.createElement("td");
    tdB.textContent = `${b.surface_block} / ${b.subsurface_block}`;
    tr.appendChild(tdB);

    const tdCol = document.createElement("td");
    const dot = document.createElement("span");
    dot.style.cssText = `display:inline-block;width:16px;height:16px;border-radius:4px;background:${b.map_color || "#78b856"};border:1px solid #6B5B4B;`;
    tdCol.appendChild(dot);
    tr.appendChild(tdCol);

    const tdAct = document.createElement("td");
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "btn btn-ghost btn-sm";
    btn.textContent = "编辑";
    btn.addEventListener("click", () => openBiomeDialog(idx));
    tdAct.appendChild(btn);
    tr.appendChild(tdAct);
    tbody.appendChild(tr);
  });
}

function openBiomeDialog(idx) {
  state.editingBiomeIndex = idx;
  const b = state.catalog.biomes[idx];
  el("edit-biome-name").value = b.name;
  el("edit-biome-height").value = String(b.base_height);
  el("edit-biome-amp").value = String(b.height_amplitude);
  el("edit-biome-surface").value = b.surface_block;
  el("edit-biome-subsurface").value = b.subsurface_block;
  el("edit-biome-deep").value = b.deep_block;
  el("edit-biome-color").value = b.map_color || "#78b856";
  el("biome-dialog").showModal();
}

async function saveCurrentMap() {
  const m = getCurrentMap();
  if (!m) return;
  m.seed = parseInt(el("map-seed").value, 10) || 42;
  m.gen = {
    ...(m.gen || {}),
    sea_level: parseInt(el("map-sea-level").value, 10) || 0,
    cave_threshold: parseFloat(el("map-cave-threshold").value) || 0.42,
    ore_threshold: parseFloat(el("map-ore-threshold").value) || 0.48,
    biome_scale: parseFloat(el("map-biome-scale").value) || 0.008,
    terrain_scale: parseFloat(el("map-terrain-scale").value) || 0.02,
    tree_multiplier: parseFloat(el("map-tree-mult").value) || 1.0,
    enable_caves: el("map-enable-caves").checked,
    enable_trees: el("map-enable-trees").checked,
    enable_structures: el("map-enable-structures").checked,
  };
  const res = await fetch(`/api/v1/workbench/maps/${encodeURIComponent(m.key)}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(m),
  });
  showToast(res.ok ? `地图预设 ${m.name} 已保存` : "保存地图预设失败");
}

export async function refreshMapPreview() {
  const m = getCurrentMap();
  if (!m) return;
  try {
    const res = await fetch("/api/v1/workbench/map-preview", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        map_key: m.key,
        center_x: state.mapView.centerX,
        center_z: state.mapView.centerZ,
        radius: state.mapView.radius,
        step: Math.max(1, Math.floor(state.mapView.radius / 64)),
      }),
    });
    if (!res.ok) return;
    state.mapView.preview = await res.json();
    drawMapPreview();
  } catch (err) {
    console.debug("refreshMapPreview failed", err);
  }
}

function drawMapPreview() {
  const canvas = el("map-preview-canvas");
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  const w = canvas.width;
  const h = canvas.height;
  ctx.fillStyle = "#2B241D";
  ctx.fillRect(0, 0, w, h);

  const prev = state.mapView.preview;
  if (prev && prev.cells && prev.grid_size) {
    const gs = prev.grid_size;
    const cw = w / gs;
    const ch = h / gs;
    for (let i = 0; i < prev.cells.length; i++) {
      const cell = prev.cells[i];
      const gx = i % gs;
      const gz = Math.floor(i / gs);
      ctx.fillStyle = cell.color || "#78b856";
      ctx.fillRect(gx * cw, gz * ch, Math.ceil(cw), Math.ceil(ch));
    }
  }

  const m = getCurrentMap();
  if (m) {
    const { centerX, centerZ, radius } = state.mapView;
    const toScreen = (wx, wz) => [
      ((wx - (centerX - radius)) / (radius * 2)) * w,
      ((wz - (centerZ - radius)) / (radius * 2)) * h,
    ];
    (m.markers || []).forEach((mk) => {
      const [sx, sy] = toScreen(mk.x, mk.z);
      ctx.fillStyle = mk.kind === "monster_nest" ? "#A93B2B" : mk.kind === "player_spawn" ? "#D49B38" : "#F7F3EB";
      ctx.beginPath();
      ctx.arc(sx, sy, 5, 0, Math.PI * 2);
      ctx.fill();
      ctx.strokeStyle = "#261F18";
      ctx.stroke();
    });
  }
}

function renderMapLists() {
  const m = getCurrentMap();
  const mkList = el("map-markers-list");
  const regList = el("map-regions-list");
  if (!mkList || !regList || !m) return;
  mkList.textContent = "";
  regList.textContent = "";

  (m.markers || []).forEach((mk, idx) => {
    const div = document.createElement("div");
    div.className = "compact-item";
    const span = document.createElement("span");
    span.textContent = `${mk.label || mk.kind} (${mk.x}, ${mk.z})`;
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "btn btn-ghost btn-sm";
    btn.textContent = "删";
    btn.addEventListener("click", () => {
      m.markers.splice(idx, 1);
      renderMapLists();
      drawMapPreview();
    });
    div.appendChild(span);
    div.appendChild(btn);
    mkList.appendChild(div);
  });

  (m.region_overrides || []).forEach((rg, idx) => {
    const div = document.createElement("div");
    div.className = "compact-item";
    const span = document.createElement("span");
    span.textContent = `${rg.name} [${rg.shape}] (${rg.center_x}, ${rg.center_z})`;
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "btn btn-ghost btn-sm";
    btn.textContent = "删";
    btn.addEventListener("click", () => {
      m.region_overrides.splice(idx, 1);
      renderMapLists();
      drawMapPreview();
    });
    div.appendChild(span);
    div.appendChild(btn);
    regList.appendChild(div);
  });
}

export function initMap() {
  hooks.renderBiomes = renderBiomes;
  hooks.renderMapPreset = renderMapPreset;
  hooks.refreshMapPreview = refreshMapPreview;

  el("btn-biome-cancel").addEventListener("click", () => el("biome-dialog").close());
  el("biome-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const idx = state.editingBiomeIndex;
    if (idx < 0) return;
    const updated = state.catalog.biomes.map((b, i) =>
      i === idx
        ? {
            ...b,
            name: el("edit-biome-name").value.trim(),
            base_height: parseInt(el("edit-biome-height").value, 10) || 18,
            height_amplitude: parseInt(el("edit-biome-amp").value, 10) || 4,
            surface_block: el("edit-biome-surface").value.trim(),
            subsurface_block: el("edit-biome-subsurface").value.trim(),
            deep_block: el("edit-biome-deep").value.trim(),
            map_color: el("edit-biome-color").value,
          }
        : b
    );
    const res = await fetch("/api/v1/workbench/biomes", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(updated),
    });
    if (res.ok) {
      el("biome-dialog").close();
      showToast("群系参数已保存");
      await hooks.loadCatalog();
    } else {
      showToast("保存群系失败");
    }
  });

  el("select-map-preset").addEventListener("change", (e) => {
    state.currentMapKey = e.target.value;
    renderMapPreset();
    refreshMapPreview();
  });

  el("btn-map-rand-seed").addEventListener("click", () => {
    el("map-seed").value = String(Math.floor(Math.random() * 1000000));
  });

  el("btn-map-save").addEventListener("click", saveCurrentMap);
  el("btn-map-set-active").addEventListener("click", async () => {
    if (!state.currentMapKey) return;
    el("select-active-map").value = state.currentMapKey;
    el("select-active-map").dispatchEvent(new Event("change"));
  });

  el("btn-map-new").addEventListener("click", async () => {
    const key = `map_${Date.now().toString(36)}`;
    const base = getCurrentMap() || { gen: { sea_level: 0, cave_threshold: 0.42, ore_threshold: 0.48, biome_scale: 0.008, terrain_scale: 0.02, tree_multiplier: 1.0, enable_caves: true, enable_trees: true, enable_structures: true }, enabled_biomes: ["plains", "forest"], region_overrides: [], markers: [] };
    const preset = { ...JSON.parse(JSON.stringify(base)), key, name: `新地图 ${key}`, seed: Math.floor(Math.random() * 100000) };
    const res = await fetch(`/api/v1/workbench/maps/${encodeURIComponent(key)}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(preset),
    });
    if (res.ok) {
      state.currentMapKey = key;
      showToast("已新建地图预设");
      await hooks.loadCatalog();
    }
  });

  el("btn-map-dup").addEventListener("click", async () => {
    const m = getCurrentMap();
    if (!m) return;
    const key = `${m.key}_copy`;
    const copy = { ...JSON.parse(JSON.stringify(m)), key, name: `${m.name} (副本)` };
    const res = await fetch(`/api/v1/workbench/maps/${encodeURIComponent(key)}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(copy),
    });
    if (res.ok) {
      state.currentMapKey = key;
      showToast("已复制地图预设");
      await hooks.loadCatalog();
    }
  });

  el("btn-map-del").addEventListener("click", async () => {
    const m = getCurrentMap();
    if (!m) return;
    const res = await fetch(`/api/v1/workbench/maps/${encodeURIComponent(m.key)}`, { method: "DELETE" });
    if (res.ok) {
      state.currentMapKey = "";
      showToast("已删除地图预设");
      await hooks.loadCatalog();
    } else {
      showToast("无法删除当前预设");
    }
  });

  el("map-tool-group").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-tool]");
    if (!btn) return;
    document.querySelectorAll("#map-tool-group .pill").forEach((b) => b.classList.toggle("active", b === btn));
    state.mapView.tool = btn.getAttribute("data-tool");
    el("map-marker-kind").hidden = state.mapView.tool !== "marker";
    el("map-brush-biome").hidden = !state.mapView.tool.startsWith("brush_");
  });

  el("btn-map-zoom-in").addEventListener("click", () => {
    state.mapView.radius = Math.max(16, Math.floor(state.mapView.radius * 0.75));
    refreshMapPreview();
  });
  el("btn-map-zoom-out").addEventListener("click", () => {
    state.mapView.radius = Math.min(512, Math.floor(state.mapView.radius * 1.35));
    refreshMapPreview();
  });
  el("btn-map-refresh-preview").addEventListener("click", refreshMapPreview);

  el("map-preview-canvas").addEventListener("click", (e) => {
    const m = getCurrentMap();
    if (!m) return;
    const rect = e.target.getBoundingClientRect();
    const nx = (e.clientX - rect.left) / rect.width;
    const nz = (e.clientY - rect.top) / rect.height;
    const wx = Math.round(state.mapView.centerX - state.mapView.radius + nx * state.mapView.radius * 2);
    const wz = Math.round(state.mapView.centerZ - state.mapView.radius + nz * state.mapView.radius * 2);

    if (state.mapView.tool === "marker") {
      m.markers = m.markers || [];
      const kind = el("map-marker-kind").value;
      m.markers.push({ id: `${kind}_${Date.now().toString(36)}`, kind, label: kind, x: wx, z: wz, count: 1, radius: 4, respawn_secs: 30 });
      renderMapLists();
      drawMapPreview();
    } else if (state.mapView.tool.startsWith("brush_")) {
      m.region_overrides = m.region_overrides || [];
      const shape = state.mapView.tool === "brush_circle" ? "circle" : "rect";
      const biome = el("map-brush-biome").value || "plains";
      m.region_overrides.push({ id: `reg_${Date.now().toString(36)}`, name: `${biome} 区域`, shape, center_x: wx, center_z: wz, radius_x: 12, radius_z: 12, biome, height_offset: 0 });
      renderMapLists();
      drawMapPreview();
    }
  });

  el("map-preview-canvas").addEventListener("mousemove", (e) => {
    const rect = e.target.getBoundingClientRect();
    const nx = (e.clientX - rect.left) / rect.width;
    const nz = (e.clientY - rect.top) / rect.height;
    const wx = Math.round(state.mapView.centerX - state.mapView.radius + nx * state.mapView.radius * 2);
    const wz = Math.round(state.mapView.centerZ - state.mapView.radius + nz * state.mapView.radius * 2);
    el("map-hover-info").textContent = `坐标: (${wx}, ${wz}) | 半径: ${state.mapView.radius}`;
  });
}
