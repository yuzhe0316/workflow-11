// This read-only narrative is intentionally separate from projects and the model dispatcher.
const nodes=['intake','meeting','spec','planning','design_review','coding','api_test','e2e_test','review','delivery'];
const seats={product:'产品',architect:'架构',challenger:'质疑',pm:'任务拆解',scheduler:'排期',estimator:'估算',
  test_lead:'测试规划',risk_manager:'风险评估',reviewer:'设计审查',markup:'页面结构',style:'视觉样式',logic:'交互逻辑',technology:'技术',security:'安全'};
const chapters=[
  ['从一句话开始','我想做一个二手交易平台'],
  ['为什么选择全栈应用？','多角色讨论了库存和订单如何衔接。下面是实跑时查阅的三份资料和产品决策。'],
  ['先约定什么算通过','四条验收标准贯穿任务分工、编码和最终复验。'],
  ['把交易拆成七项任务','先确定商品和订单的状态变化，再让界面和测试分别接入。'],
  ['提前排查交易风险','如果两个人同时买一件商品，谁能成功？如果买家提前确认收货，服务端会怎么处理？'],
  ['把页面、服务与数据库接起来','合流用本地组件装配工程，模型参与设计与复核。第一次验证暴露连接问题，开发者调整组件后，只让后端角色重新核对。'],
  ['两个人同时下单，只有一人成功','在本机运行后端测试，覆盖并发抢购、越权、事务回滚和重启。这里展示最终通过的测试记录。'],
  ['让三个身份操作同一笔订单','通过 Edge 实测买家、卖家和第三人的页面行为。只有六次合法操作写入审计记录。'],
  ['审查意见也需要证据','审查角色把扩写中的手机浏览当成必验项。开发者核对原始范围后，补充桌面端实测证据，交由相关角色复核。'],
  ['解压之后，再跑一遍','原项目完成十个节点。解压后复验了服务、浏览器交互和审计记录。可打开市集，现场完成一笔模拟交易。']
];

// Position the seven archived tasks in two rows. All edges come from their frozen dependencies.
function taskGraph(tasks,e){
  const points={T1:[5,8],B1:[342,8],B2:[679,8],T3:[679,139],T4:[679,250],T5:[342,194],T6:[5,194]};
  const arrows=tasks.flatMap(t=>t.depends_on.map(from=>{
    const [sx,sy]=points[from],[tx,ty]=points[t.id];
    const line=sx===tx?`M${sx+248} ${sy+35}h38V${ty+35}H${tx+253}`:
      sx<tx?`M${sx+248} ${sy+35}H${tx-5}`:`M${sx} ${sy+35}h-44V${ty+35}H${tx+253}`;
    return `<path d="${line}" marker-end="url(#arrow)"/>`;
  })).join('');
  return `<svg class="case-graph" viewBox="0 0 980 330" role="img" aria-label="任务从商品发布到订单交接，回归测试和界面工作可并行完成，汇合后进行浏览器复验与归档">
    <defs><marker id="arrow" markerWidth="7" markerHeight="7" refX="6" refY="3.5" orient="auto"><path d="M0 0L7 3.5 0 7Z" fill="var(--secondary)"/></marker></defs>
    <g stroke="var(--secondary)" stroke-width="1.6" fill="none">${arrows}</g>
    ${tasks.map(t=>`<g transform="translate(${points[t.id].join(' ')})" class="${['T3','T4'].includes(t.id)?'parallel':''}"><rect width="248" height="70" rx="10"/>
      <text x="16" y="25" font-size="14">${e(t.id)}${['T3','T4'].includes(t.id)?'　可并行':''}</text>
      <text x="16" y="52" font-size="18" font-weight="600">${e(t.title)}</text></g>`).join('')}</svg>`;
}
const apiLabels={test_atomicity:'业务与审计同步回滚',test_buy:'下单与金额锁定',test_cancel:'取消后恢复可售',
  test_catalog:'初始商品清单',test_confirm:'买家确认收货',test_handover:'卖家交付',test_origin_and_paths:'请求来源和接口路径',
  test_parallel_buy:'并发下单防超卖',test_permissions:'操作权限',test_privacy:'订单隔离',test_publish:'发布商品',
  test_restart:'重启后数据一致',test_validation:'非法输入拦截'};
