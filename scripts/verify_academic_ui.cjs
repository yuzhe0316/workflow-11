// node scripts/verify_academic_ui.cjs http://127.0.0.1:<port> [empty-screenshot-directory]
// Run only against the academic template's isolated, freshly seeded test database.
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const {isDeepStrictEqual: equal} = require('node:util');

const checks = [];
const evidence = {};
let step = '检查本机验收地址', blocked;
class CheckError extends Error {}
function ensure(ok, reason) {
  if (!ok) throw new CheckError(reason);
}
async function test(name, action) {
  step = name;
  await action();
  ensure(!blocked, blocked);
  checks.push(name);
}

async function verify(raw, output) {
  const match = /^http:\/\/127\.0\.0\.1:([1-9]\d{3,4})\/?$/.exec(raw);
  ensure(match && +match[1] >= 1024 && +match[1] <= 65535 && process.argv.length <= 4,
    '只允许本机 127.0.0.1 的 HTTP 临时端口');
  const origin = new URL(raw).origin;
  const dir = output && path.resolve(output);
  if (dir) {
    fs.mkdirSync(dir, {recursive:true});
    ensure(!fs.readdirSync(dir).length, '截图目录必须为空');
  }
  step = '启动 Microsoft Edge';
  const {chromium} = require('playwright-core');
  const browser = await chromium.launch({channel:'msedge', headless:true, chromiumSandbox:true,
    args:['--disable-background-networking', '--dns-prefetch-disable',
      '--force-webrtc-ip-handling-policy=disable_non_proxied_udp']});
  try {
    const context = await browser.newContext({viewport:{width:1440, height:900}, locale:'zh-CN',
      deviceScaleFactor:1, acceptDownloads:false, serviceWorkers:'block'});
    context.setDefaultTimeout(6000);
    const fail = message => { blocked ||= message; };
    const assets = ['/', '/index.html', '/app.js', '/style.css', '/api/dashboard'];
    const writes = new Set(['/api/courses/CS301/enroll', '/api/courses/CS301/drop']);
    await context.routeWebSocket(/.*/, socket => { fail('已阻止 WebSocket'); return socket.close(); });
    await context.route(/.*/, async route => {
      const request = route.request();
      const url = new URL(request.url());
      const allowed = url.origin === origin && !url.username && !url.password && !url.search &&
        (request.method() === 'GET' && assets.includes(url.pathname) ||
         request.method() === 'POST' && writes.has(url.pathname));
      if (allowed) {
        // Do not let a local endpoint redirect the browser outside the isolated app.
        const response = await route.fetch({maxRedirects:0, timeout:6000}).catch(() => null);
        if (response?.ok()) return route.fulfill({response});
        fail('本机教务请求失败，' + (response ? 'HTTP ' + response.status() : '连接超时或断开'));
      } else fail('教务页面发起未授权请求，已拦截');
      return route.abort();
    });
    const page = await context.newPage();
    context.on('page', popup => { fail('已阻止额外窗口'); popup.close().catch(() => {}); });
    page.on('pageerror', () => fail('教务页面脚本异常'));
    page.on('console', msg => { if (msg.type() === 'error') fail('教务页面控制台报错'); });
    page.on('crash', () => fail('教务页面崩溃'));
    page.on('download', () => fail('已阻止文件下载'));
    const el = selector => page.locator(selector);
    const snapshot = async name => {
      if (!dir) return;
      await page.mouse.move(2, 2);
      const bytes = await page.screenshot({animations:'disabled'});
      fs.writeFileSync(path.join(dir, name + '.png'), bytes, {flag:'wx'});
    };
    const dashboard = async (role = 'student') => {
      const res = await context.request.get(origin + '/api/dashboard', {
        headers:{'X-Academic-Role':role}, maxRedirects:0, timeout:6000
      });
      ensure(res.status() === 200, '无法读取当前角色的教务数据');
      const data = await res.json();
      ensure(data.role === role && Array.isArray(data.courses) && Array.isArray(data.enrollments),
        '教务数据结构或角色不符合契约');
      return data;
    };
    const denied = async (api, role, status, reason, data = {}) => {
      const response = await context.request.post(origin + api, {
        headers:{'X-Academic-Role':role}, data, maxRedirects:0, timeout:6000
      });
      ensure(response.status() === status && (await response.json()).error?.includes(reason),
        '预期拒绝并返回 HTTP ' + status + '，实际 HTTP ' + response.status());
    };
    const course = (data, id = 'CS301') => data.courses.find(c => c.id === id);
    const enrollment = (data, id = 'CS301') => data.enrollments.find(e =>
      e.course_id === id && e.student_id === 'S001');
    const credits = data => data.courses.filter(c => c.selected).reduce((n, c) => n + c.credits, 0);
    const grade = id => el('#gradeRows tr[data-course-id="' + id + '"] .grade-value');
    const row = id => el('#courseRows [data-course-id="' + id + '"]');
    const selectRole = async role => {
      await el('#role').selectOption(role);
      await el(role === 'teacher' ? '#gradeRows .scoreInput' : '#gradeRows .grade-value').first().waitFor();
    };
    const schedule = async data => {
      await el('#content').waitFor();
      await el('#navSchedule').click();
      await el('#weekGrid').waitFor();
      const chosen = data.courses.filter(c => c.selected);
      const cells = el('#weekGrid [data-schedule-id]');
      ensure(await cells.count() === chosen.length && +await el('#selectedCount').innerText() === chosen.length &&
        +await el('#credits').innerText() === credits(data), '课表门数或学分与已选记录不一致');
      const days = await el('#weekGrid .weekday').count();
      for (const c of chosen) {
        const slot = ((c.period - 1) / 2) * days + c.day - 1;
        const cell = el('#weekGrid .slot').nth(slot).locator('[data-schedule-id]');
        ensure(await cell.isVisible() && await cell.getAttribute('data-schedule-id') === c.id &&
          (await cell.innerText()).includes(c.name) && (await cell.innerText()).includes(c.room),
          '周课表课程、所在星期、节次或教室与教务数据不一致');
      }
    };
    const search = async (id, term = id) => {
      await el('#courseSearch').fill(term);
      await row(id).waitFor();
      ensure(await el('#courseRows [data-course-id]').count() === 1, '检索返回了不匹配的课程');
    };
    const confirm = async action => {
      await el('#confirmAction').click();
      await el('#resultMessage').filter({hasText:action + '成功'}).waitFor();
      await el('#closeResult').click();
    };
    step = '读取本机教务数据';
    const before = await dashboard();
    const target = course(before);
    const score = 96;
    let selected, gradeRow, api;
    await test('课表 · 初始视图与学期', async () => {
      await page.goto(origin);
      await el('#content').waitFor();
      const start = await el('html').getAttribute('data-start');
      ensure(['schedule','courses','grades'].includes(start) && await el('#' + start).isVisible() &&
        await el('#role').inputValue() === 'student' && (await el('#term').innerText()).includes(before.term),
        '学生默认页或学期与配置不符');
      ensure(before.student.id === 'S001' && before.enrollments.length === 4 &&
        target && !target.selected && target.enrolled < target.capacity, '请使用全新独立的教务测试数据库');
      evidence.initial_view = start;
      await snapshot('before');
    });
    await test('课表 · 课程门数与学分对账', async () => {
      await schedule(before);
      evidence.credits_before = credits(before);
      await snapshot('schedule');
    });
    await test('课程检索 · 课号和名称精确定位', async () => {
      await el('#navCourses').click();
      await snapshot('courses');
      await search('CS301', target.name);
      await search('CS301');
      ensure((await row('CS301').innerText()).includes(target.name), '课程名称不匹配');
    });
    for (const [name, id, mark, reason] of [['容量校验','AR202','已满','已满'], ['冲突校验','PH201','时间冲突','时间冲突']]) {
      await test(name + ' · 页面禁选与接口拒绝', async () => {
        await search(id);
        ensure((await row(id).locator('.course-status').innerText()).includes(mark) &&
          await row(id).locator('button').isDisabled(), '课程状态提示或禁选按钮异常');
        await denied('/api/courses/' + id + '/enroll', 'student', 409, reason);
        ensure(equal(await dashboard(), before), '被拒绝的申请改变了教务数据');
      });
    }
    await test('选课确认 · 确认前不写入', async () => {
      await search('CS301');
      await row('CS301').locator('.enroll').click();
      await el('#confirmDialog').waitFor();
      ensure((await el('#courseDetails').innerText()).includes(target.name) &&
        equal(await dashboard(), before), '确认信息不正确或提前扣减名额');
      await snapshot('confirm');
    });
    await test('选课确认 · 名额学分和课表同步', async () => {
      await confirm('选课');
      selected = await dashboard();
      ensure(course(selected).selected && enrollment(selected) && course(selected).enrolled === target.enrolled + 1 &&
        credits(selected) === credits(before) + target.credits, '选课后名额、记录或学分不一致');
      await schedule(selected);
    });
    await test('退选确认 · 恢复课表学分和名额', async () => {
      await el('#navCourses').click();
      await search('CS301');
      await row('CS301').locator('.drop').click();
      ensure(equal(await dashboard(), selected), '退选确认前已释放名额');
      await confirm('退选');
      const dropped = await dashboard();
      ensure(equal(dropped.courses, before.courses) && equal(dropped.enrollments, before.enrollments),
        '退选后课程容量或选课记录未恢复');
      await schedule(dropped);
    });
    await test('选课确认 · 再选并刷新后保留', async () => {
      await el('#navCourses').click();
      await search('CS301');
      await row('CS301').locator('.enroll').click();
      await confirm('选课');
      await page.reload();
      selected = await dashboard();
      const id = enrollment(selected)?.id;
      ensure(Number.isSafeInteger(id) && id > 0 && course(selected).selected &&
        course(selected).enrolled === target.enrolled + 1, '重载后选课记录或名额不正确');
      await schedule(selected);
      Object.assign(evidence, {course_id:'CS301', enrollment_id:id, credits_after:credits(selected)});
      api = '/api/enrollments/' + id;
      writes.add(api + '/grade');
      writes.add(api + '/publish');
      gradeRow = el('#gradeRows tr[data-enrollment-id="' + id + '"]');
    });
    await test('成绩可见性 · 已公布可查且草稿隐藏', async () => {
      await el('#navGrades').click();
      ensure(await grade('MA102').innerText() === '92' && await grade('CS201').innerText() === '待公布' &&
        enrollment(selected, 'CS201').score === null && selected.enrollments.every(e => e.student_id === 'S001'),
        '学生成绩列表泄露草稿或缺少已发布成绩');
    });
    await test('成绩录入 · 学生越权写入被拒', async () => {
      ensure(!await el('#gradeRows .scoreInput').count(), '学生可见录分入口');
      await denied(api + '/grade', 'student', 403, '教师', {score});
      await denied(api + '/publish', 'student', 403, '教师');
      ensure(enrollment(await dashboard('teacher')).score === null, '越权请求写入了分数');
    });
    await test('成绩录入 · 教师保存草稿', async () => {
      await selectRole('teacher');
      await gradeRow.locator('.scoreInput').fill(String(score));
      await Promise.all([page.waitForResponse(origin + api + '/grade'), gradeRow.locator('.saveScore').click()]);
      const draft = enrollment(await dashboard('teacher'));
      ensure(draft.score === score && draft.published === false, '教师草稿未保存或提前发布');
      await gradeRow.locator('.publishScore:enabled').waitFor();
      ensure(await gradeRow.locator('.grade-status').innerText() === '草稿', '教师页面未显示草稿状态');
      await snapshot('teacher');
    });
    await test('成绩可见性 · 草稿不返回学生端', async () => {
      await selectRole('student');
      const student = enrollment(await dashboard());
      ensure(student.score === null && student.published === false && await grade('CS301').innerText() === '待公布',
        '新录入成绩在发布前已对学生可见');
    });
    await test('成绩发布 · 教师发布后锁定分数', async () => {
      await selectRole('teacher');
      ensure(await gradeRow.locator('.scoreInput').inputValue() === String(score), '教师重新读取草稿失败');
      await Promise.all([page.waitForResponse(origin + api + '/publish'), gradeRow.locator('.publishScore').click()]);
      await gradeRow.locator('.scoreInput:disabled').waitFor();
      ensure(await gradeRow.locator('.publishScore').isDisabled() &&
        await gradeRow.locator('.grade-status').innerText() === '已发布', '发布状态或按钮锁定异常');
      await denied(api + '/grade', 'teacher', 409, '已发布', {score:80});
      const published = enrollment(await dashboard('teacher'));
      ensure(published.published === true && published.score === score, '发布后成绩缺失或被改写');
    });
    await test('成绩可见性 · 学生重载后可查新成绩', async () => {
      await selectRole('student');
      ensure(await grade('CS301').innerText() === String(score), '角色切换后未显示新成绩');
      await page.reload();
      await el('#content').waitFor();
      await el('#navGrades').click();
      const published = enrollment(await dashboard());
      ensure(published.published === true && published.score === score &&
        await grade('CS301').innerText() === String(score), '学生页面和已发布成绩未同步');
      Object.assign(evidence, {score:published.score, published:published.published});
      await snapshot('after');
    });
    return {passed:true, tests:checks.length, checks, evidence, browser:browser.version(),
      summary:'课表和学分对账、课程检索与选退课、满员和冲突拦截、成绩录入发布及学生可见性均通过。'};
  } finally {
    await browser.close();
  }
}

verify(process.argv[2], process.argv[3]).catch(error => {
  process.exitCode = 1;
  const reason = blocked || (error instanceof CheckError ? error.message :
    error.name === 'TimeoutError' ? '等候页面控件或接口响应超时' : '请检查 Edge、验收组件和教务服务');
  return {passed:false, step, error:step + '未通过。' + reason, tests:checks.length, checks};
}).then(report => console.log(JSON.stringify(report)));
