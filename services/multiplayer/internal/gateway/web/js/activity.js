import { state, hooks, el, showToast, formatApiError } from "./state.js";

function activeProjectId(projectId) {
  return projectId || state.activeProjectId || "";
}

function buildTextSpan(className, text) {
  const span = document.createElement("span");
  if (className) span.className = className;
  span.textContent = text;
  return span;
}

function renderDiffLines(container, diffText) {
  container.textContent = "";
  const lines = String(diffText || "").split("\n");
  if (lines.length === 1 && lines[0] === "") {
    container.appendChild(buildTextSpan("diff-empty", "（无差异内容）"));
    return;
  }
  lines.forEach((line) => {
    const row = document.createElement("div");
    row.className = "diff-line";
    if (line.startsWith("+++") || line.startsWith("---")) {
      row.classList.add("diff-file-header");
    } else if (line.startsWith("@@")) {
      row.classList.add("diff-hunk");
    } else if (line.startsWith("+")) {
      row.classList.add("diff-add");
    } else if (line.startsWith("-")) {
      row.classList.add("diff-del");
    }
    row.textContent = line === "" ? " " : line;
    container.appendChild(row);
  });
}

export async function openFileDiff(relPath, snapshotId = "") {
  const pid = activeProjectId();
  if (!pid || pid === "__repo__" || !relPath) return;

  const dialog = el("file-diff-dialog");
  const titleEl = el("file-diff-title");
  const bodyEl = el("file-diff-body");
  if (titleEl) titleEl.textContent = relPath;
  if (bodyEl) {
    bodyEl.textContent = "";
    bodyEl.appendChild(buildTextSpan("diff-loading", "正在加载差异..."));
  }
  if (dialog && typeof dialog.showModal === "function" && !dialog.open) {
    dialog.showModal();
  }

  try {
    const params = new URLSearchParams({ path: relPath });
    const snap = snapshotId || state.fileActivity.snapshotId || state.lastSnapshotId;
    if (snap) params.set("snapshot_id", snap);
    const res = await fetch(`/api/v1/projects/${encodeURIComponent(pid)}/files/diff?${params.toString()}`);
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      if (bodyEl) {
        bodyEl.textContent = "";
        bodyEl.appendChild(buildTextSpan("diff-error", formatApiError(err, `加载失败 (${res.status})`)));
      }
      return;
    }
    const data = await res.json();
    if (bodyEl) {
      renderDiffLines(bodyEl, data.diff || data.patch || "");
    }
  } catch (err) {
    if (bodyEl) {
      bodyEl.textContent = "";
      bodyEl.appendChild(buildTextSpan("diff-error", `加载失败：${err.message}`));
    }
  }
}

async function restoreSnapshot(projectId, snapId) {
  if (!projectId || projectId === "__repo__" || !snapId) return;
  const ok = window.confirm(`确定要回滚到本轮 pre-ai 快照 (${snapId}) 吗？未保存的本轮更改将被恢复。`);
  if (!ok) return;

  try {
    const res = await fetch(
      `/api/v1/projects/${encodeURIComponent(projectId)}/snapshots/${encodeURIComponent(snapId)}/restore`,
      { method: "POST" }
    );
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      showToast(`回滚失败：${formatApiError(err, res.status)}`);
      return;
    }
    showToast(`已回滚到快照 ${snapId}`);
    await hooks.loadCatalog();
    await hooks.loadWorkspaceCards();
    await loadFileActivity(projectId, state.sessionId);
  } catch (err) {
    showToast(`回滚失败：${err.message}`);
  }
}

