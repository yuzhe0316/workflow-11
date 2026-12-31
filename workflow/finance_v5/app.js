'use strict';

const $ = id => document.getElementById(id);
const paths = {
  grid:'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
  book:'M6 4h13v17H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2M4 19c0-1.1.9-2 2-2h13M8 8h7m-7 4h5',
  history:'M3 11a9 9 0 1 1 2 7M3 5v6h6m3-4v5l3 2',
  clock:'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0M12 7v5l3 2',
  building:'M2 21h20M5 18V10m5 8V10m4 8V10m5 8V10M3 7l9-5 9 5v1H3z',
  school:'m2 9 10-5 10 5-10 5zM6 12v5q6 5 12 0v-5M22 10v6',
  calendar:'M4 5h16a1 1 0 0 1 1 1v14H3V6a1 1 0 0 1 1-1M8 3v4m8-4v4M3 10h18M7 15h3',
  right:'m9 6 6 6-6 6', down:'m6 9 6 6 6-6', plus:'M5 12h14M12 5v14',
  reset:'M3 10a9 9 0 1 1 2 8m-2-14v6h6',
  check:'m4 12 5 5L20 6', close:'m6 6 12 12M6 18 18 6',
  search:'M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0m-2 5 6 6',
  wallet:'M19 8H5a2 2 0 0 1 0-4h12v4M3 6v12a2 2 0 0 0 2 2h15V8m1 5h-6v3h6z',
  bill:'M5 3h14v18l-4-2-3 2-3-2-4 2zM9 8h6m-6 5h4',
  chart:'M4 20V9m6 11V4m6 16v-7m5 7H2',
  arrow:'M5 12h14m-6-6 6 6-6 6',
  download:'M12 3v12m0 0-4-4m4 4 4-4M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2',
  shield:'M12 3l7 3v5c0 4.5-3 8.3-7 10-4-1.7-7-5.5-7-10V6zM9.5 12l1.8 1.8L15 10'
};
function icon(name) {
  return `<svg class="glyph" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${paths[name]}"/></svg>`;
}
document.querySelectorAll('[data-icon]').forEach(el => el.outerHTML = icon(el.dataset.icon));

const palette = ['#285ef5', '#07a798', '#f4a230', '#6b9bfc', '#f07868', '#344568'];
const pages = {overview:'财务概览', ledger:'报销台账', budgets:'预算管理', reports:'对账报表', audit:'审计记录'};
const statuses = {approved:'已通过', pending:'待初审', review_l2:'待终审', rejected:'已驳回', withdrawn:'已撤回'};
const escapeHTML = value => String(value ?? '').replace(/[&<>"']/g, s =>
  ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[s]));
const options = pairs => pairs.map(([v, t]) => `<option value="${escapeHTML(v)}">${escapeHTML(t)}</option>`).join('');
const money = cents => (cents / 100).toLocaleString('zh-CN', {minimumFractionDigits:2, maximumFractionDigits:2});
const yuan = cents => '¥' + money(cents);
const percent = (n, total) => (total ? n / total * 100 : 0).toFixed(1) + '%';
const sum = rows => rows.reduce((n, c) => n + c.amount, 0);
const countRows = rows => rows.reduce((n, c) => n + (c.count ?? 1), 0);
const summaryRows = () => state.data.totals ?? state.data.claims;
const monthOf = c => Number(c.date.slice(5, 7));
const number = id => 'BX' + String(id).padStart(6, '0');
const byId = id => state.data.claims.find(c => c.id === Number(id));
const college = id => state.data.departments.find(d => d.id === id);
const state = {
  view:'overview', page:1, cumulative:false, data:null, current:null,
  editingId:null, adjustDept:null, writing:false, selected:new Set(), batchMode:'approved'
};
const roleOf = () => $('role').value;
const isFinance = () => roleOf() === 'finance';
const isDirector = () => roleOf() === 'director';
const isStaff = () => isFinance() || isDirector();
const isTeacher = () => ['teacher', 'teacher2'].includes(roleOf());
const largeThreshold = () => state.data?.policy?.large_threshold ?? 1000000;
const warnPct = () => state.data?.policy?.warn_pct ?? 75;
const dangerPct = () => state.data?.policy?.danger_pct ?? 85;
const approved = list => list.filter(c => c.status === 'approved');
const pending = list => list.filter(c => c.status === 'pending');
const inReviewL2 = list => list.filter(c => c.status === 'review_l2');
const awaiting = list => list.filter(c => c.status === 'pending' || c.status === 'review_l2');
const empty = s => `<div class="empty">${s}</div>`;
const size = 10;

async function api(path, payload) {
  const config = payload ? {
    method:'POST', headers:{'Content-Type':'application/json'},
    body:JSON.stringify(payload)
  } : {cache:'no-store'};
  const res = await fetch('/api/' + path, config);
  const data = await res.json();
  if (res.status === 401 && path !== 'login') signedOut('登录已失效，请重新登录。');
  if (!res.ok) throw new Error(data.error || '操作失败，请重试');
  return data;
}

async function load() {
  const request = state.request = Symbol();
  $('issue').hidden = true;
  $('reload').disabled = true;
  try {
    const data = await api('dashboard');
    if (request !== state.request) return false;
    const dept = data.departments.map(d => [d.id, d.name]);
    const cats = data.categories.map(c => [c, c]);
    const months = Array.from({length:12}, (_, i) => [i+1, '2026 年 ' + (i+1) + ' 月']);
    for (const [id, values] of Object.entries({
      departmentFilter:[['','全部学院'], ...dept], department:dept,
      categoryFilter:[['','全部类别'], ...cats], category:cats,
      monthFilter:[['','2026 全年'], ...months]
    })) {
      const el = $(id), prev = el.value;
      el.innerHTML = options(values);
      if (prev && values.some(([k]) => String(k) === prev)) el.value = prev;
    }
    state.data = data;
    const validPending = new Set(pending(data.claims).map(c => c.id));
    for (const id of [...state.selected]) {
      if (!validPending.has(id)) state.selected.delete(id);
    }
    render();
    return true;
  } catch {
    if (request !== state.request) return false;
    $('issue').hidden = false;
    $('error').textContent = state.data ? '未能同步最新数据，重新读取后可继续操作。' : '未能读取财务数据，请检查服务连接。';
    return false;
  } finally {
    if (request === state.request) {
      $('loading').hidden = true;
      $('reload').disabled = false;
      $('newClaim').disabled = !$('issue').hidden;
    }
  }
}

function period(month = Number($('monthFilter').value)) {
  if (!month) return '全年';
  return state.cumulative && month > 1 ? '1 至 ' + month + ' 月' : month + ' 月';
}

