/* 内核演示页：原生 ES module，只调用同源 /api/kernel。 */

const state = {
  runs: [],
  selectedRunId: null,
  selectedTaskId: null,
  snapshot: null,
  replay: null,
  calls: null,
  busy: false,
};

const $ = (id) => document.getElementById(id);

const EVENT_LABELS = {
  "plan.created": "计划创建",
  "task.state": "状态迁移",
  "task.blocked": "任务阻断",
  "task.dispatched": "派发",
  "task.execution_failed": "执行失败",
  "task.retry": "重试",
  "task.failed": "任务失败",
  "task.accepted": "验收通过",
  "task.interrupted": "中断回收",
  "task.technical_recovered": "技术恢复",
  "gate.checked": "质量门",
  "model.call": "模型调用",
  "message.queued": "留言入队",
  "message.applied": "留言应用",
  "message.replied": "留言回复",
  "message.reply_rejected": "回复拒绝",
  "checkpoint.saved": "检查点",
  "decision.selected": "路径选择",
  "join.completed": "汇合完成",
  "run.finished": "运行结束",
  "run.recovered": "运行恢复",
};

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

let toastTimer = null;
function toast(message, bad = false) {
  const box = $("kernel-toast");
  box.textContent = message;
  box.classList.toggle("bad", Boolean(bad));
  box.hidden = false;
  if (toastTimer) window.clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => { box.hidden = true; }, 4200);
}

async function api(path, options = {}) {
  const method = options.method || "GET";
  const init = { method, headers: {} };
  if (options.body !== undefined) {
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(options.body);
  }
  const response = await fetch(path, init);
  let payload = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }
  if (!response.ok) {
    const message = payload?.error?.message || `请求失败（HTTP ${response.status}）`;
    const error = new Error(message);
    error.code = payload?.error?.code;
    throw error;
  }
  return payload;
}

async function action(label, work) {
  if (state.busy) return;
  state.busy = true;
  try {
    return await work();
  } catch (error) {
    toast(`${label}失败：${error.message}`, true);
    return null;
  } finally {
    state.busy = false;
  }
}

function statusClass(status) {
  if (status === "completed") return "completed";
  if (status === "failed") return "failed";
  return "running";
}

function badgeClass(status) {
  if (status === "SUCCEEDED" || status === "completed") return "good";
  if (status === "FAILED" || status === "failed") return "bad";
  if (status === "BLOCKED" || status === "RETRYING") return "warn";
  return "";
}

// ---------------------------------------------------------------- 运行列表

async function loadRuns() {
  try {
    const payload = await api("/api/kernel/runs");
    state.runs = payload.runs || [];
    renderRuns();
    if (!state.selectedRunId && state.runs.length) {
      await selectRun(state.runs[0].run_id);
    }
  } catch (error) {
    $("run-list").replaceChildren(el("p", "kernel-empty", `读取失败：${error.message}`));
  }
}

function renderRuns() {
  const list = $("run-list");
  list.replaceChildren();
  if (!state.runs.length) {
    list.append(el("p", "kernel-empty", "还没有内核运行。点击上方“新建演示运行”。"));
    return;
  }
  for (const run of state.runs) {
    const button = el("button", "kernel-run");
    button.type = "button";
    button.dataset.runId = run.run_id;
    if (run.run_id === state.selectedRunId) button.setAttribute("aria-current", "true");
    const dot = el("span", `kernel-dot ${statusClass(run.status)}`);
    const copy = el("span", "run-copy");
    copy.append(el("strong", null, run.title || run.run_id));
    copy.append(el("small", null,
      `${run.run_id} · ${run.succeeded || 0}/${run.task_count || 0} 任务 · v${run.version}`));
    button.append(dot, copy);
    button.addEventListener("click", () => {
      selectRun(run.run_id).catch((error) => toast(error.message, true));
    });
    list.append(button);
  }
}

// ---------------------------------------------------------------- 读取运行

