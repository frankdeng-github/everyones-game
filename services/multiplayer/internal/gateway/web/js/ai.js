import { state, hooks, el, showToast, formatApiError, sendPromptToAI, injectAIPrompt } from "./state.js";

export function renderEngineCards() {
  const box = el("engine-cards");
  box.textContent = "";
  const items = [
    { title: "Rust 模拟核心 (voxel-godot)", ok: state.catalog.gdext_ready, desc: state.catalog.gdext_ready ? "已编译就绪" : "尚未编译" },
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
    ...state.runtimes.map((r) => ({
      title: `AI 引擎：${r.label || r.id}`,
      ok: !!r.available,
      desc: r.available
        ? `已就绪${r.version ? " · " + r.version : ""}`
        : r.installed
          ? "已禁用（可在 CLI 设置中启用）"
          : "未检测到 CLI",
    })),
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

function updatePermissionBadgeStyle() {
  const permSel = el("select-permission");
  if (!permSel) return;
  permSel.classList.toggle("perm-readonly", permSel.value === "read-only");
}

function setModelSelectValue(val) {
  const modelSel = el("input-model");
  if (!modelSel) return;
  const v = String(val || "");
  if (v && !Array.from(modelSel.options).some((o) => o.value === v)) {
    const opt = document.createElement("option");
    opt.value = v;
    opt.textContent = v;
    modelSel.appendChild(opt);
  }
  modelSel.value = v;
}

function syncRuntimeControls() {
  const rtId = el("select-runtime")?.value;
  const rt = state.runtimes.find((r) => r.id === rtId);
  const modelSel = el("input-model");
  if (modelSel) {
    const prevVal = modelSel.value;
    modelSel.textContent = "";
    const defOpt = document.createElement("option");
    defOpt.value = "";
    defOpt.textContent = rt?.default_model ? `默认模型 (${rt.default_model})` : "默认模型";
    modelSel.appendChild(defOpt);
    if (rt && Array.isArray(rt.available_models)) {
      rt.available_models.forEach((m) => {
        const opt = document.createElement("option");
        opt.value = m.id;
        opt.textContent = m.label || m.id;
        modelSel.appendChild(opt);
      });
    }
    if (prevVal && Array.from(modelSel.options).some((o) => o.value === prevVal)) {
      modelSel.value = prevVal;
    } else {
      modelSel.value = "";
    }
  }
  const permSel = el("select-permission");
  if (permSel && rt && rt.permission_profile && !state.sessionId) {
    permSel.value = rt.permission_profile;
  }
  updatePermissionBadgeStyle();
}

export async function loadRuntimes(forceRefresh = false) {
  try {
    const url = forceRefresh ? "/api/v1/workbench/runtimes?refresh=1" : "/api/v1/workbench/runtimes";
    const res = await fetch(url);
    if (!res.ok) return;
    const data = await res.json();
    state.runtimes = data.runtimes || [];
    const sel = el("select-runtime");
    const prevVal = sel.value;
    sel.textContent = "";
    state.runtimes.forEach((r) => {
      const opt = document.createElement("option");
      opt.value = r.id;
      const label = r.label || r.id;
      if (r.available) {
        opt.textContent = r.version ? `${label} · ${r.version}` : label;
      } else if (r.installed) {
        opt.textContent = `${label} (已禁用)`;
        opt.disabled = true;
      } else {
        opt.textContent = `${label} (未安装)`;
        opt.disabled = true;
      }
      sel.appendChild(opt);
    });
    const canKeepPrev = state.runtimes.some((r) => r.id === prevVal && r.available);
    if (canKeepPrev) {
      sel.value = prevVal;
    } else if (data.default_runtime) {
      sel.value = data.default_runtime;
    }
    syncRuntimeControls();
    renderEngineCards();
    renderRuntimeModalCards();
  } catch (err) {
    console.debug("loadRuntimes failed", err);
  }
}

function renderRuntimeModalCards() {
  const box = el("runtime-cards-list");
  if (!box) return;
  box.textContent = "";
  state.runtimes.forEach((rt) => {
    const card = document.createElement("div");
    card.className = "runtime-card";

    const head = document.createElement("div");
    head.className = "runtime-card-head";
    const left = document.createElement("div");
    left.style.cssText = "display:flex;align-items:center;gap:8px;flex-wrap:wrap;";
    const title = document.createElement("strong");
    title.textContent = rt.label || rt.id;
    const badge = document.createElement("span");
    badge.className = `art-badge ${rt.available ? "ok" : "warn"}`;
    badge.textContent = rt.installed ? (rt.version || "已检测") : "未检测到";
    const enableLbl = document.createElement("label");
    enableLbl.style.cssText = "display:inline-flex;flex-direction:row;align-items:center;gap:4px;cursor:pointer;";
    const enableCb = document.createElement("input");
    enableCb.type = "checkbox";
    enableCb.checked = rt.enabled !== false;
    const enableTxt = document.createElement("span");
    enableTxt.textContent = "启用此 CLI";
    enableLbl.append(enableCb, enableTxt);
    left.append(title, badge, enableLbl);

    const dur = document.createElement("span");
    dur.className = "muted";
    dur.textContent = `${rt.probe_duration_ms || 0}ms`;
    head.append(left, dur);

    const execLbl = document.createElement("label");
    execLbl.textContent = "可执行文件路径（留空则自动探测 PATH）";
    const execInput = document.createElement("input");
    execInput.type = "text";
    execInput.value = rt.executable_path || "";
    execInput.placeholder = rt.path || `自动探测 ${rt.id}`;
    execLbl.appendChild(execInput);

    const grid = document.createElement("div");
    grid.className = "runtime-card-grid";

    const cfgLbl = document.createElement("label");
    cfgLbl.textContent = rt.id === "antigravity"
      ? "自定义设置文件（--settings 路径，可选）"
      : `独立账号目录（${rt.id === "claude" ? "CLAUDE_CONFIG_DIR" : "CODEX_HOME"}）`;
    const cfgInput = document.createElement("input");
    cfgInput.type = "text";
    cfgInput.value = rt.config_dir || "";
    cfgInput.placeholder = "留空复用系统默认登录态";
    cfgLbl.appendChild(cfgInput);

    const modLbl = document.createElement("label");
    modLbl.textContent = "默认模型（可选覆盖）";
    const modInput = document.createElement("input");
    modInput.type = "text";
    modInput.value = rt.default_model || "";
    modInput.placeholder = "留空用 CLI 默认模型";
    if (rt.id === "antigravity") modInput.setAttribute("list", "runtime-models-list");
    modLbl.appendChild(modInput);
    grid.append(cfgLbl, modLbl);

    const foot = document.createElement("div");
    foot.className = "runtime-card-head";
    const permSel = document.createElement("select");
    [
      ["workspace-write", "工作区编辑 (workspace-write)"],
      ["read-only", "只读规划 (read-only)"],
      ["full-access", "完全放行 (full-access)"],
    ].forEach(([val, txt]) => {
      const o = document.createElement("option");
      o.value = val;
      o.textContent = txt;
      permSel.appendChild(o);
    });
    permSel.value = rt.permission_profile || "workspace-write";

    const saveBtn = document.createElement("button");
    saveBtn.type = "button";
    saveBtn.className = "btn btn-primary btn-sm";
    saveBtn.textContent = "保存配置";
    saveBtn.addEventListener("click", async () => {
      saveBtn.disabled = true;
      saveBtn.textContent = "保存中...";
      try {
        const res = await fetch(`/api/v1/workbench/runtimes/${encodeURIComponent(rt.id)}`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            enabled: enableCb.checked,
            executable_path: execInput.value.trim(),
            config_dir: cfgInput.value.trim(),
            default_model: modInput.value.trim(),
            permission_profile: permSel.value,
          }),
        });
        if (!res.ok) {
          const err = await res.json().catch(() => ({}));
          showToast(`保存失败：${formatApiError(err, res.status)}`);
        } else {
          showToast(`已保存 ${rt.label || rt.id} 配置`);
          await loadRuntimes(false);
        }
      } catch (err) {
        showToast(`保存异常：${err.message}`);
      } finally {
        saveBtn.disabled = false;
        saveBtn.textContent = "保存配置";
      }
    });
    foot.append(permSel, saveBtn);

    card.append(head, execLbl, grid, foot);
    box.appendChild(card);
  });
}