function filterClaims({year=false, allCategories=false, summary=false} = {}) {
  const department = $('departmentFilter').value;
  const category = $('categoryFilter').value;
  const month = Number($('monthFilter').value);
  return (summary ? summaryRows() : state.data.claims).filter(c =>
    (!department || department === c.department) &&
    (year || !month || (state.cumulative ? monthOf(c) <= month : monthOf(c) === month)) &&
    (allCategories || !category || category === c.category));
}

function annual(id) {
  const departments = state.data.departments.filter(d => !id || d.id === id);
  const budget = departments.reduce((n, d) => n + d.budget, 0);
  const spent = sum(approved(summaryRows()).filter(c => !id || c.department === id));
  const pendingSum = sum(awaiting(summaryRows()).filter(c => !id || c.department === id));
  const pct = budget ? spent / budget * 100 : 0;
  const level = pct >= dangerPct() ? 'danger' : pct >= warnPct() ? 'warn' : 'normal';
  return {budget, spent, left:budget - spent, pendingSum, pct, level};
}

function metrics(list) {
  const {budget, spent, left} = annual($('departmentFilter').value);
  const paid = approved(list), queue = awaiting(list), l2 = inReviewL2(list);
  const metric = (label, symbol, value, detail) =>
    `<div class="metric"><span>${icon(symbol)}${label}</span><strong>${value}</strong><small>${detail}</small></div>`;
  $('metrics').innerHTML = metric('年度预算余额', 'wallet', yuan(left), '年度总预算　' + yuan(budget))
    + metric('已批支出', 'bill', yuan(sum(paid)), '已通过　' + countRows(paid) + ' 笔')
    + metric('在途待审', 'clock', yuan(sum(queue)),
        `待初审 ${countRows(pending(list))} 笔 · 待终审 ${countRows(l2)} 笔`)
    + metric('年度预算执行率', 'chart', percent(spent, budget), progress(spent, budget));
}

function progress(spent, budget, level='normal') {
  const cls = level === 'danger' ? ' trackDanger' : level === 'warn' ? ' trackWarn' : '';
  return `<span class="track${cls}"><span style="width:${Math.min(100, budget ? spent / budget * 100 : 0).toFixed(1)}%"></span></span>`;
}

function trend() {
  const annualList = filterClaims({year:true,summary:true});
  const months = Array.from({length:12}, (_, i) => {
    const list = annualList.filter(c => state.cumulative ? monthOf(c) <= i+1 : monthOf(c) === i+1);
    return {paid:sum(approved(list)), waiting:sum(awaiting(list)), count:countRows(approved(list))};
  });
  const max = Math.max(...months.flatMap(m => [m.paid,m.waiting]));
  const unit = max >= 1000000 ? 1000000 : 100;
  const raw = Math.max(max / (unit*4), 0.01);
  const step = Math.pow(10, Math.floor(Math.log10(raw)));
  const tick = Math.ceil(raw / step) * step;
  const y = v => 100 - (v / unit / (tick * 4)) * 100;
  const x = i => (i + 0.5) * (100 / 12);
  const line = key => months.map((m, i) => i ?
    `C ${i*100/12} ${y(months[i-1][key])} ${i*100/12} ${y(m[key])} ${x(i)} ${y(m[key])}` :
    `M ${x(0)} ${y(m[key])}`).join(' ');
  const selected = Number($('monthFilter').value);
  const axis = [4,3,2,1,0].map(n => `<span>${+(n*tick).toFixed(2)}</span>`).join('');
  $('trendScope').textContent = unit === 100 ? '单位 · 元' : '单位 · 万元';
  $('trendChart').innerHTML = `<div class="legend"><span>已批支出</span><span>待审金额</span></div>
    <div class="plot">
      <div class="yaxis">${axis}</div>
      <svg class="lines" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
        <defs><linearGradient id="area" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="#316cff" stop-opacity=".23"/><stop offset="100%" stop-color="#316cff" stop-opacity=".015"/>
        </linearGradient></defs>
        <path d="${line('paid')} L${x(11)} 100 L${x(0)} 100 Z" fill="url(#area)"/>
        <path d="${line('waiting')}" fill="none" stroke="#efa237" stroke-dasharray="4 4" stroke-width="2"/>
        <path d="${line('paid')}" fill="none" stroke="#245cf4" stroke-width="2.6"/>
      </svg>
      ${months.map((m, i) => `<button data-month="${i+1}" aria-pressed="${i+1 === selected}"
        aria-label="${period(i+1)}，已批 ${yuan(m.paid)}，待审 ${yuan(m.waiting)}">
        <i style="top:${y(m.paid)}%"></i><b>${i+1} 月</b></button>`).join('')}
    </div>`;
  $('trendChart').querySelectorAll('[data-month]').forEach((el, i) => {
    const m = months[i];
    hint(el, `<b>${period(i+1)}</b>
      <span>已批 ${m.count} 笔　${yuan(m.paid)}</span><span>待审金额　${yuan(m.waiting)}</span>`);
    el.onclick = () => {
      $('monthFilter').value = selected === i+1 ? '' : String(i+1);
      render();
    };
  });
}

function distribution() {
  const paid = approved(filterClaims({allCategories:true,summary:true}));
  const total = sum(paid);
  const rows = state.data.categories.map((name, i) => {
    const list = paid.filter(c => c.category === name);
    return {name, color:palette[i%palette.length], amount:sum(list), count:countRows(list)};
  });
  const selected = $('categoryFilter').value;
  const current = rows.find(r => r.name === selected);
  let angle = 0;
  const arcs = rows.map(r => {
    const length = total ? 100 * r.amount / total : 0;
    const arc = length > 0 ? `<circle cx="60" cy="60" r="50" pathLength="100" stroke="${r.color}"
      data-segment="${escapeHTML(r.name)}" stroke-dasharray="${length - Math.min(.55, length/8)} 100"
      stroke-dashoffset="${-angle}"/>` : '';
    angle += length;
    return arc;
  });
  $('categoryScope').textContent = period() + '已批';
  $('categoryChart').innerHTML = `<div class="ring">
    <svg viewBox="0 0 120 120" fill="none" stroke-width="14" aria-hidden="true">
      <circle cx="60" cy="60" r="50" stroke="#f1f4f8"/>${arcs.join('')}
    </svg>
    <div><strong id="ringCount"></strong><span id="ringTitle"></span></div></div>
    <div class="breakdown">${rows.map(r =>
      `<button data-category="${escapeHTML(r.name)}" aria-pressed="${selected === r.name}">
        <i style="background:${r.color}"></i>${escapeHTML(r.name)}<b>${percent(r.amount,total)}</b></button>`
    ).join('')}</div>`;
  function focus(row) {
    $('ringCount').textContent = (row ? row.count : countRows(paid)) + ' 笔';
    $('ringTitle').textContent = row ? row.name : '已批报销';
    $('categoryChart').querySelectorAll('[data-segment]').forEach(el => {
      el.classList.toggle('faded', !!row && row.name !== el.dataset.segment);
    });
  }
  focus(current);
  $('categoryChart').querySelectorAll('[data-segment], [data-category]').forEach(el => {
    const row = rows.find(r => r.name === (el.dataset.category || el.dataset.segment));
    hint(el, `<b>${escapeHTML(row.name)} · ${row.count} 笔</b><span>已批支出　${yuan(row.amount)}</span>`);
    el.onmouseenter = () => focus(row);
    el.onmouseleave = () => focus(current);
    el.onclick = () => {
      $('categoryFilter').value = row.name === selected ? '' : row.name;
      render();
    };
  });
}

