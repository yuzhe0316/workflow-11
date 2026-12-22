import {createShell, settingsViews, isSettings} from './shell.js';
import {createDesk} from './desk.js';
import {showVersions,versionBar,deliveryLabel} from './versions.js';
import {teamPage, project, icon, renderChrome, studioPage, mountStudio, selectTask,
        seats, stanceLabels, verdictLabels, discussionRounds, requirementTrail, reportMarkdown} from './insights.js';

const phases = [
  ['S0', '想法提出', 'N01–N03'], ['S1', '多体讨论', 'N04–N11'],
  ['S2', '建设方案', 'N12'], ['S3', '多方评价', 'N13'],
  ['S4', '需求规格', 'N14'], ['S5', '需求签收', 'N15'], ['DEV', '实现与交付', 'DEV'],
];

// 图二的 10 节点白盒研发流水线。id 与后端节点 id 一致，code 用于事件日志。
const whiteboxNodes = [
  ['intake', 'WB01', '需求录入', 'product'],
  ['meeting', 'WB02', '多角色需求会议', 'meeting'],
  ['spec', 'WB03', '设计规格', 'architect'],
  ['planning', 'WB04', '任务编排', 'pm'],
  ['design_review', 'WB05', '前置设计评审', 'review'],
  ['coding', 'WB06', '编码与单元自测', 'coding'],
  ['api_test', 'WB07', '自动化接口测试', 'test'],
  ['e2e_test', 'WB08', '端到端集成验收', 'test'],
  ['review', 'WB09', '质量审查与返修', 'review'],
  ['release', 'WB10', 'ZIP 封存复验', 'release'],
];
const whiteboxById = new Map(whiteboxNodes.map(node => [node[0], node]));
const whiteboxByCode = new Map(whiteboxNodes.map(node => [node[1], node]));

const extraViews = {agents:'Agent 接入',roles:'Agent 角色',services:'API 服务',mcp:'MCP 工具',journal:'项目档案'};
import {qualityPage, checkpoint} from './quality.js';
import {verification} from './verification.js';
import {monitor, elapsed, receiptChanged} from './monitor.js';
import {diagnosis} from './diagnosis.js';
import {nodeResult,openMarket,exportHandoffs,canExportHandoffs,reportFor} from './showcase.js';
import {activityBoard,tickLanes} from './activity.js';
import {fullWarning} from './composer.js';

const views = {
  quality: '质量验收',
  ...extraViews, ...settingsViews, home:'首页',
  team: '协作台', dag: '任务网络', workflow: '执行详情', discussion: '需求与讨论', trace: '观测与复盘',
  report: '实施报告', delivery: '需求与交付',
};

const statusLabels = {
  ready: '待推进', running: '进行中', waiting_human: '可确认或交给 AI', blocked: '待处理',
  paused: '已暂停', completed: '已完成', failed: '失败', cancelled: '已取消',
  pending: '未开始', planned: '未开始', current: '进行中', active: '进行中',
  done: '已完成', success: '已完成', passed: '通过', open: '待处理', resolved: '已处理',
  submitted: '已提交', sealed: '已封存', skipped: '已跳过', deferred: '待验证', not_started: '未开始',
};

const nodeTitles = {
  N01: '整理想法', N02: '定题确认', N03: '派单与简报冻结', N04: '独立提案',
  N05: '观点归类', N06: '交叉质询', N07: '反例与风险', N08: '分歧分流',
  N09: '价值取舍', N10: '归纳候选方向', N11: '收敛门禁', N12: '编写建设方案',
  N13: '方案评价', N14: '形成需求规格', N15: '最终需求签收', 'DEV-C': '编码',
  'DEV-T': '测试', 'DEV-R': '评审', 'DEV-A': '交付验收',
};

const roleNames = {
  product: '产品 Agent', user: '用户 Agent', tech: '技术 Agent', technical: '技术 Agent',
  technology: '技术 Agent',
  challenger: '质疑 Agent', recorder: '记录 Agent', organizer: '编排 Agent', host: '主持人',
  coding: '编码 Agent', testing: '测试 Agent', review: '评审 Agent', reviewer: '评审 Agent',
  evidence: '证据 Agent', evaluation: '评价 Agent', requirements: '需求 Agent',
  analyst: '需求分析 Agent', architect: '架构 Agent', data: '数据模型 Agent', api: '接口 Agent',
  ux: '交互 Agent', pm: 'PM Agent', scheduler: '排期 Agent', estimator: '估算 Agent',
  risk_manager: '风险经理 Agent', test_lead: '测试负责人 Agent', chair: '主席 Agent',
  backend: '后端编码 Agent', frontend: 'CLI 编码 Agent', qa: '测试编码 Agent',
  api_tester: '接口测试 Agent', verifier: '校验 Agent', e2e_runner: 'E2E 执行 Agent',
  acceptance: '验收分析 Agent', packager: '打包 Agent', manifest: '清单 Agent',
  meeting: '会议 Agent', release: '发布 Agent', security: '安全 Agent',
};

const actions = {
  advance: '只推进下一步', approve: '确认当前事项', return: '退回修订',
  run_guided: '推进到下一次确认', run_auto: '交给 AI 自动推进', delegate: '这一步交给 AI',
  auto_continue: '跳过人工确认，自动完成后续步骤',
  check_browser:'运行浏览器验收', set_budget:'调整本轮请求上限', acknowledge_pending:'确认已核对回执',
  run_all: '推进至下一关卡或完成', step: '推进下一节点', retry: '重试当前节点',
  resume_automation: '从断点继续',
  pause_after_step: '本步结束后暂停',
  select_candidate: '选择方案', edit_requirement: '保存草案修改',
  resolve_objection: '提交异议处置', pause: '暂停运行', resume: '继续运行', cancel: '结束运行',
  reject: '拒绝通过', request_changes: '请求修订', deliver: '确认交付',
};

const state = {
  info: null, runs: [], run: null, replay: null, selectedEvent: null, eventFilter: 'all',
  traceStage: 'all', traceQuery: '', traceLimit: 30, seat: 'product', discussionRound: null,
  view: 'workflow', busy: false, loaded: false, error: '', action: null, actionVersion: null, toastTimer: null,
  report: null, reportError: '',
  wbNode: null, wbDetail: null, wbTab: 'logs', wbLoading: false,
  // 时间轴：缩放倍数、聚焦的事件序号、是否展开 Agent 区间、渲染后是否要把聚焦事件滚到中间。
  wbZoom: 1, wbFocusEvent: null, wbShowAgents: false, wbFocusPending: false,
};
const backgroundActions = new Set(['run_auto', 'run_guided', 'resume_automation']);

const root = document.querySelector('#main');
window.setInterval(()=>{
  if(!document.hidden)tickLanes(root);
  if (!document.hidden) for (const el of root.querySelectorAll('[data-request-start]'))
    el.textContent=elapsed(el.dataset.requestStart);
},1000);
const navigation = document.querySelector('#navigation');
const runList = document.querySelector('#run-list');
const actionDialog = document.querySelector('#action-dialog');
const actionForm = document.querySelector('#action-form');
const localTime = new Intl.DateTimeFormat('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit' });
const number = new Intl.NumberFormat('zh-CN');

const escape = value => String(value ?? '').replace(/[&<>"']/g, char => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
})[char]);

function array(value) { return Array.isArray(value) ? value : []; }
function statusText(status) { return statusLabels[status] || String(status || '—'); }
function isWhitebox(run) { return run?.flow === 'whitebox'; }
function phaseName(stage) {
  const whitebox = whiteboxById.get(stage);
  if (whitebox) return whitebox[2];
  return phases.find(([id]) => id === stage)?.[1] || stage || '—';
}
function nodeName(node) {
  const whitebox = whiteboxByCode.get(node);
  if (whitebox) return whitebox[2];
  return nodeTitles[node] || node || '—';
}
function roleName(role) { return roleNames[role] || role || '未标记角色'; }
const tierNames = { economy: '轻量模型', balanced: '常规模型', strong: '推理模型' };
const difficultyNames = { low: '简单', medium: '中等', high: '复杂' };
function date(value) {
  if (!value) return '—';
  const time = new Date(value);
  return Number.isNaN(time.getTime()) ? String(value) : localTime.format(time);
}
/** 时间戳转毫秒数；无法解析时返回 null，供时间轴做区间计算。 */
function parseTime(value) {
  if (!value) return null;
  const time = new Date(value).getTime();
  return Number.isNaN(time) ? null : time;
}
/** 时长按量级选单位：毫秒 / 秒 / 分秒，避免一排 0.01 s 看不出差别。 */
function durationText(ms) {
  if (ms == null || Number.isNaN(ms)) return '—';
  const value = Math.max(0, Math.round(ms));
  if (value < 1000) return `${number.format(value)} ms`;
  if (value < 60000) return `${(value / 1000).toFixed(2)} s`;
  const minutes = Math.floor(value / 60000);
  const seconds = Math.round((value % 60000) / 1000);
  return `${minutes} 分 ${seconds} 秒`;
}
function bytesText(size) {
  const value = Number(size || 0);
  if (!value) return '0 字节';
  if (value < 1024) return `${number.format(value)} 字节`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
  return `${(value / 1024 / 1024).toFixed(2)} MB`;
}

function statusTone(status) {
  if (['done', 'completed', 'success', 'passed', 'resolved', 'submitted'].includes(status)) return 'good';
  if (['waiting_human', 'blocked', 'paused', 'open'].includes(status)) return 'warn';
  if (['failed', 'cancelled'].includes(status)) return 'bad';
  return ['running', 'current', 'active'].includes(status) ? 'info' : '';
}

function badge(content, tone = '') { return `<span class="badge ${tone}">${escape(content)}</span>`; }
function statusBadge(status) {
  const tone=statusTone(status);
  return badge(statusText(status),tone==='info'?'running':tone);
}
function runStatusBadge(run) {
  if (run.pause_requested) return badge('正在收尾', 'warn');
  return run.automatic_active ? badge('后台执行中', 'running') : statusBadge(run.status);
}
function blank(message) { return `<div class="empty"><p>${escape(message)}</p></div>`; }
function panel(title, body, suffix = '') {
  return `<section class="panel"><header class="panel-head"><h2>${escape(title)}</h2>${suffix}</header>${body}</section>`;
}
function details(entries) {
  return `<dl class="detail-grid">${entries.map(([label, value]) => `<dt>${escape(label)}</dt><dd>${escape(value ?? '—')}</dd>`).join('')}</dl>`;
}
function structured(value) { return `<pre>${escape(JSON.stringify(value, null, 2))}</pre>`; }
function showObject(value) {
  if (typeof value === 'string') return `<p class="artifact-content">${escape(value)}</p>`;
  return value === undefined || value === null ? blank('暂无内容。') : structured(value);
}

function eventDetails(value) {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return showObject(value);
  return `<dl class="detail-grid">${Object.entries(value).map(([key, field]) => {
    if (field && typeof field === 'object') return `<dt>${escape(key)}</dt><dd>${structured(field)}</dd>`;
    return `<dt>${escape(key)}</dt><dd>${escape(field ?? '—')}</dd>`;
  }).join('')}</dl>`;
}

function actionSet(run) {
  return new Set(array(run?.allowed_actions).map(action => typeof action === 'string' ? action : action?.action));
}

function unwrap(payload) { return payload?.run || payload; }
function apiRun(id) { return `/api/runs/${encodeURIComponent(id)}`; }

async function api(path, options = {}) {
  const response = await fetch(path, { cache: 'no-store', ...options, headers: {
    Accept: 'application/json', ...(options.body && { 'Content-Type': 'application/json' }), ...options.headers,
  } });
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    const message = payload?.error?.message || payload?.message || `请求未完成（HTTP ${response.status}）`;
    throw Object.assign(new Error(message), { status: response.status, code: payload?.error?.code });
  }
  if (payload === null) throw new Error('服务没有返回可读取的记录。');
  return payload;
}

function toast(message) {
  const box = document.querySelector('#toast');
  box.textContent = message;
  box.hidden = false;
  window.clearTimeout(state.toastTimer);
  state.toastTimer = window.setTimeout(() => { box.hidden = true; }, 3800);
}

function readView() {
  const value = window.location.hash.slice(1);
  return Object.hasOwn(views, value) ? value : 'home';
}

function switchView(name, {questionNode,agentTask,agentDriver,openProvider,chooseDefault} = {}) {
  if (!Object.hasOwn(views, name)) return;
  if(state.loaded&&!state.run&&!isSettings(name)&&name!=='home'){
    window.history.replaceState(null,'','#'+state.view);
    document.getElementById('project-current').click();
    return;
  }
  if(state.busy&&name==='home'){
    toast('请等当前操作结束后再返回首页。');
    window.history.replaceState(null,'','#'+state.view);
    return;
  }
  shell.beforeSwitch(name);
  if(name==='home'&&state.loaded){
    ++runSelection;
    state.run=null;
    state.replay=null;
    sessionStorage.removeItem('workflow-run');
    observeActiveRun();
  }
  state.view = name;
  if (window.location.hash !== `#${name}`) window.history.replaceState(null, '', `#${name}`);
  render({questionNode,agentTask,agentDriver,openProvider,chooseDefault});
  // 切到实施报告时自动生成一次，省得再点按钮——报告是只读的，多算一次没副作用。
  if (name==='workflow' && isWhitebox(state.run) && state.wbNode && !state.wbDetail && !state.wbLoading && !state.replay) {
    queueMicrotask(()=>{ if(state.view==='workflow' && !state.wbLoading && !state.wbDetail) loadWhiteboxNode(state.wbNode); });
  }
  if (name === 'report' && !state.report && !state.busy) {
    const current = state.replay?.run || state.run;
    if (current) loadReport(current.id);
  }
  root.focus({ preventScroll: true });
  window.scrollTo({ top: 0, behavior: 'instant' });
}

function syncRun(run) {
  if (state.run?.id !== run.id) {
    Object.assign(state, {traceStage:'all', traceQuery:'', traceLimit:30, eventFilter:'all', selectedEvent:null,
      seat:'product', discussionRound:null, wbNode:null, wbDetail:null, wbTab:'logs', wbLoading:false,
      report:null, reportError:'', wbZoom:1, wbFocusEvent:null, wbShowAgents:false, wbFocusPending:false});
  }
  if (state.run?.id === run.id && state.run.version > run.version) return;
  shell.observe(run,state.run);
  state.run = run;
  if(run.lineage){
    for(const item of state.runs){
      if(item.lineage?.project===run.lineage.project)item.lineage.head=run.lineage.head;
    }
  }
  if (run.flow === 'whitebox' && (!state.wbNode || state.wbDetail?.run_id !== run.id)) {
    state.wbNode = run.stage || run.phases?.[0]?.id || 'intake';
  }
  window.sessionStorage.setItem('workflow-run', run.id);
  const existing = state.runs.findIndex(item => item.id === run.id);
  if (existing >= 0) state.runs.splice(existing, 1, run);
  else state.runs.unshift(run);
  state.runs.sort((a, b) => String(b.updated_at || b.created_at || '').localeCompare(String(a.updated_at || a.created_at || '')));
  observeActiveRun();
}

let refreshTimer;
let observationGeneration = 0;
function observeActiveRun() {
  window.clearTimeout(refreshTimer);
  const generation = ++observationGeneration;
  const current = state.run;
  if (state.busy || !current) return;
  const active = current.automatic_active || current.status === 'running';
  refreshTimer = window.setTimeout(async () => {
    try {
      const path = active ? apiRun(current.id) : '/api/runs';
      const snapshot = await api(path);
      if (generation !== observationGeneration || state.busy) return;
      if (!active) {
        state.runs = array(snapshot.runs);
        renderSide();
        const summary = state.runs.find(run => run.id === current.id);
        if (!summary || (summary.version <= current.version && summary.lineage?.head===current.lineage?.head)) { observeActiveRun(); return; }
      }
      const fresh = active ? unwrap(snapshot) : unwrap(await api(apiRun(current.id)));
      if (generation !== observationGeneration || state.busy) return;
      if (fresh.version > current.version || fresh.lineage?.head!==current.lineage?.head ||
          fresh.automatic_active!==current.automatic_active || fresh.status!==current.status ||
          receiptChanged(current.budget,fresh.budget) ||
          Boolean(fresh.pause_requested) !== Boolean(current.pause_requested)) {
        syncRun(fresh);
        if (!state.replay) renderLive();
      } else {
        if(fresh.budget && !state.replay && state.view==='team'){
          current.budget=fresh.budget;
          const clock=root.querySelector('[data-total-seconds]');
          if(clock)clock.textContent=Math.round(fresh.budget.elapsed_seconds).toLocaleString('zh-CN');
        }
        observeActiveRun();
      }
    } catch {
      if (generation === observationGeneration) observeActiveRun();
    }
  }, document.hidden ? 5000 : active ? 950 : 4500);
}
document.addEventListener('visibilitychange', observeActiveRun);

function showProvider() {
  const label = document.querySelector('#desk-mode');
  const provider = state.info?.provider;
  const name = typeof provider === 'string' ? provider : provider?.name || provider?.id;
  label.classList.toggle('offline', !name && state.loaded);
  let text;
  if (state.info?.offline) text = '已离线';
  else if (state.loaded && shell.connected()) text = '模型已配置';
  else if (/mock|simulat|demo/i.test(name || '')) text = '待接入模型';
  else if (/deepseek|real|live|api|compatible/i.test(name || '')) text = '模型已配置';
  else if (name) text = name;
  else text = state.loaded ? '服务未连接' : '连接中';
  label.innerHTML = `<i aria-hidden="true"></i>${escape(text)}`;
  label.title = name ? `模型来源：${name}` : '';
}

function renderSide() {
  document.getElementById('desk-crumb').textContent=views[state.view]||'';
  shell.renderRail();
  navigation.querySelector('[data-view=quality]').hidden = !isWhitebox(state.run);
  const more=document.getElementById('mobile-views');
  more.value=['trace','report','delivery'].includes(state.view)?state.view:'';
  more.previousElementSibling.textContent=more.value?more.selectedOptions[0].textContent:'更多';
  more.parentElement.classList.toggle('selected',!!more.value);
  for (const button of navigation.querySelectorAll('button[data-view]')) {
    if (button.dataset.view === state.view) button.setAttribute('aria-current', 'page');
    else button.removeAttribute('aria-current');
  }
  const query = document.querySelector('#run-search').value.trim().toLocaleLowerCase();
  const matches = query ? state.runs.filter(run => [run.title, run.id].some(v => String(v || '').toLocaleLowerCase().includes(query))) : state.runs.slice(0, 40);
  const focusedRun = runList.contains(document.activeElement) ? document.activeElement.dataset.run : null;
  runList.innerHTML = matches.length ? matches.map(run => {
    const current = run.id === state.run?.id;
    const running = run.automatic_active || run.status === 'running';
    const tone = statusTone(run.status);
    // 每一项带一个删除按钮：hover 时出现，不挤占标题空间。
    return `<div class="run-item" data-current="${current}">`
      + `<button class="run-entry" data-run="${escape(run.id)}" aria-current="${current}" title="${escape(run.title || run.id)}" ${state.busy ? 'disabled' : ''}>`
      + `<span class="entry-dot ${running ? 'entry-active' : tone === 'good' ? 'completed' : tone === 'warn' ? 'waiting_human' : tone === 'bad' ? 'failed' : ''}" aria-hidden="true"></span>`
      + `<span class="entry-title">${escape(run.title || run.id)}</span>${running ? '<small class="entry-live">执行中</small>' : ''}</button>`
      + `<button type="button" class="run-delete" data-delete-run="${escape(run.id)}" data-delete-title="${escape(run.title || run.id)}" title="删除这次运行" aria-label="删除 ${escape(run.title || run.id)}" ${state.busy ? 'disabled' : ''}>×</button>`
      + `</div>`;
  }).join('') : `<p class="sidebar-empty">${query ? '没有匹配的运行' : state.loaded ? '暂无运行' : '正在读取运行记录'}</p>`;
  if (focusedRun) runList.querySelector(`[data-run="${CSS.escape(focusedRun)}"]`)?.focus({preventScroll:true});
  const current = state.replay?.run || state.run;
  renderChrome(state.view==='home'||isSettings(state.view)?null:current,state);
  showProvider();
}

function runTitle(run, title = run.title || '工作流总览') {
  return `<header class="title-bar"><div><div class="eyebrow">${state.view === 'workflow' ? '运行概览' : escape(run.title || '当前运行')}</div><h1>${escape(title)}</h1></div>`
    + `<div class="title-meta">${runStatusBadge(run)}${badge(`快照 v${run.version ?? '—'}`)}</div></header>`;
}