function appendInlineFormatted(parent, text, depth = 0) {
  const re = /(`[^`\n]+`|\[([^\]\n]+)\]\(([^)\s]+)\)|\*\*([^*\n]+)\*\*)/g;
  let lastIdx = 0;
  let m;
  while ((m = re.exec(text)) !== null) {
    if (m.index > lastIdx) {
      parent.appendChild(document.createTextNode(text.slice(lastIdx, m.index)));
    }
    const tok = m[0];
    if (tok.startsWith("`")) {
      const code = document.createElement("code");
      code.className = "msg-code-inline";
      code.textContent = tok.slice(1, -1);
      parent.appendChild(code);
    } else if (m[2] !== undefined && m[3] !== undefined) {
      const cleanLabel = m[2].replace(/^`([^`]+)`$/, "$1");
      const rawUrl = m[3];
      if (/^https?:\/\//i.test(rawUrl)) {
        let parsed = null;
        try {
          parsed = new URL(rawUrl);
        } catch {
          parsed = null;
        }
        if (parsed && (parsed.protocol === "http:" || parsed.protocol === "https:")) {
          const a = document.createElement("a");
          a.className = "msg-link";
          a.href = parsed.href;
          a.target = "_blank";
          a.rel = "noopener noreferrer";
          a.textContent = cleanLabel;
          parent.appendChild(a);
        } else {
          parent.appendChild(document.createTextNode(cleanLabel));
        }
      } else if (/^file:\/\//i.test(rawUrl)) {
        let displayPath = rawUrl.replace(/^file:\/\//i, "");
        try {
          displayPath = decodeURIComponent(displayPath);
        } catch (err) {
          console.debug("decodeURIComponent failed for file link", err);
        }
        const ref = document.createElement("code");
        ref.className = "msg-file-ref";
        ref.title = displayPath;
        ref.textContent = cleanLabel;
        parent.appendChild(ref);
      } else {
        parent.appendChild(document.createTextNode(cleanLabel));
      }
    } else if (m[4] !== undefined) {
      const strong = document.createElement("strong");
      if (depth < 2) {
        appendInlineFormatted(strong, m[4], depth + 1);
      } else {
        strong.textContent = m[4];
      }
      parent.appendChild(strong);
    }
    lastIdx = re.lastIndex;
  }
  if (lastIdx < text.length) {
    parent.appendChild(document.createTextNode(text.slice(lastIdx)));
  }
}

export function renderSafeMarkdown(container, text) {
  container.textContent = "";
  const normalized = String(text || "").replace(/\r\n/g, "\n");
  if (!normalized) return;
  const parts = normalized.split(/```/);
  parts.forEach((part, idx) => {
    if (idx % 2 === 1) {
      const nl = part.indexOf("\n");
      const codeText = nl >= 0 ? part.slice(nl + 1) : part;
      const pre = document.createElement("pre");
      pre.className = "msg-code-block";
      pre.textContent = codeText.replace(/\n$/, "");
      container.appendChild(pre);
      return;
    }
    const lines = part.split("\n");
    let listStack = [];
    lines.forEach((line) => {
      if (!line.trim()) {
        listStack = [];
        return;
      }
      if (/^\s*(?:[-*_]\s*){3,}$/.test(line)) {
        listStack = [];
        const hr = document.createElement("hr");
        hr.className = "msg-hr";
        container.appendChild(hr);
        return;
      }
      const hMatch = line.match(/^\s*(#{1,6})\s+(.+)$/);
      if (hMatch) {
        listStack = [];
        const level = hMatch[1].length;
        const tag = level <= 2 ? "h3" : level === 3 ? "h4" : "h5";
        const h = document.createElement(tag);
        h.className = `msg-h msg-h${level}`;
        appendInlineFormatted(h, hMatch[2].trim());
        container.appendChild(h);
        return;
      }
      const bqMatch = line.match(/^\s*>\s?(.*)$/);
      if (bqMatch) {
        listStack = [];
        const bq = document.createElement("blockquote");
        bq.className = "msg-quote";
        appendInlineFormatted(bq, bqMatch[1]);
        container.appendChild(bq);
        return;
      }
      const expanded = line.replace(/^\t+/, (tabs) => "  ".repeat(tabs.length));
      const ulMatch = expanded.match(/^( *)[-*+]\s+(.+)$/);
      const olMatch = !ulMatch ? expanded.match(/^( *)(\d+)\.\s+(.+)$/) : null;
      if (ulMatch || olMatch) {
        const tag = ulMatch ? "ul" : "ol";
        const indent = (ulMatch ? ulMatch[1] : olMatch[1]).length;
        const content = ulMatch ? ulMatch[2] : olMatch[3];
        const startNum = olMatch ? parseInt(olMatch[2], 10) : 1;

        while (listStack.length > 0 && listStack[listStack.length - 1].indent > indent) {
          listStack.pop();
        }
        if (listStack.length > 0) {
          const top = listStack[listStack.length - 1];
          if (top.indent === indent && top.tag !== tag) {
            listStack.pop();
          }
        }
        if (listStack.length === 0 || listStack[listStack.length - 1].indent < indent) {
          const listEl = document.createElement(tag);
          listEl.className = tag === "ul" ? "msg-ul" : "msg-ol";
          if (tag === "ol" && startNum !== 1) {
            listEl.start = startNum;
          }
          if (listStack.length > 0) {
            const parentList = listStack[listStack.length - 1].el;
            (parentList.lastElementChild || parentList).appendChild(listEl);
          } else {
            container.appendChild(listEl);
          }
          listStack.push({ tag, indent, el: listEl });
        }
        const li = document.createElement("li");
        appendInlineFormatted(li, content);
        listStack[listStack.length - 1].el.appendChild(li);
        return;
      }
      listStack = [];
      const p = document.createElement("p");
      p.className = "msg-p";
      appendInlineFormatted(p, line);
      container.appendChild(p);
    });
  });
}

function formatUsageText(u, durationMs) {
  const parts = [];
  if (durationMs && durationMs > 0) parts.push(`${(durationMs / 1000).toFixed(1)}s`);
  if (u) {
    if (u.input_tokens) parts.push(`in ${u.input_tokens}`);
    if (u.output_tokens) parts.push(`out ${u.output_tokens}`);
    if (u.cost_usd) parts.push(`$${Number(u.cost_usd).toFixed(4)}`);
  }
  return parts.join(" · ");
}

function createMessageCard(role, opts = {}) {
  const empty = el("chat-empty");
  if (empty) empty.remove();
  const wrap = document.createElement("article");
  wrap.className = `msg msg-${role}`;

  const head = document.createElement("div");
  head.className = "msg-head";
  const who = document.createElement("span");
  if (role === "user") {
    who.textContent = "你";
  } else {
    const rtLabel = state.runtimes.find((r) => r.id === opts.runtime)?.label || opts.runtime || "AI 助手";
    who.textContent = opts.model ? `${rtLabel} (${opts.model})` : rtLabel;
  }
  const statusEl = document.createElement("span");
  statusEl.className = "msg-status";
  statusEl.textContent = opts.statusText || "";
  head.append(who, statusEl);
  wrap.appendChild(head);

  if (role === "user") {
    const body = document.createElement("div");
    body.textContent = opts.text || "";
    wrap.appendChild(body);
    el("chat-messages").appendChild(wrap);
    el("chat-messages").scrollTop = el("chat-messages").scrollHeight;
    return { wrap };
  }

  const waitingEl = document.createElement("div");
  waitingEl.className = "msg-waiting";
  waitingEl.hidden = !opts.streaming;
  const dot = document.createElement("span");
  dot.className = "pulse-dot";
  const waitTxt = document.createElement("span");
  waitTxt.textContent = "正在启动引擎会话并等待首个思考/工具步骤…";
  waitingEl.append(dot, waitTxt);

  const thinkDetails = document.createElement("details");
  thinkDetails.className = "msg-thinking";
  thinkDetails.hidden = !opts.thinking;
  const thinkSum = document.createElement("summary");
  thinkSum.textContent = "思考过程";
  const thinkBody = document.createElement("div");
  thinkBody.style.marginTop = "4px";
  thinkBody.textContent = opts.thinking || "";
  thinkDetails.append(thinkSum, thinkBody);

  const toolsBox = document.createElement("div");
  toolsBox.className = "tool-list";
  toolsBox.hidden = !(opts.tools && opts.tools.length > 0);

  const textBody = document.createElement("div");
  textBody.className = "msg-body";
  if (opts.text) renderSafeMarkdown(textBody, opts.text);

  const errBox = document.createElement("div");
  errBox.className = "msg-error";
  errBox.hidden = !opts.error;
  errBox.textContent = opts.error || "";

  const footer = document.createElement("div");
  footer.className = "msg-footer";
  const usageTxt = formatUsageText(opts.usage, opts.durationMs);
  footer.hidden = !usageTxt;
  footer.textContent = usageTxt;

  wrap.append(waitingEl, thinkDetails, toolsBox, textBody, errBox, footer);
  el("chat-messages").appendChild(wrap);

  const toolsMap = new Map();
  const upsertTool = (t) => {
    if (!t || !t.id) return;
    toolsBox.hidden = false;
    let rec = toolsMap.get(t.id);
    if (!rec) {
      const card = document.createElement("div");
      card.className = "tool-card";
      const main = document.createElement("div");
      main.className = "tool-card-main";
      const nameSpan = document.createElement("span");
      nameSpan.className = "tool-name";
      const sumSpan = document.createElement("span");
      sumSpan.className = "tool-summary";
      main.append(nameSpan, sumSpan);
      const badge = document.createElement("span");
      badge.className = "tool-badge running";
      card.append(main, badge);
      toolsBox.appendChild(card);
      rec = { card, nameSpan, sumSpan, badge };
      toolsMap.set(t.id, rec);
    }
    if (t.name) rec.nameSpan.textContent = t.name;
    const summary = t.summary || t.output_summary || "";
    if (summary) {
      rec.sumSpan.textContent = summary;
      rec.sumSpan.title = summary;
    }
    const st = t.status || "running";
    rec.badge.className = `tool-badge ${st}`;
    rec.badge.textContent = st === "done" ? "完成" : st === "error" ? "失败" : "运行中";
  };

  if (Array.isArray(opts.tools)) {
    opts.tools.forEach(upsertTool);
  }

  el("chat-messages").scrollTop = el("chat-messages").scrollHeight;
  return { wrap, statusEl, waitingEl, thinkDetails, thinkBody, toolsBox, textBody, errBox, footer, upsertTool };
}

function renderChatEmptyState() {
  const box = el("chat-messages");
  box.textContent = "";
  const empty = document.createElement("div");
  empty.className = "chat-empty";
  empty.id = "chat-empty";
  const p1 = document.createElement("p");
  p1.textContent = "在这里直接向 AI 下达指令，修改方块、物品、角色怪物、地图预设、结构蓝图或后端逻辑。";
  const p2 = document.createElement("p");
  p2.className = "muted";
  p2.textContent = "修改完成后，右侧工作区会自动刷新，可随时点击顶部按钮继续存档或全新重建试玩。";
  empty.append(p1, p2);
  box.appendChild(empty);
}

function renderSessionSelect() {
  const sel = el("select-session");
  if (!sel) return;
  sel.textContent = "";
  const newOpt = document.createElement("option");
  newOpt.value = "";
  newOpt.textContent = "当前新对话";
  sel.appendChild(newOpt);
  state.sessions.forEach((s) => {
    const opt = document.createElement("option");
    opt.value = s.id;
    opt.textContent = s.title || s.id;
    sel.appendChild(opt);
  });
  sel.value = state.sessionId || "";
}

function renderActiveSession(sess) {
  if (!sess) {
    state.sessionId = "";
    if (el("input-model")) el("input-model").value = "";
    syncRuntimeControls();
    updatePermissionBadgeStyle();
    renderChatEmptyState();
    renderSessionSelect();
    return;
  }
  state.sessionId = sess.id;
  if (sess.runtime && el("select-runtime")) {
    const exists = state.runtimes.some((r) => r.id === sess.runtime && r.available);
    if (exists) el("select-runtime").value = sess.runtime;
    syncRuntimeControls();
  }
  if (sess.permission && el("select-permission")) el("select-permission").value = sess.permission;
  updatePermissionBadgeStyle();
  if (el("input-model")) setModelSelectValue(sess.model || "");

  el("chat-messages").textContent = "";
  if (!sess.messages || sess.messages.length === 0) {
    renderChatEmptyState();
  } else {
    sess.messages.forEach((m) => {
      createMessageCard(m.role, {
        text: m.text,
        thinking: m.thinking,
        tools: m.tools,
        usage: m.usage,
        durationMs: m.duration_ms,
        runtime: m.runtime || sess.runtime,
        model: m.model || sess.model,
        error: m.error,
        statusText: m.error ? "失败" : "",
      });
    });
  }
  renderSessionSelect();
}

function aiEndpoint(path) {
  const pid = state.activeProjectId;
  if (pid && pid !== "__repo__") {
    return `/api/v1/projects/${encodeURIComponent(pid)}/ai/${path}`;
  }
  return `/api/v1/workbench/${path}`;
}

function hideHandoffBanner() {
  const banner = el("handoff-banner");
  if (banner) banner.hidden = true;
}

function showHandoffBanner() {
  if (state.handoffDismissed) return;
  if (state.userTurnCount < (state.handoffSnoozedUntilTurn || 0)) return;
  const banner = el("handoff-banner");
  if (banner) banner.hidden = false;
}

async function triggerHandoff() {
  const pid = state.activeProjectId;
  if (!pid || pid === "__repo__") {
    showToast("请先选择一个项目后再执行 Fresh-Chat 交接");
    return;
  }
  if (!state.sessionId) {
    showToast("当前没有可交接的活跃会话");
    return;
  }
  try {
    const res = await fetch(
      `/api/v1/projects/${encodeURIComponent(pid)}/ai/sessions/${encodeURIComponent(state.sessionId)}/handoff`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ mode: "auto" }),
      }
    );
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      showToast(`交接失败：${formatApiError(err, res.status)}`);
      return;
    }
    const data = await res.json();
    hideHandoffBanner();
    state.handoffDismissed = false;
    state.handoffSnoozedUntilTurn = 0;
    state.userTurnCount = 0;
    if (data.session) {
      await loadSessions(false);
      renderActiveSession(data.session);
    } else if (data.session_id) {
      state.sessionId = data.session_id;
      await loadSessions(false);
    }
    const savedPath = data.handoff_path || data.path || ".studio/handoffs/";
    showToast(`已生成交接文档并开启新会话：${savedPath}`);
  } catch (err) {
    showToast(`交接失败：${err.message}`);
  }
}

