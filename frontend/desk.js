// The inspector reads the displayed snapshot only. File opening uses the original node viewer.
export function createDesk(root,icon,e){
  const toggle=document.getElementById('context-toggle');
  const desktop=matchMedia('(min-width:1024px)');
  const panel=document.createElement('aside');
  panel.id='project-context';
  panel.setAttribute('aria-label','项目资料');
  panel.innerHTML=`
    <div role="separator" aria-orientation="vertical" tabindex="0" aria-label="调整项目资料宽度" title="拖动调整宽度，双击还原"></div>
    <header><strong>项目资料</strong><button aria-label="收起项目资料" data-close-context>×</button></header>
    <div class="context-tabs">
      <button data-panel="node">当前节点</button><button data-panel="files">全部产物</button>
    </div>
    <section class="context-current"></section>
    <section class="context-files">
      <label>${icon('zoom')}<input type="search" placeholder="搜索产物或节点" aria-label="搜索产物或节点"></label>
      <div class="context-list"></div>
    </section>`;
  const get=selector=>panel.querySelector(selector);
  const current=get('.context-current'), files=get('.context-files'), search=get('input');
  const list=get('.context-list'), grip=get('[role=separator]');
  const remember=(key,value)=>{try{localStorage.setItem('heliu.context.'+key,value)}catch{}};
  const read=key=>{try{return localStorage.getItem('heliu.context.'+key)}catch{return null}};
  let enabled=read('open')==='1',width=Number(read('width'))||320;
  let mode='node',viewKey,phase,anchor,evidence,steps,restoreSearch=false,lastFiles='';
  const resize=()=>{
    if(panel.hidden||!panel.isConnected)return;
    const rail=parseFloat(getComputedStyle(root.parentElement).paddingLeft);
    const max=Math.max(276,Math.min(480,document.documentElement.clientWidth-rail-580));
    const actual=Math.max(276,Math.min(width,Math.floor(max)));
    root.style.setProperty('--context-width',actual+'px');
    for(const [k,v] of Object.entries({min:276,max:Math.floor(max),now:actual}))grip.setAttribute('aria-value'+k,v);
  };
  const setWidth=v=>{width=Math.min(Number(grip.ariaValueMax),Math.max(276,v));resize();};
  grip.onpointerdown=ev=>{if(ev.button===0){grip.setPointerCapture(ev.pointerId);ev.preventDefault();}};
  grip.onpointermove=ev=>{if(grip.hasPointerCapture(ev.pointerId))setWidth(document.documentElement.clientWidth-ev.clientX);};
  grip.onlostpointercapture=()=>remember('width',width);
  grip.ondblclick=()=>{setWidth(320);remember('width',width);};
  grip.onkeydown=ev=>{
    if(!['ArrowLeft','ArrowRight','Home','End'].includes(ev.key))return;
    ev.preventDefault();
    setWidth(({Home:276,End:480})[ev.key]??Number(grip.ariaValueNow)+(ev.key==='ArrowLeft'?16:-16));
    remember('width',width);
  };
  function select(tab){
    mode=tab;
    for(const b of panel.querySelectorAll('[data-panel]'))b.setAttribute('aria-pressed',String(b.dataset.panel===mode));
    current.hidden=mode!=='node'; files.hidden=mode!=='files';
  }
  for(const b of panel.querySelectorAll('[data-panel]'))b.onclick=()=>select(b.dataset.panel);
  function show(){
    if(!anchor?.isConnected)return;
    const open=enabled&&desktop.matches;
    toggle.setAttribute('aria-expanded',String(open));
    root.classList.toggle('with-context',open);
    panel.hidden=!open;
    if(open)current.append(evidence);
    else anchor.after(evidence);
    resize();
  }
  function change(value){
    enabled=value;remember('open',value?'1':'0');show();
    if(!value)toggle.focus({preventScroll:true});
  }
  toggle.onclick=()=>change(!enabled);
  get('[data-close-context]').onclick=()=>change(false);
  desktop.addEventListener('change',show);
  window.addEventListener('resize',resize);
  new ResizeObserver(resize).observe(root.parentElement);
  document.addEventListener('keydown',ev=>{
    if(toggle.hidden||!desktop.matches||ev.defaultPrevented||document.querySelector('dialog[open]'))return;
    if(ev.ctrlKey&&ev.altKey&&ev.code==='KeyI'){ev.preventDefault();change(!enabled);}
    else if(ev.key==='Escape'&&enabled&&panel.contains(ev.target)&&!search.value)change(false);
  });
  function filter(){
    const term=search.value.trim().toLowerCase();
    let found=0;
    for(const group of list.querySelectorAll('section')){
      const match=group.querySelector('h4').textContent.toLowerCase().includes(term);
      let count=0;
      for(const item of group.querySelectorAll('button')){
        item.hidden=!match&&!item.textContent.toLowerCase().includes(term);
        if(!item.hidden)count++;
      }
      group.hidden=!count;found+=count;
    }
    list.querySelector('p').hidden=!!found;
  }
  search.oninput=filter;
  function updateSteps(){
    const range=steps.scrollWidth-steps.clientWidth;
    for(const b of root.querySelectorAll('[data-step-scroll]')){
      b.hidden=range<2;
      b.disabled=Number(b.dataset.stepScroll)<0?steps.scrollLeft<1:steps.scrollLeft>=range-1;
    }
  }
  const observer=new ResizeObserver(()=>{
    if(!steps?.isConnected)return;
    const active=steps.querySelector('[aria-current]');
    if(active&&steps.scrollWidth>steps.clientWidth){
      const a=active.getBoundingClientRect(),s=steps.getBoundingClientRect();
      if(a.left<s.left||a.right>s.right)steps.scrollLeft+=a.left-s.left-(s.width-a.width)/2;
    }
    updateSteps();
  });
  return {
    beforeRender(crew){
      observer.disconnect();
      toggle.hidden=!crew;
      restoreSearch=document.activeElement===search;
      root.classList.remove('with-context');
      if(!crew){panel.remove();viewKey=null;current.replaceChildren();list.replaceChildren();lastFiles='';}
    },
    mount(run,key){
      steps=root.querySelector('.crew-steps');
      anchor=root.querySelector('.crew-stage');
      evidence=root.querySelector('.crew-evidence');
      const active=steps.querySelector('[aria-current]');
      if(viewKey!==key){
        search.value='';select('node');files.scrollTop=0;phase=null;
      }
      if(phase!==active.dataset.teamPhase)current.scrollTop=0;
      viewKey=key;phase=active.dataset.teamPhase;
      const heading=document.createElement('h3');
      heading.textContent=active.querySelector('small').textContent+'  '+active.querySelector('strong').textContent;
      current.replaceChildren(heading);
      const groups=run.phases.map(p=>{
        const items=(run.artifacts||[]).filter(f=>f.node===p.id);
        if(!items.length)return '';
        return `<section><h4>${e(p.code)}　${e(p.label)}</h4>${items.map(f=>`<button data-peek-node="${e(p.id)}" data-peek-file="${e(f.id)}" ${run.replay?'disabled':''}>
          ${icon('doc')}<span>${e(f.title||f.filename)}<small>${e(f.filename||f.kind)}</small></span></button>`).join('')}</section>`;
      }).join('');
      const html=groups+'<p>'+(groups?'未找到匹配的产物':'本次运行还没有产物')+'</p>';
      if(lastFiles!==html){list.innerHTML=html;lastFiles=html;}
      filter();
      root.append(panel);
      show();
      if(restoreSearch&&!panel.hidden&&!files.hidden)search.focus({preventScroll:true});
      for(const b of root.querySelectorAll('[data-step-scroll]'))b.onclick=()=>steps.scrollBy({left:Number(b.dataset.stepScroll)*steps.clientWidth*.7});
      steps.onscroll=updateSteps;
      observer.observe(steps);
    }
  };
}
