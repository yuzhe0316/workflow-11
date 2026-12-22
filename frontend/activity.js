// Activity belongs to one version. The budget may cover several versions with identical AG numbers.
const array=x=>Array.isArray(x)?x:[];
const clock=value=>Number.isFinite(Date.parse(value))?new Date(value).toLocaleTimeString('zh-CN',{hour12:false}):'—';
const span=ms=>!Number.isFinite(ms)||ms<0?'—':ms<1000?Math.round(ms)+' ms':
  ms<60000?(ms/1000).toFixed(1)+' 秒':Math.floor(ms/60000)+' 分 '+Math.floor(ms%60000/1000)+' 秒';
const receiptStates={in_flight:'调用中',succeeded:'请求成功',failed:'请求失败',pending:'待核对',acknowledged:'已核对用量'};
const channel=r=>({api:'API',cli:'CLI'})[r.channel]||'模型';
const disputed=r=>r.state==='pending'||r.state==='failed';
const live=r=>r.state==='in_flight';
const key=(node,id)=>JSON.stringify([node,id]);

export function activityRows(run){
  if(run.replay)return [];
  const operations=array(run.agent_runs);
  const records=new Map();
  for(const a of operations)records.set(key(a.node,a.id),{agent:a,node:a.node,id:a.id,calls:[]});
  const receipts=Array.isArray(run.agent_receipts)?run.agent_receipts:
    array(run.budget?.active_requests).map(r=>({...r,state:'in_flight',
      node_id:operations.find(a=>a.id===r.agent_id)?.node}));
  for(const r of receipts){
    const k=key(r.node_id,r.agent_id);
    if(!records.has(k))records.set(k,{node:r.node_id,id:r.agent_id,calls:[]});
    records.get(k).calls.push(r);
  }
  const latest=new Map();
  for(const a of operations)if(a.role)latest.set(key(a.node,a.role),a);
  return [...records.values()].map(row=>{
    const {agent:a,calls}=row;
    const node=run.nodes?.find(n=>n.id===row.node);
    const reused=a?.status==='completed'&&array(node?.reused_agent_ids).includes(a.id);
    const active=calls.find(live);
    const pending=calls.some(r=>r.state==='pending');
    const running=!!active||(!pending&&a?.status==='running'&&run.status==='running');
    const issue=a?.status==='failed'||calls.some(disputed);
    const last=a?.role&&latest.get(key(a.node,a.role));
    const followup=a?.status==='failed'&&last?.status==='completed'&&
      run.phases?.some(p=>p.id===row.node&&p.status==='completed')?last:null;
    const state=active?channel(active)+' 调用中':pending?'待核对':followup?'后续完成':reused?'已复用':
      running?(calls.length?'处理中':'已派发'):a?.status==='failed'?'执行失败':
      a?.status==='completed'?'已完成':a?.status==='running'?'已中断':
      receiptStates[calls.at(-1)?.state]||'未记录';
    return {...row,reused,active,running,issue,state,followup};
  });
}

// Compare actual request intervals within a single node. Unknown end times never imply live calls.
export function intervals(rows,now=Date.now()){
  const entries=rows.flatMap(row=>row.calls.map(r=>({
    row,r,start:Date.parse(r.started_at),end:live(r)?now:Date.parse(r.finished_at)
  }))).filter(x=>Number.isFinite(x.start)&&Number.isFinite(x.end)&&x.end>=x.start);
  if(!entries.length)return null;
  const first=Math.min(...entries.map(x=>x.start)), last=Math.max(...entries.map(x=>x.end));
  let current=0,peak=0;
  const edges=entries.filter(x=>x.end>x.start).flatMap(x=>[[x.start,1],[x.end,-1]]);
  for(const [,delta] of edges.sort((a,b)=>a[0]-b[0]||a[1]-b[1])){
    current+=delta;peak=Math.max(peak,current);
  }
  return {entries,first,last,peak};
}
function place(start,end,origin,total){
  const left=Math.min(99.4,100*(start-origin)/total);
  return 'left:'+left+'%;width:'+Math.min(100-left,100*(end-start)/total)+'%';
}
export function tickLanes(root){
  const now=Date.now();
  for(const el of root.querySelectorAll('[data-live-lanes]')){
    const start=Number(el.dataset.liveLanes),duration=Math.max(1,now-start);
    el.querySelector('[data-window-span]').textContent=span(duration);
    for(const b of el.querySelectorAll('[data-bar-start]')){
      const end=b.dataset.barEnd?Number(b.dataset.barEnd):now;
      b.style.cssText=place(Number(b.dataset.barStart),end,start,duration);
    }
  }
}

