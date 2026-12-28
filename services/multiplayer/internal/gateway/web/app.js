(() => {
  const state = {
    catalog: {
      blocks: [],
      items: [],
      recipes: [],
      entities: [],
      biomes: [],
      maps: [],
      structures: [],
      sprites: [],
      active_map: "sunlit_grove",
      gdext_ready: false,
      godot_ready: false,
      preview_ready: false,
    },
    runtimes: [],
    sessionId: "",
    sessionToken: "",
    playerName: "",
    editingBlockIndex: -1,
    editingItemIndex: -1,
    editingEntityIndex: -1,
    editingBiomeIndex: -1,
    entityFilter: "all",
    currentMapKey: "sunlit_grove",
    mapView: { centerX: 0, centerZ: 0, radius: 64, zoom: 1, tool: "pan", preview: null },
    currentStructKey: "",
    structY: 0,
    structBrush: "P",
    spriteEditor: {
      width: 16,
      height: 24,
      pixels: [],
      undoStack: [],
      tool: "pencil",
      mirror: false,
      color: "#C85A32",
    },
    abortController: null,
  };

  const el = (id) => document.getElementById(id);

  function showToast(msg) {
    const toast = el("toast");
    toast.textContent = msg;
    toast.hidden = false;
    setTimeout(() => {
      if (toast.textContent === msg) toast.hidden = true;
    }, 3000);
  }

  function sendPromptToAI(prompt) {
    el("chat-input").value = prompt;
    el("chat-form").requestSubmit();
  }

  function injectAIPrompt(prompt) {
    const input = el("chat-input");
    if (!input) return;
    input.value = prompt;
    input.focus();
    showToast("已填入 AI 提示词，按 Enter 发送或继续编辑");
  }

  // Tabs
  const tabs = Array.from(document.querySelectorAll('[role="tab"]'));
  const panels = Array.from(document.querySelectorAll('[role="tabpanel"]'));
  tabs.forEach((tab) => {
    tab.addEventListener("click", () => {
      tabs.forEach((t) => t.setAttribute("aria-selected", String(t === tab)));
      panels.forEach((p) => {
        p.hidden = p.getAttribute("aria-labelledby") !== tab.id;
      });
      if (tab.id === "tab-maps") {
        renderMapPreset();
        renderStructureEditor();
      }
      if (tab.id === "tab-art") {
        loadArtGaps();
      }
    });
  });

  // Map Subtabs
  document.querySelectorAll(".subtab").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".subtab").forEach((b) => b.classList.toggle("active", b === btn));
      const target = btn.getAttribute("data-subtab");
      ["map-sub-params", "map-sub-canvas", "map-sub-structure"].forEach((id) => {
        el(id).hidden = id !== target;
      });
      if (target === "map-sub-canvas") refreshMapPreview();
      if (target === "map-sub-structure") renderStructureEditor();
    });
  });

  // Launch & Verify
  async function launchTarget(target, resetSave = false) {
    try {
      const res = await fetch("/api/v1/workbench/launch", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ target, reset_save: resetSave, map_key: state.catalog.active_map }),
      });
      const data = await res.json();
      showToast(data.message || (res.ok ? "正在启动..." : "启动失败"));
    } catch (err) {
      showToast("启动请求失败：" + err.message);
    }
  }

  el("btn-launch-editor").addEventListener("click", () => launchTarget("editor", false));
  el("btn-launch-play").addEventListener("click", () => launchTarget("play", false));
  el("btn-launch-rebuild").addEventListener("click", () => launchTarget("play", true));

  el("select-active-map").addEventListener("change", async (e) => {
    const activeMap = e.target.value;
    state.catalog.active_map = activeMap;
    try {
      const res = await fetch("/api/v1/workbench/active-map", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ active_map: activeMap }),
      });
      showToast(res.ok ? `已切换当前地图为 ${activeMap}` : "切换当前地图失败");
    } catch {
      showToast("切换当前地图请求失败");
    }
  });

  el("btn-run-verify").addEventListener("click", async () => {
    el("tab-engine").click();
    const out = el("verify-output");
    out.textContent = "正在运行一键体检...";
    try {
      const res = await fetch("/api/v1/workbench/verify", { method: "POST" });
      const data = await res.json();
      out.textContent = data.output || (data.ok ? "体检通过" : "体检失败");
      showToast(data.ok ? "一键体检通过" : "体检发现问题，请查看输出");
    } catch (err) {
      out.textContent = "体检请求失败：" + err.message;
    }
  });

  // Catalog
  async function loadCatalog() {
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
      renderBiomes();
      renderMapPreset();
      renderStructureEditor();
      renderEngineCards();
      renderArtStatusBadges();
      el("status-pill").textContent = `后端运行中 · ${state.catalog.blocks.length} 方块 · ${state.catalog.entities.length} 角色 · ${state.catalog.maps.length} 地图`;
    } catch {
      el("status-pill").textContent = "无法连接后端";
    }
  }

  function renderMapSelectors() {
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

  // Tab 1: Blocks, Items, Recipes
  function renderBlocks() {
    const tbody = el("blocks-tbody");
    tbody.textContent = "";
    state.catalog.blocks.forEach((b, idx) => {
      const tr = document.createElement("tr");
      const tdTex = document.createElement("td");
      const texName = b.textures && (b.textures.side || b.textures.top);
      if (texName && texName !== "air") {
        const img = document.createElement("img");
        img.src = `/assets/blocks/${texName}.png`;
        img.alt = b.name;
        img.className = "block-tex";
        tdTex.appendChild(img);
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
      const btnEdit = document.createElement("button");
      btnEdit.type = "button";
      btnEdit.className = "btn btn-ghost btn-sm";
      btnEdit.textContent = "编辑";
      btnEdit.addEventListener("click", () => openBlockDialog(idx));
      tdAct.appendChild(btnEdit);
      tr.appendChild(tdAct);
      tbody.appendChild(tr);
    });
  }

  function renderItems() {
    const tbody = el("items-tbody");
    if (!tbody) return;
    tbody.textContent = "";
    state.catalog.items.forEach((it, idx) => {
      const tr = document.createElement("tr");

      // Name cell with 16x16 icon + quick "补图" button if missing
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

  function renderRecipes() {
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

  function openBlockDialog(idx) {
    state.editingBlockIndex = idx;
    const b = state.catalog.blocks[idx];
    el("edit-block-name").value = b.name;
    el("edit-block-hardness").value = String(b.hardness);
    el("edit-block-light").value = String(b.light_emission);
    el("edit-block-solid").checked = !!b.solid;
    el("edit-block-transparent").checked = !!b.transparent;
    el("block-dialog").showModal();
  }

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

  el("btn-refresh-catalog").addEventListener("click", loadCatalog);
  el("btn-ask-ai-recipe").addEventListener("click", () => sendPromptToAI("请帮我新增一个实用的制作台配方，并更新到 data/recipes.json"));

  // Tab 2: Entities & Creatures
  el("entity-filter-pills").addEventListener("click", (e) => {
    const btn = e.target.closest(".pill");
    if (!btn) return;
    document.querySelectorAll("#entity-filter-pills .pill").forEach((p) => p.classList.toggle("active", p === btn));
    state.entityFilter = btn.getAttribute("data-cat") || "all";
    renderEntities();
  });

  function renderEntities() {
    const tbody = el("entities-tbody");
    if (!tbody) return;
    tbody.textContent = "";
    const cats = state.entityFilter === "all" ? null : state.entityFilter.split(",");
    state.catalog.entities.forEach((ent, idx) => {
      if (cats && !cats.includes(ent.category)) return;
      const tr = document.createElement("tr");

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
      tdCat.textContent = `${ent.category || "creature"} · ${ent.faction || "passive"}`;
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
      btnEdit.addEventListener("click", () => openEntityDialog(idx));

      const btnSpr = document.createElement("button");
      btnSpr.type = "button";
      btnSpr.className = "btn btn-amber btn-sm";
      btnSpr.textContent = "画精灵图";
      btnSpr.addEventListener("click", () => openSpriteDialog(ent.sprite || ent.key));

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
      visual_type: "sprite_2d",
      ai_profile: el("edit-ent-ai").value,
      sprite: el("edit-ent-sprite").value.trim(),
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

  // 4-in-1 Visual Pixel Sprite Editor
  const SPRITE_PALETTE = ["#261F18", "#5B7A5E", "#C85A32", "#D49B38", "#F4EFE6", "#78B856", "#4A90E2", "#A93B2B"];

  function initSpritePalette() {
    const pal = el("sprite-palette");
    if (!pal) return;
    pal.textContent = "";
    SPRITE_PALETTE.forEach((col) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "swatch";
      btn.style.background = col;
      btn.addEventListener("click", () => {
        state.spriteEditor.color = col;
        el("sprite-color-picker").value = col;
      });
      pal.appendChild(btn);
    });
  }

  function resetSpritePixels(w, h) {
    state.spriteEditor.width = w;
    state.spriteEditor.height = h;
    state.spriteEditor.pixels = Array.from({ length: w * h }, () => null);
    state.spriteEditor.undoStack = [];
    drawSpriteCanvas();
  }

  function drawSpriteCanvas() {
    const canvas = el("sprite-canvas");
    if (!canvas) return;
    const { width, height, pixels } = state.spriteEditor;
    const scale = 16;
    canvas.width = width * scale;
    canvas.height = height * scale;
    const ctx = canvas.getContext("2d");
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    for (let y = 0; y < height; y++) {
      for (let x = 0; x < width; x++) {
        const c = pixels[y * width + x];
        if (c) {
          ctx.fillStyle = c;
          ctx.fillRect(x * scale, y * scale, scale, scale);
        }
      }
    }
  }

  function openSpriteDialog(spriteName) {
    initSpritePalette();
    el("sprite-name-input").value = spriteName || "custom_sprite";
    const sel = el("sprite-preset-select");
    sel.textContent = "";
    const presets = state.catalog.sprites.length ? state.catalog.sprites : ["hero", "companion", "elder_npc", "slime", "goblin"];
    presets.forEach((s) => {
      const opt = document.createElement("option");
      opt.value = s;
      opt.textContent = s;
      sel.appendChild(opt);
    });
    if (spriteName && presets.includes(spriteName)) sel.value = spriteName;
    resetSpritePixels(16, 24);
    loadSpriteImageToCanvas(spriteName);
    el("sprite-dialog").showModal();
  }

  function loadSpriteImageToCanvas(name) {
    if (!name) return;
    const img = new Image();
    img.crossOrigin = "anonymous";
    img.onload = () => {
      const w = img.width <= 16 ? 16 : 16;
      const h = img.height <= 16 ? 16 : 24;
      el("sprite-size-select").value = `${w}x${h}`;
      state.spriteEditor.width = w;
      state.spriteEditor.height = h;
      const off = document.createElement("canvas");
      off.width = w;
      off.height = h;
      const octx = off.getContext("2d");
      octx.drawImage(img, 0, 0, w, h);
      const data = octx.getImageData(0, 0, w, h).data;
      const px = [];
      for (let i = 0; i < data.length; i += 4) {
        if (data[i + 3] < 20) px.push(null);
        else px.push(`#${[data[i], data[i + 1], data[i + 2]].map((v) => v.toString(16).padStart(2, "0")).join("")}`);
      }
      state.spriteEditor.pixels = px;
      drawSpriteCanvas();
    };
    img.src = `/assets/sprites/${name}.png?t=${Date.now()}`;
  }

  el("sprite-preset-select").addEventListener("change", (e) => {
    el("sprite-name-input").value = e.target.value;
    loadSpriteImageToCanvas(e.target.value);
  });

  el("sprite-size-select").addEventListener("change", (e) => {
    const [w, h] = e.target.value.split("x").map(Number);
    resetSpritePixels(w, h);
  });

  el("sprite-color-picker").addEventListener("input", (e) => {
    state.spriteEditor.color = e.target.value;
  });

  el("sprite-tools").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-stool]");
    if (!btn) return;
    document.querySelectorAll("#sprite-tools [data-stool]").forEach((b) => b.classList.toggle("active", b === btn));
    state.spriteEditor.tool = btn.getAttribute("data-stool");
  });

  el("btn-sprite-mirror").addEventListener("click", () => {
    state.spriteEditor.mirror = !state.spriteEditor.mirror;
    el("btn-sprite-mirror").textContent = `镜像: ${state.spriteEditor.mirror ? "开" : "关"}`;
  });

  el("btn-sprite-undo").addEventListener("click", () => {
    if (state.spriteEditor.undoStack.length > 0) {
      state.spriteEditor.pixels = state.spriteEditor.undoStack.pop();
      drawSpriteCanvas();
    }
  });

  el("sprite-upload").addEventListener("change", (e) => {
    const file = e.target.files[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      const img = new Image();
      img.onload = () => {
        const { width, height } = state.spriteEditor;
        const off = document.createElement("canvas");
        off.width = width;
        off.height = height;
        const octx = off.getContext("2d");
        octx.drawImage(img, 0, 0, width, height);
        const data = octx.getImageData(0, 0, width, height).data;
        state.spriteEditor.undoStack.push([...state.spriteEditor.pixels]);
        state.spriteEditor.pixels = Array.from({ length: width * height }, (_, i) => {
          const a = data[i * 4 + 3];
          if (a < 20) return null;
          return `#${[data[i * 4], data[i * 4 + 1], data[i * 4 + 2]].map((v) => v.toString(16).padStart(2, "0")).join("")}`;
        });
        drawSpriteCanvas();
      };
      img.src = reader.result;
    };
    reader.readAsDataURL(file);
  });

  function applySpriteTool(x, y) {
    const { width, height, pixels, tool, color, mirror } = state.spriteEditor;
    if (x < 0 || y < 0 || x >= width || y >= height) return;
    const idx = y * width + x;
    if (tool === "eyedropper") {
      if (pixels[idx]) {
        state.spriteEditor.color = pixels[idx];
        el("sprite-color-picker").value = pixels[idx];
      }
      return;
    }
    state.spriteEditor.undoStack.push([...pixels]);
    if (state.spriteEditor.undoStack.length > 30) state.spriteEditor.undoStack.shift();

    if (tool === "bucket") {
      const target = pixels[idx];
      if (target === color) return;
      const queue = [[x, y]];
      const seen = new Set();
      while (queue.length > 0) {
        const [cx, cy] = queue.shift();
        const k = `${cx},${cy}`;
        if (seen.has(k) || cx < 0 || cy < 0 || cx >= width || cy >= height) continue;
        if (pixels[cy * width + cx] !== target) continue;
        seen.add(k);
        pixels[cy * width + cx] = color;
        queue.push([cx + 1, cy], [cx - 1, cy], [cx, cy + 1], [cx, cy - 1]);
      }
    } else {
      const val = tool === "eraser" ? null : color;
      pixels[idx] = val;
      if (mirror) pixels[y * width + (width - 1 - x)] = val;
    }
    drawSpriteCanvas();
  }

  let spriteDrawing = false;
  el("sprite-canvas").addEventListener("pointerdown", (e) => {
    spriteDrawing = true;
    const rect = e.target.getBoundingClientRect();
    const x = Math.floor(((e.clientX - rect.left) / rect.width) * state.spriteEditor.width);
    const y = Math.floor(((e.clientY - rect.top) / rect.height) * state.spriteEditor.height);
    applySpriteTool(x, y);
  });
  el("sprite-canvas").addEventListener("pointermove", (e) => {
    if (!spriteDrawing || state.spriteEditor.tool === "bucket" || state.spriteEditor.tool === "eyedropper") return;
    const rect = e.target.getBoundingClientRect();
    const x = Math.floor(((e.clientX - rect.left) / rect.width) * state.spriteEditor.width);
    const y = Math.floor(((e.clientY - rect.top) / rect.height) * state.spriteEditor.height);
    applySpriteTool(x, y);
  });
  window.addEventListener("pointerup", () => { spriteDrawing = false; });

  el("btn-sprite-ai").addEventListener("click", () => {
    const name = el("sprite-name-input").value.trim() || "new_creature";
    el("sprite-dialog").close();
    sendPromptToAI(`请为角色/生物「${name}」生成一张 ${state.spriteEditor.width}x${state.spriteEditor.height} 像素风格的 PNG 精灵图并保存到 assets/textures/sprites/${name}.png`);
  });

  el("btn-sprite-cancel").addEventListener("click", () => el("sprite-dialog").close());
  el("btn-sprite-save").addEventListener("click", async () => {
    const name = el("sprite-name-input").value.trim();
    if (!name) return showToast("请输入精灵名");
    const { width, height, pixels } = state.spriteEditor;
    const off = document.createElement("canvas");
    off.width = width;
    off.height = height;
    const octx = off.getContext("2d");
    for (let y = 0; y < height; y++) {
      for (let x = 0; x < width; x++) {
        const c = pixels[y * width + x];
        if (c) {
          octx.fillStyle = c;
          octx.fillRect(x, y, 1, 1);
        }
      }
    }
    const pngBase64 = off.toDataURL("image/png").split(",")[1];
    const res = await fetch(`/api/v1/workbench/sprites/${encodeURIComponent(name)}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ png_base64: pngBase64 }),
    });
    if (res.ok) {
      el("sprite-dialog").close();
      showToast(`精灵图 ${name}.png 已保存`);
      await loadCatalog();
    } else {
      showToast("保存精灵图失败");
    }
  });

  // Tab 3: Map Design
  function getCurrentMap() {
    return state.catalog.maps.find((m) => m.key === state.currentMapKey) || state.catalog.maps[0] || null;
  }

  function renderMapPreset() {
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

  function renderBiomes() {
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
      await loadCatalog();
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
      await loadCatalog();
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
      await loadCatalog();
    }
  });

  el("btn-map-del").addEventListener("click", async () => {
    const m = getCurrentMap();
    if (!m) return;
    const res = await fetch(`/api/v1/workbench/maps/${encodeURIComponent(m.key)}`, { method: "DELETE" });
    if (res.ok) {
      state.currentMapKey = "";
      showToast("已删除地图预设");
      await loadCatalog();
    } else {
      showToast("无法删除当前预设");
    }
  });

  // 2D Live Top-Down Map Canvas
  el("map-tool-group").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-tool]");
    if (!btn) return;
    document.querySelectorAll("#map-tool-group .pill").forEach((b) => b.classList.toggle("active", b === btn));
    state.mapView.tool = btn.getAttribute("data-tool");
    el("map-marker-kind").hidden = state.mapView.tool !== "marker";
    el("map-brush-biome").hidden = !state.mapView.tool.startsWith("brush_");
  });

  async function refreshMapPreview() {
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
    } catch {
      // ignore if preview endpoint not yet wired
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

  // Y-Slice Structure Blueprint Editor
  function getCurrentStruct() {
    return state.catalog.structures.find((s) => s.key === state.currentStructKey) || state.catalog.structures[0] || null;
  }

  function renderStructureEditor() {
    const sel = el("select-structure");
    if (!sel) return;
    sel.textContent = "";
    state.catalog.structures.forEach((s) => {
      const opt = document.createElement("option");
      opt.value = s.key;
      opt.textContent = `${s.name} (${s.key})`;
      sel.appendChild(opt);
    });
    const st = getCurrentStruct();
    if (!st) return;
    sel.value = st.key;
    const maxY = Math.max(0, (st.layers ? st.layers.length : 1) - 1);
    el("struct-y-slider").max = String(maxY);
    if (state.structY > maxY) state.structY = maxY;
    el("struct-y-slider").value = String(state.structY);
    el("struct-y-label").textContent = String(state.structY);

    const pal = el("struct-palette");
    pal.textContent = "";
    const entries = [[".", "空气 (擦除)"], ...Object.entries(st.palette || {})];
    entries.forEach(([sym, blk]) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `palette-btn ${state.structBrush === sym ? "active" : ""}`;
      btn.textContent = `${sym}: ${blk}`;
      btn.addEventListener("click", () => {
        state.structBrush = sym;
        renderStructureEditor();
      });
      pal.appendChild(btn);
    });
    drawStructureCanvas();
  }

  function drawStructureCanvas() {
    const st = getCurrentStruct();
    const canvas = el("structure-canvas");
    if (!st || !canvas) return;
    const layer = (st.layers && st.layers[state.structY]) || [];
    const rows = layer.length || 5;
    const cols = (layer[0] && layer[0].length) || 5;
    const cell = Math.floor(320 / Math.max(rows, cols));
    const ctx = canvas.getContext("2d");
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    for (let z = 0; z < rows; z++) {
      for (let x = 0; x < cols; x++) {
        const ch = (layer[z] && layer[z][x]) || ".";
        ctx.fillStyle = ch === "." ? "#FAF7F2" : "#C85A32";
        ctx.fillRect(x * cell, z * cell, cell - 1, cell - 1);
        ctx.strokeStyle = "#D8CEC0";
        ctx.strokeRect(x * cell, z * cell, cell, cell);
        if (ch !== ".") {
          ctx.fillStyle = "#F7F3EB";
          ctx.font = "12px sans-serif";
          ctx.fillText(ch, x * cell + 6, z * cell + 16);
        }
      }
    }
  }

  el("select-structure").addEventListener("change", (e) => {
    state.currentStructKey = e.target.value;
    state.structY = 0;
    renderStructureEditor();
  });

  el("struct-y-slider").addEventListener("input", (e) => {
    state.structY = parseInt(e.target.value, 10) || 0;
    el("struct-y-label").textContent = String(state.structY);
    drawStructureCanvas();
  });

  el("structure-canvas").addEventListener("click", (e) => {
    const st = getCurrentStruct();
    if (!st || !st.layers || !st.layers[state.structY]) return;
    const layer = st.layers[state.structY];
    const rows = layer.length;
    const cols = layer[0].length;
    const cell = Math.floor(320 / Math.max(rows, cols));
    const rect = e.target.getBoundingClientRect();
    const x = Math.floor((e.clientX - rect.left) / cell);
    const z = Math.floor((e.clientY - rect.top) / cell);
    if (x >= 0 && x < cols && z >= 0 && z < rows) {
      const row = layer[z].split("");
      row[x] = state.structBrush;
      layer[z] = row.join("");
      drawStructureCanvas();
    }
  });

  el("btn-struct-copy-prev").addEventListener("click", () => {
    const st = getCurrentStruct();
    if (!st || state.structY <= 0) return;
    st.layers[state.structY] = [...st.layers[state.structY - 1]];
    drawStructureCanvas();
  });

  el("btn-struct-clear-layer").addEventListener("click", () => {
    const st = getCurrentStruct();
    if (!st || !st.layers[state.structY]) return;
    st.layers[state.structY] = st.layers[state.structY].map((r) => ".".repeat(r.length));
    drawStructureCanvas();
  });

  el("btn-struct-save").addEventListener("click", async () => {
    const st = getCurrentStruct();
    if (!st) return;
    const res = await fetch(`/api/v1/workbench/structures/${encodeURIComponent(st.key)}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(st),
    });
    showToast(res.ok ? `结构蓝图 ${st.name} 已保存` : "保存结构蓝图失败");
  });

  el("btn-struct-ai").addEventListener("click", () => {
    sendPromptToAI("请设计一个新的 5x5x5 体素建筑结构蓝图（如瞭望塔或林地小屋）并保存到 data/structures/");
  });

  // Tab 4: Lobby
  el("auth-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const name = el("auth-name").value.trim();
    if (!name) return;
    const res = await fetch("/api/v1/auth/guest", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ display_name: name }),
    });
    if (res.ok) {
      const data = await res.json();
      state.sessionToken = data.session_token;
      state.playerName = data.display_name;
      el("auth-status").textContent = `已登录：${data.display_name}`;
      showToast("游客登录成功");
    }
  });

  async function refreshLobby() {
    const [nodesRes, roomsRes] = await Promise.all([fetch("/api/v1/nodes"), fetch("/api/v1/rooms")]);
    const nodes = nodesRes.ok ? (await nodesRes.json()).nodes || [] : [];
    const rooms = roomsRes.ok ? (await roomsRes.json()).rooms || [] : [];
    el("lobby-summary").textContent = `节点：${nodes.length} | 房间：${rooms.length}`;

    const tbody = el("rooms-tbody");
    tbody.textContent = "";
    rooms.forEach((rm) => {
      const tr = document.createElement("tr");
      const tdN = document.createElement("td");
      tdN.textContent = rm.name || rm.id;
      const tdM = document.createElement("td");
      tdM.textContent = rm.map_key || state.catalog.active_map || "sunlit_grove";
      const tdP = document.createElement("td");
      tdP.textContent = `${rm.player_count || 0}/${rm.max_players || 8}`;
      const tdS = document.createElement("td");
      tdS.textContent = rm.status || "open";
      const tdA = document.createElement("td");
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "btn btn-primary btn-sm";
      btn.textContent = "加入";
      btn.addEventListener("click", () => joinRoom(rm.id));
      tdA.appendChild(btn);
      tr.append(tdN, tdM, tdP, tdS, tdA);
      tbody.appendChild(tr);
    });
  }

  async function joinRoom(id) {
    if (!state.sessionToken) return showToast("请先登录游客身份");
    const res = await fetch(`/api/v1/rooms/${encodeURIComponent(id)}/join`, {
      method: "POST",
      headers: { Authorization: `Bearer ${state.sessionToken}` },
    });
    showToast(res.ok ? "已获取加入凭证" : "加入房间失败");
  }

  el("btn-reg-node").addEventListener("click", async () => {
    const res = await fetch("/api/v1/nodes/register", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: "local-node", endpoint: "127.0.0.1:7777", capacity: 8, region: "local" }),
    });
    showToast(res.ok ? "本地节点已注册" : "注册节点失败");
    await refreshLobby();
  });

  el("btn-create-room").addEventListener("click", async () => {
    if (!state.sessionToken) return showToast("请先登录游客身份");
    const mapKey = el("select-room-map") ? el("select-room-map").value : state.catalog.active_map;
    const res = await fetch("/api/v1/rooms", {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${state.sessionToken}` },
      body: JSON.stringify({ name: `${state.playerName || "玩家"}的房间`, max_players: 8, map_key: mapKey }),
    });
    showToast(res.ok ? "房间已创建" : "创建房间失败（请先注册节点）");
    await refreshLobby();
  });

  el("btn-refresh-lobby").addEventListener("click", refreshLobby);

  // Tab 5: Engine Cards
  function renderEngineCards() {
    const box = el("engine-cards");
    box.textContent = "";
    const items = [
      { title: "Rust 模拟核心 (voxel-gdext)", ok: state.catalog.gdext_ready, desc: state.catalog.gdext_ready ? "已编译就绪" : "尚未编译" },
      { title: "Godot 4 引擎", ok: state.catalog.godot_ready, desc: state.catalog.godot_ready ? "已检测到可用运行时" : "未在 PATH 检测到 godot" },
      { title: "地图预览器 (preview_ready)", ok: state.catalog.preview_ready, desc: state.catalog.preview_ready ? "2D 俯视预览已就绪" : "使用本地模拟预览" },
      {
        title: "CreateArt 美术服务 (:43215)",
        ok: !!(state.catalog.create_art && state.catalog.create_art.reachable),
        desc: state.catalog.create_art && state.catalog.create_art.reachable
          ? `已连接 · 插件${state.catalog.create_art.extension_connected ? "在线" : "未连"}`
          : "未检测到 CreateArt 服务",
      },
      {
        title: "Godot MCP 桥接 (:18085)",
        ok: !!(state.catalog.godot_bridge && state.catalog.godot_bridge.connected),
        desc: state.catalog.godot_bridge && state.catalog.godot_bridge.connected
          ? `已连接 (${state.catalog.godot_bridge.mode || "editor"})`
          : "编辑器桥接未连接（可用无头回退）",
      },
      ...state.runtimes.map((r) => ({ title: `AI 引擎：${r.name}`, ok: r.available, desc: r.available ? "已安装可用" : "未检测到 CLI" })),
    ];
    items.forEach((it) => {
      const card = document.createElement("div");
      card.className = "engine-card";
      const h = document.createElement("h4");
      h.textContent = it.title;
      const p = document.createElement("p");
      p.className = it.ok ? "status-ok" : "status-warn";
      p.textContent = it.desc;
      card.append(h, p);
      box.appendChild(card);
    });
  }

  // AI Runtimes & Chat SSE
  async function loadRuntimes() {
    try {
      const res = await fetch("/api/v1/workbench/runtimes");
      if (!res.ok) return;
      const data = await res.json();
      state.runtimes = data.runtimes || [];
      const sel = el("select-runtime");
      sel.textContent = "";
      state.runtimes.forEach((r) => {
        const opt = document.createElement("option");
        opt.value = r.id;
        opt.textContent = r.available ? r.name : `${r.name} (未安装)`;
        sel.appendChild(opt);
      });
      renderEngineCards();
    } catch { /* ignore */ }
  }

  function appendMsg(role, text) {
    const empty = el("chat-empty");
    if (empty) empty.remove();
    const div = document.createElement("div");
    div.className = `msg msg-${role}`;
    div.textContent = text;
    el("chat-messages").appendChild(div);
    el("chat-messages").scrollTop = el("chat-messages").scrollHeight;
    return div;
  }

  el("quick-chips").addEventListener("click", (e) => {
    const chip = e.target.closest(".chip");
    if (!chip) return;
    sendPromptToAI(chip.getAttribute("data-prompt"));
  });

  el("btn-new-chat").addEventListener("click", () => {
    state.sessionId = "";
    el("chat-messages").textContent = "";
    showToast("已开启新对话");
  });

  el("chat-input").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      el("chat-form").requestSubmit();
    }
  });

  el("btn-abort").addEventListener("click", async () => {
    if (state.abortController) state.abortController.abort();
    if (state.sessionId) {
      await fetch("/api/v1/workbench/chat/abort", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_id: state.sessionId }),
      });
    }
  });

  el("chat-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const prompt = el("chat-input").value.trim();
    if (!prompt) return;
    el("chat-input").value = "";
    appendMsg("user", prompt);
    const aiMsg = appendMsg("assistant", "正在思考...");
    el("btn-send").disabled = true;
    el("btn-abort").hidden = false;
    state.abortController = new AbortController();

    try {
      const res = await fetch("/api/v1/workbench/chat/stream", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          runtime: el("select-runtime").value,
          permission: el("select-permission").value,
          session_id: state.sessionId,
          prompt,
        }),
        signal: state.abortController.signal,
      });

      const reader = res.body.getReader();
      const dec = new TextDecoder();
      let buf = "";
      let acc = "";
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buf += dec.decode(value, { stream: true });
        const lines = buf.split("\n");
        buf = lines.pop() || "";
        for (const line of lines) {
          if (!line.startsWith("data:")) continue;
          const payload = line.slice(5).trim();
          if (!payload) continue;
          try {
            const ev = JSON.parse(payload);
            if (ev.session_id) state.sessionId = ev.session_id;
            if (ev.type === "delta" && ev.text) {
              acc += ev.text;
              aiMsg.textContent = acc;
            } else if (ev.type === "error" && ev.message) {
              aiMsg.textContent = `错误：${ev.message}`;
            } else if (ev.type === "done") {
              if (!acc) aiMsg.textContent = "已完成。";
              await loadCatalog();
            }
          } catch { /* ignore */ }
        }
      }
    } catch (err) {
      if (err.name === "AbortError") aiMsg.textContent += "\n[已停止]";
      else aiMsg.textContent = `请求失败：${err.message}`;
    } finally {
      el("btn-send").disabled = false;
      el("btn-abort").hidden = true;
      state.abortController = null;
    }
  });

  // M4: Contextual AI buttons across all sections
  el("btn-ask-ai-items")?.addEventListener("click", () => {
    const keys = state.catalog.items.slice(0, 6).map((it) => it.key).join(", ");
    injectAIPrompt(`当前共有 ${state.catalog.items.length} 个物品/武器（示例：${keys}）。请帮我调整数值、新增武器或补齐物品图标：`);
  });
  el("btn-ask-ai-entities")?.addEventListener("click", () => {
    const keys = state.catalog.entities.slice(0, 6).map((e) => `${e.name}(${e.key})`).join(", ");
    injectAIPrompt(`当前共有 ${state.catalog.entities.length} 个角色/生物（${keys}）。请帮我调整属性、掉落物、刷新规则或新增角色：`);
  });
  el("btn-ask-ai-biomes")?.addEventListener("click", () => {
    const keys = state.catalog.biomes.map((b) => b.key).join(", ");
    injectAIPrompt(`当前生态群系包括：${keys}。请帮我调整群系地形高度、地表方块或新增群系：`);
  });
  el("btn-ask-ai-map")?.addEventListener("click", () => {
    const m = getCurrentMap();
    const ctx = m ? `${m.name}(${m.key}, seed=${m.seed}, sea_level=${m.sea_level})` : "当前地图预设";
    injectAIPrompt(`针对地图预设 ${ctx}，请帮我调整地形参数、出生点或怪物营哨标记：`);
  });

  // M4: Art Workshop (CreateArt + Godot MCP)
  let artGaps = [];
  let artFilter = "all";

  function renderArtStatusBadges() {
    const ca = state.catalog.create_art;
    const gb = state.catalog.godot_bridge;
    const bCA = el("art-badge-createart");
    const bExt = el("art-badge-extension");
    const bGodot = el("art-badge-godot");
    if (bCA) {
      const ok = !!(ca && ca.reachable);
      bCA.textContent = ok ? "CreateArt :43215 · 在线" : "CreateArt :43215 · 离线";
      bCA.className = `art-badge ${ok ? "ok" : "warn"}`;
    }
    if (bExt) {
      const ok = !!(ca && ca.extension_connected);
      bExt.textContent = ok ? "Chrome 伴随插件 · 已连接" : "Chrome 伴随插件 · 未连接";
      bExt.className = `art-badge ${ok ? "ok" : "warn"}`;
    }
    if (bGodot) {
      const ok = !!(gb && gb.connected);
      bGodot.textContent = ok ? `Godot MCP :18085 · 已连接 (${gb.mode || "editor"})` : "Godot MCP :18085 · 未连接";
      bGodot.className = `art-badge ${ok ? "ok" : "warn"}`;
    }
  }

  function renderArtGaps() {
    const box = el("art-gaps-list");
    if (!box) return;
    box.textContent = "";
    const filtered = artGaps.filter((g) => artFilter === "all" || g.status === artFilter);
    if (filtered.length === 0) {
      const p = document.createElement("p");
      p.className = "muted";
      p.textContent = artGaps.length === 0 ? "当前没有缺失或占位的美术资源。" : "当前筛选条件下没有资源。";
      box.appendChild(p);
      return;
    }
    filtered.forEach((g) => {
      const card = document.createElement("div");
      card.className = "art-gap-card";
      const head = document.createElement("div");
      head.className = "art-gap-head";

      const titleLabel = document.createElement("label");
      titleLabel.className = "art-gap-title";
      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.className = "art-gap-cb";
      cb.checked = g.status === "missing";
      cb.dataset.key = g.key;
      cb.dataset.kind = g.kind || "";
      const nameSpan = document.createElement("span");
      nameSpan.textContent = `${g.key} (${g.kind || "asset"})`;
      titleLabel.append(cb, nameSpan);

      const meta = document.createElement("span");
      meta.className = `art-badge ${g.status === "missing" ? "warn" : ""}`;
      meta.textContent = g.status || "missing";

      head.append(titleLabel, meta);

      const promptArea = document.createElement("textarea");
      promptArea.className = "art-gap-prompt";
      promptArea.value = g.prompt || "";
      promptArea.dataset.key = g.key;

      card.append(head, promptArea);
      box.appendChild(card);
    });
  }

  async function loadArtGaps() {
    try {
      const res = await fetch("/api/v1/workbench/art/gaps");
      if (!res.ok) {
        showToast("扫描美术缺口失败");
        return;
      }
      const data = await res.json();
      artGaps = data.gaps || data.items || [];
      renderArtGaps();
      renderArtStatusBadges();
    } catch (err) {
      showToast(`扫描美术缺口异常：${err.message}`);
    }
  }

  function getSelectedArtItems() {
    const box = el("art-gaps-list");
    if (!box) return [];
    const cards = Array.from(box.querySelectorAll(".art-gap-card"));
    const selected = [];
    cards.forEach((card) => {
      const cb = card.querySelector(".art-gap-cb");
      const ta = card.querySelector(".art-gap-prompt");
      if (cb && cb.checked) {
        selected.push({
          key: cb.dataset.key,
          kind: cb.dataset.kind,
          prompt: ta ? ta.value : "",
        });
      }
    });
    return selected;
  }

  document.querySelectorAll("#art-filter-pills .pill").forEach((pill) => {
    pill.addEventListener("click", () => {
      document.querySelectorAll("#art-filter-pills .pill").forEach((p) => p.classList.toggle("active", p === pill));
      artFilter = pill.getAttribute("data-art-filter") || "all";
      renderArtGaps();
    });
  });

  el("btn-art-refresh")?.addEventListener("click", loadArtGaps);

  el("btn-art-enqueue")?.addEventListener("click", async () => {
    const items = getSelectedArtItems();
    if (items.length === 0) {
      showToast("请先勾选至少一项美术资源");
      return;
    }
    try {
      const res = await fetch("/api/v1/workbench/art/enqueue", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ items }),
      });
      const data = await res.json().catch(() => ({}));
      showToast(res.ok ? `已推送 ${items.length} 项到 CreateArt 伴随队列` : `推送失败：${data.error || res.status}`);
    } catch (err) {
      showToast(`推送异常：${err.message}`);
    }
  });

  el("btn-art-sync")?.addEventListener("click", async () => {
    try {
      const res = await fetch("/api/v1/workbench/art/sync", { method: "POST" });
      const data = await res.json().catch(() => ({}));
      showToast(res.ok ? `已拉取入库 ${data.synced ?? ""} 项` : `拉取失败：${data.error || res.status}`);
      await loadArtGaps();
      await loadCatalog();
    } catch (err) {
      showToast(`拉取异常：${err.message}`);
    }
  });

  el("btn-art-generate")?.addEventListener("click", async () => {
    const items = getSelectedArtItems();
    if (items.length === 0) {
      showToast("请先勾选至少一项美术资源");
      return;
    }
    try {
      const res = await fetch("/api/v1/workbench/art/generate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ item: items[0], items }),
      });
      const data = await res.json().catch(() => ({}));
      showToast(res.ok ? `网关直出完成：${items[0].key}` : `网关直出失败：${data.error || res.status}`);
      await loadArtGaps();
      await loadCatalog();
    } catch (err) {
      showToast(`网关直出异常：${err.message}`);
    }
  });

  el("btn-art-reimport")?.addEventListener("click", async () => {
    try {
      const res = await fetch("/api/v1/workbench/godot/reimport", { method: "POST" });
      const data = await res.json().catch(() => ({}));
      showToast(res.ok ? "已通知 Godot 重导素材" : `重导失败：${data.error || res.status}`);
    } catch (err) {
      showToast(`重导异常：${err.message}`);
    }
  });

  // Init
  loadRuntimes();
  loadCatalog();
  refreshLobby();
})();
