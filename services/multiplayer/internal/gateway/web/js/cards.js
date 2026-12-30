import { state, hooks, el, showToast, injectAIPrompt } from "./state.js";
import { renderSafeMarkdown } from "./ai.js";

const TEMPLATES = ["gallery", "research", "comparison", "audio", "checklist"];
const STATUSES = ["candidate", "review", "accepted", "rejected", "integrated"];
const CONTEXT_FILES = ["brief.md", "goals.md", "style.md", "preferences.md"];
const VERDICTS = ["pass", "missing", "broken", "not_assessed"];
const BRIEF_STARTER_TEMPLATE = `# 游戏 Brief

## 核心玩法 (Core Loop)
- 玩家目标：
- 核心操作：

## 保留 (Keep)
- 

## 避免 (Avoid)
- 

## 切片特性 (F1..Fn)
- F1: 
- F2: 
`;

let initialized = false;
let dragSourceIndex = -1;

function activeProjectId() {
  return state.activeProjectId || "sample_project";
}

function cardsState() {
  return state.workspaceCards;
}

function currentDoc() {
  const ws = cardsState();
  return ws.editMode ? ws.draftDoc : ws.activeDoc;
}

function clearEl(node) {
  if (!node) return;
  while (node.firstChild) {
    node.removeChild(node.firstChild);
  }
}

