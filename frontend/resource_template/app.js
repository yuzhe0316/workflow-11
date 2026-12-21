'use strict';

const $ = id => document.getElementById(id);
const terms = {context:'空间预约', title:'会议室日程', search:'搜索名称、楼层或设备', counter:' 个空间　/　未来 7 天', empty:'选一个空闲时段', hint:'每个时段为 1 小时，确认后计入个人预约。', submit:'确认预约', records:'我的预约'};
const html = value => String(value).replace(/[&<>"']/g, c =>
  ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[c]));
const artwork = [
  '<path d="M28 39h26l8-11h26l8 11h23v53H28zM39 31h8v8M103 49h7"/><circle cx="75" cy="65" r="22"/><circle cx="75" cy="65" r="15"/>',
  '<path d="M40 19h70v80H40zM40 46h70M40 73h70M45 46V26h6v20m5 0V24h7v22M85 73V53h7v20m8 0-5-20M48 99V80h19v19M45 99v5m60-5v5"/>',
  '<path d="M37 74V54a36 36 0 0172 0v20M46 60v-6a27 27 0 0154 0v6"/><rect x="33" y="59" width="21" height="36" rx="10"/><rect x="92" y="59" width="21" height="36" rx="10"/><path d="M45 64v26M101 64v26"/>',
  '<ellipse cx="76" cy="32" rx="32" ry="12"/><ellipse cx="76" cy="32" rx="22" ry="8"/><path d="M44 32v50a32 12 0 0064 0V32M44 44a32 12 0 0064 0M44 66a32 12 0 0064 0M50 55v9m9-6v10m9-8v10m9-10v10m9-11v10m9-11v9m7-12v9"/>',
  '<path d="M39 96h64l-5-6H44zM67 90L47 53l35-26 5 7-30 22 18 34M78 31l4-6a17 17 0 0124 2l8 9-32 24-5-9a17 17 0 011-20M88 56a8 8 0 0013-10"/><circle cx="50" cy="53" r="6"/>',
  '<rect x="17" y="33" width="116" height="55" rx="7"/><path d="M27 45h94M27 55h94M27 65h94" stroke-dasharray="5 5" stroke-width="5"/><path d="M27 76h14m8 0h49m8 0h12" stroke-width="4"/>'
];
let data, day, choice, busy = false, group = '';
const resource = id => data.resources.find(r => r.id === id);
const dayOf = s => s.slice(0, 10);
const dateText = d => d.slice(5, 10).replace('-', '/');
const timeText = s => dateText(s) + ' · ' + s.slice(11) + ' – ' + String(+s.slice(11,13)+1).padStart(2,'0') + ':00';
const today = () => {
  const now = new Date();
  return [now.getFullYear(), String(now.getMonth()+1).padStart(2,'0'), String(now.getDate()).padStart(2,'0')].join('-');
};

async function http(user, url, body) {
  const headers = {'X-User': user};
  const options = {headers};
  if (body) {
    headers['Content-Type'] = 'application/json';
    Object.assign(options, {method:'POST', body:JSON.stringify(body)});
  }
  const res = await fetch(url, options);
  const result = await res.json();
  if (!res.ok) throw Error(result.error);
  return result;
}

function paintDetail() {
  const current = choice && resource(choice.resource_id);
  $('selection').innerHTML = current
    ? '<strong>' + html(current.name) + '</strong><p>' + html(current.detail) + '</p><b>' +
      (data.timed ? html(timeText(choice.slot)) : html(terms.detail)) + '</b>'
    : '<strong>' + html(terms.empty) + '</strong><p>' + html(terms.hint) + '</p>';
  $('submit').textContent = terms.submit;
  $('submit').disabled = !choice || busy;
}

function paintList() {
  const q = $('search').value.trim().toLowerCase();
  const rows = data.resources.filter(r => (!group || r.category === group) &&
    [r.name,r.category,r.detail].join(' ').toLowerCase().includes(q));
  $('empty').hidden = !!rows.length;
  $('list').className = data.timed ? 'rooms' : 'items';
  $('list').innerHTML = rows.map(r => {
    const button = (s, label) => {
      const selected = choice?.resource_id === r.id && choice.slot === s.id;
      return '<button class="' + (data.timed ? 'slot' : 'item') + '" data-id="' + r.id + '" data-slot="' + html(s.id) +
        '" aria-label="' + html(r.name + (data.timed ? ' ' + s.id.slice(11) : '') + (s.available ? '' : ' 已占用')) +
        '" aria-pressed="' + selected + '" ' + (s.available ? '' : 'disabled') + '>' + label + '</button>';
    };
    if (data.timed) {
      return '<div class="room"><div><h3>' + html(r.name) + '</h3><small>' + html(r.detail) + '</small></div>' +
        r.slots.filter(s => dayOf(s.id) === day).map(s => button(s,html(s.id.slice(11)))).join('') + '</div>';
    }
    return button(r.slots[0], '<span class="art"><svg aria-hidden="true" viewBox="0 0 150 120">' +
      artwork[(r.id - 1) % artwork.length] + '</svg></span><span class="status">' +
      html(r.slots[0].available ? terms.active : terms.taken) + '</span><strong>' + html(r.name) + '</strong><small>' +
      html(r.detail) + '</small>');
  }).join('');
  paintDetail();
}

