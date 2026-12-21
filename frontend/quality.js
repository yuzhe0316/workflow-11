// 只消费当前快照。历史事件不会借用今天的通过状态。
const names = {
  intake:'需求基线',meeting:'多方提案',spec:'验收条件',planning:'任务与依赖',design_review:'设计评审',
  coding:'编码与集成',api_test:'接口测试',e2e_test:'业务场景',review:'缺陷复验',release:'交付封存',
};
const status = {completed:'已通过',failed:'未通过',running:'检查中',pending:'未开始',cancelled:'已取消'};
const customNames = {api_test:'页面与语法',e2e_test:'验收清单'};
const scope = run => run.variant==='custom' ? '静态检查与浏览器交互分别验收，覆盖不足时仅提供预览包。'
  : run.variant==='rest'?'独立 HTTP 和数据库验证，解压后再次执行。'
  : run.variant==='resource'?'核对 API 并发、事务、双用户浏览器操作与解压复验。'
  : run.variant==='finance'?'校园财务教学工程，按接口事务、浏览器对账和解压复验分别核对。'
  : '自动测试覆盖 Python 接口和命令行。'+(run.variant==='web'?'网页交互需另行验收。':'');
const latest = list => list[list.length-1];

export function checkpoint(run,busy,e) {
  if(run.replay || run.status!=='waiting_human' || !run.waiting)return '';
  const auto=run.allowed_actions?.includes('auto_continue');
  const canClick=busy?'disabled':'';
  return `<section class="qa-gate" aria-label="人工确认">
    <div><strong>${e(run.waiting.title)}</strong>
    <p>${run.waiting.next==='coding'?'下一步将开始编码。':'下一步将打包交付。'}全自动会跳过本次及后续人工确认，保留全部自动检查。${run.variant==='custom'&&run.waiting.next==='coding'?'模型调用可能计费。':''}</p></div>
    <div><button type="button" data-action="approve" ${canClick}>仅放行本次</button>
    ${auto?`<button type="button" data-action="auto_continue" ${canClick}>跳过确认，全自动继续 →</button>`:''}</div>
  </section>`;
}

function defectsPanel(run,e){
  const rows=run.defects||[];
  const remaining=rows.filter(r=>r.status!=='closed').length;
  const actors=new Map((run.agent_runs||[]).filter(a=>a.node==='review').flatMap(a=>[[a.id,a.label],[a.actor_id,a.label]]));
  if(run.executor_id)actors.set(run.executor_id,'项目执行');
  const who=id=>e(actors.get(id)||id?.split('/').pop()||'待分派');
  const record = d=>{
    const closed=d.status==='closed';
    const proof=typeof d.verification==='string'?d.verification:d.verification?.summary;
    const evidence=d.evidence||d.verification?.evidence;
    const field=(label,value)=>value?`<dt>${label}</dt><dd>${e(value)}</dd>`:'';
    return `<details class="qa-defect" data-fold="defect-${e(d.id)}" ${closed?'':'open'}>
      <summary><code>${e(d.id)}</code><b>${e(d.title)}</b>
        <span class="qa-actors">${who(d.fix_agent_id)} → ${who(d.verify_agent_id)}</span>
        <span class="qa-tag ${closed?'completed':'failed'}">${closed?'已核销':'待复验'}</span></summary>
      <dl>${field('涉及位置',d.location||d.file)}${field('验收条件',[d.requirement_id,d.acceptance].filter(Boolean).join(' · '))}
      ${field('修复记录',d.fix_summary)}${field('复验结论',evidence&&proof?.includes(evidence)?'':proof)}
      ${field('证据',evidence)}${field('核验版本',d.verified_sha256)}
      ${!proof&&!evidence?'<dt>复验证据</dt><dd>本次记录暂无独立复验证据。</dd>':''}</dl>
    </details>`;
  };
  return `<section class="qa-defects"><header><h2>缺陷核销</h2><span>${rows.length?`${rows.length-remaining} / ${rows.length} 已核销`:'暂无记录'}</span></header>
    ${rows.length?[...rows].sort((a,b)=>Number(a.status==='closed')-Number(b.status==='closed')).map(record).join(''):
       `<p>${run.review?.verdict==='pass'?'本次审查没有登记缺陷。':'审查发现的问题会在这里逐条列出修复人、复验人和证据。'}</p>`}</section>`;
}

