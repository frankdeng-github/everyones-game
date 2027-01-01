import { el, state, hooks, setActiveSector } from "./js/state.js";
import { initCatalog, loadCatalog } from "./js/catalog.js";
import { initSprite } from "./js/sprite.js";
import { initEntity3D, setEntity3DVisible } from "./js/entity3d.js";
import { initMap, renderMapPreset, refreshMapPreview } from "./js/map.js";
import { initStructure, renderStructureEditor, refreshLobby } from "./js/structure.js";
import { initAI, loadRuntimes, loadSessions } from "./js/ai.js";
import { initArt, loadArtGaps } from "./js/art.js";
import { initAudio, loadAudioCatalog } from "./js/audio.js";
import { initCards, loadWorkspaceCards, openWorkspaceCard } from "./js/cards.js";
import { initActivity, loadFileActivity } from "./js/activity.js";
import { initVisuals, loadVisualProfile } from "./js/visuals.js";

function initTabs() {
  const tablist = document.querySelector(".studio-pane > .tablist");
  const tabs = Array.from(document.querySelectorAll('.studio-pane > .tablist > [role="tab"]'));
  const panels = Array.from(document.querySelectorAll('.studio-pane > [role="tabpanel"]'));
  const activateTab = (tab) => {
    tabs.forEach((t) => {
      const selected = t === tab;
      t.setAttribute("aria-selected", String(selected));
      t.tabIndex = selected ? 0 : -1;
    });
    tab.scrollIntoView({ block: "nearest", inline: "nearest" });
    panels.forEach((p) => {
      p.hidden = p.getAttribute("aria-labelledby") !== tab.id;
    });
    if (tab.id === "tab-content") setActiveSector("blocks");
    if (tab.id === "tab-entities") setActiveSector("entities");
    if (tab.id === "tab-maps") {
      setActiveSector("maps");
      renderMapPreset();
      renderStructureEditor();
    }
    if (tab.id === "tab-visuals") {
      setActiveSector("visuals");
      loadVisualProfile();
    }
    if (tab.id === "tab-art") {
      setActiveSector("art");
      loadArtGaps();
    }
    if (tab.id === "tab-audio") {
      setActiveSector("audio");
      loadAudioCatalog();
    }
    if (tab.id === "tab-cards") {
      setActiveSector("cards");
      loadWorkspaceCards(state.activeProjectId);
    }
    if (tab.id === "tab-engine") setActiveSector("review");
    setEntity3DVisible(tab.id === "tab-entities");
  };
  tabs.forEach((tab, idx) => {
    tab.tabIndex = idx === 0 ? 0 : -1;
    tab.addEventListener("click", () => activateTab(tab));
  });
  tablist?.addEventListener("keydown", (e) => {
    const curIdx = tabs.indexOf(document.activeElement);
    if (curIdx < 0) return;
    let nextIdx = -1;
    if (e.key === "ArrowRight") nextIdx = (curIdx + 1) % tabs.length;
    else if (e.key === "ArrowLeft") nextIdx = (curIdx - 1 + tabs.length) % tabs.length;
    else if (e.key === "Home") nextIdx = 0;
    else if (e.key === "End") nextIdx = tabs.length - 1;
    if (nextIdx >= 0) {
      e.preventDefault();
      tabs[nextIdx].focus();
      activateTab(tabs[nextIdx]);
    }
  });

  document.querySelectorAll(".subtab").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".subtab").forEach((b) => b.classList.toggle("active", b === btn));
      const target = btn.getAttribute("data-subtab");
      ["map-sub-params", "map-sub-canvas", "map-sub-structure"].forEach((id) => {
        el(id).hidden = id !== target;
      });
      if (target === "map-sub-canvas") {
        setActiveSector("maps");
        refreshMapPreview();
      }
      if (target === "map-sub-structure") {
        setActiveSector("structures");
        renderStructureEditor();
      }
    });
  });
}

function initDialogLightDismiss() {
  if ("closedBy" in HTMLDialogElement.prototype) return;
  const isOutsideDialog = (e, dlg) => {
    const r = dlg.getBoundingClientRect();
    return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
  };
  document.querySelectorAll('dialog[closedby="any"]').forEach((dlg) => {
    let pressedOutside = false;
    dlg.addEventListener("pointerdown", (e) => {
      pressedOutside = isOutsideDialog(e, dlg);
    });
    dlg.addEventListener("pointerup", (e) => {
      if (pressedOutside && isOutsideDialog(e, dlg)) dlg.close();
    });
  });
}