function hint(el, html) {
  const tip = $('tip');
  function move(e) {
    tip.hidden = false;
    tip.innerHTML = html;
    tip.style.left = Math.min(e.clientX + 15, innerWidth - tip.offsetWidth - 12) + 'px';
    tip.style.top = Math.max(12, Math.min(e.clientY - 50, innerHeight - tip.offsetHeight - 12)) + 'px';
  }
  el.addEventListener('mousemove', move);
  el.addEventListener('mouseleave', () => tip.hidden = true);
}
window.addEventListener('scroll', () => $('tip').hidden = true);

function budgets() {
  const rows = state.data.departments.map(d => ({...d, ...annual(d.id)}));
  $('budgetRows').innerHTML = `<div class="budgetLine"><span>学院</span><span>已批支出</span><span>年度预算</span><span>执行率</span></div>` +
    rows.map(d => `<button class="budgetLine" data-department="${escapeHTML(d.id)}"
      aria-pressed="${d.id === $('departmentFilter').value}">
      <b>${escapeHTML(d.name)}</b><span>${money(d.spent)}</span><span>${money(d.budget)}</span>
      <span>${progress(d.spent, d.budget, d.level)}<span>${percent(d.spent, d.budget)}</span></span>${icon('right')}</button>`).join('');
  $('budgetRows').querySelectorAll('button').forEach((el, i) => {
    const d = rows[i];
    hint(el, `<b>${escapeHTML(d.name)}</b><span>年度余额　${yuan(d.left)}</span><span>查看全年全部类别已批${isStaff() ? '明细' : '汇总与本人明细'}</span>`);
    el.onclick = () => {
      clear();
      $('departmentFilter').value = d.id;
      $('statusFilter').value = 'approved';
      navigate('ledger');
    };
  });
}

function waiting(list) {
  const rows = (isDirector() ? inReviewL2(list) : pending(list)).sort(latest);
  $('queueCount').textContent = rows.length + ' 笔';
  $('queue').innerHTML = rows.slice(0, 4).map(c =>
    `<button class="waiting" data-detail="${c.id}">
      <span class="avatar">${escapeHTML(c.applicant.slice(0,1))}</span>
      <span><b>${escapeHTML(c.title)}</b><small>${escapeHTML(c.applicant)} · ${escapeHTML(college(c.department).name)}${c.amount >= largeThreshold() ? ' · 大额二级' : ''}</small></span>
      <strong>${yuan(c.amount)}</strong>${icon('right')}</button>`).join('') || empty(isDirector() ? '暂无待主管终审的大额报销' : '当前范围暂无待初审报销');
}

function latest(a,b) { return b.date.localeCompare(a.date) || b.id - a.id; }
function status(c) { return `<span class="status ${c.status}">${statuses[c.status] || escapeHTML(c.status)}</span>`; }
function view(c) {
  if (isFinance() && c.status === 'pending') return `<button class="link viewClaim" data-detail="${c.id}">初审</button>`;
  if (isDirector() && c.status === 'review_l2') return `<button class="link viewClaim" data-detail="${c.id}">终审</button>`;
  if (isTeacher() && (c.status === 'rejected' || c.status === 'withdrawn')) return `<button class="link viewClaim" data-detail="${c.id}">重提</button>`;
  return `<button class="link viewClaim" data-detail="${c.id}">查看</button>`;
}

function table(id, rows, headers, row, cls='') {
  const count = Math.max(1, Math.ceil(rows.length / size));
  state.page = Math.min(count, Math.max(1, state.page));
  const start = (state.page - 1) * size;
  $(id).innerHTML = `<table class="${cls}"><thead><tr>${headers.map(h => `<th>${h}</th>`).join('')}</tr></thead>
    <tbody>${rows.slice(start,start+size).map(row).join('')}</tbody></table>` +
    (rows.length ? `<div class="pagination">
      <button data-page="-1" ${state.page === 1 ? 'disabled' : ''}>上一页</button>${state.page} / ${count}
      <button data-page="1" ${state.page === count ? 'disabled' : ''}>下一页</button></div>` : empty('暂无匹配记录'));
}

function updateBatchBar() {
  if (!isFinance() || state.selected.size === 0 || state.view !== 'ledger') {
    $('batchBar').hidden = true;
    return;
  }
  const chosen = [...state.selected].map(id => byId(id)).filter(Boolean);
  const large = chosen.filter(c => c.amount >= largeThreshold()).length;
  $('batchSummary').textContent = `已选 ${chosen.length} 笔待初审 · 合计 ${yuan(sum(chosen))}` + (large ? `（其中 ${large} 笔将转终审）` : '');
  $('batchBar').hidden = false;
}