export async function loadSessions(restoreLatest = false) {
  try {
    const res = await fetch(aiEndpoint("sessions"));
    if (!res.ok) return;
    const data = await res.json();
    state.sessions = data.sessions || [];
    renderSessionSelect();
    if (restoreLatest && !state.sessionId && state.sessions.length > 0) {
      renderActiveSession(state.sessions[0]);
    }
  } catch (err) {
    console.debug("loadSessions failed", err);
  }
}

async function handleSSEEvent(ev, aiCard, ctx) {
  if (ev.session_id) state.sessionId = ev.session_id;
  if (ev.type === "session") {
    if (ev.session_id) state.sessionId = ev.session_id;
  } else if (ev.type === "snapshot") {
    const snapId = ev.snapshot_id || ev.id || "";
    if (snapId) {
      state.lastSnapshotId = snapId;
      state.fileActivity.snapshotId = snapId;
    }
  } else if (ev.type === "text_delta" && ev.delta) {
    aiCard.waitingEl.hidden = true;
    ctx.accText += ev.delta;
    renderSafeMarkdown(aiCard.textBody, ctx.accText);
  } else if (ev.type === "text" && ev.text) {
    aiCard.waitingEl.hidden = true;
    ctx.accText = ev.text;
    renderSafeMarkdown(aiCard.textBody, ctx.accText);
  } else if (ev.type === "thinking_delta" && ev.delta) {
    aiCard.waitingEl.hidden = true;
    aiCard.thinkDetails.hidden = false;
    ctx.accThink += ev.delta;
    aiCard.thinkBody.textContent = ctx.accThink;
  } else if ((ev.type === "tool_start" || ev.type === "tool_end") && ev.tool) {
    aiCard.waitingEl.hidden = true;
    aiCard.upsertTool(ev.tool);
  } else if (ev.type === "file_activity") {
    hooks.recordLiveFileOps(ev.files || ev.ops || ev.file || ev);
  } else if (ev.type === "handoff_recommended") {
    showHandoffBanner();
  } else if (ev.type === "usage" && ev.usage) {
    ctx.lastUsage = ev.usage;
    const txt = formatUsageText(ctx.lastUsage, Date.now() - ctx.startedAt);
    if (txt) {
      aiCard.footer.hidden = false;
      aiCard.footer.textContent = txt;
    }
  } else if (ev.type === "error" && ev.error) {
    ctx.hadError = true;
    aiCard.waitingEl.hidden = true;
    aiCard.errBox.hidden = false;
    let errText = ev.error;
    if (el("select-permission")?.value === "read-only" && /denied|permission/i.test(errText)) {
      errText += "\n提示：当前会话处于「只读规划」模式，请将上方「权限」切换为「工作区编辑」后重试。";
    }
    aiCard.errBox.textContent = errText;
  } else if (ev.type === "done") {
    aiCard.waitingEl.hidden = true;
    aiCard.statusEl.textContent = ctx.hadError ? "失败" : "完成";
    const txt = formatUsageText(ctx.lastUsage, Date.now() - ctx.startedAt);
    if (txt) {
      aiCard.footer.hidden = false;
      aiCard.footer.textContent = txt;
    }
    if (!ctx.accText && !ctx.hadError) {
      renderSafeMarkdown(aiCard.textBody, "已完成。");
    }
    await hooks.refresh3DStatus?.({ rerender: false });
    await hooks.loadCatalog();
    await hooks.loadWorkspaceCards();
    await hooks.loadFileActivity(state.activeProjectId, state.sessionId);
    await hooks.refreshLobby?.();
    await loadSessions(false);
    if (!el("panel-art")?.hidden) await hooks.loadArtGaps();
  }
  el("chat-messages").scrollTop = el("chat-messages").scrollHeight;
}