function page(d,i,e){
  const rows=items=>'<div class="case-list">'+items.map(([a,b])=>`<div><b>${e(a)}</b><span>${e(b)}</span></div>`).join('')+'</div>';
  const image='<img src="/exchange-preview.png" alt="闲置市集实跑界面，包含八件在售商品">';
  const checks=list=>'<div class="case-checks">'+list.map(x=>'<span>✓　'+e(x)+'</span>').join('')+'</div>';
  const content=[
    ()=>`<div class="case-cover"><div><h1>“${chapters[0][1]}”</h1><p>从一句需求，到可以发布、购买和交付商品的闲置市集。</p>
       ${rows([['本机 Codex',d.model+' · 中等推理'],['请求记录','需求对话 1 次，研发 '+d.requests+' 次'],['交付范围','桌面网页、Python 服务、SQLite']])}
       <small>合流 1.6 实跑节选 · 含人工修正和补证。回放不会调用模型。</small></div>${image}</div>`,
    ()=>'<p class="case-quote">'+e(d.reason)+'</p>'+rows([['WooCommerce 商品',d.decisions.listing],['WooCommerce 订单',d.decisions.restock],['W3C 表单',d.decisions.validation]]),
    ()=>rows(d.requirements.map(r=>[r.id+'　'+r.title,r.acceptance]))+'<small>冻结规格摘要　'+e(d.spec.slice(0,16))+'</small>',
    ()=>taskGraph(d.tasks,e),
    ()=>rows(d.controls.map((x,k)=>['控制项 0'+(k+1),x])),
    ()=>rows([['页面','index.html　·　style.css　·　app.js'],['交易服务','backend/server.py'],['回归测试','backend/checks.py'],['数据库标识','backend/instance.txt']]),
    ()=>checks(d.api.map(id=>(apiLabels[id]||'接口检查')+'　·　'+id)),
    ()=>checks(d.browser),
    ()=>rows([['产品范围','只核验桌面宽度下的交易流程。'],['工程证据','接口实测与浏览器复验均对应同一份源码。'],['尚未覆盖','真实身份认证、付款和物流。']]),
    ()=>`<div class="case-cover"><div>${rows([['后端验证',d.api.length+' 项通过'],['浏览器操作',d.browser.length+' 项通过'],['审计对账',d.audit+' 笔有效写入']])}
       <button type="button" data-shop class="case-primary">打开闲置市集 →</button>
       <p><a href="/api/showcase/download" download="Heliu-Market-Demo.zip">下载演示源码与实跑摘要 ↓</a></p>
       <small>提取版含原工程六个文件，另附启动脚本与摘要。<br>原封存包 SHA-256　${e(d.archive.slice(0,16))}…</small></div>${image}</div>`
  ][i]();
  const roles=d.roles.filter(r=>r.stage===nodes[i]);
  return `<article><small class="case-kicker">WB${String(i+1).padStart(2,'0')}　/　${e(d.stages[i]?.title||'交付复验')}${d.stages[i]?.attempt>1?'　·　第 '+d.stages[i].attempt+' 次通过':''}</small>
    ${i===0?'':`<h1>${chapters[i][0]}</h1><p>${chapters[i][1]}</p>`}
    ${roles.length?'<div class="case-roles">'+roles.map(r=>'<b>'+e(seats[r.role]||r.role)+'　'+e(r.agent)+'</b>').join('')+'</div>':''}
    ${content}</article>`;
}

