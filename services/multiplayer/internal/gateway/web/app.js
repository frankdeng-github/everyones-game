import { el } from "./js/state.js";
import { initCatalog, loadCatalog } from "./js/catalog.js";
import { initSprite } from "./js/sprite.js";
import { initEntity3D, setEntity3DVisible } from "./js/entity3d.js";
import { initMap, renderMapPreset, refreshMapPreview } from "./js/map.js";
import { initStructure, renderStructureEditor, refreshLobby } from "./js/structure.js";
import { initAI, loadRuntimes, loadSessions } from "./js/ai.js";
import { initArt, loadArtGaps } from "./js/art.js";

function initTabs() {
  const tabs = Array.from(document.querySelectorAll('.studio-pane > .tablist > [role="tab"]'));
  const panels = Array.from(document.querySelectorAll('.studio-pane > [role="tabpanel"]'));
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
      setEntity3DVisible(tab.id === "tab-entities");
    });
  });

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

initTabs();
initDialogLightDismiss();
initCatalog();
initSprite();
initEntity3D();
initMap();
initStructure();
initAI();
initArt();

loadRuntimes().then(() => loadSessions(true));
loadCatalog();
refreshLobby();
