// Render the same project records in the workspace and the downloadable handoff.
const array=value=>Array.isArray(value)?value:[];
const present=value=>typeof value==='string'&&value.trim();
const taskDeps=t=>array(t.depends_on);

const actions={change:'修改',retain:'沿用',integrate:'联调',retest:'复验',update_tests:'更新测试'};
const scopeLabel=t=>Object.hasOwn(actions,t.component_scope?.action)?actions[t.component_scope.action]:'';

// Prefer the saved routing order, including conflicts between writers of the same file.
// Older projects and partial plans may contain only dependencies.
function taskGraph(tasks,e,router){
  const known=new Set(tasks.map(t=>t.id)),done=new Set(),layers=[];
  const fallback=()=>`<div class="plan-warning">依赖关系不完整或存在循环，请核对任务清单。</div>
    <ul>${tasks.map(t=>`<li><b>${e(t.id)} · ${e(t.title)}</b><span>依赖 ${e(taskDeps(t).join('、')||'—')}</span></li>`).join('')}</ul>`;
  if(known.size!==tasks.length||tasks.some(t=>!t.id||!Array.isArray(t.depends_on)))return fallback();
  const waves=array(router?.waves);
  const recorded=waves.length>0&&!array(router.reused).length;
  const byId=new Map(tasks.map(t=>[t.id,t]));
  while(done.size<tasks.length){
    const ready=t=>t&&!done.has(t.id)&&taskDeps(t).every(id=>done.has(id));
    const layer=recorded?array(waves[layers.length]).map(id=>byId.get(id)):tasks.filter(ready);
    if(!layer.length||new Set(layer).size!==layer.length||!layer.every(ready))return fallback();
    layers.push(layer);
    for(const t of layer)done.add(t.id);
  }
  if(recorded&&waves.length!==layers.length)return fallback();
  const parallel=recorded&&router.parallelism!==1;
  const center=(i,count)=>100*(i+.5)/count;
  const links=(prev,row)=>{
    const lines=row.flatMap((t,i)=>taskDeps(t).map(dep=>{
      const j=prev.findIndex(p=>p.id===dep);
      if(j<0)return '';
      const x=center(j,prev.length),y=center(i,row.length);
      return `<path d="M${x} 0 C${x} 14 ${y} 8 ${y} 22" vector-effect="non-scaling-stroke"/>`;
    }));
    return `<svg viewBox="0 0 100 22" preserveAspectRatio="none" aria-hidden="true">${lines.join('')}</svg>`;
  };
  return `<div class="plan-flow" role="group" aria-label="${recorded?'按编排批次排列':'按任务依赖排列'}">
    ${layers.map((layer,i)=>`${i?links(layers[i-1],layer):''}
      <div class="plan-layer">${layer.map(t=>`<div class="plan-task">
        <span>${e(t.id)}${layer.length>1?(parallel?' · 可并行':' · 同层'):''}${scopeLabel(t)?` <em data-action="${e(t.component_scope.action)}">${scopeLabel(t)}</em>`:''}</span>
        <b>${e(t.title)}</b>${taskDeps(t).length?`<small>依赖 ${e(taskDeps(t).join('、'))}</small>`:''}
      </div>`).join('')}</div>`).join('')}
  </div>`;
}

const apiLabels={
  test_atomicity:'业务与审计同步回滚',test_origin_and_paths:'请求来源和接口路径',
  test_permissions:'操作权限',test_restart:'重启后数据一致',test_validation:'非法输入拦截',
  test_create:'新增记录',test_rule:'业务规则',test_duplicate:'重复提交',test_parallel:'并发处理',
  test_owner:'记录归属',test_cancel:'取消操作',test_catalog:'初始清单',test_update:'修改记录',
  test_delete:'删除记录',test_concurrent:'并发请求',test_summary:'汇总统计',
  test_origin_role_and_file_boundary:'来源、角色与文件边界',test_validation_and_atomicity:'输入校验与事务原子性',
  test_approve_and_audit:'审批与审计记录',test_reject_and_reason:'拒绝与原因',test_budget_race:'预算并发争用',
  test_double_approval_race:'重复审批拦截',test_seed:'初始数据',test_reopen_database:'数据库重开',
  test_teacher_scope:'教师申请与审计范围隔离'
};
const exchangeLabels={...apiLabels,test_buy:'下单与金额锁定',test_cancel:'取消后恢复可售',
  test_catalog:'初始商品清单',test_confirm:'买家确认收货',test_handover:'卖家交付',
  test_parallel_buy:'并发下单防超卖',test_privacy:'订单隔离',test_publish:'发布商品'};