function journey(run) {
  const phases = array(run?.phases);
  const outputs = ['需求基线','共识与决议','接口契约与验收条件','依赖图与关键路径','测试计划与风险清单','源码与单测结果','接口测试报告','端到端验证记录','补丁与回归证据','冷启动与校验和'];
  const custom = run?.variant==='custom';
  if (run?.variant==='rest') outputs.splice(3,7,'接口与事务分工','数据与权限约束','API · SQLite','接口与并发回归','独立 HTTP 复验','逐项证据核对','解压冷启动');
  if (run?.variant==='resource') outputs.splice(3,7,'接口、页面与数据分工','占用与取消规则','前端 · API · SQLite','接口与并发回归','双用户交互','逐项证据核对','解压冷启动');
  if (run?.variant==='finance') outputs.splice(3,7,'接口、页面与数据分工','角色与金额约束','前端 · API · SQLite','接口与并发回归','Edge 实测与对账','独立证据复核','解压冷启动');
  if (custom) outputs.splice(3,7,'文件分工与实现建议','编码约束','HTML · CSS · JS','静态检查结果','手动验收清单','修复与复审记录','ZIP 完整性');
  const seats = {1:['产品','架构','质疑'],4:['测试','风险','设计'],8:['产品','技术','安全']};
  if (!run || run.multi_execution) Object.assign(seats, {
    3:['拆解','排期','估算'], 5:custom?['结构','样式','交互']:['核心','入口','测试'],
    6:custom?['页面','语法']:['契约','边界'], 7:custom?['流程','边界']:['场景','验收']
  });
  if (run?.variant==='rest') Object.assign(seats,{5:['接口','数据'],6:['事务','并发'],7:['权限','独立复验']});
  if (run?.variant==='resource') Object.assign(seats,{5:['界面','样式','接口'],6:['事务','并发'],7:['占用','取消']});
  if (run?.variant==='finance') Object.assign(seats,{5:['前端','后端','测试'],6:['预算','并发'],7:['报销','对账']});
  function branches(i) {
    if (!seats[i]) return '';
    const fork = '<svg viewBox="0 0 120 12" preserveAspectRatio="none" aria-hidden="true"><path d="M60 0V12 M20 12V9Q20 5 24 5H96Q100 5 100 9V12" fill="none" stroke="currentColor"/></svg>';
    if (i===5 && custom) return '<span class="fix-loop">结构 → 样式 + 交互</span>';
    if (seats[i].length===2) return `<span class="review-fork"><span class="seats pair">${seats[i].map(name=>'<i>'+name+'</i>').join('')}</span></span>`;
    return `<span class="review-fork">${fork}<span class="seats">${seats[i].map(name=>'<i>'+name+'</i>').join('')}</span>${fork}</span>`;
  }
  function step(i) {
    const [id,code,label] = whiteboxNodes[i];
    const phase = phases[i];
    const waiting = run?.waiting?.node === id;
    const active = run?.node === code && phase?.status !== 'completed' && run?.status !== 'cancelled';
    const gate = run?.review_policy === 'strict' && [4,8].includes(i);
    const status = waiting ? '等待放行' : run?.nodes[i]?.inherited_from ? '已复用' :
      active && run.status === 'ready' ? '下一步' : statusText(phase?.status);
    const tag = run ? 'button' : 'div';
    const attr = run ? `type="button" data-wb-node="${id}" aria-pressed="${state.wbNode===id}"` : '';
    return `<${tag} class="route-step ${waiting?'hold':flowTone(phase?.status)} ${active?'current':''}" ${attr}>
      <small>${code}${run?`<span>${escape(status)}</span>`:''}</small>
      <strong>${escape(phase?.label || label)}</strong>
      ${branches(i)}
      ${i===8?'<span class="fix-loop">↻ 返修 → 原席复验</span>':''}
      <em>${outputs[i]}</em>${gate?'<b>◇ 人工放行</b>':''}</${tag}>`;
  }
  function heading(start,end,title,mode) {
    const done = phases.slice(start,end).filter(p=>p.status==='completed').length;
    return `<header><b>${title}</b><span>${mode}</span><small>${run?done+' / ':''}${end-start} 节点</small></header>`;
  }
  const finish = run?.package?.verified && run.delivery_status!=='invalid'
    ? `<a class="route-end" href="${apiRun(run.id)}/package" download>✓ 下载 ZIP <small>${bytesText(run.package.size)}</small></a>`
    : '<div class="route-end">交付项目 <small>ZIP 源码包</small></div>';
  const spec = array(run?.artifacts).find(a=>a.node==='spec' && a.filename==='spec.json');
  return `<div class="journey ${run?'live':''}">
    <section class="route-stage">${heading(0,3,'01　需求与方案','多 Agent · 并行')}
    <div class="design-path">${step(0)}${step(1)}${step(2)}</div></section>
    <div class="handover"><b>↓　${spec?'规格已冻结':'设计交接'}</b>
    ${spec?`<button type="button" class="text-button" data-wb-open-node="spec" data-wb-tab="artifacts">spec.json · ${escape(spec.sha256.slice(0,12))} ↗</button>`:'需求基线 · 接口契约 · 验收条件'}
    ${run?.source_id?`<small>复用自 ${escape(run.source_id)}</small>`:''}
    ${spec && !run.lineage && !state.replay && !run.replay?`<button class="button button-small" type="button" data-fork ${state.busy?'disabled':''}>基于此方案迭代 ↗</button>`:''}</div>
    <section class="route-stage">${heading(3,10,'02　编排与交付','多 Agent · 分组协作')}
    <div class="build-path">${[3,4,5,6,7,8,9].map(step).join('')}${finish}</div></section>
    </div>`;
}

function allPhaseCards(run) {
  const known = new Map(array(run.phases).map(phase => [phase.id, phase]));
  return `<section class="phase-panel panel" aria-label="阶段轨迹"><header class="panel-head"><h2>阶段轨迹</h2>${badge(`${phaseName(run.stage)} · ${run.node || '—'}`, 'info')}</header><div class="phase-rail">${phases.map(([id, label, nodes]) => {
    const record = known.get(id);
    const current = id === run.stage;
    const done = ['done','completed','passed','complete','success'].includes(record?.status);
    return `<button type="button" class="phase-card ${current ? 'current' : done ? 'done' : ''}" data-trace-stage="${id}" title="查看本阶段的运行记录" ${current ? 'aria-current="step"' : ''}>`
      + `<span class="phase-id">${id} · ${nodes}</span><strong>${escape(record?.label || label)}</strong><small>${escape(current ? statusText(run.status) : done ? '已通过' : record?.status ? statusText(record.status) : '未开始')} ↗</small></button>`;
  }).join('')}</div></section>`;
}

/* ---------- 白盒 10 节点轨迹与节点检视器 ---------- */

function wbStatusTone(status) {
  if (status === 'completed') return 'done';
  if (status === 'running') return 'active';
  if (status === 'failed') return 'failed';
  return '';
}

function flowTone(status) {
  if (status === 'completed') return 'done';
  if (status === 'failed') return 'failed';
  if (status === 'running') return 'active';
  if (status === 'waiting_human') return 'warn';
  return 'pending';
}

/* ---------- 流程图：Router → 区块 → 节点 → ZIP 交付 ---------- */

function whiteboxFlowchart(run) {
  if (run.executor_id) return panel('全流程图', journey(run));
  const phases = array(run.phases);
  if (!phases.length) return '';
  const byId = new Map(phases.map(item => [item.id, item]));
  const nodesById = new Map(array(run.nodes).map(item => [item.id, item]));
  const blocks = array((run.orchestration || {}).blocks);
  const router = (run.orchestration || {}).router || {};
  const strict = run.review_policy === 'strict';
  const pkg = run.package || {};
  const layout = [
    { id: 'requirement', label: '需求发现', nodes: ['intake', 'meeting', 'spec'] },
    { id: 'planning', label: '计划治理', nodes: ['planning', 'design_review'] },
    { id: 'delivery', label: '实现验证', nodes: ['coding', 'api_test', 'e2e_test'] },
    { id: 'assurance', label: '审查发布', nodes: ['review', 'release'] },
  ];

  const nodeCard = nodeId => {
    const phase = byId.get(nodeId) || {};
    const node = nodesById.get(nodeId) || {};
    const start = parseTime(node.started_at);
    const end = parseTime(node.finished_at);
    const duration = start != null && end != null ? durationText(end - start) : '';
    const artifacts = array(node.artifact_ids).length;
    const selected = state.wbNode === nodeId;
    const human = strict && (nodeId === 'design_review' || nodeId === 'review');
    const meta = [`${phase.agent_count ?? array(node.agent_ids).length} Agent`];
    if (artifacts) meta.push(`${artifacts} 产物`);

    return `<button type="button" class="wf-node ${flowTone(phase.status)} ${selected ? 'selected' : ''}" data-wb-node="${escape(nodeId)}" aria-pressed="${selected}" title="查看 ${escape(phase.label || nodeId)} 的日志、产出、提示词与报告">`
      + `<span class="wf-node-top"><span class="wf-code">${escape(phase.code || nodeId)}</span><span class="wf-status"><span class="wf-dot" aria-hidden="true"></span>${escape(statusText(phase.status))}</span></span>`
      + `<strong>${escape(phase.label || nodeId)}</strong>`
      + `<small class="wf-metrics">${meta.map(part=>`<span>${escape(part)}</span>`).join('')}</small>
        ${duration?`<small class="wf-time">耗时 ${escape(duration)}</small>`:''}`
      + `${human ? '<span class="wf-human">人工关卡</span>' : ''}</button>`;
  };

  const lanes = layout.map((block, index) => {
    const meta = blocks.find(item => item.id === block.id) || {};
    const tone = flowTone(meta.status);
    const cards = block.nodes.map(nodeCard).join('');
    return `${index ? '<div class="wf-link" aria-hidden="true"><span>交接单</span></div>' : ''}`
      + `<section class="wf-lane ${tone}">`
      + `<header class="wf-lane-head"><span class="wf-lane-index">区块 ${index + 1}</span><strong>${escape(meta.label || block.label)}</strong>`
      + `<small>${escape(meta.lead || '区块主控')}</small></header>`
      + `<div class="wf-lane-nodes">${cards}</div>`
      + `<footer class="wf-lane-foot">${escape(meta.handoff || meta.mission || '')}</footer>`
      + `</section>`;
  }).join('');

  const pkgTone = pkg.verified ? 'done' : 'pending';
  const delivery = `<div class="wf-link" aria-hidden="true"><span>封存</span></div>`
    + `<section class="wf-lane wf-delivery ${pkgTone}">`
    + `<header class="wf-lane-head"><span class="wf-lane-index">交付</span><strong>ZIP 封存交付</strong><small>${pkg.verified ? '冷启动 + 持久化已复验' : '等待封存复验'}</small></header>`
    + `<div class="wf-lane-nodes"><div class="wf-node static ${pkgTone}"><span class="wf-node-top"><span class="wf-code">dist/</span><span class="wf-status"><span class="wf-dot" aria-hidden="true"></span>${pkg.verified?'已复验':'待复验'}</span></span>`
    + `<strong>${escape(pkg.filename || '尚未生成交付包')}</strong><small>${pkg.size == null ? '运行到 WB10 后生成' : `${number.format(pkg.size)} 字节 · ${number.format(pkg.file_count || 0)} 个文件`}</small></div></div>`
    + `<footer class="wf-lane-foot">${pkg.sha256 ? `SHA-256 ${escape(String(pkg.sha256).slice(0, 16))}…` : '封存后给出校验和与冷启动结果'}</footer>`
    + `</section>`;

  return panel('白盒流程全景图', `<div class="wf">
      <div class="wf-router"><span class="wf-router-mark" aria-hidden="true">${icon('graph')}</span><div><strong>${escape(router.label || '总控 Router')}</strong><small>${escape(router.strategy || 'Router → 区块主控 → 节点 Agent')}</small></div>${strict ? badge('两处可人工确认', 'warn') : badge('自动门禁', 'good')}</div>
      <div class="wf-lanes">${lanes}${delivery}</div>
      <div class="wf-legend"><span><i class="lg done"></i>已完成</span><span><i class="lg active"></i>执行中</span><span><i class="lg warn"></i>等待人工</span><span><i class="lg failed"></i>失败</span><span><i class="lg pending"></i>未开始</span><em>点击任一节点可检视它的日志、产出、提示词与报告</em></div>
    </div>`, badge(`${phases.length} 节点 · ${blocks.length} 区块`, 'info'));
}

/* ---------- 中间产出与最终交付物 ---------- */

function whiteboxOutputs(run) {
  const artifacts = array(run.artifacts);
  const nodes = array(run.nodes);
  const order = nodes.length ? nodes.map(node => node.id) : whiteboxNodes.map(node => node[0]);
  const groups = order.map(nodeId => ({
    nodeId,
    meta: whiteboxById.get(nodeId) || [nodeId, nodeId, nodeId],
    items: artifacts.filter(item => item.node === nodeId),
  })).filter(group => group.items.length);
  const totalSize = artifacts.reduce((sum, item) => sum + Number(item.size || 0), 0);
  const body = groups.length ? groups.map(group => `<section class="wo-group">
      <header><span class="wf-code">${escape(group.meta[1])}</span><strong>${escape(group.meta[2])}</strong><small>${group.items.length} 份 · ${bytesText(group.items.reduce((sum, item) => sum + Number(item.size || 0), 0))}</small></header>
      <ul>${group.items.map(item => `<li><button type="button" class="wo-item" data-wb-open-node="${escape(group.nodeId)}" data-wb-tab="artifacts" title="在节点检视器中查看这份产出">
        <span class="wo-kind">${escape(item.kind || 'artifact')}</span>
        <span class="wo-main"><strong>${escape(item.title || item.filename || item.id)}</strong><small>${escape(item.filename || '')}${item.sha256 ? ` · SHA-256 ${escape(String(item.sha256).slice(0, 12))}…` : ''}</small></span>
        <span class="wo-size">${bytesText(item.size)}</span>
      </button></li>`).join('')}</ul>
    </section>`).join('') : blank('这条运行还没有登记产物。推进节点后，每个节点的中间产出会出现在这里。');
  return panel('中间产出', `<p class="wo-lead">每个节点的产物都带文件名、大小与 SHA-256，点击可回到节点检视器查看原文。</p>${body}`,
    badge(`${artifacts.length} 份 · ${bytesText(totalSize)}`, 'info'));
}

function whiteboxDeliverables(run) {
  if(run.delivery_status==='invalid')return panel('交付包已失效',blank('文件与封存记录不一致，请恢复原始 ZIP 后再验证。'));
  const pkg = run.package;
  const trace = (run.traceability || {}).summary || {};
  const cold = (pkg || {}).cold_start || {};
  const persistence = cold.persistence || {};
  const manifest = String((pkg || {}).manifest || '').split('\n').map(line => line.trim()).filter(Boolean)
    .map(line => { const [sha, ...rest] = line.split(/\s+/); return { sha, path: rest.join(' ') }; });
  const files = manifest.length ? `<details class="artifact" data-fold="delivery-manifest"><summary>包内文件清单<small>${manifest.length} 个文件 · SHA-256 逐项登记</small></summary>
      <ul class="wd-files">${manifest.map(item => `<li><code>${escape(item.path)}</code><span>${escape(String(item.sha || '').slice(0, 16))}…</span></li>`).join('')}</ul></details>` : '';
  const coldOutput = cold.output ? `<details class="artifact" data-fold="delivery-coldstart"><summary>冷启动复验输出<small>${escape(String(cold.tests ?? '—'))} 个用例 · ${escape(String(persistence.commands ?? 0))} 次独立 CLI 调用</small></summary><pre class="wb-pre">${escape(cold.output)}</pre></details>` : '';
  const checks = [
    ['ZIP 已生成', Boolean(pkg), pkg ? `${bytesText(pkg.size)} · ${number.format(pkg.file_count || 0)} 个文件` : '运行到 WB10 后生成'],
    ['校验和一致', Boolean(pkg?.verified), pkg?.sha256 ? `SHA-256 ${String(pkg.sha256).slice(0, 16)}…` : '待封存'],
    ['冷启动复验', Boolean(cold.passed), cold.passed ? `${cold.tests ?? '—'} 个用例通过` : '待执行'],
    ['跨进程持久化', Boolean(persistence.passed), persistence.passed ? `${persistence.commands ?? 0} 次独立 CLI 调用后数据仍在` : '待执行'],
    ['追溯矩阵闭合', Boolean(trace.package_verified), trace.requirements ? `${trace.verified ?? 0} / ${trace.requirements} 条需求已闭合` : '待生成'],
  ];
  if (run.variant==='custom') checks.splice(2,3,
    ['静态检查', run.phases[6].status==='completed','核对 DOM 入口与脚本语法'],
    ['三席源码复审',run.review?.verdict==='pass',run.review?.summary || '等待审查'],
    ['浏览器验收',run.delivery_status==='verified',run.browser_evidence?.summary || (trace.browser_probes
      ? `${trace.browser_probes} 条交互用例待运行。按交付包内 solution/README.md 独立验收`
      : '审阅后打开 solution/index.html，按 README 手动验证')]);
  if(['rest','resource'].includes(run.variant)) checks.splice(3,1,[run.variant==='rest'?'独立 HTTP 复验':'双用户浏览器复验',!!pkg?.cold_probe?.passed,pkg?.cold_probe?.summary||'待解压复验']);
  if(run.variant==='finance') checks.splice(3,1,['审批与数据持久化',!!run.test_summary?.api?.passed,run.test_summary?.api?.passed?'已检查预算、并发和重新启动后的记录':'待执行']);
  const list = checks.map(([label, passed, detail]) => `<li class="${passed ? 'ok' : 'wait'}"><span class="wd-mark" aria-hidden="true">${passed ? '✓' : '·'}</span><div><strong>${escape(label)}</strong><small>${escape(detail)}</small></div></li>`).join('');
  const tools = pkg ? `<div class="wd-tools">
      <a class="button button-small" href="${apiRun(run.id)}/package" download>下载 ZIP ↗</a>
      <a class="button button-small button-secondary" href="${apiRun(run.id)}/traceability" download="traceability.json">追溯矩阵 JSON ↓</a>
      <a class="button button-small button-secondary" href="${apiRun(run.id)}/receipt" download="receipt.json">交付回执 JSON ↓</a>
    </div>` : '';
  return panel(run.delivery_status==='preview'?'预览交付物':'最终交付物', `<div class="wd">${list ? `<ul class="wd-checks">${list}</ul>` : ''}${tools}${files}${coldOutput}</div>`,
    badge(pkg?.verified ? '可核对交付' : '待封存', pkg?.verified ? 'good' : 'warn'));
}

/* ---------- 执行时间轴：区间条 + 事件点 ---------- */

const TIMELINE_ZOOMS = [1, 2, 4, 8];
// 事件点按语义分组，每组一行；只记录时间点的事件用圆点表示。
const timelineEventGroups = [
  ['门禁判定', /gate\.checked/],
  ['区块交接', /decision\.automatic/],
  ['人工确认', /human\.|decision\.manual/],
  ['异议与处置', /objection\./],
  ['交付与封存', /package|release|run\.completed/],
];
const timelineEventTone = type => {
  if (/failed|absent|timeout|exceeded|blocked/.test(type)) return 'bad';
  if (/human|objection/.test(type)) return 'warn';
  if (/gate|decision/.test(type)) return 'gate';
  if (/completed|package|release/.test(type)) return 'ok';
  return '';
};

/** 峰值并行：扫描所有区间的起止点，取同时在跑的最大数量。 */
function peakParallel(spans) {
  const marks = [];
  for (const span of spans) {
    if (span.start == null || span.end == null) continue;
    marks.push([span.start, 1], [span.end, -1]);
  }
  marks.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  let current = 0;
  let peak = 0;
  for (const [, delta] of marks) { current += delta; peak = Math.max(peak, current); }
  return peak;
}

