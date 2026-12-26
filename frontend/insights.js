import {executionGraph} from './task-state.js';

export const effortLabel = level=>({low:'低',medium:'中',high:'高',xhigh:'极高',ultra:'Ultra'})[level]||'模型默认';
export const accessLabel = mode=>({project:'项目读写',full:'完全访问',structured:'仅回复'})[mode]||'仅回复';
export const seats = [
  {role: 'product', label: '产品与用户', mark: '产'},
  {role: 'technology', label: '技术可行性', mark: '技'},
  {role: 'evidence', label: '证据与资源', mark: '证'},
  {role: 'challenger', label: '独立质疑', mark: '疑'},
];
export const stanceLabels = {support: '赞同', conditional: '有条件赞同', oppose: '反对'};
export const verdictLabels = {ready: '可进入试做', conditional: '有条件可试做', unverified: '可行性待验证', revise: '需要修订'};

// Review artifacts keep earlier rounds even after the current blackboard moves on.
export function discussionRounds(run) {
  const artifacts = run.artifacts || [];
  const start = artifacts.findLastIndex(a => a.kind === 'proposals');
  const rounds = new Map();
  if (run.proposal_release || run.proposals?.length) {
    for (const a of artifacts.slice(start + 1)) {
      if (a.kind !== 'review_round') continue;
      const stances = a.content?.stances || [];
      const round = stances[0]?.round;
      if (round) rounds.set(round, {round, stances, objections: a.content.objections || [], version:a.version});
    }
  }
  const round = run.round || 1;
  rounds.set(round, {round, stances: run.stances || [], objections: run.objections || [], version:rounds.get(round)?.version});
  return [...rounds.values()].sort((a, b) => a.round - b.round);
}

// C-1 and P-1 can recur after reframing. Resolve them within the frozen plan's own revision.
export function requirementTrail(run, baselineId, requirementId) {
  const artifacts = run.artifacts || [];
  const baseline = artifacts.find(a => a.id === baselineId && a.kind === 'baseline');
  const row = baseline?.content.requirements?.find(r => r.id === requirementId);
  if (!row) return null;
  const planIndex = artifacts.findIndex(a => a.kind === 'plan' && a.id === baseline.content.plan_id);
  const plan = artifacts[planIndex];
  const upstream = artifacts.slice(0, Math.max(0, planIndex));
  const revision = upstream.slice(upstream.findLastIndex(a => a.kind === 'brief_baseline') + 1);
  const claim = revision.findLast(a => a.kind === 'claim_pool')?.content.items?.find(c => c.id === row.source_id);
  const proposals = revision.findLast(a => a.kind === 'proposals')?.content.items || [];
  const objections = revision.findLast(a => a.kind === 'review_round')?.content.objections || [];
  return {row, baseline, plan, claim, proposals: proposals.filter(p => claim?.source_ids?.includes(p.id)),
    objections: objections.filter(o => claim && o.claim_id === claim.id)};
}

const line = value => String(value ?? '').replace(/\r?\n/g, ' ').trim();
const items = rows => rows.length ? rows.map(value => `- ${line(value)}`).join('\n') : '当前快照暂无记录。';

export function reportMarkdown(run, roleName, statusText) {
  const artifacts = run.artifacts || [];
  const baseline = artifacts.findLast(a => a.kind === 'baseline');
  const spec = artifacts.findLast(a => a.kind === 'specification');
  const current = spec && (!baseline || spec.version > baseline.version) ? spec : baseline || spec;
  const report = run.feasibility;
  const content = [
    `# ${line(run.title)} · 运行简报`,
    `运行 ${run.id} · 快照 v${run.version}${run.replay ? ' · 历史回放' : ''} · ${statusText(run.status)} · ${run.stage} / ${run.node}`,
    '## 原始需求', run.idea || '本快照尚无输入。',
    '## 讨论记录', ...discussionRounds(run).flatMap(round => [
      `### 第 ${round.round} 轮`, items(round.stances.map(s => `${roleName(s.role)} · ${stanceLabels[s.stance] || s.stance}：${s.rationale}`)),
    ]),
    '## 异议与处置', items((run.objections || []).map(o => `${o.id} · ${statusText(o.status)} · ${o.summary}${o.resolution ? ' — ' + o.resolution : ''}`)),
    '## 方案与确认', items((run.decisions || []).map(d => `${d.node} · ${d.actor || '未记录操作者'} · ${d.note || d.action}`)),
    `## ${current?.kind === 'baseline' ? '已签收需求' : '需求草案'}${current ? ' · ' + current.id : ''}`,
    items((current?.content.requirements || []).map(r => `${r.id} ${r.title}。验收条件：${r.acceptance}。来源 ${r.source_id}`)),
    '## 交付可行性', report ? `${verdictLabels[report.verdict] || report.verdict}。核验范围为设计与模拟验收记录，实际产品效果须通过试做验证。` : '当前快照尚未形成可行性报告。',
  ];
  if (report) content.push(items(report.checks.map(c => `${c.passed ? '通过' : '需修订'} · ${c.label}（${c.evidence.join('、')}）`)),
    '## 待验证事项', items([...new Set([...(report.pending || []), ...(report.validation || [])])]));
  return content.join('\n\n') + '\n';
}

// Read-only projection of plan and execution evidence. Layout edits never mutate a run.
const roles = {backend:'核心逻辑', frontend:'界面与入口', qa:'测试工程', review:'质量审查', product:'产品设计', user:'用户验收', tech:'技术设计', challenger:'风险分析', markup:'页面结构',style:'视觉设计',logic:'交互逻辑'};
const stageOf = {T1:'coding', T2:'coding', T3:'coding', T4:'api_test', T5:'e2e_test', T6:'review', markup:'coding',style:'coding',logic:'coding'};
const zones = ['开发实现','验证与测试','审查与交付'];
export const fmt = n => n == null ? '—' : String(+n.toFixed(2));

export function schedule(input) {
  const map = new Map(input.map(t => [t.id, {...t, after:[], deps:[...new Set(t.deps || [])]}]));
  if (map.size!==input.length) throw Error('任务编号重复');
  for (const t of map.values()) for (const id of t.deps) {
    if (!map.has(id)) throw Error('找不到前置任务 '+id);
    map.get(id).after.push(t.id);
  }
  const ordered=[], pending=new Set(map.values());
  while (pending.size) {
    const ready=[...pending].filter(t=>t.deps.every(d=>!pending.has(map.get(d))));
    if (!ready.length) throw Error('依赖成环，请调整前置任务');
    for (const t of ready) {
      const before=t.deps.map(id=>map.get(id));
      t.level=Math.max(0,...before.map(p=>p.level+1));
      t.es=Math.max(0,...before.map(p=>p.ef));
      t.ef=t.es+(t.hours||0);
      pending.delete(t);
      ordered.push(t);
    }
  }
  const timed=ordered.some(t=>!t.gate) && ordered.every(t=>t.gate || t.hours>0);
  const duration=Math.max(0,...ordered.map(t=>t.ef));
  for (const t of [...ordered].reverse()) {
    t.lf=Math.min(duration,...t.after.map(id=>map.get(id).ls));
    t.ls=t.lf-(t.hours||0);
    t.slack=Math.max(0,t.ls-t.es);
    t.cp=timed && !t.gate && t.slack<1e-6;
  }
  const edges=ordered.flatMap(t=>t.deps.map(id=>{
    const a=map.get(id);
    return {a,b:t,cp:a.cp&&t.cp&&Math.abs(a.ef-t.es)<1e-6};
  }));
  // Pick one continuous critical path in case of ties. Highlight all zero-float edges.
  let last=ordered.find(t=>t.cp&&Math.abs(t.ef-duration)<1e-6);
  const path=[];
  while(last) {
    path.unshift(last.id);
    last=edges.find(e=>e.cp&&e.b===last)?.a;
  }
  return {map,ordered,edges,timed,duration,path,total:ordered.reduce((v,t)=>v+(t.hours||0),0)};
}

