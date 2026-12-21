'use strict';

const $ = id => document.getElementById(id);
const statusLabels = {available: '在售', reserved: '交易中', sold: '已售出'};
const stages = ['pending', 'handed_over', 'completed'];
const stepLabels = ['已下单', '已交付', '已收货'];
const actionLabels = {
  buy: ['确认购买', '下单后商品将为你保留。请与卖家核对实物，平台不处理实际支付。'],
  cancel: ['取消订单', '取消后商品将重新上架，此订单不可恢复。'],
  handover: ['确认交付', '请在已将商品交给买家后操作。提交后等待买家确认收货。'],
  confirm: ['确认收货', '请先检查商品。确认后交易将完成，商品将标记为已售出。']
};
const illustrations = [
  [/相机|摄影|拍立得|单反|微单|camera/i, 'camera'],
  [/耳机|音频|音响|耳麦|音箱|headphone|airpods/i, 'audio'],
  [/键盘|keyboard/i, 'keys'],
  [/单车|自行车|骑行|bike/i, 'bike'],
  [/咖啡|壶|coffee/i, 'coffee'],
  [/背包|帆布|挎包|手提包|服饰|箱包|bag/i, 'bag'],
  [/电脑|显示器|笔记本|平板|手机|数码|电子|科技|macbook/i, 'digital'],
  [/书|教材|杂志|小说|文具|考研|学习|图文|读物|book/i, 'books'],
  [/运动|球|健身|体育|户外|sport/i, 'sport'],
  [/灯|家具|家居|生活|电器|宿舍|lamp/i, 'lamp']
];
let data;
let busy = false;
let tab = 'market';
let pending;

function node(tag, text, cls) {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  if (cls) element.className = cls;
  return element;
}

function money(cents) {
  return '¥' + (cents / 100).toFixed(2);
}

function illustration(listing) {
  const match = text => illustrations.find(([pattern]) => pattern.test(text));
  const type = (match(listing.title) || match(listing.category))?.[1] || 'parcel';
  const ns = 'http://www.w3.org/2000/svg';
  const box = node('div', undefined, 'picture ' + type);
  const svg = document.createElementNS(ns, 'svg');
  svg.setAttribute('aria-hidden', 'true');
  const symbol = document.createElementNS(ns, 'use');
  symbol.setAttribute('href', '#' + type);
  svg.append(symbol);
  box.append(svg);
  return box;
}

function message(text = '') {
  const error = $('error');
  $($('editor').open ? 'form-alerts' : 'alerts').append(error);
  error.textContent = text;
  error.hidden = !text;
}

function lock(value) {
  busy = value;
  document.body.setAttribute('aria-busy', String(value));
  for (const id of ['user', 'refresh', 'market-tab', 'orders-tab', 'fields', 'submit-publish', 'confirm-buy', 'confirm-action']) {
    $(id).disabled = value;
  }
  for (const button of document.querySelectorAll('[data-close]')) button.disabled = value;
  $('publish').disabled = value || !data;
  $('content').inert = value;
}

async function request(path, body) {
  const headers = {'X-User': $('user').value};
  const options = {headers, cache: 'no-store', signal: AbortSignal.timeout(15000)};
  if (body) {
    headers['Content-Type'] = 'application/json';
    options.method = 'POST';
    options.body = JSON.stringify(body);
  }
  const response = await fetch(path, options);
  if (!response.ok) {
    const error = new Error('操作失败');
    error.status = response.status;
    throw error;
  }
  return response.json();
}

function resetFilters() {
  for (const id of ['search', 'category-filter', 'status-filter', 'sort']) $(id).value = '';
}

function configure() {
  const {brand, title, categories} = data.config;
  $('brand').textContent = brand;
  $('brand').title = brand;
  document.title = $('title').textContent = title;
  const filter = $('category-filter');
  const previous = filter.value;
  filter.replaceChildren(new Option('全部分类', ''));
  $('category').replaceChildren();
  for (const category of categories) {
    filter.add(new Option(category, category));
    $('category').add(new Option(category, category));
  }
  if (categories.includes(previous)) filter.value = previous;
}