function whiteboxTimeline(run) {
  const nodes = array(run.nodes);
  const events = array(run.events);
  const now = Date.now();
  const nodeSpans = nodes.filter(node => parseTime(node.started_at) != null).map(node => {
    const start = parseTime(node.started_at);
    const finished = parseTime(node.finished_at);
    return {
      id: node.id, kind: 'node', label: `${node.code} ${node.title}`, role: node.role_label || roleName(node.role),
      start, end: finished ?? (node.status === 'running' ? now : start),
      open: finished == null, status: node.status, attempt: node.attempt || 1,
      agents: run.phases.find(p=>p.id===node.id)?.agent_count ?? 0, artifacts: array(node.artifact_ids).length,
    };
  });
  const agentSpans = array(run.agent_runs).filter(agent => parseTime(agent.started_at) != null).map(agent => {
    const start = parseTime(agent.started_at);
    const finished = parseTime(agent.finished_at);
    return {
      id: agent.id, kind: 'agent', node: agent.node, label: agent.label || roleName(agent.role),
      role: agent.layer === 'review' ? '评审席' : agent.layer === 'execution' ? '项目执行' : agent.layer === 'lead' ? '区块主控' : '节点 Agent',
      start, end: finished ?? (agent.status === 'running' ? now : start + Number(agent.duration_ms || 0)),
      open: finished == null, status: agent.status, attempt: 1,
    };
  });
  const starts = [...nodeSpans, ...agentSpans].map(span => span.start).filter(value => value != null);
  const eventTimes = events.map(event => parseTime(event.timestamp)).filter(value => value != null);
  if (!starts.length && !eventTimes.length) return '';
  const origin = Math.min(...starts, ...eventTimes);
  const horizon = Math.max(...[...nodeSpans, ...agentSpans].map(span => span.end ?? span.start), ...eventTimes, origin + 1);
  const total = Math.max(1, horizon - origin);
  const at = value => `${Math.max(0, Math.min(100, ((value - origin) / total) * 100)).toFixed(3)}%`;
  const width = (start, end) => `${Math.max(0.6, Math.min(100, ((end - start) / total) * 100)).toFixed(3)}%`;

  const ticks = [0, 0.25, 0.5, 0.75, 1].map(ratio => `<span style="left:${ratio * 100}%">${durationText(total * ratio)}</span>`).join('');
  const row = span => {
    const tone = span.status === 'completed' ? 'done' : span.status === 'failed' ? 'failed' : span.status === 'running' ? 'active' : 'pending';
    const selected = span.kind === 'node' && state.wbNode === span.id;
    const meta = span.kind === 'node'
      ? `${span.role} · ${span.agents} Agent · ${span.artifacts} 产物`
      : `${span.role} · ${whiteboxById.get(span.node)?.[1] || span.node || ''}`;
    const duration = durationText(span.end - span.start);
    const attrs = span.kind === 'node'
      ? `data-wb-node="${escape(span.id)}"`
      : `data-wb-open-node="${escape(span.node || '')}"`;
    return `<div class="tl-row ${span.kind} ${selected ? 'selected' : ''}">
      <button type="button" class="tl-label" ${attrs} title="${escape(span.label)}">
        <strong>${escape(span.label)}${span.attempt > 1 ? ` · 第 ${span.attempt} 次尝试` : ''}</strong>
        <small>${escape(meta)}</small>
      </button>
      <div class="tl-track"><button type="button" class="tl-bar ${tone} ${span.open ? 'open' : ''}" ${attrs} style="left:${at(span.start)};width:${width(span.start, span.end)}" title="${escape(`${span.label} · ${duration} · 点击查看节点`)}" aria-label="${escape(`${span.label} · ${duration}`)}"></button></div>
      <span class="tl-duration">${escape(duration)}</span>
    </div>`;
  };

  const agentRows = state.wbShowAgents ? agentSpans.map(row).join('') : '';
  const eventRows = timelineEventGroups.map(([label, pattern]) => {
    const matched = events.filter(event => pattern.test(String(event.type || '')) && parseTime(event.timestamp) != null);
    if (!matched.length) return '';
    const dots = matched.map(event => {
      const time = parseTime(event.timestamp);
      const focused = String(event.seq) === String(state.wbFocusEvent);
      return `<button type="button" class="tl-dot ${timelineEventTone(String(event.type || ''))} ${focused ? 'focused' : ''}" data-tl-event="${escape(event.seq)}" style="left:${at(time)}" title="#${escape(event.seq)} · ${escape(event.title || event.type)} · ${escape(date(event.timestamp))}" aria-label="事件 #${escape(event.seq)} ${escape(event.title || event.type)}"></button>`;
    }).join('');
    return `<div class="tl-row event"><div class="tl-label static"><strong>${escape(label)}</strong><small>${matched.length} 个时间点</small></div><div class="tl-track">${dots}</div><span class="tl-duration">${escape(date(matched.at(-1).timestamp))}</span></div>`;
  }).join('');

  const peak = peakParallel(state.wbShowAgents ? agentSpans : nodeSpans);
  const focusEvent = events.find(event => String(event.seq) === String(state.wbFocusEvent));
  const zoomIndex = Math.max(0, TIMELINE_ZOOMS.indexOf(state.wbZoom));
  const tools = `<div class="tl-tools">
      ${focusEvent ? `<span class="tl-focus">已缩放至事件 #${escape(focusEvent.seq)} · ${escape(clip(focusEvent.title || focusEvent.type, 18))}<button type="button" data-tl-clear aria-label="取消聚焦">×</button></span><button type="button" class="text-button" data-go="trace">打开运行记录 ↗</button>` : ''}
      <button type="button" class="tl-toggle ${state.wbShowAgents ? 'on' : ''}" data-tl-agents aria-pressed="${state.wbShowAgents}">Agent 区间</button>
      <span class="tl-zoom" role="group" aria-label="时间轴缩放">
        <button type="button" data-tl-zoom="-1" aria-label="缩小" ${zoomIndex === 0 ? 'disabled' : ''}>−</button>
        <span>${TIMELINE_ZOOMS[zoomIndex]}×</span>
        <button type="button" data-tl-zoom="1" aria-label="放大" ${zoomIndex === TIMELINE_ZOOMS.length - 1 ? 'disabled' : ''}>＋</button>
      </span>
    </div>`;

  return `<section class="panel tl-panel" aria-label="执行时间轴">
    <header class="panel-head"><div><h2>执行时间轴</h2><p class="wb-sub">区间条是有起止证据的执行，圆点是只记录时间点的事件；总时长 ${escape(durationText(total))}，峰值并行 ${peak}</p></div>${tools}</header>
    <div class="tl-scroll"><div class="tl-canvas" style="--tl-zoom:${TIMELINE_ZOOMS[zoomIndex]}">
      <div class="tl-axis"><span class="tl-label static">从开始到结束</span><div class="tl-track">${ticks}</div><span class="tl-duration"></span></div>
      ${nodeSpans.map(row).join('')}
      ${agentRows ? `<div class="tl-divider"><span>Agent 区间 · ${agentSpans.length} 段</span></div>${agentRows}` : ''}
      ${eventRows ? `<div class="tl-divider"><span>事件时间点</span></div>${eventRows}` : ''}
    </div></div>
    <p class="muted-text">点击区间可打开对应节点检视器；点击圆点可定位事件，再点「打开运行记录」查看该事件的完整上下文。</p>
  </section>`;
}

function verificationFlow(run) {
  const summary = (run.traceability || {}).summary || {};
  const tests = run.test_summary || {};
  const testCount = Object.values(tests).reduce((total, item) => total + Number(item?.tests || 0), 0);
  const pkg = run.package || {};
  const steps = [
    ['需求', summary.requirements ?? array((run.spec || {}).requirements).length],
    ['任务', summary.tasks ?? array(run.work_plan).length],
    run.variant === 'custom' ? ['交互用例', summary.browser_probes ?? run.browser_plan?.probes?.length ?? '—'] : ['测试', testCount],
    ['检查', summary.checks ?? array(run.checks).length],
    ['产物', summary.artifacts ?? array(run.artifacts).length],
    ['事件', summary.events ?? array(run.events).length],
    ['回执', pkg.verified ? '已封存' : '待生成'],
  ];
  const nodes = steps.map(([label, value], index) => `${index ? '<i class="wb-verify-arrow" aria-hidden="true">→</i>' : ''}<div class="wb-verify-step"><span>${escape(label)}</span><strong>${escape(String(value))}</strong></div>`).join('');
  return panel('验证与追溯链路', `<div class="wb-verify-flow">${nodes}</div>
    <p class="muted-text">点击节点查看产物与检查记录。按需 Web 项目还需在浏览器中验收。</p>`,
  badge(summary.verified ? `${summary.verified}/${summary.requirements} ${run.variant==='custom' ? '条静态通过' : '条闭合'}` : '待复验', summary.verified && summary.verified === summary.requirements ? 'good' : 'warn'));
}

function whiteboxRail(run) {
  const phases = array(run.phases);
  const done = phases.filter(phase => phase.status === 'completed').length;
  return `<section class="wb-panel panel" aria-label="白盒 10 节点轨迹">
    <header class="panel-head"><div><h2>白盒研发流水线</h2><p class="wb-sub">多席设计 · 项目实现 · 多席审查 · 全部产物可检视</p></div>
    <div class="wb-progress"><span>${done} / ${phases.length} 节点</span><div class="wb-progress-track"><i style="width:${phases.length ? Math.round(done / phases.length * 100) : 0}%"></i></div></div></header>
    <div class="wb-rail">${phases.map((phase, index) => {
      const current = phase.id === run.stage && phase.status !== 'completed';
      const selected = phase.id === state.wbNode;
      return `<button type="button" class="wb-node ${wbStatusTone(phase.status)} ${current ? 'current' : ''} ${selected ? 'selected' : ''}" data-wb-node="${escape(phase.id)}" aria-pressed="${selected}" title="查看 ${escape(phase.label)} 的日志、产出、提示词与报告">
        <span class="wb-node-top"><span class="wb-code">${escape(phase.code || '')}</span><span class="wb-dot" aria-hidden="true"></span></span>
        <strong>${escape(phase.label)}</strong>
        <small>${escape(statusText(phase.status))} · ${escape(String(phase.agent_count ?? 0))} Agent</small>
        <span class="wb-open">检视 ↗</span>
      </button>`;
    }).join('')}</div>
  </section>`;
}

function wbEventLine(event) {
  return `<li class="wb-event"><span class="wb-event-seq">#${escape(event.seq)}</span><span class="wb-event-main"><strong>${escape(event.title || event.type)}</strong><small>${escape(event.type)} · ${escape(date(event.timestamp))}</small></span></li>`;
}

function stepNavigation(run, id) {
  const i = run.phases.findIndex(p=>p.id===id);
  const previous = run.phases[i-1], next = run.phases[i+1];
  const items = array(run.artifacts).filter(a=>a.node===id);
  const link = (p,text) => p ? `<button type="button" class="text-button" data-wb-node="${escape(p.id)}">${text}</button>` : '';
  return `<div class="step-guide"><nav>${link(previous,'← 上一步')}<button type="button" class="text-button" data-map>返回全图 ↑</button>${link(next,'下一步 →')}</nav>
    <p>输入　${escape(previous ? previous.label+'的产物' : run.idea)}</p>
    <p>产出　${items.length ? items.map(a=>escape(a.title)).join('、') : '暂无产物'}</p></div>`;
}

async function showNodePreview(run,{peekNode,peekFile,peekRole}) {
  // Each preview owns its response. A delayed request cannot replace a newer selection.
  const dialog=document.createElement('dialog');
  dialog.className='desk-reader';
  dialog.setAttribute('aria-label','节点速览');
  dialog.innerHTML=`<header><strong>${escape(run.phases.find(p=>p.id===peekNode)?.label||peekNode)}</strong>
    <button type="button" aria-label="关闭速览" autofocus>×</button></header>
    <section aria-live="polite">正在读取…</section>`;
  document.body.append(dialog);
  const area=dialog.querySelector('section');
  dialog.querySelector('button').onclick=()=>dialog.close();
  dialog.addEventListener('close',()=>dialog.remove(),{once:true});
  dialog.onclick=ev=>{if(ev.target===dialog && ev.clientX<dialog.getBoundingClientRect().left)dialog.close();};
  dialog.showModal();
  try{
    const detail=await api(`${apiRun(run.id)}/nodes/${encodeURIComponent(peekNode)}`);
    if(!dialog.open)return;
    let files=!!peekFile;
    let selected=peekFile||peekRole;
    let raw=false;
    function paint(){
      const list=files?array(detail.artifacts):array(detail.agents);
      const row=list.find(x=>x.id===selected)||list[0];
      const title=x=>files?(x.filename||x.title||x.id):x.id+' · '+(x.label||x.role);
      const value=row?(files?row.content:[row.summary,row.instruction,row.output!=null?JSON.stringify(row.output,null,2):''].filter(Boolean).join('\n\n')):null;
      const text=typeof value==='string'?value:value==null?'':JSON.stringify(value,null,2);
      const markdown=files && text && /\.md$/i.test(row?.filename||'');
      area.innerHTML=`<nav>
        <button data-pane="files" aria-pressed="${files}">节点产物 · ${array(detail.artifacts).length}</button>
        <button data-pane="roles" aria-pressed="${!files}">操作记录 · ${array(detail.agents).length}</button>
        ${markdown?`<button data-source aria-pressed="${raw}">${raw?'排版预览':'查看原文'}</button>`:''}
      </nav>
      ${row?`<select aria-label="选择预览记录">${list.map(x=>`<option value="${escape(x.id)}" ${x===row?'selected':''}>${escape(title(x))}</option>`).join('')}</select>
      <small>${escape(files?(row.title||'')+' · '+(row.size??'—')+' 字节':(row.model||'未记录模型')+' · '+(row.duration_ms??'—')+' ms')}</small>
      ${markdown&&!raw?`<article class="reader-md" tabindex="0">${renderMarkdown(text)}</article>`:
        `<pre tabindex="0">${escape(text||'此记录暂无可预览的文本。')}</pre>`}`:'<p>暂无对应记录。</p>'}
      <footer><button class="cw-btn" data-copy ${text?'':'disabled'}>复制内容</button>
      <button data-visit class="cw-btn" data-primary>完整节点 ↗</button></footer>`;
      area.querySelector('select')?.addEventListener('change',ev=>{selected=ev.target.value;paint();area.querySelector('select')?.focus();});
      area.querySelectorAll('[data-pane]').forEach(b=>b.onclick=()=>{
        files=b.dataset.pane==='files';paint();area.querySelector('[aria-pressed=true]').focus();
      });
      area.querySelector('[data-source]')?.addEventListener('click',()=>{
        raw=!raw;paint();area.querySelector('[data-source]').focus();
      });
      area.querySelector('[data-copy]').onclick=async ev=>{
        const b=ev.currentTarget;
        try{await navigator.clipboard.writeText(text);b.textContent='已复制';}
        catch{b.textContent='请选中原文复制';}
      };
      area.querySelector('[data-visit]').onclick=()=>{
        dialog.close();
        if(state.run?.id!==run.id||state.replay)return;
        state.wbNode=peekNode;state.wbTab=files?'artifacts':'logs';state.wbDetail=null;
        switchView('workflow');loadWhiteboxNode(peekNode,true);
      };
    }
    paint();
  }catch(ex){area.textContent=ex.message;}
}

function whiteboxInspector(run) {
  const nodeId = state.wbNode;
  if (!nodeId) return '';
  const phase = array(run.phases).find(item => item.id === nodeId) || whiteboxById.get(nodeId);
  if (!phase) return '';
  const detail = state.wbDetail?.run_id === run.id && state.wbDetail?.node?.id === nodeId ? state.wbDetail : null;
  const tabs = [['logs', '日志'], ['artifacts', '产出'], ['prompts', '上下文提示词'], ['reports', '测试与审查报告']];
  let body = '';
  if (state.wbLoading && !detail) body = '<div class="wb-empty">正在读取节点记录…</div>';
  else if (!detail) body = `<div class="wb-empty"><p>点击「${escape(phase.label || phase.title || nodeId)}」查看该节点的执行日志、产物、上下文提示词与测试审查报告。</p><button class="button button-small" type="button" data-wb-load="${escape(nodeId)}" ${state.busy ? 'disabled' : ''}>读取节点详情</button></div>`;
  else if (state.wbTab === 'logs') {
    const agents = array(detail.agents);
    body = `<div class="wb-agent-grid">${agents.map(agent => `<article class="wb-agent ${agent.status === 'failed' ? 'failed' : ''}">
      <div class="wb-agent-head"><span class="wb-agent-role">${escape(agent.label || roleName(agent.role))}</span>${statusBadge(agent.status)}</div>
      <p>${escape(agent.summary || '等待 Agent 返回')}</p>
      <small>${agent.duration_ms == null ? '—' : `${number.format(agent.duration_ms)} ms`} · ${escape(agent.model || 'Agent')}${agent.output?.files ? ` · ${escape(array(agent.output.files).join('、'))}` : ''}</small>
    </article>`).join('') || blank('该节点暂无 Agent 记录。')}</div>
    <div class="wb-log-list"><h3>节点事件</h3><ul>${array(detail.events).map(wbEventLine).join('') || '<li class="wb-empty">暂无节点事件。</li>'}</ul></div>`;
  } else if (state.wbTab === 'artifacts') {
    body = array(detail.artifacts).length ? array(detail.artifacts).map(item => `<details class="artifact wb-artifact" data-artifact-id="${escape(item.id)}" ${item.kind !== 'code' ? 'open' : ''}>
      <summary>${escape(item.title || item.filename || item.id)}<small>${escape(item.id)} · ${escape(item.filename || '')} · ${number.format(item.size || 0)} 字节</small></summary>
      <div class="wb-artifact-meta">${badge(item.kind || 'artifact')}${item.path ? `<span>${escape(item.path)}</span>` : ''}${item.sha256 ? `<span>SHA-256 ${escape(item.sha256.slice(0, 16))}…</span>` : ''}</div>
      <pre class="wb-pre">${escape(item.content ?? '（二进制或不可预览内容）')}</pre>
    </details>`).join('') : blank('该节点暂无可查看产物。');
  } else if (state.wbTab === 'prompts') {
    body = array(detail.prompts).length ? array(detail.prompts).map(item => `<details class="artifact wb-prompt"><summary>${escape(item.label || roleName(item.role))} <small>${escape(item.agent_id)} · ${escape(item.status)}</small></summary>
      <h4>系统提示词</h4><pre class="wb-pre">${escape(item.prompt || '—')}</pre>
      <h4>本次指令</h4><pre class="wb-pre">${escape(item.instruction || '—')}</pre>
      <h4>上下文</h4><pre class="wb-pre">${escape(JSON.stringify(item.context ?? {}, null, 2))}</pre>
    </details>`).join('') : blank('该节点暂无提示词记录。');
  } else {
    const checks = array(detail.checks);
    const reports = array(detail.reports);
    body = `<div class="wb-report-head"><h3>节点检查</h3>${badge(`${checks.filter(item => item.passed).length} / ${checks.length} 项通过`, checks.every(item => item.passed) ? 'good' : 'warn')}</div>
      <ul class="check-list">${checks.map(item => `<li><span>${escape(item.label)}${item.detail ? `<small>${escape(item.detail)}</small>` : ''}</span>${badge(item.passed ? '通过' : '未通过', item.passed ? 'good' : 'bad')}</li>`).join('') || '<li>暂无检查项。</li>'}</ul>
      ${detail.gate ? `<p class="wb-gate">门禁 ${escape(detail.gate.gate || '')} · ${detail.gate.passed ? '通过' : '未通过'} · ${escape(detail.gate.computed_at || '')}</p>` : ''}
      <div class="wb-report-list">${reports.map(item => `<details class="artifact" ${reports.length <= 2 ? 'open' : ''}><summary>${escape(item.title || item.filename)}<small>${escape(item.filename || '')}</small></summary><pre class="wb-pre">${escape(item.content ?? '（无可预览内容）')}</pre></details>`).join('') || blank('该节点暂无测试或审查报告。')}</div>`;
  }
  return `<section class="wb-inspector panel" aria-label="节点检视器">
    <header class="wb-inspector-head"><div><div class="row-meta">${badge(phase.code || '')}${statusBadge(phase.status)}${detail ? badge(`${array(detail.agents).length} 次操作 · ${array(detail.artifacts).length} 产物`, 'info') : ''}</div><h2>${escape(phase.label || phase.title)}</h2><p>${escape(detail?.node?.summary || phase.summary || phase.description || '读取节点详情后显示执行摘要。')}</p></div>
      ${run.package && run.delivery_status!=='invalid' ? `<a class="button button-small button-secondary" href="${apiRun(run.id)}/package" download>下载 ZIP ↗</a>` : ''}</header>
    ${run.executor_id ? stepNavigation(run, nodeId) : ''}
    <div class="wb-tabs" role="tablist">${tabs.map(([key, label]) => `<button type="button" class="wb-tab" data-wb-tab="${key}" role="tab" aria-selected="${state.wbTab === key}">${label}</button>`).join('')}</div>
    <div class="wb-inspector-body">${body}</div>
  </section>`;
}