export function project(run, full, preview=false, draft=null) {
  const phase=Object.fromEntries((run.phases||[]).map(p=>[p.id,p]));
  const wb=run.flow==='whitebox', web=run.variant==='custom';
  const items=run.work_plan||[];
  const hasPlan=items.length>0;
  const status=p=>run.waiting?.node===p?.id && p ? 'waiting_human' :
    p && run.node===p.code && run.status==='ready' && p.status==='pending' ? 'ready' : p?.status || 'planned';
  let tasks;
  if (!hasPlan || preview) {
    const steps=wb ? run.phases : ['S0','S1','S2','S3','S4','S5','DEV'].map((id,i)=>({
      id,code:id,label:['需求录入','独立讨论','方案设计','多方评估','需求规格','需求签收','模拟交付'][i],
      status:run.stage===id?run.status:run.status==='completed'?'completed':'planned'
    }));
    const ids=new Map(steps.map(p=>[p.id,p.code||p.id]));
    tasks=steps.map((p,i)=>({id:p.code||p.id, title:p.label||p.title, node:wb?p.id:null,
      desc:p.summary||run.nodes?.[i]?.description||'等待节点执行',role:p.role_label||run.nodes?.[i]?.role_label||'流程节点',
      status:status(p),deps:Array.isArray(p.depends_on)?p.depends_on.map(id=>ids.get(id)||id):i?[steps[i-1].code||steps[i-1].id]:[],group:Math.floor(i/(steps.length===10? 4:3)),
      reqs:[],flow:true}));
  } else {
    tasks=items.map(t=>{
      const node=wb?(['rest','resource'].includes(run.variant)?({T1:'coding',T2:'coding',U1:'coding',B1:'coding',B2:'coding',T3:'api_test',T4:'coding',T5:'e2e_test',T6:'release'})[t.id]:stageOf[t.id]):null;
      const planned=draft?.find(d=>d.id===t.id);
      const evidence={T1:'reqboard/core.py · 数据模型与存储',T2:'reqboard/cli.py · 命令行与输出',T3:'tests/test_core.py · 单元回归',
        T4:'tests/test_api.py · 契约与边界',T5:'tests/test_e2e.py · CLI 完整流程',T6:'审查意见 · 缺陷核销 · 完整回归'};
      const desc=t.guidance?.[0]||t.path||t.description||(wb?evidence[t.id]:null);
      const role=roles[t.role]||roles[t.id]||t.role||'任务';
      return {id:t.id,title:t.title,node,role,desc:desc||role+' · '+(t.depends_on?.length?'完成前置任务后开始':'可独立开始'),
        hours:planned?.hours??(Number(t.estimate_hours)||null),reqs:t.requirement_ids||[],deps:planned?.deps||t.depends_on||[],
        status:node?status(phase[node]):t.status||'planned',group:['review','release'].includes(node)?2:['api_test','e2e_test'].includes(node)?1:0};
    });
    if(wb && full) {
      const refs=new Set(tasks.flatMap(t=>t.deps));
      let deps=tasks.filter(t=>!refs.has(t.id)).map(t=>t.id);
      const gate=(id,node,title,role,desc,group=2)=>{
        tasks.push({id,title,node,role,desc,group,deps,reqs:[],gate:true,status:status(phase[node])});
        deps=[id];
      };
      if (web) {
        gate('CHECK-DOM','api_test','结构与脚本语法检查','静态检查','检查元素编号与 JavaScript 语法',1);
        gate('CHECK-UX','e2e_test','交互与验收审阅','验收清单','生成主流程和边界验收步骤',1);
        gate('GATE-QA','review','多席源码复核','质量门禁','产品、技术、安全三席并行检查');
      }
      const packageTask=tasks.find(t=>t.node==='release');
      if(packageTask){
        tasks.push({id:'GATE-QA',node:'review',title:phase.review?.label||'质量审查',role:'质量门禁',
          desc:'复核交易或业务规则、实现与测试证据',group:2,deps:packageTask.deps,reqs:[],gate:true,status:status(phase.review)});
        packageTask.deps=['GATE-QA'];
      }else gate('CKPT-ZIP','release',web?'ZIP 文件完整性验证':'空目录解包与冷启动复验','交付检查点',web?'核对归档内容与 SHA-256 清单':'解压后运行完整测试并验证跨进程持久化');
      gate('DONE-RELEASE','release',run.delivery_status==='invalid'?'交付包失效':web&&run.delivery_status!=='verified'?'预览源码包':'正式源码包交付','交付终态',run.package?.filename||'校验通过后可下载源码包');
      if (run.package?.verified&&phase.release?.status==='completed') tasks.at(-1).status=run.delivery_status==='invalid'?'failed':web&&run.delivery_status!=='verified'?'waiting_human':'completed';
    }
  }
  const flow=!!tasks[0]?.flow;
  let groups=flow?['需求与编排','实现与验证','审查与发布']:zones;
  if(!flow&&run.variant==='resource'&&tasks.filter(t=>t.group===0).length>3){
    const client=tasks.find(t=>t.id==='T4'&&t.node==='coding');
    if(client){
      client.group=1;
      groups=['数据与接口','前端与验证','审查与交付'];
    }
  }
  return executionGraph({...schedule(tasks),flow,groups},run,draft);
}

export const W=310,H=136;
export function layout(graph,mode,folded,offsets) {
  const horizontal=mode==='horizontal';
  const groups=new Map();
  for(const t of graph.ordered) {
    const n=mode==='smart'?t.group:t.level;
    if(!groups.has(n))groups.set(n,[]);
    groups.get(n).push(t);
  }
  const bands=[...groups].sort(([a],[b])=>a-b).map(([idx,list],i)=>{
    if(mode==='smart' && list.some(t=>t.id==='T4')&&list.some(t=>t.id==='T3')){
      list.sort((a,b)=>a.level-b.level || Number(b.id==='T4')-Number(a.id==='T4'));
    }
    const collapsed=folded.has(i);
    const title=mode==='smart'?graph.groups[idx]:`第 ${idx+1} 层${list.length>1?' · 并行任务':''}`;
    return {i,list,collapsed,title,gate:list.some(t=>t.gate)||idx===2&&mode==='smart',
      width:collapsed||horizontal?W+36:list.length*(W+70)-70+36,
      height:collapsed?42:(horizontal?list.length*(H+65)-65:H)+57};
  });
  const maxW=Math.max(...bands.map(b=>b.width)),maxH=Math.max(...bands.map(b=>b.height));
  let cursor=0;
  for (const b of bands) {
    b.x=horizontal?cursor:(maxW-b.width)/2;
    b.y=horizontal?(maxH-b.height)/2:cursor;
    b.list.forEach((t,i)=>{
      const d=offsets.get(t.id)||[0,0];
      Object.assign(t,{band:b.i,x:b.x+18+(horizontal?0:i*(W+70))+d[0],y:b.y+43+(horizontal?i*(H+65):0)+d[1],hidden:b.collapsed});
    });
    cursor+=(horizontal?b.width:b.height)+66;
  }
  return bands;
}

