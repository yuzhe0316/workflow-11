import {versionBar,deliveryLabel} from './versions.js';

function componentPanel(update, diff, e) {
  if (!['eligible','fresh','planned','assembled'].includes(update?.status)) return '';
  const {status,reason,base}=update;
  const [changes,changed,retained,removed,roles]=['changes','changed','retained','removed','roles']
    .map(key=>Array.isArray(update[key])?update[key]:[]);
  const ready=status==='assembled';
  const summary=status==='eligible'?'等待比对文件':status==='fresh'?'独立装配':
    [ready?'已装配':'装配计划',`新增或修改 ${changed.length}`,`原样沿用 ${retained.length}`,
     removed.length?`移除 ${removed.length}`:''].filter(Boolean).join(' · ');
  const rows=[['新增或修改',changed],['原样沿用',retained],['移除',removed]]
    .filter(([,paths])=>paths.length)
    .map(([label,paths])=>`<dt>${ready?'':'拟'}${label}</dt><dd>${paths.map(p=>`<code>${e(p)}</code>`).join('')}</dd>`).join('');
  return `<details class="design-note component-note" data-fold="component-update">
    <summary>本版改动<span>${summary}</span></summary>
    ${reason?`<p>${e(reason)}</p>`:''}
    ${changes.length?`<ul>${changes.map(item=>`<li>${e(item)}</li>`).join('')}</ul>`:''}
    ${rows||roles.length?`<dl>${rows}${roles.length?`<dt>编码分工</dt><dd>${e(roles.join('、'))}</dd>`:''}</dl>`:''}
    ${diff}
    <p>${base?`原版封存包 <code title="${e(base)}">${e(String(base).slice(0,12))}</code>　`:''}本版须独立完成整包验收${retained.length?'，包括原样沿用的文件':''}。</p>
  </details>`;
}

function publicGuide(value) {
  try {
    const url = new URL(value);
    return url.protocol==='https:' && !url.username && !url.password ? url : null;
  } catch { return null; }
}