function whiteboxTraceabilityPanel(run) {
  const trace = run.traceability || {};
  const summary = trace.summary || {};
  const web = run.variant === 'custom';
  const rows = array(trace.requirements).map(item => {
    const probes = array(item.probe_numbers);
    const cases = array(item.manual_cases);
    const detail = web ? `<details class="wb-case-list"><summary>验收条件 · ${cases.length} 条手动步骤 · ${probes.length} 条交互用例</summary>
      <p>${escape(item.acceptance || '')}</p>
      ${cases.map(line => `<p>${escape(line)}</p>`).join('')}
      ${probes.length ? `<p>交互用例编号　${escape(probes.join('、'))}</p>` : ''}
    </details>` : '';
    return `<li><span>${escape(item.id)}</span><strong>${escape(item.title || '')}</strong>
      ${badge(item.verified ? (web ? item.browser_verified?'交互通过':'仅静态通过' : '已验证') : '未闭合', item.verified ? 'good' : 'warn')}
      <small>${escape((item.tasks || []).join('、'))} · ${escape((item.tests || []).join('、'))} · ${array(item.checks).length} 项检查 · ${array(item.events).length} 条事件</small>${detail}</li>`;
  }).join('');
  return panel('需求到证据的追溯矩阵', `<div class="wb-trace-head">
      <p>${web ? '静态通过和交互通过分开记录。展开需求查看验收条件，实测结果见交付回执。' : '每条需求都能追到任务、检查、产物与事件。'}</p>
      ${web && summary.rejected_probes ? `<p>${number.format(summary.rejected_probes)} 条交互用例格式不符，请按清单手动复核。</p>` : ''}
      <div class="report-tools"><a class="text-button" href="${apiRun(run.id)}/traceability" download="traceability.json">追溯矩阵 JSON ↓</a><a class="text-button" href="${apiRun(run.id)}/receipt" download="receipt.json">交付回执 JSON ↓</a></div>
    </div>
    <ul class="wb-trace-list">${rows || blank('这条运行还没有追溯矩阵。')}</ul>
    <p class="muted-text">${web ? '静态通过' : '闭合'} ${number.format(summary.verified || 0)} / ${number.format(summary.requirements || 0)} 条需求，任务 ${number.format(summary.tasks || 0)} 个，检查 ${number.format(summary.checks || 0)} 项，产物 ${number.format(summary.artifacts ?? array(run.artifacts).length)} 份，事件 ${number.format(summary.events ?? array(run.events).length)} 条。</p>`,
    badge(summary.package_verified ? '封存校验已完成' : '待复验', summary.package_verified ? 'good' : 'warn'));
}

function whiteboxDigest(run) {
  const digest = run.digest || {};
  const defects = digest.defects || {};
  const tests = digest.tests || {};
  const review = digest.review || {};
  const pkg = digest.package || {};
  const totalTests = (tests.unit || 0) + (tests.api || 0) + (tests.e2e || 0);
  return panel('执行摘要', `<div class="wb-digest-grid">
      <div><span>缺陷核销</span><strong>${number.format(defects.closed || 0)} / ${number.format(defects.total || 0)}</strong><small>${defects.open ? `${number.format(defects.open)} 条待处理` : '混合缺陷逐条闭环'}</small></div>
      <div><span>三层测试</span><strong>${number.format(totalTests)}</strong><small>单元 ${tests.unit || 0} · 接口 ${tests.api || 0} · E2E ${tests.e2e || 0}</small></div>
      <div><span>完整回归</span><strong>${number.format(tests.full || 0)}</strong><small>${review.verdict ? `审查 ${escape(review.verdict)}` : '待审查'}</small></div>
      <div><span>交付包</span><strong>${pkg.size ? number.format(pkg.size) : '—'}</strong><small>${pkg.cold_start ? `冷启动 ${pkg.tests || 0} 个用例通过` : '待封存'}</small></div>
    </div>`, badge('决策优先 · 详细报告按需展开', 'info'));
}

function whiteboxOrchestration(run) {
  const orchestration = run.orchestration || {};
  const blocks = array(orchestration.blocks);
  const router = orchestration.router || {};
  const policy = run.review_policy === 'strict'
    ? badge('关键节点人工确认', 'warn')
    : badge('自动门禁', 'good');
  const cards = blocks.map(block => {
    const done = block.status === 'completed';
    const active = block.status === 'active';
    const codeList = array(block.node_ids).map(id => whiteboxById.get(id)?.[1] || id).join(' → ');
    return `<article class="wb-block ${done ? 'done' : active ? 'active' : ''}">
      <header><span>${escape(block.label || block.id)}</span>${badge(done ? '已交接' : active ? '执行中' : '未开始', done ? 'good' : active ? 'info' : '')}</header>
      <strong>${escape(block.lead || '区块主控')}</strong>
      <small>${escape(codeList)}</small>
      <p>${escape(block.mission || '')}</p>
      <em>${escape(block.handoff || '')}</em>
    </article>`;
  }).join('');
  return panel('区块与交接', `<div class="wb-router">
      <div><strong>${escape(router.label || '总控 Router')}</strong><small>${escape(router.strategy || 'Router → 区块主控 → 节点 Agent')}</small></div>${policy}
    </div><div class="wb-block-grid">${cards || blank('暂无区块记录。')}</div>`,
  badge(`${blocks.length} 个区块 · ${blocks.filter(block => block.lead_agent_id).length} 个区块已启动`, 'info'));
}

function whiteboxOverview(run) {
  const phases = array(run.phases);
  const completed = phases.filter(phase => phase.status === 'completed').length;
  const agents = array(run.agent_runs);
  const checks = array(run.nodes).flatMap(n=>array(n.checks));
  const passed = checks.filter(item => item.passed).length;
  const pkg = run.package || {};
  const stats = [
    ['节点', `${completed}/${phases.length}`, ''],
    ['操作', number.format(agents.length), '次'],
    ['检查', `${passed}/${checks.length}`, ''],
    ['ZIP', pkg.size == null ? '—' : bytesText(pkg.size), ''],
  ];
  const cover = `<section class="run-cover wb-cover"><header><div class="cover-caption">${escape(run.flow_label || '白盒研发流水线')} <span>／</span> ${escape(run.node || '')}</div>
    <h1>${escape(run.title || '白盒流水线')}</h1><div class="cover-meta">${runStatusBadge(run)}<span>快照 v${escape(run.version)} · ${escape(date(run.updated_at))}</span></div></header>
    <div class="cover-stats">${stats.map(([label, value, unit]) => `<div><span>${label}</span><strong>${escape(value)} <small>${unit}</small></strong></div>`).join('')}</div></section>`;
  return cover + (run.executor_id ? panel('全流程图', journey(run), badge(deliveryLabel(run.variant),'info')) : whiteboxFlowchart(run))
    + `<div class="wb-action-panel">${waitingBox(run)}${actionButtons(run)}</div>`
    + `<div class="wb-inspector-wrap">${whiteboxInspector(run)}</div>`
    + whiteboxDeliverables(run) + whiteboxTimeline(run) + verificationFlow(run) + whiteboxOutputs(run)
    + `<div class="run-grid"><div class="stack">${panel('输入需求', `<p class="idea">${escape(run.idea || '暂无需文本。')}</p>`)}`
    + `${panel('最近事件', array(run.events).slice(-6).reverse().map(event => `<div class="wb-event-row"><strong>${escape(event.title || event.type)}</strong><small>${escape(event.node || '')} · ${escape(date(event.timestamp))}</small></div>`).join('') || blank('暂无事件。'), '<button class="text-button" data-go="trace" type="button">打开运行记录 ↗</button>')}</div>`
    + `<aside class="stack">${panel('流水线说明', `<ul class="body-list"><li><strong>多 Agent 并发</strong><p class="muted-text">WB01–03 共同设计。规划、开发和测试分别分工协作，WB05 和 WB09 由三席并行评审。</p></li><li><strong>真实产物</strong><p class="muted-text">按需项目生成网页源码，模板项目执行 Python 自动化测试。</p></li><li><strong>可复验交付</strong><p class="muted-text">发布节点核对 ZIP。按需网页需按清单完成浏览器验收。</p></li></ul>`)}</aside></div>`;
}

function whiteboxReport(run) {
  const report = state.report;
  const head = `<div class="action-row">
    <button type="button" class="button button-small" data-load-report="${escape(run.id)}" ${state.busy ? 'disabled' : ''}>${report ? '刷新报告' : '生成实施报告'}</button>
    ${report ? `<button type="button" class="button button-small button-secondary" data-copy-report="${escape(run.id)}">复制 Markdown</button>` : ''}
    ${run.package ? `<a class="text-button" href="${apiRun(run.id)}/package" download>下载源码 ZIP ↗</a>` : ''}
  </div>`;
  if (state.reportError) return runTitle(run, '实施报告') + panel('白盒实施报告', head + `<p class="muted-text">${escape(state.reportError)}</p>`);
  if (!report) return runTitle(run, '实施报告') + panel('白盒实施报告', head + blank('点「生成实施报告」，汇总需求、任务、测试、审查与交付包。'));
  return runTitle(run, '实施报告') + `<div class="run-grid"><div class="stack">${whiteboxFlowchart(run)}${whiteboxTimeline(run)}${verificationFlow(run)}${panel('白盒实施报告', head, badge(`${report.markdown.length} 字`, 'info'))}<article class="report-body">${renderMarkdown(report.markdown)}</article></div>`
    + `<aside class="stack">${whiteboxDeliverables(run)}${whiteboxTraceabilityPanel(run)}${panel('怎么读这份报告', `<ul class="body-list"><li><strong>需求与规格</strong><p class="muted-text">冻结的需求及其验收条件</p></li><li><strong>任务与关键路径</strong><p class="muted-text">任务依赖与交付顺序</p></li><li><strong>测试与审查</strong><p class="muted-text">检查证据与多席审查结果</p></li><li><strong>交付包</strong><p class="muted-text">ZIP 校验和与复验记录</p></li></ul>`)}</aside></div>`;
}

function whiteboxDelivery(run) {
  const artifacts = [...array(run.artifacts)].reverse();
  const pkg = run.package;
  return runTitle(run, '需求与交付') + whiteboxFlowchart(run) + whiteboxTimeline(run) + verificationFlow(run)
    + whiteboxDeliverables(run) + whiteboxOutputs(run) + whiteboxTraceabilityPanel(run)
    + `<div class="report-tools"><button type="button" class="button button-secondary button-small" data-export-report>导出 Markdown</button><button class="button button-secondary button-small" type="button" data-load-report="${escape(run.id)}">生成白盒报告</button></div>`
    + `<div class="run-grid"><div class="stack">${panel('全部产物', artifacts.length ? artifacts.map(item => `<button type="button" class="wb-artifact-row" data-wb-open-node="${escape(item.node)}" data-wb-tab="artifacts"><span>${escape(item.title || item.filename)}</span><small>${escape(item.node)} · ${escape(item.filename || '')} · ${number.format(item.size || 0)} 字节</small><b>检视 ↗</b></button>`).join('') : blank('暂无产物。'), badge(`${artifacts.length} 份`, 'info'))}</div>`
    + `<aside class="stack">${panel('交付验收', `<ul class="body-list"><li><strong>ZIP 封存</strong><p class="muted-text">${escape(pkg?.filename || '尚未生成')}</p></li><li><strong>冷启动</strong><p class="muted-text">${pkg?.cold_start?.passed ? `通过，${pkg.cold_start.tests || 0} 个用例` : '待执行'}</p></li><li><strong>质量审查</strong><p class="muted-text">${escape(run.review?.summary || '待生成')}</p></li></ul>`)}${panel('继续操作', waitingBox(run) + actionButtons(run))}</aside></div>`;
}

function waitingBox(run) {
  if (isWhitebox(run)) {
    if (run.status === 'failed') return `<div class="status-note bad"><strong>${escape(run.node_label || '当前节点')}执行失败</strong>${escape(run.error || '可在节点检视查看日志后重试。')}</div>`;
    if (run.status === 'completed' && run.variant==='custom') return `<div class="status-note">${escape(run.browser_evidence?.summary || '已封存预览包。前往质量验收或交付中心运行浏览器验收。')}</div>`;
    if (run.status === 'completed') return '<div class="status-note">10 个节点已完成，ZIP 已封存并通过冷启动与跨进程持久化复验。可在下方查看追溯矩阵、交付回执与各节点证据。</div>';
    if (run.status === 'cancelled') return '<div class="status-note">这次白盒运行已取消。</div>';
    if (run.status === 'waiting_human' && run.waiting) return `<div class="status-note warn"><strong>${escape(run.waiting.title || '等待人工放行')}</strong>可选择仅放行本次，或跳过本次及后续人工确认。自动检查始终执行。${run.variant==='custom'?'继续生成可能产生模型费用。':''}</div>`;
    if (run.status === 'running') return '<div class="status-note warn">节点执行中，正在记录操作和检查结果。</div>';
    return '<div class="status-note">白盒流水线会真实生成代码、运行测试并封存 ZIP。可一键跑完，也可逐节点推进。</div>';
  }
  if (run.automatic_active) return '';
  if (run.resume_mode) return `<div class="status-note warn"><strong>进度已保存，可从${escape(nodeName(run.node))}继续</strong>${escape(run.error || '')} ${run.resume_mode === 'guided' ? '继续后会在下一次选方案或需求确认时停下。' : '继续后会按原来的自动模式推进。'}</div>`;
  if (run.waiting) return `<div class="status-note warn"><strong>${escape(run.waiting.title || '可以查看并决定')}</strong>${escape(run.waiting.description || '')}</div>`;
  if (run.status === 'blocked' && run.feasibility) return '<div class="status-note warn">交付检查发现缺口。可以退回修订，并在「需求与交付」查看原因。</div>';
  if (run.status === 'blocked') return '<div class="status-note warn">当前还有待处理条件。详情见群体讨论或需求与交付页，必要时可退回修订。</div>';
  if (run.status === 'failed') return `<div class="status-note bad">${escape(run.error || '当前步骤执行失败。')} 可在运行记录查看尝试详情。</div>`;
  if (run.status === 'paused') return '<div class="status-note">工作流已暂停。继续后从当前节点推进。</div>';
  if (run.status === 'completed') return '<div class="status-note">工作流已完成。确认记录与产物可在需求与交付页查看。</div>';
  return '';
}

function actionButtons(run) {
  if (state.replay || run.replay) return '';
  const allowed = [...actionSet(run)].filter(key => !['check_browser','set_budget','acknowledge_pending','edit_requirement', 'pause_after_step', 'resume_automation', 'resume'].includes(key) && Object.hasOwn(actions, key));
  if (!allowed.length) return '';
  return `<div class="action-row">${allowed.map(action => {
    const primary = ['advance','approve','resume','retry','run_guided','run_all'].includes(action);
    const tone = primary ? '' : ['cancel','reject'].includes(action) ? 'button-danger' : 'button-secondary';
    let label = actions[action];
    if (isWhitebox(run) && action === 'run_all' && run.review_policy === 'auto') label = '全自动执行至交付';
    if (action === 'delegate' && run.waiting?.id === 'CHOICE') label = '采用 AI 推荐';
    if (action === 'approve' && run.node === 'N15') label = '签收这版需求';
    if (isWhitebox(run) && action === 'approve') label = '确认放行下一节点';
    if (isWhitebox(run) && action === 'retry') label = '重试当前节点';
    return `<button class="button ${tone}" data-action="${action}" type="button" ${state.busy ? 'disabled' : ''}>${escape(state.busy && action === state.action ? '处理中…' : label)}</button>`;
  }).join('')}${run.variant==='custom' && run.node==='WB09' && allowed.includes('retry')
    ? `<button type="button" class="button button-secondary" data-feedback-retry ${state.busy ? 'disabled' : ''}>补充反馈并重试</button>` : ''}</div>`;
}

function runtimeStrip(run) {
  if (isWhitebox(run)) return '';
  if (run.replay || !(run.automatic_active || run.status === 'running' || run.status === 'paused' || run.resume_mode)) return '';
  const active = run.automatic_active || run.status === 'running';
  const mode = active ? run.automation_mode : run.resume_mode;
  const modeText = mode === 'guided' ? '在下一次选择或签收时停下' : mode === 'auto' ? '自动推进' : '单步控制';
  const status = run.pause_requested ? '正在收尾' : run.automatic_active ? '后台执行中'
    : run.status === 'running' ? '当前节点执行中' : run.status === 'paused' ? '已暂停' : '可从断点继续';
  const action = ['pause_after_step', 'resume_automation', 'resume'].find(key => actionSet(run).has(key));
  const detail = run.pause_requested ? '等待当前节点完成，随后保存进度。' : `${phaseName(run.stage)} · ${run.node_label || nodeName(run.node)} · ${modeText}`;
  return `<section class="runtime-strip ${active ? 'is-active' : 'is-held'}" aria-label="执行控制"><div class="runtime-copy"><span class="runtime-indicator" aria-hidden="true"></span><div><strong>${status}</strong><p>${escape(detail)}</p></div></div>`
    + `<div class="runtime-actions">${state.view === 'trace' ? '' : '<button type="button" class="text-button" data-go="trace">看运行记录 ↗</button>'}${action ? `<button type="button" class="button button-small${active ? ' button-secondary' : ''}" data-runtime-action="${action}" ${state.busy ? 'disabled' : ''}>${actions[action]}</button>` : ''}</div></section>`;
}

function candidatePanel(run) {
  const candidates = array(run.candidates);
  if (!candidates.length || run.input_mode !== 'assisted') return '';
  const canChoose = run.status === 'waiting_human' && run.waiting?.id === 'CHOICE' && !state.replay && !run.replay && !run.automatic_active;
  const proposed = new Map(array(run.proposals).map(p => [p.id, p]));
  const recommended = candidates.find(c => c.id === run.recommended_candidate_id);
  const row = (label, cell) => `<tr><th scope="row">${label}</th>${candidates.map(c => `<td>${cell(c)}</td>`).join('')}</tr>`;
  const table = `<div class="compare-scroll" role="region" aria-label="候选方案横向比较" tabindex="0"><table class="compare-table"><thead><tr><th scope="col">比较项目</th>${candidates.map(c => `<th scope="col"><strong>${escape(c.title || c.id)}</strong><div class="row-meta">${c.id === run.selected_candidate_id ? badge('已选方案', 'good') : ''}${c.id === run.recommended_candidate_id ? badge('AI 推荐', 'info') : ''}</div></th>`).join('')}</tr></thead><tbody>`
    + row('能解决什么', c => escape(c.summary))
    + row('需要取舍', c => escape(c.tradeoff || '暂无已记录的取舍'))
    + row('提案依据', c => array(c.sources).map(id => {
      const p = proposed.get(id);
      return p ? `<details class="compare-source" data-fold="option-${escape(c.id)}-${escape(id)}"><summary>${escape(roleName(p.role))} · ${escape(id)}</summary><p>${escape(p.title)}</p><p>${escape(p.rationale || p.summary)}</p></details>` : escape(id);
    }).join('') || '来源未记录')
    + (canChoose ? row('我的选择', c => `<button type="button" class="button button-secondary" data-candidate="${escape(c.id)}" ${state.busy ? 'disabled' : ''}>选这个方案</button>`) : '')
    + '</tbody></table></div>';
  return panel('候选方案对比', table + (recommended && run.recommendation_reason ? `<p class="recommendation-note"><strong>AI 推荐《${escape(recommended.title)}》</strong> ${escape(run.recommendation_reason)}</p>` : ''), badge(`${candidates.length} 个方向`));
}

function specLineage(run, spec) {
  const byId = new Map(array(run.artifacts).filter(a => a.kind === 'specification').map(a => [a.id, a]));
  const chain = [];
  for (let current = spec; current;) {
    chain.push(current);
    const previous = byId.get(current.content.previous_spec_id);
    if (!previous || previous.version >= current.version) break;
    current = previous;
  }
  return chain;
}

function changeHistory(run, spec, rowId) {
  const history = [];
  const chain = specLineage(run, spec);
  for (let i = 0; i + 1 < chain.length; i++) {
    const current = chain[i], previous = chain[i + 1];
    if (current.content.edited_requirement_id === rowId) {
      const before = previous.content.requirements.find(r => r.id === rowId);
      const after = current.content.requirements.find(r => r.id === rowId);
      if (before && after) history.push({from:previous.id, to:current.id, before, after});
    }
  }
  return history;
}

function revisionDetails(run, spec, rowId) {
  const changes = changeHistory(run, spec, rowId);
  if (!changes.length) return '';
  const fields = [['title','需求描述'], ['acceptance','验收条件']];
  return `<details class="revision-log" data-fold="changes-${escape(spec.id)}-${escape(rowId)}"><summary>查看 ${changes.length} 次修改</summary>${changes.map(c => `<div><small>${escape(c.from)} → ${escape(c.to)}</small>${fields.filter(([key]) => c.before[key] !== c.after[key]).map(([key,label]) => `<h4>${label}</h4><div class="revision-pair"><p><b>修改前</b>${escape(c.before[key])}</p><p><b>修改后</b>${escape(c.after[key])}</p></div>`).join('')}</div>`).join('')}</details>`;
}