function ledger() {
  const q = $('search').value.trim().toLowerCase(), s = $('statusFilter').value;
  const rows = filterClaims().filter(c => (!s || s === c.status) &&
    [c.applicant, c.title, number(c.id), c.invoice_no || ''].some(x => x.toLowerCase().includes(q))).sort(latest);
  $('ledgerCount').textContent = `${isStaff()?'共':'本人'} ${rows.length} 笔　申请合计　${yuan(sum(rows))}`;
  if (!isStaff() && s === 'approved' && !q && Array.isArray(state.data.totals)) {
    const total = document.createElement('div');
    total.id = 'scopeTotal';
    const dept = $('departmentFilter').selectedOptions[0].textContent;
    const category = $('categoryFilter').value || '全部类别';
    const amount = sum(approved(filterClaims({summary:true})));
    total.textContent = `全校匿名汇总 · ${dept} · ${period()} · ${category} · 已批 ${yuan(amount)}`;
    $('ledgerCount').append(total);
  }
  const pageRows = rows.slice((state.page - 1) * size, state.page * size);
  const pagePending = pageRows.filter(c => c.status === 'pending');
  const allChecked = pagePending.length > 0 && pagePending.every(c => state.selected.has(c.id));
  const lead = isFinance()
    ? `<input type="checkbox" id="selectAllPending" class="checkBox" aria-label="全选本页待初审" ${allChecked ? 'checked' : ''} ${pagePending.length ? '' : 'disabled'}>`
    : '';
  const headers = isFinance()
    ? [lead, '报销单号','申请日期','报销事由','申请人','学院','费用类型','金额（元）','状态','操作']
    : ['报销单号','申请日期','报销事由','申请人','学院','费用类型','金额（元）','状态','操作'];
  table('entries', rows, headers, c => {
    const meta = [c.invoice_no ? `<span class="invTag">${escapeHTML(c.invoice_no)}</span>` : '',
                  c.revision > 1 ? `<span class="revTag">V${c.revision}</span>` : '',
                  c.amount >= largeThreshold() ? `<span class="l2Tag">大额</span>` : ''].filter(Boolean).join('');
    const box = isFinance()
      ? `<td class="checkCell">${c.status === 'pending'
          ? `<input type="checkbox" class="checkBox batchCheck" data-check-id="${c.id}" aria-label="选择 ${number(c.id)}" ${state.selected.has(c.id) ? 'checked' : ''}>`
          : ''}</td>`
      : '';
    return `<tr data-claim-id="${c.id}">${box}
      <td>${number(c.id)}</td><td>${escapeHTML(c.date)}</td>
      <td title="${escapeHTML(c.title)}"><div class="titleCell"><span>${escapeHTML(c.title)}</span>${meta}</div></td>
      <td title="${escapeHTML(c.applicant)}">${escapeHTML(c.applicant)}</td>
      <td>${escapeHTML(college(c.department).name)}</td><td>${escapeHTML(c.category)}</td>
      <td>${money(c.amount)}</td><td>${status(c)}</td><td>${view(c)}</td></tr>`;
  }, isFinance() ? 'financeLedger' : '');
  updateBatchBar();
}

function renderBudgetsView() {
  const rows = state.data.departments.map(d => ({...d, ...annual(d.id)}));
  const danger = rows.filter(r => r.level === 'danger');
  const warn = rows.filter(r => r.level === 'warn');
  const totalBudget = rows.reduce((n, r) => n + r.budget, 0);
  const totalSpent = rows.reduce((n, r) => n + r.spent, 0);
  const levelLabel = {danger:'红线预警', warn:'接近红线', normal:'运行正常'};
  $('alertSummary').innerHTML = `
    <div class="alertChip alertNormal"><span>全校年度总预算</span><strong>${yuan(totalBudget)}</strong><small>累计已批 ${percent(totalSpent, totalBudget)}</small></div>
    <div class="alertChip alertWarn"><span>接近红线（≥${warnPct()}%）</span><strong>${warn.length} 个学院</strong><small>${warn.map(d=>d.name).join('、') || '暂无'}</small></div>
    <div class="alertChip alertDanger"><span>红线预警（≥${dangerPct()}%）</span><strong>${danger.length} 个学院</strong><small>${danger.map(d=>d.name).join('、') || '暂无'}</small></div>
    <div class="alertChip alertInfo"><span>大额二级复核门槛</span><strong>${yuan(largeThreshold())}</strong><small>超额需主管终审</small></div>`;
  $('budgetCards').innerHTML = rows.map(d => `
    <article class="deptCard level-${d.level}" data-budget-dept="${escapeHTML(d.id)}">
      <div class="deptHead">
        <div><h3>${escapeHTML(d.name)}</h3><span class="alertBadge badge-${d.level}">${levelLabel[d.level]}</span></div>
        ${isDirector() ? `<button class="toolBtn adjustBtn" data-adjust="${escapeHTML(d.id)}" type="button">调整预算</button>` : ''}
      </div>
      <div class="deptNums">
        <div><small>年度预算</small><strong class="deptBudget">${yuan(d.budget)}</strong></div>
        <div><small>已批支出</small><strong>${yuan(d.spent)}</strong></div>
        <div><small>可用余额</small><strong>${yuan(d.left)}</strong></div>
      </div>
      <div class="deptBar">${progress(d.spent, d.budget, d.level)}<span>${percent(d.spent, d.budget)}</span></div>
      <div class="deptFoot"><span>在途待审（初审+终审）</span><b>${yuan(d.pendingSum)}</b></div>
    </article>`).join('');
  const adjs = state.data.adjustments || [];
  $('adjustCount').textContent = `共 ${adjs.length} 条调剂记录`;
  $('adjustTable').innerHTML = adjs.length ? `<table class="adjustLog"><thead><tr>
    <th>调剂时间</th><th>学院</th><th>调剂前（元）</th><th>调剂额（元）</th><th>调剂后（元）</th><th>调剂说明</th><th>操作人</th>
    </tr></thead><tbody>${adjs.map(a => `<tr data-adjust-id="${a.id}">
      <td>${escapeHTML(a.time)}</td><td>${escapeHTML(college(a.department)?.name || a.department)}</td>
      <td>${money(a.before_budget)}</td>
      <td class="${a.delta > 0 ? 'deltaPlus' : 'deltaMinus'}">${a.delta > 0 ? '+' : '-'}${money(Math.abs(a.delta))}</td>
      <td>${money(a.after_budget)}</td><td title="${escapeHTML(a.reason)}">${escapeHTML(a.reason)}</td>
      <td>${escapeHTML(a.actor)}</td></tr>`).join('')}</tbody></table>` : empty('暂无预算调剂记录，主管可点击上方学院卡片执行预算调剂');
}