// Interactive planning workspace.
const paths={
  new:'M12 20H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h8M17 3l4 4L11 17l-5 1 1-5zM15 5l4 4',
  folder:'M3 7V5a1 1 0 0 1 1-1h5l2 3h9a1 1 0 0 1 1 1v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z',
  back:'M20 12H4m6-6-6 6 6 6',
  gear:'M9 4l.7-2h4.6l.7 2 2 1 2.2-.4 2.3 4-1.5 1.7v3.4l1.5 1.7-2.3 4-2.2-.4-2 1-.7 2H9.7L9 20l-2-1-2.2.4-2.3-4L4 13.7v-3.4L2.5 8.6l2.3-4L7 5zM15.5 12a3.5 3.5 0 1 1-7 0 3.5 3.5 0 1 1 7 0',
  palette:'M12 3a9 9 0 0 0 0 18c4 0 0-5 4-5h1a4 4 0 0 0 4-4 9 9 0 0 0-9-9M7 11h.5M10 7.5h.5m4 .5h.5m2 3h.5',
  bell:'M5 16v-6a7 7 0 0 1 14 0v6l2 2H3l2-2M10 21h4',
  keyboard:'M2 5h20v14H2zM6 9h.1M10 9h.1m4 0h.1M18 9h.1M6 12h.1m4 0h.1m4 0h.1m4 0h.1M8 15h8',
  up:'M12 19V5m-6 6 6-6 6 6',
  pin:'M5 12l7-6 1-3 8 8-3 1-6 7zM8 16l-5 5',

  terminal:'M3 4h18v16H3zM7 8l4 4-4 4M13 16h4',
  panel:'M3 4h18v16H3zM9 4v16',
  people:'M2 20v-2a4 4 0 014-4h6a4 4 0 014 4v2M13 7a4 4 0 11-8 0 4 4 0 018 0M17 4a4 4 0 010 7M19 14q3 1 3 5',
  archive:'M3 4h18v4H3zM5 8v12h14V8M10 12h4',
  graph:'M6 18V6m0 6h7a5 5 0 0 0 5-5V6 M4 3h4v4H4zM16 3h4v4h-4zM4 17h4v4H4z',
  list:'M9 6h12M9 12h12M9 18h12M3 6h1M3 12h1M3 18h1',
  doc:'M5 3h10l4 4v14H5zM14 3v5h5M9 12h6M9 16h6',
  flow:'M3 3h6v6H3zM15 15h6v6h-6zM9 6h6v9M6 9v9h9',
  gantt:'M3 3v18h18M7 6h7M10 11h9M7 16h4',
  quality:'M9 4H5v17h14V4h-4M9 2h6v4H9zM8 13l3 3 5-6',
  check:'M4 5l8-3 8 3v7q-1 6-8 10-7-4-8-10zM8 12l3 3 5-6',
  eye:'M2 12h5l3-9 4 18 3-9h5',
  target:'M3 9V3h6M15 3h6v6M21 15v6h-6M9 21H3v-6M8 8h8v8H8z',
  zoom:'M15 15l6 6M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0',
  reset:'M3 11a9 9 0 1 1 2 7M3 4v7h7',
  play:'M6 3l14 9-14 9z',
  grid:'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
  test:'M9 3h6m-5 0v7l-6 10h16l-6-10V3M8 14h8',
  box:'M3 7l9-5 9 5v10l-9 5-9-5zM3 7l9 5 9-5M12 12v10',
  fit:'M4 10V4h6m4 0h6v6M4 14v6h6m4 0h6v-6M5 19L19 5',
  move:'M12 2v20M2 12h20M9 5l3-3 3 3M9 19l3 3 3-3M5 9l-3 3 3 3M19 9l3 3-3 3',
  arrow:'M3 9h16l-5-5M21 15H5l5 5',
  down:'M9 21V5L5 9M15 3v16l4-4',
  magic:'M4 20L16 8l-3-3L1 17zM10 8l3 3M19 1v6m-3-3h6M18 14v6m-3-3h6',
  chat:'M3 4h18v13H9l-6 4zM7 9h10M7 13h6',
  time:'M3 10a9 9 0 1 1 2 8M3 4v6h6M12 7v6l4 2',
  key:'M3 6h18M3 18h18M7 3v6M17 15v6',
};
export const icon = name=>`<svg class="studio-icon" viewBox="0 0 24 24" aria-hidden="true"><path d="${paths[name]}" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const statuses={paused:'已暂停',active:'进行中',success:'通过',completed:'已完成',done:'已完成',planned:'待执行',pending:'待执行',ready:'待推进',running:'执行中',failed:'失败',blocked:'阻塞',waiting_human:'待确认',cancelled:'已取消'};
const label=t=>t.badge||statuses[t.status]||t.status;
const tone=t=>['completed','done','success'].includes(t.status)?'ok':['failed','cancelled'].includes(t.status)?'bad':['running','ready','returned'].includes(t.status)?'now':['waiting_human','paused','blocked'].includes(t.status)?'wait':'idle';
const tabs=[['dag','graph','依赖网络'],['gantt','gantt','甘特图'],['design','key','排期推演'],['flow','flow','全流程'],['list','list','任务清单'],];
const config=new Map();
let watcher;
function settings(id){
  if(!config.has(id))config.set(id,{tab:'dag',mode:'smart',full:true,folded:new Set(),offsets:new Map(),focused:false});
  return config.get(id);
}
const resetView=s=>{s.view=null;s.offsets.clear();s.folded.clear();s.selected=null;s.focused=false;};
function button(key,title,symbol,on=false,attrs='') {
  return `<button type="button" data-studio="${key}" class="${on?'chosen':''}" ${attrs}>${symbol?icon(symbol):''}${title}</button>`;
}
export function renderChrome(run,state) {
  const wb=run?.flow==='whitebox';
  const actions=run?.allowed_actions||[];
  const key=['approve','retry','run_all'].find(a=>actions.includes(a));
  const primary=document.getElementById('studio-run');
  primary.hidden=!wb||!!state.replay;
  primary.disabled=state.busy||run?.status==='running';
  primary.dataset.command=key||'';
  primary.innerHTML=icon(run?.package?'box':'play')+(primary.disabled?'正在执行…':run?.package?'查看交付':({approve:'确认放行',retry:'重试节点',run_all:run?.review_policy==='strict'?'推进至确认点':'全自动执行'})[key]||'查看执行');
  const projectButton=document.getElementById('project-current');
  projectButton.innerHTML=`<strong>${esc(run?.title||'选择项目')}</strong><svg width="14" height="14" viewBox="0 0 16 16" aria-hidden="true"><path d="m4 6 4 4 4-4" fill="none" stroke="currentColor" stroke-width="1.5"/></svg>`;
  document.getElementById('project-count').textContent=run?.work_plan?.length||'';
  document.getElementById('run-count').textContent=state.runs.length;
}

function stageTrack(run){
  if(run.flow!=='whitebox')return '';
  const stages=['需求录入','多方讨论','锁定规格','任务编排','编码实现','测试与审查','打包交付'];
  const track=[[0],[1],[2],[3,4],[5],[6,7,8],[9]].map((indices,i)=>{
    const nodes=indices.map(n=>run.phases[n]).filter(Boolean);
    if(!nodes.length)return '';
    const active=nodes.find(p=>p.code===run.node);
    const status=nodes.every(p=>p.status==='completed')?'ok':active?(run.status==='failed'?'bad':run.status==='waiting_human'?'wait':'now'):'idle';
    return `<button class="${status}" data-phase="${esc((active||nodes[0]).id)}" title="${esc(nodes.map(p=>p.label).join(' / '))}" ${run.replay?'disabled':''}>
      <i>${status==='ok'?'✓':i+1}</i>${stages[i]}<small>${({ok:'已完成',bad:'失败',wait:'待确认',now:'当前',idle:'待执行'})[status]}</small></button>`;
  }).join('');
  return `<section class="nt-track"><h3>研发进度</h3><nav id="stage-track" aria-label="研发进度">${track}</nav></section>`;
}

function overview(run,g){
  const done=g.ordered.filter(t=>tone(t)==='ok').length,total=g.ordered.length;
  const pct=total?Math.round(done*100/total):0;
  const path=g.path.map(id=>`<button data-task="${g.ordered.indexOf(g.map.get(id))}">${esc(id)}</button>`).join('<span>→</span>');
  return `<div class="nt-summary">
    <header><h2>${g.flow?'流程概览':'编排概览'}</h2><button class="nt-hide" data-studio="hide" title="收起概览" aria-label="收起概览">×</button></header>
    <div class="nt-progress"><div style="--progress:${pct}%" class="nt-ring"><strong>${pct}%</strong></div>
      <div><strong>${done} <small>/ ${total} 节点已完成</small></strong><span>${g.edges.length} 条依赖关系</span></div></div>
    ${run.status==='failed'||run.status==='waiting_human'?`<button data-go="workflow" class="nt-warning ${run.status==='failed'?'bad':'wait'}">${run.status==='failed'?'执行失败':'等待确认'} · 查看详情 ↗</button>`:''}
    ${g.timed?`<div class="nt-metrics"><div>预计工期<strong>${fmt(g.duration)} <small>h</small></strong></div><div>总工作量<strong>${fmt(g.total)} <small>h</small></strong></div></div>
    <section class="nt-path"><h3><i></i>关键路径</h3><div>${path}</div>
      ${g.ordered.some(t=>t.gate)?'<p class="nt-edge-note"><i aria-hidden="true"></i>复验与交付</p>':''}</section>`:
    `<p>${g.flow?(run.work_plan?.length?'当前执行链':'生成任务计划后可查看依赖网络'):'计划未提供完整工时，按依赖层级展示'}</p>`}
    ${stageTrack(run)}
    ${run.flow==='whitebox'&&run.spec&&!run.replay?'<button data-fork class="nt-fork">继续对话 ↗</button>':''}
  </div>`;
}

const signals=[
  ['live','执行中',t=>t.status==='running'],
  ['waiting','等上游',t=>t.status==='waiting'],
  ['blocked','受阻',t=>['failed','cancelled','blocked'].includes(t.status)],
  ['retry','重试阶段',t=>t.retryAnchor],
  ['done','完成',t=>tone(t)==='ok']
];
function executionBar(g,run,draft){
  if(run.flow!=='whitebox')return '';
  if(draft&&!g.flow)return '<div class="nt-pulse">排期推演中，已隐藏实际执行状态。</div>';
  return `<nav class="nt-pulse" aria-label="按执行状态定位任务">
    <span>${icon('eye')}${run.replay?'回放快照':'执行追踪'}</span>
    ${signals.map(([id,title,test])=>{
      const count=g.ordered.filter(test).length;
      return `<button data-signal="${id}" ${count?'':'disabled'} title="依次定位${title}的任务"><i></i>${title}<b>${count}</b></button>`;
    }).join('')}
  </nav>`;
}
export function studioPage(run) {
  const s=settings(run.id+(run.replay?':'+run.version:''));
  const revision=JSON.stringify(run.work_plan);
  if (s.revision!==revision) {s.draft=null;s.revision=revision;}
  const g=project(run,s.full,s.tab==='flow',s.draft);
  const graph=['dag','flow'].includes(s.tab);
  const segment=tabs.map(([key,sym,title])=>button(key,title,sym,s.tab===key)).join('');
  const tools=graph?`<div class="nt-layout">
    ${!g.flow&&run.flow==='whitebox'?button('full','显示交付','flow',s.full,'title="显示或隐藏验收与交付检查点"'):''}
    <div class="nt-segment">${[['smart','智能','magic'],['vertical','纵向','down'],['horizontal','横向','arrow']].map(([k,l,i])=>button(k,l,i,s.mode===k)).join('')}</div>
    ${button('reset','重排','reset')}${button('focus','聚焦路径','target',s.focused)}
    </div>`:'';
  return `<section class="network-studio ${s.hide?'nt-wide':''}">
    <div class="nt-bar">
      <div class="nt-heading"><h1>任务网络</h1><span>${esc(run.title)}</span></div>
      <div class="nt-segment">${segment}</div>
      <div class="nt-stats">${s.draft&&!g.flow?button('clear','推演中 · 还原'):''}
        ${button('overview','概览','list',!s.hide,'title="切换编排概览"')}</div>
    </div>
    <div class="nt-workspace"><div class="nt-board">${graph?executionBar(g,run,s.draft):''}
    ${s.tab==='design'?designer(g,s):graph?`<div class="nt-surface"><div class="nt-canvas" tabindex="0" aria-label="任务依赖图，拖动画布平移，滚轮缩放"><div class="nt-plane"></div></div>
      <div class="nt-dock">${tools}<div class="nt-zoom">${button('minus','−',null,false,'aria-label="缩小"')}<output></output>${button('plus','+',null,false,'aria-label="放大"')}${button('fit','','fit',false,'title="适应画布" aria-label="适应画布"')}</div></div>
      <svg class="nt-mini" aria-label="导航缩略图"></svg></div>`:
      `<div class="nt-table-wrap">${table(g,s.tab==='gantt')}</div>`}
    </div><aside class="nt-inspector"><div class="nt-home">${overview(run,g)}</div>
    <div class="nt-drawer" hidden></div></aside></div></section>`;
}

export function selectTask(run,id) {
  const s=settings(run.id+(run.replay?':'+run.version:''));
  s.tab='dag';s.full=true;s.signature=JSON.stringify([!run.work_plan?.length,...project(run,true).map.keys()]);
  s.folded.clear();s.view=null;s.selected=id;s.focused=true;
}
function designer(g,s){
  if(g.flow)return '<div class="nt-editor">生成任务计划后即可调整工时与依赖，预览关键路径。</div>';
  const tasks=g.ordered.filter(t=>!t.gate);
  return `<div class="nt-editor"><h2>排期推演</h2><p>调整前置任务和预计工时，比较工期与关键路径。推演仅在本页生效，不会修改执行计划或运行记录。</p>
  <div class="nt-edit-scroll"><table class="nt-table"><thead><tr><th>任务</th><th>预计工时（h）</th><th>前置任务 · 可多选</th></tr></thead><tbody>
  ${tasks.map((t,i)=>`<tr data-edit-task="${i}"><td>${esc(t.id)}　${esc(t.title)}</td>
   <td><input type="number" min="0.01" max="9999" step="any" aria-label="${esc(t.id)} 工时" value="${t.hours??''}"></td>
   <td>${tasks.map((a,j)=>i===j?'':`<label><input type="checkbox" value="${j}" ${t.deps.includes(a.id)?'checked':''}>${esc(a.id)}</label>`).join('')}</td></tr>`).join('')}
   </tbody></table></div><p class="nt-validation" role="alert"></p>
   ${button('simulate','预览新排期','graph')}${s.draft?button('clear','还原计划'):''}</div>`;
}
function readDraft(root,g){
  const tasks=g.ordered.filter(t=>!t.gate);
  return [...root.querySelectorAll('[data-edit-task]')].map((row,i)=>{
    const hours=row.querySelector('input[type=number]').valueAsNumber;
    if(!(hours>=.01&&hours<=9999))throw Error(tasks[i].id+' 的工时应为 0.01 至 9999 小时');
    return {id:tasks[i].id,hours,deps:[...row.querySelectorAll('input:checked')].map(input=>tasks[+input.value].id)};
  });
}

function table(g,gantt) {
  const max=g.timed?g.duration:Math.max(...g.ordered.map(t=>t.level))+1;
  return `<table class="nt-table"><thead><tr><th>任务编号</th><th>任务名称</th><th>执行状态</th>
    ${gantt?`<th class="nt-scale">${Array.from({length:5},(_,i)=>`<span>${fmt(max*i/4)}${g.timed?' h':' 层'}</span>`).join('')}</th>`:
    '<th>角色</th><th>前置依赖</th><th>工时</th><th>总时差</th><th>关联需求</th>'}</tr></thead><tbody>
    ${g.ordered.map((t,i)=>`<tr><td><button data-task="${i}">${esc(t.id)}</button></td><td><button data-task="${i}">${esc(t.title)}</button></td><td><span class="nt-state ${tone(t)}">${esc(label(t))}</span></td>
    ${gantt?`<td class="nt-rail"><button data-task="${i}" class="${t.cp?'critical':''}" style="left:${Math.min(99,(g.timed?t.es:t.level)*100/max)}%;width:${(g.timed?t.hours||0:1)*100/max}%" title="${esc(t.title)}">${t.hours?fmt(t.hours)+'h':''}</button></td>`:
    `<td>${esc(t.role)}</td><td>${esc(t.deps.join('、')||'—')}</td><td>${fmt(t.hours)}</td><td>${g.timed&&!t.gate?fmt(t.slack):'—'}</td><td>${esc(t.reqs.join('、')||'—')}</td>`}</tr>`).join('')}</tbody></table>`;
}

function details(t,g,run) {
  const phase=run.nodes?.find(p=>p.id===t.node);
  const files=(run.artifacts||[]).filter(a=>a.node===t.node);
  const agents=t.proof?.history||(run.agent_runs||[]).filter(a=>a.node===t.node);
  const task=run.work_plan?.find(item=>item.id===t.id);
  const guidance=task?.guidance;
  const matched=(run.experience?.items||[]).filter(item=>task?.patterns?.includes(item.key));
  const links=ids=>ids.map(id=>`<button data-task="${g.ordered.indexOf(g.map.get(id))}">${esc(id)}</button>`).join('')||'无';
  return `<header><b>${esc(t.id)}</b><button data-studio="close" aria-label="关闭详情">×</button></header>
    <h2>${esc(t.title)}</h2><span class="nt-state ${tone(t)}">${esc(label(t))}</span>　${esc(t.role)}
    ${t.proof?`<div class="nt-proof"><strong>${esc(t.proof.stage||'任务')} · ${t.proof.shared?'共同装配 · ':''}${t.proof.attempts?'第 '+t.proof.attempts+' 次执行':'执行依据'}</strong>
      <p>${esc(t.reason||'暂无独立执行结果')}</p>
      ${t.roots?`<div>定位源头 ${links(t.roots)}</div>`:''}
      ${t.proof.calls.length?`<p>模型调用中　${esc(t.proof.calls.map(a=>a.id).join('、'))}</p>`:''}
      ${t.proof.reused.length?`<p>已复用　${esc(t.proof.reused.map(a=>a.id).join('、'))}</p>`:''}
      ${t.proof.fixes.map(a=>`<details><summary>返修 · ${esc(a.id)} · ${esc(label(a))}</summary><p>${esc(a.summary)}</p></details>`).join('')}
      ${!run.replay&&phase?`<button data-team-phase="${esc(t.proof.fixes.at(-1)?.node||t.node)}" data-show-activity>查看团队动态 ↗</button>`:''}</div>`:''}
    <p>${esc(t.desc)}</p>
    ${task?.component_action?`<h3>本版改动</h3><p>${esc(task.component_action)}</p>`:''}
    ${!run.replay&&!g.flow&&!t.gate?`<button class="nt-link" data-tool-view="agents" data-agent-task="${esc(t.id)}">${icon('terminal')} 交给外部 Agent</button>`:''}
    ${g.timed&&!t.gate?`<div class="nt-times"><span>工时 <b>${fmt(t.hours)}h</b></span><span>总时差 <b>${fmt(t.slack)}h</b></span><span>最早起止 <b>${fmt(t.es)}–${fmt(t.ef)}</b></span><span>最晚起止 <b>${fmt(t.ls)}–${fmt(t.lf)}</b></span></div>`:''}
    <h3>前置任务</h3>${links(t.deps)}<h3>后续任务</h3>${links(t.after)}
    ${t.reqs.length?'<h3>关联需求</h3>'+t.reqs.map(id=>`<p>${esc(id)}　${esc(run.spec?.requirements?.find(r=>r.id===id)?.title)}</p>`).join(''):''}
    ${matched.length?'<h3>本任务的经验参考</h3>'+matched.map(item=>{
      const stage=/验收|测试|复核/.test(t.role)?'review':'coding';
      return `<details><summary>${esc(item.title)}</summary><p>${esc(item.lessons.find(row=>row.stage===stage)?.advice||item.reason)}</p></details>`;
    }).join(''):''}
    ${run.flow==='whitebox'&&!t.gate&&!g.flow?`<h3>编排依据</h3>
      ${(guidance||[]).map((text,i)=>`<details><summary>${esc(seatNames[planRoles[i]]||'任务指导')}</summary><p>${esc(text)}</p></details>`).join('')}
      <button data-team-phase="planning">查看编排协作 ↗</button>`:''}
    ${phase?`<h3>执行节点 · ${esc(phase.code)}</h3><p>${esc(phase.summary||phase.description||phase.title)}</p>
      <p>${agents.length} 次关联操作 · 节点共 ${files.length} 份产物</p>
      ${agents.map(a=>`<details><summary>${esc(a.label)} · ${esc(label(a))}</summary><p>${esc(a.summary)}</p></details>`).join('')}
      ${!run.replay?`<button class="nt-link" data-wb-open-node="${esc(t.node)}" data-wb-tab="artifacts">查看节点产物 ↗</button>`:''}`:''}
    ${t.id==='DONE-RELEASE'&&run.package?.verified&&run.delivery_status!=='invalid'?`<a class="nt-link" href="/api/runs/${encodeURIComponent(run.id)}/package" download>下载 ZIP</a>`:''}`;
}


const center=(t)=>({x:t.x+t.w/2,y:t.y+t.h/2});
function route(a,b,slot) {
  const p=center(a),q=center(b);
  const dx=q.x-p.x,dy=q.y-p.y;
  const across=Math.abs(dx)>=(a.w+b.w)/2 && (Math.abs(dy)<(a.h+b.h)/2 || a.horizontal);
  const sign=Math.sign(across?dx:dy)||1;
  const start=across?[p.x+sign*a.w/2,p.y]:[p.x,p.y+sign*a.h/2];
  const end=across?[q.x-sign*b.w/2,q.y]:[q.x,q.y-sign*b.h/2];
  const x=(start[0]+end[0])/2,y=(start[1]+end[1])/2;
  let points, labelX=x,labelY=y;
  if(across && Math.abs(dy)<1 && Math.abs(dx)>W+140) {
    labelY=a.y+a.h+30;
    points=[[p.x,a.y+a.h],[p.x,labelY],[q.x,labelY],[q.x,b.y+b.h]];
  } else if (!across && Math.abs(dy)>H+210 && Math.abs(dx)<W) {
    const lane=Math.max(a.x+a.w,b.x+b.w)+40;
    points=[[a.x+a.w,p.y],[lane,p.y],[lane,q.y],[b.x+b.w,q.y]];
    labelX=lane;
  } else if (across) {
    const mid=x+slot;
    points=[start,[mid,start[1]],[mid,end[1]],end];
  } else {
    const mid=y+slot-12*sign;
    points=[start,[start[0],mid],[end[0],mid],end];
    labelY=mid;
  }
  let d='M'+points[0].join(' ');
  for(let i=1;i<points.length-1;i++) {
    const here=points[i];
    const trim=other=>here.map((v,j)=>v+Math.sign(other[j]-v)*Math.min(12,Math.abs(other[j]-v)/2)).join(' ');
    d+=` L${trim(points[i-1])} Q${here.join(' ')} ${trim(points[i+1])}`;
  }
  return {d:d+' L'+points.at(-1).join(' '),labelX,labelY};
}

function neighborhood(g,s) {
  if(!s.focused)return new Set(g.map.keys());
  if(!g.map.has(s.selected))return new Set(g.timed?g.ordered.filter(t=>t.cp).map(t=>t.id):g.map.keys());
  const found=new Set();
  for(const direction of ['deps','after']){
    const todo=[s.selected],visited=new Set();
    while(todo.length) {
      const id=todo.pop();
      if(visited.has(id))continue;
      visited.add(id);found.add(id);todo.push(...g.map.get(id)[direction]);
    }
  }
  return found;
}

function card(t,i,s) {
  const sym=t.gate?'box':t.node==='review'?'check':t.group===1?'test':t.role==='核心逻辑'?'box':'grid';
  const signal=t.status==='running'?'live':t.status==='blocked'?'blocked':t.status==='failed'?'failed':'';
  return `<button type="button" data-task="${i}" data-execution="${signal}" class="nt-card group-${t.group} ${tone(t)} ${t.cp?'critical':''} ${t.gate?'milestone':''} ${s.selected===t.id?'selected':''}" style="left:${t.x}px;top:${t.y}px" title="${esc(t.title)} · ${esc(t.reason||'点击查看详情')}">
    <span class="nt-card-head"><span class="nt-grip">⠿</span><span class="nt-symbol">${icon(sym)}</span>
      <span class="nt-id"><b>${esc(t.id)}</b>${esc(t.role)}</span><span class="nt-state ${tone(t)}">${esc(label(t))}</span></span>
    <span class="nt-card-info"><strong>${esc(t.title.replace('实现 Requirement 实体与 RequirementBoard 核心','实现需求实体与看板核心'))}</strong><span>${esc((signal||t.status==='waiting')&&t.reason||t.desc)}</span></span>
    <span class="nt-figures"><b>${t.hours?fmt(t.hours)+' h':t.gate?'检查点':t.id}</b>
      ${t.hours&&t.slack>0?`<span>可缓冲 ${fmt(t.slack)} h</span>`:''}
      <span>${t.retry?'↻ '+(t.proof.fixes.length?t.proof.fixes.length+' 次返修':t.proof.stage+' 第 '+t.proof.attempts+' 次')+' · ':''}${t.cp?'关键任务':t.deps.length? t.deps.length+' 项前置':'起始任务'}</span></span></button>`;
}

export function mountStudio(host,run,refresh) {
  watcher?.disconnect();
  const root=host.querySelector('.network-studio');
  if(!root)return;
  const s=settings(run.id+(run.replay?':'+run.version:'')), g=project(run,s.full,s.tab==='flow',s.draft);
  const canvas=root.querySelector('.nt-canvas'), drawer=root.querySelector('.nt-drawer');
  const plane=root.querySelector('.nt-plane'),mini=root.querySelector('.nt-mini');
  const overlay=()=>getComputedStyle(drawer.parentElement).position==='absolute';
  const syncOverview=()=>{
    const shown=overlay()?root.classList.contains('nt-open'):!s.hide;
    const button=root.querySelector('[data-studio=overview]');
    button.classList.toggle('chosen',shown);
    button.setAttribute('aria-expanded',String(shown));
  };
  const signature=JSON.stringify([g.flow,...g.map.keys()]);
  if(signature!==s.signature){resetView(s);s.signature=signature;}
  if(s.selected&&!g.map.has(s.selected))s.selected=null;
  let bands,boxes,drag,blockClick=false;
  const drawDrawer=()=>{
    const t=g.map.get(s.selected);
    drawer.hidden=!t;
    root.querySelector('.nt-home').hidden=!!t;
    root.classList.toggle('nt-detail',!!t);
    if(t)root.classList.remove('nt-open');
    syncOverview();
    drawer.innerHTML=t?details(t,g,run):'';
    drawer.parentElement.scrollTop=0;
  };
  const drawEdges=()=>{
    const connected=neighborhood(g,s);
    const palette={cp:'var(--focus-line)',ok:'var(--quiet)',next:'var(--gate-ink)',idle:'var(--separator)',live:'var(--shell-accent)',blocked:'var(--error-ink)'};
    const defs=Object.entries(palette).map(([id,color])=>`<marker id="line-${id}" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto"><path d="M0 0L8 4L0 8Z" fill="${color}"/></marker>`).join('');
    const lines=[],labels=[],used=[];
    for(const edge of [...g.edges].sort((u,v)=>Number(u.cp)-Number(v.cp))) {
      const {a,b,cp}=edge;
      const from=boxes.get(a.id),to=boxes.get(b.id);
      if(from===to)continue;
      const on=connected.has(a.id)&&connected.has(b.id);
      const type=b.status==='blocked'&&['failed','blocked','cancelled'].includes(a.status)?'blocked':
        b.status==='running'&&(tone(a)==='ok'||a.status==='returned')?'live':cp?'cp':b.gate?'next':tone(a)==='ok'?'ok':'idle';
      const color=palette[type];
      const slot=a.band===b.band?0:Math.max(-2,Math.min(2,b.deps.indexOf(a.id)-(b.deps.length-1)/2))*13;
      const {d,labelX:x,labelY:y}=route(from,to,slot);
      lines.push(`<path class="edge-${type}" d="${d}" stroke="${color}" stroke-width="${cp?2.8:1.65}" stroke-dasharray="${['next','live','blocked'].includes(type)?'7 4':type==='idle'?'3 5':'none'}" fill="none" opacity="${on?1:0.13}" marker-end="url(#line-${type})"/>`);
      const text=type==='blocked'?'':b.gate?(b.id==='DONE-RELEASE'?'交付':b.id==='GATE-QA'?'审查':'复验'):'';
      if(text&&on&&!used.some(([u,v])=>Math.abs(u-x)<65&&Math.abs(v-y)<24)) {
        used.push([x,y]);
        labels.push(`<g transform="translate(${x} ${y})"><rect x="-28" y="-10" width="56" height="20" rx="10" fill="white" stroke="${color}" stroke-opacity=".5"/><text text-anchor="middle" y="4" font-size="10.5" fill="${color}">${text}</text></g>`);
      }
    }
    plane.querySelector('svg.nt-lines').innerHTML='<defs>'+defs+'</defs>'+lines.join('')+labels.join('');
    for(const el of plane.querySelectorAll('.nt-card')) {
      const t=g.ordered[+el.dataset.task];
      el.classList.toggle('nt-faded',!connected.has(t.id));
      el.classList.toggle('selected',s.selected===t.id);
    }
  };
  function markNeighbors(index){
    const t=g.ordered[index];
    const near=t?new Set([...t.deps,...t.after]):null;
    for(const el of plane.querySelectorAll('.nt-card')) {
      el.classList.toggle('nt-neighbor',!!near?.has(g.ordered[+el.dataset.task].id));
    }
  }
  function scene(){
    bands=layout(g,s.mode,s.folded,s.offsets);
    boxes=new Map();
    for(const t of g.ordered) {
      const band=bands[t.band];
      if(t.hidden) {
        Object.assign(band,{w:band.width,h:band.height,horizontal:s.mode==='horizontal'});
        boxes.set(t.id,band);
      } else boxes.set(t.id,Object.assign(t,{w:W,h:H,horizontal:s.mode==='horizontal'}));
    }
    plane.innerHTML=bands.map(b=>`<section class="nt-band ${b.collapsed?'collapsed':''} group-${b.i} ${b.gate?'gate':''}" style="left:${b.x}px;top:${b.y}px;width:${b.width}px;height:${b.height}px">
      <header><i>${String(b.i+1).padStart(2,'0')}</i><strong>${esc(b.title)}</strong><span>${b.list.filter(t=>tone(t)==='ok').length}/${b.list.length}</span>
      <button data-fold-band="${b.i}" title="${b.collapsed?'展开':'折叠'}阶段" aria-label="${b.collapsed?'展开':'折叠'}${esc(b.title)}" aria-expanded="${!b.collapsed}">${b.collapsed?'› 展开':'⌃'}</button></header></section>`).join('')+
      '<svg class="nt-lines" aria-hidden="true"></svg>'+g.ordered.map((t,i)=>t.hidden?'':card(t,i,s)).join('');
    drawEdges();
    if (!s.view)fit(true);else transform();
  }
  function bounds(focus=false){
    const selected=neighborhood(g,s);
    const all=[...boxes].filter(([id])=>!focus||selected.has(id)).map(([,t])=>t);
    if(!focus)all.push(...bands.map(b=>({...b,w:b.width,h:b.height})));
    const x=Math.min(...all.map(t=>t.x)), y=Math.min(...all.map(t=>t.y));
    return {x,y,w:Math.max(...all.map(t=>t.x+t.w))-x,h:Math.max(...all.map(t=>t.y+t.h))-y};
  }
  function transform(){
    const {x,y,k}=s.view;
    plane.style.transform=`translate(${x}px,${y}px) scale(${k})`;
    canvas.style.backgroundPosition=`${x}px ${y}px`;
    root.querySelector('output').textContent=Math.round(k*100)+'%';
    const b=bounds();
    mini.setAttribute('viewBox',`${b.x-50} ${b.y-50} ${b.w+100} ${b.h+100}`);
    mini.innerHTML=[...new Set(boxes.values())].map(t=>`<rect x="${t.x}" y="${t.y}" width="${t.w}" height="${t.h}" fill="${({ok:'var(--pass-dot)',now:'var(--focus-line)',bad:'var(--error-ink)',wait:'var(--hold-dot)'})[tone(t)]||'var(--separator)'}" rx="10"/>`).join('')+
      `<rect x="${-x/k}" y="${-y/k}" width="${canvas.clientWidth/k}" height="${canvas.clientHeight/k}" fill="var(--black)" fill-opacity=".04" stroke="var(--black)" stroke-width="10"/>`;
  }
  function fit(initial=false){
    if(!canvas||!boxes)return;
    const b=bounds(s.focused);
    const width=canvas.clientWidth,height=canvas.clientHeight;
    const reserve=width<650?92:70;
    const k=Math.max(.12,Math.min(1.2,(width-42)/b.w,(height-reserve-22)/b.h));
    s.view={k,x:(width-b.w*k)/2-b.x*k,y:(height-reserve+22-b.h*k)/2-b.y*k};
    if(initial && window.innerWidth<1024 && width<=580 && k<.78){
      const primary=g.map.get(s.selected)||g.ordered.find(t=>['ready','running','failed'].includes(t.status))||g.ordered[0];
      const pos=boxes.get(primary.id);
      const scale=Math.min(1,(width-34)/pos.w);
      s.view={k:scale,x:width/2-(pos.x+pos.w/2)*scale,y:70-pos.y*scale};
    }
    transform();
  }
  function zoom(ratio,px=canvas.clientWidth/2,py=canvas.clientHeight/2){
    const v=s.view,k=Math.max(.12,Math.min(2.5,v.k*ratio));
    s.view={x:px-(px-v.x)*k/v.k,y:py-(py-v.y)*k/v.k,k};
    transform();
  }
  drawDrawer();
  root.onclick=e=>{
    if(blockClick){blockClick=false;return;}
    const b=e.target.closest('button');
    if(!b){
      if(canvas && e.target.closest('.nt-canvas')){root.classList.remove('nt-open');syncOverview();}
      if(canvas && e.target.closest('.nt-canvas') && s.selected){s.selected=null;drawDrawer();drawEdges();}
      return;
    }
    const key=b.dataset.studio;
    if(b.hasAttribute('data-task')||b.dataset.signal){
      const filter=signals.find(([key])=>key===b.dataset.signal);
      const matches=filter?g.ordered.filter(filter[2]):[];
      const id=filter?matches[(matches.findIndex(t=>t.id===s.selected)+1)%matches.length]?.id:g.ordered[Number(b.dataset.task)].id;
      if(!id)return;
      if(canvas&&s.folded.delete(g.map.get(id).band)){s.view=null;scene();}
      const locate=filter||b.closest('.nt-drawer');
      s.selected=!locate&&s.selected===id?null:id;
      drawDrawer();
      if(canvas){
        drawEdges();
        if(locate){
          const pos=boxes.get(id),k=Math.max(.88,s.view.k);
          const width=canvas.clientWidth-(overlay()?drawer.parentElement.offsetWidth:0);
          s.view={k,x:Math.max(170,width/2)-(pos.x+pos.w/2)*k,y:(canvas.clientHeight-65)/2-(pos.y+pos.h/2)*k};
          transform();
        }else if(s.focused)fit();
      }
      return;
    }
    if(b.hasAttribute('data-fold-band')){
      const i=+b.dataset.foldBand;
      if(s.folded.has(i))s.folded.delete(i);else s.folded.add(i);
      s.view=null;scene();return;
    }
    if(!key)return;
    if(key==='close'){s.selected=null;drawDrawer();if(canvas){drawEdges();if(s.focused)fit();}return;}
    if(key==='overview'||key==='hide'){
      if(overlay()) {
        const open=key==='overview'&&(s.selected||!root.classList.contains('nt-open'));
        s.selected=null;drawDrawer();if(canvas)drawEdges();
        root.classList.toggle('nt-open',!!open);
        syncOverview();
        return;
      }
      if(!s.selected) s.hide=!s.hide;
      else {s.selected=null;s.hide=false;drawDrawer();if(canvas)drawEdges();}
      root.classList.toggle('nt-wide',s.hide);
      root.classList.remove('nt-open');
      syncOverview();
      return;
    }
    if(key==='clear'){s.draft=null;resetView(s);refresh();return;}
    if(key==='simulate'){
      try{
        const draft=readDraft(root,g);
        project(run,true,false,draft);
        s.draft=draft;
        s.tab='dag';
        s.mode='vertical';
        resetView(s);
        refresh();
      }catch(err){root.querySelector('.nt-validation').textContent=err.message;}
      return;
    }
    if(['dag','flow','list','gantt','design'].includes(key)){s.tab=key;s.selected=null;s.focused=false;refresh();return;}
    if(key==='minus'||key==='plus'){zoom(key==='plus'?1.2:1/1.2);return;}
    if(key==='fit'){fit();return;}
    if(key==='focus'){s.focused=!s.focused;b.classList.toggle('chosen',s.focused);drawEdges();fit();return;}
    if(key==='full'){s.full=!s.full;resetView(s);refresh();return;}
    if(['smart','vertical','horizontal'].includes(key))s.mode=key;
    resetView(s);refresh();
  };
  root.onkeydown=e=>{
    if(e.key==='Escape'){root.classList.remove('nt-open');syncOverview();}
    if(e.key==='Escape'&&s.selected){s.selected=null;drawDrawer();if(canvas)drawEdges();}
  };
  if(canvas)scene();
  const observed=canvas||root;
  let size=observed.clientWidth+':'+observed.clientHeight;
  watcher=new ResizeObserver(()=>{
    if(!root.isConnected)return;
    const fresh=observed.clientWidth+':'+observed.clientHeight;
    if(size===fresh)return;
    size=fresh;
    if(!overlay())root.classList.remove('nt-open');
    syncOverview();
    if(canvas)fit(true);
  });
  watcher.observe(observed);
  if(!canvas)return;
  canvas.onwheel=e=>{
    e.preventDefault();
    const r=canvas.getBoundingClientRect();
    zoom(Math.exp(-Math.max(-160,Math.min(160,e.deltaY))*.0017),e.clientX-r.left,e.clientY-r.top);
  };
  canvas.onpointerover=e=>{
    if(drag)return;
    const item=e.target.closest('.nt-card');
    markNeighbors(item?.dataset.task);
  };
  canvas.onpointerdown=e=>{
    if(e.button!==0||e.target.closest('[data-fold-band]'))return;
    const el=e.target.closest('.nt-card');
    const task=el&&g.ordered[+el.dataset.task];
    drag={el,task,start:[e.clientX,e.clientY],offset:task?s.offsets.get(task.id)||[0,0]:[s.view.x,s.view.y],pointer:e.pointerId};
    blockClick=false;
  };
  canvas.onpointermove=e=>{
    if(!drag||drag.pointer!==e.pointerId)return;
    const {task,el,offset,start}=drag;
    const dx=e.clientX-start[0],dy=e.clientY-start[1];
    if(!blockClick&&Math.hypot(dx,dy)<4)return;
    if(!blockClick){canvas.setPointerCapture(e.pointerId);blockClick=true;}
    if(task) {
      s.offsets.set(task.id,[offset[0]+dx/s.view.k,offset[1]+dy/s.view.k]);
      layout(g,s.mode,s.folded,s.offsets);
      el.style.left=task.x+'px';el.style.top=task.y+'px';
      drawEdges();
    } else {s.view.x=offset[0]+dx;s.view.y=offset[1]+dy;}
    transform();
  };
  canvas.onpointerup=canvas.onpointercancel=canvas.onlostpointercapture=()=>{drag=null;setTimeout(()=>{blockClick=false;},0);};
  canvas.onpointerleave=()=>{if(!blockClick)drag=null;markNeighbors(null);};
  mini.onclick=e=>{
    const point=new DOMPoint(e.clientX,e.clientY).matrixTransform(mini.getScreenCTM().inverse());
    s.view.x=canvas.clientWidth/2-point.x*s.view.k;s.view.y=canvas.clientHeight/2-point.y*s.view.k;transform();
  };
  canvas.ondblclick=e=>{if(!e.target.closest('button'))fit();};
  canvas.onkeydown=e=>{
    if(e.key==='Escape'){s.selected=null;drawDrawer();drawEdges();}
    if(['+','=','-','0'].includes(e.key)){e.preventDefault();e.key==='0'?fit():zoom(e.key==='-'?1/1.2:1.2);}
  };
}