async function streamChatResponse(res, aiCard, startedAt) {
  const reader = res.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  const ctx = { accText: "", accThink: "", lastUsage: null, hadError: false, startedAt };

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
      let ev;
      try {
        ev = JSON.parse(payload);
      } catch {
        continue;
      }
      await handleSSEEvent(ev, aiCard, ctx);
    }
  }
}

export function syncPermissionOptions() {
  const sel = el("select-permission");
  if (!sel) return;
  const isRepo = state.activeProjectId === "__repo__";
  const fullOpt = sel.querySelector('option[value="full-access"]');
  if (fullOpt) {
    fullOpt.hidden = !isRepo;
    fullOpt.disabled = !isRepo;
  }
  if (!isRepo && sel.value === "full-access") {
    sel.value = "workspace-write";
  }
}

export function initAI() {
  hooks.onActiveProjectChanged = syncPermissionOptions;
  syncPermissionOptions();
  hooks.renderEngineCards = renderEngineCards;
  hooks.refreshProjectSessions = async () => {
    state.sessionId = "";
    state.handoffDismissed = false;
    state.handoffSnoozedUntilTurn = 0;
    state.userTurnCount = 0;
    hideHandoffBanner();
    await loadSessions(true);
  };

  el("btn-handoff-chat")?.addEventListener("click", triggerHandoff);
  el("btn-handoff-now")?.addEventListener("click", triggerHandoff);
  el("btn-handoff-later")?.addEventListener("click", () => {
    state.handoffSnoozedUntilTurn = (state.userTurnCount || 0) + 5;
    hideHandoffBanner();
  });
  el("btn-handoff-dismiss")?.addEventListener("click", () => {
    state.handoffDismissed = true;
    hideHandoffBanner();
  });

  el("select-runtime")?.addEventListener("change", syncRuntimeControls);
  el("select-permission")?.addEventListener("change", updatePermissionBadgeStyle);

  el("btn-runtime-settings")?.addEventListener("click", () => {
    renderRuntimeModalCards();
    el("runtime-dialog")?.showModal();
  });
  el("btn-runtime-close")?.addEventListener("click", () => el("runtime-dialog")?.close());
  el("btn-runtime-rescan")?.addEventListener("click", async () => {
    const btn = el("btn-runtime-rescan");
    if (btn) {
      btn.disabled = true;
      btn.textContent = "扫描中...";
    }
    await loadRuntimes(true);
    if (btn) {
      btn.disabled = false;
      btn.textContent = "重新探测";
    }
    showToast("已完成本机 Coding CLI 重新探测");
  });

  el("select-session")?.addEventListener("change", (e) => {
    const id = e.target.value;
    if (!id) {
      renderActiveSession(null);
      return;
    }
    const found = state.sessions.find((s) => s.id === id);
    if (found) renderActiveSession(found);
  });

  el("quick-chips").addEventListener("click", (e) => {
    const chip = e.target.closest(".chip");
    if (!chip) return;
    sendPromptToAI(chip.getAttribute("data-prompt"));
  });

  el("btn-new-chat").addEventListener("click", () => {
    renderActiveSession(null);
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
      await fetch(aiEndpoint("chat/abort"), {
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
    const chatInput = el("chat-input");
    if (chatInput.dataset.prefixTemplate && prompt === chatInput.dataset.prefixTemplate) {
      delete chatInput.dataset.prefixTemplate;
      chatInput.focus();
      chatInput.setSelectionRange(chatInput.value.length, chatInput.value.length);
      showToast("请先在冒号后补充具体修改要求（再次发送将直接询问 AI）");
      return;
    }
    delete chatInput.dataset.prefixTemplate;
    const runtime = el("select-runtime").value;
    const permission = el("select-permission").value;
    const model = el("input-model") ? el("input-model").value.trim() : "";

    el("chat-input").value = "";
    state.userTurnCount = (state.userTurnCount || 0) + 1;
    createMessageCard("user", { text: prompt });
    const aiCard = createMessageCard("assistant", {
      runtime,
      model,
      streaming: true,
      statusText: "施工中...",
    });
    el("btn-send").disabled = true;
    el("btn-abort").hidden = false;
    state.abortController = new AbortController();
    const startedAt = Date.now();

    try {
      const res = await fetch(aiEndpoint("chat/stream"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          runtime,
          permission,
          model,
          session_id: state.sessionId,
          prompt,
          sector: state.activeSector || "blocks",
          target_id: state.activeTargetId || "",
        }),
        signal: state.abortController.signal,
      });

      if (!res.ok) {
        const errBody = await res.json().catch(() => ({}));
        aiCard.waitingEl.hidden = true;
        aiCard.statusEl.textContent = "失败";
        aiCard.errBox.hidden = false;
        aiCard.errBox.textContent = `请求失败 (${res.status})：${formatApiError(errBody, "AI 引擎不可用")}`;
        return;
      }

      await streamChatResponse(res, aiCard, startedAt);
    } catch (err) {
      aiCard.waitingEl.hidden = true;
      if (err.name === "AbortError") {
        aiCard.statusEl.textContent = "已中止";
      } else {
        aiCard.statusEl.textContent = "失败";
        aiCard.errBox.hidden = false;
        aiCard.errBox.textContent = `请求失败：${err.message}`;
      }
    } finally {
      el("btn-send").disabled = false;
      el("btn-abort").hidden = true;
      state.abortController = null;
    }
  });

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
    const m = state.catalog.maps.find((mp) => mp.key === state.currentMapKey) || state.catalog.maps[0] || null;
    const seaLevel = m?.gen?.sea_level ?? m?.sea_level ?? 0;
    const seed = m?.seed ?? 42;
    const ctx = m ? `${m.name}(${m.key}, seed=${seed}, sea_level=${seaLevel})` : "当前地图预设";
    injectAIPrompt(`针对地图预设 ${ctx}，请帮我调整地形参数、出生点或怪物营哨标记：`);
  });
}