function renderReportsView() {
  const all = summaryRows();
  const paid = approved(all), l1 = pending(all), l2 = inReviewL2(all);
  const {budget, spent, left} = annual('');
  const largeApproved = state.data.claims.filter(c => c.status === 'approved' && c.amount >= largeThreshold());
  $('reportKpis').innerHTML = `
    <div class="kpiBox"><span>年度总预算</span><strong>${yuan(budget)}</strong><small>六学院合计</small></div>
    <div class="kpiBox"><span>已批总支出</span><strong>${yuan(spent)}</strong><small>${countRows(paid)} 笔 · 执行率 ${percent(spent, budget)}</small></div>
    <div class="kpiBox"><span>年度可用余额</span><strong>${yuan(left)}</strong><small>实时可支配额度</small></div>
    <div class="kpiBox"><span>在途待审</span><strong>${yuan(sum(l1) + sum(l2))}</strong><small>初审 ${countRows(l1)} 笔 · 终审 ${countRows(l2)} 笔</small></div>
    <div class="kpiBox"><span>大额已批单</span><strong>${largeApproved.length} 笔</strong><small>≥ ${yuan(largeThreshold())}（当前视角）</small></div>`;
  const cats = state.data.categories;
  const depts = state.data.departments;
  const cell = (deptId, cat) => sum(paid.filter(c => c.department === deptId && c.category === cat));
  const colTotals = cats.map(cat => sum(paid.filter(c => c.category === cat)));
  const grandTotal = sum(paid);
  $('crossMatrix').innerHTML = `<table class="matrixTable"><thead><tr>
    <th>学院</th>${cats.map(c => `<th>${escapeHTML(c)}</th>`).join('')}<th>已批合计</th><th>执行率</th>
    </tr></thead><tbody>${depts.map(d => {
      const vals = cats.map(cat => cell(d.id, cat));
      const rowSum = vals.reduce((a, b) => a + b, 0);
      return `<tr><td class="rowHead">${escapeHTML(d.name)}</td>${vals.map((v, i) => `<td>
        <button type="button" class="cellBtn" data-matrix-dept="${escapeHTML(d.id)}" data-matrix-cat="${escapeHTML(cats[i])}">${money(v)}</button>
      </td>`).join('')}<td class="totalCol">${money(rowSum)}</td><td>${percent(rowSum, d.budget)}</td></tr>`;
    }).join('')}
    <tr class="grandRow"><td class="rowHead">全校合计</td>${colTotals.map(v => `<td>${money(v)}</td>`).join('')}
      <td class="totalCol">${money(grandTotal)}</td><td>${percent(grandTotal, budget)}</td></tr></tbody></table>`;
}

function audit() {
  const claims = new Map(filterClaims().map(c => [c.id,c]));
  const rows = state.data.audit.filter(a => claims.has(a.claim_id)).sort((a,b) => b.id - a.id);
  $('auditCount').textContent = '共 ' + rows.length + ' 条';
  table('events', rows, ['操作时间','报销单号','操作','操作人','报销事由','金额（元）','详情'], a => {
    const c = claims.get(a.claim_id);
    return `<tr data-event-id="${a.id}"><td>${escapeHTML(a.time.replace('T',' '))}</td>
      <td>${number(a.claim_id)}</td><td>${escapeHTML(a.action)}</td>
      <td>${escapeHTML(a.actor)}</td><td title="${escapeHTML(c.title)}">${escapeHTML(c.title)}</td>
      <td>${money(c.amount)}</td><td>${view(c)}</td></tr>`;
  });
}

function render() {
  if (!state.data) return;
  $('tip').hidden = true;
  $('badge').textContent = pending(state.data.claims).length;
  $('badgeL2').textContent = inReviewL2(state.data.claims).length;
  for (const option of $('monthFilter').options) {
    if (option.value) option.textContent = '2026 年 ' + period(Number(option.value));
  }
  const range = state.cumulative && $('monthFilter').value && ['overview','ledger','audit'].includes(state.view)
    ? ' · ' + period() : '';
  $('location').textContent = $('heading').textContent = pages[state.view] + range;
  $('filters').hidden = ['budgets','reports'].includes(state.view);
  for (const name of Object.keys(pages)) $(name).hidden = name !== state.view;
  for (const btn of document.querySelectorAll('[data-view]')) {
    if (btn.dataset.view === state.view) btn.setAttribute('aria-current','page');
    else btn.removeAttribute('aria-current');
  }
  if (state.view === 'overview') {
    const list = filterClaims({summary:true});
    metrics(list);
    trend();
    distribution();
    budgets();
    waiting(filterClaims());
  } else if (state.view === 'ledger') ledger();
  else if (state.view === 'budgets') renderBudgetsView();
  else if (state.view === 'reports') renderReportsView();
  else audit();
}

function navigate(view) {
  state.view = view;
  state.page = 1;
  render();
  window.scrollTo(0,0);
}
function clear() {
  for (const id of ['departmentFilter','monthFilter','categoryFilter','search','statusFilter']) $(id).value = '';
  state.cumulative = false;
  state.selected.clear();
  document.querySelectorAll('[data-mode]').forEach(el =>
    el.setAttribute('aria-pressed', String(el.dataset.mode === 'monthly')));
  state.page = 1;
}
function resetWorkspace() {
  state.request = null;
  state.view = 'overview';
  state.editingId = null;
  state.adjustDept = null;
  clear();
  clearTimeout(toastTimer);
  $('toast').hidden = $('tip').hidden = true;
  for (const dialog of document.querySelectorAll('dialog[open]')) dialog.close();
  $('applicant').defaultValue = '';
  $('claimForm').reset();
  $('reason').value = '';
  $('decisionActions').hidden = $('reasonLabel').hidden = true;
  $('batchBar').hidden = true;
  state.data = null;
  state.current = null;
  for (const name of Object.keys(pages)) $(name).hidden = true;
  for (const id of ['entries','events','queue','claimDetails','detailId','badge','badgeL2','ledgerCount','auditCount',
                    'queueCount','decisionError','formError','toast','tip','budgetHint','metrics','budgetRows',
                    'categoryChart','trendChart','identity','avatar','error','alertSummary','budgetCards',
                    'adjustTable','reportKpis','crossMatrix']) $(id).replaceChildren();
  window.scrollTo(0,0);
}

function signedOut(message='') {
  resetWorkspace();
  $('role').value = '';
  document.body.classList.add('signedOut');
  $('login').hidden = false;
  $('loginForm').reset();
  $('loginError').textContent = message;
  $('username').focus();
}

function signedIn(account) {
  if (!['teacher','teacher2','finance','director'].includes(account)) return signedOut('请使用教学账号登录。');
  resetWorkspace();
  $('role').value = account;
  const option = $('role').selectedOptions[0];
  $('applicant').defaultValue = option.dataset.name || '';
  $('identity').textContent = option.textContent;
  $('avatar').textContent = isDirector() ? '主' : isFinance() ? '财' : '教';
  $('newClaim').hidden = !isTeacher();
  $('reviewQueue').hidden = !isFinance();
  $('finalQueue').hidden = !isDirector();
  $('queueTitle').textContent = isDirector() ? '待终审（大额）' : isFinance() ? '待初审' : '我的待审';
  $('navLedger').lastChild.textContent = isStaff() ? '报销台账' : '我的报销';
  $('loginForm').reset();
  $('login').hidden = true;
  document.body.classList.remove('signedOut');
  $('loading').hidden = false;
  $('newClaim').disabled = true;
  load();
}

