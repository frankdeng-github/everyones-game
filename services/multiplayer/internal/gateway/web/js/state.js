export const state = {
  catalog: {
    blocks: [],
    items: [],
    recipes: [],
    entities: [],
    biomes: [],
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
  setEntity3DVisible: () => {},
  loadArtGaps: async () => {},
  renderEngineCards: () => {},
};

export const el = (id) => document.getElementById(id);

export function showToast(msg) {
  const toast = el("toast");
  toast.textContent = msg;
  toast.hidden = false;
  const delay = msg.length > 60 ? 7000 : 3500;
  setTimeout(() => {
    if (toast.textContent === msg) toast.hidden = true;
  }, delay);
}

export function sendPromptToAI(prompt) {
  el("chat-input").value = prompt;
  el("chat-form").requestSubmit();
}

export function injectAIPrompt(prompt) {
  const input = el("chat-input");
  if (!input) return;
  input.value = prompt;
  input.focus();
  showToast("已填入 AI 提示词，按 Enter 发送或继续编辑");
}
