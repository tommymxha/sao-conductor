/* SAO 대시보드 — Kanban 보드 + SSE 실시간 진행상황 */
const COLUMNS = [
  ["triage", "Triage"], ["todo", "Todo"], ["ready", "Ready"], ["running", "Running"],
  ["review", "Review"], ["blocked", "Blocked"], ["done", "Done"],
];
const state = { board: null, agents: [], selected: null, detail: null };

// 백엔드 기준점. Cloudflare Pages 배포 시 web/config.js 의 apiBase 로 지정
const API_BASE = (window.SAO_CONFIG && window.SAO_CONFIG.apiBase) || "";
const $ = (s) => document.querySelector(s);
const el = (tag, cls, html) => {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (html !== undefined) n.innerHTML = html;
  return n;
};

/* ── 데이터 로드 ─────────────────────────────── */
async function loadBoard() {
  const r = await fetch(API_BASE + "/api/board");
  state.board = await r.json();
  render();
}

async function loadAgents() {
  const r = await fetch(API_BASE + "/api/agents");
  state.agents = await r.json();
  renderAgents();
  renderPicker();
}

async function loadTask(id) {
  const r = await fetch(API_BASE + "/api/tasks/" + id);
  state.detail = await r.json();
  state.selected = id;
  renderDetail();
  render();
}

/* ── 렌더 ─────────────────────────────── */
function render() {
  const b = state.board;
  if (!b) return;
  const tasks = b.tasks || [];
  const byStatus = {};
  COLUMNS.forEach(([k]) => (byStatus[k] = []));
  tasks.forEach((t) => (byStatus[t.status] ||= []).push(t));

  const board = $("#board");
  board.innerHTML = "";
  COLUMNS.forEach(([key, label]) => {
    const col = el("div", "col");
    const head = el("div", "colhead");
    head.innerHTML = "<b>" + label + "</b><span>" + (byStatus[key] || []).length + "</span>";
    const body = el("div", "colbody");
    (byStatus[key] || []).forEach((t) => body.appendChild(taskCard(t)));
    col.appendChild(head);
    col.appendChild(body);
    board.appendChild(col);
  });

  const running = tasks.filter((t) => t.status === "running").length;
  const done = tasks.filter((t) => t.status === "done").length;
  const avg = tasks.length
    ? Math.round(tasks.reduce((s, t) => s + (t.progress || 0), 0) / tasks.length)
    : 0;
  $("#stat-running").textContent = running;
  $("#stat-done").textContent = done;
  $("#stat-progress").textContent = avg + "%";
  $("#stat-agents").textContent = state.agents.length;
  $("#board-count").textContent = tasks.length + "개 태스크";
}

function taskCard(t) {
  const c = el("div", "task" + (state.selected === t.id ? " sel" : ""));
  const p = Math.round(t.progress || 0);
  c.innerHTML =
    '<div class="tt">' + esc(t.title) + "</div>" +
    '<div class="tid">' + t.id + "</div>" +
    '<div class="tmeta"><span class="agentchip">' + esc(t.agent_id || "미배정") + "</span>" +
    "<span>" + p + "% · 시도 " + (t.attempts || 0) + "</span></div>" +
    '<div class="pbar' + (t.status === "blocked" ? " warn" : "") + '"><i style="width:' + p + '%"></i></div>' +
    (t.error ? '<div class="err">' + esc(String(t.error).slice(0, 120)) + "</div>" : "") +
    (t.progress_note ? '<div class="err" style="color:#93a4b8">' + esc(String(t.progress_note).slice(0, 100)) + "</div>" : "");
  c.onclick = () => loadTask(t.id);
  return c;
}

function renderAgents() {
  const wrap = $("#agent-list");
  wrap.innerHTML = "";
  state.agents.forEach((a) => {
    const n = el("div", "agent");
    const accounts = a.accounts || [];
    const quota = accounts.length ? accounts[0] : null;
    const q = quota && quota.quota_total ? Math.max(0, Math.round((quota.quota_remaining / quota.quota_total) * 100)) : null;
    n.innerHTML =
      '<div class="row1"><span class="name">' + esc(a.display || a.id) + "</span>" +
      '<span class="kind">' + a.kind + "</span></div>" +
      '<div class="meta"><span>rpm ' + a.rpm + "</span><span>" + esc(a.model || a.command || "") + "</span></div>" +
      '<div class="chips">' +
      (a.capabilities || []).map((c) => '<span class="chip">' + c + "</span>").join("") +
      (a.self_hosted ? '<span class="chip self">self_hosted</span>' : "") +
      (a.policy || []).map((p) => '<span class="chip">↺ ' + p + "</span>").join("") +
      "</div>" +
      (q !== null ? '<div class="qbar"><i style="width:' + q + '%"></i></div>' : "");
    wrap.appendChild(n);
  });
}

function renderPicker() {
  const p = $("#agent-picker");
  p.innerHTML = "";
  state.agents.forEach((a) => {
    const l = el("label");
    l.innerHTML = '<input type="checkbox" value="' + a.id + '">' + esc(a.display || a.id);
    p.appendChild(l);
  });
}