const loginChannel = typeof BroadcastChannel === 'function'
  ? new BroadcastChannel('campus-finance:' + new URL('.',location.href).pathname) : null;
let sessionGeneration = 0;
if (loginChannel) loginChannel.onmessage = () => {
  sessionGeneration++;
  if ($('login').hidden) signedOut('其他窗口更改了登录状态，请重新登录。');
};

async function restoreSession() {
  const generation = sessionGeneration;
  try {
    const session = await api('session');
    if (generation !== sessionGeneration) return;
    if (session.role) signedIn(session.role);
  } catch {
    $('loginError').textContent = '暂时无法读取登录状态，请检查本地服务。';
  } finally {
    $('loginSubmit').disabled = false;
  }
}

$('loginForm').oninput = () => $('loginError').textContent = '';
for (const button of document.querySelectorAll('.sampleAccount')) {
  button.onclick = () => {
    $('username').value = button.dataset.account;
    $('password').value = button.querySelector('code:last-of-type').textContent;
    $('loginError').textContent = '';
    $('loginSubmit').focus();
  };
}
$('loginForm').onsubmit = async event => {
  event.preventDefault();
  if ($('loginSubmit').disabled) return;
  const username = $('username').value.trim(), password = $('password').value;
  if (!username) return warn('loginError','请输入教学账号。','username');
  if (!password) return warn('loginError','请输入示例密码。','password');
  $('loginError').textContent = '';
  const controls = Array.from($('loginForm').elements);
  controls.forEach(el => el.disabled = true);
  try {
    const result = await api('login', {username,password});
    signedIn(result.role);
    loginChannel?.postMessage('changed');
  } catch (error) {
    $('password').value = '';
    $('loginError').textContent = error instanceof TypeError ? '无法连接本地服务，请稍后重试。' : error.message;
  } finally {
    controls.forEach(el => el.disabled = false);
    if (!$('login').hidden) $('password').focus();
  }
};
$('logout').onclick = async () => {
  if (state.writing || $('logout').disabled) return;
  $('logout').disabled = true;
  try {
    await api('logout', {});
    signedOut();
    loginChannel?.postMessage('changed');
  } catch {
    notify('退出登录未完成，请确认本地服务可用后重试。');
  } finally {
    $('logout').disabled = false;
  }
};

function budgetHint(id) {
  const {left} = annual(id);
  return `<span>${escapeHTML(college(id).name)} · 可用预算</span><b>${yuan(left)}</b>`;
}

function create(existing=null) {
  if (!isTeacher() || !$('issue').hidden || !state.data) return;
  $('claimForm').reset();
  state.editingId = existing ? existing.id : null;
  $('createTitle').textContent = existing ? `修改并重提 · ${number(existing.id)}` : '新增报销';
  $('submitClaim').textContent = existing ? '重新提交报销' : '提交报销';
  if (existing) {
    $('title').value = existing.title;
    $('department').value = existing.department;
    $('category').value = existing.category;
    $('amount').value = (existing.amount / 100).toFixed(2);
    $('invoiceNo').value = existing.invoice_no || '';
    $('notes').value = existing.notes || '';
  } else {
    if ($('departmentFilter').value) $('department').value = $('departmentFilter').value;
    if ($('categoryFilter').value) $('category').value = $('categoryFilter').value;
  }
  $('budgetHint').innerHTML = budgetHint($('department').value);
  $('formError').textContent = '';
  $('createDialog').showModal();
  $('title').focus();
}

function detail(id) {
  const c = byId(id);
  if (!c) return;
  state.current = c.id;
  const canL1 = isFinance() && c.status === 'pending' && $('issue').hidden;
  const canL2 = isDirector() && c.status === 'review_l2' && $('issue').hidden;
  const canWithdraw = isTeacher() && c.status === 'pending' && $('issue').hidden;
  const canResubmit = isTeacher() && (c.status === 'rejected' || c.status === 'withdrawn') && $('issue').hidden;
  const isLarge = c.amount >= largeThreshold();
  $('detailTitle').textContent = canL2 ? '主管大额终审' : canL1 ? '财务初审' : '报销详情';
  $('detailId').textContent = number(c.id) + (c.revision > 1 ? ` · 第 ${c.revision} 版` : '');
  $('decisionError').textContent = $('reason').value = '';
  $('reasonLabel').hidden = !(canL1 || canL2 || canWithdraw);
  $('reasonLabel').firstChild.textContent = canWithdraw ? '撤回说明（选填）' : canL2 ? '终审意见' : '初审意见';
  $('reason').placeholder = canWithdraw ? '选填撤回原因，撤回后可修改重提' : '驳回时请填写原因';
  $('approve').hidden = $('reject').hidden = !canL1;
  $('approve').innerHTML = icon('check') + (isLarge ? '初审通过（转终审）' : '批准报销');
  $('finalApprove').hidden = $('finalReject').hidden = !canL2;
  $('withdrawBtn').hidden = !canWithdraw;
  $('resubmitBtn').hidden = !canResubmit;
  $('decisionActions').hidden = !(canL1 || canL2 || canWithdraw || canResubmit);
  const reasonLabel = c.status === 'rejected' ? '驳回原因' : c.status === 'withdrawn' ? '撤回说明' : '审批意见';
  $('claimDetails').innerHTML = `<div class="detailAmount">${yuan(c.amount)}${status(c)}</div>
    <h3>${escapeHTML(c.title)}${isLarge ? ' <span class="l2Tag">大额二级复核</span>' : ''}</h3>
    <dl><dt>申请人</dt><dd>${escapeHTML(c.applicant)}</dd>
    <dt>申请日期</dt><dd>${escapeHTML(c.date)}</dd>
    <dt>学院</dt><dd>${escapeHTML(college(c.department).name)}</dd>
    <dt>费用类型</dt><dd>${escapeHTML(c.category)}</dd>
    <dt>发票号</dt><dd>${escapeHTML(c.invoice_no || '未填写')}</dd>
    <dt>版本</dt><dd>第 ${c.revision || 1} 版</dd></dl>
    ${c.notes ? `<p>费用说明　${escapeHTML(c.notes)}</p>` : ''}
    ${c.reason ? `<p>${reasonLabel}　${escapeHTML(c.reason)}</p>` : ''}
    <div class="budgetHint">${budgetHint(c.department)}</div>`;
  $('detailDialog').showModal();
}

