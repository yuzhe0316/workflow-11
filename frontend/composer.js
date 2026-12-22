import {modelChoices, modelLabel, presetFor} from './provider-presets.js';

import {effortLabel} from './insights.js';
import {attachmentButtons,mountAttachments} from './attachments.js';

export const fullWarning = '完全访问允许 Codex 在本机执行命令、联网和改写项目外文件，可能影响其他项目和个人数据。仅在信任本次需求和工程内容时继续。本次授权只用于当前项目的开发阶段，应用重启后失效。确认开启？';

// The service key never reaches this page. A choice belongs to this conversation only.
function routes(models) {
  if (!models || models.offline) return [];
  const list = models.services.filter(s=>s.enabled && (s.transport!=='cli' ||
    models.drivers.some(d=>d.id===s.driver)));
  if (models.base.mode==='deepseek') {
    list.push({id:'@base',name:'DeepSeek',model:models.base.model,url:'https://api.deepseek.com',protocol:'openai'});
  }
  if (models.codex?.available && models.codex.models.some(id=>id!=='default')) {
    const choices=models.codex.models;
    list.unshift({id:'@codex',name:'Codex',transport:'cli',url:'',model:choices.includes('gpt-6.3-astra')?'gpt-6.3-astra':choices[0]});
  }
  const primary = models.codex?.available && models.codex.models.includes('gpt-6.3-astra') ? '@codex' : models.default || (models.base.mode==='deepseek'?'@base':null);
  return list.map(service=>({
    service, primary:service.id===primary,
    choices:service.id==='@codex'?models.codex.models:service.transport==='cli'?[service.model]:modelChoices(service),
  })).sort((a,b)=>Number(b.primary)-Number(a.primary));
}

export function createComposer({state,root,icon,e,pref,launch,switchView,getModels,renderMarkdown,selectRun,api,toast,renderSide}) {
  const empty=()=>({draft:'',rows:[],choice:null,source:null,error:'',effort:'high',access:'project',attachments:[]});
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
    const byRole=!!models?.custom_ready&&!active&&!chosen;
    const options=groups.map(({service,choices})=>{
      // A project keeps its own HTTP model even after a service's saved default changes.
      if(chosen?.service_id===service.id && service.transport==='http' && !choices.includes(chosen.model))
        choices.push(chosen.model);
      const items=choices.map(model=>{
        const id=flat.push({service_id:service.id,model,service})-1;
        const selected=chosen?chosen.service_id===service.id&&chosen.model===model:
                              active?.service===service&&service.model===model;
        return `<option value="${id}" ${selected?'selected':''}>${e(modelLabel(model))}</option>`;
      }).join('');
      return `<optgroup label="${e(service.name)}">${items}</optgroup>`;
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
          <label class="run-setting" data-access hidden><select id="run-access" aria-label="Codex 工具权限" ${disabled}>
            <option value="structured">仅回复</option><option value="project" selected>项目读写</option>
            ${models?.codex?.desktop?'<option value="full">完全访问</option>':''}</select></label>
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
    if(select&&!active&&!chosen)select.value='';
    if(select && chosen && !flat.some(s=>s.service_id===chosen.service_id&&s.model===chosen.model))select.value='';
    const current=()=>select?.value?flat[Number(select.value)]:null;
    const effort=form.querySelector('#run-effort'), access=form.querySelector('#run-access');
    access.value=chat.access;
    access.onchange=()=>{chat.access=access.value;refresh();};
    effort.onchange=()=>{chat.effort=effort.value;refresh();};
    function refresh(){
      const picked=current(), codex=picked?.service_id==='@codex';
      refs?.hint();
      const levels=codex?models.codex.efforts[picked.model]||[]:[];
      form.querySelector('[data-effort]').hidden=!levels.length;
      form.querySelector('[data-access]').hidden=!codex;
      effort.innerHTML=levels.map(k=>`<option value="${e(k)}">${effortLabel(k)}</option>`).join('');
      if(levels.includes(chat.effort))effort.value=chat.effort;

      const hint=root.querySelector('#home-hint');
      hint.textContent=codex?(access.value==='full'?'完全访问可改写项目外文件，发送前需确认。':
        '全部研发角色使用 Codex。'+(effort.value==='ultra'?'Ultra 可能额外委派任务，消耗更多额度。':'按 CLI 回合计数，可能消耗模型额度。')):models?.offline?'当前已强制离线，请启用模型服务。':
        !connected()?'发送前请先接入模型，设置期间会保留输入。':
        !picked&&!byRole?'请选择本次使用的模型。':
        '发送将调用模型，开发可能多次计费。'+(models.roles.some(r=>r.service)?'独立分配的角色沿用原服务。':'');
      if(!select)return;
      const preset=picked&&presetFor(picked.service);
      form.querySelector('[data-model-mark]').innerHTML=preset?.icon?
        `<svg width="17" height="17"><use href="/provider-icons.svg#${e(preset.icon)}"></use></svg>`:icon('flow');
      form.querySelector('[data-model-caption]').textContent=picked?
        picked.service.name+' · '+modelLabel(picked.model).split('  ·  ')[0]:byRole?'按角色分配':'选择模型';
      select.title=picked?picked.service.name+' · '+picked.model+'（仅本次）':'选择模型';
    }
    if(select)select.onchange=()=>{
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
