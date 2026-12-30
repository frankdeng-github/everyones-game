import { state, hooks, el, showToast, sendPromptToAI, getActiveProjectId, withProjectQuery, formatApiError } from "./state.js";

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

export function openSpriteDialog(spriteName) {
  initSpritePalette();
  el("sprite-name-input").value = spriteName || "custom_sprite";
  const sel = el("sprite-preset-select");
  sel.textContent = "";
  const rawSprites = state.catalog.sprites || [];
  const presets = rawSprites.length
    ? rawSprites.map((s) => (typeof s === "string" ? s : s.name)).filter(Boolean)
    : ["hero", "companion", "elder_npc", "slime", "goblin"];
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
    const w = 16;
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
  img.src = withProjectQuery(`/assets/sprites/${encodeURIComponent(name)}.png`, { t: Date.now() });
}

function floodFillSprite(pixels, width, height, startX, startY, color) {
  const target = pixels[startY * width + startX];
  if (target === color) return;
  const queue = [[startX, startY]];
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
}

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
    floodFillSprite(pixels, width, height, x, y, color);
  } else {
    const val = tool === "eraser" ? null : color;
    pixels[idx] = val;
    if (mirror) pixels[y * width + (width - 1 - x)] = val;
  }
  drawSpriteCanvas();
}

export function initSprite() {
  hooks.openSpriteDialog = openSpriteDialog;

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
    sendPromptToAI(`请为角色/生物「${name}」生成一张 ${state.spriteEditor.width}x${state.spriteEditor.height} 像素风格的 PNG 精灵图并保存到 assets/sprites/${name}.png`, "sprites", name);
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
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ project_id: getActiveProjectId(), png_base64: pngBase64 }),
    });
    const data = await res.json().catch(() => ({}));
    if (res.ok) {
      el("sprite-dialog").close();
      showToast(`精灵图 ${name}.png 已保存`);
      await hooks.loadCatalog();
    } else {
      showToast(`保存精灵图失败：${formatApiError(data, res.status)}`);
    }
  });
}
