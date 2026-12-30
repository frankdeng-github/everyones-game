export const state = {
  catalog: {
    blocks: [],
    items: [],
    recipes: [],
    entities: [],
    biomes: [],
    sound_groups: [],
    maps: [],
    structures: [],
    sprites: [],
    models: [],
    concepts: [],
    blender_ready: false,
    active_map: "sunlit_grove",
    gdext_ready: false,
    godot_ready: false,
    preview_ready: false,
  },
  runtimes: [],
  sessions: [],
  sessionId: "",
  sessionToken: "",
  playerName: "",
  editingBlockIndex: -1,
  editingItemIndex: -1,
  editingEntityIndex: -1,
  selectedEntityKey: "player",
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
  projects: [],
  activeProjectId: "",
  repoModeEnabled: false,
  activeSector: "blocks",
  activeTargetId: "",
  lastSnapshotId: "",
  userTurnCount: 0,
  handoffAfterTurns: 25,
  handoffDismissed: false,
  handoffSnoozedUntilTurn: 0,
  workspaceCards: {
    workspace: null,
    cards: [],
    activeStepPath: "",
    activeCardId: "",
    activeETag: "",
    activeDoc: null,
    editMode: false,
    draftDoc: null,
    viewOverride: "",
    deliveryResult: null,
    gaps: null,
    checklistFilter: "all",
  },
  fileActivity: {
    mode: "",
    branch: "",
    snapshotId: "",
    files: [],
    followAgent: true,
    liveOps: [],
  },
  audioCatalog: {
    loaded: false,
    projectId: "",
    items: [],
    soundGroups: [],
  },
};

/**
 * Callback hooks registered by feature modules to avoid circular imports.
 */
export const hooks = {
  loadCatalog: async () => {},
  renderMapSelectors: () => {},
  renderBlocks: () => {},
  renderMapPreset: () => {},
  refreshMapPreview: async () => {},
  renderStructureEditor: () => {},
  openSpriteDialog: () => {},
  renderEntities: () => {},
  selectEntity3D: () => {},
  renderSelectedEntity3D: async () => {},
  refresh3DStatus: async () => {},
  setEntity3DVisible: () => {},
  loadArtGaps: async () => {},
  loadAudioCatalog: async () => {},
  ensureAudioCatalogLoaded: async () => {},
  playAudioCuePreview: async () => {},
  focusAudioCueInWorkshop: async () => {},
  renderEngineCards: () => {},
  loadWorkspaceCards: async () => {},
  openWorkspaceCard: async () => {},
  loadFileActivity: async () => {},
  recordLiveFileOps: () => {},
  refreshProjectSessions: async () => {},
  onActiveProjectChanged: async () => {},
};

export const el = (id) => document.getElementById(id);

export function getActiveProjectId() {
  return state.activeProjectId || state.projects?.[0]?.id || "";
}

export function withProjectQuery(path, extraParams = {}) {
  const q = new URLSearchParams();
  const pid = getActiveProjectId();
  if (pid && pid !== "__repo__") q.set("project_id", pid);
  Object.entries(extraParams || {}).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== "") q.set(k, String(v));
  });
  const qs = q.toString();
  return qs ? `${path}${path.includes("?") ? "&" : "?"}${qs}` : path;
}

export function formatApiError(data, fallback = "") {
  if (!data) return String(fallback || "");
  if (typeof data === "string") return data;
  if (typeof data.error === "string" && data.error) return data.error;
  if (data.error && typeof data.error === "object") {
    if (data.error.message) return String(data.error.message);
    if (data.error.code) return String(data.error.code);
  }
  if (typeof data.message === "string" && data.message) return data.message;
  return String(fallback || "");
}

export function showToast(msg) {
  const toast = el("toast");
  toast.textContent = msg;
  toast.hidden = false;
  const delay = msg.length > 60 ? 7000 : 3500;
  setTimeout(() => {
    if (toast.textContent === msg) toast.hidden = true;
  }, delay);
}

function ensureEditablePermission() {
  const permSel = el("select-permission");
  if (permSel && permSel.value === "read-only") {
    permSel.value = "workspace-write";
    permSel.dispatchEvent(new Event("change"));
    return true;
  }
  return false;
}

export function setActiveSector(sector, targetId = "") {
  if (sector) state.activeSector = String(sector);
  state.activeTargetId = targetId ? String(targetId) : "";
}

export function sendPromptToAI(prompt, sector, targetId) {
  if (sector) setActiveSector(sector, targetId);
  const switched = ensureEditablePermission();
  const input = el("chat-input");
  delete input.dataset.prefixTemplate;
  input.value = prompt;
  if (switched) showToast("已自动切换为「工作区编辑」");
  el("chat-form").requestSubmit();
}

export function injectAIPrompt(prompt, sector, targetId) {
  if (sector) setActiveSector(sector, targetId);
  const input = el("chat-input");
  if (!input) return;
  const switched = ensureEditablePermission();
  const isPrefix = /[:：]\s*$/.test(prompt);
  input.value = prompt;
  if (isPrefix) {
    input.dataset.prefixTemplate = prompt.trim();
  } else {
    delete input.dataset.prefixTemplate;
  }
  input.focus();
  input.setSelectionRange(prompt.length, prompt.length);
  if (isPrefix) {
    showToast(
      switched
        ? "已自动切换为「工作区编辑」并填入提示词前缀，请在冒号后补充具体修改要求再发送"
        : "已填入提示词前缀，请在冒号后补充具体修改要求再发送"
    );
  } else {
    showToast(
      switched
        ? "已自动切换为「工作区编辑」并填入 AI 提示词，可直接按 Enter 发送或继续编辑"
        : "已填入 AI 提示词，可直接按 Enter 发送或继续编辑"
    );
  }
}
