// A request is counted only after the ledger reserves it. Dispatched roles may still be queued.
export function receiptChanged(a,b) {
  return ['used','in_flight','limit','pending','failed','succeeded','stop_reason','acknowledged']
    .some(k=>a?.[k]!==b?.[k]) || JSON.stringify(a?.active_requests)!==JSON.stringify(b?.active_requests);
}

export function elapsed(start) {
  const s=Math.floor((Date.now()-Date.parse(start))/1000);
  return !Number.isFinite(s)||s<0?'—':s<60?s+' 秒':Math.floor(s/60)+' 分 '+s%60+' 秒';
}

export function monitor(run,state,e) {
  const b=run.budget;
  if(!b||run.replay||state.replay)return '';
  const action=(key,label)=>(run.allowed_actions||[]).includes(key)?
    `<button type="button" class="button button-secondary button-small" data-action="${key}" ${state.busy?'disabled':''}>${label}</button>`:'';
  const count=n=>Number(n).toLocaleString('zh-CN',{maximumFractionDigits:8});
  const metric=(label,n,missing,unit,limit)=>`<div><dt>${label}</dt><dd>${n==null?(b.used?'未报告':'—'):count(n)+unit}${limit?' / '+count(limit)+unit:''}</dd><small>${missing?missing+' 次未报告':b.used?'已记录':'尚无请求'}</small></div>`;
  const jobs=b.active_requests||[];
  const names=jobs.map(j=>run.agent_runs?.find(a=>a.id===j.agent_id)?.label||j.agent_id);
  const info=names.length?names.join('、'):b.in_flight?'其他版本调用中':b.pending?'回执待核对':run.status==='running'?'正在处理节点':'';
  return `<section class="proof-bar run-meter ${run.pause?'paused':''}" aria-label="项目预算">
    <details data-fold="usage">
      <summary><b>${b.shared?'共享请求':'研发请求'}　${b.used} / ${b.limit}</b>
        <progress aria-label="已使用请求" value="${b.used}" max="${b.limit}"></progress>
        <b class="left">剩余 ${b.remaining}</b>
        <span>API ${b.api}　CLI ${b.cli}</span>
        ${info?`<em class="${jobs.length?'calling':''}" title="${e(info)}">${jobs.length?jobs.length+' 路调用 · ':''}${e(info)}</em>`:''}
        <span class="expand">用量明细</span></summary>
      <dl>${metric('已知 Token',b.known_tokens,b.tokens_unknown,'',b.limits?.tokens)}
        ${metric('预估费用',b.estimated_cost_usd,b.cost_unknown,' 美元',b.limits?.usd)}
        <div><dt>请求累计时长</dt><dd><b data-total-seconds>${count(Math.round(b.elapsed_seconds||0))}</b> 秒${b.limits?.seconds?' / '+count(b.limits.seconds)+' 秒':''}</dd><small>${b.seconds_unknown?b.seconds_unknown+' 次未报告':'各次请求相加'}</small></div>
        <div><dt>调用结果</dt><dd>${b.succeeded} 成功 · ${b.failed} 失败</dd><small>${b.in_flight} 进行中 · ${b.pending} 待核对 · ${b.acknowledged} 已核对</small></div></dl>
      <p>${b.shared?'同一项目的版本共用预算。':''}含研发和重试，不含前期对话。并行请求分别计时，CLI 回合数不等于服务商计费次数。未报告的用量不计入合计。</p>
      ${b.stop_reason&&!run.pause?`<p>${e(b.stop_reason)}</p>`:''}
    </details>
    <div>${action('set_budget','调整上限')}${action('acknowledge_pending','确认已核对回执')}</div>
    ${run.pause?`<p role="status">${e(run.pause.message)}</p>`:''}
  </section>`;
}