function researchPanel(run, e) {
  const report=run.research;
  if (!report) return '';
  const {sources=[], unavailable=[], plan={}, gaps=[]}=report;
  const decisions=run.spec?.reference_decisions||run.meeting?.reference_decisions||
    run.spec?.decisions||run.meeting?.decisions||report.decisions||{};
  const links=run.spec?.reference_links||run.meeting?.reference_links||[];
  const requirements=run.spec?.requirements||[];
  const domain=sources.filter(s=>s.kind==='domain').length;
  const missing=gaps.length || report.sufficient===false;
  const counts=[`已核对 ${sources.length} 份资料`,
    plan.domain_minimum>0?`同类业务 ${domain} 份`:'',
    unavailable.length?`${unavailable.length} 份不可用`:''].filter(Boolean).join(' · ');
  const sourceRows=sources.map(source=>{
    const url=publicGuide(source.url);
    const label=source.publisher||url?.hostname||source.id;
    const type=source.kind==='domain'?'同类业务':source.kind==='support'?'辅助资料':'';
    const parent=sources.find(s=>s.id===source.discovered_from);
    const metadata=[type,source.checked_at?.slice(0,10),source.reused?'本轮复用':'',parent?'由「'+parent.focus+'」发现':''].filter(Boolean);
    const targets=links.filter(item=>item.source_id===source.id);
    const tasks=(run.work_plan||[]).filter(task=>task.reference_ids?.includes(source.id));
    const records=(targets.length?targets:[{requirement:source.requirement}]).map(item=>{
      const decision=item.decision||decisions[source.id];
      const status=({adopt:'采纳',adapt:'调整后采用',reject:'未采用',recorded:'已记录'})[item.disposition]||
        (decision?'产品取舍':'参考建议');
      const requirement=requirements.find(r=>r.id===item.requirement);
      return `<div class="reference-decision">
        <b>${e(status)}</b>${item.requirement?`<span>${e([item.requirement,requirement?.title].filter(Boolean).join(' · '))}</span>`:''}
        <p>${e(decision||source.proposal||'等待产品角色记录取舍。')}</p></div>`;
    }).join('');
    return `<div class="reference-row">
      <div><b>${e(label)}</b><small>${e(metadata.join(' · '))}</small>
        ${url?`<a href="${e(url.href)}" target="_blank" rel="noopener noreferrer">${e(source.title||url.hostname)} ↗</a>`:e(source.title)}
        ${source.sha256?`<small title="${e(source.sha256)}">SHA-256 · ${e(source.sha256.slice(0,10))}</small>`:''}</div>
      <div>${source.focus?`<strong>${e(source.focus)}</strong>`:''}
        ${source.observations?.length?`<small>正文关键词　${e(source.observations.join('、'))}</small>`:''}${records}</div>
      <div class="reference-tasks">${tasks.length?tasks.map(t=>`<div><code>${e(t.id)}</code>${e(t.title)}</div>`).join(''):
        `<small>${targets.some(t=>['adopt','adapt'].includes(t.disposition))&&!run.work_plan?.length?'等待编排':'无关联任务'}</small>`}</div>
    </div>`;
  }).join('');
  const limits=[plan.minimum>0?`至少 ${Number(plan.minimum)} 份资料`:'',
    plan.domain_minimum>0?`其中同类业务至少 ${Number(plan.domain_minimum)} 份`:''].filter(Boolean);
  return `<details class="design-note research-note" data-fold="product-research"${missing?' open':''}>
    <summary>产品调研与取舍<span>${missing?'资料不足 · ':''}${counts}</span></summary>
    ${missing?`<p class="reference-gap">${e(gaps.join('。')||'暂时缺少可核对的资料，请检查来源后再重试。')}</p>`:''}
    ${plan.focus?.length?`<p>调研重点　${e(plan.focus.join('、'))}</p>`:''}
    <p>${limits.length?e(limits.join('，'))+'。':''}调研用于方案设计，功能是否通过以本次实测为准。</p>
    ${sourceRows?`<div class="reference-row reference-heading"><b>公开来源</b><b>产品决策与对应条款</b><b>关联任务</b></div>${sourceRows}`:''}
    ${unavailable.map(s=>`<p class="reference-unavailable">${e(s.error||'无法核对')} · ${e(s.url||s.id)}</p>`).join('')}
  </details>`;
}

function selectionPanel(a,e) {
  const choice=a.selection;
  if (!choice) return '';
  return `<div class="template-choice">
    <b>选择 ${e(choice.selected)}</b><div>${e(choice.reason)}</div>
    ${(choice.alternatives||[]).map(t=>`<div>${e(t.id)}　${e(t.name)}</div><div>${e(t.reason)}</div>`).join('')}
  </div>`;
}

