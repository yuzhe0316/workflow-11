'use strict';

const $ = id => document.getElementById(id);
const format = new Intl.NumberFormat('zh-CN');
const editor = $('editor');
let dashboard;
let group = '';
let busy = false;
let editing = null;
let deleting = false;
let stale = false;

function node(tag, text, cls) {
  const item = document.createElement(tag);
  if (text !== undefined) item.textContent = text;
  if (cls) item.className = cls;
  return item;
}

function message(text = '') {
  const alert = $('error');
  $(editor.open ? 'form-alerts' : 'alerts').append(alert);
  alert.textContent = text;
  alert.hidden = !text;
}

async function request(path, body) {
  const headers = {'X-User': $('role').value};
  const options = {headers, cache:'no-store', signal:AbortSignal.timeout(12000)};
  if (body) {
    headers['Content-Type'] = 'application/json';
    options.method = 'POST';
    options.body = JSON.stringify(body);
  }
  const response = await fetch(path, options);
  if (!response.ok) {
    const error = new Error('服务未能完成请求。');
    error.status = response.status;
    throw error;
  }
  return response.json();
}

function lock(value) {
  busy = value;
  $('role').disabled = $('refresh').disabled = value;
  $('add').disabled = $('cancel').disabled = value;
  $('dashboard').inert = $('fields').inert = value;
  $('reload-entry').disabled = value;
  $('save').disabled = $('confirm-delete').disabled = value || stale;
  $('dashboard').setAttribute('aria-busy', String(value));
}

function clearFilters() {
  group = '';
  $('filter-status').value = $('search').value = '';
}

function paintChart() {
  const {summary, config, records} = dashboard;
  const maximum = Math.max(1, ...summary.map(row => row.total));
  $('sum-label').textContent = config.value_label + '合计';
  $('sum').textContent = format.format(summary.reduce((total, row) => total + row.total, 0));
  $('unit').textContent = config.value_unit;
  $('counts').textContent = records.length + ' 条记录　/　' + summary.length + ' 个分类';
  $('chart-unit').textContent = config.value_unit;
  const buttons = summary.map(row => {
    const button = node('button');
    button.dataset.category = row.category;
    button.setAttribute('aria-pressed', String(group === row.category));
    const name = node('strong', row.category);
    const count = node('span', row.count);
    count.dataset.count = row.count;
    const total = node('b', row.total);
    total.dataset.total = row.total;
    const cells = node('span', undefined, 'bar-label');
    cells.append(name, count, '条', total);
    const bar = node('progress');
    bar.max = maximum;
    bar.value = row.total;
    bar.setAttribute('aria-hidden', 'true');
    button.append(cells, bar);
    return button;
  });
  $('groups').replaceChildren(...buttons);
}

function paintRecords() {
  const {records, config} = dashboard;
  const admin = $('role').value === 'admin';
  const query = $('search').value.trim().toLowerCase();
  const status = $('filter-status').value;
  const selected = records.filter(row =>
    (!group || row.category === group) && (!status || row.status === status)
    && row.name.toLowerCase().includes(query));
  const filtering = Boolean(query || group || status);
  const subtotal = selected.reduce((sum, row) => sum + row.value, 0);
  $('clear').hidden = !filtering;
  $('matched').textContent = (group || '全部分类') + '　/　' + selected.length + ' 条'
    + (filtering ? '　合计 ' + format.format(subtotal) + ' ' + config.value_unit : '');
  $('action-heading').hidden = !admin;
  $('empty').hidden = Boolean(selected.length);
  $('empty').textContent = filtering ? '没有符合条件的记录，请调整筛选条件。' :
    admin ? '台账中还没有记录。点击右上角新增第一条。' : '台账中还没有记录。';
  $('rows').replaceChildren(...selected.map(row => {
    const tr = node('tr');
    tr.dataset.id = row.id;
    const name = node('th', row.name);
    name.scope = 'row';
    name.dataset.name = row.name;
    const statusCell = node('td');
    const tag = node('span', row.status, 'tag');
    tag.dataset.color = config.statuses.indexOf(row.status) % 4;
    statusCell.append(tag);
    const value = node('td', row.value, 'numeric');
    value.dataset.value = row.value;
    tr.append(name, node('td', row.category), statusCell, value);
    if (admin) {
      const actions = node('td', undefined, 'actions');
      const edit = node('button', '编辑', 'link');
      const remove = node('button', '删除', 'link remove');
      edit.dataset.edit = row.id;
      remove.dataset.delete = row.id;
      edit.setAttribute('aria-label', '编辑' + row.name);
      remove.setAttribute('aria-label', '删除' + row.name);
      actions.append(edit, remove);
      tr.append(actions);
    }
    return tr;
  }));
}

function paint() {
  const {config, audit_count} = dashboard;
  $('dashboard').hidden = false;
  $('brand').textContent = config.brand;
  document.title = config.title + ' · ' + config.brand;
  $('title').textContent = config.title;
  $('list-title').textContent = config.unit + '明细';
  $('name-heading').textContent = $('name-label').textContent = config.name_label;
  $('search').placeholder = '搜索' + config.name_label;
  $('value-heading').textContent = $('value-label').textContent =
    config.value_label + '（' + config.value_unit + '）';
  const status = $('filter-status').value;
  $('filter-status').replaceChildren(new Option('全部状态', ''),
    ...config.statuses.map(label => new Option(label, label)));
  if (config.statuses.includes(status)) $('filter-status').value = status;
  $('add-label').textContent = '新增' + config.unit;
  $('add').hidden = $('role').value !== 'admin';
  $('notice').textContent = ($('add').hidden ? '只读浏览' : '可新增、编辑与删除') +
    '　·　已记录 ' + audit_count + ' 次变更';
  paintChart();
  paintRecords();
}