function makeEl(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

function makeBtn(label, className, onClick) {
  const btn = makeEl("button", className, label);
  btn.type = "button";
  if (onClick) btn.addEventListener("click", onClick);
  return btn;
}

function cloneDoc(doc) {
  return doc ? JSON.parse(JSON.stringify(doc)) : null;
}

function mediaUrl(projectId, stepPath, relPath) {
  if (!relPath) return "";
  if (/^(https?:|data:|blob:|\/api\/)/.test(relPath)) return relPath;
  const clean = String(relPath).replace(/^\/+/, "");
  return `/api/v1/projects/${encodeURIComponent(projectId)}/workspace/cards/${encodeURIComponent(stepPath)}/media/${clean}`;
}

async function apiFetchJson(url, opts = {}) {
  const resp = await fetch(url, opts);
  const etag = resp.headers.get("ETag") || "";
  let data = null;
  const ct = resp.headers.get("Content-Type") || "";
  if (ct.includes("application/json")) {
    data = await resp.json().catch(() => null);
  } else {
    const txt = await resp.text().catch(() => "");
    try {
      data = txt ? JSON.parse(txt) : null;
    } catch {
      data = { message: txt };
    }
  }
  return { ok: resp.ok, status: resp.status, etag, data };
}

function ensureDialog(id, className) {
  let dlg = el(id);
  if (!dlg) {
    dlg = document.createElement("dialog");
    dlg.id = id;
    if (className) dlg.className = className;
    document.body.appendChild(dlg);
  }
  return dlg;
}

async function loadWorkspaceGaps(pid) {
  const ws = cardsState();
  if (!pid || pid === "__repo__") {
    ws.gaps = null;
    return;
  }
  try {
    const res = await apiFetchJson(`/api/v1/projects/${encodeURIComponent(pid)}/workspace/gaps`);
    ws.gaps = res.ok ? res.data : null;
  } catch {
    ws.gaps = null;
  }
}

export async function loadWorkspaceCards(projectId = activeProjectId()) {
  const ws = cardsState();
  const pid = projectId || activeProjectId();
  if (pid === "__repo__") {
    ws.workspace = null;
    ws.cards = [];
    ws.activeStepPath = "";
    ws.activeCardId = "";
    ws.activeETag = "";
    ws.activeDoc = null;
    ws.draftDoc = null;
    ws.editMode = false;
    ws.deliveryResult = null;
    ws.gaps = null;
    renderCardsBoard();
    return;
  }
  const [res] = await Promise.all([
    apiFetchJson(`/api/v1/projects/${encodeURIComponent(pid)}/workspace/cards`),
    loadWorkspaceGaps(pid),
  ]);
  if (!res.ok) {
    showToast((res.data && (res.data.error || res.data.message)) || `加载评审卡失败 (${res.status})`);
    renderCardsBoard();
    return;
  }
  ws.workspace = res.data?.workspace || null;
  ws.cards = Array.isArray(res.data?.cards) ? res.data.cards : [];
  if (ws.activeStepPath && ws.activeCardId) {
    const stillExists = ws.cards.some(
      (c) => c.step_path === ws.activeStepPath && c.card_id === ws.activeCardId
    );
    if (stillExists) {
      await openWorkspaceCard(ws.activeStepPath, ws.activeCardId);
      return;
    }
  }
  if (ws.cards.length > 0) {
    await openWorkspaceCard(ws.cards[0].step_path, ws.cards[0].card_id);
  } else {
    ws.activeStepPath = "";
    ws.activeCardId = "";
    ws.activeETag = "";
    ws.activeDoc = null;
    ws.draftDoc = null;
    ws.editMode = false;
    ws.deliveryResult = null;
    renderCardsBoard();
  }
}

export async function openWorkspaceCard(stepPath, cardId) {
  const ws = cardsState();
  const pid = activeProjectId();
  const url = `/api/v1/projects/${encodeURIComponent(pid)}/workspace/cards/${encodeURIComponent(stepPath)}/${encodeURIComponent(cardId)}`;
  const res = await apiFetchJson(url);
  if (!res.ok) {
    showToast((res.data && (res.data.error || res.data.message)) || `打开评审卡失败 (${res.status})`);
    return;
  }
  ws.activeStepPath = stepPath;
  ws.activeCardId = cardId;
  ws.activeETag = res.etag || res.data?.etag || "";
  ws.activeDoc = res.data?.card || res.data || null;
  ws.editMode = false;
  ws.draftDoc = null;
  ws.viewOverride = "";
  ws.deliveryResult = null;
  renderCardsBoard();
}

function enterEditMode() {
  const ws = cardsState();
  if (!ws.activeDoc) return;
  ws.draftDoc = cloneDoc(ws.activeDoc);
  if (!Array.isArray(ws.draftDoc.items)) ws.draftDoc.items = [];
  ws.editMode = true;
  renderCardsBoard();
}

function exitEditModePreview() {
  const ws = cardsState();
  ws.editMode = false;
  renderCardsBoard();
}

async function saveCardDoc(docToSave, exitEditOnSuccess = true) {
  const ws = cardsState();
  const pid = activeProjectId();
  if (!ws.activeStepPath || !ws.activeCardId || !docToSave) return false;

  const cleanDoc = cloneDoc(docToSave);
  cleanDoc.items = (cleanDoc.items || []).filter((it) => !it._deleted);
  cleanDoc.items.forEach((it) => {
    delete it._deleted;
  });

  const url = `/api/v1/projects/${encodeURIComponent(pid)}/workspace/cards/${encodeURIComponent(ws.activeStepPath)}/${encodeURIComponent(ws.activeCardId)}`;
  const headers = { "Content-Type": "application/json" };
  if (ws.activeETag) headers["If-Match"] = ws.activeETag;

  const res = await apiFetchJson(url, {
    method: "PUT",
    headers,
    body: JSON.stringify({
      expected_etag: ws.activeETag || undefined,
      card: cleanDoc,
    }),
  });

  if (res.status === 409) {
    openConflictDialog(res.data, cleanDoc);
    return false;
  }
  if (!res.ok) {
    showToast((res.data && (res.data.error || res.data.message)) || `保存失败 (${res.status})`);
    return false;
  }

  ws.activeETag = res.etag || res.data?.etag || ws.activeETag;
  ws.activeDoc = res.data?.card || cleanDoc;
  if (exitEditOnSuccess) {
    ws.editMode = false;
    ws.draftDoc = null;
  } else if (ws.editMode) {
    ws.draftDoc = cloneDoc(ws.activeDoc);
  }
  showToast("评审卡已保存");
  await refreshCardListQuiet();
  renderCardsBoard();
  return true;
}

async function refreshCardListQuiet() {
  const ws = cardsState();
  const pid = activeProjectId();
  const res = await apiFetchJson(`/api/v1/projects/${encodeURIComponent(pid)}/workspace/cards`);
  if (res.ok && Array.isArray(res.data?.cards)) {
    ws.cards = res.data.cards;
  }
}

async function updateItemStatus(itemIndex, newStatus) {
  const ws = cardsState();
  const base = ws.editMode ? ws.draftDoc : ws.activeDoc;
  if (!base || !Array.isArray(base.items) || !base.items[itemIndex]) return;
  const nextDoc = cloneDoc(base);
  nextDoc.items[itemIndex].status = newStatus;
  if (ws.editMode) {
    ws.draftDoc = nextDoc;
    renderCardsBoard();
  } else {
    await saveCardDoc(nextDoc, false);
  }
}

async function uploadMediaFile(file, targetItemIndex, fieldName) {
  const ws = cardsState();
  const pid = activeProjectId();
  if (!ws.activeStepPath || !file) return;

  const form = new FormData();
  form.append("file", file, file.name);
  const url = `/api/v1/projects/${encodeURIComponent(pid)}/workspace/cards/${encodeURIComponent(ws.activeStepPath)}/media`;
  const res = await apiFetchJson(url, {
    method: "POST",
    body: form,
  });
  if (!res.ok) {
    showToast((res.data && (res.data.error || res.data.message)) || `上传媒体失败 (${res.status})`);
    return;
  }
  const relPath = res.data?.path || res.data?.media_path || res.data?.filename || file.name;
  if (ws.draftDoc && Array.isArray(ws.draftDoc.items) && ws.draftDoc.items[targetItemIndex]) {
    ws.draftDoc.items[targetItemIndex][fieldName] = relPath;
    showToast(`已上传: ${relPath}`);
    renderCardsBoard();
  }
}

function openLightbox(srcUrl, titleText) {
  const dlg = ensureDialog("card-lightbox-dialog", "card-modal card-lightbox");
  clearEl(dlg);

  const header = makeEl("div", "card-modal-header");
  header.appendChild(makeEl("h3", "", titleText || "图片预览"));
  header.appendChild(makeBtn("关闭", "btn-secondary", () => dlg.close()));
  dlg.appendChild(header);

  const body = makeEl("div", "card-lightbox-body");
  const img = makeEl("img", "card-lightbox-img");
  img.src = srcUrl;
  img.alt = titleText || "preview";
  body.appendChild(img);
  dlg.appendChild(body);

  const footer = makeEl("div", "card-modal-footer");
  const dl = makeEl("a", "btn-primary card-download-link", "下载原图");
  dl.href = srcUrl;
  dl.download = (titleText || "asset").replace(/[^\w.-]+/g, "_");
  footer.appendChild(dl);
  footer.appendChild(makeBtn("关闭", "btn-secondary", () => dlg.close()));
  dlg.appendChild(footer);

  dlg.showModal();
}

function openConflictDialog(conflictData, draftDoc) {
  const dlg = ensureDialog("card-conflict-dialog", "card-modal");
  clearEl(dlg);

  const diskDoc = conflictData?.disk_doc || conflictData?.card || null;
  const diskEtag = conflictData?.disk_etag || conflictData?.etag || "";

  const header = makeEl("div", "card-modal-header");
  header.appendChild(makeEl("h3", "", "保存冲突 (409 Conflict)"));
  header.appendChild(makeBtn("关闭", "btn-secondary", () => dlg.close()));
  dlg.appendChild(header);

  const body = makeEl("div", "card-modal-body");
  body.appendChild(
    makeEl(
      "p",
      "card-conflict-warn",
      "磁盘上的评审卡已被其他操作更新。为避免静默覆盖他人修改，请选择下载本地草稿或放弃草稿加载磁盘最新版本。"
    )
  );

  const summary = makeEl("div", "card-conflict-summary");
  summary.appendChild(makeEl("div", "", `磁盘 ETag: ${diskEtag || "未知"}`));
  if (diskDoc) {
    summary.appendChild(makeEl("div", "", `磁盘标题: ${diskDoc.title || "-"}`));
    summary.appendChild(makeEl("div", "", `磁盘条目数: ${Array.isArray(diskDoc.items) ? diskDoc.items.length : 0}`));
  }
  body.appendChild(summary);
  dlg.appendChild(body);

  const footer = makeEl("div", "card-modal-footer");
  footer.appendChild(
    makeBtn("下载草稿 JSON", "btn-secondary", () => {
      const blob = new Blob([JSON.stringify(draftDoc, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${cardsState().activeCardId || "card"}-draft.json`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    })
  );
  footer.appendChild(
    makeBtn("放弃草稿并加载磁盘最新", "btn-primary", async () => {
      dlg.close();
      await openWorkspaceCard(cardsState().activeStepPath, cardsState().activeCardId);
    })
  );
  dlg.appendChild(footer);

  dlg.showModal();
}

function openNewCardDialog() {
  const dlg = ensureDialog("card-new-dialog", "card-modal");
  clearEl(dlg);

  const header = makeEl("div", "card-modal-header");
  header.appendChild(makeEl("h3", "", "新建评审卡"));
  header.appendChild(makeBtn("关闭", "btn-secondary", () => dlg.close()));
  dlg.appendChild(header);

  const form = makeEl("form", "card-modal-form");
  const stepInput = makeEl("input", "card-input");
  stepInput.placeholder = "step_path (如 step_01_blocks)";
  stepInput.required = true;
  stepInput.value = cardsState().activeStepPath || "step_01_blocks";

  const idInput = makeEl("input", "card-input");
  idInput.placeholder = "card_id (如 block_review)";
  idInput.required = true;

  const titleInput = makeEl("input", "card-input");
  titleInput.placeholder = "标题";
  titleInput.required = true;

  const tplSelect = makeEl("select", "card-input");
  TEMPLATES.forEach((t) => {
    const opt = makeEl("option", "", t);
    opt.value = t;
    tplSelect.appendChild(opt);
  });

  const summaryInput = makeEl("textarea", "card-textarea");
  summaryInput.placeholder = "评审卡说明（可选）";
  summaryInput.rows = 3;

  [
    ["步骤目录 (step_path)", stepInput],
    ["卡片 ID (card_id)", idInput],
    ["标题", titleInput],
    ["模板", tplSelect],
    ["说明", summaryInput],
  ].forEach(([label, input]) => {
    const row = makeEl("label", "card-field");
    row.appendChild(makeEl("span", "card-field-label", label));
    row.appendChild(input);
    form.appendChild(row);
  });

  const footer = makeEl("div", "card-modal-footer");
  footer.appendChild(makeBtn("取消", "btn-secondary", () => dlg.close()));
  const submit = makeEl("button", "btn-primary", "创建");
  submit.type = "submit";
  footer.appendChild(submit);
  form.appendChild(footer);

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const pid = activeProjectId();
    const res = await apiFetchJson(`/api/v1/projects/${encodeURIComponent(pid)}/workspace/cards`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        step_path: stepInput.value.trim(),
        card_id: idInput.value.trim(),
        title: titleInput.value.trim(),
        template: tplSelect.value,
        summary: summaryInput.value.trim(),
        items: [],
      }),
    });
    if (!res.ok) {
      showToast((res.data && (res.data.error || res.data.message)) || `创建失败 (${res.status})`);
      return;
    }
    dlg.close();
    showToast("评审卡已创建");
    await loadWorkspaceCards(pid);
    await openWorkspaceCard(stepInput.value.trim(), idInput.value.trim());
  });

  dlg.appendChild(form);
  dlg.showModal();
}

async function openContextDialog() {
  const dlg = ensureDialog("context-dialog", "card-modal card-context-modal");
  clearEl(dlg);

  const header = makeEl("div", "card-modal-header");
  header.appendChild(makeEl("h3", "", "项目上下文"));
  header.appendChild(makeBtn("关闭", "btn-secondary", () => dlg.close()));
  dlg.appendChild(header);

  const tabs = makeEl("div", "card-context-tabs");
  const editor = makeEl("textarea", "card-textarea card-context-editor");
  editor.rows = 14;
  let activeFile = CONTEXT_FILES[0];

  const insertBriefBtn = makeBtn("插入 Brief 模板", "btn-secondary card-brief-template-btn", () => {
    editor.value = BRIEF_STARTER_TEMPLATE;
    updateBriefBtn();
    editor.focus();
  });
  insertBriefBtn.style.display = "none";

  const updateBriefBtn = () => {
    const show = activeFile === "brief.md" && editor.value.trim() === "";
    insertBriefBtn.style.display = show ? "inline-flex" : "none";
  };

  editor.addEventListener("input", updateBriefBtn);

  const loadCtxFile = async (name) => {
    activeFile = name;
    Array.from(tabs.children).forEach((btn) => {
      btn.classList.toggle("active", btn.textContent === name);
    });
    const pid = activeProjectId();
    const res = await apiFetchJson(`/api/v1/projects/${encodeURIComponent(pid)}/workspace/context/${encodeURIComponent(name)}`);
    if (res.ok) {
      editor.value = res.data?.content ?? res.data?.text ?? "";
    } else {
      editor.value = "";
    }
    updateBriefBtn();
  };

  CONTEXT_FILES.forEach((name) => {
    const btn = makeBtn(name, "card-pill", () => loadCtxFile(name));
    tabs.appendChild(btn);
  });

  dlg.appendChild(tabs);
  const body = makeEl("div", "card-modal-body");
  body.appendChild(insertBriefBtn);
  body.appendChild(editor);
  dlg.appendChild(body);

  const footer = makeEl("div", "card-modal-footer");
  footer.appendChild(makeBtn("关闭", "btn-secondary", () => dlg.close()));
  footer.appendChild(
    makeBtn("保存上下文", "btn-primary", async () => {
      const pid = activeProjectId();
      const res = await apiFetchJson(
        `/api/v1/projects/${encodeURIComponent(pid)}/workspace/context/${encodeURIComponent(activeFile)}`,
        {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ content: editor.value }),
        }
      );
      if (!res.ok) {
        showToast((res.data && (res.data.error || res.data.message)) || `保存失败 (${res.status})`);
        return;
      }
      showToast(`已保存 ${activeFile}`);
    })
  );
  dlg.appendChild(footer);

  dlg.showModal();
  await loadCtxFile(activeFile);
}

async function runDeliveryAction(action) {
  const ws = cardsState();
  const pid = activeProjectId();
  if (!ws.activeStepPath) return;
  const url = `/api/v1/projects/${encodeURIComponent(pid)}/workspace/cards/${encodeURIComponent(ws.activeStepPath)}/delivery/${action}`;
  const res = await apiFetchJson(url, { method: "POST" });
  if (!res.ok) {
    showToast((res.data && (res.data.error || res.data.message)) || `交付检查失败 (${res.status})`);
    return;
  }
  ws.deliveryResult = res.data;
  showToast(action === "build" ? "已生成 SHA-256 交付清单" : "已完成交付校验");
  renderCardsBoard();
}

function renderSidebar(container) {
  const ws = cardsState();
  const sidebar = makeEl("aside", "cards-sidebar");

  const actions = makeEl("div", "cards-sidebar-actions");
  actions.appendChild(makeBtn("+ 新建评审卡", "btn-primary cards-btn-full", openNewCardDialog));
  actions.appendChild(makeBtn("项目上下文", "btn-secondary cards-btn-full", openContextDialog));
  sidebar.appendChild(actions);

  const groups = new Map();
  (ws.cards || []).forEach((c) => {
    const step = c.step_path || "default";
    if (!groups.has(step)) groups.set(step, []);
    groups.get(step).push(c);
  });

  if (groups.size === 0) {
    sidebar.appendChild(makeEl("div", "cards-empty-note", "暂无评审卡"));
  } else {
    groups.forEach((items, stepPath) => {
      const grp = makeEl("div", "cards-group");
      grp.appendChild(makeEl("div", "cards-group-title", stepPath));
      items.forEach((c) => {
        const isActive = c.step_path === ws.activeStepPath && c.card_id === ws.activeCardId;
        const row = makeBtn("", `cards-nav-item${isActive ? " active" : ""}`, () => {
          openWorkspaceCard(c.step_path, c.card_id);
        });
        const nameWrap = makeEl("span", "cards-nav-title", c.title || c.card_id);
        row.appendChild(nameWrap);

        const meta = makeEl("span", "cards-nav-meta");
        if (c.sample) {
          meta.appendChild(makeEl("span", "cards-badge-sample", "sample"));
        }
        const count = typeof c.item_count === "number" ? c.item_count : Array.isArray(c.items) ? c.items.length : 0;
        meta.appendChild(makeEl("span", "cards-badge-count", `${count}`));
        row.appendChild(meta);
        grp.appendChild(row);
      });
      sidebar.appendChild(grp);
    });
  }

  container.appendChild(sidebar);
}

function renderDeliveryPanel(parent) {
  const ws = cardsState();
  const panel = makeEl("section", "cards-delivery-panel");
  const head = makeEl("div", "cards-delivery-head");
  head.appendChild(makeEl("strong", "", "SHA-256 交付校验"));
  const btns = makeEl("div", "cards-delivery-btns");
  btns.appendChild(makeBtn("生成交付清单", "btn-secondary", () => runDeliveryAction("build")));
  btns.appendChild(makeBtn("校验交付", "btn-primary", () => runDeliveryAction("verify")));
  head.appendChild(btns);
  panel.appendChild(head);

  const d = ws.deliveryResult;
  const badges = makeEl("div", "cards-delivery-badges");
  const intact = d ? Boolean(d.files_intact ?? d.integrity ?? d.ok) : false;
  const visual = d ? Boolean(d.visual_accepted ?? d.visual_approved) : false;
  const engine = d ? Boolean(d.engine_integrated ?? d.engine_ready) : false;

  [
    ["文件完整", intact],
    ["视觉采纳", visual],
    ["引擎实装", engine],
  ].forEach(([label, ok]) => {
    const b = makeEl("span", `cards-delivery-badge ${d ? (ok ? "ok" : "pending") : "idle"}`, `${label}: ${d ? (ok ? "通过" : "未通过") : "未检查"}`);
    badges.appendChild(b);
  });
  panel.appendChild(badges);
  parent.appendChild(panel);
}

function renderComparisonMedia(item, pid, stepPath) {
  const wrap = makeEl("div", "cards-compare-wrap");
  const imgA = mediaUrl(pid, stepPath, item.image);
  const imgB = mediaUrl(pid, stepPath, item.compare_image || item.image);
  const labelA = item.compare_label_a || "方案 A";
  const labelB = item.compare_label_b || "方案 B";

  const sideBySide = makeEl("div", "cards-compare-side");
  [
    [labelA, imgA],
    [labelB, imgB],
  ].forEach(([lbl, src]) => {
    const col = makeEl("div", "cards-compare-col");
    col.appendChild(makeEl("div", "cards-compare-label", lbl));
    if (src) {
      const img = makeEl("img", "cards-item-img");
      img.src = src;
      img.alt = lbl;
      img.addEventListener("click", () => openLightbox(src, `${item.title || item.id || ""} - ${lbl}`));
      col.appendChild(img);
    }
    sideBySide.appendChild(col);
  });
  wrap.appendChild(sideBySide);

  if (imgA && imgB) {
    const curtainBox = makeEl("div", "cards-curtain-box");
    const stage = makeEl("div", "cards-curtain-stage");
    const baseImg = makeEl("img", "cards-curtain-img");
    baseImg.src = imgB;
    baseImg.alt = labelB;
    const topImg = makeEl("img", "cards-curtain-img cards-curtain-top");
    topImg.src = imgA;
    topImg.alt = labelA;
    topImg.style.clipPath = "inset(0 50% 0 0)";
    stage.appendChild(baseImg);
    stage.appendChild(topImg);
    curtainBox.appendChild(stage);

    const slider = makeEl("input", "cards-curtain-slider");
    slider.type = "range";
    slider.min = "0";
    slider.max = "100";
    slider.value = "50";
    slider.addEventListener("input", () => {
      const pct = 100 - Number(slider.value);
      topImg.style.clipPath = `inset(0 ${pct}% 0 0)`;
    });
    curtainBox.appendChild(slider);
    wrap.appendChild(curtainBox);
  }

  return wrap;
}

function renderItemCard(item, index, doc, viewMode) {
  const ws = cardsState();
  const pid = activeProjectId();
  const stepPath = ws.activeStepPath;
  const card = makeEl("article", `cards-item${item._deleted ? " deleted" : ""}`);

  if (ws.editMode) {
    card.draggable = true;
    card.addEventListener("dragstart", () => {
      dragSourceIndex = index;
    });
    card.addEventListener("dragover", (e) => e.preventDefault());
    card.addEventListener("drop", (e) => {
      e.preventDefault();
      if (dragSourceIndex < 0 || dragSourceIndex === index) return;
      const list = ws.draftDoc.items;
      const [moved] = list.splice(dragSourceIndex, 1);
      list.splice(index, 0, moved);
      dragSourceIndex = -1;
      renderCardsBoard();
    });
  }

  const top = makeEl("div", "cards-item-head");
  if (ws.editMode) {
    const titleInp = makeEl("input", "card-input cards-item-title-input");
    titleInp.value = item.title || "";
    titleInp.placeholder = "条目标题";
    titleInp.addEventListener("input", () => {
      ws.draftDoc.items[index].title = titleInp.value;
    });
    top.appendChild(titleInp);

    const editBtns = makeEl("div", "cards-item-edit-btns");
    editBtns.appendChild(
      makeBtn("↑", "btn-secondary", () => {
        if (index === 0) return;
        const list = ws.draftDoc.items;
        [list[index - 1], list[index]] = [list[index], list[index - 1]];
        renderCardsBoard();
      })
    );
    editBtns.appendChild(
      makeBtn("↓", "btn-secondary", () => {
        const list = ws.draftDoc.items;
        if (index >= list.length - 1) return;
        [list[index + 1], list[index]] = [list[index], list[index + 1]];
        renderCardsBoard();
      })
    );
    editBtns.appendChild(
      makeBtn(item._deleted ? "撤销移除" : "移除", "btn-secondary", () => {
        ws.draftDoc.items[index]._deleted = !ws.draftDoc.items[index]._deleted;
        renderCardsBoard();
      })
    );
    top.appendChild(editBtns);
  } else {
    top.appendChild(makeEl("h4", "cards-item-title", item.title || item.id || `条目 #${index + 1}`));
  }
  card.appendChild(top);

  const statusRow = makeEl("div", "cards-status-pills");
  const curStatus = item.status || "candidate";
  STATUSES.forEach((st) => {
    const pill = makeBtn(st, `cards-status-pill ${st}${curStatus === st ? " active" : ""}`, () => {
      updateItemStatus(index, st);
    });
    statusRow.appendChild(pill);
  });
  card.appendChild(statusRow);

  if (viewMode === "comparison") {
    card.appendChild(renderComparisonMedia(item, pid, stepPath));
  } else if (viewMode === "audio") {
    const audioSrc = mediaUrl(pid, stepPath, item.audio || item.media || item.image);
    if (audioSrc) {
      const audio = makeEl("audio", "cards-audio-player");
      audio.controls = true;
      audio.preload = "metadata";
      audio.src = audioSrc;
      card.appendChild(audio);
    }
  } else if (item.image) {
    const imgSrc = mediaUrl(pid, stepPath, item.image);
    const img = makeEl("img", "cards-item-img");
    img.src = imgSrc;
    img.alt = item.title || item.id || "item";
    img.addEventListener("click", () => openLightbox(imgSrc, item.title || item.id));
    card.appendChild(img);
  }

  if (ws.editMode) {
    const uploadRow = makeEl("div", "cards-upload-row");
    const fileInput = makeEl("input", "cards-file-input");
    fileInput.type = "file";
    fileInput.addEventListener("change", () => {
      if (fileInput.files && fileInput.files[0]) {
        uploadMediaFile(fileInput.files[0], index, viewMode === "audio" ? "audio" : "image");
      }
    });
    uploadRow.appendChild(fileInput);
    card.appendChild(uploadRow);

    const notesArea = makeEl("textarea", "card-textarea");
    notesArea.rows = 3;
    notesArea.placeholder = "Markdown 说明 / 评审备注";
    notesArea.value = item.notes || item.summary || "";
    notesArea.addEventListener("input", () => {
      ws.draftDoc.items[index].notes = notesArea.value;
    });
    card.appendChild(notesArea);
  const mdText = item.notes || item.summary || "";
  if (ws.editMode) {
    // notesArea already handled above
  } else if (mdText) {
    const mdBox = makeEl("div", "cards-item-md");
    renderSafeMarkdown(mdBox, mdText);
    card.appendChild(mdBox);
  }

  if (viewMode === "checklist") {
    const clBox = makeEl("div", "checklist-item-fields");
    const curVerdict = VERDICTS.includes(item.verdict) ? item.verdict : "not_assessed";

    if (ws.editMode) {
      const briefRow = makeEl("div", "checklist-edit-row");
      briefRow.appendChild(makeEl("label", "checklist-field-label", "Brief 条目 ID"));
      const briefInp = makeEl("input", "card-input checklist-brief-input");
      briefInp.placeholder = "例如 F1";
      briefInp.value = item.brief_item_id || "";
      briefInp.addEventListener("input", () => {
        ws.draftDoc.items[index].brief_item_id = briefInp.value;
      });
      briefRow.appendChild(briefInp);
      clBox.appendChild(briefRow);
    } else if (item.brief_item_id) {
      clBox.appendChild(makeEl("span", "checklist-brief-badge", `Brief: ${item.brief_item_id}`));
    }

    const verdictRow = makeEl("div", "checklist-verdict-row");
    VERDICTS.forEach((v) => {
      const pill = makeBtn(v, `checklist-verdict-pill verdict-${v}${curVerdict === v ? " active" : ""}`, async () => {
        if (ws.editMode) {
          ws.draftDoc.items[index].verdict = v;
          renderCardsBoard();
        } else {
          const nextDoc = cloneDoc(ws.activeDoc);
          if (nextDoc && Array.isArray(nextDoc.items) && nextDoc.items[index]) {
            nextDoc.items[index].verdict = v;
            await saveCardDoc(nextDoc, false);
          }
        }
      });
      verdictRow.appendChild(pill);
    });
    clBox.appendChild(verdictRow);

    if (ws.editMode) {
      const evInp = makeEl("textarea", "card-textarea checklist-evidence-input");
      evInp.rows = 2;
      evInp.placeholder = "验证证据 / 观察记录 (evidence)";
      evInp.value = item.evidence || "";
      evInp.addEventListener("input", () => {
        ws.draftDoc.items[index].evidence = evInp.value;
      });
      clBox.appendChild(evInp);
    } else if (item.evidence) {
      const evBox = makeEl("div", "checklist-evidence-box");
      evBox.appendChild(makeEl("span", "checklist-field-label", "证据: "));
      evBox.appendChild(makeEl("span", "checklist-evidence-text", item.evidence));
      clBox.appendChild(evBox);
    }

    card.appendChild(clBox);
  }

  const footer = makeEl("div", "cards-item-footer");
  if (viewMode === "checklist" && (item.verdict === "missing" || item.verdict === "broken")) {
    footer.appendChild(
      makeBtn("修复未通过项", "btn-secondary", () => {
        const briefRef = item.brief_item_id ? `（Brief: ${item.brief_item_id}）` : "";
        const evRef = item.evidence ? `\n当前证据: ${item.evidence}` : "";
        const prompt = `请修复清单评审卡 ${stepPath}/${ws.activeCardId} 中未通过项「${item.title || item.id || index + 1}」${briefRef}，当前判定为 ${item.verdict}。${evRef}`;
        injectAIPrompt(prompt);
      })
    );
  }
  footer.appendChild(
    makeBtn("按定稿交给 AI 实装", "btn-primary", () => {
      const prompt = `请根据工作区评审卡 ${stepPath}/${ws.activeCardId} 中条目「${item.title || item.id || index + 1}」（状态: ${curStatus}）的定稿方案，将其安全实装到对应游戏资产或代码中。`;
      injectAIPrompt(prompt);
    })
  );
  card.appendChild(footer);

  return card;
}

function renderGapsBanner(root) {
  const ws = cardsState();
  const gapsData = ws.gaps;
  if (!gapsData) return;

  const banner = makeEl("div", "cards-gaps-banner");
  const info = makeEl("div", "cards-gaps-info");

  const stage = gapsData.stage || gapsData.project_stage || "unknown";
  info.appendChild(makeEl("span", "cards-gaps-stage-badge", `阶段: ${stage}`));

  const gapList = Array.isArray(gapsData.gaps) ? gapsData.gaps : [];
  const summaryText = gapsData.summary || `发现 ${gapList.length} 个缺口`;
  info.appendChild(makeEl("span", "cards-gaps-summary", summaryText));

  const nextSteps = Array.isArray(gapsData.next_steps) ? gapsData.next_steps : [];
  const topStep = nextSteps[0] || gapList[0] || null;
  if (topStep) {
    const stepText = topStep.title || topStep.description || topStep.message || "";
    if (stepText) {
      info.appendChild(makeEl("span", "cards-gaps-next", `下一步: ${stepText}`));
    }
  }
  banner.appendChild(info);

  if (topStep) {
    const prompt =
      topStep.suggested_prompt ||
      topStep.prompt ||
      `请执行项目下一阶段建议：${topStep.title || topStep.description || "推进当前缺口"}`;
    banner.appendChild(
      makeBtn("交给 AI 执行下一步", "btn-primary cards-gaps-action-btn", () => {
        injectAIPrompt(prompt);
      })
    );
  }

  root.appendChild(banner);
}

function renderChecklistControls(main, doc) {
  const ws = cardsState();
  const items = Array.isArray(doc.items) ? doc.items : [];

  const playtestBanner = makeEl(
    "div",
    `checklist-playtest-banner${doc.human_playtested ? " is-playtested" : " is-untested"}`
  );
  playtestBanner.appendChild(
    makeEl(
      "span",
      "checklist-playtest-text",
      doc.human_playtested
        ? "已标记为真人试玩"
        : "未经过真人试玩（AI 自检不能替代玩家手感）"
    )
  );
  playtestBanner.appendChild(
    makeBtn(
      doc.human_playtested ? "取消真人试玩标记" : "标记为已真人试玩",
      "btn-secondary checklist-playtest-btn",
      async () => {
        const target = ws.editMode ? ws.draftDoc : cloneDoc(ws.activeDoc);
        if (!target) return;
        target.human_playtested = !Boolean(doc.human_playtested);
        if (ws.editMode) {
          renderCardsBoard();
        } else {
          await saveCardDoc(target, false);
        }
      }
    )
  );
  main.appendChild(playtestBanner);

  const counts = { all: items.length, pass: 0, missing: 0, broken: 0, not_assessed: 0 };
  items.forEach((it) => {
    const v = VERDICTS.includes(it.verdict) ? it.verdict : "not_assessed";
    counts[v] += 1;
  });

  const filterBar = makeEl("div", "checklist-filter-bar");
  const curFilter = ws.checklistFilter || "all";
  ["all", ...VERDICTS].forEach((f) => {
    const label = f === "all" ? `全部 (${counts.all})` : `${f} (${counts[f]})`;
    filterBar.appendChild(
      makeBtn(label, `card-pill checklist-filter-pill${curFilter === f ? " active" : ""}`, () => {
        ws.checklistFilter = f;
        renderCardsBoard();
      })
    );
  });
  main.appendChild(filterBar);
}

export function renderCardsBoard() {
  const root = el("panel-cards");
  if (!root) return;
  clearEl(root);

  renderGapsBanner(root);

  const layout = makeEl("div", "cards-layout");
  renderSidebar(layout);

  const main = makeEl("main", "cards-main");
  const ws = cardsState();
  const doc = currentDoc();

  if (!doc) {
    main.appendChild(makeEl("div", "cards-empty-state", "请选择左侧评审卡，或点击「+ 新建评审卡」创建。"));
    layout.appendChild(main);
    root.appendChild(layout);
    return;
  }

  const header = makeEl("header", "cards-header");
  const titleBlock = makeEl("div", "cards-header-title");
  if (ws.editMode) {
    const titleInp = makeEl("input", "card-input cards-title-input");
    titleInp.value = doc.title || "";
    titleInp.addEventListener("input", () => {
      ws.draftDoc.title = titleInp.value;
    });
    titleBlock.appendChild(titleInp);

    const tplSel = makeEl("select", "card-input");
    TEMPLATES.forEach((t) => {
      const opt = makeEl("option", "", t);
      opt.value = t;
      tplSel.appendChild(opt);
    });
    tplSel.value = doc.template || "gallery";
    tplSel.addEventListener("change", () => {
      ws.draftDoc.template = tplSel.value;
      renderCardsBoard();
    });
    titleBlock.appendChild(tplSel);
  } else {
    titleBlock.appendChild(makeEl("h2", "", doc.title || ws.activeCardId));
    titleBlock.appendChild(makeEl("span", "cards-step-tag", `${ws.activeStepPath}/${ws.activeCardId}`));
  }
  header.appendChild(titleBlock);

  const toolbar = makeEl("div", "cards-toolbar");
  const viewMode = ws.viewOverride || doc.template || "gallery";
  const viewGroup = makeEl("div", "cards-view-toggle");
  TEMPLATES.forEach((v) => {
    viewGroup.appendChild(
      makeBtn(v, `cards-view-btn${viewMode === v ? " active" : ""}`, () => {
        ws.viewOverride = v;
        renderCardsBoard();
      })
    );
  });
  toolbar.appendChild(viewGroup);

  const editGroup = makeEl("div", "cards-edit-actions");
  if (ws.editMode) {
    editGroup.appendChild(makeBtn("预览", "btn-secondary", exitEditModePreview));
    editGroup.appendChild(
      makeBtn("+ 添加条目", "btn-secondary", () => {
        ws.draftDoc.items.push({
          id: `item_${Date.now()}`,
          title: "新评审条目",
          status: "candidate",
          notes: "",
        });
        renderCardsBoard();
      })
    );
    editGroup.appendChild(makeBtn("保存", "btn-primary", () => saveCardDoc(ws.draftDoc, true)));
  } else {
    editGroup.appendChild(makeBtn("编辑", "btn-secondary", enterEditMode));
  }
  toolbar.appendChild(editGroup);
  header.appendChild(toolbar);
  main.appendChild(header);

  if (ws.editMode) {
    const sumInp = makeEl("textarea", "card-textarea cards-summary-input");
    sumInp.rows = 2;
    sumInp.placeholder = "评审卡摘要";
    sumInp.value = doc.summary || "";
    sumInp.addEventListener("input", () => {
      ws.draftDoc.summary = sumInp.value;
    });
    main.appendChild(sumInp);
  } else if (doc.summary) {
    const sumBox = makeEl("div", "cards-summary-md");
    renderSafeMarkdown(sumBox, doc.summary);
    main.appendChild(sumBox);
  }

  renderDeliveryPanel(main);

  if (viewMode === "checklist") {
    renderChecklistControls(main, doc);
  }

  const grid = makeEl("div", `cards-grid view-${viewMode}`);
  const items = Array.isArray(doc.items) ? doc.items : [];
  const activeFilter = viewMode === "checklist" ? ws.checklistFilter || "all" : "all";
  const visibleEntries = items
    .map((item, idx) => ({ item, idx }))
    .filter(({ item }) => {
      if (activeFilter === "all") return true;
      const v = VERDICTS.includes(item.verdict) ? item.verdict : "not_assessed";
      return v === activeFilter;
    });

  if (visibleEntries.length === 0) {
    grid.appendChild(makeEl("div", "cards-empty-note", "当前评审卡暂无匹配条目"));
  } else {
    visibleEntries.forEach(({ item, idx }) => {
      grid.appendChild(renderItemCard(item, idx, doc, viewMode));
    });
  }
  main.appendChild(grid);

  layout.appendChild(main);
  root.appendChild(layout);
}

export function initCards() {
  hooks.loadWorkspaceCards = loadWorkspaceCards;
  hooks.openWorkspaceCard = openWorkspaceCard;

  if (!initialized) {
    initialized = true;
    window.addEventListener("keydown", (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
        const ws = cardsState();
        if (ws.editMode && ws.draftDoc) {
          e.preventDefault();
          saveCardDoc(ws.draftDoc, true);
        }
      }
    });
  }

  renderCardsBoard();
}
