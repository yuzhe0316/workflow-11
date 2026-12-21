'use strict';

const $ = id => document.getElementById(id);
const escapeHTML = text => String(text ?? '').replace(/[&<>"']/g, s =>
  ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[s]));
const shapes = {
  calendar:'M4 5h16a1 1 0 0 1 1 1v14H3V6a1 1 0 0 1 1-1M8 3v4m8-4v4M3 10h18M7 15h3m4 0h3',
  books:'M4 4h4v16H4zM8 4h4v16H8zM13 5l4-1 4 15-4 1z',
  grades:'M6 3h12a1 1 0 0 1 1 1v17H5V4a1 1 0 0 1 1-1zM9 8h6m-6 4h6m-6 4h3',
  chevron:'m6 9 6 6 6-6', arrow:'M4 12h15m-6-6 6 6-6 6', close:'M6 6l12 12M6 18 18 6',
  plus:'M5 12h14M12 5v14', list:'M4 6h1m4 0h11M4 12h1m4 0h11M4 18h1m4 0h11',
  grid:'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
  search:'M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0m-2 5 6 6',
  reset:'M3 10a9 9 0 1 1 2 8m-2-14v6h6', check:'m5 12 4 4L19 6',
  room:'M20 10c0 5-8 11-8 11S4 15 4 10a8 8 0 0 1 16 0zm-5 0a3 3 0 1 1-6 0 3 3 0 1 1 6 0z',
  next:'m9 6 6 6-6 6'
};
const icon = key => `<svg class="glyph" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${shapes[key]}"/></svg>`;
document.querySelectorAll('[data-icon]').forEach(el => el.outerHTML = icon(el.dataset.icon));
const days = ['周一','周二','周三','周四','周五'];
const shortDays = ['MON','TUE','WED','THU','FRI'];
const slots = [[1,'08:00','09:40'],[3,'10:00','11:40'],[5,'14:00','15:40'],[7,'16:00','17:40'],[9,'19:00','20:40']];
const pages = ['schedule','courses','grades'];
const initial = document.documentElement.dataset.start;
const state = {data:null, page:pages.includes(initial) ? initial : 'schedule', filter:'all', list:false,
  busy:false, action:null, drafts:new Map()};
const isTeacher = () => state.data?.role === 'teacher';
const courses = () => state.data.courses.filter(c => !isTeacher() || c.teacher_id === state.data.teacher.id);
const course = id => courses().find(c => c.id === id);
const chosen = () => courses().filter(c => isTeacher() || c.selected)
  .sort((a,b) => a.day - b.day || a.period - b.period);
const credits = rows => rows.reduce((n,c) => n + c.credits, 0);
const when = c => `${days[c.day-1]} 第 ${c.period}–${c.end_period} 节`;
const time = c => `${escapeHTML(c.start)}–${escapeHTML(c.end)}`;
const tone = c => 'tone' + ((c.day - 1 + 5) % 5);
const options = pairs => pairs.map(([id,text]) => `<option value="${escapeHTML(id)}">${escapeHTML(text)}</option>`).join('');
const empty = msg => `<div class="empty">${msg}</div>`;
const filters = {all:'全部',open:'可选',selected:'已选',full:'已满',conflict:'时间冲突'};
function availability(c) {
  if (c.selected) return 'selected';
  if (c.enrolled >= c.capacity) return 'full';
  return c.conflict ? 'conflict' : 'open';
}
function blocked(c) {
  if (c.selected) return c.can_drop ? '' : '当前不可退选';
  if (c.enrolled >= c.capacity) return '课程已满';
  if (c.conflict) return '与' + (course(c.conflict)?.name || c.conflict) + '冲突';
  return '';
}

async function api(path, body, role=state.data?.role || $('role').value) {
  const headers = {'X-Academic-Role':role};
  const config = {headers, cache:'no-store'};
  if (body) {
    headers['Content-Type'] = 'application/json';
    config.method = 'POST';
    config.body = JSON.stringify(body);
  }
  let response, result;
  try {
    response = await fetch('/api/' + path, config);
    result = await response.json();
  } catch {
    throw new Error('连接中断，请重新读取数据并核对本次操作结果。');
  }
  if (!response.ok) throw new Error(result.error || '操作失败，请重试。');
  return result;
}

function lock(active) {
  state.busy = active;
  $('role').disabled = active;
  if (active) $('content').setAttribute('inert','');
  else $('content').removeAttribute('inert');
  for (const b of $('confirmDialog').querySelectorAll('button')) b.disabled = active;
}

