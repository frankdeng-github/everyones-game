import { state, hooks, el, showToast, injectAIPrompt, getActiveProjectId, withProjectQuery } from "./state.js";

let artGaps = [];
let artFilter = "all";

const formatErr = (data, status) =>
  data?.error?.message || (typeof data?.error === "string" ? data.error : "") || status;

async function launchTarget(target, resetSave = false) {
  try {
    const res = await fetch("/api/v1/workbench/launch", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        target,
        reset_save: resetSave,
        map: state.catalog.active_map,
        project_id: state.activeProjectId || "",
      }),
    });
    const data = await res.json().catch(() => ({}));
    showToast(res.ok ? (data.message || "正在启动...") : `启动失败：${formatErr(data, res.status)}`);
  } catch (err) {
    showToast("启动请求失败：" + err.message);
  }
}

export function renderArtStatusBadges() {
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
    meta.className = `art-badge ${g.status === "missing" ? "warn" : (g.scope === "project" ? "ok" : "")}`;
    const scopeSuffix = g.scope === "project" ? " · 项目" : "";
    meta.textContent = `${g.status || "missing"}${scopeSuffix}`;

    head.append(titleLabel, meta);

    const promptArea = document.createElement("textarea");
    promptArea.className = "art-gap-prompt";
    promptArea.value = g.prompt || "";
    promptArea.dataset.key = g.key;

    card.append(head, promptArea);
    box.appendChild(card);
  });
}

export async function loadArtGaps() {
  try {
    const res = await fetch(withProjectQuery("/api/v1/workbench/art/gaps"));
    if (!res.ok) {
      showToast("扫描美术缺口失败");
      return;
    }
    const data = await res.json();
    artGaps = (data.gaps || data.items || []).map((g) => ({
      ...g,
      key: g.key || g.id || "",
      prompt: g.prompt || "",
    }));
    renderArtGaps();
    renderArtStatusBadges();
    const pid = state.activeProjectId || state.projects?.[0]?.id || "";
    const styleLabels = {
      "sunlit-cedar-voxel": "暖阳雪松体素",
      "crisp-minecraft-voxel": "经典像素方块（MC风）",
      "cozy-storybook-lowpoly": "温馨绘本低模",
      "dark-dungeon-voxel": "暗黑地牢体素",
    };
    if (pid) {
      fetch(`/api/v1/workbench/art/prompt/specs?project_id=${encodeURIComponent(pid)}`)
        .then((r) => (r.ok ? r.json() : null))
        .then((info) => {
          const badge = el("art-style-summary");
          const cid = info?.style_bible?.chipset_id;
          if (badge && cid) {
            badge.textContent = `风格圣经: ${styleLabels[cid] || cid}`;
          }
        })
        .catch(() => {});
    }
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

export function initArt() {
  hooks.renderArtStatusBadges = renderArtStatusBadges;
  hooks.loadArtGaps = loadArtGaps;

  el("btn-launch-editor").addEventListener("click", () => launchTarget("editor", false));
  el("btn-launch-play").addEventListener("click", () => launchTarget("play", false));
  el("btn-launch-rebuild").addEventListener("click", () => launchTarget("play", true));
  el("btn-art-ai-style")?.addEventListener("click", () => {
    injectAIPrompt(
      "请使用 art-prompt-direction 技能的 Workflow A：先读取当前项目 style.md 与可选风格芯片，向我提 1 轮 3-4 个带默认值的问题，确认后写入 workspace/context/style.md。",
      "art",
      "style"
    );
  });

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
        body: JSON.stringify({ project_id: getActiveProjectId(), items }),
      });
      const data = await res.json().catch(() => ({}));
      showToast(res.ok ? `已推送 ${items.length} 项到 CreateArt 伴随队列` : `推送失败：${formatErr(data, res.status)}`);
    } catch (err) {
      showToast(`推送异常：${err.message}`);
    }
  });

  el("btn-art-sync")?.addEventListener("click", async () => {
    try {
      const res = await fetch("/api/v1/workbench/art/sync", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ project_id: getActiveProjectId() }),
      });
      const data = await res.json().catch(() => ({}));
      showToast(res.ok ? `已拉取入库 ${(data.synced || []).length} 项` : `拉取失败：${formatErr(data, res.status)}`);
      await loadArtGaps();
      await hooks.loadCatalog();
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
        body: JSON.stringify({ project_id: getActiveProjectId(), item: items[0], items }),
      });
      const data = await res.json().catch(() => ({}));
      showToast(res.ok ? `网关直出完成：${items[0].key}` : `网关直出失败：${formatErr(data, res.status)}`);
      await loadArtGaps();
      await hooks.loadCatalog();
    } catch (err) {
      showToast(`网关直出异常：${err.message}`);
    }
  });

  el("btn-art-reimport")?.addEventListener("click", async () => {
    try {
      const res = await fetch("/api/v1/workbench/godot/reimport", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ project_id: getActiveProjectId() }),
      });
      const data = await res.json().catch(() => ({}));
      showToast(res.ok ? "已通知 Godot 重导素材" : `重导失败：${formatErr(data, res.status)}`);
    } catch (err) {
      showToast(`重导异常：${err.message}`);
    }
  });
}