async function refresh() {
  if (busy) return;
  lock(true);
  message();
  $('add').hidden = $('role').value !== 'admin';
  try {
    dashboard = await request('/api/dashboard');
    paint();
  } catch {
    $('dashboard').hidden = $('add').hidden = true;
    $('notice').textContent = '暂时无法获取台账';
    message('读取失败，请检查服务并点击刷新。');
  } finally {
    lock(false);
  }
}

function begin(row = null, remove = false) {
  if (busy || $('role').value !== 'admin') return;
  const {config} = dashboard;
  editing = row;
  deleting = remove;
  stale = false;
  $('reload-entry').hidden = true;
  $('save').disabled = $('confirm-delete').disabled = false;
  $('fields').hidden = $('save').hidden = remove;
  $('confirm-delete').hidden = !remove;
  $('editor-title').textContent = (remove ? '删除' : row ? '编辑' : '新增') + config.unit;
  $('intro').textContent = remove ? '确认删除「' + row.name + '」？此操作无法撤销。' :
    config.name_label + '需唯一，长度为 1 至 32 个字符。';
  $('category').replaceChildren(...config.categories.map(c => new Option(c, c)));
  $('status').replaceChildren(...config.statuses.map(s => new Option(s, s)));
  $('name').value = row?.name || '';
  $('value').value = row?.value ?? '';
  $('status').value = row?.status || $('filter-status').value || config.statuses[0];
  $('category').value = row?.category || group || config.categories[0];
  if (!editor.open) editor.showModal();
  message();
  $(remove ? 'cancel' : 'name').focus();
}

function closeEditor() {
  if (!editor.open) return;
  editor.close();
  message();
  stale = false;
  editing = null;
}

async function write() {
  if (busy || stale || !editor.open || $('role').value !== 'admin') return;
  let path = '/api/records';
  const body = {};
  if (editing) {
    path += '/' + editing.id + (deleting ? '/delete' : '/update');
    body.version = editing.version;
  }
  if (!deleting) {
    body.name = $('name').value.trim();
    body.category = $('category').value;
    body.status = $('status').value;
    body.value = $('value').valueAsNumber;
    if (!body.name || [...body.name].length > 32) {
      message('名称需为 1 至 32 个字符。');
      $('name').focus();
      return;
    }
    if (!Number.isInteger(body.value) || body.value < 0 || body.value > 1000000) {
      message('请输入 0 至 1,000,000 之间的整数。');
      $('value').focus();
      return;
    }
  }
  lock(true);
  message();
  let written = false;
  try {
    await request(path, body);
    written = true;
    dashboard = await request('/api/dashboard');
    closeEditor();
    clearFilters();
    paint();
    $('notice').textContent = (deleting ? '已删除记录' : '已保存记录') + '　·　' + $('notice').textContent;
  } catch (error) {
    if (written || !error.status || error.status >= 500) {
      closeEditor();
      $('dashboard').hidden = $('add').hidden = true;
      $('notice').textContent = '等待核对最新记录';
      message(written ? '更改已保存，但无法加载明细。请点击刷新。' :
        '暂时无法确认操作结果，请先刷新核对，避免重复提交。');
    } else if (error.status === 409 || error.status === 404) {
      stale = true;
      try {
        dashboard = await request('/api/dashboard');
        paint();
        const current = editing && dashboard.records.find(r => r.id === editing.id);
        if (editing && !current) {
          message('该记录已被删除。请取消后查看最新台账。');
        } else if (current && current.version !== editing.version) {
          $('reload-entry').hidden = false;
          message('该记录已被其他人更新。请载入最新内容后重新操作。');
        } else {
          stale = false;
          message('名称重复，请更换名称后保存。');
          $('name').focus();
        }
      } catch {
        message('记录存在冲突，请取消并刷新后核对。');
      }
    } else {
      message(error.status === 403 ? '当前身份无法执行该操作。' : '提交失败，请检查字段后重试。');
    }
  } finally {
    lock(false);
  }
}

$('groups').onclick = event => {
  const button = event.target.closest('button[data-category]');
  if (!button) return;
  group = group === button.dataset.category ? '' : button.dataset.category;
  for (const el of $('groups').children) el.setAttribute('aria-pressed', String(el.dataset.category === group));
  paintRecords();
};
$('search').oninput = $('filter-status').onchange = paintRecords;
$('clear').onclick = () => { clearFilters(); paintChart(); paintRecords(); $('search').focus(); };
$('role').onchange = () => { clearFilters(); refresh(); };
$('refresh').onclick = refresh;
$('add').onclick = () => begin();
$('rows').onclick = event => {
  const button = event.target.closest('button');
  if (!button) return;
  const id = Number(button.closest('tr').dataset.id);
  const row = dashboard.records.find(r => r.id === id);
  if (row) begin(row, button.hasAttribute('data-delete'));
};
$('entry').onsubmit = event => { event.preventDefault(); if (!deleting) write(); };
$('confirm-delete').onclick = () => { if (deleting) write(); };
$('reload-entry').onclick = () => {
  const latest = dashboard.records.find(r => r.id === editing?.id);
  if (latest) begin(latest, deleting);
};
$('cancel').onclick = () => { if (!busy) closeEditor(); };
editor.oncancel = event => { event.preventDefault(); if (!busy) closeEditor(); };
refresh();