function clearSearch() {
  for (const el of ['courseSearch','departmentFilter','dayFilter','timeFilter']) $(el).value = '';
  state.filter = 'all';
}

function setData(data) {
  state.data = data;
  $('role').value = data.role;
  $('error').hidden = true;
  $('content').hidden = false;
  $('loading').hidden = true;
  const department = $('departmentFilter').value;
  const departments = Array.from(new Set(courses().map(c => c.department)));
  $('departmentFilter').innerHTML = options([['','全部院系'], ...departments.map(d => [d,d])]);
  if (departments.includes(department)) $('departmentFilter').value = department;
  render();
}

async function loadRole() {
  const role = $('role').value;
  if (state.busy) return;
  if (state.data?.role !== role) {
    state.drafts.clear();
    clearSearch();
    $('gradeError').textContent = '';
    $('notice').hidden = true;
    if (role === 'teacher') state.page = 'grades';
    state.data = null;
    $('gradeRows').replaceChildren();
    $('content').hidden = true;
    $('name').textContent = $('avatar').textContent = '';
  }
  lock(true);
  $('loading').hidden = false;
  try { setData(await api('dashboard',null,role)); }
  catch (error) {
    $('error').hidden = false;
    $('message').textContent = error.message;
    $('loading').hidden = true;
  } finally { lock(false); }
}

function navigate(page) {
  state.page = page;
  if (page === 'courses') clearSearch();
  if (state.data) render();
  window.scrollTo(0,0);
}

function render() {
  const teaching = isTeacher();
  const person = teaching ? state.data.teacher : state.data.student;
  const title = {schedule:teaching ? '授课周课表' : '我的周课表', courses:'课程中心', grades:teaching ? '成绩管理' : '我的成绩'};
  $('name').textContent = person.name;
  $('avatar').textContent = person.name.slice(0,1);
  $('heading').textContent = title[state.page];
  $('term').textContent = state.data.term;
  $('scheduleTools').hidden = state.page !== 'schedule';
  $('totals').hidden = state.page === 'schedule';
  $('choose').hidden = $('availability').hidden = teaching;
  for (const p of pages) $(p).hidden = p !== state.page;
  document.querySelectorAll('nav button').forEach(el => {
    if (el.dataset.page === state.page) el.setAttribute('aria-current','page');
    else el.removeAttribute('aria-current');
  });
  const list = chosen();
  $('totals').textContent = (teaching ? '任教 ' : '已选 ') + list.length + ' 门　·　共 ' + credits(list) + ' 学分';
  if (state.page === 'schedule') renderSchedule(list);
  if (state.page === 'courses') renderCourses();
  if (state.page === 'grades') renderGrades();
}

function renderSchedule(list) {
  const teaching = isTeacher();
  const person = teaching ? state.data.teacher : state.data.student;
  $('countTitle').textContent = teaching ? '任教课程' : '已选课程';
  $('selectedTitle').textContent = $('countTitle').textContent;
  $('credits').textContent = credits(list);
  $('selectedCount').textContent = list.length;
  $('profile').innerHTML = `<strong>${escapeHTML(person.name)}</strong><small>${escapeHTML(teaching ? '授课教师' : person.class_name)}</small>
    <p>${escapeHTML(teaching ? state.data.term : person.major)}</p>`;
  $('gridView').setAttribute('aria-pressed',String(!state.list));
  $('listView').setAttribute('aria-pressed',String(state.list));
  $('weekGrid').hidden = state.list;
  $('weekList').hidden = !state.list;
  let grid = `<div class="corner">节次</div>` + days.map((day,i) =>
    `<div class="weekday">${day}<small>${shortDays[i]}</small></div>`).join('');
  for (const [start,from,to] of slots) {
    grid += `<div class="time"><b>${start}–${start+1} 节</b><small>${from}<br>${to}</small></div>`;
    for (let day=1; day<=days.length; day++) {
      const row = list.find(c => c.day === day && c.period === start);
      const available = !teaching && courses().some(c => c.day === day && c.period === start && !blocked(c));
      grid += '<div class="slot">';
      if (row) {
        grid += `<button class="session ${tone(row)}" data-schedule-id="${escapeHTML(row.id)}" data-info="${escapeHTML(row.id)}">
          <small>${escapeHTML(row.id)}</small><b>${escapeHTML(row.name)}</b>
          <span>${icon('room')}${escapeHTML(row.room)}</span></button>`;
      } else if (available) {
        grid += `<button class="openSlot" data-day="${day}" data-period="${start}" aria-label="查找${days[day-1]}第${start}节课程">${icon('plus')}选课</button>`;
      }
      grid += '</div>';
    }
  }
  $('weekGrid').innerHTML = grid;
  $('weekList').innerHTML = list.map(c =>
    `<button class="dayRow ${tone(c)}" data-info="${escapeHTML(c.id)}">
       <b>${days[c.day-1]}</b><span>${time(c)}</span><strong>${escapeHTML(c.name)}</strong>
       <span>${escapeHTML(c.room)}</span><span>${escapeHTML(c.teacher)}</span>${icon('next')}</button>`
  ).join('') || empty('暂无课程');
  $('selectedRows').innerHTML = list.map(c =>
    `<button class="courseLink ${tone(c)}" data-info="${escapeHTML(c.id)}"><span><b>${escapeHTML(c.name)}</b>
       <small>${escapeHTML(c.teacher)} · ${escapeHTML(c.room)}</small></span><em>${c.credits} 学分</em>${icon('next')}</button>`
  ).join('') || empty('还没有已选课程');
  $('availability').innerHTML = ['open','conflict','full'].map(k =>
    `<button data-status="${k}"><strong>${courses().filter(c => availability(c) === k).length}</strong>${filters[k]}</button>`
  ).join('');
}