export function qualityPage(run,state,e){
  const nodes=run.nodes, custom=run.variant==='custom';
  const label=n=>['finance','rest','resource'].includes(run.variant)?n.title:(custom&&customNames[n.id])||names[n.id]||n.title;
  const done=nodes.filter(n=>n.status==='completed');
  const focus=nodes.find(n=>n.status==='failed'||n.status==='running'||n.id===run.waiting?.node)
    ||nodes.find(n=>n.id==='review'&&run.defects?.length)||latest(done)||nodes[0];
  const active=nodes.find(n=>state.assess?.id===run.id&&state.assess.node===n.id)||focus;
  const checks=nodes.flatMap(n=>n.checks||[]);
  const commits=(run.events||[]).filter(ev=>ev.type==='human.approved'||ev.details?.skipped_human===true);
  const mode=commits.some(ev=>ev.details?.skipped_human)?'已切换全自动':run.review_policy==='strict'?'关键节点人工确认':'跳过人工确认';
  const group=active.proof, items=active.checks||[];
  const artifacts=(run.artifacts||[]).filter(a=>a.node===active.id&&(!group?.output_ids||group.output_ids.includes(a.id)));
  const evidenceRow=c=>{
    const detail=String(c.detail||'');
    const req=run.spec?.requirements?.find(r=>c.key==='evidence_'+r.id);
    const title=req?req.id+' · '+req.title:c.label;
    const extra=req?`<small>${e(req.acceptance)}</small>`:'';
    const expandable=!!req||detail.length>70;
    const cases=detail.split('、');
    const caption=req&&c.passed?cases.length+' 个用例':'查看证据';
    return `<li class="${c.passed?'':'qa-alert'}">
      <span class="qa-tag ${c.passed?'completed':'failed'}">${c.passed?'通过':'失败'}</span>
      <div>${expandable?`<details data-fold="check-${e(c.id)}" ${c.passed?'':'open'}>
        <summary><b>${e(title)}</b><span>${caption}</span></summary>${extra}<small>${e(detail)}</small></details>`:
        `<b>${e(title)}</b>${detail?`<span class="qa-extra">${e(detail)}</span>`:''}`}</div>
      <code>${e(c.id)}</code></li>`;
  };
  const open=(run.defects||[]).filter(d=>d.status!=='closed').length;
  return `<section class="qa-page" data-enter>
    <header class="qa-title"><div><h1>质量验收</h1><p>${scope(run)}</p></div><button type="button" data-go="trace">${mode} · 决策记录 ↗</button></header>
    ${checkpoint(run,state.busy,e)}
    <div class="qa-overview">
      <strong>${done.length}<small> / ${nodes.length} 步通过</small></strong>
      <div class="qa-scale" aria-hidden="true">${nodes.map(n=>`<i class="${e(n.status)}"></i>`).join('')}</div>
      <span>${checks.filter(c=>c.passed).length} / ${checks.length} 项检查</span>
      <span class="${open?'qa-alert':''}">${open} 条待复验</span>
    </div>
    <div class="qa-inspect">
      <nav aria-label="节点验收记录">${nodes.map(n=>`<button class="qa-node" type="button" data-assess="${e(n.id)}" ${n===active?'aria-current="step"':''}>
        <code>${e(n.code)}</code><b>${e(label(n))}</b><span class="qa-tag ${e(n.status)}">${e(n.inherited_from?'沿用':status[n.status]||n.status)}</span></button>`).join('')}</nav>
      <article class="qa-proof">
        <header><div><small>${e(active.code)} · ${e(active.role_label||label(active))}${active.attempt?` · 第 ${active.attempt} 次`:''}</small>
          <h2>${e(active.title)}</h2></div>
          <button type="button" data-wb-open-node="${e(active.id)}">执行日志 ↗</button></header>
        <p class="${active.error?'qa-alert':''}">${e(active.error||active.summary||'等待执行。完成后可在这里检查交接记录与产物。')}</p>
        ${active.status==='failed'&&!run.replay&&run.allowed_actions?.includes('retry')?`<button class="qa-retry" data-action="retry" ${state.busy?'disabled':''}>重试这个节点</button>`:''}
        ${run.variant==='custom'&&active.id==='review'&&active.status==='failed'&&!run.replay&&run.allowed_actions?.includes('retry')?`<button class="qa-retry" data-feedback-retry ${state.busy?'disabled':''}>补充反馈并重试</button>`:''}
        ${group?.passed?`<div class="qa-stamp" title="${e(group.digest)}">交接校验通过<span>${group.inputs} 份输入 · ${group.files} 份在用文件</span><code>SHA-256 ${e(group.digest.slice(0,12))}</code></div>`:
          active.inherited_from?'<p>沿用原项目已核对的方案文件。</p>':active.status==='completed'?'<p>历史记录未保存交接摘要。</p>':''}
        ${items.length?`<ul>${items.map(evidenceRow).join('')}</ul>`:''}
        ${artifacts.length?`<button class="qa-files" data-wb-open-node="${e(active.id)}" data-wb-tab="artifacts">查看 ${artifacts.length} 份节点产物 ↗</button>`:''}
      </article>
    </div>
    ${defectsPanel(run,e)}
  </section>`;
}