// Shared by the live workspace, evidence page and delivery center.
function evidencePanel(run, state, e) {
  if (!['quality','workflow','team','delivery'].includes(state.view)) return '';
  const router=run.orchestration?.router, book=run.contracts;
  const changes=run.change_report, baseline=run.baseline, failed=router?.decisions?.at(-1);
  const note=run.status==='failed'&&failed&&failed.node===run.stage&&run.nodes?.some(n=>n.id===failed.node&&n.attempt===failed.attempt)
    ? `<p class="next-check"><b>${e(failed.category)} · ${e(failed.owner)}</b>　${e(failed.action)}${failed.failed_seats?.length&&!run.review_hold?' · '+e(failed.failed_seats.join('、')):''}</p>`+
      (run.review_hold?.items||[]).map(r=>`<p class="next-check"><b>${e(r.label)}</b>　${e(r.summary)}</p>`).join('') : '';
  const impact=run.impact;
  const diff=impact?`<p class="next-check">${[
    `沿用 ${Object.keys(impact.matching).length} 条验收条件`,
    impact.requires_new.length?'需要新证据 '+e(impact.requires_new.join('、')):run.component_update?'':'本版重新验收',
    impact.retired_probes?`停用 ${Number(impact.retired_probes)} 条旧用例`:''
  ].filter(Boolean).join(' · ')}</p>`:'';
  const update=componentPanel(run.component_update,diff,e);
  const change=(update?'':diff)+(baseline?`<p class="next-check">${changes?'本次已改':'计划修改'} ${e((changes?.changed||baseline.targets).map(f=>({markup:'index.html',logic:'app.js',style:'style.css'}[f]||f)).join('、'))}。原版本独立保留。</p>`:'');
  const guides=researchPanel(run,e);
  if (state.view==='team'||!book) return note+update+change+guides;
  const layers=book?.layers||[];
  const detail=state.view==='quality'||state.view==='delivery';
  const trace=detail?(book?.trace||[]).map(row=>{
    const current=row.evidence.filter(item=>item.current!==false);
    const assertions=[...new Set(current.flatMap(v=>v.assertions||[]))];
    const present=run.delivery_status==='verified'&&run.browser_evidence?.covered?.includes(row.id);
    return `<li><div><b>${e(row.id)}　${e(row.title)}</b><small>${e(row.tasks.join(' · '))}</small></div>
      <p>${e(row.acceptance)}</p><small>${run.delivery_status==='invalid'?'交付包已失效':present?'浏览器已覆盖':assertions.length?'已核验 '+assertions.length+' 项断言':current.length?'有检查记录，行为结果待核对':'等待验证'}</small>
      ${assertions.length?`<p>${e(assertions.join('　·　'))}</p>`:''}</li>`;
  }).join(''):'';
  const schedule=router?.waves?.length?`<p>任务顺序　${router.waves.map(group=>e(group.join(' + '))).join(' → ')}</p>`:'';
  return `${note}${update}${guides}<details class="design-note audit-book" data-fold="contract-book"><summary>验收契约　${layers.length} / 5 <span>${e(router?.deliverable||'工程记录')}</span></summary>
    <div class="contract-steps">${['项目','需求','架构','任务','验收'].map((name,i)=>{
      const layer=layers[i];
      return `<div><b>${e(name)}</b><small>${layer?e(layer.sha256.slice(0,10)):'待冻结'}</small></div>`;
    }).join('')}</div>
    ${change}${schedule}
    ${router?.verification?.length?`<p>验证顺序　${e(router.verification.join(' → '))}</p>`:''}
    ${run.project_memory&&(!run.replan||impact)?`<p>保留上版回归用例 ${Number(impact?.carried_probes??run.project_memory.verification.probes)} 条，本版重新执行。</p>`:''}
    ${trace?`<ul class="contract-rows">${trace}</ul>`:''}
    ${book?.revision?`<p>源码版本　<code>${e(book.revision.slice(0,16))}</code></p>`:''}
    ${book?.package_sha256?`<p>封存版本　<code>${e(book.package_sha256.slice(0,16))}</code></p>`:''}
    </details>`;
}

function experiencePanel(experience, e) {
  const items=experience?.items;
  if (!Array.isArray(items)||!items.length) return '';
  const matches=items.map(item=>{
    const source=item.source==='verified'?`${e(item.successes)} 个本地项目有同类能力的实测证据`:'通用经验库';
    const warning=item.regressions>0?` · ${e(item.regressions)} 个项目的实测结果曾退化`:'';
    const lessons=(item.lessons||[]).map(lesson=>
      `<dt>${e(lesson.label||lesson.stage)}</dt><dd>${e(lesson.advice)}</dd>`).join('');
    return `<div class="experience-item"><b>${e(item.title)}</b><span>${source}${warning}</span>
      <p>适用情形　${e(item.reason)}</p><dl>${lessons}</dl></div>`;
  }).join('');
  const skipped=(experience.skipped||[]).map(item=>
    `<p>未采用「${e(item.title)}」　${e(item.reason)}</p>`).join('');
  return `<details class="design-note experience-note" data-fold="experience">
    <summary>经验参考<span>匹配 ${items.length} 条 · 不能替代本版验收</span></summary>
    ${experience.policy?`<p>${e(experience.policy)}</p>`:''}${matches}${skipped}</details>`;
}