async function loadHealthz() {
  try {
    const res = await fetch("/healthz");
    if (res.ok) {
      const data = await res.json();
      state.repoModeEnabled = Boolean(data?.repo_mode_enabled);
    }
  } catch {
    state.repoModeEnabled = false;
  }
  const banner = el("repo-readonly-banner");
  if (banner) banner.hidden = state.repoModeEnabled;
  if (!state.repoModeEnabled && state.activeProjectId === "__repo__") {
    state.activeProjectId = "sample_project";
  }
}

async function loadProjects() {
  const sel = el("select-active-project");
  if (!sel) return;
  try {
    const res = await fetch("/api/v1/projects");
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    const list = Array.isArray(data?.projects) ? data.projects : [];
    state.projects = list;
    const seen = new Set();
    const opts = [];
    for (const p of list) {
      const id = String(p?.id || p || "").trim();
      if (!id || seen.has(id)) continue;
      seen.add(id);
      const suffix = p?.in_repo ? `${id} · 仓库模板` : id;
      const label = p?.name ? `${p.name} (${suffix})` : suffix;
      opts.push({ id, label });
    }
    if (state.repoModeEnabled && !seen.has("__repo__")) {
      opts.push({ id: "__repo__", label: "__repo__ (全局仓库)" });
    }
    sel.textContent = "";
    for (const o of opts) {
      const opt = document.createElement("option");
      opt.value = o.id;
      opt.textContent = o.label;
      sel.appendChild(opt);
    }
    if (!state.repoModeEnabled && state.activeProjectId === "__repo__") {
      state.activeProjectId = "";
    }
    if (!state.activeProjectId || !opts.some((o) => o.id === state.activeProjectId)) {
      state.activeProjectId = opts[0]?.id || "";
    }
  } catch {
    if (!state.repoModeEnabled) {
      const repoOpt = sel.querySelector('option[value="__repo__"]');
      if (repoOpt) repoOpt.remove();
    }
  }
  if (!state.repoModeEnabled && state.activeProjectId === "__repo__") {
    state.activeProjectId = "";
  }
  sel.value = state.activeProjectId || "";
  state.audioCatalog.loaded = false;
  hooks.onActiveProjectChanged?.();
  await loadCatalog();
  await hooks.refresh3DStatus?.();
  hooks.renderSelectedEntity3D?.();
  sel.addEventListener("change", async () => {
    state.activeProjectId = sel.value || "";
    state.audioCatalog.loaded = false;
    hooks.onActiveProjectChanged?.();
    await loadCatalog();
    await hooks.refresh3DStatus?.();
    await hooks.renderSelectedEntity3D?.();
    if (el("tab-art")?.getAttribute("aria-selected") === "true") {
      await loadArtGaps();
    }
    if (el("tab-audio")?.getAttribute("aria-selected") === "true") {
      await loadAudioCatalog();
    }
    if (el("tab-visuals")?.getAttribute("aria-selected") === "true") {
      await loadVisualProfile(true);
    }
    await loadWorkspaceCards(state.activeProjectId);
    await loadFileActivity(state.activeProjectId, state.sessionId);
    await hooks.refreshProjectSessions();
  });
}

async function applyDeepLink() {
  const params = new URLSearchParams(window.location.search);
  const project = params.get("project");
  if (project) {
    state.activeProjectId = project;
    const sel = el("select-active-project");
    if (sel) {
      if (!Array.from(sel.options).some((o) => o.value === project)) {
        const opt = document.createElement("option");
        opt.value = project;
        opt.textContent = project;
        sel.appendChild(opt);
      }
      sel.value = project;
    }
  }
  const tab = params.get("tab");
  if (tab === "cards") {
    el("tab-cards")?.click();
  } else if (tab === "audio") {
    el("tab-audio")?.click();
  } else if (tab === "visuals") {
    el("tab-visuals")?.click();
  }
  const cardParam = params.get("card");
  if (cardParam) {
    const slash = cardParam.lastIndexOf("/");
    if (slash > 0) {
      const stepPath = cardParam.slice(0, slash);
      const cardId = cardParam.slice(slash + 1);
      await loadWorkspaceCards(state.activeProjectId);
      await openWorkspaceCard(stepPath, cardId);
    }
  }
}

initTabs();
initDialogLightDismiss();
initCatalog();
initSprite();
initEntity3D();
initMap();
initStructure();
initAI();
initArt();
initAudio();
initCards();
initActivity();
initVisuals();

Promise.all([
  loadHealthz().then(() => loadProjects()).then(() => applyDeepLink()),
  loadRuntimes(),
]).then(() => {
  loadSessions(true);
  if (state.activeProjectId) {
    loadFileActivity(state.activeProjectId, state.sessionId);
  }
});
loadCatalog();
refreshLobby();