async function update(change) {
  if (busy) return;
  lock(true);
  message();
  $('notice').textContent = change ? '正在提交…' : '正在读取集市…';
  let submitted = false;
  let failure = '';
  try {
    if (change) {
      try {
        await request(change.path, change.body);
        submitted = true;
        if (change.kind === 'publish') {
          $('editor').close();
          resetFilters();
          tab = 'market';
        } else {
          tab = 'orders';
        }
      } catch (error) {
        if (change.kind === 'publish' && error.status === 400) {
          message('发布信息不符合要求，请核对名称、分类、价格和描述。');
          return;
        }
        failure = ({
          400: '请求信息无效，请检查商品或订单。',
          403: '当前身份无权执行此操作。',
          404: '找不到这条记录。',
          409: '交易状态已变化，请核对最新记录。'
        })[error.status] || '无法确认提交结果，请核对记录后再决定是否重试。';
        if ($('editor').open) $('editor').close();
      } finally {
        if ($('confirmation').open) $('confirmation').close();
      }
    }
    data = await request('/api/dashboard');
    configure();
    render();
    $('content').hidden = false;
    message(failure);
    $('notice').textContent = submitted ? change.success : '';
  } catch {
    data = undefined;
    $('content').hidden = true;
    $('notice').textContent = '';
    $('summary').textContent = '';
    $('count').hidden = true;
    message((submitted ? change.success : failure) + ' 暂时无法读取最新数据，请刷新。');
  } finally {
    if (!submitted) $('notice').textContent = '';
    lock(false);
  }
}

function offer(kind, listing, order) {
  const [label, note] = actionLabels[kind];
  const buy = kind === 'buy';
  const id = encodeURIComponent(buy ? listing.id : order.id);
  pending = {
    kind,
    path: (buy ? '/api/listings/' : '/api/orders/') + id + '/' + kind,
    body: {},
    success: {buy: '下单成功，等待卖家交付。', cancel: '订单已取消，商品已重新上架。', handover: '已交付，等待买家确认收货。', confirm: '交易已完成。'}[kind]
  };
  $('question').textContent = label + '？';
  $('consequence').textContent = note;
  $('confirm-buy').hidden = !buy;
  $('confirm-action').hidden = buy;
  $('confirm-action').textContent = label;
  $('confirm-action').classList.toggle('danger', kind === 'cancel');
  const detail = node('div');
  detail.append(node('h3', listing.title), node('p', listing.description), node('strong', money((order || listing).price_cents)));
  $('preview').replaceChildren(illustration(listing), detail);
  $('confirmation').showModal();
}

function action(kind, listing, order) {
  const button = node('button', kind === 'buy' ? '购买' : actionLabels[kind][0], kind === 'cancel' ? '' : 'primary');
  button.dataset[kind] = '';
  button.addEventListener('click', () => offer(kind, listing, order));
  return button;
}

function card(listing) {
  const mine = listing.seller === $('user').value;
  const item = node('article', undefined, 'card');
  item.dataset.listing = listing.id;
  item.dataset.status = listing.status;
  const picture = illustration(listing);
  picture.append(node('span', statusLabels[listing.status], 'badge'));
  const info = node('div', undefined, 'info');
  const details = node('div', undefined, 'meta');
  details.append(node('span', listing.category), node('span', mine ? '我发布的' : '卖家 · ' + listing.seller));
  const title = node('h3', listing.title);
  title.dataset.name = '';
  const row = node('div', undefined, 'cost');
  const price = node('strong', money(listing.price_cents));
  price.dataset.price = '';
  row.append(price);
  if (!mine && listing.status === 'available') row.append(action('buy', listing));
  info.append(details, title, node('p', listing.description), row);
  item.append(picture, info);
  return item;
}

function orderCard(order, listing) {
  const buyer = order.buyer === $('user').value;
  const seller = order.seller === $('user').value;
  const item = node('article', undefined, 'order');
  item.dataset.order = order.id;
  item.dataset.status = order.status;
  const info = node('div', undefined, 'order-info');
  info.append(node('span', '订单 ' + order.id), node('h3', listing.title), node('p', buyer ? '我买到的 · 卖家 ' + order.seller : '我卖出的 · 买家 ' + order.buyer));
  const progress = node('div', undefined, 'progress');
  const controls = node('div', undefined, 'controls');
  if (order.status === 'cancelled') {
    progress.append(node('strong', '订单已取消'));
  } else {
    const current = stages.indexOf(order.status);
    progress.append(node('strong', ['等待卖家交付', '等待买家确认', '交易完成'][current]));
    const steps = node('ol');
    stepLabels.forEach((step, i) => {
      const label = node('li', i <= current ? step : ['下单', '交付', '收货'][i], i <= current ? 'done' : '');
      if (i === current) label.setAttribute('aria-current', 'step');
      steps.append(label);
    });
    progress.append(steps);
    if (order.status === 'pending' && buyer) controls.append(action('cancel', listing, order));
    if (order.status === 'pending' && seller) controls.append(action('handover', listing, order));
    if (order.status === 'handed_over' && buyer) controls.append(action('confirm', listing, order));
  }
  item.append(illustration(listing), info, node('strong', money(order.price_cents)), progress, controls);
  return item;
}

