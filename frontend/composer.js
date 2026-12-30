import {modelChoices, modelLabel, presetFor} from './provider-presets.js';

import {effortLabel} from './insights.js';
import {attachmentButtons,mountAttachments} from './attachments.js';

export const fullWarning = '完全访问允许 Codex 在本机执行命令、联网和改写项目外文件，可能影响其他项目和个人数据。仅在信任本次需求和工程内容时继续。本次授权只用于当前项目的开发阶段，应用重启后失效。确认开启？';

// The service key never reaches this page. A choice belongs to this conversation only.
const isCodex=s=>s.id==='@codex'||(s.transport==='cli'&&
  (s.native==null?/^native-codex-[0-9a-f]{16}$/.test(s.driver):s.native==='codex'));
const matchesRoute=(service,id)=>service.id===id||service.aliases?.includes(id);
function routes(models) {
  if (!models || models.offline) return [];
  const list = models.services.filter(s=>s.enabled && (s.transport!=='cli' ||
    models.drivers.some(d=>d.id===s.driver)));
  const preferCodex=models.codex?.available && models.codex.models.includes('gpt-6.3-astra');
  const preferredCli=list.find(s=>isCodex(s)&&s.model==='gpt-6.3-astra');
  if (models.base.mode==='deepseek') {
    list.push({id:'@base',name:'DeepSeek',model:models.base.model,url:'https://api.deepseek.com',protocol:'openai'});
  }
  if (models.codex?.available && models.codex.models.some(id=>id!=='default')) {
    const choices=models.codex.models;
    list.unshift({id:'@codex',name:'Codex',transport:'cli',url:'',model:preferCodex?'gpt-6.3-astra':choices[0]});
  }
  // Keep an unavailable explicit default unselected until the user chooses another route.
  const primary = models.default || (preferCodex?preferredCli?.id||'@codex':models.base.mode==='deepseek'?'@base':null);
  return list.map(service=>({
    service, primary:service.id===primary,
    choices:service.id==='@codex'?models.codex.models:service.transport==='cli'?[service.model]:modelChoices(service),
  })).sort((a,b)=>Number(b.primary)-Number(a.primary));
}

// A single model can have several registered role mappings and an independent
// native route. Keep the actual IDs available to the permission selector.
function modelMenu(groups,chosen){
  const menu=[];
  let codex;
  for(const {service,choices} of groups){
    const native=isCodex(service);
    let group=native&&codex;
    if(!group){
      group={name:native?'Codex':service.name,items:new Map()};
      menu.push(group);
      if(native)codex=group;
    }
    // Preserve a project's private deployment even when the HTTP default changes.
    if(chosen?.service_id===service.id&&service.transport==='http'&&!choices.includes(chosen.model))
      choices.push(chosen.model);
    for(const model of choices){
      if(!group.items.has(model))group.items.set(model,[]);
      group.items.get(model).push(service);
    }
  }
  return menu;
}