function signoffPanel(run) {
  if (run.node !== 'N15') return '';
  const spec = array(run.artifacts).findLast(a => a.kind === 'specification');
  if (!spec) return '';
  const editable = actionSet(run).has('edit_requirement') && !run.replay && !state.busy;
  const rows = array(spec.content.requirements).map(row => `<li><div class="row-meta">${badge(row.id)}<small>来源 ${escape(row.source_id)}</small></div><h3>${escape(row.title)}</h3><p><strong>验收条件</strong> ${escape(row.acceptance)}</p>${revisionDetails(run,spec,row.id)}${editable ? `<button type="button" class="text-button" data-edit-row="${escape(row.id)}">修改这条需求</button>` : ''}</li>`).join('');
  return panel('签收前核对', `<ul class="signoff-list">${rows}</ul>${waitingBox(run)}${actionButtons(run)}`, badge(`草案 ${spec.id}`));
}

function modelTiers() {
  const tiers = state.info?.model_tiers;
  const entries = Array.isArray(tiers) ? tiers.map((item, index) => [item?.tier || item?.id || String(index + 1), item]) : Object.entries(tiers || {});
  if (!entries.length) return '';
  return `<div class="model-list section-gap">${entries.map(([tier, item]) => {
    const model = typeof item === 'string' ? item : item?.model || item?.id || item?.name || '—';
    return `<div class="model-item"><small>${escape(tierNames[tier] || tier)}</small><strong>${escape(model)}</strong></div>`;
  }).join('')}</div>`;
}

function usagePanel(run) {
  const usage = run.usage || {};
  const tokens = usage.total_tokens ?? (usage.input_tokens == null && usage.output_tokens == null ? null : Number(usage.input_tokens || 0) + Number(usage.output_tokens || 0));
  const estimate = usage.estimated_cost_usd;
  const metric = (label, value) => `<div class="metric"><small>${escape(label)}</small><strong>${escape(value)}</strong></div>`;
  return panel('开销与模型', `<div class="metrics">${metric('模型调用', usage.calls == null ? '—' : number.format(usage.calls))}${metric('总 Token', tokens == null ? '—' : number.format(tokens))}${metric('输入 / 输出', usage.input_tokens == null && usage.output_tokens == null ? '—' : `${number.format(usage.input_tokens || 0)} / ${number.format(usage.output_tokens || 0)}`)}${metric('费用估算', estimate == null ? '—' : `$${Number(estimate).toFixed(4)}`)}</div>`
    + modelTiers());
}

function newestEvents(run, count) { return [...array(run.events)].sort((a,b) => Number(b.seq) - Number(a.seq)).slice(0, count); }

function workPlan(run) {
  const tasks = array(run.work_plan);
  if (!tasks.length) return panel('任务拆解与编排', blank('完成议题整理后显示任务、前置关系和模型分层。'));
  const historyQuery = state.replay ? `?seq=${encodeURIComponent(state.replay.seq)}` : '';
  const exportLink = `<a class="text-button" href="${apiRun(run.id)}/workflow${historyQuery}" download="workflow.json">导出工作流 ↓</a>`;
  const taskCards = tasks.map(task => {
    const dependencies = array(task.depends_on);
    const model = state.info?.model_tiers?.[task.tier];
    return `<li class="task-card"><div class="row-meta">${badge(task.id)}${badge(difficultyNames[task.difficulty] || task.difficulty || '待估难度', task.difficulty === 'high' ? 'warn' : '')}</div>`
      + `<h3>${escape(task.title || task.id)}</h3><p>${escape(roleName(task.role))} · ${escape(tierNames[task.tier] || task.tier || '待路由')}${typeof model === 'string' ? ` · ${escape(model)}` : ''}</p>`
      + `<div class="task-dependencies"><span>前置任务</span>${dependencies.length ? dependencies.map(id => badge(id, 'info')).join('') : '<span>可独立开始</span>'}</div></li>`;
  }).join('');
  return panel('任务拆解与编排', `<ol class="task-grid">${taskCards}</ol>`, exportLink);
}

function runOverview(run) {
  if (isWhitebox(run)) return whiteboxOverview(run);
  const recent = newestEvents(run, 5);
  const attempts = [...array(run.attempts)].reverse().slice(0, 5);
  const spec = array(run.artifacts).findLast(a => ['baseline','specification'].includes(a.kind));
  const stats = [
    ['discussion', '公开提案', array(run.proposals).length, '份'],
    ['trace', '运行事件', array(run.events).length, '条'],
    ['delivery', spec?.kind === 'baseline' ? '已签收需求' : '草案需求', array(spec?.content.requirements).length, '条'],
  ];
  const overview = `<section class="run-cover"><header><div class="cover-caption">${escape(phaseName(run.stage))} <span>／</span> ${escape(run.node)}</div>
    <h1>${escape(run.title || '工作流总览')}</h1><div class="cover-meta">${runStatusBadge(run)}<span>快照 v${escape(run.version)} · ${escape(date(run.updated_at))}</span></div></header>
    <div class="cover-stats">${stats.map(([view,label,value,unit]) => `<button type="button" data-go="${view}"><span>${label} ↗</span><strong>${number.format(value)} <small>${unit}</small></strong></button>`).join('')}</div></section>`;
  return overview + allPhaseCards(run)
    + (run.waiting?.id === 'CHOICE' ? candidatePanel(run) : '') + signoffPanel(run)
    + `<div class="run-grid"><div class="stack">${panel('当前执行', details([['阶段', phaseName(run.stage)], ['节点', `${run.node || ''} ${run.node_label || nodeName(run.node)}`], ['运行编号', run.id], ['更新时间', date(run.updated_at)]]) + (run.node === 'N15' ? '' : waitingBox(run) + actionButtons(run)))}`
    + (run.waiting?.id === 'CHOICE' ? '' : candidatePanel(run)) + workPlan(run)
    + taskGraph(run)
    + gateOverview(run)
    + executionTimeline(run)
    + `${panel('输入需求', `<p class="idea">${escape(run.idea || '暂无需求文本。')}</p>`)}`
    + `${panel('最近事件', recent.length ? `<ul class="run-logs">${recent.map(e => `<li><div><strong>${escape(e.title || e.type)}</strong><small>${escape(date(e.timestamp))}</small></div><small>${escape(e.node || e.stage || '运行')}</small></li>`).join('')}</ul>` : blank('暂无执行事件。'), '<button class="text-button" data-go="trace" type="button">打开运行记录 ↗</button>')}</div>`
    + `<aside class="stack">${usagePanel(run)}${panel('执行尝试', attempts.length ? `<ul class="run-logs">${attempts.map(attempt => `<li><div><strong>${escape(roleName(attempt.role))}</strong>${statusBadge(attempt.status)}</div><small>${escape(attempt.node || '')}${attempt.model ? ` · ${escape(attempt.model)}` : ''}</small></li>`).join('')}</ul>` : blank('模型及工具启动后显示尝试。'))}</aside></div>`;
}

function currentAttempt(run, seat, kind) {
  const events = array(run.events);
  const start = events.findLast(e => e.type === 'node.started' && e.node === run.node);
  if (!start) return null;
  const dispatched = events.findLast(e => e.seq > start.seq && e.node === run.node
    && ['agent.started', 'agent.reused'].includes(e.type) && e.details?.role === seat && e.details?.kind === kind);
  if (dispatched?.type === 'agent.reused') return 'reused';
  return array(run.attempts).find(a => a.id === dispatched?.details.attempt_id)?.status || null;
}

function gateList(gates) {
  if (!gates.length) return blank('门禁计算后显示逐项结果与依据。');
  return gates.slice().reverse().map(gate => {
    const title = `${gate.id || '门禁'}${gate.node ? ` · ${gate.node}` : ''}`;
    return `<details class="artifact" ${gate === gates.at(-1) ? 'open' : ''}><summary>${escape(title)} ${gate.passed === true ? badge('通过', 'good') : gate.passed === false ? badge('未通过', 'warn') : badge('待检查')}</summary>`
      + (gate.min_support ? details([['赞同', `${gate.support_count} 席`], ['有条件赞同', `${gate.conditional_count} 席`], ['通过所需', `${gate.min_support} / ${gate.seat_count} 席`]]) :
        gate.seat_count ? details([['历史赞同', `${gate.support_count} / ${gate.seat_count} 席`]]) : '')
      + `<ul class="check-list">${array(gate.checks).map(check => `<li><span>${escape(check.label || check.name || '检查项')}</span>${badge(check.passed === true ? '通过' : check.passed === false ? '未通过' : '待核验', check.passed === true ? 'good' : check.passed === false ? 'warn' : '')}</li>`).join('')}</ul></details>`;
  }).join('');
}

function discussionStudio(run) {
  const rounds = discussionRounds(run);
  const selected = rounds.find(r => r.round === state.discussionRound) || rounds.at(-1);
  const role = seats.find(s => s.role === state.seat) || seats[0];
  const proposals = array(run.proposals);
  const proposal = proposals.find(p => p.role === role.role);
  const vote = selected.stances.find(s => s.role === role.role);
  const eligible = selected.stances.filter(s => ['support', 'conditional'].includes(s.stance)).length;
  const objections = selected.objections.filter(o => o.role === role.role && o.round === selected.round);
  const claims = array(run.claims).filter(c => proposal && array(c.source_ids).includes(proposal.id));
  let directions = array(run.candidates).length;
  if (selected.round !== run.round && selected.version) {
    const artifacts = array(run.artifacts).filter(a => a.version <= selected.version);
    const currentBrief = artifacts.findLastIndex(a => a.kind === 'brief_baseline');
    directions = array(artifacts.slice(currentBrief + 1).findLast(a => a.kind === 'candidates')?.content.candidates).length;
  }
  const roundPicker = rounds.length > 1
    ? `<label class="round-picker">立场轮次 <select data-discussion-round>${rounds.map(r => `<option value="${r.round}" ${r.round === selected.round ? 'selected' : ''}>第 ${r.round} 轮</option>`).join('')}</select></label>`
    : `<span class="studio-round">第 ${escape(selected.round)} 轮</span>`;
  const seatButtons = seats.map(s => {
    const position = selected.stances.find(p => p.role === s.role);
    const draft = proposals.find(p => p.role === s.role);
    const absentFromProposal = array(run.events).some(e => e.type === 'agent.degraded' && e.details?.kind === 'proposal'
      && e.details?.role === s.role && e.seq > (run.artifacts?.findLast(a => a.kind === 'brief_baseline')?.version || 0));
    const live = selected.round === run.round && run.status === 'running' && ['N04', 'N06'].includes(run.node)
      ? currentAttempt(run, s.role, run.node === 'N04' ? 'proposal' : 'critique') : null;
    const liveLabels = {running: '模型处理中', completed: '已提交 · 等待汇总', reused: '已复用 · 等待汇总', failed: '本次调用失败'};
    const label = liveLabels[live] || (position ? stanceLabels[position.stance] : selected.stances.length ? '本轮未表态'
      : draft ? '已公开提案' : absentFromProposal ? '提案席缺席' : '提案待公开');
    return `<button class="seat-card ${s.role}" type="button" data-seat="${s.role}" aria-pressed="${s.role === role.role}"><span class="seat-mark" aria-hidden="true">${s.mark}</span><strong>${s.label}</strong><small>${escape(label)}</small></button>`;
  }).join('');
  const note = (label, value) => value ? `<div class="seat-note"><dt>${label}</dt><dd>${escape(value)}</dd></div>` : '';
  return `<section class="studio" aria-label="四席讨论台"><div class="studio-top"><div class="studio-heading"><h2>四席讨论台</h2>${roundPicker}</div>
    <div class="consensus"><span>${selected.stances.length ? '赞同或有条件赞同' : '等待席位表态'}</span><strong>${selected.stances.length ? eligible : '—'}<small> / ${seats.length} 席</small></strong></div></div>
    <div class="studio-graph"><div class="flow-end"><span>议题简报</span></div><div class="studio-seats" role="group" aria-label="按角色查看讨论">${seatButtons}</div><div class="flow-end"><span>${array(run.claims).length ? `${array(run.claims).length} 条归纳观点 · ${directions ? `${directions} 个候选方向` : '方案待收敛'}` : '等待观点汇总'}</span></div></div>
    <div class="seat-detail" aria-label="${role.label}讨论详情"><div class="seat-story">
      <div class="row-meta"><span class="seat-byline">${role.label}</span>${proposal ? badge(proposal.id) : ''}</div>
      <h3>${escape(proposal?.title || '等待独立提案公开')}</h3>
      ${proposal ? `<p>${escape(proposal.summary)}</p>` : '<p>各席独立提交，汇合后在这里公开。</p>'}
      <dl>${note('提案依据', proposal?.rationale)}${note('风险', proposal?.risk)}</dl></div>
      <div class="seat-reading"><h4>第 ${selected.round} 轮立场</h4>${vote ? badge(stanceLabels[vote.stance], vote.stance === 'support' ? 'good' : 'warn') : badge('暂无表态')}
      ${vote ? `<p>${escape(vote.rationale)}</p>` : ''}${selected.version && !run.replay ? `<button type="button" class="text-button" data-replay="${escape(selected.version)}" ${state.busy ? 'disabled' : ''}>回看该轮发布时的快照 ↗</button>` : ''}
      ${objections.map(o => `<p class="seat-objection"><strong>${escape(o.id)} · 本轮异议</strong><br>${escape(o.summary)}</p>`).join('')}
      ${claims.length ? `<details class="seat-claims" data-fold="seat-${role.role}-claims"><summary>关联观点 · ${claims.length}</summary>${claims.map(c => `<p><b>${escape(c.id)}</b> ${escape(c.text)}</p>`).join('')}</details>` : ''}</div></div></section>`;
}

function whiteboxDiscussion(run) {
  const meeting = run.meeting || {};
  const proposals = array(meeting.proposals);
  const critiques = array(meeting.critiques);
  const consensus = array(meeting.consensus);
  const decisions = array(meeting.decisions);
  return runTitle(run, '三席需求会议') + `<div class="run-grid"><div class="stack">`
    + panel('三席独立提案', proposals.length ? `<div class="wb-agent-grid wb-proposals">${proposals.map(item => `<article class="wb-agent"><div class="wb-agent-head"><span class="wb-agent-role">${escape(item.label)}</span>${badge(item.seat, 'info')}</div><p>${escape(item.summary)}</p><small>必须满足：${escape(array(item.must_have).join('；'))}</small><small>关注：${escape(array(item.concerns).join('；'))}</small></article>`).join('')}</div>` : blank('需求会议尚未执行。'), badge('WB02'))
    + panel('交叉质疑', critiques.length ? `<ul class="body-list">${critiques.map(item => `<li><div class="row-meta">${badge(item.label)}</div><p>${escape(item.summary)}</p><ul>${array(item.objections).map(entry => `<li>${escape(entry)}</li>`).join('')}</ul><small>已审阅：${escape(array(item.reviewed).join('、'))}</small></li>`).join('')}</ul>` : blank('暂无交叉质疑。'))
    + `</div><aside class="stack">${panel('会议共识', consensus.length ? `<ul class="body-list">${consensus.map(item => `<li>${escape(item)}</li>`).join('')}</ul>` : blank('暂无共识。'))}`
    + `${panel('会议决议', decisions.length ? `<ul class="body-list">${decisions.map(item => `<li>${badge(item.id)} ${escape(item.text)}</li>`).join('')}</ul>` : blank('暂无决议。'))}`
    + `${panel('节点入口', `<button type="button" class="button button-small" data-wb-open-node="meeting">打开 WB02 节点检视 ↗</button>`)}</aside></div>`;
}

function runDiscussion(run) {
  if (isWhitebox(run)) return whiteboxDiscussion(run);
  const claims = array(run.claims);
  const objections = array(run.objections);
  const gates = array(run.gates).filter(gate => gate.id === 'G1' || gate.node === 'N11');
  const canResolve = actionSet(run).has('resolve_objection') && !state.replay;
  return runTitle(run, '群体讨论') + discussionStudio(run)
    + `<div class="run-grid"><div class="stack">${candidatePanel(run)}`
    + `${panel('观点与证据', claims.length ? `<ul class="body-list">${claims.map(claim => `<li><div class="row-meta">${badge(claim.id)}</div><strong>${escape(claim.text || claim.summary || '观点')}</strong>${array(claim.source_ids).length ? `<p class="muted-text">来源 ${escape(claim.source_ids.join('、'))}</p>` : ''}</li>`).join('')}</ul>` : blank('记录 Agent 归类后显示观点及其提案出处。'))}`
    + `${panel('异议与分流', objections.length ? `<ul class="body-list">${objections.map(item => `<li><div class="row-meta">${badge(item.id)}${badge(({ fact:'事实', value:'价值', tradeoff:'权衡' })[item.type] || item.type || '异议')}${statusBadge(item.status)}${item.blocking && item.status === 'open' ? badge('阻塞', 'warn') : ''}</div>`
      + `<strong>${escape(item.summary || '待处理异议')}</strong>${item.claim_id ? `<p class="muted-text">关联观点 ${escape(item.claim_id)}</p>` : ''}${item.resolution ? `<p class="artifact-content">${escape(item.resolution)}</p>` : ''}${canResolve && resolvable(item) ? `<button class="text-button" data-action="resolve_objection" data-objection="${escape(item.id)}" type="button" ${state.busy ? 'disabled' : ''}>处理这条异议 ↗</button>` : ''}</li>`).join('')}</ul>` : blank('暂无已登记的异议。'))}</div>`
    + `<aside class="stack">${panel('收敛决定', gateList(gates) + (run.stage === 'S1' ? waitingBox(run) + actionButtons(run) : ''), '<button type="button" class="text-button" data-trace-stage="S1">讨论记录 ↗</button>')}</aside></div>`;
}

function eventKind(event) {
  const type = String(event.type || '').toLowerCase();
  if (/gate/.test(type)) return 'gate';
  if (/human|decision|confirm|objection|approve/.test(type)) return 'human';
  if (event.stage === 'DEV' || /^DEV/.test(event.node || '')) return 'implementation';
  if (/agent|model|attempt|claim|stance|proposal/.test(type)) return 'agent';
  return 'flow';
}