async function selectRun(runId) {
  const [snapshot, replay, calls] = await Promise.all([
    api(`/api/kernel/runs/${encodeURIComponent(runId)}`),
    api(`/api/kernel/runs/${encodeURIComponent(runId)}/replay`),
    api(`/api/kernel/runs/${encodeURIComponent(runId)}/calls`),
  ]);
  state.selectedRunId = runId;
  state.snapshot = snapshot;
  state.replay = replay;
  state.calls = calls;
  const order = snapshot.plan?.order || [];
  if (!state.selectedTaskId || !snapshot.state.tasks[state.selectedTaskId]) {
    state.selectedTaskId = order.find((id) => {
      const item = snapshot.state.tasks[id];
      return item && ["RUNNING", "REVIEWING", "READY", "FAILED", "BLOCKED"].includes(item.status);
    }) || order[0] || null;
  }
  renderRuns();
  renderRun();
  renderReplay();
  renderEvents();
}

function findPlanTask(taskId) {
  return (state.snapshot?.plan?.tasks || []).find((task) => task.task_id === taskId) || null;
}

function renderRun() {
  const snapshot = state.snapshot;
  if (!snapshot) return;
  const run = snapshot;
  $("run-title").textContent = run.title || run.run_id;
  $("run-meta").textContent =
    `${run.run_id} · ${run.mode} · ${run.plan_version} (r${run.plan_revision}) · ` +
    `运行版本 v${run.version} · ${run.status}`;

  const tasks = snapshot.state.tasks || {};
  const values = Object.values(tasks);
  const count = (status) => values.filter((item) => item.status === status).length;
  const stats = $("run-stats");
  stats.replaceChildren();
  const entries = [
    ["任务", values.length],
    ["通过", count("SUCCEEDED")],
    ["失败", count("FAILED")],
    ["阻断", count("BLOCKED")],
    ["步骤", snapshot.steps || 0],
    ["事件", (snapshot.events || []).length],
  ];
  for (const [label, value] of entries) {
    const chip = el("span", "kernel-stat");
    chip.append(el("strong", null, value), document.createTextNode(` ${label}`));
    stats.append(chip);
  }
  renderTaskList();
  renderTaskDetail();
  renderMessageOptions();
}

function renderTaskList() {
  const snapshot = state.snapshot;
  if (!snapshot) return;
  const list = $("task-list");
  list.replaceChildren();
  const order = snapshot.plan?.order || [];
  if (!order.length) {
    list.append(el("p", "kernel-empty", "计划为空。"));
    return;
  }
  for (const taskId of order) {
    const item = snapshot.state.tasks[taskId];
    const task = findPlanTask(taskId);
    if (!item || !task) continue;
    const button = el("button", "kernel-task");
    button.type = "button";
    button.dataset.taskId = taskId;
    if (taskId === state.selectedTaskId) button.setAttribute("aria-current", "true");
    const copy = el("span", "task-copy");
    const title = el("strong");
    title.append(el("span", "task-id", taskId), document.createTextNode(`  ${task.title}`));
    copy.append(title);
    copy.append(el("small", null,
      `${task.kind}${task.control !== "none" ? ` / ${task.control}` : ""} · ` +
      `依赖 ${task.depends_on.length} · 重试 ${item.retry_count}/${task.retry_budget}`));
    const tail = el("span", "task-tail");
    tail.append(el("span", `kernel-status ${item.status}`, item.status));
    button.append(copy, tail);
    button.addEventListener("click", () => {
      state.selectedTaskId = taskId;
      renderTaskList();
      renderTaskDetail();
    });
    list.append(button);
  }
}

function kvList(entries) {
  const dl = el("dl", "kernel-kv");
  for (const [key, value] of entries) {
    if (value === undefined || value === null || value === "") continue;
    dl.append(el("dt", null, key), el("dd", null, value));
  }
  return dl;
}