export function verification(run, state, e) {
  const bar=state.view==='team'?'':versionBar(run,state,e);
  const reference=['team','quality'].includes(state.view)?experiencePanel(run.experience,e):'';
  if(run.delivery_status==='invalid')return bar+`<section class="proof-bar paused"><div><strong>交付包已失效</strong><p>${e(run.invalid_reason)}</p></div></section>`+componentPanel(run.component_update,'',e)+reference;
  return bar+evidencePanel(run,state,e)+deliveryControls(run,state,e)+reference;
}

function deliveryControls(run, state, e) {
  const split=['finance','resource','rest'].includes(run.variant);
  const type=deliveryLabel(run.variant);
  const scope=run.variant==='rest'?'提供业务接口和数据库，供已有网页或其他软件调用，不含操作页面。':
    split?'用户在网页上操作，后端负责处理业务，数据保存在本机数据库中。':'可在浏览器直接打开，没有共享数据的后台服务。';
  const actions = run.allowed_actions || [];
  const button = (key, label) => !run.replay && actions.includes(key)
    ? `<button class="button button-small button-secondary" type="button" data-action="${key}" ${state.busy?'disabled':''}>${state.busy && state.action===key?'处理中…':label}</button>` : '';
  const canExport=(run.delivery_status==='preview'||(!run.package && ['failed','cancelled','waiting_human','ready'].includes(run.status))) &&
    (split||run.variant==='custom')&&!run.replay&&run.nodes?.find(n=>n.id==='coding')?.status==='completed';
  const preview=canExport?`<section class="proof-bar"><div><strong>已保留阶段成果 · 尚未签收</strong><p>仅导出已核对过文件摘要的代码，预览不代表行为验收通过。</p></div>
    <a class="button button-secondary button-small" download href="/api/runs/${encodeURIComponent(run.id)}/preview">导出预览 ZIP</a></section>`:'';
  if (split && state.view==='delivery' && run.package) {
    return `<section class="proof-bar"><div><strong>${e(type)}</strong><p>${scope}</p>
      ${run.storage_schema?'<p>同一版本再次启动可读取上次的数据。新版本使用独立数据库。</p>':''}
      ${run.architecture?.domain==='exchange'?'<p>按发布、下单、取消、重新购买、卖家交付和买家收货依次体验。模拟交易不涉及真实付款。</p>':''}
      ${run.artifacts?.some(a=>a.path==='artifacts/execution-receipt.json')?'<p>包内 <code>artifacts/execution-receipt.json</code> 记录本机 Codex 的角色与请求凭据。</p>':''}
      ${run.spec?.openapi_sha256?'<p>接口说明在 <code>solution/openapi.json</code>，包含可选分类、状态和写入权限。</p>':''}
      <p>解压后在 solution 目录执行 <code>python backend/server.py</code>，${run.variant==='rest'?'接口路径和请求头见包内 README。':'用浏览器打开终端显示的地址。'}教学角色与数据均为模拟。</p></div></section>`;
  }
  if (!split&&run.variant!=='custom' || split&&!run.service_id&&!run.architecture) return preview;
  const b=run.budget, proof=run.browser_evidence;
  const a=run.architecture;
  const design = a && ['team','workflow','quality'].includes(state.view)?`<details class="design-note" data-fold="architecture">
    <summary>${e(type)}　<span>查看方案依据与验收预期</span></summary>
    <p>${scope}${split?' 后端使用 Python 和 SQLite。':''}</p>
    ${a.templates?.length?`<strong>本次采用的模板与检查重点</strong><ul>${a.templates.map(t=>
      `<li><b>${e(t.id)}　${e(t.name)}</b>　${e(t.criteria)}</li>`).join('')}</ul>`:''}
    ${selectionPanel(a,e)}
    ${a.reason&&a.reason!==a.selection?.reason?`<p>${e(a.reason)}</p>`:''}<p>角色　${e(a.roles.join('、'))}</p><p>业务流程　${e(a.operations.join(' → '))}</p>
    ${a.boundary?`<strong>本次交付范围</strong><p>${e(a.boundary.target)}。不包含${e(a.boundary.exclusions.join('、'))}。</p>
      ${a.boundary.suggestions.length?`<p>方案扩写中提及的${e(a.boundary.suggestions.join('、'))}未纳入本次验收。</p>`:''}`:''}
    <strong>方案验收目标 · 逐项核对实测证据</strong><ol>${a.acceptance.map(t=>'<li>'+e(t)+'</li>').join('')}</ol>
    ${run.variant==='finance'?'<p>采用校园经费教学工程，角色和数据为模拟。未接入真实支付。</p>':''}</details>` : '';
  const history=run.convergence?.history||[];
  const decisions=history.length?`<details class="design-note" data-fold="convergence"><summary>返修决策 · ${history.length} 次记录</summary>
    ${history.map(x=>`<p>${e(({disproved:'实测反证',stagnant:'实测无改善',rollback:'退化拦截',regression:'回归复验',pause:'已暂停',supplement:'补证'})[x.decision]||x.decision)} · ${e(x.reason)} ${e(x.owner||'')}</p>`).join('')}</details>`:'';
  const budget = !b || ['team','delivery'].includes(state.view) ? '' : `<section class="proof-bar ${run.pause?'paused':''}">
    <div><strong>${run.pause?'项目暂停':b.shared?'跨版本合计':'项目请求'}　${b.used} / ${b.limit}</strong>
    <span> API ${b.api}　CLI ${b.cli}　剩余 ${b.remaining}${b.pending?'　待核对 '+b.pending:''}${b.in_flight?'　执行中 '+b.in_flight:''}</span>
    ${run.pause?`<p>${e(run.pause.message)}</p>`:''}
    ${state.view==='quality'?`<p>${b.shared?'同一项目各版本共享额度。':''}统计研发与重试，不含对话。已知 Token ${b.known_tokens??'—'}，${b.tokens_unknown} 次用量未知。累计请求 ${Math.round(b.elapsed_seconds||0)} 秒。核对回执不会退回次数。</p>`:''}</div>
    <div>${button('set_budget','调整上限')}${button('acknowledge_pending','确认已核对回执')}</div></section>`;
  if (split || !run.package || !['quality','delivery'].includes(state.view)) return design+budget+decisions+preview;
  const passed=run.delivery_status==='verified';
  return design+budget+decisions + `<section class="proof-bar ${proof?.status==='failed'?'paused':''}">
    <div><strong>${passed?'已通过浏览器验收':'预览包 · 尚未签收'}</strong>
    <p>${e(proof?.summary||'已检查源码和 ZIP。可用本机 Edge 实测封存版本，网页请求受限，不调用模型。')}</p>
    ${proof?.missing?.length?`<p>未通过或未覆盖　${e(proof.missing.join('、'))}</p>`:''}
    ${proof?.failures?.length?`<details><summary>查看 ${proof.failures.length} 条失败记录</summary>${proof.failures.map(f=>'<p>'+e(f)+'</p>').join('')}</details>`:''}
    ${proof?.browser?`<p>Edge ${e(proof.browser)}　仅验证已列出的操作与断言。完整报告见交付回执。</p>`:''}</div>
    <div>${button('check_browser',proof?'重新实测':'运行浏览器验收')}</div></section>`+preview;
}