function warn(id, message, field) {
  $(id).textContent = message;
  if (field) $(field).focus();
}

let toastTimer;
function notify(text) {
  clearTimeout(toastTimer);
  $('toast').textContent = text;
  $('toast').hidden = false;
  toastTimer = setTimeout(() => $('toast').hidden = true, 3200);
}

async function save(path, payload, mode='create') {
  if (state.writing) return;
  const dialog = $(mode === 'create' ? 'createDialog' : 'detailDialog');
  const error = mode === 'create' ? 'formError' : 'decisionError';
  const controls = dialog.querySelectorAll('button,input,select,textarea');
  state.writing = true;
  $('logout').disabled = true;
  controls.forEach(el => el.disabled = true);
  $(error).textContent = '';
  try {
    const claim = await api(path, payload);
    dialog.close();
    if (mode === 'create') {
      state.editingId = null;
      clear();
      navigate('ledger');
    }
    const synced = await load();
    const msg = mode === 'create'
      ? (path.endsWith('/resubmit') ? '已重新提交' : '已提交')
      : statuses[claim.status];
    notify(`${number(claim.id)} ${msg}${synced ? '' : '，请重新读取列表'}`);
  } catch (e) {
    warn(error, e instanceof TypeError ? '连接中断，请刷新列表确认结果后再试。' : e.message);
  } finally {
    state.writing = false;
    $('logout').disabled = false;
    controls.forEach(el => el.disabled = false);
  }
}

function submit(e) {
  e.preventDefault();
  if (!isTeacher()) return;
  const department = $('department').value, category = $('category').value;
  const title = $('title').value.trim(), applicant = $('applicant').value.trim();
  const value = $('amount').value.trim();
  const invoice_no = $('invoiceNo').value.trim();
  const notes = $('notes').value.trim();
  if (!title) return warn('formError','请填写报销事由。','title');
  if (!applicant) return warn('formError','请填写申请人姓名。','applicant');
  if (!/^\d+(\.\d{1,2})?$/.test(value)) return warn('formError','请填写正数金额，最多保留两位小数。','amount');
  const [whole,fraction=''] = value.split('.');
  const amount = Number(whole) * 100 + Number(fraction.padEnd(2,'0'));
  if (!Number.isSafeInteger(amount) || amount <= 0) return warn('formError','请输入有效金额，至少 0.01 元。','amount');
  if (invoice_no && !/^[A-Za-z0-9][A-Za-z0-9-]{3,31}$/.test(invoice_no))
    return warn('formError','发票号码须为 4 至 32 位字母、数字或连字符。','invoiceNo');
  if (amount > annual(department).left) return warn('formError','报销金额超过学院可用预算。','amount');
  if (state.editingId) {
    save(`claims/${state.editingId}/resubmit`, {department,category,title,amount,invoice_no,notes}, 'create');
  } else {
    save('claims', {department,applicant,category,title,amount,invoice_no,notes}, 'create');
  }
}
function decide(decision) {
  if (!isFinance() || !state.current) return;
  const reason = $('reason').value.trim();
  if (decision === 'rejected' && !reason) return warn('decisionError','请填写驳回原因。','reason');
  save('claims/' + state.current + '/decision', {decision,reason}, 'decision');
}
function finalDecide(decision) {
  if (!isDirector() || !state.current) return;
  const reason = $('reason').value.trim();
  if (decision === 'rejected' && !reason) return warn('decisionError','请填写终审驳回原因。','reason');
  save('claims/' + state.current + '/final-decision', {decision,reason}, 'decision');
}
function withdrawCurrent() {
  if (!isTeacher() || !state.current) return;
  const reason = $('reason').value.trim();
  save('claims/' + state.current + '/withdraw', {reason}, 'withdraw');
}
function openBatch(mode) {
  if (!isFinance() || !state.selected.size) return;
  state.batchMode = mode;
  const chosen = [...state.selected].map(id => byId(id)).filter(Boolean);
  $('batchDialogTitle').textContent = mode === 'approved' ? '确认批量初审通过' : '确认批量驳回';
  $('batchDialogHint').innerHTML = `<span>已选 ${chosen.length} 笔待初审</span><b>合计 ${yuan(sum(chosen))}</b>`;
  $('batchReasonLabel').hidden = mode !== 'rejected';
  $('batchReason').value = '';
  $('batchError').textContent = '';
  $('confirmBatch').textContent = mode === 'approved' ? '批量通过' : '批量驳回';
  $('confirmBatch').className = mode === 'approved' ? 'primary' : 'reject';
  $('batchDialog').showModal();
  if (mode === 'rejected') $('batchReason').focus();
}
async function submitBatch(e) {
  e.preventDefault();
  if (state.writing || !isFinance() || !state.selected.size) return;
  const reason = $('batchReason').value.trim();
  if (state.batchMode === 'rejected' && !reason) return warn('batchError', '请填写统一驳回原因。', 'batchReason');
  const controls = $('batchDialog').querySelectorAll('button,textarea');
  state.writing = true;
  $('logout').disabled = true;
  controls.forEach(el => el.disabled = true);
  $('batchError').textContent = '';
  try {
    const res = await api('claims/batch-decision', {
      ids: [...state.selected],
      decision: state.batchMode,
      reason
    });
    state.selected.clear();
    $('batchDialog').close();
    await load();
    const extra = res.escalated_count ? `（${res.escalated_count} 笔大额转终审）` : '';
    notify(`已批量处理 ${res.count} 笔 · ${yuan(res.total_amount)}${extra}`);
  } catch (err) {
    warn('batchError', err instanceof TypeError ? '连接中断，请刷新后核对。' : err.message);
  } finally {
    state.writing = false;
    $('logout').disabled = false;
    controls.forEach(el => el.disabled = false);
  }
}
function openAdjust(deptId) {
  if (!isDirector() || !state.data) return;
  const d = college(deptId);
  if (!d) return;
  const info = annual(deptId);
  state.adjustDept = deptId;
  $('adjustDialogTitle').textContent = `调整预算 · ${d.name}`;
  $('adjustInfo').innerHTML = `<span>当前预算 ${yuan(info.budget)} · 已批 ${yuan(info.spent)}</span><b>可用 ${yuan(info.left)}</b>`;
  $('adjustForm').reset();
  $('adjustError').textContent = '';
  $('adjustDialog').showModal();
  $('adjustAmount').focus();
}
async function submitAdjust(e) {
  e.preventDefault();
  if (state.writing || !isDirector() || !state.adjustDept) return;
  const dir = Number($('adjustDirection').value);
  const raw = $('adjustAmount').value.trim();
  const reason = $('adjustReason').value.trim();
  if (!/^\d+(\.\d{1,2})?$/.test(raw)) return warn('adjustError', '请填写正数调剂金额，最多保留两位小数。', 'adjustAmount');
  const [whole, fraction=''] = raw.split('.');
  const cents = Number(whole) * 100 + Number(fraction.padEnd(2, '0'));
  if (!Number.isSafeInteger(cents) || cents <= 0) return warn('adjustError', '调剂金额须大于 0.00 元。', 'adjustAmount');
  if (!reason) return warn('adjustError', '请填写预算调剂说明。', 'adjustReason');
  const controls = $('adjustDialog').querySelectorAll('button,input,select,textarea');
  state.writing = true;
  $('logout').disabled = true;
  controls.forEach(el => el.disabled = true);
  $('adjustError').textContent = '';
  try {
    const res = await api('budgets/adjust', {department: state.adjustDept, delta: dir * cents, reason});
    $('adjustDialog').close();
    await load();
    notify(`${res.department.name}年度预算已更新为 ${yuan(res.department.budget)}`);
  } catch (err) {
    warn('adjustError', err instanceof TypeError ? '连接中断，请刷新后核对。' : err.message);
  } finally {
    state.writing = false;
    $('logout').disabled = false;
    controls.forEach(el => el.disabled = false);
  }
}
function exportQuery() {
  const params = new URLSearchParams();
  if ($('departmentFilter').value) params.set('department', $('departmentFilter').value);
  if ($('categoryFilter').value) params.set('category', $('categoryFilter').value);
  if ($('monthFilter').value) params.set('month', $('monthFilter').value);
  if (state.cumulative) params.set('cumulative', '1');
  if ($('statusFilter').value) params.set('status', $('statusFilter').value);
  if ($('search').value.trim()) params.set('q', $('search').value.trim());
  const qs = params.toString();
  return '/api/export/claims.csv' + (qs ? '?' + qs : '');
}
async function downloadCsv(url, filename, buttonId, okText) {
  if (!state.data) return;
  $(buttonId).disabled = true;
  try {
    const res = await fetch(url, {cache:'no-store'});
    if (res.status === 401) { signedOut('登录已失效，请重新登录。'); return; }
    if (!res.ok) throw new Error('导出失败');
    const blob = await res.blob();
    const href = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = href;
    link.download = filename;
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(href), 1000);
    notify(okText);
  } catch {
    notify('导出报表失败，请稍后重试。');
  } finally {
    $(buttonId).disabled = false;
  }
}