function renderTaskDetail() {
  const panel = $("task-detail");
  panel.replaceChildren();
  const snapshot = state.snapshot;
  if (!snapshot || !state.selectedTaskId) {
    panel.append(el("p", "kernel-empty", "选择任务查看依赖、尝试与验收结论。"));
    return;
  }
  const item = snapshot.state.tasks[state.selectedTaskId];
  const task = findPlanTask(state.selectedTaskId);
  if (!item || !task) {
    panel.append(el("p", "kernel-empty", "任务不存在。"));
    return;
  }
  panel.append(el("h3", null, `${task.task_id} · ${task.title}`));
  panel.append(kvList([
    ["状态", item.status],
    ["类型", `${task.kind}${task.control !== "none" ? ` / ${task.control}` : ""}`],
    ["依赖", task.depends_on.join(", ") || "无"],
    ["需求引用", (task.req_refs || []).join(", ") || "无"],
    ["设计引用", (task.design_refs || []).join(", ") || "无"],
    ["规定测试", (task.required_test_ids || []).join(", ") || "无"],
    ["写入范围", (task.write_scope || []).join(", ") || "无"],
    ["重试", `${item.retry_count} / ${task.retry_budget}`],
    ["阻断原因", item.blocked_reason],
    ["最近错误", item.last_error],
  ]));

  if (task.control === "decision" && task.decision) {
    const selected = snapshot.state.selected_paths?.[task.task_id];
    panel.append(el("h3", null, "路径选择"));
    panel.append(kvList([
      ["pass_to", task.decision.pass_to.join(", ")],
      ["fail_to", task.decision.fail_to.join(", ")],
      ["已选择", selected ? `${selected.path} → ${selected.tasks.join(", ")}` : "等待依赖"],
    ]));
  }

  panel.append(el("h3", null, "执行尝试"));
  const attempts = item.attempts || [];
  if (!attempts.length) {
    panel.append(el("p", "kernel-empty", "还没有派发记录。"));
  }
  for (const attempt of attempts.slice().reverse()) {
    const box = el("div", "kernel-attempt");
    box.append(el("strong", null, `${attempt.attempt_id} · ${attempt.status}`));
    box.append(el("p", null,
      `retry=${attempt.retry_count} · messages=${(attempt.message_ids || []).join(", ") || "无"}`));
    if (attempt.error) box.append(el("p", null, `错误：${attempt.error.code} ${attempt.error.message}`));
    if (attempt.review) appendReview(box, attempt.review);
    panel.append(box);
  }

  if (item.review && !attempts.some((attempt) => attempt.review)) {
    panel.append(el("h3", null, "质量门"));
    appendReview(panel, item.review);
  }
}

function appendReview(container, review) {
  const badge = el("span", `badge ${badgeClass(review.decision === "ACCEPT" ? "SUCCEEDED" : "FAILED")}`,
    review.decision);
  const line = el("p");
  line.append(badge, document.createTextNode(
    ` reviewed ${String(review.reviewed_sha256 || "").slice(0, 12)}`));
  container.append(line);
  for (const finding of review.findings || []) {
    const node = el("div", `kernel-finding${finding.blocking ? " blocking" : ""}`,
      `${finding.blocking ? "阻断" : "提示"} · ${finding.id} · ${finding.message}`);
    container.append(node);
  }
}

function renderMessageOptions() {
  const select = $("message-task");
  select.replaceChildren();
  const snapshot = state.snapshot;
  if (!snapshot) return;
  const order = snapshot.plan?.order || [];
  const eligible = order.filter((taskId) => {
    const status = snapshot.state.tasks[taskId]?.status;
    return ["READY", "WAITING_DEPENDENCY", "RETRYING"].includes(status);
  });
  const choices = eligible.length ? eligible : order;
  for (const taskId of choices) {
    const task = findPlanTask(taskId);
    const status = snapshot.state.tasks[taskId]?.status;
    const option = el("option", null, `${taskId} · ${task?.title || ""} [${status}]`);
    option.value = taskId;
    select.append(option);
  }
  if (!order.length) {
    const option = el("option", null, "没有任务");
    option.value = "";
    select.append(option);
  }
}

// ---------------------------------------------------------------- 回放 / 事件

