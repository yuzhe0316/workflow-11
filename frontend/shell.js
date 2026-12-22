import {createComposer} from './composer.js';
export const settingsViews = {
  services:'API 服务',agents:'Agent 接入',roles:'角色与小组',mcp:'MCP 工具',
  general:'通用',appearance:'外观',alerts:'通知',shortcuts:'快捷键',archives:'项目管理'
};
const sections=[
  ['模型与协作',[['services','flow'],['agents','terminal'],['roles','people'],['mcp','key']]],
  ['偏好设置',[['general','key'],['appearance','palette'],['alerts','bell'],['shortcuts','keyboard'],['archives','archive']]]
];
const defaults={
  nickname:'',theme:'light',accent:'blue',size:'normal',motion:true,typeface:'system',
  participation:'auto',review:'auto',requestLimit:50,sort:'recent',notifications:'always',
  sound:false,notifyFinish:true,notifyReview:true,sendKey:'enter',archived:[],pinned:[],projectNames:{}
};
const shortcuts=[
  ['快速查找项目与任务','Ctrl K'],['打开设置','Ctrl ,'],['新建对话','Ctrl N'],['回到首页','Ctrl Shift H'],
  ['协作台 · 打开或收起项目资料','Ctrl Alt I'],
  ['打开 Agent 接入','Ctrl Shift A'],['协作台','Ctrl 1'],['任务网络','Ctrl 2'],
  ['执行详情','Ctrl 3'],['交付中心','Ctrl 4'],['返回工作区 / 关闭弹窗','Esc']
];
const byId=id=>document.getElementById(id);
export const isSettings=name=>Object.hasOwn(settingsViews,name);