export function canExportHandoffs(run){
  return Boolean(run.status==='completed'&&!run.replay&&run.delivery_status==='verified'&&run.package?.verified===true
    &&present(run.package.sha256)&&array(run.phases).length);
}

export function reportFor(run){
  if(canExportHandoffs(run)&&run.node_handoffs?.archive===run.package.sha256)return run.node_handoffs;
}

function checkSummary(report){
  if(!report)return '';
  if(report.passed===false)return '未通过';
  const checks=array(report.checks);
  return report.passed===true&&checks.length>0&&report.tests===checks.length&&checks.every(present)&&new Set(checks).size===checks.length
    ?'全部通过':'请核对检查报告';
}

function nodeFacts(run,phase,files){
  const {architecture:arch,meeting,package:pkg,test_summary:tests}=run;
  const probe=run.variant==='rest'?'独立 API':'浏览器';
  const rows=[];
  const add=(name,value)=>{if(present(name)&&present(value))rows.push([name,value]);};
  let tasks=[],report,label;
  switch(phase.id){
    case 'intake':
      add('交付形态',array(arch?.templates).map(t=>t.name).filter(present).join(' · ')||arch?.kind||run.intake?.target);
      add('选型理由',arch?.reason);
      add('业务动作',array(arch?.operations).filter(present).join(' → '));
      add('范围',run.intake?.scope);
      break;
    case 'meeting': {
      add('业务流程',meeting?.workflow);
      add('系统结构',meeting?.architecture);
      for(const item of array(meeting?.proposals))add(item.label,item.summary);
      const decisions=meeting?.reference_decisions||meeting?.decisions;
      if(decisions&&!Array.isArray(decisions)){
        for(const [key,item] of Object.entries(decisions)){
          const title=array(run.research?.sources).find(r=>r.id===key)?.title||key;
          const action=({adopt:'采纳',adapt:'调整',reject:'舍弃'})[item?.action];
          add(title,typeof item==='string'?item:item?.reason&&[action,item.reason].filter(present).join(' · '));
        }
      }
      break;
    }
    case 'spec':
      for(const item of array(run.spec?.mapping)){
        const ids=array(item.contracts).filter(present);
        if(ids.length)add('预期 → '+ids.join('、'),item.expectation);
      }
      for(const r of array(run.spec?.requirements))add([r.id,r.title].filter(present).join(' · '),r.acceptance);
      break;
    case 'planning':
      tasks=array(run.work_plan).filter(Boolean);
      if(run.spec?.component_plan){
        const plan=run.spec.component_plan;
        add('本版计划',array(plan.changes).join(' · '));
        add('编码分派',array(plan.roles).join('、')||'源码一致，跳过编码调用，重新验收');
        add('复验范围',run.variant==='rest'?'接口与数据库、独立 HTTP、解压复验':'接口与数据库、浏览器交互、解压复验');
      }
      break;
    case 'design_review':
      array(run.design_review).forEach((x,i)=>add('约束 '+(i+1),x));
      break;
    case 'coding': {
      const update=run.component_update;
      const assembled=update?.status==='assembled'&&update.base===run.spec?.component_plan?.base;
      if(assembled){
        add('基准包 SHA-256',update.base?.slice(0,16));
        add('已移除',array(update.removed).join('、'));
      }else if(update?.status==='fresh')add('独立装配',update.reason);
      for(const f of files)if(f.kind==='code'&&present(f.path)){
        const name=f.path.replace(/^solution\//,'');
        const action=assembled&&update.digests?.[name]===f.sha256?
          array(update.retained).includes(name)?'沿用 · ':array(update.changed).includes(name)?'变更 · ':'':'';
        add(name,action+(f.sha256?.slice(0,12)||f.title||''));
      }
      break;
    }
    case 'api_test':
      if(run.variant==='custom'){
        const checks=array(run.nodes?.find(n=>n.id===phase.id)?.checks);
        for(const c of checks)if(c.key==='syntax'||c.key?.startsWith('dom_')){
          add(c.label,[c.passed===true?'通过':c.passed===false?'未通过':'待核对',c.detail].filter(present).join(' · '));
        }
      }else{
        report=tests?.api;
        label='接口与数据库';
      }
      break;
    case 'e2e_test':
      if(run.variant==='custom'){
        array(run.cases).forEach((cases,i)=>add(i?'异常边界':'主流程',array(cases).filter(present).join(' / ')));
        if(run.browser_plan)add('浏览器计划',array(run.browser_plan.probes).length+' 条用例，清单不代表实测通过');
      }else{
        report=tests?.e2e;
        label=probe;
        const amounts=report?.amounts_cents;
        if(amounts&&[amounts.before,amounts.after,amounts.claim].every(Number.isSafeInteger)){
          const yuan=cents=>'¥'+(cents/100).toLocaleString('zh-CN',{minimumFractionDigits:2,maximumFractionDigits:2});
          add('审批对账',`支出 ${yuan(amounts.before)} → ${yuan(amounts.after)}，申请 ${yuan(amounts.claim)}`);
          if(Number.isSafeInteger(amounts.remaining))add('审批后可用预算',yuan(amounts.remaining));
        }
      }
      break;
    case 'review':
      add('审查结论',run.review?.summary);
      add('源码摘要',tests?.api?.source_hash?.slice(0,16));
      if(run.defects?.length)add('缺陷核销',array(run.defects).filter(d=>d.status==='closed').length+' / '+run.defects.length+' 条已关闭');
      break;
    case 'release':
      if(pkg?.verified===true){
        if(run.variant==='finance'&&!run.service_id&&!run.architecture)
          add('验证方式','本地教学样板 · 接口、浏览器与解压复验，未调用模型审查');
        for(const [name,r] of [['解压后端检查',pkg.cold_start],['解压'+probe+'检查',pkg.cold_probe]]){
          if(r)add(name,(Number.isInteger(r.tests)?r.tests+' 项 · ':'')+checkSummary(r));
        }
        if(run.variant==='custom')add('浏览器实测',run.delivery_status==='verified'
          ?run.browser_evidence?.summary:run.browser_evidence?.status==='passed'?'证据待复核':run.browser_evidence?.summary||'待独立验收');
        add('ZIP 摘要',pkg.sha256?.slice(0,12));
      }
      break;
  }
  if(report&&Number.isInteger(report.audit_entries))add('审计记录',report.audit_entries+' 笔');
  if(!rows.length&&!report&&!tasks.length)add('节点记录',phase.summary);
  return {rows,tasks,report,label};
}

function testResult(run,report,label,e){
  if(!report)return '';
  const summary=checkSummary(report);
  const labels=run.architecture?.domain==='exchange'?exchangeLabels:apiLabels;
  const count=Number.isInteger(report.tests)?report.tests+' 项 ':'';
  return `<div class="node-count"><b>${count}${label}检查</b><span>${summary}</span></div>
    <div class="node-checks">${array(report.checks).filter(present).map(key=>`<span title="${e(key)}">
      ${summary==='全部通过'?'<i>✓</i>':''}${e(Object.hasOwn(labels,key)?labels[key]:key)}</span>`).join('')}</div>`;
}

function release(run,content,e){
  if(!canExportHandoffs(run))return content;
  const shot=run.market_available===true;
  const title=run.preview_app?.title;
  const opener=present(title)?'打开「'+title+'」':'';
  return `<div class="node-release">${shot?'<button class="market-shot" data-open-market aria-label="打开已交付的闲置市集"><img src="/exchange-preview.png" alt="闲置市集商品页"></button>':''}
    <div>${content}<div class="market-actions">${opener?`<button class="button button-small" data-open-market>${e(opener)} ↗</button>`:''}
      <a class="button button-secondary button-small" download href="/api/runs/${encodeURIComponent(run.id)}/package">下载原包</a>
    </div></div></div>`;
}

export function nodeResult(run,active,files,e){
  if(active.status!=='completed'||run.replay||run.delivery_status==='invalid')return '';
  const extra=reportFor(run);
  const note=extra?.nodes?.[active.code];
  const {rows,tasks,report,label}=nodeFacts(run,active,array(files));
  let html=testResult(run,report,label,e);
  if(rows.length)html+='<ul>'+rows.map(([name,value])=>`<li><b>${e(name)}</b><span>${e(value)}</span></li>`).join('')+'</ul>';
  if(tasks.length)html+=taskGraph(tasks,e,run.orchestration?.router);
  if(active.id==='release')html=release(run,html,e);
  if(!html&&!note)return '';
  const next=array(run.phases).filter(p=>array(p.depends_on).includes(active.id)).map(p=>p.label).filter(present);
  return `<div class="node-result" data-result="${e(active.code)}">
    ${note?`<div class="handoff-title">Codex · 交付后复核　${e(extra.model)}</div><p>${e(note.outcome)}</p>`:''}
    ${html}
    ${note?`<p class="node-tip"><b>${active.id==='release'?'操作建议':'交接要点'}</b>　${e(note.handoff)}</p>`:
      next.length?`<p class="node-tip"><b>下游节点</b>　${e(next.join('、'))}</p>`:''}
  </div>`;
}

// Keep untrusted summaries as literal text, never as Markdown links or HTML.
const literal=value=>String(value??'').replace(/[\r\n]+/g,' ').replace(/[\\`*_<>[\]#!|~]/g,'\\$&');

export function handoffMarkdown(run){
  if(!canExportHandoffs(run))return '';
  const extra=reportFor(run);
  const lines=['# '+literal(run.title)+' · 研发节点成果','',
    '封存包 SHA-256　'+literal(run.package.sha256),''];
  if(extra)lines.push('本地 Codex '+literal(extra.model)+' 于 '+literal(extra.finished)+' 完成交付后复核。补充说明来自一次批量请求，验收以原始记录为准。','');
  for(const n of run.phases){
    const files=array(run.artifacts).filter(f=>f.node===n.id);
    const {rows,tasks,report,label}=nodeFacts(run,n,files);
    lines.push('## '+literal(n.code)+'　'+literal(n.label),'');
    if(n.summary)lines.push(literal(n.summary),'');
    if(Number.isInteger(n.attempt))lines.push('执行记录　'+n.attempt+' 次尝试','');
    for(const [key,value] of rows)if(value!==n.summary)lines.push('- '+literal(key)+'　'+literal(value));
    for(const t of tasks){
      lines.push('- '+literal(t.id)+'　'+literal(t.title)+'　依赖 '+literal(taskDeps(t).join('、')||'—')
        +(scopeLabel(t)?'　'+scopeLabel(t):'')+(t.component_action?'　'+literal(t.component_action):''));
    }
    if(report){
      lines.push('',label+'检查　'+checkSummary(report),'');
      for(const k of array(report.checks).filter(present))lines.push('- '+literal(k));
    }
    if(files.length){
      lines.push('','节点产物','');
      for(const f of files)lines.push('- '+literal(f.path)+(f.sha256?'　'+literal(f.sha256):''));
    }
    const item=extra?.nodes?.[n.code];
    if(item)lines.push('','Codex 交付后复核　'+literal(item.outcome),'',literal(item.handoff));
    lines.push('');
  }
  return lines.join('\n');
}

export function exportHandoffs(run){
  const text=handoffMarkdown(run);
  if(!text)return;
  const file=document.createElement('a');
  file.href=URL.createObjectURL(new Blob([text],{type:'text/markdown;charset=utf-8'}));
  file.download=run.title+'-节点成果.md';
  file.click();setTimeout(()=>URL.revokeObjectURL(file.href),3000);
}

export async function openMarket(run){
  if(!run?.preview_app||!canExportHandoffs(run)||document.querySelector('.case-view'))return;
  const {title,domain}=run.preview_app;
  const hint={
    exchange:'切换买卖双方，依次体验下单、交付和确认收货。',
    reservation:'选择时段预约，再切换身份核对时段占用。',
    marketplace:'下单后切换身份，核对库存和订单归属。',
    finance:'以教师身份提交报销，再切换至财务审批并核对预算。',
    registry:'以管理员身份维护记录，再切换为只读身份核对变更。'
  }[domain];
  const box=document.createElement('dialog');
  box.className='case-view market-open';
  box.setAttribute('aria-label',title);
  box.innerHTML=`<header><b></b><small>交付物预览 · 独立临时数据库</small><button data-exit>返回协作台 ×</button></header>
    <section><main><div class="case-help"><span></span><button data-reset>重置预览</button></div>
    <div class="market-host" role="region" aria-label="项目预览"></div></main></section>`;
  box.querySelector('header b').textContent=title;
  box.querySelector('.case-help span').textContent=(hint||'')+'关闭或重置将清空预览数据。';
  document.body.append(box);
  box.showModal();
  const reset=box.querySelector('[data-reset]'),host=box.querySelector('.market-host');
  const post=(path,data)=>fetch('/api/showcase/'+path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
  let session;
  const release=()=>{
    if(session)post(session+'/close',{}).catch(()=>{});
    session=null;
  };
  box.addEventListener('close',()=>{box.remove();release();},{once:true});
  box.querySelector('[data-exit]').onclick=()=>box.close();
  reset.onclick=async()=>{
    reset.disabled=true;
    host.textContent='正在核对交付包…';
    release();
    try{
      const res=await post('reset',{run:run.id,sha256:run.package.sha256});
      const result=await res.json();
      if(!res.ok||!/^[0-9a-f]{32}$/.test(result.session)){
        host.textContent=result.error?.message||result.error||'无法核验交付物。';
        return;
      }
      session=result.session;
      if(!box.open){release();return;}
      const frame=document.createElement('iframe');
      frame.title=title;
      frame.src='/market/'+session+'/index.html';
      host.replaceChildren(frame);
    }catch{host.textContent='无法打开对应交付物，请核对原项目和封存文件。';}
    finally{reset.disabled=false;}
  };
  await reset.onclick();
}