function renderReplay() {
  const replay = state.replay;
  const box = $("replay-summary");
  const badge = $("replay-badge");
  box.replaceChildren();
  if (!replay) {
    box.append(el("p", "kernel-empty", "尚未读取回放。"));
    return;
  }
  const rebuilt = replay.replay || {};
  const observation = replay.observation || {};
  badge.textContent = rebuilt.matches ? "一致" : "有差异";
  badge.className = `badge ${rebuilt.matches ? "good" : "bad"}`;
  box.append(kvList([
    ["缺口", (rebuilt.gaps || []).length ? (rebuilt.gaps || []).join(", ") : "无"],
    ["事件", `${rebuilt.events || 0} 条，应用状态 ${rebuilt.applied_state_events || 0} 条`],
    ["重算", rebuilt.matches ? "逐任务与快照一致" : `${(rebuilt.mismatches || []).length} 项不一致`],
    ["调用", `${replay.calls?.length || 0} 次，累计 ${observation.total_duration_ms || 0} ms`],
    ["用量", `输入 ${observation.total_input_tokens || 0} / 输出 ${observation.total_output_tokens || 0} tokens`],
    ["重试", Object.keys(observation.retries || {}).length
      ? Object.entries(observation.retries).map(([key, value]) => `${key}×${value}`).join(", ")
      : "无"],
    ["失败/阻断", Object.keys(observation.failures || {}).length
      ? Object.entries(observation.failures).map(([key, value]) => `${key}=${value}`).join(", ")
      : "无"],
  ]));
}

function eventSummary(event) {
  const payload = event.payload || {};
  if (event.type === "task.state") {
    return `${payload.from || "?"} → ${payload.to || "?"}${payload.reason ? ` · ${payload.reason}` : ""}`;
  }
  if (event.type === "gate.checked") {
    return `${payload.decision}${(payload.blocking || []).length ? ` · ${(payload.blocking || []).join(", ")}` : ""}`;
  }
  if (event.type === "model.call") {
    return `${payload.model || "model"} · ${payload.duration_ms || 0} ms`;
  }
  if (event.type === "task.retry" || event.type === "task.failed") {
    return `${payload.retry_count ?? "?"}/${payload.retry_budget ?? "?"} · ${payload.reason || ""}`;
  }
  if (event.type === "decision.selected") {
    return `${payload.decision} → ${(payload.selected_path || []).join(", ")}`;
  }
  if (event.type === "message.queued" || event.type === "message.applied" ||
      event.type === "message.replied" || event.type === "message.reply_rejected") {
    return `${payload.message_id || ""}${payload.attempt_id ? ` · ${payload.attempt_id}` : ""}`;
  }
  if (event.type === "checkpoint.saved") {
    return `${payload.checkpoint_id || ""} · ${payload.label || ""}`;
  }
  if (event.type === "run.finished") {
    return `${payload.status} · ${payload.steps ?? 0} 步`;
  }
  if (event.type === "task.dispatched") {
    return `${payload.attempt_id || ""} · ${String(payload.input_hash || "").slice(0, 10)}`;
  }
  const keys = Object.keys(payload).slice(0, 3);
  if (!keys.length) return "";
  return keys.map((key) => `${key}=${String(payload[key])}`).join(" · ");
}

function renderEvents() {
  const list = $("event-list");
  list.replaceChildren();
  const events = state.snapshot?.events || [];
  if (!events.length) {
    list.append(el("li", null, "没有事件。"));
    return;
  }
  for (const event of events.slice(-90).reverse()) {
    const item = el("li");
    item.append(el("span", "seq", `#${event.seq}`));
    item.append(el("span", "type", EVENT_LABELS[event.type] || event.type));
    item.append(el("span", "payload", eventSummary(event)));
    list.append(item);
  }
}

// ---------------------------------------------------------------- 操作

async function createRun() {
  const mode = $("mode-select").value;
  const snapshot = await action("新建运行", () => api("/api/kernel/runs", {
    method: "POST",
    body: { title: "内核单步演示", mode },
  }));
  if (!snapshot) return;
  toast(`已创建 ${snapshot.run_id}（${snapshot.mode}），可单步推进或一键运行。`);
  state.selectedTaskId = null;
  await loadRuns();
  await selectRun(snapshot.run_id);
}