export function createShell({state,root,api,icon,escape:e,statusText,toast,date,renderSide,switchView,
                               launch,openFinder,manage,showNewRun,renderMarkdown,selectRun}){
  const pref={...defaults};
  let models=null, back='home', writing=Promise.resolve(), savingLimit=null;
  // A draft may outlive the settings page. Use the saved limit at send time.
  async function launchChat(payload){
    if(payload.request_limit==null){
      if(savingLimit && !(await savingLimit))throw Error('研发请求上限未保存，请在「设置 → 通用」核对后重试。');
      payload.request_limit=pref.requestLimit;
    }
    return launch(payload);
  }
  const composer=createComposer({state,root,icon,e,pref,launch:launchChat,switchView,renderMarkdown,selectRun,api,toast,renderSide,getModels:()=>models});
  const renderHome=composer.render;
  let audio;
  const system=matchMedia('(prefers-color-scheme: dark)');
  const apply=()=>{
    const doc=document.documentElement;
    doc.dataset.theme=pref.theme==='system'?(system.matches?'dark':'light'):pref.theme;
    doc.dataset.accent=pref.accent;
    doc.dataset.size=pref.size;
    doc.dataset.typeface=pref.typeface;
    doc.dataset.motion=pref.motion?'on':'off';
  };
  system.addEventListener('change',apply);
  async function load(){
    const [saved,services,history]=await Promise.allSettled([api('/api/settings/preferences'),api('/api/settings/models'),composer.load()]);
    if(history.status==='rejected')toast('对话列表暂时不可用。');
    if(saved.status==='fulfilled'){
      Object.assign(pref,saved.value);
      // Import the old per-origin preferences once. An empty saved list is intentional.
      const legacy={};
      try {
        if(pref.sidebarHidden===undefined&&localStorage.getItem('heliu.nav')==='hidden')legacy.sidebarHidden=true;
        const stars=JSON.parse(localStorage.getItem('heliu.favorites')||'[]');
        if(pref.agentFavorites===undefined&&Array.isArray(stars)&&stars.length){
          legacy.agentFavorites=stars.filter(id=>typeof id==='string'&&/^[a-zA-Z0-9_-]{1,100}$/.test(id)).slice(0,500);
        }
      } catch {}
      if(Object.keys(legacy).length)await save(legacy);
    } else toast('偏好设置暂时无法读取，将使用默认值。');
    if(services.status==='fulfilled')models=services.value;
    apply();
  }
  async function refreshServices(){
    models=await api('/api/settings/models');
    if(state.view==='home'){beforeSwitch('home');renderHome();}
  }
  function save(patch){
    const update=async()=>{
      const result=await api('/api/settings/preferences',{method:'POST',body:JSON.stringify(patch)});
      Object.assign(pref,result);
      apply();
      renderSide();
      return true;
    };
    writing=writing.then(update).catch(err=>{
      toast('设置保存失败，'+err.message);
      if(isSettings(state.view))renderPage();
      return false;
    });
    return writing;
  }
  function beforeSwitch(next){
    if(isSettings(next)&&!isSettings(state.view))back=state.view;
  }
  function goBack(){switchView(state.run&&back!=='home'?back:'home');}
  // 保留旧版本单独设置过的人工确认偏好。
  const defaultParticipation=()=>pref.participation==='auto'&&pref.review==='strict'?'guided':pref.participation;
  const options=(choices,active)=>Object.entries(choices).map(([v,text])=>`<option value="${v}" ${active===v?'selected':''}>${e(text)}</option>`).join('');
  const select=(key,choices)=>`<select data-pref="${key}">${options(choices,pref[key])}</select>`;
  const toggle=key=>`<input class="pref-toggle" type="checkbox" role="switch" data-pref="${key}" ${pref[key]?'checked':''}>`;
  const row=(title,note,control)=>`<label class="pref-row"><span><strong>${title}</strong>${note?`<small>${note}</small>`:''}</span>${control}</label>`;
  const group=(title,body)=>`<section class="pref-group"><h2>${title}</h2>${body}</section>`;
  const preferences={
    general:()=>group('个人偏好',
      row('称呼','仅用于首页问候，不会发送给模型。',`<input maxlength="24" data-pref="nickname" value="${e(pref.nickname)}" placeholder="可选">`)+
      row('项目排序','置顶的项目始终排在最前面。',select('sort',{recent:'最近更新',name:'项目名称'})))+
      group('新项目',
      row('执行方式','全自动会跳过人工确认。所有方式都保留自动检查，发送需求后沿用此设置。',
        `<select data-pref="participation">${options({auto:'全自动 · 跳过人工确认',guided:'关键节点由我确认',manual:'逐步推进'},defaultParticipation())}</select>`)+
      row('研发请求上限','每个新项目最多可向模型发起的请求次数，含重试，不含前期对话。达到上限后暂停。已有项目各版本共享原预算，可在协作台调整。',
        `<span class="pref-limit"><input type="number" data-pref="requestLimit" aria-label="新项目研发请求上限" value="${e(pref.requestLimit)}" min="1" max="1000" step="1" required>次</span>`)),
    appearance:()=>group('工作区',
      row('外观模式','选择浅色、深色或跟随系统。',select('theme',{light:'浅色',dark:'深色',system:'跟随系统'}))+
      row('强调色','调整选择控件和焦点颜色，保留品牌和任务状态色。',select('accent',{blue:'靛蓝',purple:'紫罗兰',amber:'琥珀'}))+
      row('界面间距','调整项目列表和设置项的疏密。',select('size',{compact:'紧凑',normal:'标准',large:'宽松'}))+
      row('界面字体','代码和标识符保留等宽字体。',select('typeface',{system:'系统默认',sans:'微软雅黑',serif:'宋体'}))+
      row('界面动效','关闭后减少过渡和动画。',toggle('motion'))),
    alerts:()=>group('项目提醒',
      row('通知方式','跟踪打开项目的状态。切换到其他应用时可接收系统通知。',select('notifications',{always:'始终提醒',background:'仅在后台',never:'关闭'}))+
      row('项目完成','完成交付时提醒。',toggle('notifyFinish'))+
      row('需要处理','等待审核、执行失败或阻塞时提醒。',toggle('notifyReview'))+
      row('提示音','提醒时播放短音效。',toggle('sound')))+
      `<div class="pref-buttons"><button data-notify="permission">启用系统通知</button><button data-notify="preview">测试提醒</button>
        <small id="notify-status">${notificationStatus()}</small></div>`,
    shortcuts:()=>group('需求输入',row('发送消息','Shift + Enter 始终换行。',select('sendKey',{modifier:'Ctrl + Enter',enter:'Enter'})))+
      group('工作台快捷键',`<input id="shortcut-filter" type="search" aria-label="搜索快捷键" placeholder="搜索命令或按键">`+
      shortcuts.map(([name,combo])=>`<div class="pref-row shortcut-row"><span>${name}</span><div>${combo.split(' ').map(k=>`<kbd>${k}</kbd>`).join('')}</div></div>`).join('')+'<p id="shortcut-empty" hidden>没有匹配的快捷键。</p>'),
    archives:()=>group('项目列表',projectRows(false))+group('已归档',projectRows(true))
  };
  const projectId=r=>r.lineage?.project||r.id;
  const projectName=r=>Object.hasOwn(pref.projectNames,projectId(r))?pref.projectNames[projectId(r)]:r.title||r.id;
  const family=r=>state.runs.filter(v=>projectId(v)===projectId(r)).map(v=>v.id);
  // Older preferences stored pins by run ID. Keep them when a project changes its default version.
  const pinKeys=()=>new Set([...pref.pinned,...state.runs.filter(r=>pref.pinned.includes(r.id)).map(projectId)]);
  function togglePin(r){
    const keys=new Set(pref.pinned), pinned=pinKeys().has(projectId(r));
    for(const id of family(r))keys.delete(id);
    if(pinned)keys.delete(projectId(r));else keys.add(projectId(r));
    return save({pinned:[...keys]});
  }
  function projectRows(archived){
    const items=state.runs.filter(r=>pref.archived.includes(r.id)===archived);
    const pins=pinKeys();
    return items.map(r=>`<div class="pref-row pref-project">
      <span><strong>${e(projectName(r))}${r.lineage?' · V'+r.lineage.number:''}</strong><small>${projectName(r)!==(r.title||r.id)?e(r.title||r.id)+' · ':''}${e(statusText(r.status))} · ${e(date(r.updated_at||r.created_at))}</small></span>
      <div>${!archived?`<button data-pin="${e(r.id)}">${pins.has(projectId(r))?'取消置顶':'置顶'}</button>`:''}
      <button data-archive="${e(r.id)}">${archived?'恢复':'归档'}</button></div></div>`).join('')||'<p class="pref-empty">'+(archived?'归档后，项目会从左侧列表隐藏，文件和记录仍会保留。':'暂无项目。')+'</p>';
  }
  function renderPage(){
    const name=state.view;
    if(!Object.hasOwn(preferences,name))return false;
    if(root.querySelector('.pref-page input:focus,.pref-page select:focus')&&
       root.firstElementChild?.dataset.section===name)return true;
    root.innerHTML=`<section class="pref-page" data-section="${name}"><header><h1>${settingsViews[name]}</h1><small>${name!=='archives'?'自动保存到本工作区':''}</small></header>${preferences[name]()}</section>`;
    const filter=byId('shortcut-filter');
    if(filter)filter.oninput=()=>{
      for(const item of root.querySelectorAll('.shortcut-row')){
        item.hidden=!item.textContent.toLowerCase().includes(filter.value.replace(/[ +]/g,'').toLowerCase());
      }
      byId('shortcut-empty').hidden=Boolean(root.querySelector('.shortcut-row:not([hidden])'));
    };
    return true;
  }

  function renderRail(){
    const settings=isSettings(state.view), home=state.view==='home';
    document.body.classList.toggle('in-settings',settings);
    document.body.classList.toggle('in-home',home);
    byId('rail-work').hidden=settings;
    byId('settings-footer').hidden=settings;
    byId('rail-preferences').hidden=!settings;
    byId('rail-sections').hidden=!state.run||home;
    if(settings){
      const nav=byId('rail-preferences');
      const html=`<button id="pref-back">${icon('back')}${state.run?'返回项目':'返回首页'}</button>`+
        sections.map(([label,items])=>`<div class="desk-label">${label}</div>`+items.map(([key,symbol])=>
        `<button data-view="${key}" ${state.view===key?'aria-current="page"':''}>${icon(symbol)}${settingsViews[key]}</button>`).join('')).join('');
      if(nav.dataset.page!==state.view){nav.innerHTML=html;nav.dataset.page=state.view;}
      byId('pref-back').innerHTML=icon('back')+(state.run?'返回项目':'返回首页');
      byId('pref-back').onclick=goBack;
    }
    const projects=new Map();
    for(const r of state.runs){
      if(pref.archived.includes(r.id))continue;
      const key=r.lineage?.project||r.id, previous=projects.get(key);
      if(!previous||r.lineage?.head===r.id)projects.set(key,r);
    }
    const rows=[...projects.values()];
    const pins=pinKeys();
    rows.sort((a,b)=>Number(pins.has(projectId(b)))-Number(pins.has(projectId(a)))||
      (pref.sort==='name'?projectName(a).localeCompare(projectName(b),'zh-CN'):0));
    composer.renderThreads();
    const list=byId('desk-recent');
    const html=rows.map(r=>`<div class="rail-project"><button type="button" data-recent="${e(r.id)}" ${state.busy?'disabled':''}
      ${state.run&&projectId(r)===projectId(state.run)?'aria-current="true"':''} title="${e(projectName(r))} · ${e(statusText(r.status))}">
      ${icon(pins.has(projectId(r))?'pin':'folder')}<span>${e(projectName(r))}</span>${r.lineage?.number>1?`<small>V${r.lineage.number}</small>`:''}
      <i class="${e(r.status)}" role="img" aria-label="${e(statusText(r.status))}"></i></button>
      <button type="button" data-project-more="${e(r.id)}" aria-label="${e(projectName(r))}的更多操作" title="更多操作"
        aria-haspopup="menu" aria-expanded="false" aria-controls="rail-menu">⋯</button></div>`).join('')||
      `<small>${state.loaded?'还没有项目':'正在读取…'}</small>`;
    if(list.dataset.rows!==html){
      const focused=list.contains(document.activeElement)?document.activeElement.dataset:null;
      list.innerHTML=html;list.dataset.rows=html;
      const active=focused?.projectMore||focused?.recent;
      if(active)list.querySelector(`[${focused.projectMore?'data-project-more':'data-recent'}="${CSS.escape(active)}"]`)?.focus({preventScroll:true});
    }
    if(settings||!list.querySelector('[data-project-more][aria-expanded=true]'))menu.hidePopover();
  }
  function notificationStatus(){
    if(!('Notification' in window))return '当前环境支持应用内提醒。';
    return {granted:'已允许系统通知',denied:'系统通知已关闭，仍可使用应用内提醒。',default:'系统通知尚未授权'}[Notification.permission];
  }
  function unlockAudio(){
    if(!window.AudioContext)return;
    audio??=new AudioContext();
    if(audio.state==='suspended')audio.resume().catch(()=>{});
  }
  function notify(text,preview=false){
    if(!preview&&(pref.notifications==='never'||(pref.notifications==='background'&&document.hasFocus())))return;
    if((preview||!document.hasFocus())&&window.Notification?.permission==='granted'){
      try{new Notification('合流',{body:text,silent:true});}catch{toast(text);}
    }else toast(text);
    if(pref.sound||preview){
      unlockAudio();
      if(!audio)return;
      const tone=audio.createOscillator(),gain=audio.createGain();
      tone.frequency.value=620;
      gain.gain.setValueAtTime(.065,audio.currentTime);
      gain.gain.exponentialRampToValueAtTime(.0001,audio.currentTime+.24);
      tone.connect(gain).connect(audio.destination);tone.start();tone.stop(audio.currentTime+.25);
    }
  }
  function observe(run,previous){
    if(!previous||run.id!==previous.id||run.status===previous.status)return;
    if((run.status==='completed'&&pref.notifyFinish)||
       (['failed','waiting_human','blocked'].includes(run.status)&&pref.notifyReview))
      notify((run.title||'当前项目')+' · '+statusText(run.status));
  }
  byId('rail-search').onclick=openFinder;
  byId('rail-manage').onclick=()=>switchView('archives');
  const recent=byId('desk-recent');
  const menu=document.createElement('div'), dialog=document.createElement('dialog');
  menu.id='rail-menu';
  menu.popover='auto';
  menu.setAttribute('role','menu');
  dialog.id='rail-dialog';
  dialog.className='dialog';
  dialog.setAttribute('aria-labelledby','rail-dialog-title');
  document.body.append(menu,dialog);
  function openMenu(row,event){
    const button=row.querySelector('[data-project-more]');
    const r=state.runs.find(item=>item.id===button.dataset.projectMore);
    if(!r)return;
    menu.hidePopover();
    menu.setAttribute('aria-label',projectName(r)+'的操作');
    menu.innerHTML=[
      ['pin','pin',pinKeys().has(projectId(r))?'取消置顶':'置顶项目'],
      ['alias','new','修改侧栏别名'],['archive','archive','归档项目']
    ].map(([action,symbol,label])=>`<button type="button" role="menuitem" tabindex="-1" data-rail-action="${action}">${icon(symbol)}${label}</button>`).join('');
    menu.onbeforetoggle=ev=>button.setAttribute('aria-expanded',String(ev.newState==='open'));
    menu.onclick=async ev=>{
      const action=ev.target.closest('button')?.dataset.railAction;
      if(!action)return;
      menu.hidePopover();
      button.focus({preventScroll:true});
      if(action==='pin'){
        await togglePin(r);
        recent.querySelector(`[data-project-more="${CSS.escape(r.id)}"]`)?.focus();
      }else editProject(r,action);
    };
    menu.showPopover();
    const rect=button.getBoundingClientRect(), point=event.type==='contextmenu'&&event.clientX;
    menu.style.left=Math.max(8,Math.min(point?event.clientX:rect.left,innerWidth-menu.offsetWidth-8))+'px';
    menu.style.top=Math.max(8,Math.min(point?event.clientY:rect.bottom,innerHeight-menu.offsetHeight-8))+'px';
    menu.firstElementChild.focus({preventScroll:true});
  }
  recent.addEventListener('contextmenu',ev=>{
    const row=ev.target.closest('.rail-project');
    if(row){ev.preventDefault();openMenu(row,ev);}
  });
  // The native popover dismisses on pointerup before the opener's click event.
  let dismissButton;
  recent.addEventListener('pointerdown',ev=>{
    dismissButton=ev.target.closest('[data-project-more][aria-expanded=true]');
  });
  recent.addEventListener('click',ev=>{
    const button=ev.target.closest('[data-project-more]');
    if(button&&(!ev.detail||button!==dismissButton))openMenu(button.parentElement,ev);
    dismissButton=null;
  });
  recent.addEventListener('keydown',ev=>{
    const row=ev.target.closest('.rail-project');
    if(row&&((ev.shiftKey&&ev.key==='F10')||ev.key==='ContextMenu'||(ev.key==='ArrowDown'&&ev.target.dataset.projectMore))){
      ev.preventDefault();
      openMenu(row,ev);
    }
  });
  menu.onkeydown=ev=>{
    const items=[...menu.children], i=items.indexOf(document.activeElement);
    if(ev.key==='Escape'||ev.key==='Tab'){
      if(ev.key==='Escape')ev.preventDefault();
      recent.querySelector('[data-project-more][aria-expanded=true]')?.focus({preventScroll:true});
      menu.hidePopover();
      return;
    }
    const index={ArrowDown:i+1,ArrowUp:i-1,Home:0,End:items.length-1}[ev.key];
    if(typeof index==='number'){
      ev.preventDefault();
      items[(index+items.length)%items.length].focus();
    }
  };
  byId('rail-work').addEventListener('scroll',()=>menu.hidePopover());
  window.addEventListener('resize',()=>menu.hidePopover());
  function editProject(r,action){
    const alias=action==='alias', id=projectId(r);
    const members=family(r).filter(k=>!pref.archived.includes(k));
    dialog.innerHTML=`<form><header class="dialog-header"><h2 id="rail-dialog-title">${alias?'修改侧栏别名':'归档项目'}</h2></header>
      ${alias?`<label for="rail-alias">侧栏别名</label>
        <input id="rail-alias" maxlength="60" autocomplete="off" placeholder="${e(r.title||r.id)}">
        <p>仅在本工作区的侧栏和项目管理中显示。留空恢复原名。</p>`:
        `<p>从侧栏隐藏「${e(projectName(r))}」${members.length>1?'的 '+members.length+' 个版本':''}？运行记录与文件都会保留，可在「设置 → 项目管理」恢复。</p>`}
      <p role="alert" hidden></p>
      <footer class="dialog-actions"><button class="button button-secondary" type="button">取消</button>
      <button class="button" type="submit">${alias?'保存':'确认归档'}</button></footer></form>`;
    const input=byId('rail-alias'), form=dialog.querySelector('form');
    if(input)input.value=projectName(r);
    const cancel=form.querySelector('[type=button]');
    cancel.onclick=()=>dialog.close();
    dialog.showModal();
    if(input)input.select();else cancel.focus();
    form.onsubmit=async ev=>{
      ev.preventDefault();
      let patch;
      if(alias){
        const name=input.value.trim(), names={...pref.projectNames};
        if(!name||name===r.title)delete names[id];else names[id]=name;
        patch={projectNames:names};
      }else patch={archived:[...new Set([...pref.archived,...members])]};
      const submit=form.querySelector('[type=submit]');
      submit.disabled=cancel.disabled=true;
      const ok=await save(patch);
      if(dialog.firstChild!==form)return;
      if(ok){
        dialog.close();
        (alias?recent.querySelector(`[data-project-more="${CSS.escape(r.id)}"]`):byId('rail-manage'))?.focus({preventScroll:true});
      }else{
        submit.disabled=cancel.disabled=false;
        const error=form.querySelector('[role=alert]');
        error.hidden=false;
        error.textContent='未能保存，请检查输入或稍后重试。';
      }
    };
  }
  root.addEventListener('change',async event=>{
    const field=event.target,key=field.dataset.pref;
    if(!key)return;
    if(key==='requestLimit'){
      if(!field.validity.valid){
        field.value=pref.requestLimit;
        toast('请输入 1 至 1000 之间的整数，已保留原上限。');
        return;
      }
      const pending=save({requestLimit:field.valueAsNumber});
      savingLimit=pending;
      const saved=await pending;
      if(savingLimit===pending){
        savingLimit=null;
        if(!saved)field.value=pref.requestLimit;
      }
      return;
    }
    const value=field.type==='checkbox'?field.checked:field.value.trim();
    if(key==='sound'&&value)unlockAudio();
    if(key==='nickname')field.value=value;
    await save(key==='participation'?{participation:value,review:value==='guided'?'strict':'auto'}:{[key]:value});
  });
  root.addEventListener('click',async event=>{
    const button=event.target.closest('button');
    if(!button)return;
    const {notify:action,pin,archive}=button.dataset;
    if(action==='preview')notify('这是一条测试提醒。',true);
    if(action==='permission'){
      try{if('Notification' in window)await Notification.requestPermission();}catch{toast('请在系统设置中允许通知。');}
      if(byId('notify-status'))byId('notify-status').textContent=notificationStatus();
    }
    if(pin||archive){
      const row=state.runs.find(r=>r.id===(pin||archive));
      if(!row)return;
      button.disabled=true;
      const archived=pref.archived.includes(archive)?pref.archived.filter(k=>k!==archive):[...pref.archived,archive];
      const saved=await (pin?togglePin(row):save({archived}));
      if(saved&&state.view==='archives')renderPage();
    }
  });
  document.addEventListener('keydown',ev=>{
    if(ev.defaultPrevented||ev.isComposing||document.querySelector('dialog[open]'))return;
    if(ev.key==='Escape'&&isSettings(state.view)){ev.preventDefault();goBack();return;}
    if(!(ev.ctrlKey||ev.metaKey)||ev.altKey)return;
    const command=(ev.shiftKey?'shift+':'')+ev.key.toLowerCase();
    const map={',':'services','shift+a':'agents','shift+h':'home',1:'team',2:'dag',3:'workflow',4:'delivery'};
    if(command==='n'){ev.preventDefault();showNewRun();return;}
    if(!Object.hasOwn(map,command))return;
    ev.preventDefault();
    if(!state.run&&/^[1-4]$/.test(command)){manage();return;}
    switchView(map[command]);
  });
  return {load,save,defaultParticipation,refreshServices,renderRail,renderPage,renderHome,beforeSwitch,observe,pref,
    begin:composer.begin,connected:composer.connected};
}