// The collaboration desk follows recorded operations, including retries and older snapshots.
const phaseTitles={intake:'需求录入',meeting:'方案讨论',spec:'冻结规格',planning:'任务编排',
  design_review:'设计评审',coding:'编码实现',api_test:'接口测试',e2e_test:'集成验收',review:'质量审查',release:'交付复验'};
const seatNames={pm:'任务拆解',scheduler:'依赖排期',estimator:'工时估算',risk_manager:'风险评估',
  test_lead:'测试规划',reviewer:'设计审查'};
const seatIcons={pm:'list',scheduler:'graph',estimator:'time',test_lead:'test',risk_manager:'eye',reviewer:'check'};
const planRoles=['pm','scheduler','estimator'];
const planObjectives=['将需求逐条映射到可交付的任务。','核对前置条件与任务间的依赖。','评估各项任务的工时和风险。'];
function actorName(a){return seatNames[a.role]||a.label||a.role;}
function failedReply(a){
  const reason=a.output?._reason;
  const message=String(a.output?.error||a.summary||'').replace(/^ProviderError:\s*/,'');
  if(reason==='context_limit')return '输入超过模型的上下文上限';
  if(reason==='output_limit'||message.includes('模型输出达到长度上限'))return '模型回复达到长度上限，内容被截断';
  if(message.includes('无法连接模型服务或请求超时'))return '模型服务连接失败或请求超时';
  return message||'角色未返回有效结果';
}
// Each WB07 attempt starts with a DOM check. Earlier file owners may not be
// dispatched again, so their last candidate must stay in the history drawer.
function staticAttempt(records,{events,version},phase){
  const start=events?.findIndex(e=>e.type==='node.started'&&e.details?.node_id===phase.id&&
    e.details.attempt===phase.attempt);
  if(start>=0&&phase.attempt&&!(events.at(-1).seq<version)){
    const ids=new Set(events.slice(start+1).filter(e=>e.type==='agent.started').map(e=>e.details?.agent_id));
    return records.filter(r=>ids.has(r.id));
  }
  return records.slice(Math.max(0,records.map(r=>r.role).lastIndexOf('dom')));
}
function staticResult(a,passed){
  if(a.status!=='completed')return null;
  if(['markup','style','logic'].includes(a.role))return {tone:'idle',label:'已提交'};
  if(!['dom','syntax'].includes(a.role)||!a.output)return null;
  if(a.output?.issue){
    if(passed)return {tone:'ok',label:'复检通过',hint:'返修后已通过静态检查。展开可查看初检记录。'};
    return {tone:'wait',label:'发现问题',hint:'初检 · '+a.output.issue};
  }
  return {tone:'ok',label:'初检通过'};
}
// Draw only the local layout sketch. Evidence comes from the browser receipt below.
function layoutSketch(layout,finance,winter){
  if(winter)return `<svg viewBox="0 0 328 180" class="ui-sketch" aria-hidden="true">
    <rect width="328" height="180" fill="#f7f5ee"/><rect x="9" y="9" width="310" height="49" rx="7" fill="#123f37"/>
    <path d="M21 28h68m-68 11h103" stroke="#ffefd1" stroke-width="5"/>
    <path d="M219 51l16 -25 16 25m-7 0 21 -34 21 34m-9 0 15 -21 15 21" fill="#c7ded4"/>
    <rect x="9" y="66" width="203" height="106" rx="6" fill="white"/><rect x="220" y="66" width="99" height="106" rx="6" fill="white"/>
    <path d="M231 82h60m-60 12h37m-37 38h78m-78 11h49" stroke="#d7dfd9" stroke-width="5"/>
    <rect x="230" y="105" width="78" height="15" rx="4" fill="var(--ui-tone)"/>
    ${Array.from({length:35},(_,i)=>`<rect x="${15+i%7*28}" y="${74+Math.floor(i/7)*19}" width="23" height="14" rx="3" fill="${i===9?'var(--ui-tone)':i===2?'#123f37':'#eaf3ec'}"/>`).join('')}</svg>`;
  const studio=layout==='studio';
  const rail=studio?65:54,x=rail+10,w=318-x;
  const lines=(n,start,step,mark)=>Array.from({length:n},(_,i)=>mark(start+i*step,i)).join('');
  const overview=finance?`
    ${lines(4,x,(w+4)/4,pos=>`<rect x="${pos}" y="33" width="${(w-12)/4}" height="30" rx="3" fill="${studio&&pos===x?'#182B50':'#fff'}" stroke="#dde2eb"/>
      <path d="M${pos+6} 41h18m-18 11h32" stroke="${studio&&pos===x?'#fff':'#707e91'}" stroke-width="3"/>`)}
    <rect x="${x}" y="70" width="${w}" height="100" rx="4" fill="#fff" stroke="#dde2eb"/>
    <path d="M${x} 130H318M230 70V170" stroke="#e0e4eb"/>
    <path d="M${x+9} 119l20 -11 18 6 25 -19 20 9 16 -7 16 4 21 -18" fill="none" stroke="var(--ui-tone)" stroke-width="2.5"/>
    <circle cx="264" cy="100" r="18" stroke="#dae2ef" stroke-width="7" fill="none"/>
    <circle cx="264" cy="100" r="18" stroke="var(--ui-tone)" stroke-width="7" stroke-dasharray="68 120" fill="none"/>
    ${lines(3,141,10,(pos,i)=>`<path d="M${x+9} ${pos}h39m12 0h26M243 ${pos}h35m10 0h20" stroke="#d5dbe6" stroke-width="4"/>
      <path d="M178 ${pos}h${40-i*9}" stroke="var(--ui-tone)" stroke-width="4"/>`)}`:
    `<rect x="${x}" y="33" width="${w}" height="137" rx="4" fill="white" stroke="#dde2eb"/>
     ${lines(6,47,21,pos=>`<path d="M${x+10} ${pos}h64m14 0h32m16 0h34" stroke="#d5dbe6" stroke-width="5"/>
       <path d="M283 ${pos}h22" stroke="var(--ui-tone)" stroke-width="5"/>`)}`;
  return `<svg viewBox="0 0 328 180" aria-hidden="true" class="ui-sketch">
    <rect width="328" height="180" fill="${studio?'#f3f5f8':'#fff'}"/>
    <rect width="${rail}" height="180" fill="${studio?'#111c30':'#f4f5f7'}"/>
    <rect x="8" y="10" width="11" height="11" rx="3" fill="var(--ui-tone)"/>
    <rect x="6" y="33" width="${rail-12}" height="14" rx="3" fill="${studio?'var(--ui-tone)':'#e0e6ee'}"/>
    ${lines(5,40,19,pos=>`<path d="M12 ${pos}h${rail-26}" stroke="${studio?'#e2e9f5':'#8390a4'}" stroke-width="3"/>`)}
    <path d="M${x} 16h41" stroke="#26354d" stroke-width="6"/>
    <rect x="280" y="10" width="38" height="12" rx="3" fill="var(--ui-tone)"/>${overview}</svg>`;
}