export function activityBoard(run,phase,filter,extra,helpers){
  if(run.replay)return '';
  const {e,icon,actorName,seatIcons,effortLabel,accessLabel,failedReply,elapsed}=helpers;
  const rows=activityRows(run);
  const scopes={
    node:rows.filter(x=>x.node===phase.id), all:rows,
    live:rows.filter(x=>x.running),
    issues:rows.filter(x=>x.issue),
    reused:rows.filter(x=>x.reused)
  };
  const shown=scopes[filter]||scopes.node;
  const local=filter==='node';
  const requests=rows.flatMap(x=>x.calls);
  const post=requests.filter(x=>x.node_id==='handoff').length;
  const known=Array.isArray(run.agent_receipts);
  const buttons=[['node','当前节点'],['all','全版记录'],['live','进行中'],['issues','异常记录'],['reused','复用记录']];
  const nav=`<div class="activity-top"><div role="group" aria-label="筛选角色操作">${buttons.map(([id,title])=>
    `<button data-activity-filter="${id}" aria-pressed="${filter===id}">${title}<b>${scopes[id].length}</b></button>`).join('')}</div>
    <small>${known?'本版 '+requests.length+' 次请求'+(post?' · 含交付后复核 '+post+' 次':''):'本版明细未记录'}</small></div>`;
  const timeline=local&&intervals(shown);
  const duration=timeline?Math.max(1,timeline.last-timeline.first):1;
  function line(row){
    const {agent:a,state,calls,active,running,reused,followup}=row;
    const stage=run.phases.find(p=>p.id===row.node);
    const title=a?actorName(a):row.node==='handoff'?'交付后复核':'未关联的请求';
    const roleId=a?.id||'';
    const accent=active?'live':state==='待核对'||state==='执行失败'||state==='请求失败'?'warn':
      reused?'reuse':running?'sent':followup||state==='已完成'?'done':'quiet';
    const usage=a?.usage;
    const model=a?.model&&a.model!=='whitebox/agent-runtime'?a.model:null;
    const modelText=[...new Set(calls.map(channel))].join(' / ');
    const text=a?.status==='failed'?failedReply(a):a?.summary||a?.instruction||'';
    const preview=followup?a.id+' 失败 → '+followup.id+' 完成 · '+(stage?.label||''):text;
    const slices=timeline?timeline.entries.filter(x=>x.row===row):[];
    const track=slices.map(({r,start,end})=>`<i class="${disputed(r)?'unsure':live(r)?'calling':'returned'}"
      data-bar-start="${start}" data-bar-end="${live(r)?'':end}" style="${place(start,end,timeline.first,duration)}"></i>`).join('');
    const timed=active||calls.at(-1);
    const time=active?`<span data-request-start="${e(active.started_at)}">${e(elapsed(active.started_at))}</span>`:
      span(Number.isFinite(a?.duration_ms)?a.duration_ms:Date.parse(timed?.finished_at)-Date.parse(timed?.started_at));
    return `<details class="activity-row" data-fold="activity-${e(row.node)}-${e(row.id)}">
      <summary>
        <div class="activity-name">${icon(seatIcons[a?.role]||'people')}<div><strong>${e(title)}</strong>
          <small>${e([!local&&stage?.code,roleId,modelText,model].filter(Boolean).join(' · ')||'无独立角色记录')}</small></div></div>
        <div class="activity-track ${track?'measured':''}">${track||`<span>${e(preview||'暂无可用时间记录')}</span>`}</div>
        <span class="activity-time">${time}</span>
        <span class="activity-state ${accent}">${e(state)}</span><span class="activity-chevron">⌄</span>
      </summary>
      <div class="activity-body">
        ${followup?`<p>${e(a.id)} 执行失败，同节点的 ${e(followup.id)} 已完成该角色任务。</p>`:''}
        ${text?`<p>${e(text)}</p>`:''}
        ${usage?.permission?`<p>推理 ${e(effortLabel(usage.reasoning_effort))} · ${e(accessLabel(usage.permission))}</p>`:''}
        ${reused?'<p>本轮沿用这次操作的结果。下方为原始调用记录。</p>':''}
        ${calls.map(r=>`<div class="activity-receipt"><span>${channel(r)} · ${e(receiptStates[r.state]||'未记录')}</span>
          <span>${clock(r.started_at)} → ${live(r)?'进行中':clock(r.finished_at)}</span>
          <span>${Number.isFinite(r.tokens)?r.tokens.toLocaleString()+' Token':'Token 未报告'}</span></div>`).join('')||
          '<small>未查到对应的模型请求记录。</small>'}
        ${a?`<button data-peek-node="${e(a.node)}" data-peek-role="${e(a.id)}">原始操作 ↗</button>`:''}
        ${followup?`<button data-peek-node="${e(a.node)}" data-peek-role="${e(followup.id)}">查看 ${e(followup.id)} 后续结果 ↗</button>`:''}
        ${stage?`<button data-team-phase="${e(stage.id)}" data-show-result>查看 ${e(stage.code)} 成果 →</button>`:''}
      </div>
    </details>`;
  }
  const chart=timeline?`<div class="activity-axis">${icon('time')}节点内调用跨度 <b data-window-span>${span(duration)}</b>
    ${timeline.peak?`<span>峰值并行 ${timeline.peak} 路</span>`:''}<small>横条表示请求时段 · 右侧为操作用时</small></div>`:'';
  const note=extra?.nodes?.[phase.code];
  const node=run.nodes?.find(n=>n.id===phase.id);
  const checks=phase.id==='api_test'?run.test_summary?.api:phase.id==='e2e_test'?run.test_summary?.e2e:
    phase.id==='release'&&run.delivery_status==='verified'?run.package?.cold_start:null;
  const verified=phase.status==='completed'&&run.delivery_status!=='invalid';
  const automated=verified&&checks?.passed===true&&Number.isInteger(checks.tests);
  const fallback=phase.status==='failed'?node?.error||'节点执行失败，请查看原始原因。':
    phase.status==='completed'?phase.summary||'节点已完成，未记录独立角色操作。':
    phase.status==='running'?'节点处理中，尚无独立角色操作。':'尚未派发角色。';
  const empty=local?`<div class="activity-system">${icon(automated?'check':'flow')}<div>
    <strong>${automated?'自动检查 · '+checks.tests+' 项通过':'节点记录'}</strong><p>${e(fallback)}</p></div></div>`:
    `<p class="activity-empty">${({all:'本版暂无角色操作或请求记录。',live:'本版暂时没有进行中的操作。',issues:'本版没有记录到失败的角色或待核对的请求。',reused:'本版暂无复用的角色操作。'})[filter]}</p>`;
  const targets=run.phases.filter(p=>array(p.depends_on).includes(phase.id));
  const previous=run.phases.filter(p=>array(phase.depends_on).includes(p.id));
  const jump=p=>`<button data-team-phase="${e(p.id)}">${e(p.code)}　${e(p.label)}</button>`;
  const handoff=local?`<footer class="activity-handoff">
    <div><span>上游</span>${previous.map(jump).join('')||'初始需求'}</div>
    <div><span>当前</span><button data-team-phase="${e(phase.id)}" data-show-result>查看节点成果 ↗</button></div>
    <div><span>下游</span>${targets.map(jump).join('')||(phase.id==='release'?'<button data-go="delivery">交付中心 ↗</button>':'未记录')}</div>
  </footer>`:'';
  return `<section class="activity-board" aria-label="团队动态" ${timeline&&shown.some(x=>x.active)?'data-live-lanes="'+timeline.first+'"':''}>
    ${nav}${local?'':`<p class="activity-scope">范围为本版所有节点${filter==='issues'?'，包含历史失败。可展开对照同一角色的后续结果。':filter==='all'?'。按角色操作归组，展开可核对每次请求。':'。'}</p>`}
    ${chart}${shown.length?shown.map(line).join(''):empty}
    ${local&&note?`<div class="activity-note"><strong>交付后复核 · ${e(extra.model)}</strong>${e(note.handoff)}</div>`:''}
    ${handoff}</section>`;
}