function paint() {
  $('board').hidden = false;
  $('user').innerHTML = Object.entries(data.users).map(([id, name]) =>
    '<option value="' + html(id) + '">' + html(name) + '</option>').join('');
  $('user').value = data.user;
  $('context').textContent = terms.context;
  $('calendar').hidden = $('legend').hidden = !data.timed;
  $('title').textContent = terms.title;
  $('search').placeholder = terms.search;
  $('eyebrow').textContent = data.resources.length + terms.counter;
  if (data.timed) {
    const days = [...new Set(data.resources[0].slots.map(s => dayOf(s.id)))];
    if (!days.includes(day)) day = days[0];
    $('calendar').innerHTML = days.map(d =>
      '<button class="day" data-date="' + d + '" aria-pressed="' + (day === d) + '"><span>' +
      new Date(d + 'T12:00').toLocaleDateString('zh-CN',{weekday:'short'}) + '</span><strong>' +
      dateText(d) + '</strong></button>').join('');
  }
  const groups = ['',...new Set(data.resources.map(r => r.category))];
  $('categories').innerHTML = groups.map(g => '<button data-category="' + html(g) + '" aria-pressed="' +
    (g === group) + '">' + html(g || '全部') + '</button>').join('');
  paintList();
  $('recordsTitle').textContent = terms.records;
  $('active').textContent = data.bookings.filter(b => b.status === 'active' &&
    (!data.timed || dayOf(b.slot) > today())).length + ' 笔有效';
  $('history').innerHTML = data.bookings.map(b => {
    const expired = data.timed && dayOf(b.slot) <= today();
    const action = b.status === 'cancelled' ? '<span>已取消</span>' : expired ? '<span>已过期</span>' :
      '<button class="cancel" data-cancel="' + b.id + '">取消</button>';
    return '<li class="booking" data-booking="' + b.id + '"><div><b>' + html(resource(b.resource_id).name) +
      '</b><small>' + (data.timed ? html(timeText(b.slot)) : '编号 ' + String(b.id).padStart(5,'0')) +
      '</small></div>' + action + '</li>';
  }).join('') || '<li class="none">暂无个人记录</li>';
}

async function update(user, url, body) {
  if (busy) return;
  busy = true;
  $('board').inert = true;
  $('error').hidden = true;
  $('notice').textContent = '';
  try {
    if (url) {
      try {
        const row = await http(user, url, body);
        $('notice').textContent = row.status === 'active' ? '已确认，可在下方查看。' : '已取消，已恢复可用。';
      } catch (err) {
        $('error').textContent = err.message;
        $('error').hidden = false;
      }
    }
    data = await http(user, '/api/dashboard');
    choice = null;
    paint();
  } catch {
    $('error').textContent = '无法获取最新状态，请刷新页面后核对个人记录。';
    $('error').hidden = false;
    $('board').hidden = true;
  } finally {
    busy = false;
    $('user').disabled = false;
    $('board').inert = false;
  }
}
$('categories').onclick = e => {
  const el = e.target.closest('[data-category]');
  if (el) { group = el.dataset.category; choice = null; paint(); }
};
$('calendar').onclick = e => {
  const el = e.target.closest('[data-date]');
  if (el) { day = el.dataset.date; choice = null; paint(); }
};
$('list').onclick = e => {
  const el = e.target.closest('[data-slot]');
  if (!el || el.disabled) return;
  choice = {resource_id:+el.dataset.id, slot:el.dataset.slot};
  $('notice').textContent = '';
  $('error').hidden = true;
  for (const tile of $('list').querySelectorAll('[data-slot]')) tile.setAttribute('aria-pressed', tile === el);
  paintDetail();
};
$('search').oninput = () => { choice = null; paintList(); };
$('user').onchange = () => update($('user').value);
$('refresh').onclick = () => update(data.user);
$('submit').onclick = () => { if (choice) update(data.user, '/api/bookings', choice); };
$('history').onclick = e => {
  const key = e.target.closest('[data-cancel]')?.dataset.cancel;
  if (key && confirm('确认取消这笔记录？')) update(data.user, '/api/bookings/' + key + '/cancel', {});
};
update('alice');