function renderCourses() {
  const teaching = isTeacher(), all = courses();
  const get = id => $(id).value;
  const text = get('courseSearch').trim().toLowerCase();
  const rows = all.filter(c => [c.id,c.name,c.department,c.teacher].join(' ').toLowerCase().includes(text)
    && (!get('dayFilter') || c.day === Number(get('dayFilter')))
    && (!get('timeFilter') || c.period === Number(get('timeFilter')))
    && (!get('departmentFilter') || c.department === get('departmentFilter')));
  const visible = rows.filter(c => teaching || state.filter === 'all' || availability(c) === state.filter);
  $('actionLabel').textContent = teaching ? '详情' : '操作';
  $('matches').textContent = '共 ' + visible.length + ' 门';
  $('filters').innerHTML = teaching ? '<h2>我的授课</h2>' : Object.entries(filters).map(([key,label]) =>
    `<button data-status="${key}" aria-pressed="${key === state.filter}">${label}</button>`).join('');
  $('courseRows').innerHTML = visible.map(c => {
    const disabled = blocked(c);
    const status = teaching ? 'selected' : availability(c);
    const note = c.conflict && !teaching && !c.selected ? '与 ' + (course(c.conflict)?.name || c.conflict) + ' 同时段' : '';
    return `<tr data-course-id="${escapeHTML(c.id)}">
      <td><strong>${escapeHTML(c.name)}</strong><small>${escapeHTML(c.id)} · ${escapeHTML(c.category)}</small></td>
      <td>${escapeHTML(c.teacher)}</td><td>${c.credits}</td>
      <td>${when(c)}<small>${time(c)}</small></td><td>${escapeHTML(c.room)}</td>
      <td>${c.enrolled} / ${c.capacity}<meter min="0" max="${c.capacity}" value="${c.enrolled}"></meter></td>
      <td><span class="course-status ${status}">${teaching ? '任教' : filters[status]}</span>
      ${note ? `<small>${escapeHTML(note)}</small>` : ''}</td>
      <td>${teaching ? `<button data-info="${escapeHTML(c.id)}">查看</button>` :
        `<button class="${c.selected ? 'drop' : 'enroll'}" data-change="${escapeHTML(c.id)}"
          ${disabled ? 'disabled' : ''} title="${escapeHTML(disabled)}">${c.selected ? '退选' : '选课'}</button>`}</td></tr>`;
  }).join('') || '<tr><td colspan="8">' + empty('没有符合当前条件的课程，请尝试更换筛选条件。') + '</td></tr>';
}