function runTrace(run) {
  const labels = { all: '全部', flow: '流程', agent: 'Agent', gate: '门禁', human: '人工与分歧', implementation: '实现' };
  const tracePhases = isWhitebox(run)
    ? whiteboxNodes.map(([id, code, label]) => [id, `${code} · ${label}`])
    : phases.map(([id, label]) => [id, `${id} · ${label}`]);
  const events = newestEvents(run, Infinity);
  const query = state.traceQuery.trim().toLocaleLowerCase();
  const visible = events.filter(event => {
    if (state.eventFilter !== 'all' && eventKind(event) !== state.eventFilter) return false;
    if (state.traceStage !== 'all' && event.stage !== state.traceStage) return false;
    if (!query) return true;
    if (/^#\d+$/.test(query)) return String(event.seq) === query.slice(1);
    const role = event.details?.role;
    return [event.seq, event.title, event.type, event.node, nodeName(event.node), phaseName(event.stage),
      role, role && roleName(role), event.details?.attempt_id, event.details?.reason, event.details?.model]
      .filter(v => v != null).some(v => String(v).toLocaleLowerCase().includes(query));
  });
  const selected = visible.find(event => String(event.seq) === state.selectedEvent) || visible[0];
  const filters = `<form class="trace-search" data-trace-search role="search"><input type="search" name="query" aria-label="搜索运行事件" placeholder="搜节点、角色或 #事件编号" value="${escape(state.traceQuery)}" maxlength="120"><select name="stage" aria-label="筛选阶段"><option value="all">全部阶段</option>${tracePhases.map(([id,name])=>`<option value="${id}" ${state.traceStage === id ? 'selected' : ''}>${escape(name)}</option>`).join('')}</select><button class="button button-small" type="submit">查找</button></form>`
    + `<div class="filters" aria-label="事件筛选">${Object.entries(labels).map(([key,label]) => `<button class="filter" data-filter="${key}" type="button" aria-pressed="${state.eventFilter === key}">${label}</button>`).join('')}${query || state.traceStage !== 'all' || state.eventFilter !== 'all' ? '<button class="text-button" data-reset-trace type="button">清除筛选</button>' : ''}</div>`;
  const list = visible.length ? `<ul class="events">${visible.slice(0, state.traceLimit).map(event => `<li><button type="button" class="event-entry" data-event="${escape(event.seq)}" aria-pressed="${event === selected}"><span class="sequence">${escape(event.seq)}</span>`
    + `<span><strong>${escape(event.title || event.type)}</strong><span class="event-node">${escape(event.node || event.stage || labels[eventKind(event)])}</span></span><small>${escape(date(event.timestamp))}</small></button></li>`).join('')}</ul>` : blank('当前筛选下没有事件。');
  const more = visible.length > state.traceLimit ? `<button class="button button-secondary button-small" data-more-events type="button">再看 ${Math.min(30,visible.length-state.traceLimit)} 条</button>` : '';
  const info = selected ? details([['序号', selected.seq], ['类型', selected.type], ['阶段', phaseName(selected.stage)], ['节点', selected.node], ['时间', date(selected.timestamp)]])
    + `<div class="section-gap">${eventDetails(selected.details)}</div>`
    + (!state.replay ? `<div class="action-row"><button type="button" class="button button-secondary" data-replay="${escape(selected.seq)}" ${state.busy ? 'disabled' : ''}>回放至此</button></div>` : '') : blank('选择一条执行事件。');
  return runTitle(run, '运行记录与回放') + `<div class="run-grid">${panel('事件时间线', filters + list + more, badge(`${number.format(visible.length)} 条`))}<aside class="stack">${panel('事件详情', info)}${usagePanel(run)}</aside></div>`;
}

function artifactList(artifacts, missing) {
  return artifacts.length ? artifacts.map(item => `<details class="artifact" data-artifact-id="${escape(item.id)}" data-fold="${escape(item.id)}"><summary>${escape(item.title || item.kind || item.id || '过程产物')}<small>${escape([item.id, item.node, item.version == null ? '' : `v${item.version}`].filter(Boolean).join(' · '))}</small></summary>${artifactPreview(item)}</details>`).join('') : blank(missing);
}

function artifactPreview(item) {
  const c = item.content || {};
  let body = '';
  if (item.kind === 'plan') body = details([['范围', c.scope], ['实施思路', c.approach], ['所需资源', c.resources]]);
  if (item.kind === 'evaluation') body = array(c.reviews).map(r => `<p class="artifact-content"><strong>${escape(roleName(r.role))} · ${r.passed ? '同意推进' : '建议修订'}</strong><br>${escape(r.reason)}</p>`).join('');
  if (['specification','baseline'].includes(item.kind)) body = `<ul class="body-list">${array(c.requirements).map(r => `<li><b>${escape(r.id)} · ${escape(r.title)}</b><p>${escape(r.acceptance)}</p>${item.kind === 'baseline' ? requirementLink(item.id, r.id, '查看来源与验收 ↗') : ''}</li>`).join('')}</ul>`;
  if (item.kind === 'brief_baseline') body = details([['议题', c.summary], ['目标', array(c.goals).join('；')], ['硬约束', array(c.constraints).join('；') || '无已登记约束']]);
  return body ? `<div class="evidence-section">${body}</div><details class="raw-record"><summary>查看原始数据</summary>${showObject(c)}</details>` : showObject(c);
}

function requirementLink(baselineId, id, label = id) {
  return `<button type="button" class="evidence-link" data-baseline="${escape(baselineId)}" data-requirement="${escape(id)}">${escape(label)}</button>`;
}

function showRequirement(run, baselineId, id) {
  const trail = requirementTrail(run, baselineId, id);
  if (!trail) { toast('此快照中未找到该条需求。'); return; }
  const {row, baseline, plan, claim, proposals, objections} = trail;
  const planIsSource = plan && [plan.id, plan.content.id].includes(row.source_id);
  const source = claim ? `${claim.id} · ${claim.text}` : planIsSource ? `${plan.id} · ${plan.content.title}` : `${row.source_id} · 历史来源详情未记录`;
  const aligned = array(array(run.artifacts).findLast(a => a.kind === 'alignment' && a.content.baseline_id === baselineId)?.content?.findings)
    .filter(f => array(f.requirement_ids).includes(id));
  const checks = run.feasibility?.baseline_id === baselineId ? run.feasibility.coverage.find(r => r.id === id) : null;
  const section = (title, body) => `<section class="evidence-section"><h3>${title}</h3>${body}</section>`;
  const paragraphs = values => values.map(v => `<p>${escape(v)}</p>`).join('');
  document.querySelector('#evidence-title').textContent = row.title;
  document.querySelector('#evidence-meta').textContent = `${baseline.id} · ${row.id} · 基线 v${baseline.version}`;
  document.querySelector('#evidence-body').innerHTML = section('验收条件', paragraphs([row.acceptance]) + (checks ? badge(checks.passed ? '已关联模拟验收' : '验收记录待补', checks.passed ? 'good' : 'warn') : ''))
    + section('来自哪条方案或观点', paragraphs([source, ...proposals.map(p => `${p.id} · ${roleName(p.role)} · ${p.title}`)]))
    + (objections.length ? section('讨论中对该观点的异议', paragraphs(objections.map(o => `${o.id} · ${o.summary}`))) : '')
    + (aligned.length ? section('对应的目标', paragraphs(aligned.map(f => `${f.text} — ${f.reason}`))) : '')
    + revisionDetails(run, array(run.artifacts).find(a => a.id === baseline.content.source_id), id)
    + section('需求确认', paragraphs([`${baseline.content.confirmation?.actor || '操作者未记录'} · ${baseline.content.confirmation?.note || '当前版本已确认'}`]));
  document.querySelector('#evidence-dialog').showModal();
}

function downloadReport(run) {
  const blob = new Blob(['\uFEFF', reportMarkdown(run, roleName, statusText)], {type:'text/markdown;charset=utf-8'});
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = `合流-${run.id}-v${run.version}.md`;
  document.body.append(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function feasibilityPanel(report, origin) {
  if (!report) return '';
  const statuses = { covered: '规格已覆盖', uncertain: '待实测', gap: '存在缺口' };
  const passed = array(report.coverage).filter(row => row.passed).length;
  const outcome = badge(verdictLabels[report.verdict], report.verdict === 'ready' ? 'good' : 'warn');
  const bullets = items => '<ul class="body-list">' + array(items).map(item => '<li>' + escape(item) + '</li>').join('') + '</ul>';
  const checks = array(report.checks).map(row => `<li><div>${escape(row.label)}<div class="evidence-refs"><small>依据</small> ${array(row.evidence).map(id => `<button type="button" class="evidence-link" data-show-artifact="${escape(id)}" aria-label="查看产物 ${escape(id)}">${escape(id)}</button>`).join(' ') || '暂缺'}</div></div>${badge(row.passed ? '通过' : '需修订', row.passed ? 'good' : 'bad')}</li>`).join('');
  const targets = array(report.findings).map(row => `<li>${badge(statuses[row.status], row.status === 'covered' ? 'good' : 'warn')} <strong>${escape(row.text)}</strong><p>${escape(row.reason)}</p>${array(row.requirement_ids).map(id => requirementLink(report.baseline_id, id)).join(' ')}</li>`).join('');
  const requirements = array(report.coverage).map(row => `<li>${badge(row.passed ? '已关联' : '缺少记录', row.passed ? 'good' : 'bad')} <strong>${escape(row.id)} · ${escape(row.title)}</strong><p>${escape(row.acceptance)}</p>${requirementLink(report.baseline_id,row.id,'查看来源与验收 ↗')}</li>`).join('');
  return panel('交付可行性', (origin === 'retrospective' ? '<p class="status-note">旧版运行按当前规则回看。归档时没有逐项目标核验记录。</p>' : '') + `<p class="artifact-content">对照签收基线 ${escape(report.baseline_id || '待补')}，${passed} / ${array(report.coverage).length} 条需求已关联到模拟验收。真实运行效果仍需用原型验证。</p>`
    + `<ul class="check-list">${checks}</ul>`
    + (report.repair_node ? `<p class="status-note warn">修订起点 · ${escape(nodeName(report.repair_node))}</p>` : '')
    + (targets ? `<details class="artifact"><summary>原始需求与目标逐项核验</summary><ul class="body-list">${targets}</ul><small>验收席模型 · ${escape(report.assessment_model || '未记录')}</small></details>` : '')
    + `<details class="artifact"><summary>需求与验收判据</summary><ul class="body-list">${requirements}</ul></details>`
    + `<details class="artifact" open><summary>试做时需要验证</summary>${bullets([...new Set([...array(report.validation), ...array(report.pending)])])}</details>`, outcome);
}

function simulationNotice() {
  return '<aside class="sim-notice" role="note"><strong>历史方案记录</strong><span>此流程只保留方案与模拟验收记录。要生成可运行的网页，请新建对话并说明开发需求。</span></aside>';
}

/**
 * 实施报告视图：把这次运行「要做什么、拆成什么、怎么做、多少活、验了什么」讲清楚。
 * 给看结果的人，不是给看流程的人——流程细节在「运行记录」里。
 */
function runReport(run) {
  if (isWhitebox(run)) return whiteboxReport(run);
  const report = state.report;
  const head = `<div class="action-row">
    <button type="button" class="button button-small" data-load-report="${escape(run.id)}"
            ${state.busy ? 'disabled' : ''}>${report ? '刷新报告' : '生成实施报告'}</button>
    ${report ? `<button type="button" class="button button-small button-secondary"
            data-copy-report="${escape(run.id)}">复制 Markdown</button>` : ''}
    <a class="text-button" href="${apiRun(run.id)}/report.docx" download>下载过程报告 (.docx)</a>
  </div>`;

  if (state.reportError) {
    return runTitle(run, '实施报告') + simulationNotice()
      + panel('实施报告', head + `<p class="muted-text">${escape(state.reportError)}</p>`);
  }
  if (!report) {
    return runTitle(run, '实施报告') + simulationNotice()
      + panel('实施报告', head + blank('点「生成实施报告」，从这次运行里整理出实施要点。'));
  }

  return runTitle(run, '实施报告') + simulationNotice()
    + `<div class="run-grid"><div class="stack">${panel('实施报告', head,
        badge(`${report.markdown.length} 字`, 'info'))}
      <article class="report-body">${renderMarkdown(report.markdown)}</article>
      </div><aside class="stack">${panel('怎么读这份报告', `<ul class="body-list">
        <li><strong>一、要做什么</strong><p class="muted-text">拆出来的功能清单；没有功能时说明原因</p></li>
        <li><strong>二、要注意什么</strong><p class="muted-text">风险与待验证的假设</p></li>
        <li><strong>三、大概要多久</strong><p class="muted-text">功能数、任务数、人工确认次数</p></li>
        <li><strong>四、怎么算做完</strong><p class="muted-text">验收通过率与阻塞项</p></li>
      </ul>`)}
      ${panel('这份报告不写什么', `<p class="muted-text">
        不写谁在第几轮说了什么、门禁怎么判的——那些在「运行记录」里。
        这里只回答四个问题：做什么、防什么、多久、怎么验收。
      </p>`)}</aside></div>`;
}

/** 极简 Markdown 渲染：只支持标题、列表、表格、加粗、段落——够用且不引第三方库。 */
function renderMarkdown(text) {
  const lines = String(text || '').split('\n');
  const out = [];
  let table = null;
  const flushTable = () => {
    if (!table) return;
    const [head, ...rows] = table;
    out.push('<table class="report-table"><thead><tr>'
      + head.map(cell => `<th>${inlineMd(cell)}</th>`).join('') + '</tr></thead><tbody>'
      + rows.map(row => '<tr>' + row.map(cell => `<td>${inlineMd(cell)}</td>`).join('') + '</tr>').join('')
      + '</tbody></table>');
    table = null;
  };
  for (const raw of lines) {
    const line = raw.trimEnd();
    if (/^\|/.test(line)) {
      const cells = line.replace(/^\||\|$/g, '').split('|').map(c => c.trim());
      if (cells.every(c => /^:?-{2,}:?$/.test(c) || c === '')) continue;
      (table = table || []).push(cells);
      continue;
    }
    flushTable();
    if (!line.trim()) continue;
    if (line.startsWith('# ')) out.push(`<h1>${escape(line.slice(2))}</h1>`);
    else if (line.startsWith('## ')) out.push(`<h2>${escape(line.slice(3))}</h2>`);
    else if (line.startsWith('### ')) out.push(`<h3>${escape(line.slice(4))}</h3>`);
    else if (line.startsWith('- ')) out.push(`<li>${inlineMd(line.slice(2))}</li>`);
    else out.push(`<p>${inlineMd(line)}</p>`);
  }
  flushTable();
  return out.join('').replace(/(<li>.*?<\/li>)+/gs, m => `<ul>${m}</ul>`);
}

function inlineMd(text) {
  return escape(text).replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
}

function copyReport() {
  if (!state.report) return;
  const text = state.report.markdown;
  if (navigator.clipboard?.writeText) {
    navigator.clipboard.writeText(text)
      .then(() => toast('已复制到剪贴板'))
      .catch(() => fallbackCopy(text));
  } else {
    fallbackCopy(text);
  }
}

function fallbackCopy(text) {
  const area = document.createElement('textarea');
  area.value = text;
  document.body.appendChild(area);
  area.select();
  try { document.execCommand('copy'); toast('已复制到剪贴板'); }
  catch { toast('复制失败，请手动选择文本'); }
  area.remove();
}

async function loadReport(runId) {
  state.busy = true;
  state.reportError = '';
  render();
  try {
    state.report = await api(`/api/runs/${encodeURIComponent(runId)}/implementation`);
  } catch (error) {
    state.report = null;
    state.reportError = `生成失败：${error.message}`;
  } finally {
    state.busy = false;
    render();
  }
}

async function loadWhiteboxNode(nodeId, scroll = false) {
  const run = state.run;
  if (!run || !isWhitebox(run) || !nodeId || state.wbLoading) return;
  const runId = run.id;
  state.wbNode = nodeId;
  state.wbLoading = true;
  state.wbDetail = null;
  render();
  try {
    const detail = await api(`${apiRun(runId)}/nodes/${encodeURIComponent(nodeId)}`);
    if (state.run?.id !== runId) return;
    state.wbDetail = detail;
  } catch (error) {
    toast(`读取节点详情失败：${error.message}`);
  } finally {
    if (state.run?.id === runId) {
      state.wbLoading = false;
      renderLive();
      if (scroll) document.querySelector('.wb-inspector')?.scrollIntoView({block:'start'});
    }
  }
}

function downloadWhiteboxReport(run) {
  const text = state.report?.markdown;
  if (!text) { toast('请先生成白盒实施报告。'); return; }
  const blob = new Blob(['\uFEFF', text], {type:'text/markdown;charset=utf-8'});
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = `白盒-${run.id}-v${run.version}.md`;
  document.body.append(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function runDelivery(run) {
  if (isWhitebox(run)) return whiteboxDelivery(run);
  const artifacts = [...array(run.artifacts)].reverse();
  const isImplementation = item => /^DEV-/.test(item.node || '');
  const decisions = array(run.decisions).filter(item => ['N15','DEV-A'].includes(item.node) && ['approve','delegate'].includes(item.action));
  const demands = artifacts.filter(item => ['N14','N15'].includes(item.node));
  const others = artifacts.filter(item => !demands.includes(item) && !isImplementation(item));
  return runTitle(run, '需求与交付') + `<div class="report-tools"><a class="button button-small" href="${apiRun(run.id)}/report.docx?seq=${encodeURIComponent(run.version)}" download="合流-${escape(run.id)}-v${escape(run.version)}.docx" data-export-word>下载 Word 报告</a><button type="button" class="button button-secondary button-small" data-export-report>导出 Markdown</button></div>` + signoffPanel(run) + feasibilityPanel(run.feasibility, run.feasibility_origin)
    + `<div class="run-grid"><div class="stack">${panel('需求规格与验收条件', artifactList(demands,'需求 Agent 生成规格后显示原始版本及条目。'))}`
    + `${panel('编码、测试、评审', artifactList(artifacts.filter(isImplementation),'需求签收后，执行产物会随实现步骤登记。'))}`
    + `${panel('前序过程产物', artifactList(others,'暂无可查看的前序产物。'))}</div><aside class="stack">`
    + `${panel('需求签收与交付验收', (decisions.length ? `<ul class="body-list">${decisions.slice().reverse().map(item => `<li><div class="row-meta">${badge(item.node === 'N15' ? '需求签收' : '交付验收')}${badge(actions[item.action] || item.action || '人工决定')}</div><p class="artifact-content">${escape(item.note || '已登记')}</p><small>${escape(date(item.timestamp))}</small></li>`).join('')}</ul>` : blank('当前版本暂无需求签收或交付验收记录。')) + (run.stage === 'DEV' ? waitingBox(run) + actionButtons(run) : ''))}`
    + `${panel('判定明细', gateList(array(run.gates)))}</aside></div>`;
}

let canvasKey = '';
let pendingLiveRender = false;
let runSelection = 0;
function renderLive() {
  if (document.activeElement?.matches('[data-trace-search] input')) { pendingLiveRender = true; return; }
  render();
}

function render({questionNode,agentTask,agentDriver,openProvider,chooseDefault} = {}) {
  pendingLiveRender = false;
  renderSide();
  const prefix = state.error ? `<div class="error-banner" role="alert"><span>${escape(state.error)}</span><button type="button" class="button button-secondary button-small" data-refresh>重新读取</button></div>` : '';
  if (!state.loaded) return;
  const run = state.replay?.run || state.run;
  root.classList.toggle('studio-main',state.view==='dag' && Boolean(run));
  root.classList.toggle('pref-main',isSettings(state.view));
  const crew=state.view==='team'&&isWhitebox(run);
  if(!crew||state.replay||state.activity?.run!==run.id)state.activity=null;
  desk.beforeRender(crew);
  if(state.view==='home'||(!run&&!isSettings(state.view))){
    canvasKey='';
    shell.renderHome();
    if(prefix)root.insertAdjacentHTML('afterbegin',prefix);
    return;
  }
  if(shell.renderPage()){canvasKey='';return;}
  if(Object.hasOwn(extraViews,state.view)){
    const key=state.view+':'+(run?.id||'')+':'+!!state.replay;
    if (!openProvider&&!chooseDefault&&!agentTask&&!agentDriver&&!questionNode&&root.firstElementChild?.dataset.workspace===key&&root.querySelector('.cw-shell')) return;
    canvasKey='';
    root.innerHTML='<div class="control-host" data-workspace="'+escape(key)+'"><div class="loading">正在读取工作台配置…</div></div>';
    const host=root.firstElementChild;
    if(!state.info?.workspace){
      host.innerHTML='<section class="loading"><h1>服务暂时不可用</h1><button data-refresh class="button">重新读取</button></section>';
      return;
    }
    const updateInfo=async()=>{
      const [,info]=await Promise.all([shell.refreshServices(),api('/api/info')]);
      state.info=info;
      showProvider();
    };
    import('./workspace.js').then(m=>host.isConnected&&m.mountWorkspace(host,{
      preferences:shell.pref,savePreferences:shell.save,
      view:state.view,run,api,icon,escape,toast,switchView,updateInfo,openKeyDialog,settings:isSettings(state.view),openProvider,chooseDefault,questionNode,agentTask,agentDriver,replay:!!state.replay,offline:state.info.offline
    })).catch(error=>{
      host.innerHTML='<section class="loading"><h1>面板暂时不可用</h1><p>'+escape(error.message)+'</p><button class="button">重新读取</button></section>';
      host.querySelector('button').onclick=()=>{host.remove();render();};
    });
    return;
  }
  const historic = state.replay ? `<div class="historic-banner"><span>只读回放 · 事件 #${escape(state.replay.seq)} · 快照 v${escape(run.version)}</span><button class="button button-secondary button-small" data-exit-replay type="button">回到当前运行</button></div>` : '';
  const page = ({ quality: isWhitebox(run)?r=>qualityPage(r, state, escape):runOverview,
                  team: isWhitebox(run)?r=>teamPage(r,state.teamPhase?.run===r.id?state.teamPhase.node:null,checkpoint(r,state.busy,escape),
                    {meter:monitor(r,state,escape),diagnosis,elapsed,nodeResult,canExportHandoffs,records:!!proof&&r.delivery_status!=='invalid',
                     activityFilter:state.activity?.filter,
                     activity:state.activity&&((active,helpers)=>activityBoard(r,active,state.activity.filter,reportFor(r),{...helpers,elapsed}))}):runOverview, dag: studioPage, workflow: runOverview, discussion: runDiscussion, trace: runTrace,
                  report: runReport, delivery: runDelivery })[state.view];
  const key = `${run.id}:${state.view}:${state.replay?.seq || 'live'}`;
  const foldKey = el => el.dataset.fold || el.querySelector(':scope > summary')?.textContent;
  const saved = key === canvasKey ? new Map([...root.querySelectorAll('details:not(.raw-record)')].map(el => [foldKey(el), el.open])) : new Map();
  const scrollers = '.phase-rail, .compare-scroll, .crew-steps';
  const scrollOffsets = key === canvasKey ? [...root.querySelectorAll(scrollers)].map(el => el.scrollLeft) : [];
  // 时间轴重渲染后要保住视口：记下当前可见区间的中点比例，缩放后按同一个位置还原。
  const tlBefore = key === canvasKey ? root.querySelector('.tl-scroll') : null;
  const tlCenter = tlBefore && tlBefore.scrollWidth > 0
    ? (tlBefore.scrollLeft + tlBefore.clientWidth / 2) / tlBefore.scrollWidth : null;
  const tlZoomBefore = tlBefore?.querySelector('.tl-canvas')?.style.getPropertyValue('--tl-zoom') || '';
  const focused = key === canvasKey && root.contains(document.activeElement) ? document.activeElement : null;
  const attribute = focused?.getAttributeNames().find(a => a.startsWith('data-'));
  const proof=['team','quality','workflow','delivery'].includes(state.view)?verification(run,state,escape):'';
  root.innerHTML=prefix+historic+(crew
    ? versionBar(run,state,escape)+(run.delivery_status==='invalid'?proof+page(run):page(run)+(proof?'<section id="team-records" tabindex="-1">'+proof+'</section>':''))
    : proof+(state.view==='dag'?'':runtimeStrip(run))+page(run));
  mountStudio(root,run,render);
  if(crew) desk.mount(run,key);
  for (const el of root.querySelectorAll('details:not(.raw-record)')) if (saved.has(foldKey(el))) el.open = saved.get(foldKey(el));
  root.querySelectorAll(scrollers).forEach((el, index) => {
    if (scrollOffsets[index] !== undefined) el.scrollLeft = scrollOffsets[index];
    else if (el.matches('.phase-rail, .crew-steps')) {
      const step = el.querySelector('[aria-current="step"]');
      if (step && el.scrollWidth > el.clientWidth) {
        el.scrollLeft = step.getBoundingClientRect().left - el.getBoundingClientRect().left - (el.clientWidth - step.clientWidth) / 2;
      }
    }
  });
  const tlAfter = root.querySelector('.tl-scroll');
  if (tlAfter) {
    const zoomChanged = tlAfter.querySelector('.tl-canvas')?.style.getPropertyValue('--tl-zoom') !== tlZoomBefore;
    const dot = state.wbFocusEvent ? tlAfter.querySelector(`.tl-dot[data-tl-event="${CSS.escape(String(state.wbFocusEvent))}"]`) : null;
    if (state.wbFocusPending && dot) {
      // 聚焦事件：把圆点滚到时间轴视口正中。
      tlAfter.scrollLeft = dot.getBoundingClientRect().left - tlAfter.getBoundingClientRect().left + tlAfter.scrollLeft - tlAfter.clientWidth / 2;
    } else if (tlCenter != null && (zoomChanged || state.wbFocusPending)) {
      tlAfter.scrollLeft = Math.max(0, tlCenter * tlAfter.scrollWidth - tlAfter.clientWidth / 2);
    }
  }
  state.wbFocusPending = false;
  if (attribute) root.querySelector(`[${attribute}="${CSS.escape(focused.getAttribute(attribute))}"]`)?.focus({preventScroll:true});
  canvasKey = key;
}

async function load() {
  const selection = ++runSelection;
  state.error = '';
  const responses = await Promise.allSettled([api('/api/info'), api('/api/runs'),shell.load()]);
  setSidebar(shell.pref.sidebarHidden===true);
  if (selection !== runSelection) return;
  if (responses[0].status === 'fulfilled') {
    state.info = responses[0].value;
    if (state.info.workspace && !document.getElementById('workbench-css')) {
      const link=document.createElement('link');
      link.id='workbench-css';link.rel='stylesheet';link.href='/workspace.css';
      document.head.insertBefore(link,document.querySelector('link[href="/agent-access.css"]'));
    }
  }
  if (responses[1].status === 'fulfilled') {
    state.runs = array(responses[1].value.runs);
    const saved = window.sessionStorage.getItem('workflow-run');
    const projectLink=state.view!=='home'&&!isSettings(state.view);
    const selectedId = state.run?.id || (projectLink &&
      state.runs.find(item=>item.id===saved&&!shell.pref.archived.includes(item.id))?.id);
    if(projectLink&&!selectedId){state.view='home';history.replaceState(null,'','#home');}
    if (selectedId) {
      try {
        const run = unwrap(await api(apiRun(selectedId)));
        if (selection === runSelection) syncRun(run);
      } catch (error) { if (selection === runSelection) state.error = error.message; }
    }
  } else state.error = responses[1].reason.message;
  state.loaded = true;
  render();
  // 直接用 #report 打开时也自动生成，避免只看到"点按钮"的空页。
  if (state.view === 'report' && !state.report && state.run) {
    loadReport(state.run.id);
  }
  // 白盒运行恢复后自动读取当前节点，打开页面即可看到日志与产物。
  if (state.view === 'workflow' && isWhitebox(state.run) && state.wbNode
      && !state.wbDetail && !state.wbLoading) {
    loadWhiteboxNode(state.wbNode);
  }
}

async function selectRun(id) {
  projectPicker.close();
  if (state.busy) return;
  const selection = ++runSelection;
  state.error = '';
  try {
    const run = unwrap(await api(apiRun(id)));
    if (selection !== runSelection || state.busy) return;
    syncRun(run);
    state.replay = null;
    state.report = null;      // 换运行必须清掉上一份报告，否则会看到别人的
    state.reportError = '';
    state.selectedEvent = null;
    state.eventFilter = 'all';
    switchView(isWhitebox(run) ? 'team' : 'workflow');

  } catch (error) {
    if (selection !== runSelection) return;
    state.error = error.message;
    render();
  }
}

function formError(form, message) {
  const output = form.querySelector('[data-form-error]');
  if (!output) return;
  output.hidden = !message;
  output.textContent = message || '';
}

async function launch(payload) {
  if (state.busy) throw Error('请等待当前操作完成。');
  ++runSelection;
  const participation=shell.defaultParticipation();
  const review_policy=participation==='guided'||(participation==='manual'&&shell.pref.review==='strict')?'strict':'auto';
  state.busy=true;
  let result;
  try {
    result=await api('/api/chat',{method:'POST',body:JSON.stringify({...payload,review_policy})});
    if (result.run) {
      syncRun(result.run);
      Object.assign(state,{replay:null,selectedEvent:null,eventFilter:'all',error:''});
      switchView('team');
    }
  } finally {
    state.busy=false;
  }
  if(result.run){
    if(participation==='manual')render();
    else await applyAction('run_all');
  }
  return result;
}

function showNewRun() {
  shell.begin();
}

const describedActions = new Set(['set_budget','acknowledge_pending','approve', 'return', 'resolve_objection', 'cancel', 'reject', 'request_changes', 'deliver', 'edit_requirement']);
const resolvable = item => item.status === 'open' && ['fact', 'tradeoff'].includes(item.type);

function showAction(key, seedObjection, rowId, feedback = false) {
  const run = state.run;
  if (!run || state.replay || state.busy || !actionSet(run).has(key)) return;
  const stalled=key==='retry' && run.pause?.reason==='stalled';
  if(stalled && run.variant==='custom' && run.node==='WB09') feedback=true;
  if (!feedback && !stalled && !describedActions.has(key)) { applyAction(key); return; }
  state.action = key;
  state.actionVersion = run.version;
  const title = document.querySelector('#action-title');
  const actionLabel = key === 'approve' && run.node === 'N15' ? '签收这版需求'
    : key === 'approve' && isWhitebox(run) ? '确认放行下一节点' : actions[key];
  title.textContent = actionLabel;
  document.querySelector('#action-context').textContent = `${run.waiting?.title || nodeName(run.node)} · ${run.node || ''} · 快照 v${run.version}`;
  const editing = key === 'edit_requirement';
  const fields = document.querySelector('#edit-fields');
  fields.hidden = fields.disabled = !editing;
  document.querySelector('#action-note-label').hidden = editing;
  document.querySelector('#edit-conflict').hidden = true;
  document.querySelector('#action-submit').disabled = false;
  if (editing) {
    const spec = array(run.artifacts).findLast(a => a.kind === 'specification');
    const row = spec?.content.requirements.find(r => r.id === rowId);
    if (!row) return;
    Object.assign(actionForm.dataset, {specId:spec.id, rowId});
    actionForm.elements.req_title.value = row.title;
    actionForm.elements.req_acceptance.value = row.acceptance;
    title.textContent = `修改 ${rowId}`;
    document.querySelector('#action-context').textContent = `草案 ${spec.id}。保存后仍可继续修改，由你决定何时签收。`;
  }
  const picker = document.querySelector('#action-objection');
  const pickerLabel = document.querySelector('#action-objection-label');
  pickerLabel.hidden = key !== 'resolve_objection';
  picker.required = key === 'resolve_objection';
  picker.innerHTML = array(run.objections).filter(resolvable).map(item => `<option value="${escape(item.id)}">${escape(item.id)} · ${escape(item.summary || item.type || '')}</option>`).join('');
  if (seedObjection && Array.from(picker.options).some(option => option.value === seedObjection)) picker.value = seedObjection;
  const note = document.querySelector('#action-note');
  note.value = '';
  note.required = feedback;
  note.maxLength = feedback ? 500 : 2000;
  const target = document.querySelector('#review-target');
  target.hidden = target.disabled = !feedback;
  document.querySelector('#action-note-hint').textContent = feedback ? '将发送给项目所用模型，请勿填写密钥' : '选填';
  note.placeholder = key === 'resolve_objection'
    ? '有补充依据可以写在这里。留空时，此项会保留为待验证。'
    : '可补充你的想法或改动方向。';
  if (feedback) {
    title.textContent = '补充反馈并重试审查';
    note.placeholder = '写下操作、实际结果和预期表现。选择具体文件会新增一条需要复验的问题。';
    actionForm.elements.review_file.value = '';
    actionForm.elements.review_req.innerHTML = array(run.spec?.requirements).map(item =>
      `<option value="${escape(item.id)}">${escape(item.id)} · ${escape(item.title)}</option>`).join('');
  }
  const budgetFields=document.querySelector('#budget-fields');
  budgetFields.hidden=budgetFields.disabled=key!=='set_budget';
  if (key==='set_budget') {
    for (const name of ['tokens','usd','seconds']) actionForm.elements[name].value=run.budget.limits?.[name]??'';
    note.value=String(run.budget.limit);
    note.required=true;
    note.maxLength=4;
    document.querySelector('#action-note-hint').textContent='请输入 1–1000 的整数。同一项目的研发版本、各角色和重试共享上限。';
  } else if (key==='acknowledge_pending') {
    document.querySelector('#action-context').textContent='请先在服务商核对未结请求。确认后保留已用次数，手动重试可能再次计费。';
  } else if (stalled && !feedback) {
    note.required=true;
    note.placeholder='记录这次修改了哪项配置或发现了什么新线索。';
    if (run.review_hold?.items?.length) {
      title.textContent='补充复核证据';
      document.querySelector('#action-context').textContent=run.review_hold.items.map(r=>r.label+' · '+r.summary).join('　');
      note.placeholder='填入对应条款、复现操作、可核验的结果或反证。';
    }
    document.querySelector('#action-note-hint').textContent=(run.review_hold?'每个阻塞席位可补证一次。':'')+'至少 4 个字，说明可能发送给项目模型，请勿填写密钥。';
  }
  document.querySelector('#action-submit').textContent = actionLabel;
  formError(actionForm, '');
  actionDialog.showModal();
}

async function applyAction(key, form = null, candidate = null) {
  const run = state.run;
  if (!run || state.replay || state.busy || (key !== 'select_candidate' && !actionSet(run).has(key))) return;
  const data = form ? new FormData(form) : null;
  const note = String(data?.get('note') || '').trim();
  const objectionId = key === 'resolve_objection' ? data?.get('objection_id') : undefined;
  const payload = { action: key, expected_version: form ? state.actionVersion : run.version, command_id: window.crypto.randomUUID?.() || `${Date.now()}-${Math.random().toString(36).slice(2)}` };
  if(run.permission_expired && ['run_all','step','approve','auto_continue','retry'].includes(key)){
    if(!confirm(fullWarning))return;
    payload.confirm_full=true;
  }
  if (data?.get('review_file') && !note) { formError(form, '请填写需要复验的问题。'); return; }
  if (note) payload.note = data?.get('review_file') ? `${data.get('review_req')} ${data.get('review_file')} ${note}` : note;
  if(key==='set_budget')payload.limits=Object.fromEntries(['tokens','usd','seconds']
    .filter(k=>data.get(k)).map(k=>[k,Number(data.get(k))]));
  if (backgroundActions.has(key)) payload.background = true;
  if (key === 'pause_after_step') payload.automation_version = run.automation_started_version;
  if (objectionId) payload.objection_id = objectionId;
  if (candidate) payload.candidate_id = candidate;
  if (key === 'edit_requirement') payload.requirement_edit = {spec_id:form.dataset.specId, requirement_id:form.dataset.rowId,
    title:form.elements.req_title.value.trim(), acceptance:form.elements.req_acceptance.value.trim()};
  state.error = '';
  state.busy = true;
  state.action = key;
  render();
  const submit = form?.querySelector('[type=submit]');
  if (submit) { submit.disabled = true; submit.textContent = '正在处理…'; }
  let observing = true;
  const observer = window.setInterval(async () => {
    try {
      const snapshot = unwrap(await api(apiRun(run.id)));
      if (observing && state.run?.id===run.id && (snapshot.version > state.run.version ||
          (snapshot.version===state.run.version && receiptChanged(state.run.budget,snapshot.budget)))) { syncRun(snapshot); renderLive(); }
    } catch { /* A transient observation error does not interrupt an action. */ }
  }, 1200);
  try {
    syncRun(unwrap(await api(`${apiRun(run.id)}/actions`, { method: 'POST', body: JSON.stringify(payload) })));
    if (form && actionDialog.open) actionDialog.close();
    if (backgroundActions.has(key)) toast('已提交执行，可继续查看其他页面。');
    else if (key === 'pause_after_step') toast('暂停请求已提交。');
    else if(key==='check_browser') {
      state.report=null;
      toast(state.run.browser_evidence.summary);
    }
    else if(key==='set_budget'||key==='acknowledge_pending') toast('已保存。继续执行需手动推进。');
    else if (isWhitebox(state.run) && state.run.status==='completed') toast(state.run.delivery_status==='preview'?'已封存预览包，请继续浏览器验收。':'自动检查已通过，交付包已生成。');
    else if (isWhitebox(state.run) && state.run.status==='failed') {
      toast(state.run.error?.includes('模型输出达到长度上限')
        ? '模型回复被截断，可在「设置 → API 服务」调整项目输出上限后重试。'
        : '节点未完成，请查看节点记录。');
    }
    else if (isWhitebox(state.run) && state.run.status==='waiting_human') toast('已到确认点，可选择全自动继续。');
    else toast(`已登记「${actions[key]}」`);
  } catch (error) {
    if (error.status === 409) {
      try { syncRun(unwrap(await api(apiRun(run.id)))); } catch { /* The read error is recoverable on refresh. */ }
      if (key === 'edit_requirement' && form) {
        const conflict = document.querySelector('#edit-conflict');
        const latest = array(state.run.artifacts).findLast(a => a.kind === 'specification');
        const row = latest?.content.requirements.find(r => r.id === form.dataset.rowId);
        const canMerge = row && actionSet(state.run).has(key) && specLineage(state.run, latest).some(s => s.id === form.dataset.specId);
        conflict.hidden = false;
        conflict.innerHTML = canMerge ? `<p>他处已保存新版 ${escape(latest.id)}。请对照新版内容后决定是否保留你的输入。</p>${details([['新版描述', row.title], ['新版验收', row.acceptance]])}<button type="button" class="button button-secondary" data-use-latest>已核对，基于新版继续编辑</button>` : '<p>运行已切换到其他阶段或草案。你可以复制尚未保存的文字。</p>';
        formError(form, error.message);
      } else {
        if (form && actionDialog.open) actionDialog.close();
        state.error = `${error.message} 请核对最新运行状态后再操作。`;
      }
    } else if (form) formError(form, error.message);
    else state.error = error.message;
  } finally {
    observing = false;
    window.clearInterval(observer);
    state.busy = false;
    observeActiveRun();
    if (!actionDialog.open) state.action = null;
    if (submit) { submit.disabled = key === 'edit_requirement' && !document.querySelector('#edit-conflict').hidden; submit.textContent = actions[key]; }
    render();
    if (state.view==='workflow' && isWhitebox(state.run) && state.wbNode) loadWhiteboxNode(state.wbNode);
  }
}

async function replayTo(sequence) {
  if (!state.run || state.busy) return;
  const selection = ++runSelection;
  const runId = state.run.id;
  try {
    const run = unwrap(await api(`${apiRun(runId)}/history?seq=${encodeURIComponent(sequence)}`));
    if (selection !== runSelection || state.run.id !== runId || state.busy) return;
    state.replay = { run, seq: sequence };
    state.selectedEvent = sequence;
    state.error = '';
  } catch (error) { if (selection === runSelection) state.error = error.message; }
  render();
}

for(const el of document.querySelectorAll('[data-icon]')) el.innerHTML=icon(el.dataset.icon);
document.addEventListener('click',e=>{
  const button=e.target.closest('[data-tool-view]');
  if(button)switchView(button.dataset.toolView,{
    questionNode:button.dataset.questionNode,agentTask:button.dataset.agentTask,
    chooseDefault:button.hasAttribute('data-choose-default'),openProvider:button.hasAttribute('data-add-provider')
  });
});
const projectPicker=document.querySelector('#project-picker');
document.querySelector('#project-current').onclick=()=>{
  document.querySelector('#run-search').value='';
  renderSide();
  projectPicker.showModal();
};
const finder=document.getElementById('quick-find');
const searchTerm=document.getElementById('quick-input');
const results=document.getElementById('quick-results');
function renderMatches(){
  const q=searchTerm.value.toLocaleLowerCase().trim();
  const run=state.replay?.run || state.run;
  const tasks=run ? project(run,true).ordered.filter(t=>[t.id,t.title,t.role,...t.reqs].some(v=>String(v).toLocaleLowerCase().includes(q))) : [];
  const runs=state.runs.filter(r=>[r.id,r.title].some(v=>String(v).toLocaleLowerCase().includes(q)));
  results.innerHTML=(tasks.length?'<h3>当前项目 · 任务</h3>'+tasks.map(t=>`<button data-found-task="${escape(t.id)}"><b>${escape(t.id)}</b>${escape(t.title)}</button>`).join(''):'')
    +(runs.length?'<h3>切换项目</h3>'+runs.map(r=>`<button data-found-run="${escape(r.id)}"><b>${escape(statusText(r.status))}</b>${escape(r.title)}</button>`).join(''):'')
    || '<p>没有匹配的任务或项目</p>';
}
function openFinder(){
  searchTerm.value='';
  renderMatches();
  finder.showModal();
  searchTerm.focus();
}
document.querySelector('#project-find').onclick=()=>openFinder();
searchTerm.oninput=renderMatches;
finder.onkeydown=e=>{
  if(e.key==='Enter'&&e.target===searchTerm){e.preventDefault();results.querySelector('button')?.click();}
  if(['ArrowDown','ArrowUp'].includes(e.key)){
    e.preventDefault();
    const all=[searchTerm,...results.querySelectorAll('button')];
    const i=all.indexOf(document.activeElement);
    all[(i+(e.key==='ArrowDown'?1:all.length-1))%all.length].focus();
  }
};
results.onclick=e=>{
  const b=e.target.closest('button');
  if(!b)return;
  finder.close();
  if(b.dataset.foundRun) selectRun(b.dataset.foundRun);
  else {
    selectTask(state.replay?.run||state.run,b.dataset.foundTask);
    switchView('dag');
  }
};
document.querySelector('#studio-refresh').onclick=()=>{if (!state.busy) load();};
document.addEventListener('keydown', e=>{
  if ((e.ctrlKey||e.metaKey) && e.key.toLowerCase()==='k' && !document.querySelector('dialog[open]')) {
    e.preventDefault();openFinder();
  }
});
root.addEventListener('click',e=>{
  const id=e.target.closest('#stage-track [data-phase]')?.dataset.phase;
  if (!id || state.replay) return;
  state.wbNode=id;
  state.wbTab='logs';
  state.wbDetail=null;
  switchView('workflow');
  loadWhiteboxNode(id,true);
});
document.querySelector('#studio-run').onclick=e=>{
  const key=e.currentTarget.dataset.command;
  if(key) showAction(key);
  else switchView(state.run?.package?'delivery':'workflow');
};
document.getElementById('mobile-views').onchange=event=>{if(event.target.value)switchView(event.target.value);};
const desk=createDesk(root,icon,escape);
const shell=createShell({
  state,root,api,icon,escape,statusText,toast,date,renderSide,switchView,openFinder,showNewRun,
  manage:()=>document.getElementById('project-current').click(),
  launch,renderMarkdown,selectRun
});
state.view = readView();
const navSwitch=document.querySelector('#toggle-nav');
function setSidebar(hidden) {
  document.body.classList.toggle('desk-hidden',hidden);
  navSwitch.setAttribute('aria-expanded',String(!hidden));
}
navSwitch.onclick=()=>{
  const hidden=!document.body.classList.contains('desk-hidden');
  setSidebar(hidden);
  shell.save({sidebarHidden:hidden});
};
navigation.addEventListener('click', event => {
  const recent=event.target.closest('[data-recent]');
  if(recent && !state.busy)selectRun(recent.dataset.recent);
  const button = event.target.closest('[data-view]');
  if (button?.dataset.view==='home')showNewRun();
  else if (button) switchView(button.dataset.view);
});
// Keep the current view when a keyboard user skips the navigation.
document.querySelector('.skip-link').addEventListener('click', event => {
  event.preventDefault();
  root.focus({ preventScroll: true });
  window.scrollTo({ top: 0, behavior: 'instant' });
});
window.addEventListener('hashchange', () => switchView(readView()));
runList.addEventListener('click', event => {
  const remove = event.target.closest('[data-delete-run]');
  if (remove) {
    event.stopPropagation();
    deleteRun(remove.dataset.deleteRun, remove.dataset.deleteTitle);
    return;
  }
  const button = event.target.closest('[data-run]');
  if (button) selectRun(button.dataset.run);
});

async function deleteRun(runId, title) {
  if (state.busy) return;
  // 删除不可恢复，问一次。
  if (!window.confirm(`删除「${title || runId}」？\n\n这次运行的全部记录（事件、产物、门禁）都会一起删掉，不能恢复。`)) {
    return;
  }
  state.busy = true;
  render();
  try {
    await api(`/api/runs/${encodeURIComponent(runId)}`, { method: 'DELETE' });
    state.runs = state.runs.filter(item => item.id !== runId);
    if (state.run?.id === runId) {
      state.run = null;
      state.report = null;
      state.replay=null;
      observeActiveRun();
      state.view='home';
      window.history.replaceState(null,'','#home');
    }
    toast('已删除');
  } catch (error) {
    toast(`删除失败：${error.message}`);
  } finally {
    state.busy = false;
    render();
  }
}
document.querySelector('#top-create').addEventListener('click', showNewRun);
document.querySelector('#sidebar-create').onclick=()=>{projectPicker.close();showNewRun();};

/* ---------- 模型设置：网页里填 DeepSeek 密钥 ---------- */

async function openKeyDialog() {
  const dialog = document.querySelector('#key-dialog');
  const status = document.querySelector('#key-status');
  const input = document.querySelector('#key-input');
  input.value = '';
  status.textContent = '正在读取…';
  dialog.showModal();
  try {
    const info = await api('/api/settings/key');
    renderKeyStatus(info);
  } catch (error) {
    status.textContent = `读取失败：${error.message}`;
  }
}

function renderKeyStatus(info) {
  const status = document.querySelector('#key-status');
  const parts = [];
  if (info.configured) {
    parts.push(`<strong>已配置</strong>（${info.source === 'environment' ? '环境变量' : '本机文件'}，长度 ${info.length}）`);
    if (info.masked) parts.push(`<code>${escape(info.masked)}</code>`);
  } else {
    parts.push('<strong>未配置</strong>：请在 API 服务里接入模型。');
  }
  status.innerHTML = parts.join(' ');
}



document.querySelector('#key-form').addEventListener('submit', async event => {
  event.preventDefault();
  const form = event.currentTarget;
  const input = document.querySelector('#key-input');
  const button = form.querySelector('[type=submit]');
  button.disabled = true;
  button.textContent = '保存中…';
  try {
    const info = await api('/api/settings/key', {
      method: 'POST',
      body: JSON.stringify({ key: input.value.trim() }),
    });
    renderKeyStatus(info);
    input.value = '';
    state.info=await api('/api/info');
    showProvider();
    await shell.refreshServices();
    toast('基础服务配置已更新');
  } catch (error) {
    formError(form, error.message);
  } finally {
    button.disabled = false;
    button.textContent = '保存并启用';
  }
});
for (const button of document.querySelectorAll('[data-dialog-close]')) {
  button.addEventListener('click', () => { if (!state.busy) button.closest('dialog').close(); });
}
actionDialog.addEventListener('cancel', event => { if (state.busy) event.preventDefault(); });
document.querySelector('#run-search').addEventListener('input', renderSide);
actionForm.addEventListener('submit', event => { event.preventDefault(); applyAction(state.action, actionForm); });
actionForm.addEventListener('click', event => {
  if (!event.target.closest('[data-use-latest]')) return;
  const latest = array(state.run.artifacts).findLast(a => a.kind === 'specification');
  actionForm.dataset.specId = latest.id;
  state.actionVersion = state.run.version;
  document.querySelector('#edit-conflict').hidden = true;
  document.querySelector('#action-context').textContent = `草案 ${latest.id}。请检查保留的输入，再保存修改。`;
  document.querySelector('#action-submit').disabled = false;
  formError(actionForm, '');
});
root.addEventListener('change', event => {
  if (event.target.matches('[data-discussion-round]')) {
    state.discussionRound = Number(event.target.value);
    render();
  }
  if (event.target.matches('[data-trace-search] select')) event.target.form.requestSubmit();
});
root.addEventListener('focusout', event => {
  if (pendingLiveRender && event.target.matches('[data-trace-search] input')) {
    window.setTimeout(() => { if (pendingLiveRender) renderLive(); }, 150);
  }
});
root.addEventListener('submit', event => {
  if (event.target.matches('[data-trace-search]')) {
    event.preventDefault();
    Object.assign(state, {traceQuery:event.target.elements.query.value.trim(), traceStage:event.target.elements.stage.value,
      selectedEvent:null, traceLimit:30});
    render();
  }
});
root.addEventListener('keydown', event => {
  const step = event.target.closest('.crew-steps [data-team-phase]');
  if (!step || event.ctrlKey || event.metaKey || event.altKey) return;
  const steps = Array.from(step.parentElement.children);
  const index = steps.indexOf(step);
  const keys = {ArrowLeft:index-1, ArrowRight:index+1, Home:0, End:steps.length-1};
  if (!Object.hasOwn(keys,event.key)) return;
  event.preventDefault();
  steps[keys[event.key]]?.click();
});
root.addEventListener('click', event => {
  const button = event.target.closest('button');
  if (!button) return;
  const run = state.replay?.run || state.run;
  if(button.hasAttribute('data-open-market')){openMarket(run);return;}
  if(button.hasAttribute('data-export-handoffs')){exportHandoffs(run);return;}
  if(button.dataset.crewMode||button.dataset.activityFilter){
    state.activity=button.dataset.crewMode==='results'?null:{run:run.id,filter:button.dataset.activityFilter||'node'};
    render();
    return;
  }
  if(button.dataset.protectedRun&&!state.busy&&!state.replay){
    selectRun(button.dataset.protectedRun);
    return;
  }
  if(button.hasAttribute('data-team-records')){
    const records=root.querySelector('#team-records');
    records?.focus({preventScroll:true});
    records?.scrollIntoView({block:'start'});
    return;
  }
  if (button.dataset.teamPhase) {
    if(button.hasAttribute('data-show-activity'))state.activity={run:run.id,filter:'node'};
    else if(button.hasAttribute('data-show-result'))state.activity=null;
    else if(state.activity)state.activity.filter='node';
    state.teamPhase=button.dataset.teamPhase==='follow'?null:{run:run.id,node:button.dataset.teamPhase};
    if(state.view!=='team') switchView('team');
    else render();
    const currentStep=root.querySelector('.crew-steps [aria-current]');
    currentStep?.focus({preventScroll:true});
    currentStep?.scrollIntoView({block:'nearest',inline:'nearest'});
    if(!button.closest('.crew-steps'))root.querySelector('.crew-stage')?.scrollIntoView({block:'nearest'});
    return;
  }
  if (button.hasAttribute('data-versions') && run?.lineage && !state.busy && !state.replay) {
    showVersions(run,{api,e:escape,date,statusText,selectRun,begin:shell.begin,toast});
    return;
  }
  if (button.hasAttribute('data-fork') && !state.busy && !state.replay) {
    shell.begin(run);
    return;
  }
  if (button.dataset.seat) { state.seat = button.dataset.seat; render(); }
  if (button.hasAttribute('data-map')) { root.querySelector('.journey')?.scrollIntoView({block:'center'}); return; }
  if (button.dataset.peekNode && run && !state.replay) {
    showNodePreview(run,button.dataset);
    return;
  }
  if (button.dataset.assess) {
    state.assess = {id:state.run.id, node:button.dataset.assess};
    render();
    root.querySelector('.qa-node[aria-current="step"]')?.focus({preventScroll:true});
    return;
  }
  if (button.dataset.wbNode) {
    if (state.view !== 'workflow') switchView('workflow');
    state.wbNode = button.dataset.wbNode;
    state.wbTab = 'logs';
    state.wbDetail = null;
    render();
    loadWhiteboxNode(button.dataset.wbNode, true);
    return;
  }
  if (button.dataset.wbOpenNode) {
    state.wbNode = button.dataset.wbOpenNode;
    // 产出面板与时间轴可以指定直接落在哪个页签，省得再点一次。
    state.wbTab = button.dataset.wbTab || 'logs';
    state.wbDetail = null;
    switchView('workflow');
    loadWhiteboxNode(button.dataset.wbOpenNode, true);
    return;
  }
  if (button.dataset.wbTab) { state.wbTab = button.dataset.wbTab; render(); return; }
  if (button.dataset.wbLoad) { loadWhiteboxNode(button.dataset.wbLoad); return; }
  if (button.dataset.tlZoom) {
    const index = Math.max(0, Math.min(TIMELINE_ZOOMS.length - 1, TIMELINE_ZOOMS.indexOf(state.wbZoom) + Number(button.dataset.tlZoom)));
    state.wbZoom = TIMELINE_ZOOMS[index];
    // 缩放时以当前聚焦事件为锚点，没有聚焦事件就以视口中间为准。
    state.wbFocusPending = true;
    render();
    return;
  }
  if (button.hasAttribute('data-tl-agents')) { state.wbShowAgents = !state.wbShowAgents; render(); return; }
  if (button.hasAttribute('data-tl-clear')) { state.wbFocusEvent = null; state.wbFocusPending = false; render(); return; }
  if (button.dataset.tlEvent) {
    // 聚焦某个事件：时间轴上高亮并滚到中间，运行记录里也定位到同一条。
    const seq = button.dataset.tlEvent;
    state.wbFocusEvent = state.wbFocusEvent === seq ? null : seq;
    state.selectedEvent = state.wbFocusEvent;
    state.wbFocusPending = Boolean(state.wbFocusEvent);
    if (state.wbFocusEvent && state.wbZoom === 1) state.wbZoom = 2;
    render();
    return;
  }
  if (button.dataset.editRow) { showAction('edit_requirement', null, button.dataset.editRow); return; }
  if (button.dataset.traceStage) {
    Object.assign(state, {traceStage:button.dataset.traceStage, traceLimit:30, traceQuery:'', eventFilter:'all', selectedEvent:null});
    switchView('trace');
    return;
  }
  if (button.hasAttribute('data-reset-trace')) {
    Object.assign(state, {traceStage:'all', traceLimit:30, traceQuery:'', eventFilter:'all', selectedEvent:null});
    render();
  }
  if (button.hasAttribute('data-more-events')) { state.traceLimit += 30; render(); }
  if (button.hasAttribute('data-export-report') && run) {
    if (isWhitebox(run)) downloadWhiteboxReport(run);
    else downloadReport(run);
  }
  // 实施报告
  if (button.dataset.loadReport) { loadReport(button.dataset.loadReport); return; }
  if (button.dataset.copyReport) { copyReport(); return; }
  if (button.dataset.requirement && run) showRequirement(run,button.dataset.baseline,button.dataset.requirement);
  if (button.dataset.showArtifact) {
    const target = root.querySelector(`[data-artifact-id="${CSS.escape(button.dataset.showArtifact)}"]`);
    if (target) { target.open = true; target.querySelector('summary').focus({preventScroll:true}); target.scrollIntoView({block:'center'}); }
    else toast('此快照中未找到该份产物。');
  }
  if (button.hasAttribute('data-new')) showNewRun();
  if (button.hasAttribute('data-refresh')) load();
  if (button.dataset.go) switchView(button.dataset.go);
  if (button.hasAttribute('data-feedback-retry')) { showAction('retry', null, null, true); return; }
  if (button.dataset.action) {showAction(button.dataset.action, button.dataset.objection);return;}
  if (button.dataset.runtimeAction) showAction(button.dataset.runtimeAction);
  if (button.dataset.candidate) applyAction('select_candidate', null, button.dataset.candidate);
  if (button.hasAttribute('data-exit-replay')) { state.replay = null; render(); }
  if (button.dataset.replay) replayTo(button.dataset.replay);
  if (button.dataset.filter) { state.eventFilter = button.dataset.filter; state.selectedEvent = null; state.traceLimit = 30; render(); }
  if (button.dataset.event) { state.selectedEvent = button.dataset.event; render(); }
});

/* ---------- 整合自可观测性版：三块可视化 ---------- */
function taskGraph(run) {
  const tasks = array(run.work_plan);
  if (!tasks.length) return '';
  const byId = new Map(tasks.map(task => [task.id, task]));
  const level = new Map();
  const resolving = new Set();
  const levelOf = id => {
    if (level.has(id)) return level.get(id);
    if (resolving.has(id)) return 0; // 理论上不会成环（引擎已校验），防御一下
    resolving.add(id);
    const task = byId.get(id);
    const deps = array(task?.depends_on).filter(dep => byId.has(dep));
    const value = deps.length ? Math.max(...deps.map(levelOf)) + 1 : 0;
    resolving.delete(id);
    level.set(id, value);
    return value;
  };
  for (const task of tasks) levelOf(task.id);

  const tiers = [];
  for (const task of tasks) {
    const row = level.get(task.id) || 0;
    (tiers[row] = tiers[row] || []).push(task);
  }

  const NODE_W = 176, NODE_H = 74, GAP_X = 34, GAP_Y = 46, PAD = 16;
  const columns = Math.max(...tiers.map(row => row.length));
  const width = PAD * 2 + columns * NODE_W + (columns - 1) * GAP_X;
  const height = PAD * 2 + tiers.length * NODE_H + (tiers.length - 1) * GAP_Y;

  const position = new Map();
  tiers.forEach((row, rowIndex) => {
    const rowWidth = row.length * NODE_W + (row.length - 1) * GAP_X;
    const startX = (width - rowWidth) / 2;
    row.forEach((task, columnIndex) => {
      position.set(task.id, {
        x: startX + columnIndex * (NODE_W + GAP_X),
        y: PAD + rowIndex * (NODE_H + GAP_Y),
      });
    });
  });

  const edges = [];
  for (const task of tasks) {
    const to = position.get(task.id);
    for (const dep of array(task.depends_on)) {
      const from = position.get(dep);
      if (!from || !to) continue;
      const x1 = from.x + NODE_W / 2;
      const y1 = from.y + NODE_H;
      const x2 = to.x + NODE_W / 2;
      const y2 = to.y;
      const mid = (y1 + y2) / 2;
      edges.push(`<path class="dag-edge" d="M${x1},${y1} C${x1},${mid} ${x2},${mid} ${x2},${y2}" marker-end="url(#arrow)"/>`);
    }
  }

  const nodes = tasks.map(task => {
    const spot = position.get(task.id);
    const tone = task.difficulty === 'high' ? 'high' : task.difficulty === 'medium' ? 'mid' : 'low';
    return `<g class="dag-node ${tone}" transform="translate(${spot.x},${spot.y})">`
      + `<rect width="${NODE_W}" height="${NODE_H}" rx="10"/>`
      + `<text class="dag-id" x="12" y="22">${escape(task.id)}</text>`
      + `<text class="dag-tier" x="${NODE_W - 12}" y="22" text-anchor="end">${escape(difficultyNames[task.difficulty] || task.difficulty || '')}</text>`
      + `<text class="dag-title" x="12" y="44">${escape(clip(task.title || task.id, 13))}</text>`
      + `<text class="dag-role" x="12" y="62">${escape(clip(roleName(task.role), 14))}</text>`
      + `</g>`;
  }).join('');

  return `<section class="panel dag-panel"><header class="panel-head"><h2>任务依赖图</h2>${badge(`${tasks.length} 个任务 · ${edges.length} 条依赖`, 'info')}</header>`
    + `<div class="dag-scroll"><svg class="dag" viewBox="0 0 ${width} ${height}" width="${width}" height="${height}" role="img" aria-label="任务依赖图">`
    + `<defs><marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">`
    + `<path d="M0,0 L10,5 L0,10 z" class="dag-arrow-head"/></marker></defs>`
    + edges.join('') + nodes + `</svg></div></section>`;
}

function clip(text, limit) {
  const value = String(text ?? '');
  return value.length > limit ? `${value.slice(0, limit)}…` : value;
}

/**
 * 门禁可视化：每道门禁一个横条，宽度 = 通过项 / 总项。
 * 一眼能看出「哪道门卡住了、卡几项」，比纯文字列表直观。
 */

function gateOverview(run) {
  const gates = array(run.gates);
  if (!gates.length) return '';
  // 同一道门可能算过多次（重试/重开讨论），只显示每道门最近一次。
  const latest = new Map();
  for (const gate of gates) latest.set(gate.id, gate);
  const rows = [...latest.values()].map(gate => {
    const checks = array(gate.checks);
    const passed = checks.filter(item => item.passed).length;
    const total = checks.length || 1;
    const ratio = Math.round((passed / total) * 100);
    const tone = gate.passed ? 'ok' : gate.verdict === 'waiting' ? 'wait' : 'bad';
    const failed = checks.filter(item => !item.passed);
    return `<li class="gate-bar ${tone}">
      <div class="gate-bar-head"><strong>${escape(gate.id)}</strong>
        <span class="gate-bar-count">${passed}/${total} 项通过</span>
        <span class="gate-bar-verdict">${gate.passed ? '通过' : gate.verdict === 'waiting' ? '等待' : '阻塞'}</span></div>
      <div class="gate-bar-track"><div class="gate-bar-fill" style="width:${ratio}%"></div></div>
      ${failed.length ? `<p class="gate-bar-note">未通过：${escape(failed.map(item => item.id || item.label).join('、'))}</p>` : ''}
    </li>`;
  }).join('');
  return `<section class="panel"><header class="panel-head"><h2>门禁总览</h2>${badge(`${latest.size} 道门禁`, 'info')}</header><ul class="gate-bars">${rows}</ul></section>`;
}

/**
 * 执行时间线：把事件按阶段分组，画成一条带节点的时间轴。
 * 让人看到「哪些步骤花了尝试、哪里失败过、人工卡在哪」。
 */

function executionTimeline(run) {
  const events = array(run.events);
  if (!events.length) return '';
  const marks = events.filter(event =>
    ['node.started', 'node.completed', 'node.failed', 'node.blocked', 'gate.checked',
     'human.approved', 'human.returned', 'agent.absent', 'agent.timeout', 'run.completed',
     'run.forked', 'budget.exceeded'].includes(event.type));
  const shown = marks.slice(-18);
  const toneOf = event => {
    if (/failed|timeout|absent/.test(event.type)) return 'bad';
    if (/blocked/.test(event.type)) return 'bad';
    if (/human/.test(event.type)) return 'wait';
    if (/gate/.test(event.type)) return 'gate';
    if (/completed/.test(event.type)) return 'ok';
    return '';
  };
  const items = shown.map((event, index) => {
    const current = state.selectedEvent && String(event.seq) === String(state.selectedEvent);
    return `<li class="timeline-item ${toneOf(event)} ${current ? 'current' : ''}">`
      + `<button type="button" class="timeline-dot" data-event="${escape(event.seq)}" title="${escape(event.title || event.type)}"></button>`
      + `<div class="timeline-body"><span class="timeline-seq">#${escape(event.seq)}</span>`
      + `<strong>${escape(clip(event.title || event.type, 22))}</strong>`
      + `<small>${escape(event.node || event.stage || '')} · ${escape(date(event.timestamp))}</small></div></li>`;
  }).join('');
  return `<section class="panel"><header class="panel-head"><h2>执行时间线</h2>`
    + `${badge(`最近 ${shown.length} / ${events.length} 条`, 'info')}</header>`
    + `<div class="timeline-scroll"><ol class="timeline">${items}</ol></div></section>`;
}

load();