function designPanel(run,phase){
  const id=phase.id;
  if(!['meeting','spec','e2e_test'].includes(id))return '';
  const design=(id==='meeting'?run.meeting:run.spec)?.ui_design;
  if(!design||!['ledger','studio'].includes(design.layout))return '';
  const tone=/^#[a-f0-9]{6}$/i.test(design.accent)?String(design.accent):'';
  const refs=Array.isArray(design.references)?design.references.filter(ref=>typeof ref?.name==='string'):[];
  const links=refs.map(ref=>{
    const valid=typeof ref.id==='string'&&/^[a-z0-9-]+$/.test(ref.id)&&ref.url==='https://taste-mode.com/site/'+ref.id+'.md';
    const title=valid?`<a href="${esc(ref.url)}" target="_blank" rel="noopener noreferrer">${esc(ref.name)} ↗</a>`:esc(ref.name);
    return `<li><b>${title}</b>${esc(ref.use)}</li>`;
  }).join('');
  const facts=[['导航',design.navigation],['字级',design.typography],['图表',design.charts],['表单',design.forms],['反馈',design.feedback]]
    .filter(([,value])=>value).map(([label,value])=>`<div><dt>${label}</dt><dd>${esc(value)}</dd></div>`).join('');
  const measured=run.test_summary?.e2e?.visual;
  const checks=measured&&[measured.width,measured.overflow,measured.contrast].every(Number.isFinite);
  const matched=checks&&tone&&measured.layout===design.layout&&String(measured.accent).toLowerCase()===tone.toLowerCase();
  const metrics=id!=='e2e_test'?'':checks?
    `<div class="ui-measures"><b>浏览器实测</b><span>${measured.width} px 视口</span><span>横向溢出 ${measured.overflow} px</span>
      <span>${design.season==='winter'?'主操作':'侧栏文字'}对比度 ${measured.contrast.toFixed(2)} ∶ 1</span><span>布局与主色${matched?'符合规格':'待核对'}</span></div>`:
    '<div class="ui-measures">暂无页面实测记录</div>';
  const heading=id==='meeting'?'界面设计取舍':id==='spec'?'界面设计规格':'界面规格对照';
  const rail=design.season==='winter'?'#123F37':design.layout==='studio'?'#111C30':'#F8F9FA';
  const doc=(run.artifacts||[]).find(a=>a.filename==='UI-DESIGN.md');
  return `<div class="ui-spec" style="--ui-tone:${tone||'var(--focus-line)'}">
    ${metrics}
    ${doc&&!run.replay?`<button class="nt-link" data-peek-node="${esc(doc.node)}" data-peek-file="${esc(doc.id)}">查看前端设计规约 ↗</button>`:''}
    <details data-fold="ui-design-${id}"${id==='spec'?' open':''}>
      <summary><strong>${heading}</strong><span>${esc(design.name)}</span>
        ${tone?`<code><i></i>${tone.toUpperCase()}</code>`:''}
        ${refs.length?`<small>Taste Mode · ${refs.length} 个参考</small>`:''}</summary>
      <div class="ui-sheet">
        <div>${layoutSketch(design.layout,run.variant==='finance',design.season==='winter')}
          <div class="ui-colors"><span>布局示意</span><i title="主色"></i><i style="background:${rail}" title="导航底色"></i><i style="background:#fff" title="内容底色"></i></div>
        </div>
        <div>${design.reason?`<p>${esc(design.reason)}</p>`:''}<dl>${facts}</dl></div>
      </div>
      ${links?`<div class="ui-sources"><b>设计参考与候选做法</b><small>${esc(design.release)} · 具体实现见交付预览</small><ul>${links}</ul></div>`:''}
    </details></div>`;
}