function render() {
  if (!data) return;
  const market = tab === 'market';
  const {listings, orders} = data;
  const active = orders.filter(order => ['pending', 'handed_over'].includes(order.status)).length;
  $('count').textContent = active;
  $('count').hidden = !active;
  $('market-tab').setAttribute('aria-pressed', String(market));
  $('orders-tab').setAttribute('aria-pressed', String(!market));
  $('market').hidden = !market;
  $('orders').hidden = market;
  $('listings').replaceChildren();
  $('orders').replaceChildren();
  $('audit').textContent = '已记录 ' + data.audit_count + ' 次操作';
  if (market) {
    const search = $('search').value.trim().toLowerCase();
    const category = $('category-filter').value;
    const status = $('status-filter').value;
    const sort = $('sort').value;
    const filtered = listings.filter(item =>
      item.title.toLowerCase().includes(search) && (!category || item.category === category) &&
      (!status || (status === 'mine' ? item.seller === $('user').value : item.status === status))
    );
    if (sort) filtered.sort((a, b) => (a.price_cents - b.price_cents) * (sort === 'asc' ? 1 : -1));
    $('summary').textContent = '共 ' + listings.length + ' 件闲置 · ' + listings.filter(item => item.status === 'available').length + ' 件在售';
    $('matched').textContent = filtered.length + ' 件商品';
    $('clear').hidden = !search && !category && !status && !sort;
    $('listings').replaceChildren(...filtered.map(card));
    $('empty').hidden = filtered.length > 0;
    $('empty-title').textContent = listings.length ? '没有符合筛选条件的商品' : '暂时没有商品';
    $('empty-action').textContent = listings.length ? '清除筛选' : '发布第一件闲置';
  } else {
    const byId = new Map(listings.map(item => [item.id, item]));
    $('summary').textContent = '我的订单 · 共 ' + orders.length + ' 笔，' + active + ' 笔交易中';
    $('orders').replaceChildren(...orders.map(order => orderCard(order, byId.get(order.listing_id))));
    $('empty').hidden = orders.length > 0;
    $('empty-title').textContent = '你还没有参与交易';
    $('empty-action').textContent = '去逛集市';
  }
}

function navigate(next) {
  if (!data) return;
  tab = next;
  $('notice').textContent = '';
  message();
  render();
}

function publish() {
  $('publish-form').reset();
  $('publisher').textContent = '以 ' + $('user').value + ' 的身份发布';
  message();
  $('editor').showModal();
}

$('publish-form').addEventListener('submit', event => {
  event.preventDefault();
  const title = $('name').value.trim();
  const description = $('description').value.trim();
  const category = $('category').value;
  const price = $('price').value.trim();
  const cents = Math.round(Number(price) * 100);
  if (!title || !description || !category) return message('请填写商品名称、分类和描述。');
  if (!/^\d+(?:\.\d{1,2})?$/.test(price) || cents < 1 || cents > 100000000) {
    return message('价格须在 0.01 至 1,000,000 元之间，最多保留两位小数。');
  }
  update({kind: 'publish', path: '/api/listings', body: {title, category, description, price_cents: cents}, success: '发布成功，商品已在集市上架。'});
});
for (const button of document.querySelectorAll('[data-close]')) {
  button.addEventListener('click', () => button.closest('dialog').close());
}
for (const dialog of document.querySelectorAll('dialog')) {
  dialog.addEventListener('cancel', event => { if (busy) event.preventDefault(); });
}
for (const id of ['confirm-action', 'confirm-buy']) $(id).addEventListener('click', () => update(pending));
$('user').addEventListener('change', () => {
  tab = 'market';
  resetFilters();
  data = undefined;
  $('content').hidden = $('count').hidden = true;
  $('orders').replaceChildren();
  $('summary').textContent = '';
  update();
});
$('refresh').addEventListener('click', () => update());
$('publish').addEventListener('click', publish);
$('search').addEventListener('input', render);
for (const id of ['category-filter', 'status-filter', 'sort']) $(id).addEventListener('change', render);
$('clear').addEventListener('click', () => { resetFilters(); render(); });
$('market-tab').addEventListener('click', () => navigate('market'));
$('orders-tab').addEventListener('click', () => navigate('orders'));
$('empty-action').addEventListener('click', () => {
  if (tab === 'market' && !data.listings.length) return publish();
  resetFilters();
  navigate('market');
});
update();