async function createDemo() {
  const mode = $("mode-select").value;
  const snapshot = await action("新建演示运行", () => api("/api/kernel/demo", {
    method: "POST",
    body: { mode, max_steps: 200 },
  }));
  if (!snapshot) return;
  toast(`已创建并跑完 ${snapshot.run_id}：${snapshot.status}，${snapshot.steps} 步。`);
  state.selectedTaskId = null;
  await loadRuns();
  await selectRun(snapshot.run_id);
}

async function stepRun() {
  if (!state.selectedRunId) return toast("请先选择运行。", true);
  const snapshot = await action("单步推进", () => api(
    `/api/kernel/runs/${encodeURIComponent(state.selectedRunId)}/step`,
    { method: "POST", body: {} },
  ));
  if (snapshot) {
    await loadRuns();
    await selectRun(snapshot.run_id);
  }
}

async function runAll() {
  if (!state.selectedRunId) return toast("请先选择运行。", true);
  const snapshot = await action("一键运行", () => api(
    `/api/kernel/runs/${encodeURIComponent(state.selectedRunId)}/run`,
    { method: "POST", body: { max_steps: 200 } },
  ));
  if (snapshot) {
    toast(`运行 ${snapshot.run_id} 结束：${snapshot.status}（${snapshot.steps} 步）。`);
    await loadRuns();
    await selectRun(snapshot.run_id);
  }
}

async function recoverRun() {
  if (!state.selectedRunId) return toast("请先选择运行。", true);
  const snapshot = await action("中断恢复", () => api(
    `/api/kernel/runs/${encodeURIComponent(state.selectedRunId)}/recover`,
    { method: "POST", body: {} },
  ));
  if (snapshot) {
    toast("已回收中断尝试，任务重新排队，重试预算不变。");
    await loadRuns();
    await selectRun(snapshot.run_id);
  }
}

async function sendMessage(event) {
  event.preventDefault();
  if (!state.selectedRunId) return toast("请先选择运行。", true);
  const taskId = $("message-task").value;
  const content = $("message-content").value.trim();
  if (!taskId || !content) return toast("请选择任务并填写留言。", true);
  const result = await action("留言入队", () => api(
    `/api/kernel/runs/${encodeURIComponent(state.selectedRunId)}/messages`,
    { method: "POST", body: { task_id: taskId, content, role: "host" } },
  ));
  if (result) {
    $("message-content").value = "";
    toast(`留言 ${result.message_id} 已入队到 ${taskId}，将在派发时进入请求。`);
    await selectRun(state.selectedRunId);
  }
}

async function runDiscussion() {
  const data = await action("讨论演示", () => api("/api/kernel/discussion/demo", {
    method: "POST",
    body: { idea: "为校园二手交易做一个可追溯的小程序闭环。" },
  }));
  if (!data) return;
  renderDiscussion(data);
  toast(`讨论完成：${data.stage}，R1 ${data.r1.r1_sha256.slice(0, 12)}。`);
}

async function runVerify() {
  $("verify-body").replaceChildren(el("p", "kernel-empty", "正在执行 11 项检查…"));
  $("verify-badge").textContent = "运行中";
  $("verify-badge").className = "badge";
  const report = await action("契约验证", () => api("/api/kernel/verify"));
  if (!report) {
    $("verify-badge").textContent = "失败";
    $("verify-badge").className = "badge bad";
    return;
  }
  renderVerification(report);
  toast(`验证完成：${report.passed}/${report.total} 项通过。`, !report.ok);
}

// ---------------------------------------------------------------- 讨论渲染