$('reload').onclick = load;
$('resetFilters').onclick = () => { clear(); render(); };
$('newClaim').onclick = () => create(null);
$('department').onchange = () => $('budgetHint').innerHTML = budgetHint($('department').value);
$('claimForm').oninput = () => $('formError').textContent = '';
$('reason').oninput = () => $('decisionError').textContent = '';
$('batchReason').oninput = () => $('batchError').textContent = '';
$('adjustForm').oninput = () => $('adjustError').textContent = '';
$('claimForm').onsubmit = submit;
$('batchForm').onsubmit = submitBatch;
$('adjustForm').onsubmit = submitAdjust;
$('approve').onclick = () => decide('approved');
$('reject').onclick = () => decide('rejected');
$('finalApprove').onclick = () => finalDecide('approved');
$('finalReject').onclick = () => finalDecide('rejected');
$('withdrawBtn').onclick = withdrawCurrent;
$('resubmitBtn').onclick = () => {
  const c = byId(state.current);
  if (!c) return;
  $('detailDialog').close();
  create(c);
};
$('batchApprove').onclick = () => openBatch('approved');
$('batchReject').onclick = () => openBatch('rejected');
$('batchClear').onclick = () => { state.selected.clear(); render(); };
$('exportCsv').onclick = () => downloadCsv(exportQuery(), 'claims-export.csv', 'exportCsv', '已导出当前筛选范围的对账 CSV');
$('exportSummaryCsv').onclick = () => downloadCsv('/api/export/summary.csv', 'reconciliation-summary.csv', 'exportSummaryCsv', '已导出全校汇总对账表 CSV');

for (const el of document.querySelectorAll('dialog')) el.oncancel = e => {
  if (state.writing) e.preventDefault();
};
for (const id of ['departmentFilter','categoryFilter','monthFilter','statusFilter','search'])
  $(id).oninput = () => { state.page = 1; render(); };
$('navBudget').onclick = () => {
  navigate('budgets');
};
document.addEventListener('change', e => {
  const box = e.target;
  if (box.id === 'selectAllPending') {
    for (const item of document.querySelectorAll('.batchCheck')) {
      const id = Number(item.dataset.checkId);
      if (box.checked) state.selected.add(id);
      else state.selected.delete(id);
      item.checked = box.checked;
    }
    updateBatchBar();
  } else if (box.classList?.contains('batchCheck')) {
    const id = Number(box.dataset.checkId);
    if (box.checked) state.selected.add(id);
    else state.selected.delete(id);
    updateBatchBar();
  }
});
document.addEventListener('click', e => {
  const button = e.target.closest('button');
  if (!button || button.disabled) return;
  const action = button.dataset;
  if ('close' in action) button.closest('dialog').close();
  if (action.view) {
    if (action.view === 'ledger' && state.view === 'overview') {
      $('search').value = '';
      $('statusFilter').value = $('monthFilter').value || $('categoryFilter').value || $('departmentFilter').value ? 'approved' : '';
    } else if (action.view !== 'ledger') clear();
    navigate(action.view);
  }
  if ('pending' in action) {
    if (button.closest('nav') || button.id === 'reviewQueue') clear();
    $('statusFilter').value = 'pending';
    $('search').value = '';
    navigate('ledger');
  }
  if ('reviewL2' in action) {
    clear();
    $('statusFilter').value = 'review_l2';
    $('search').value = '';
    navigate('ledger');
  }
  if (action.adjust) openAdjust(action.adjust);
  if (action.matrixDept && action.matrixCat) {
    clear();
    $('departmentFilter').value = action.matrixDept;
    $('categoryFilter').value = action.matrixCat;
    $('statusFilter').value = 'approved';
    navigate('ledger');
  }
  if (action.detail) detail(action.detail);
  if (action.mode) {
    state.cumulative = action.mode === 'cumulative';
    document.querySelectorAll('[data-mode]').forEach(el => el.setAttribute('aria-pressed', String(el === button)));
    render();
  }
  if (action.page) {
    state.page += Number(action.page);
    render();
  }
});
restoreSession();