export function teamPage(run,chosen,checkpointHtml="",live={}){
  const scope=live.activity&&({all:'全部操作',issues:'异常记录',live:'进行中的操作',reused:'复用记录'})[live.activityFilter];
  const phases=run.phases,agents=run.agent_runs||[],artifacts=run.artifacts||[];
  const current=phases.find(p=>p.code===run.node)||phases.find(p=>p.status!=='completed');
  const active=phases.find(p=>p.id===chosen)||(run.status!=='completed'&&current)||
    (run.delivery_status==='verified'&&!run.replay&&phases.find(p=>p.id==='release'))||phases.find(p=>p.id==='planning')||phases[0];
  const index=phases.indexOf(active),previous=phases[index-1],next=phases[index+1];
  const planning=active.id==='planning';
  const title=p=>['finance','rest','resource'].includes(run.variant)?p.label:run.variant==='custom'?({api_test:'静态检查',e2e_test:'交互验收'}[p.id]||phaseTitles[p.id]||p.label):phaseTitles[p.id]||p.label;
  const records=agents.filter(a=>a.node===active.id);
  const seats=planning?records.filter(a=>planRoles.includes(a.role)):records;
  const operations=seats.length?seats:records;
  const resumable=(run.variant==='custom'&&['planning','design_review','coding'].includes(active.id))||
    (['resource','rest','finance'].includes(run.variant)&&['meeting','planning','design_review','coding','review'].includes(active.id));
  const checking=run.variant==='custom'&&active.id==='api_test';
  const grouped=resumable||checking;
  const node=run.nodes?.find(n=>n.id===active.id);
  const reused=new Set(resumable?node?.reused_agent_ids:[]);
  const carried=a=>a.status==='completed'&&reused.has(a.id);
  // A past success supersedes a later failure only when the engine verified and reused it.
  const byRole=new Map();
  if(grouped)for(const a of checking?staticAttempt(operations,run,active):operations){
    const key=a.role||a.id;
    if(!byRole.has(key)||!carried(byRole.get(key)))byRole.set(key,a);
  }
  const visible=grouped?[...byRole.values()]:operations;
  const history=grouped?operations.filter(a=>byRole.get(a.role||a.id)!==a).reverse():[];
  const actorCount=new Set(visible.map(a=>a.actor_id||a.id)).size;
  const failed=active.status==='failed';
  const advice=live.diagnosis?.(run,active);
  const retry=node?.redispatch?.attempt===active.attempt?node?.redispatch:null;
  const progress=failed&&run.retry_progress?.node===active.id?run.retry_progress:null;
  const roleList=roles=>esc(roles.map(role=>actorName(visible.find(a=>a.role===role)||{role})).join('、'));
  const safe=failed&&!run.replay&&run.version_protection?.failed===run.id?run.version_protection:null;
  const reasons=failed?[...new Set(visible.filter(a=>a.status==='failed'||(checking&&a.output?.issue))
    .map(a=>a.output?.issue||failedReply(a)))]:[];
  const problem=(checking&&node?.error)||reasons.join(' · ')||node?.error||run.error||'本次执行未完成';
  const requests=new Map((!run.replay&&run.budget?.active_requests||[]).map(j=>[j.agent_id,j]));
  const coordination=planning&&seats.length?records.filter(a=>!planRoles.includes(a.role)):[];
  const files=artifacts.filter(a=>a.node===active.id);
  const outcome=live.nodeResult?.(run,active,files,esc)||'';
  const events=(run.events||[]).filter(x=>x.stage===active.id||x.node===active.code||x.details?.node_id===active.id);
  const activity=events.slice(-4).reverse().map(x=>`<button data-wb-open-node="${esc(active.id)}" data-wb-tab="logs" ${run.replay?'disabled':''}><i class="idle"></i>#${esc(x.seq)}<span>${esc(x.title)}</span></button>`).join('');
  const phaseBtn=(p,caption)=>`<button class="crew-next" data-team-phase="${esc(p.id)}">${caption}${esc(title(p))} ›</button>`;
  const open=(p,caption,tab='logs')=>run.replay?'':`<button class="crew-next" data-wb-open-node="${esc(p.id)}" data-wb-tab="${tab}">${caption} ↗</button>`;
  const steps=phases.map((p,i)=>`<button data-team-phase="${esc(p.id)}" class="${tone(p)}" ${p===active?'aria-current="step"':''} title="${esc(p.label)} · ${esc(label(p))}">
    <i>${p.status==='completed'?'✓':tone(p)==='bad'?'×':tone(p)==='wait'?'!':String(i+1).padStart(2,'0')}</i><strong>${esc(title(p))}</strong><small>${esc(p.code)}</small></button>`).join('');
  const wave=Array.from({length:12},(_,i)=>`<path d="M0 ${112+i*3} C185 ${94-i*10},235 ${22+i*15},355 ${42+i*6} S530 ${14-i*8},660 ${70+i*3}"/>`).join('');
  const replay=run.replay?'只读回放':label(run);
  const result=a=>checking&&staticResult(a,active.status==='completed'&&visible.includes(a));
  const stream=(a,i)=>{
    const verdict=result(a);
    const request=a.status==='running'&&requests.get(a.id);
    const hint=grouped&&a.status==='failed'?failedReply(a):verdict?.hint||a.summary||a.instruction||'正在等待返回结果';
    return `<details class="crew-job${request?' on-model':''}" data-fold="actor-${esc(a.id)}">
      <summary><span class="crew-symbol" data-role="${esc(a.role)}">${icon(seatIcons[a.role]||['flow','check','grid'][i%3])}</span>
        <span class="crew-result"><b>${esc(actorName(a))}</b> <small>${esc(a.id)}</small><span>${esc(hint)}</span></span>
        ${request?`<span class="crew-duration" data-request-start="${esc(request.started_at)}">${esc(live.elapsed?.(request.started_at)||'—')}</span>`:
        `<span class="crew-duration">${a.duration_ms!=null?esc(a.duration_ms)+' ms':''}</span>`}
        <span class="nt-state ${verdict?.tone||tone(a)}">${request?esc(request.channel.toUpperCase())+' 调用中':carried(a)?'已复用':a.status==='running'&&!run.replay?'已派发':esc(verdict?.label||label(a))}</span><span class="crew-chevron">⌄</span>
      </summary>
      <div class="crew-body"><p>${esc(a.instruction)}</p><p>${esc(a.summary)}</p>
      <small>执行者　${esc(a.actor_id||a.id)}　·　${esc(a.model||'未记录模型')}${a.usage?.permission?' · 推理 '+effortLabel(a.usage.reasoning_effort)+' · '+accessLabel(a.usage.permission):''}</small>
      ${a.usage?.output_limit?`<small>输出　${a.usage.completion_tokens==null?'未报告':esc(a.usage.completion_tokens.toLocaleString())} / ${esc(a.usage.output_limit.toLocaleString())} token</small>`:''}
      ${a.output?`<details data-fold="output-${esc(a.id)}"><summary>查看原始输出</summary><pre>${esc(JSON.stringify(a.output,null,2))}</pre></details>`:''}</div></details>`;
  };
  const empty=planning?planRoles.map((role,i)=>`<div class="crew-placeholder">${icon(seatIcons[role])}<b>${seatNames[role]}</b>${planObjectives[i]}</div>`).join(''):
    `<p class="crew-placeholder">${active.status==='completed'?'这个节点没有独立的 Agent 操作记录。':'节点执行后，这里会显示分工和输出。'}</p>`;
  const input=previous?(planning?run.spec?.summary:previous.summary):run.idea;
  const hasPlan=!!run.work_plan?.length;
  const link=`<svg class="crew-junction" viewBox="0 0 100 300" preserveAspectRatio="none" aria-hidden="true">
    <path d="M0 150H100M0 150C70 150 30 50 100 50M0 150C70 150 30 250 100 250"/></svg>`;
  const split=!outcome&&planning&&seats.length>0&&visible.length===3&&actorCount===3;
  return `<section id="team" aria-label="多智能体协作台"><div class="crew wrap" data-enter>
    <header class="crew-head"><svg class="crew-waves" viewBox="0 0 660 154" preserveAspectRatio="none" aria-hidden="true">${wave}</svg>
      <div><div class="crew-kicker">${run.model?esc(run.model)+' · ':''}${run.service_id==='@codex'?'推理 '+effortLabel(run.reasoning)+' · '+accessLabel(run.permission)+' · ':''}${run.variant==='finance'&&!run.service_id?'校园财务模板':'多智能体协作台'} <span class="${run.replay?'idle':tone(run)}">${esc(replay)}</span></div>
      <h1>${esc(run.title)}</h1><p>${esc(run.idea||run.spec?.summary||'')}</p></div>
      <div class="crew-actions"><button data-go="dag">${icon('graph')} 打开任务网络</button>
        ${live.canExportHandoffs?.(run)?'<button data-export-handoffs>导出节点成果</button>':''}
        ${live.records?'<button data-team-records>方案与证据 ↓</button>':''}
        ${!run.replay&&!run.lineage?'<button data-fork>继续对话 ↗</button>':''}</div>
    </header>
    ${live.meter||''}
    ${checkpointHtml}
    <nav class="crew-shortcuts" aria-label="项目工具">
      <button data-tool-view="agents">${icon('terminal')}Agent 接入<span>本机与外部</span></button>
      <button data-tool-view="roles">${icon('grid')}Agent 角色<span>模型分工</span></button>
      <button data-tool-view="services">${icon('flow')}API 服务<span>连接管理</span></button>
      <button data-tool-view="mcp">${icon('box')}MCP 工具<span>发现与调用</span></button>
      <button data-tool-view="journal">${icon('doc')}项目档案<span>提问与证据</span></button>
    </nav>
    <div class="phase-caption">${run.replay?'<strong>研发进度</strong>':`<div class="crew-modes" role="group" aria-label="协作视图">
      <button data-crew-mode="results" aria-pressed="${!live.activity}">${icon('flow')}节点成果</button>
      <button data-crew-mode="activity" aria-pressed="${!!live.activity}">${icon('people')}团队动态${requests.size?`<b>${requests.size}</b>`:''}</button>
    </div>`}<span>${phases.filter(p=>p.status==='completed').length} / ${phases.length} 已完成</span>
      <button type="button" data-step-scroll="-1" aria-label="向前查看节点">‹</button>
      <button type="button" data-step-scroll="1" aria-label="向后查看节点">›</button></div>
    <nav class="crew-steps" aria-label="选择研发节点">${steps}</nav>
    <section class="crew-stage">${scope?`<header><div><span class="crew-code">本版</span><h2>${scope}</h2></div>
      <button class="crew-next" data-team-phase="${esc(active.id)}">返回 ${esc(active.code)} · ${esc(title(active))} →</button></header>`:`<header><div><span class="crew-code">${esc(active.code)}</span><h2>${esc(title(active))}</h2>
      <span class="crew-meta">${checking&&active.attempt?`第 ${esc(active.attempt)} 次检查 · ${esc(label(active))}`:operations.length?`${actorCount} 个 Agent · ${operations.length} 次操作`:planning?'计划分工 · 等待派发':esc(label(active))}</span></div>
      <div>${planning?'<button class="crew-next" data-tool-view="roles">配置分工 ↗</button>':''}${run.replay?'':`<button class="crew-next" data-tool-view="journal" data-question-node="${esc(active.id)}">节点提问 ↗</button>`}${open(active,'节点日志')}</div></header>
      ${chosen&&current&&!run.replay&&run.status!=='completed'?`<button type="button" data-team-phase="follow" class="follow-node">恢复跟随 · ${esc(title(current))} →</button>`:''}
      ${failed||advice?`<div class="crew-recovery" role="status"><strong>${esc(advice?.title||problem)}</strong>
        ${advice?`<span>${esc(advice.guidance)}</span>`:''}
        ${progress?.occurrences>1?`<span>${roleList(progress.roles)} · 相同任务已失败 ${esc(progress.occurrences)} 次</span>`:''}
        ${safe?`<span>项目默认打开 V${esc(safe.safe_number)}，当前版本及已用额度均保留。</span>`:''}
        ${failed&&advice&&problem!==advice.title?`<details data-fold="cause-${esc(active.id)}"><summary>原始原因</summary>${esc(problem)}</details>`:''}</div>`:''}
      ${retry?`<div class="retry-scope"><b>第 ${esc(retry.attempt)} 次执行</b>
        ${retry.retained.length?`<span>已复用　${roleList(retry.retained)}</span>`:''}
        <span>${retry.dispatched.length?'重新派发　'+roleList(retry.dispatched):'无需重新派发'}</span></div>`:''}`}
      ${live.activity?'':designPanel(run,active)}
      ${live.activity?live.activity(active,{e:esc,icon,actorName,seatIcons,effortLabel,accessLabel,failedReply}):`<div class="crew-grid ${split?'crew-split':''}">
        <div class="crew-in"><h3>${icon('doc')} ${previous?'上游输入':'初始需求'}</h3>
          <h4>${previous?esc(title(previous)):esc(run.title)}</h4>
          <p>${esc(input||previous?.summary||'等待上游提交结果')}</p>
          ${planning&&run.spec?`<strong>${run.spec.requirements?.length||0} 条需求</strong>`:''}
          ${previous?phaseBtn(previous,'回看') : ''}</div>
        ${split?link:''}
        <div class="crew-jobs">${outcome}${outcome&&visible.length?`<details class="node-agents" data-fold="actors-${esc(active.id)}"><summary>查看原始 Agent 操作 · ${visible.length} 条</summary>${visible.map(stream).join('')}</details>`:visible.map(stream).join('')||(outcome?'':empty)}</div>
        ${split?link:''}
        <div class="crew-out"><h3>${icon('box')} 节点产出</h3>
          <h4>${planning&&hasPlan?run.work_plan.length+' 项任务':files.length+' 份产物'}</h4>
          <p>${esc(active.summary||(failed?'节点未通过，尚未交接':'等待节点执行完成'))}</p>
          ${planning&&hasPlan?' <button class="crew-next" data-go="dag">查看任务依赖 ›</button>':files.length?open(active,'查看产物','artifacts'):''}</div>
      </div>
      ${history.length?`<details class="crew-history" data-fold="history-${esc(active.id)}">
        <summary>其他尝试 · ${history.length} 条记录</summary>
        <div class="crew-jobs">${history.map(stream).join('')}</div></details>`:''}
      <footer>${coordination.map(a=>`<details data-fold="lead-${esc(a.id)}"><summary>统筹记录 · ${esc(a.id)}</summary><p>${esc(a.summary)}</p></details>`).join('')}
        ${files.length?open(active,esc(files.length)+' 份节点产物','artifacts'):''}
        ${next?phaseBtn(next,'下一步 · '):'<button class="crew-next" data-go="delivery">交付中心 ›</button>'}</footer>`}
    </section>
    <div class="crew-evidence">
      <section><header><h3>${icon('archive')} 节点产物 <small>${files.length}</small></h3>${open(active,'查看全部','artifacts')}</header>
        ${files.slice(0,4).map(f=>`<button data-peek-node="${esc(active.id)}" data-peek-file="${esc(f.id)}" ${run.replay?'disabled':''}>${icon('doc')} <span>${esc(f.title||f.filename)}</span><small>${esc(f.filename||f.kind)}</small></button>`).join('')||'<p>此节点还没有产物。</p>'}</section>
      <section><header><h3>${icon('time')} 最近操作</h3>${open(active,'查看日志')}</header>
        ${(checking?visible:records).slice(-4).reverse().map(a=>`<button data-peek-node="${esc(active.id)}" data-peek-role="${esc(a.id)}" ${run.replay?'disabled':''}><i class="${result(a)?.tone||tone(a)}"></i>${esc(a.id)}<span>${esc(actorName(a))}</span><small>${esc(result(a)?.label||label(a))}　${a.duration_ms!=null?esc(a.duration_ms)+' ms':''}</small></button>`).join('')||activity||`<p>${active.status==='completed'?esc(active.summary||'已完成'):'等待节点执行。'}</p>`}</section>
    </div>
  </div></section>`;
}