export async function openShowcase(e){
  if(document.querySelector('.case-view'))return;
  const box=document.createElement('dialog');
  box.className='case-view';
  box.setAttribute('aria-label','二手交易平台实跑回放');
  box.innerHTML=`<header><b>合流　/　闲置市集</b><small>历史实跑回放</small><button data-shop>体验交付物 ↗</button><button data-exit>退出演示 ×</button></header>
    <section><nav aria-label="实跑节点"></nav><main>正在读取实跑记录…</main></section>
    <footer><button data-prev>← 上一步</button><span></span><button data-auto>自动播放</button><button data-next class="case-primary">下一步 →</button></footer>`;
  document.body.append(box);
  box.showModal();
  const q=s=>box.querySelector(s);
  let i=0,d,timer,shop=false,starting=false;
  function pause(){
    clearTimeout(timer);timer=null;
    q('[data-auto]').textContent='自动播放';
  }
  function show(n){
    if(!d||starting)return;
    clearTimeout(timer);
    i=Math.max(0,Math.min(9,n));shop=false;
    box.classList.remove('market-open');
    q('header small').textContent='历史实跑回放';
    q('header [data-shop]').textContent='体验交付物 ↗';
    q('nav').innerHTML=chapters.map((c,k)=>`<button data-index="${k}" ${k===i?'aria-current="step"':''}><small>${String(k+1).padStart(2,'0')}</small>${e(d.stages[k]?.title||'交付复验')}</button>`).join('');
    q('nav [aria-current]').scrollIntoView({block:'nearest'});
    q('main').innerHTML=page(d,i,e);q('main').scrollTop=0;
    q('footer span').textContent=(i+1)+' / 10　·　← → 切换节点';
    q('[data-prev]').disabled=i===0;
    q('[data-next]').textContent=i===9?'体验交付物 →':'下一步 →';
    if(i===9)pause();
    else if(timer)timer=setTimeout(()=>show(i+1),11000);
  }
  async function enter(){
    if(starting||!d)return;
    pause();starting=true;
    try{
      const res=await fetch('/api/showcase/reset',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'});
      if(!res.ok)throw Error();
      if(!box.open)return;
      shop=true;box.classList.add('market-open');
      q('header small').textContent='现场体验 · 独立临时数据库';
      q('header [data-shop]').textContent='返回回放';
      q('main').innerHTML=`<div class="case-help">用 Bob 下单，换 Alice 在「我的订单」交付，再换 Bob 收货。重新进入会清空演示交易。<button data-reset>重置市集</button></div>
        <iframe title="闲置市集交互演示" src="/market/index.html"></iframe>`;
    }catch{q('header small').textContent='市集未能启动，请重试';}
    finally{starting=false;}
  }
  box.addEventListener('close',()=>{pause();box.remove();},{once:true});
  box.addEventListener('keydown',evt=>{
    if(shop||!d||!['ArrowLeft','ArrowRight'].includes(evt.key))return;
    evt.preventDefault();pause();show(i+(evt.key==='ArrowLeft'?-1:1));
  });
  box.onclick=evt=>{
    const btn=evt.target.closest('button');if(!btn)return;
    if(btn.hasAttribute('data-exit')){box.close();return;}
    if(!d||starting)return;
    if(btn.hasAttribute('data-auto')){
      if(timer)pause();
      else{if(i===9)show(0);btn.textContent='暂停播放';timer=setTimeout(()=>show(i+1),11000);}
      return;
    }
    pause();
    if(btn.hasAttribute('data-reset'))return enter();
    if(btn.hasAttribute('data-shop'))return shop?show(i):enter();
    if(btn.hasAttribute('data-next'))return i===9?enter():show(i+1);
    if(btn.hasAttribute('data-prev'))return show(i-1);
    if(btn.dataset.index)show(Number(btn.dataset.index));
  };
  try{
    const r=await fetch('/api/showcase/story');
    if(!r.ok)throw Error();
    d=await r.json();if(box.open)show(0);
  }catch{q('main').textContent='无法核对实跑记录与演示源码，请使用完整的合流安装包。';}
}