function details(id, confirming=false) {
  const c = course(id);
  if (!c) return;
  const dropping = c.selected;
  const action = dropping ? '退选' : '选课';
  const canChange = !isTeacher() && !blocked(c);
  state.action = {id, dropping, confirming:confirming && canChange};
  $('dialogTitle').textContent = confirming ? action + '确认' : '课程详情';
  $('steps').innerHTML = confirming ? `<b>1　选择课程</b>${icon('next')}<b>2　确认${action}</b>${icon('next')}<span>3　查看结果</span>` : '';
  $('courseDetails').innerHTML = `<h3>${escapeHTML(c.name)}</h3><p>${escapeHTML(c.id)} · ${escapeHTML(c.department)} · ${escapeHTML(c.category)}</p>
    <dl><dt>授课教师</dt><dd>${escapeHTML(c.teacher)}</dd>
    <dt>课程学分</dt><dd>${c.credits} 学分</dd>
    <dt>上课时间</dt><dd>${when(c)}　${time(c)}</dd>
    <dt>上课地点</dt><dd>${escapeHTML(c.room)}</dd>
    <dt>剩余名额</dt><dd>${c.capacity - c.enrolled} / ${c.capacity}</dd></dl>`
    + (isTeacher() ? '' : confirming ?
      `<div class="effect">${action}后学分<b>${credits(chosen())} → ${credits(chosen()) + (dropping ? -1 : 1) * c.credits}</b></div>`
      : blocked(c) ? '<p>当前不可办理退选</p>' : '');
  $('confirmAction').hidden = !canChange;
  $('confirmAction').textContent = (confirming ? '确认' : '申请') + action;
  $('confirmAction').classList.toggle('danger', dropping);
  $('cancel').hidden = false;
  $('cancel').textContent = confirming ? '取消' : '关闭';
  $('resultMessage').hidden = $('closeResult').hidden = true;
  if (!$('confirmDialog').open) $('confirmDialog').showModal();
}

async function confirm() {
  const {id,dropping,confirming} = state.action;
  if (state.busy || isTeacher()) return;
  if (!confirming) return details(id,true);
  const label = dropping ? '退选' : '选课';
  lock(true);
  let message;
  let success = false;
  try {
    await api('courses/' + encodeURIComponent(id) + (dropping ? '/drop' : '/enroll'), {});
    success = true;
    message = label + '成功';
  } catch (err) { message = err.message; }
  try { setData(await api('dashboard')); }
  catch (err) {
    $('content').hidden = false;
    $('error').hidden = false;
    $('message').textContent = err.message;
    message += '，请重新读取最新课表。';
  }
  $('dialogTitle').textContent = label + '结果';
  $('steps').innerHTML = '';
  $('courseDetails').innerHTML = `<h3>${escapeHTML(course(id)?.name || id)}</h3><p>${escapeHTML(id)} · ${escapeHTML(state.data.term)}</p>`;
  $('resultMessage').textContent = message;
  $('resultMessage').className = success ? 'success' : 'failure';
  $('resultMessage').hidden = $('closeResult').hidden = false;
  $('confirmAction').hidden = $('cancel').hidden = true;
  lock(false);
  $('closeResult').focus();
}

function renderGrades() {
  const teaching = isTeacher();
  const rows = state.data.enrollments;
  $('gradeTitle').textContent = teaching ? '任课学生成绩' : '本学期成绩';
  const released = rows.filter(r => r.published).length;
  $('gradeInfo').textContent = teaching
    ? `共 ${rows.length} 条 · 已发布 ${released} 条　发布后学生可见，分数不可再修改`
    : `已公布 ${released} 门　待公布 ${rows.length - released} 门`;
  const columns = teaching ? ['课程','学号','学生','成绩（0–100）','状态','操作'] :
    ['课程','授课教师','课程类型','学分','成绩'];
  $('gradeHead').innerHTML = '<tr>' + columns.map(x => '<th>' + x + '</th>').join('') + '</tr>';
  $('gradeRows').innerHTML = rows.map(row => {
    const c = course(row.course_id);
    const header = `<tr data-enrollment-id="${row.id}" data-course-id="${escapeHTML(c.id)}" data-student-id="${escapeHTML(row.student_id)}">
      <td><strong>${escapeHTML(c.name)}</strong><small>${escapeHTML(c.id)}</small></td>`;
    if (!teaching) {
      return header + `<td>${escapeHTML(c.teacher)}</td><td>${escapeHTML(c.category)}</td><td>${c.credits}</td>
        <td><span class="grade-value ${row.published ? 'published' : ''}">${row.published ? row.score : '待公布'}</span></td></tr>`;
    }
    const saved = row.score !== null;
    const value = state.drafts.get(row.id) ?? row.score ?? '';
    const disabled = row.published ? 'disabled' : '';
    return header + `<td>${escapeHTML(row.student_id)}</td><td>${escapeHTML(row.student_name)}</td>
      <td><input inputmode="numeric" class="scoreInput" value="${escapeHTML(value)}"
        aria-label="${escapeHTML(c.name + ' ' + row.student_name)}的分数" ${disabled}></td>
      <td><span class="grade-status ${row.published ? 'open' : saved ? 'selected' : 'full'}">
        ${row.published ? '已发布' : saved ? '草稿' : '待录入'}</span></td>
      <td><button class="saveScore" ${disabled}>保存</button>
        <button class="publishScore" ${row.published || !saved || String(value) !== String(row.score) ? 'disabled' : ''}>发布</button></td></tr>`;
  }).join('') || `<tr><td colspan="${columns.length}">${empty('本学期暂无成绩记录')}</td></tr>`;
}