export function createComposer({state,root,icon,e,pref,launch,switchView,getModels,renderMarkdown,selectRun,api,toast,renderSide}) {
  const empty=()=>({draft:'',rows:[],choice:null,source:null,error:'',effort:'high',access:'project',codexChoices:new Map(),attachments:[]});
  const connected=()=>routes(getModels()).length>0 || !!getModels()?.custom_ready;
  let chat=empty(), sending=false, restoring=0, recent=[];
  async function load(){
    recent=(await api('/api/chat')).threads;
  }
  async function begin(run,id){
    if(sending||state.busy)return;
    const turn=++restoring;
    const next=empty();
    if(run||id){
      try{
        const saved=await api('/api/chat?'+(run?'project='+encodeURIComponent(run.id):'chat_id='+encodeURIComponent(id)));
        if(turn!==restoring||sending||state.busy)return;
        Object.assign(next,saved);
      }catch(err){toast(err.message);return;}
    }
    if(run){
      next.source={id:run.id,title:run.title,number:run.lineage?.number,budget:run.lineage?run.budget:null};
      next.source.artifacts=(run.artifacts||[]).map(f=>{
        const phase=run.phases?.find(p=>p.id===f.node);
        return {id:f.id,node:f.node,name:f.filename||f.title||f.id,code:phase?.code||f.node,
          label:[phase?.code,phase?.label||f.node].filter(Boolean).join(' · ')};
      });
      if(run.reasoning)next.effort=run.reasoning;
      if(run.permission==='structured')next.access='structured';
      if(!next.choice&&run.service_id)next.choice={service_id:run.service_id,model:run.model};
    }
    chat=next;
    switchView('home');
    root.querySelector('#home-idea')?.focus();
  }
  function renderThreads(){
    const area=document.getElementById('chat-recent');
    const html=recent.map(r=>`<div><button data-open-chat="${e(r.id)}" ${state.busy?'disabled':''}
      ${chat.id===r.id&&state.view==='home'?'aria-current="true"':''} title="${e(r.title)}">${icon('chat')}<span>${e(r.title)}</span></button>
      <button data-remove-chat="${e(r.id)}" aria-label="删除对话" title="删除对话" ${state.busy?'disabled':''}>×</button></div>`).join('');
    area.hidden=!html;
    if(area.dataset.rows!==html){area.innerHTML='<div class="desk-label">对话</div>'+html;area.dataset.rows=html;}
  }
  document.getElementById('chat-recent').onclick=async event=>{
    const btn=event.target.closest('button');
    if(!btn||state.busy||sending)return;
    const {openChat,removeChat}=btn.dataset;
    if(openChat)return begin(null,openChat);
    if(!removeChat||!confirm('删除这段对话？删除后无法恢复。'))return;
    try{
      await api('/api/chat?chat_id='+encodeURIComponent(removeChat),{method:'DELETE'});
      recent=recent.filter(r=>r.id!==removeChat);
      if(chat.id===removeChat)begin();
      else renderThreads();
    }catch(err){toast(err.message);}
  };
  function render(){
    const models=getModels(), groups=routes(models), flat=[];
    const home=!chat.rows.length&&!sending;
    const active=groups.find(g=>g.primary)||(!models?.default&&groups.length===1?groups[0]:null);
    const chosen=chat.choice;
    const byRole=!!models?.custom_ready&&!models.default&&!active&&!chosen;
    const target=chosen||(active&&{service_id:active.service.id,model:active.service.model});
    let selection='';
    const options=modelMenu(groups,chosen).map(({name,items})=>{
      const entries=Array.from(items,([model,services])=>{
        const selected=target?.model===model&&services.some(s=>matchesRoute(s,target.service_id));
        const id=flat.push({name,model,services})-1;
        if(selected)selection=String(id);
        return `<option value="${id}" ${selected?'selected':''}>${e(modelLabel(model))}</option>`;
      }).join('');
      return `<optgroup label="${e(name)}">${entries}</optgroup>`;
    }).join('');
    const greet=pref.nickname?e(pref.nickname)+'，':'';
    const source=chat.source;
    const disabled=sending?'disabled':'';
    const canPick=flat.length>0;
    const composer=`<form id="home-compose" aria-busy="${sending}">
        <div class="attach-area" hidden><div class="attach-items"></div><div role="status"></div></div>
        <textarea rows="3" aria-label="发送给合流" id="home-idea" maxlength="5000" ${disabled}
          placeholder="${source?'继续提问，或说说想改哪里…':home?'描述你的想法，或直接说想做什么…':'继续聊聊…'}">${e(sending?'':chat.draft)}</textarea>
        <div class="compose-actions">
          ${attachmentButtons(source,disabled)}
          ${canPick?`<label class="chat-model" title="本次对话和项目使用的模型">
            <span data-model-mark></span><span data-model-caption></span>
            <svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor"><path d="M4 6l4 4 4-4"/></svg>
            <select aria-label="本次使用的模型" id="chat-model" ${disabled}>
              <option value="" ${byRole?'':'disabled'}>${byRole?'按角色分配':'选择模型'}</option>${options}
            </select></label>`:
            `<button type="button" data-tool-view="services" class="home-model" ${disabled}>${icon('flow')} ${byRole?'按角色分配':'接入模型'}</button>`}
          <label class="run-setting" data-effort hidden>推理 <select id="run-effort" aria-label="推理强度" ${disabled}></select></label>
          <label class="run-setting" data-access hidden><select id="run-access" aria-label="Codex 调用方式与工具权限" ${disabled}></select></label>
          <button type="submit" class="compose-next" aria-label="发送" title="发送" disabled>${icon('up')}</button>
        </div>
      </form>

      <div class="home-foot"><span id="home-hint"></span><small>${pref.sendKey==='enter'?'Enter':'Ctrl + Enter'} 发送</small></div>
      ${chat.error?`<p class="compose-error" role="alert">${e(chat.error)}</p>`:''}`;
    const message=({role,text,model,attachments})=>role==='user'?
        `<div class="chat-question">${e(text)}${attachments?.length?`<small class="sent-files">${icon('doc')}${e(attachments.map(f=>f.name).join('、'))}</small>`:''}</div>`:
        `<article class="chat-reply"><small>合流${model?' · '+e(modelLabel(model)):''}</small>${renderMarkdown(text)}</article>`;
    root.innerHTML=`<section class="home-center ${home?'':'chat-active'}" aria-labelledby="home-title">
      <div class="home-launch">
        ${home?`<div class="home-mark" aria-hidden="true">${document.querySelector('.merge-logo').outerHTML}</div>`:''}
        <h1 id="home-title">${source?e(source.title):home?greet+'想做什么？':'与合流对话'}</h1>
        ${source?`<button type="button" data-chat-return>返回${source.number?' V'+source.number:'原项目'} ↗</button>`:''}
        ${source?.budget?`<small class="version-context">基于 V${source.number} 继续 · 开发时另存新版，原版保留 · 剩余 ${source.budget.remaining} 次研发请求</small>`:''}
        ${!home?`<div class="chat-log" role="log">${chat.rows.map(message).join('')}
          ${sending?message({role:'user',text:chat.draft,attachments:chat.attachments})+'<p role="status">合流正在回复…</p>':''}</div>`:''}
        <div class="chat-controls">${composer}</div>
      </div></section>`;
    const form=root.querySelector('#home-compose'), input=form.querySelector('textarea');
    const select=form.querySelector('#chat-model'),send=form.querySelector('.compose-next');
    const back=root.querySelector('[data-chat-return]');
    if(back){back.disabled=sending;back.onclick=()=>selectRun(source.id);}
    if(select)select.value=selection;
    const item=()=>select?.value?flat[Number(select.value)]:null;
    function current(){
      const row=item();
      if(!row)return null;
      const {services,model,name}=row;
      const wanted=chat.choice?.model===model?chat.choice.service_id:null;
      const service=services.find(s=>matchesRoute(s,wanted))||services.find(s=>s.id!=='@codex')||services[0];
      return {service_id:service.id,model,service,name};
    }
    const effort=form.querySelector('#run-effort'), access=form.querySelector('#run-access');
    access.onchange=()=>{
      const row=item();
      const service=row.services.find(s=>'service:'+s.id===access.value);
      if(!service)chat.access=access.value;
      chat.choice={service_id:service?.id||'@codex',model:row.model};
      chat.codexChoices.set(row.model,{...chat.choice,access:chat.access});
      refresh();
    };
    effort.onchange=()=>{chat.effort=effort.value;refresh();};
    function refresh(){
      const picked=current(), codex=picked?.service_id==='@codex';
      refs?.hint();
      const levels=codex?models.codex.efforts[picked.model]||[]:[];
      form.querySelector('[data-effort]').hidden=!levels.length;
      const native=picked&&isCodex(picked.service);
      const modes=native?item().services:[];
      const canUseNative=modes.some(s=>s.id==='@codex');
      form.querySelector('[data-access]').hidden=!canUseNative&&modes.length<2;
      const registered=modes.filter(s=>s.id!=='@codex');
      access.innerHTML=registered.map(s=>
        `<option value="service:${e(s.id)}">${registered.length===1?'按服务配置':'按服务 · '+e(s.name)}</option>`
      ).join('')+(canUseNative?`<option value="structured">仅回复</option><option value="project">项目读写</option>
        ${models.codex.desktop?'<option value="full">完全访问</option>':''}`:'');
      if(native)access.value=codex?chat.access:'service:'+picked.service_id;
      effort.innerHTML=levels.map(k=>`<option value="${e(k)}">${effortLabel(k)}</option>`).join('');
      if(levels.includes(chat.effort))effort.value=chat.effort;

      const hint=root.querySelector('#home-hint');
      hint.textContent=codex?(access.value==='full'?'完全访问可改写项目外文件，发送前需确认。':
        '全部研发角色使用 Codex。'+(effort.value==='ultra'?'Ultra 可能额外委派任务，消耗更多额度。':'按 CLI 回合计数，可能消耗模型额度。')):models?.offline?'当前已强制离线，请启用模型服务。':
        !picked&&chosen?'原对话的模型不可用，请重新选择或检查「API 服务」。':
        !picked&&models?.default&&!active?'默认服务不可用，请重新选择或检查「API 服务」。':
        !connected()?'发送前请先接入模型，设置期间会保留输入。':
        !picked&&!byRole?'请选择本次使用的模型。':
        native?'沿用「'+picked.service.name+'」的角色配置，调用可能计费。'+(canUseNative?'发截图请将权限切换到「仅回复」或「项目读写」。':''):
        '发送将调用模型，开发可能多次计费。'+(models.roles.some(r=>r.service)?'独立分配的角色沿用原服务。':'');
      if(!select)return;
      const preset=picked&&presetFor(picked.service);
      form.querySelector('[data-model-mark]').innerHTML=preset?.icon?
        `<svg width="17" height="17"><use href="/provider-icons.svg#${e(preset.icon)}"></use></svg>`:icon('flow');
      form.querySelector('[data-model-caption]').textContent=picked?
        picked.name+' · '+modelLabel(picked.model).split('  ·  ')[0]:byRole?'按角色分配':'选择模型';
      select.title=picked?picked.service.name+' · '+picked.model+'（仅本次）':'选择模型';
    }
    if(select)select.onchange=()=>{
      const row=item();
      const remembered=row&&chat.codexChoices.get(row.model);
      if(remembered&&row.services.some(s=>matchesRoute(s,remembered.service_id))){
        chat.choice=remembered;
        chat.access=remembered.access;
      }
      const selected=current();
      chat.choice=selected?{service_id:selected.service_id,model:selected.model}:null;
      refresh();input.focus();
    };
    let refs;
    function resize(){
      input.style.height='auto';
      input.style.height=Math.min(innerHeight*.28,input.scrollHeight+4)+'px';
      send.disabled=sending||!input.value.trim()||!!refs?.blocked();
    }
    if(!sending)refs=mountAttachments({form,chat,e,icon,api,update:resize,model:current});
    refs?.paint();
    refresh();
    input.oninput=()=>{chat.draft=input.value;resize();};
    resize();
    input.onkeydown=event=>{
      if(event.isComposing||event.keyCode===229||event.key!=='Enter'||event.shiftKey||event.altKey)return;
      if(pref.sendKey==='enter'||event.ctrlKey||event.metaKey){event.preventDefault();if(!send.disabled)form.requestSubmit();}
    };
    form.onsubmit=event=>{event.preventDefault();submit();};
    async function submit(){
      const message=input.value.trim(), pick=current();
      if(!message||sending||state.busy||refs?.blocked())return;
      chat.draft=input.value;
      if(!connected()){switchView('services');return;}
      if(!pick&&!byRole){select?.focus();try{select?.showPicker?.();}catch{/* Native picker opens on click. */}return;}
      const route=pick?{service_id:pick.service_id,model:pick.model}:{};
      if(route.service_id==='@codex'){
        Object.assign(route,{permission:access.value,reasoning:effort.value});
        if(access.value==='full'){
          if(!window.confirm(fullWarning))return;
          route.confirm_full=true;
        }
      }
      if(source?.budget)route.request_limit=source.budget.limit;
      chat.error='';sending=true;
      const payload={message,...route,chat_id:chat.id||'',offset:chat.rows.length,source_id:source?.id||''};
      if(chat.attachments.length)payload.attachments=chat.attachments.map(({name,kind,data,text})=>({name,kind,data,text}));
      render();
      try{
        const result=await launch(payload);
        const attachments=chat.attachments.map(({name,kind})=>({name,kind}));
        chat.rows.push({role:'user',text:message,attachments},{role:'assistant',text:result.answer,model:result.model});
        chat.attachments=[];
        chat.draft='';
        if(pick)chat.choice=route;
        recent=recent.filter(r=>r.id!==result.thread.id);
        if(result.run)chat=empty();
        else{
          chat.id=result.thread.id;
          if(!source)recent.unshift(result.thread);
        }
        renderSide();
      }catch(error){chat.error=error.message;}
      finally{
        sending=false;
        if(state.view==='home'){
          render();root.querySelector('#home-idea')?.focus({preventScroll:true});
        }
      }
    };
    if(!home)root.querySelector('.chat-log').scrollTop=root.querySelector('.chat-log').scrollHeight;
  }
  return {render,begin,connected,load,renderThreads};
}