function renderActivityDrawer() {
  const container = el("activity-drawer-body");
  if (!container) return;
  container.textContent = "";

  const pid = activeProjectId();
  if (!pid || pid === "__repo__") {
    container.appendChild(buildTextSpan("activity-empty", "当前为仓库模式，切换到项目后可查看文件活动与快照。"));
    return;
  }

  const fa = state.fileActivity;
  const header = document.createElement("div");
  header.className = "activity-header";

  const meta = document.createElement("div");
  meta.className = "activity-meta";
  const modeText = fa.mode || "workspace";
  const branchText = fa.branch || "HEAD";
  const snapText = fa.snapshotId || state.lastSnapshotId || "无";
  meta.append(
    buildTextSpan("activity-chip", `模式: ${modeText}`),
    buildTextSpan("activity-chip", `分支: ${branchText}`),
    buildTextSpan("activity-chip", `快照: ${snapText}`)
  );

  const controls = document.createElement("div");
  controls.className = "activity-controls";

  const followLabel = document.createElement("label");
  followLabel.className = "activity-follow-toggle";
  const followCb = document.createElement("input");
  followCb.type = "checkbox";
  followCb.checked = fa.followAgent !== false;
  followCb.addEventListener("change", () => {
    state.fileActivity.followAgent = followCb.checked;
  });
  followLabel.append(followCb, document.createTextNode("跟随 Agent"));
  controls.appendChild(followLabel);

  const snapId = fa.snapshotId || state.lastSnapshotId;
  if (snapId) {
    const restoreBtn = document.createElement("button");
    restoreBtn.type = "button";
    restoreBtn.className = "btn-restore-snapshot";
    restoreBtn.textContent = "回滚到本轮 pre-ai 快照";
    restoreBtn.addEventListener("click", () => restoreSnapshot(pid, snapId));
    controls.appendChild(restoreBtn);
  }

  header.append(meta, controls);
  container.appendChild(header);

  const files = Array.isArray(fa.files) ? fa.files : [];
  if (files.length === 0) {
    container.appendChild(buildTextSpan("activity-empty", "本轮暂无文件读写记录。"));
    return;
  }

  const list = document.createElement("div");
  list.className = "activity-file-list";

  files.forEach((f) => {
    const row = document.createElement("button");
    row.type = "button";
    row.className = "activity-file-row";
    row.addEventListener("click", () => openFileDiff(f.path, snapId));

    const left = document.createElement("div");
    left.className = "activity-file-left";

    const op = String(f.op || f.last_op || (f.write_count > 0 ? "write" : "read")).toLowerCase();
    const isWrite = op === "write" || op === "edit" || (f.write_count || 0) > 0;
    const isRead = op === "read" || (f.read_count || 0) > 0;

    if (isRead) {
      left.appendChild(buildTextSpan("activity-pill pill-read", "读"));
    }
    if (isWrite) {
      left.appendChild(buildTextSpan("activity-pill pill-write", "写"));
    }

    left.appendChild(buildTextSpan("activity-file-path", f.path || ""));

    const right = document.createElement("div");
    right.className = "activity-file-right";
    if (f.status) {
      right.appendChild(buildTextSpan("activity-file-status", f.status));
    }
    const added = Number(f.added || 0);
    const removed = Number(f.removed || 0);
    if (added > 0 || removed > 0) {
      const stat = document.createElement("span");
      stat.className = "activity-diff-stat";
      stat.append(
        buildTextSpan("stat-add", `+${added}`),
        document.createTextNode("/"),
        buildTextSpan("stat-del", `-${removed}`)
      );
      right.appendChild(stat);
    }

    row.append(left, right);
    list.appendChild(row);
  });

  container.appendChild(list);
}

export async function loadFileActivity(projectId, sessionId = "") {
  const pid = activeProjectId(projectId);
  if (!pid || pid === "__repo__") {
    state.fileActivity.files = [];
    renderActivityDrawer();
    return;
  }

  try {
    const params = new URLSearchParams();
    if (sessionId) params.set("session_id", sessionId);
    const qs = params.toString();
    const url = `/api/v1/projects/${encodeURIComponent(pid)}/files/activity${qs ? `?${qs}` : ""}`;
    const res = await fetch(url);
    if (!res.ok) return;
    const data = await res.json();
    state.fileActivity.mode = data.mode || "";
    state.fileActivity.branch = data.branch || "";
    state.fileActivity.snapshotId = data.snapshot_id || state.lastSnapshotId || "";
    state.fileActivity.files = Array.isArray(data.files) ? data.files : [];
    renderActivityDrawer();
  } catch (err) {
    console.debug("loadFileActivity failed", err);
  }
}

export function recordLiveFileOps(ops) {
  const list = Array.isArray(ops) ? ops : ops ? [ops] : [];
  if (list.length === 0) return;

  state.fileActivity.liveOps.push(...list);
  const byPath = new Map((state.fileActivity.files || []).map((f) => [f.path, { ...f }]));

  list.forEach((op) => {
    const path = op?.path;
    if (!path) return;
    const existing = byPath.get(path) || {
      path,
      read_count: 0,
      write_count: 0,
      added: 0,
      removed: 0,
      status: op.status || "",
    };
    const kind = String(op.op || op.action || "read").toLowerCase();
    if (kind === "write" || kind === "edit") {
      existing.write_count = (existing.write_count || 0) + 1;
      existing.op = "write";
    } else {
      existing.read_count = (existing.read_count || 0) + 1;
      if (!existing.op) existing.op = "read";
    }
    if (typeof op.added === "number") existing.added = op.added;
    if (typeof op.removed === "number") existing.removed = op.removed;
    if (op.status) existing.status = op.status;
    byPath.set(path, existing);
  });

  state.fileActivity.files = Array.from(byPath.values());
  if (state.fileActivity.followAgent !== false) {
    renderActivityDrawer();
  }
}

export function initActivity() {
  hooks.loadFileActivity = loadFileActivity;
  hooks.recordLiveFileOps = recordLiveFileOps;

  el("btn-file-diff-close")?.addEventListener("click", () => {
    el("file-diff-dialog")?.close();
  });

  renderActivityDrawer();
}