let timeout;
function notice(text) {
  clearTimeout(timeout);
  $('notice').textContent = text;
  $('notice').hidden = false;
  timeout = setTimeout(() => $('notice').hidden = true, 2800);
}
function enrollment(tr) {
  return state.data.enrollments.find(r => r.id === Number(tr.dataset.enrollmentId));
}
async function grade(tr, publish) {
  if (state.busy || !isTeacher()) return;
  const row = enrollment(tr);
  const field = tr.querySelector('.scoreInput');
  const value = field.value.trim();
  $('gradeError').textContent = '';
  if (!/^\d{1,3}$/.test(value) || Number(value) > 100) {
    $('gradeError').textContent = '请输入 0 到 100 之间的整数分数。';
    field.focus();
    return;
  }
  if (row.published || (publish && row.score !== Number(value))) return;
  lock(true);
  let written = false;
  try {
    await api('enrollments/' + row.id + (publish ? '/publish' : '/grade'), publish ? {} : {score:Number(value)});
    written = true;
    state.drafts.delete(row.id);
    setData(await api('dashboard'));
    notice(row.student_name + (publish ? '的成绩已发布' : '的成绩已保存，尚未发布'));
  } catch (err) {
    $('gradeError').textContent = err.message;
    if (written) {
      $('message').textContent = '已写入成绩，请重新读取最新记录。';
      $('error').hidden = false;
    }
  } finally { lock(false); }
}

$('dayFilter').innerHTML = options([['','全部星期'],...days.map((d,i) => [i+1,d])]);
$('timeFilter').innerHTML = options([['','全部节次'],...slots.map(([n]) => [n,`第 ${n}–${n+1} 节`])]);
$('role').onchange = loadRole;
$('retry').onclick = loadRole;
$('confirmDialog').oncancel = e => { if (state.busy) e.preventDefault(); };
$('confirmAction').onclick = confirm;
for (const key of ['dismiss','cancel','closeResult']) $(key).onclick = () => $('confirmDialog').close();
$('reset').onclick = () => { clearSearch(); renderCourses(); };
for (const id of ['courseSearch','departmentFilter','dayFilter','timeFilter']) $(id).oninput = renderCourses;
$('gridView').onclick = () => { state.list = false; renderSchedule(chosen()); };
$('listView').onclick = () => { state.list = true; renderSchedule(chosen()); };
$('manage').onclick = () => {
  navigate('courses');
  state.filter = isTeacher() ? 'all' : 'selected';
  renderCourses();
};
$('gradeRows').oninput = e => {
  const tr = e.target.closest('tr');
  const saved = enrollment(tr);
  state.drafts.set(saved.id,e.target.value);
  tr.querySelector('.publishScore').disabled = saved.score === null || e.target.value !== String(saved.score);
  $('gradeError').textContent = '';
};
document.addEventListener('click', e => {
  const btn = e.target.closest('button');
  if (!btn || btn.disabled || state.busy || !state.data) return;
  const data = btn.dataset;
  if (data.page) navigate(data.page);
  if (data.info) details(data.info);
  if (data.change) details(data.change,true);
  if (data.status) {
    if (state.page !== 'courses') navigate('courses');
    state.filter = data.status;
    renderCourses();
  }
  if (data.day) {
    navigate('courses');
    $('dayFilter').value = data.day;
    $('timeFilter').value = data.period;
    renderCourses();
  }
  if (btn.matches('.saveScore,.publishScore')) grade(btn.closest('tr'),btn.matches('.publishScore'));
});
loadRole();