function renderDiscussion(data) {
  const box = $("discussion-body");
  box.replaceChildren();
  const badge = $("discussion-badge");
  badge.textContent = data.stage || "完成";
  badge.className = "badge good";

  const stageRow = el("div", "kernel-stage-list");
  const seen = [];
  for (const item of data.stages || []) {
    const label = item.round ? `${item.stage}#${item.round}` : item.stage;
    if (seen.includes(label)) continue;
    seen.push(label);
    stageRow.append(el("span", "kernel-stage", label));
  }
  box.append(stageRow);

  const summary = el("div", "kernel-section");
  summary.append(el("h3", null, "收敛判断"));
  const table = el("table", "kernel-table");
  const head = el("tr");
  for (const name of ["轮次", "通过", "有条件", "依据"]) head.append(el("th", null, name));
  table.append(head);
  for (const item of data.consensus_history || []) {
    const row = el("tr");
    row.append(
      el("td", null, item.round),
      el("td", null, item.passed ? "是" : "否"),
      el("td", null, item.conditional ? "是" : "否"),
      el("td", null, item.evidence),
    );
    table.append(row);
  }
  summary.append(table);
  box.append(summary);

  const baseline = el("div", "kernel-section");
  baseline.append(el("h3", null, "版本基线"));
  const r1 = data.r1 || {};
  baseline.append(el("code", "kernel-code",
    `R1 ${r1.r1_sha256 || ""}\n设计基线 ${data.design_baseline?.sha256 || ""}`));
  baseline.append(kvList([
    ["需求", `${(r1.requirements || []).length} 条，签核 ${(r1.signoffs || []).length} 席`],
    ["结构审查", data.structural_review?.passed ? `通过（${(data.structural_review.findings || []).length} 条发现）` : "未通过"],
    ["语义复审", data.semantic_review?.passed ? "四角色通过" : "未通过"],
    ["剩余异议", (data.objections || []).filter((item) => item.open).map((item) => item.objection_id).join(", ") || "无"],
  ]));
  box.append(baseline);

  const objections = el("div", "kernel-section");
  objections.append(el("h3", null, "异议复核"));
  const table2 = el("table", "kernel-table");
  const head2 = el("tr");
  for (const name of ["编号", "提出者", "分类", "严重度", "状态", "复核理由"]) head2.append(el("th", null, name));
  table2.append(head2);
  for (const item of data.objections || []) {
    const row = el("tr");
    row.append(
      el("td", null, item.objection_id),
      el("td", null, item.role),
      el("td", null, item.category),
      el("td", null, item.severity),
      el("td", null, item.open ? "开放" : "已关闭"),
      el("td", null, item.resolution?.reason || ""),
    );
    table2.append(row);
  }
  objections.append(table2);
  box.append(objections);
}

// ---------------------------------------------------------------- 验证渲染

function renderVerification(report) {
  const box = $("verify-body");
  const badge = $("verify-badge");
  badge.textContent = `${report.passed}/${report.total}`;
  badge.className = `badge ${report.ok ? "good" : "bad"}`;
  box.replaceChildren();
  box.append(el("p", "kernel-meta",
    `版本 ${report.version} · 耗时 ${report.duration_ms} ms · 结果 ${report.ok ? "全部通过" : "存在失败"}`));
  for (const check of report.checks) {
    const row = el("div", `kernel-check${check.passed ? "" : " failed"}`);
    row.append(el("span", "check-mark", check.passed ? "通过" : "失败"));
    const copy = el("div");
    copy.append(el("strong", null, `${check.id} ${check.title}`));
    if (check.detail) copy.append(el("p", null, check.detail));
    if (check.error) copy.append(el("p", "error", check.error));
    row.append(copy);
    box.append(row);
  }
}

// ---------------------------------------------------------------- 绑定

$("refresh-runs").addEventListener("click", () => loadRuns());
$("create-run").addEventListener("click", () => createRun());
$("create-demo").addEventListener("click", () => createDemo());
$("step-run").addEventListener("click", () => stepRun());
$("run-all").addEventListener("click", () => runAll());
$("recover-run").addEventListener("click", () => recoverRun());
$("discussion-demo").addEventListener("click", () => runDiscussion());
$("run-verify").addEventListener("click", () => runVerify());
$("message-form").addEventListener("submit", sendMessage);

loadRuns();