function renderDetail() {
  const d = state.detail;
  const box = $("#task-detail");
  if (!d) {
    box.innerHTML = '<p class="muted">보드의 카드를 클릭하면 진행 상황, 코멘트, 이벤트 로그를 볼 수 있습니다.</p>';
    return;
  }
  const t = d.task;
  const p = Math.round(t.progress || 0);
  box.innerHTML =
    '<div class="dt-title">' + esc(t.title) + "</div>" +
    '<div class="tid">' + t.id + "</div>" +
    '<div class="pbar' + (t.status === "blocked" ? " warn" : "") + '"><i style="width:' + p + '%"></i></div>' +
    '<dl class="kv">' +
    "<dt>상태</dt><dd>" + t.status + "</dd>" +
    "<dt>에이전트</dt><dd>" + esc(t.agent_id || "-") + "</dd>" +
    "<dt>진행률</dt><dd>" + p + "% (ETA " + Math.round(t.eta_seconds || 0) + "초)</dd>" +
    "<dt>시도</dt><dd>" + (t.attempts || 0) + " / " + (t.max_attempts || 0) + "</dd>" +
    "<dt>모드</dt><dd>" + esc(t.mode || "-") + "</dd>" +
    "<dt>선행</dt><dd>" + ((t.parents || []).join(", ") || "-") + "</dd>" +
    (t.error ? "<dt>오류</dt><dd style='color:#fca5a5'>" + esc(String(t.error).slice(0, 300)) + "</dd>" : "") +
    "</dl>" +
    (t.result ? "<h3>결과</h3><div class='result'>" + esc(t.result) + "</div>" : "") +
    "<h3>코멘트 (" + d.comments.length + ")</h3>" +
    (d.comments.map((c) => "<div class='cmt'><b>" + esc(c.author) + "</b><span>" + esc(c.body) + "</span></div>").join("") ||
      "<p class='muted'>코멘트 없음</p>") +
    '<div class="commentbox"><textarea id="cmt-body" placeholder="진행 상황 / 지시 입력 (카드에 남고 다음 스폰의 컨텍스트에 포함됩니다)"></textarea>' +
    '<button id="cmt-send">남김</button></div>';

  const send = document.getElementById("cmt-send");
  if (send) {
    send.onclick = async () => {
      const body = document.getElementById("cmt-body").value.trim();
      if (!body) return;
      await fetch(API_BASE + "/api/tasks/" + t.id + "/comment", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ body, author: "user" }),
      });
      loadTask(t.id);
    };
  }
}

/* ── 이벤트 스트림 ─────────────────────────────── */
let refreshTimer = null;
function scheduleRefresh() {
  clearTimeout(refreshTimer);
  refreshTimer = setTimeout(loadBoard, 300);
}

function connect() {
  const es = new EventSource(API_BASE + "/api/events/stream");
  const conn = $("#conn");
  es.onopen = () => { conn.classList.add("on"); conn.querySelector("span").textContent = "실시간 연결"; };
  es.onerror = () => { conn.classList.remove("on"); conn.querySelector("span").textContent = "재연결 중"; };
  es.onmessage = (e) => {
    let ev;
    try { ev = JSON.parse(e.data); } catch { return; }
    appendEvent(ev);
    if (ev.type === "task.progress" && ev.task_id) {
      const card = document.querySelector('.task .tid') && null;
      scheduleRefresh();
    } else {
      scheduleRefresh();
    }
  };
}

function appendEvent(ev) {
  const ul = $("#events");
  const li = el("li");
  const t = new Date((ev.ts || 0) * 1000).toLocaleTimeString("ko-KR", { hour12: false });
  const extra = ev.task_id || ev.run_id || "";
  li.innerHTML = "<b>" + t + "</b> " + esc(ev.type) + " " + esc(String(extra)) +
    (ev.text ? " — " + esc(String(ev.text).slice(0, 90)) : "") +
    (ev.reason ? " — " + esc(String(ev.reason).slice(0, 90)) : "") +
    (ev.detail ? " — " + esc(String(ev.detail).slice(0, 90)) : "");
  ul.prepend(li);
  while (ul.children.length > 80) ul.removeChild(ul.lastChild);
}

function esc(s) {
  return String(s === undefined || s === null ? "" : s)
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}

/* ── 액션 ─────────────────────────────── */
$("#run-btn").onclick = async () => {
  const goal = $("#goal").value.trim();
  if (!goal) { $("#run-msg").textContent = "목표를 입력하세요."; return; }
  const agents = [...document.querySelectorAll("#agent-picker input:checked")].map((i) => i.value);
  const policy = $("#policy").value;
  const body = { goal, mode: $("#mode").value, agents: agents.length ? agents : null };
  if (policy) body.policy = [policy];
  $("#run-btn").disabled = true;
  $("#run-msg").textContent = "실행 중...";
  try {
    const r = await fetch(API_BASE + "/api/runs", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
    const j = await r.json();
    $("#run-msg").textContent = "run " + j.run_id + " · 태스크 " + (j.tasks || []).length + "개 생성";
    loadBoard();
  } catch (e) {
    $("#run-msg").textContent = "실행 실패: " + e;
  } finally {
    $("#run-btn").disabled = false;
  }
};

$("#a-add").onclick = async () => {
  const payload = {
    id: $("#a-id").value.trim(),
    kind: $("#a-kind").value,
    display: $("#a-display").value.trim() || $("#a-id").value.trim(),
    base_url: $("#a-base").value.trim() || null,
    model: $("#a-model").value.trim() || null,
    api_key_env: $("#a-keyenv").value.trim() || null,
    command: $("#a-command").value.trim() || null,
    capabilities: $("#a-caps").value.split(",").map((s) => s.trim()).filter(Boolean),
    self_hosted: $("#a-self").checked,
  };
  if (!payload.id) return;
  const r = await fetch(API_BASE + "/api/agents", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
  });
  if (r.ok) { loadAgents(); }
};

loadBoard();
loadAgents();
connect();
setInterval(loadBoard, 8000);
