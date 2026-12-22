// Project execution evidence onto the graph only. Never mutate a work plan or a replay snapshot.
const done=t=>['completed','done','success'].includes(t.status);
const blocked=t=>['failed','blocked','cancelled'].includes(t.status);
const list=x=>Array.isArray(x)?x:[];
const repairs=new Set(['api_test','review']);
const owners=new Set(['markup','style','logic']);

export function executionGraph(graph,run,draft){
  if(run.flow!=='whitebox')return graph;
  const agents=list(run.agent_runs);
  const phases=new Map(list(run.phases).map(p=>[p.id,p]));
  const nodes=new Map(list(run.nodes).map(n=>[n.id,n]));
  const receipts=list(run.agent_receipts);
  const retriedNodes=new Set();
  const inFlight=a=>!run.replay&&run.status==='running'&&a.status==='running'&&
    receipts.some(r=>r.state==='in_flight'&&r.agent_id===a.id&&r.node_id===a.node);
  for(const t of graph.ordered){
    const p=phases.get(t.node), node=nodes.get(t.node);
    const before=t.deps.map(id=>graph.map.get(id));
    const waiting=before.filter(x=>!done(x)&&!(x.status==='returned'&&x.node===t.node));
    const stops=before.filter(blocked);
    const custom=run.variant==='custom'&&!t.flow&&owners.has(t.id);
    const current=(a,i)=>i>=(nodes.get(a.node)?.attempt_start??0);
    const match=a=>a.node===t.node&&(!custom||a.role===t.id);
    const history=agents.filter(match);
    const recent=agents.filter((a,i)=>match(a)&&current(a,i));
    const reused=history.filter(a=>done(a)&&list(node?.reused_agent_ids).includes(a.id));
    const calls=recent.filter(inFlight);
    const fixes=custom?agents.filter(a=>repairs.has(a.node)&&a.role===t.id):[];
    const fix=fixes.at(-1);
    const liveFix=fix&&current(fix,agents.lastIndexOf(fix))&&phases.get(fix.node)?.status==='running'&&fix.status==='running'&&run.status==='running';
    const stage=p?.code||'';
    const shared=!t.flow&&t.node==='coding'&&!custom;
    const attempts=Number(node?.attempt??p?.attempt)||0;
    t.retry=attempts>1||fixes.length>0;
    // One phase retry can cover several tasks, with only a subset actually redispatched.
    t.retryAnchor=t.retry&&!retriedNodes.has(t.node);
    if(t.retry)retriedNodes.add(t.node);
    t.proof={stage,attempts,history,fixes,reused,calls,shared};
    const set=(status,title,note)=>{t.status=status;t.badge=title;t.reason=note};
    const release=t.node==='release';
    if(draft&&!t.flow){
      t.proof=null;
      t.retry=false;
      set('planned','推演','依赖与工时仅用于预览，未改变实际执行。');
      continue;
    }
    if(release&&run.delivery_status==='invalid'){
      set('failed','交付失效',run.invalid_reason||'归档复验失败，不能使用历史通过结果。');
      continue;
    }
    if(t.id==='DONE-RELEASE'&&waiting.length&&!stops.length){
      set('waiting','等上游','等待归档复验完成。');
      continue;
    }
    if(run.waiting?.node===t.node||t.status==='waiting_human'){
      set('waiting_human','待确认',run.waiting?.node===t.node?'等待人工确认，后续任务尚未放行。':'仅可预览，尚未正式交付。');
      continue;
    }
    if(liveFix){
      t.proof.calls=inFlight(fix)?[fix]:[];
      set('running','返修中',fix.id+' · '+(inFlight(fix)?'模型调用中':'返修已派发'));
      continue;
    }
    if(done(t)){
      if(release&&t.id==='DONE-RELEASE'&&!run.package?.verified){
        set('planned','待核验','缺少交付包通过记录。');
        continue;
      }
      const retained=shared&&run.component_update?.status==='assembled'&&
        run.work_plan?.find(item=>item.id===t.id)?.component_scope?.action==='retain';
      const rollup=t.node==='api_test'?run.test_summary?.api:t.node==='e2e_test'?run.test_summary?.e2e:
        release&&run.delivery_status==='verified'?run.package?.cold_start:null;
      const checked=rollup?.passed===true&&Number.isInteger(rollup.tests);
      const result=checked?rollup.tests+' 项检查通过':shared?'由编码节点统一装配，业务行为在后续节点验证。':p?.summary||'节点已完成';
      const badge=retained||custom&&reused.length?'已复用':shared?'已装配':
        run.variant==='custom'&&t.node==='e2e_test'?'清单已生成':attempts>1?'重试完成':null;
      set(t.status,badge,retained?'当前版本已沿用原有组件。':result);
      continue;
    }
    if(custom){
      const last=recent.at(-1)||reused.at(-1);
      if(last?.status==='failed'){
        set('failed','执行失败',last.id+' · '+(last.summary||'角色执行失败'));
        continue;
      }
      if(last&&done(last)){
        set('returned',reused.includes(last)?'复用待验':'已返回',last.id+' · 角色结果已返回，等待编码节点验收。');
        continue;
      }
      if(last?.status==='running'&&p?.status==='running'&&run.status==='running'){
        set('running',calls.length?'调用中':'已派发',last.id+' · '+(calls.length?'模型调用中':'等待角色返回'));
        continue;
      }
      if(!last&&p?.status==='failed'&&!stops.length&&agents.some((a,i)=>
        current(a,i)&&a.node===t.node&&a.status==='failed'&&graph.map.has(a.role))){
        set('pending','暂停派发','本轮未派发，其他角色执行失败。');
        continue;
      }
    }
    if(stops.length&&(!['failed','cancelled'].includes(t.status)||custom||t.id==='DONE-RELEASE')){
      t.roots=[...new Set(stops.flatMap(x=>x.roots||[x.id]))];
      set('blocked','上游阻塞','阻塞源 · '+t.roots.join('、'));
      continue;
    }
    if(t.status==='failed'||t.status==='cancelled'){
      if(custom||shared)set('blocked','阶段受阻',stage+' · '+(node?.error||'编码阶段未通过，未定位到单项失败。'));
      else set(t.status,null,node?.error||p?.summary||'执行未通过。');
      continue;
    }
    if(t.status==='running'&&run.status==='running'&&!custom&&!shared){
      set('running',attempts>1?'重试中':calls.length?'调用中':'执行中',stage+' · '+(calls.length?calls.length+' 路模型调用':p?.label||t.title));
      continue;
    }
    if(waiting.length){
      set('waiting','等上游','等待 '+waiting.map(x=>x.id).join('、'));
      continue;
    }
    if(t.status==='running'){
      set('pending',run.status==='paused'?'已暂停':shared?'待装配':'待派发',shared?'该阶段统一装配，尚无单项完成证据。':'尚无本轮执行记录。');
    }else if(!p){
      set('planned','未记录','没有对应的执行节点。');
    }else if(run.waiting?.next===t.node){
      set('waiting','等审批','等待上游审批放行。');
    }
  }
  return graph;
}
