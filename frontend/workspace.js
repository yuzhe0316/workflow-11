// 配置页面使用单独的生命周期，工作流轮询不会清空尚未提交的表单。
import {PROVIDERS,modelChoices,modelLabel,presetFor,rememberModels} from './provider-presets.js';

const customProvider={id:'custom',name:'自定义接口',url:'',model:'',protocol:'openai',jsonMode:true};
const routeUrl=url=>(url||'').trim().replace(/\/+$/,'');
const providerFor=(url,protocol='openai')=>presetFor({url,protocol})||customProvider;
const sections={
  agents:['terminal','Agent 接入','查找本机工具，绑定研发角色，或将项目任务交给外部工具。'],
  roles:['grid','角色与小组','为每个研发阶段指定模型和角色说明。'],
  services:['flow','API 服务','连接云端 API、本机模型或 CLI，再为角色选择服务。'],
  mcp:['box','MCP 工具','发现服务提供的工具，检查参数后手动调用。'],
  journal:['doc','项目档案','记录决策和疑问，核对各阶段的产物与验证结果。']
};
const modelPath='/api/settings/models',mcpPath='/api/settings/mcp';
const selected=(a,b)=>a===b?'selected':'';
const checked=value=>value?'checked':'';
const disabled=value=>value?'disabled':'';
const time=t=>t?new Date(t).toLocaleString('zh-CN',{month:'short',day:'numeric',hour:'2-digit',minute:'2-digit'}):'';

export async function mountWorkspace(host,ctx){
  const {view,run,api,icon,escape:e,toast,switchView,updateInfo,openKeyDialog,replay}=ctx;
  const [symbol,title,description]=sections[view];
  const projectPath=run?'/api/runs/'+encodeURIComponent(run.id):'';
  const journalPath=projectPath?projectPath+'/journal':'';
  const endpoint=view==='mcp'?mcpPath:view==='journal'?journalPath:modelPath;
  const post=(path,data)=>api(path,{method:'POST',body:JSON.stringify(data)});
  let data,models,group='',filter='',panel='checks',stage=ctx.questionNode||'',pending=false;
  let scanRevision=0,candidates=[],nativeForm;
  const rowProbes=new Map();
  const pick=(name,key,caption,attrs='')=>`<button type="button" class="cw-btn" data-do="${name}" data-id="${e(key)}" ${attrs}>${caption}</button>`;
  const primary=(name,caption)=>pick(name,'',caption,'data-primary');
  const tag=(caption,on=true)=>`<span class="cw-tag ${typeof on==='string'?on:on?'live':''}">${e(caption)}</span>`;
  const message=text=>`<div class="cw-empty">${e(text)}</div>`;
  const tools={agents:'<button class="cw-btn" data-tool-view="roles">配置角色 ↗</button>',roles:pick('all','','统一分配')+primary('team','＋ 创建小组'),services:primary('service','＋ 添加服务'),mcp:primary('server','＋ 接入服务'),
    journal:run&&!replay?`<a class="cw-btn" data-primary href="${projectPath}/dossier.zip" download>${icon('doc')} 导出档案</a>`:''};
  host.innerHTML=`<div class="cw-shell">
    ${ctx.settings||view==='journal'?'':`<nav class="cw-tabs" aria-label="工作区导航">${Object.entries(sections).map(([id,[sym,label]])=>
    `<button type="button" data-tool-view="${id}" ${view===id?'aria-current="page"':''}>${icon(sym)}${label}</button>`).join('')}</nav>`}
    <header class="cw-title"><div><h1>${e(title)}</h1><p>${e(description)}</p></div><div class="cw-actions">${pick('refresh','',icon('reset'),'aria-label="刷新面板" title="刷新面板"')}${tools[view]}</div></header>
    <p class="cw-error" role="alert" hidden></p><div class="cw-content">正在读取…</div>
    <dialog class="cw-dialog" aria-labelledby="cw-caption"></dialog></div>`;
  const $=s=>host.querySelector(s);
  const body=$('.cw-content'),dialog=$('dialog');
  if(view==='agents'){
    const {mountAccess}=await import('./agent-access.js');
    if(host.isConnected)await mountAccess(host,ctx);
    return;
  }
  function error(text=''){
    const el=dialog.open?dialog.querySelector('.cw-error'):$('.cw-error');
    el.textContent=text;el.hidden=!text;
  }
  function editor(name,kind,id,fields,submit='保存更改',extra='',headerTools=''){
    dialog.innerHTML=`<form data-form="${kind}" data-id="${e(id)}">
      <header><h2 id="cw-caption">${e(name)}</h2>${headerTools}${pick('cancel','','×','aria-label="关闭"')}</header>
      <div class="cw-fields">${fields}</div><p role="alert" class="cw-error" hidden></p>
      <footer>${extra}${pick('cancel','','取消')}<button type="submit" class="cw-btn" data-primary>${submit}</button></footer>
    </form>`;
    if(!dialog.open)dialog.showModal();
  }
  dialog.onclose=()=>{nativeForm=null;dialog.innerHTML='';};
  dialog.oncancel=event=>{if(pending)event.preventDefault();};
  const option=(id,name,value)=>`<option value="${e(id)}" ${selected(value,id)}>${e(name)}</option>`;
  const box=(name,text,on)=>`<label class="cw-check"><input type="checkbox" name="${name}" ${checked(on)}>${e(text)}</label>`;
  const field=(name,caption,value='',attrs='required maxlength="80"')=>`<label>${e(caption)}<input name="${name}" value="${e(value)}" ${attrs}></label>`;
  const password=(name,caption,has)=>field(name,caption,'',`type="password" autocomplete="new-password" placeholder="${has?'已设置，留空保留':'仅在本机保存'}"`)
    +(has?box('clear_'+name,'清除已保存的凭据',false):'');
  const statusName=()=>data.base.mode==='demo'?'未指定':data.base.model||data.base.mode;
  const serviceName=id=>id?data.services.find(s=>s.id===id)?.name||'服务不可用':statusName();
  const available=s=>s.transport!=='cli'||data.drivers.some(d=>d.id===s.driver);
  const visible=s=>!s.repair||s.id===s.repair.keep;
  const selectable=s=>visible(s)&&s.enabled&&available(s);
  const routeName=s=>s.name+' · '+s.model+(!s.enabled?'（已停用）':!available(s)?'（适配器不可用）':'');
  const serviceOptions=(id,follow)=>option('',follow?'跟随默认 · '+serviceName(data.default):statusName(),id)
    +data.services.filter(s=>s.id===id||selectable(s)&&!s.repair?.ids.includes(id)).map(s=>option(s.id,routeName(s),id)).join('');
  function serviceStatus(){
    if(data.offline)return tag('已强制离线',false);
    const current=data.services.find(s=>s.id===data.default);
    if(current&&!available(current))return tag('默认服务需修复','wait');
    if(current&&!current.enabled)return tag('默认服务已停用','wait');
    if(data.custom_ready)return tag('已配置');
    return tag(data.services.some(selectable)?'可在对话中选择':'待配置',false);
  }
  function renderRoles(){
    const groups=[...new Set(data.roles.map(r=>r.group))];
    if(!groups.includes(group))group=groups.includes('任务编排')?'任务编排':groups[0];
    const ready=data.roles.filter(r=>r.ready).length;
    return `<div class="cw-stats"><span>已接入模型的角色 <strong>${ready} / ${data.roles.length}</strong></span>
      <span>默认模型 <strong>${e(serviceName(data.default))}</strong></span>${serviceStatus()}
      ${pick('services','','管理服务 ↗')}</div>
      <label class="cw-group-select">按研发环节查看<select data-select="group">${groups.map(g=>option(g,g,group)).join('')}</select></label>
      <div class="cw-roles"><nav class="cw-groups" aria-label="研发分组">${groups.map(g=>
        pick('group',g,`${e(g)}<small>${data.roles.filter(r=>r.group===g).length}</small>`,g===group?'aria-current="true"':'')).join('')}</nav>
      <section class="cw-paper"><h2>${e(group)}</h2>
        <p>${group==='任务编排'?'冻结规格后，三个角色独立拆解任务、安排依赖并估算工时。':'模型分配仅影响真实模型调用，模板与本机校验保留原有执行方式。'}</p>
        ${data.roles.filter(r=>r.group===group).map((r,i)=>`<div class="cw-row">
          <span class="cw-emblem">${icon(['list','graph','time','grid','doc','check'][i%6])}</span>
          <div class="cw-copy"><h3>${e(r.name)}</h3><small>${e(r.id)}</small>${r.prompt?`<p>${e(r.prompt.slice(0,100))}</p>`:''}</div>
          <div class="cw-route"><strong>${e(serviceName(r.service||data.default))}</strong><small>${r.service?'独立分配':'跟随默认'} · ${r.ready?'已配置':'未配置'}</small></div>
          ${pick('role',r.id,'配置','aria-label="配置'+e(r.name)+'"')}</div>`).join('')}
        <p class="cw-tip">角色说明与记忆随本机配置保存。不同阶段的同名角色各自独立。</p>
        ${data.teams?.length?`<h2 class="cw-team-title">常用协作小组</h2>${data.teams.map(team=>`<div class="cw-row"><div class="cw-copy"><h3>${e(team.name)}</h3>
          <p>${e(team.roles.map(id=>data.roles.find(r=>r.id===id)?.name).join('、'))}</p></div>
          ${pick('team',team.id,'编辑')+pick('removeTeam',team.id,'移除','data-danger')}</div>`).join('')}`:''}
      </section></div>`;
  }
  function roleForm(id){
    if(!id)return editor('统一分配模型','assign_all','',`<label>全部角色<select name="id">${serviceOptions(data.default,false)}</select></label><p>这会替换全部角色的独立服务绑定，保留每个角色的补充说明。</p>`,'统一应用');
    const r=data.roles.find(x=>x.id===id);
    editor(r.group+' · '+r.name,'bind',id,`<label>使用服务<select name="service">${serviceOptions(r.service,true)}</select></label>
      <label>角色补充说明<textarea name="prompt" rows="6" maxlength="2000" placeholder="例如，拆解任务时列出每项需求的验收条件。">${e(r.prompt)}</textarea></label>
      <label>长期记忆<textarea name="memory" rows="3" maxlength="2000" placeholder="记录可跨项目复用的约束与经验。">${e(r.memory)}</textarea></label>
      <p>后续该角色的真实调用会发送说明和记忆。请勿填入密钥、隐私或项目专属资料。</p>`);
  }
  function rowControls(s,mcp=false){
    if(!mcp&&s.repair)return `<div class="cw-actions">${pick('repair',s.id,s.repair.ids.length>1?'合并修复':'更新适配器','data-primary')}
      ${pick('delete',s.id,'删除','data-danger')}</div>`;
    return `<div class="cw-actions">${pick('probe',s.id,mcp?'发现工具':'测试连接',disabled(!s.enabled||(!mcp&&(data.offline||!available(s)))))}
      ${pick(mcp?'server':'service',s.id,'编辑')}${pick('toggle',s.id,s.enabled?'停用':'启用')}${pick('delete',s.id,'删除','data-danger')}</div>`;
  }
  function serviceRow(s){
    const ids=s.repair?.ids||[s.id];
    const count=data.roles.filter(r=>ids.includes(r.service||data.default)).length;
    const state=ids.length>1?tag('待合并','wait'):!available(s)?tag('需重新接入','wait'):tag(s.enabled?'已启用':'已停用',s.enabled);
    const detail=ids.length>1?`发现 ${ids.length} 条同一模型的接入记录。合并后保留角色分配。`:
      s.repair?'检测到新版适配器，请确认后继续使用。':s.transport==='cli'?data.drivers.find(d=>d.id===s.driver)?.name||'适配器不可用，请重新检测或编辑服务。':s.url;
    return `<div class="cw-row"><div class="cw-copy"><h3>${e(s.name)} ${state} ${data.default===s.id?tag('默认','info'):''}</h3>
      <p>${e(modelLabel(s.model))} · ${s.transport==='cli'?'本机 CLI':s.protocol==='anthropic'?'Messages':'Chat Completions'} · ${count} 个角色</p>
      <small>${e(detail)}</small><output class="cw-probe" aria-live="polite"></output></div>${rowControls(s)}</div>`;
  }
  function repairForm(s){
    const plan=s.repair,merge=plan.ids.length>1;
    const driver=data.drivers.find(d=>d.id===plan.driver);
    if(!driver)throw Error('本机适配器已变化，请重新检测。');
    const title=merge?'合并重复服务':'更新适配器';
    editor(title,'repair',s.id,`<p>将「${e(s.name)}」的 ${e(s.model)} 连接到当前本机的 ${e(driver.name)}。仅在确认信任该 CLI 时继续。</p>
      ${merge?`<p>将 ${plan.ids.length} 条同模型记录合并为一条，沿用「${e(s.name)}」的${s.enabled?'启用':'停用'}状态。所有关联角色都将使用这一状态。</p>`:''}
      <p>保留默认设置和角色分配。本次操作不会调用模型。</p>`,merge?'确认合并':'确认更新');
    dialog.querySelector('form').repairPlan=plan;
  }
  function deleteForm(s){
    const isDefault=data.default===s.id;
    const bound=data.roles.filter(r=>r.service===s.id).length;
    const inherited=isDefault?data.roles.filter(r=>!r.service).length:0;
    const linked=isDefault||bound>0;
    const others=data.services.filter(x=>x.id!==s.id&&x.enabled&&available(x)&&(visible(x)||s.repair?.ids.includes(x.id)));
    const clear=isDefault?'取消默认，改用系统设置（'+statusName()+'）':'取消独立分配，跟随默认（'+serviceName(data.default)+'）';
    editor('删除服务','delete',s.id,`<p>删除「${e(s.name)}」的 ${e(s.model)} 接入${s.has_key?'及其已保存的密钥':''}？此操作不可撤销。</p>
      ${s.repair?.ids.length>1?`<p>仅删除本条${available(s)?'可用':'已失效'}记录，保留其余 ${s.repair.ids.length-1} 条同模型记录。如要保留角色并去重，可取消后选择「合并修复」。</p>`:''}
      ${linked?`<p>${isDefault?`这是默认服务，${inherited} 个角色跟随默认。`:''}${bound?`${bound} 个角色独立绑定。`:''}角色说明和记忆将保留。</p>
        <label>${isDefault?'默认服务及关联角色':'关联角色'}的后续安排<select name="replacement" required>
          <option value="" selected disabled>请选择处理方式</option>${option('@clear',clear)}
          ${others.map(x=>option(x.id,'转到 '+routeName(x)+' · '+(x.url||'本机 CLI'))).join('')}</select></label>
        <p>选定服务后，后续请求会发往该服务，可能产生费用。未配置可用服务时，相关角色将无法调用模型。</p>`:''}`,'确认删除');
  }
  function renderServices(){
    const rows=data.services.filter(visible);
    return `<div class="cw-stats cw-service-bar">
      <span>默认服务 <strong>${e(serviceName(data.default))}</strong></span>${serviceStatus()}
      ${pick('defaultPicker','','切换默认')}<button class="cw-btn" data-tool-view="roles">分配角色 ↗</button></div>
      <section class="cw-paper cw-discovery" aria-labelledby="cw-discovery-heading">
        <header><h2 id="cw-discovery-heading">本机发现</h2>
          ${pick('rescan','',icon('reset')+' 重新检测')}</header>
        <p>读取 CLI 配置、API 环境变量和本地模型列表。检测和接入均不会调用模型。</p>
        <div class="cw-discover-items" aria-live="polite"></div>
      </section>
      <section class="cw-paper cw-registered"><header><h2>已接入服务 <small>${rows.length+Number(data.base.mode==='deepseek')}</small></h2>
        <div class="cw-actions"><button class="cw-btn" data-tool-view="agents">查看 CLI 工具 ↗</button></div></header>
      ${data.base.mode==='deepseek'?`<div class="cw-row"><div class="cw-copy"><h3>DeepSeek ${tag('本机配置',false)}</h3>
        <p>${e(statusName())} · ${data.default?'备用服务':'默认服务'}</p></div>${pick('base','','管理密钥',disabled(data.offline))}</div>`:''}
      ${rows.map(serviceRow).join('')||(data.base.mode==='deepseek'?'':message('点击「添加服务」选择 OpenAI、Claude、Gemini 等服务商，或接入本机模型。'))}
      <p class="cw-tip">连接测试会发送一条短请求，服务方可能计费。更换地址时需要重新填写密钥。</p></section>`;
  }
  function candidateRow(item){
    const brand=/^native-(codex|claude|gemini|pi|antigravity)-/.exec(item.driver)?.[1];
    const mark=brand?`<svg aria-hidden="true" width="22" height="22"><use href="/agent-icons.svg#${brand}"></use></svg>`:
      icon(({cli:'terminal',env:'key',local:'box'})[item.kind]||'flow');
    const repair=item.kind==='cli'&&data.services.find(s=>visible(s)&&s.repair&&s.repair.driver===item.driver&&s.model===item.model);
    const status=repair?tag('待修复','wait'):item.registered?tag('已接入','info'):item.available?tag('未试连',false):tag('需配置','wait');
    const canImport=item.available&&!item.registered&&!repair;
    return `<form class="cw-candidate" data-form="import" data-id="${e(item.id)}">
      <span class="cw-source-icon" aria-hidden="true">${mark}</span>
      <div class="cw-copy"><h3>${e(item.name)} ${status}</h3>
        <p>${e(item.source)}${item.url?' · '+e(item.url):''}</p>
        ${item.note?`<p>${e(item.note)}</p>`:''}</div>
      ${canImport?`<label>模型名称<input name="model" aria-label="${e(item.name)} 模型名称" value="${e(item.model)}"
        placeholder="填写模型标识" spellcheck="false" autocomplete="off" required maxlength="120"></label>
        <div class="cw-import-actions">${box('make_default','设为默认',false)}
        <button type="submit" class="cw-btn" aria-label="接入 ${e(item.name)}">接入服务</button></div>`:
        `<code>${e(item.model||'未识别模型')}</code>${repair?pick('repair',repair.id,'修复接入'):''}`}
    </form>`;
  }
  function prefillNativeModel(){
    if(!nativeForm?.isConnected)return;
    const fields=nativeForm.elements;
    if(fields.transport.value!=='cli'||fields.model.dataset.edited)return;
    const item=candidates.find(c=>c.kind==='cli'&&c.available&&c.driver===fields.driver.value);
    fields.model.value=item?.model||'default';
  }
  async function scanModels(){
    const region=$('.cw-discover-items'),button=$('[data-do=rescan]');
    if(!region||!host.isConnected)return;
    const revision=++scanRevision;
    candidates=[];
    button.disabled=true;
    button.setAttribute('aria-busy','true');
    region.innerHTML='<p>正在检测本机模型…</p>';
    try{
      const result=await api('/api/settings/discovery');
      if(!host.isConnected||revision!==scanRevision)return;
      if(!Array.isArray(result.items))throw Error('模型列表格式异常');
      candidates=result.items;
      region.innerHTML=candidates.length?candidates.map(candidateRow).join(''):
        '<p>未发现可识别的模型配置。可先安装 CLI、启动 Ollama 或 LM Studio，也可手动添加服务。</p>';
      prefillNativeModel();
    }catch{
      if(host.isConnected&&revision===scanRevision)
        region.innerHTML='<p class="cw-scan-failure" role="alert">本机检测暂不可用。可重新检测或手动添加服务。</p>';
    }finally{
      if(revision===scanRevision){button.disabled=false;button.removeAttribute('aria-busy');}
    }
  }
  function providerChooser(){
    const entry=p=>{
      const mark=p.icon?`<svg width="20" height="20"><use href="/provider-icons.svg#${e(p.icon)}"></use></svg>`:
        p===customProvider?icon('flow'):p.group==='本机'?icon('box'):e(p.name.slice(0,1));
      const search=[p.name,p.id,p.group,...modelChoices(p),p.url].join(' ').toLowerCase();
      return `<button type="button" data-do="preset" data-id="${e(p.id)}" data-filter="${e(search)}" aria-pressed="false">
        <span aria-hidden="true" class="cw-vendor-icon">${mark}</span>${e(p.name)}</button>`;
    };
    return `<fieldset data-mode="http" class="cw-catalog" aria-label="选择服务商">
      <div class="cw-search-wrap">${icon('zoom')}<input type="search" class="cw-provider-search" aria-label="搜索服务商或模型" placeholder="搜索服务商或模型" autocomplete="off"></div>
      <div class="cw-vendors">
        ${['全球','中国','本机'].map(group=>`<section><h3>${group}</h3>
          ${PROVIDERS.filter(p=>p.group===group).map(entry).join('')}</section>`).join('')}
        <p role="status" hidden>没有匹配的服务商。可在下方选择自定义接口。</p>
      </div>
      <div class="cw-custom-route">${entry(customProvider)}</div>
    </fieldset>`;
  }
  function serviceForm(id,driver){
    const s=data.services.find(x=>x.id===id)||{};
    const initial=driver?'cli':s.transport||'http';
    const mode=`<select name="transport" aria-label="接入方式">${option('http','模型 API',initial)+option('cli','本机 CLI 适配器',initial)}</select>`;
    editor(id?'编辑 API 服务':'添加 API 服务','save',id,`${providerChooser()}
      <div class="cw-service-fields">
        <fieldset data-mode="http"><div class="cw-provider-header"></div></fieldset>
        <fieldset data-mode="cli"><label>本机适配器<select name="driver" required>
          ${!driver&&!available(s)&&data.drivers.length?'<option value="" selected disabled>原适配器已失效，请重新选择</option>':''}
          ${data.drivers?.length?data.drivers.map(d=>option(d.id,d.name,driver?.id||s.driver)).join(''):'<option value="">尚未授权适配器</option>'}</select></label>
          <p>模型可填 default。自定义适配器需在 ~/.dsh/workflow-11-drivers.json 登记。</p>
        </fieldset>
        <div class="cw-fields-pair">
          ${field('name','服务名称',s.name)}
          <fieldset data-mode="http"><label>接口协议<select name="protocol">
            ${option('openai','Chat Completions',s.protocol)+option('anthropic','Anthropic Messages',s.protocol)}
          </select></label></fieldset>
        </div>
        <fieldset data-mode="http">
          ${field('url','API 基础地址',s.url,'required type="url" maxlength="640" spellcheck="false" placeholder="https://…/v1"')}
          <p class="cw-endpoint-note"></p>
          ${field('key','API 密钥','','type="password" autocomplete="new-password" spellcheck="false"')}
          <p class="cw-secret-note" role="status" hidden></p>
        </fieldset>
        <section class="cw-model-field">
          <div class="cw-model-heading"><strong>服务模型</strong><button type="button" data-model-fetch>读取模型列表</button></div>
          <select aria-label="选择服务模型" data-model-select></select>
          <input name="model" aria-label="模型名称" value="${e(s.model||'')}" required maxlength="120" spellcheck="false" placeholder="填写模型 ID 或部署名称">
          <p role="status" class="cw-model-note"></p>
        </section>
        <fieldset data-mode="http">
          ${field('project_tokens','项目输出上限 · 每次请求的 token 数',s.project_tokens??'',
            'type="number" min="1024" max="131072" step="1" inputmode="numeric" aria-describedby="project-token-help"')}
          <p id="project-token-help">留空自动分配。手动填写时请核对模型上限，长回复可能增加费用。</p>
        </fieldset>
        <div class="cw-flags">
          ${box('enabled','启用服务',s.enabled??true)+box('make_default','设为默认服务',data.default===id&&!!id)}
          ${box('json_mode','请求 JSON 输出',s.json_mode??true)}
          ${s.has_key?box('clear_key','清除已保存的密钥',false):''}
        </div>
        <p class="cw-probe-tip">密钥仅保存在本机。测试连接会发送一次简短请求，可能产生费用。</p>
        <output class="cw-probe" aria-live="polite"></output>
      </div>`,'保存服务',pick('try','','测试连接',disabled(data.offline)),mode);
    const form=dialog.querySelector('form'),f=form.elements;
    const search=form.querySelector('.cw-provider-search');
    const list=form.querySelector('.cw-vendors');
    const buttons=[...form.querySelectorAll('[data-do=preset]')];
    const note=form.querySelector('.cw-secret-note');
    const serviceName=f.namedItem('name');
    const choice=form.querySelector('[data-model-select]');
    const hint=form.querySelector('.cw-model-note');
    const fetchModels=form.querySelector('[data-model-fetch]');
    let fetchVersion=0;
    function route(){
      return {id,url:f.url.value,protocol:f.protocol.value,model:f.model.value};
    }
    function showBudget(){
      const deepseek=/^https:\/\/api\.deepseek\.com(?::443)?(?:\/|$)/i.test(f.url.value.trim())
        && f.protocol.value==='openai' && /^deepseek-/i.test(f.model.value);
      f.project_tokens.placeholder=deepseek?'自动 · 常规 32,768，编码与返修 65,536':'自动 · 8,192';
    }
    function paintModels(ids=null){
      showBudget();
      const http=f.transport.value==='http';
      const list=http?modelChoices(route()):[];
      const names=ids?[...new Set([f.model.value,...ids].filter(Boolean))]:list;
      choice.innerHTML=names.map(name=>option(name,modelLabel(name),f.model.value)).join('')+
        option('','自定义模型名称…',f.model.value);
      choice.hidden=!http||!names.length;
      f.model.hidden=!choice.hidden&&!!choice.value;
      fetchModels.hidden=!http||data.offline;
      hint.textContent=!http?'使用此 CLI 支持的模型名称。':
        ids?`已读取 ${ids.length} 个模型。请选择支持文本对话的模型。`:
        names.length?'可切换常用模型或手填。可用范围以账号权限为准。':'输入模型名称，或点击上方按钮从当前接口读取。';
    }
    choice.onchange=()=>{
      f.model.value=choice.value;
      showBudget();
      f.model.hidden=!!choice.value;
      if(!choice.value)f.model.focus();
      clearProbe();
    };
    fetchModels.onclick=async()=>{
      if(!f.url.reportValidity()||!f.key.reportValidity())return;
      const revision=++fetchVersion;
      const settings=route();
      fetchModels.disabled=true;
      hint.textContent='正在向当前服务请求模型名称…';
      try{
        const {models}=await post(modelPath,{action:'list_models',...settings,
          name:serviceName.value||'API',transport:'http',key:f.key.value,clear_key:!!f.clear_key?.checked});
        if(revision!==fetchVersion||!form.isConnected)return;
        form.fetchedModels=models;
        if(!f.key.value&&s.has_key)rememberModels(settings,models);
        paintModels(models);
      }catch(err){
        if(revision===fetchVersion)hint.textContent=err.message;
      }finally{if(revision===fetchVersion)fetchModels.disabled=false;}
    };
    // A secret belongs to the route it was entered for. Never carry it over a change.
    function updateRoute(clear=false){
      const http=f.transport.value==='http';
      const anthropic=f.protocol.value==='anthropic';
      const p=providerFor(f.url.value,f.protocol.value);
      const changed=routeUrl(f.url.value)!==routeUrl(s.url)||f.protocol.value!==(s.protocol||'openai');
      const canReuse=s.has_key&&!changed;
      if(clear)f.project_tokens.value=changed?'':s.project_tokens??'';
      form.dataset.mode=f.transport.value;
      fetchVersion++;
      delete form.fetchedModels;
      fetchModels.disabled=false;
      paintModels();
      f.json_mode.closest('label').hidden=f.json_mode.disabled=!http||anthropic;
      if(clear&&f.key.value){
        f.key.value='';
        note.textContent='接口已更改，刚才输入的密钥已清空。';
        note.hidden=false;
      }else if(!canReuse&&s.has_key){
        note.textContent='接口已更改，已保存的密钥不会发送至新接口。';
        note.hidden=false;
      }
      if(!http)return;
      const local=/^https?:\/\/(localhost|127\.0\.0\.1|\[::1\])(:\d+)?(\/|$)/i.test(f.url.value.trim());
      f.key.required=!local&&!canReuse;
      f.key.placeholder=canReuse?'已设置，留空保留':local?'本机服务可留空':anthropic?'输入 Anthropic Console 的 API 密钥':'输入服务商提供的 API 密钥';
      for(const b of buttons)b.setAttribute('aria-pressed',String(b.dataset.id===p.id));
      const docs=p.docs?`<a href="${e(p.docs)}" target="_blank" rel="noopener noreferrer">接口文档 ↗</a>`:'';
      form.querySelector('.cw-provider-header').innerHTML=`<h3>${e(p.name)}</h3>${docs}${p.hint?`<p>${e(p.hint)}</p>`:''}`;
      form.querySelector('.cw-endpoint-note').textContent=anthropic?'请求将发送至 Messages 接口，自动补全 /messages。':'自动补全 /chat/completions，远程服务需使用 HTTPS。';
    }
    function choose(p,focus=true){
      serviceName.value=p===customProvider?'':p.name;
      f.protocol.value=p.protocol;
      f.url.value=p.url;
      f.model.value=p.model;
      f.json_mode.checked=p.jsonMode;
      if(f.clear_key)f.clear_key.checked=false;
      updateRoute(true);
      clearProbe();
      if(focus)(p===customProvider?serviceName:!f.model.value?f.model:f.key).focus();
    }
    function setMode(){
      transport();
      nativeForm=null;
      if(f.transport.value==='cli'){
        nativeForm=form;
        serviceName.value=f.driver.selectedOptions[0]?.textContent||'';
        delete f.model.dataset.edited;
        prefillNativeModel();
        updateRoute(true);
      }else choose(PROVIDERS[0],false);
    }
    f.transport.onchange=setMode;
    f.model.oninput=()=>{f.model.dataset.edited='true';showBudget();};
    f.driver.onchange=()=>{
      serviceName.value=f.driver.selectedOptions[0]?.textContent||'';
      delete f.model.dataset.edited;
      prefillNativeModel();
    };
    f.url.oninput=f.protocol.onchange=()=>updateRoute(true);
    f.key.oninput=()=>{delete form.fetchedModels;fetchVersion++;fetchModels.disabled=false;note.hidden=true;if(f.clear_key)f.clear_key.checked=false;};
    search.oninput=()=>{
      const term=search.value.trim().toLowerCase();
      for(const b of list.querySelectorAll('button'))b.hidden=!b.dataset.filter.includes(term);
      for(const group of list.querySelectorAll('section'))group.hidden=!group.querySelector('button:not([hidden])');
      list.querySelector('p').hidden=!!list.querySelector('section:not([hidden])');
      list.scrollTop=0;
    };
    search.onkeydown=event=>{
      if(event.key==='Enter'){
        event.preventDefault();
        list.querySelector('button:not([hidden])')?.click();
      }
    };
    for(const b of buttons)b.onclick=()=>{error();choose(PROVIDERS.find(p=>p.id===b.dataset.id)||customProvider);};
    if(!id){setMode();if(initial==='http')search.focus();}
    else{
      transport();
      updateRoute();
      list.querySelector('[aria-pressed=true]')?.scrollIntoView({block:'nearest'});
    }
  }
  function renderMcp(){
    return `<section class="cw-paper"><div class="cw-row cw-base">
      <div class="cw-copy"><h2>本机项目查询</h2><p>使用内置只读服务，查看项目、任务依赖和交付状态。无需令牌。</p></div>
      ${data.servers.some(s=>s.command==='heliu-local')?tag('已接入'):pick('local','','接入本机服务')}</div>
      ${data.servers.map(s=>`<article class="cw-provider"><div class="cw-row">
        <div class="cw-copy"><h3>${e(s.name)} ${tag(s.enabled?'已启用':'已停用',s.enabled)}</h3>
          <p>${s.transport==='http'?'HTTP · '+(s.has_token?'已配置令牌':'无令牌'):'Stdio'} · ${e(s.url||s.command)}</p>
          <small>${s.last_test?(s.last_test.ok?`发现 ${s.tools.length} 个工具 · ${s.last_test.latency_ms} ms`:e(s.last_test.error)):'尚未探测'}</small>
        </div>${rowControls(s,true)}</div>
        ${s.tools?.length?`<details class="cw-tool-list" ${s.enabled?'open':''}><summary>工具清单 · ${s.tools.length}</summary>
          ${s.tools.map((t,i)=>`<div class="cw-row"><div class="cw-copy"><h3>${e(t.name)}</h3><p>${e(t.description)}</p></div>
            ${pick('runTool',s.id,'试运行',`data-index="${i}" ${disabled(!s.enabled)}`)}</div>`).join('')}</details>`:''}
        </article>`).join('')||message('接入服务并发现工具后，可以在这里查看参数和手动试运行。')}
      <p class="cw-tip">远程服务支持 Streamable HTTP。本地 Stdio 仅允许预先授权的固定命令，模型不会自行调用。</p></section>`;
  }
  function serverForm(id){
    const s=data.servers.find(x=>x.id===id)||{};
    editor(id?'编辑 MCP 服务':'接入 MCP 服务','save',id,`${field('name','服务名称',s.name)}
      <label>传输方式<select name="transport">${option('http','Streamable HTTP',s.transport)+option('stdio','本地 Stdio',s.transport)}</select></label>
      <fieldset data-mode="http">${field('url','服务地址',s.url,'type="url" required placeholder="https://…/mcp"')+password('token','访问令牌 · 可选',s.has_token)}</fieldset>
      <fieldset data-mode="stdio"><label>已授权命令<select name="command" required>${data.commands.map(c=>option(c.id,c.name,s.command)).join('')}</select></label>
      <p>可在本机 ~/.dsh/workflow-11-mcp.json 中添加固定命令。</p></fieldset>
      ${box('enabled','启用服务',s.enabled??true)}<p>保存后点击「发现工具」进行握手并读取清单。</p>`,'保存服务');
    transport();
  }
  function transport(){
    dialog.querySelectorAll('fieldset[data-mode]').forEach(el=>{el.hidden=el.disabled=el.dataset.mode!==dialog.querySelector('[name=transport]').value;});
  }
  function runTool(s,i){
    const t=s.tools[i];
    const example=s.command==='heliu-local'&&t.name!=='list_projects'?{run_id:run?.id||''}:{};
    editor('试运行 · '+t.name,'call',s.id,`<p>${e(s.name)} · ${e(t.description)}</p>
      <input type="hidden" name="tool" value="${e(t.name)}">
      <details><summary>参数结构</summary><pre>${e(JSON.stringify(t.inputSchema,null,2))}</pre></details>
      <label>JSON 参数<textarea rows="5" required name="args">${e(JSON.stringify(example,null,2))}</textarea></label>
      <p>调用会将参数发送给所选服务，部分工具可能修改外部数据。</p><output aria-live="polite"></output>`,'执行调用');
  }


  const nodeName=id=>data.nodes.find(n=>n.id===id)?.label||id||'整个项目';
  const nodeOptions=(id,all)=>option('',all?'全部节点':'整个项目',id)+data.nodes.map(n=>option(n.id,n.label,id)).join('');
  function entries(){
    const list=data.entries.filter(x=>!x.parentId&&(!stage||stage===x.node)&&(!filter||filter==='open'&&x.kind==='question'&&!x.resolved||x.kind===filter));
    const stamp=x=>`<span class="cw-author">${e(x.author)} · ${time(x.createdAt)}</span>`;
    return list.reverse().map(item=>{
      const kind=({note:'笔记',decision:'决策',question:item.resolved?'已解决':'待回复'})[item.kind];
      const replies=data.entries.filter(r=>r.parentId===item.id);
      return `<article class="cw-entry"><header>${tag(kind,item.kind==='question'?(item.resolved?'live':'wait'):'')} ${e(nodeName(item.node))} ${stamp(item)}</header>
        <p>${e(item.text)}</p>${replies.map(r=>`<div class="cw-reply">${stamp(r)}<p>${e(r.text)}</p></div>`).join('')}
        ${item.kind==='question'?`<div class="cw-actions">${item.resolved?pick('reopen',item.id,'重新打开'):pick('reply',item.id,'回复')+pick('invite',item.id,'邀请 Agent')+pick('resolve',item.id,'标为已解决')}</div>`:''}</article>`;
    }).join('')||message(filter||stage?'当前筛选下暂无记录。':'写下第一条笔记，或提出一个待解决的问题。');
  }
  function evidence(){
    const proof=data.evidence;
    const inspection=data.inspection;
    const parallel=data.parallel;
    const waves=parallel?.waves?.length?`<details class="cw-inspection"><summary>${icon('graph')} 并行编排 · ${parallel.waves.length} 批</summary>
      <p>按任务前置条件、角色和写入范围推演。同一批可并行，未启动工作树。</p>
      ${parallel.waves.map((batch,i)=>`<h4>第 ${i+1} 批</h4>${batch.map(key=>{
        const row=parallel.tasks[key];
        return `<p><b>${e(key)} · ${e(row.title||row.role)}</b><br>${e(row.write_scope.join('、')||'未指定写入范围')}</p>`;
      }).join('')}`).join('')}</details>`:'';
    const rows=proof[panel].filter(x=>!stage||stage===x.node);
    const lines=rows.map(row=>`<details class="cw-proof"><summary>${panel==='checks'?tag(row.passed?'通过':'未通过',row.passed?'live':'bad'):icon(panel==='files'?'doc':'time')} ${e(row.name||row.title||row.path)}</summary>
      <small>${e(nodeName(row.node))} ${time(row.at)}</small>
      <p>${e(row.detail||row.path)}</p>
      ${row.sha256?`<code>SHA-256　${e(row.sha256)}</code>`:''}
      ${row.node&&run.flow==='whitebox'&&data.nodes.some(n=>n.id===row.node)?`<button class="cw-btn" data-wb-open-node="${e(row.node)}" data-wb-tab="${panel==='files'?'artifacts':'logs'}">查看节点 ↗</button>`:''}</details>`).join('');
    return `${inspection?`<details class="cw-inspection"><summary>${tag(({passed:'通过',blocked:'受阻',pending:'待确认'})[inspection.status],inspection.status==='passed'?'live':inspection.status==='blocked'?'bad':'wait')} 自动巡检 · ${e(inspection.summary)}</summary>
      ${inspection.checks.map(c=>`<p>${c.passed===true?'✓':c.passed===false?'×':'–'} ${e(c.name)} · ${e(c.detail)}</p>`).join('')}</details>`:''}
      ${waves}<div class="cw-actions">${Object.entries({checks:'验证',files:'文件',changes:'变更'}).map(([k,v])=>pick('panel',k,v+' '+proof[k].filter(x=>!stage||stage===x.node).length,k===panel?'aria-current="true"':'')).join('')}</div>
      <div class="cw-proof-list">${lines||message('暂无记录')}</div>`;
  }
  function renderJournal(){
    return `<div class="cw-stats"><strong>${e(run.title)}</strong>
      <span>${data.openQuestions} 个未解决的问题</span>
      <select data-select="node" aria-label="按节点筛选">${nodeOptions(stage,true)}</select>
      ${run.flow==='whitebox'?`<button class="cw-btn" data-team-phase="${e(stage)}" ${stage?'':'hidden'}>协作台 ↗</button>`:''}</div>
      <div class="cw-journal"><section class="cw-paper">
        <form data-form="add" class="cw-compose">
        <label>记录内容<textarea name="text" rows="3" required maxlength="4000" placeholder="记录决定、跟进事项，或用 @角色 标注相关成员。"></textarea></label>
        <div class="cw-actions"><select name="kind" aria-label="记录类型"><option value="note">笔记</option><option value="decision">决策</option><option value="question">提问</option></select>
          <select name="node" aria-label="关联节点">${nodeOptions(stage,false)}</select><button class="cw-btn" data-primary>添加记录</button></div>
        </form>
        <div class="cw-actions cw-feed-header"><h2>协作记录</h2><select aria-label="筛选记录" data-select="filter">${option('','全部记录',filter)+option('open','未解决问题',filter)+option('decision','决策',filter)+option('note','笔记',filter)}</select></div>
        <div class="cw-feed">${entries()}</div></section>
        <aside class="cw-paper"><h2>项目证据</h2><p>${e(data.evidence.revision||'查看节点检查、文件摘要和执行变更。')}</p>
          <div class="cw-evidence">${evidence()}</div></aside></div>`;
  }
  function teamForm(id){
    const team=data.teams?.find(t=>t.id===id);
    editor(id?'编辑协作小组':'创建协作小组','team_save',id,`${field('name','小组名称',team?.name,'required maxlength="40" placeholder="例如，编排评议组"')}
      <p>选择 1 至 3 个角色。你可以在「项目档案」邀请这个小组回答问题。</p>
      <div class="cw-seats">${data.roles.map(r=>`<label class="cw-check"><input type="checkbox" name="roles" value="${e(r.id)}" ${checked(team?.roles.includes(r.id))}>${e(r.group+' / '+r.name)}</label>`).join('')}</div>`,'保存小组');
  }
  async function invite(id){
    models=await api(modelPath);
    if(!host.isConnected)return;
    const ready=models.roles.filter(r=>r.ready);
    if(!ready.length){
      editor('邀请 Agent','services','',message('没有已就绪的真实模型。先为角色配置 API 服务，再邀请它回答问题。'),'配置服务');
      return;
    }
    editor('邀请 Agent 独立回答','consult',id,`<p>选择 1 到 3 个角色。项目名、节点、此问题和已配置的角色说明及记忆会发给所选服务，可能产生费用。回答将保存在当前项目中。</p>
      ${models.teams?.length?`<label>选择协作小组<select data-select="team">${option('','手动选择','')+models.teams.map(t=>option(t.id,t.name)).join('')}</select></label>`:''}
      <div class="cw-seats">${ready.map(r=>`<label class="cw-check"><input type="checkbox" name="roles" value="${e(r.id)}">${e(r.group+' / '+r.name)}
        <small>${e(models.services.find(s=>s.id===(r.service||models.default))?.name||models.base.model)}</small></label>`).join('')}</div>`,'发送问题');
  }
  function render(){
    if(!host.isConnected)return;
    body.innerHTML=({roles:renderRoles,services:renderServices,mcp:renderMcp,journal:renderJournal})[view]();
    if(view==='services'){
      // A different service can be changed while a long CLI probe is still running.
      // Reattach the live output and its elapsed timer to the newly rendered row.
      if(rowProbes.size)for(const button of body.querySelectorAll('[data-do=probe]')){
        const output=rowProbes.get(button.dataset.id);
        if(!output)continue;
        button.closest('.cw-row').querySelector('.cw-probe').replaceWith(output);
        lockProbe(output,true);
      }
      void scanModels();
    }
  }
  async function refresh(){
    if(view==='journal'&&(!run||replay)){
      body.innerHTML=message(replay?'项目档案属于当前运行。请先退出历史回放。':'选择项目或新建运行后即可使用档案。')+(replay?'<button class="cw-btn" data-exit-replay>退出回放</button>':'<button class="cw-btn" data-new>新建运行</button>');
      return;
    }
    data=await api(endpoint);
    render();
  }
  async function change(payload,notice){
    const {inspection,parallel}=data;
    const ids=new Set((data.services||[]).map(s=>s.id));
    const loaded=dialog.querySelector('form')?.fetchedModels;
    data=await post(endpoint,payload);
    if(loaded&&endpoint===modelPath&&payload.action==='save'){
      const saved=data.services.find(s=>payload.id?s.id===payload.id:!ids.has(s.id));
      if(saved)rememberModels(saved,loaded);
    }
    if(inspection&&!data.inspection)Object.assign(data,{inspection,parallel});
    // Refresh the composer before presenting saved rows as actionable.
    if(endpoint===modelPath)await updateInfo().catch(()=>toast('配置已保存，请刷新以更新模型列表。'));
    if(!host.isConnected)return;
    if(dialog.open)dialog.close();
    if(payload.action==='add')filter='';
    render();
    if(data.unanswered?.length)error('以下角色未能返回有效回答，请检查模型服务后重试。 '+data.unanswered.join('、'));
    else toast(notice||'已保存');
  }
  async function probeModel(payload,out,form){
    const fields=form?[...form.querySelectorAll('input:enabled,select:enabled,button:enabled')]:[];
    for(const el of fields)el.disabled=true;
    const started=performance.now();
    const elapsed=()=>Math.floor((performance.now()-started)/1000)+' 秒';
    const elapsedText=document.createElement('span');
    elapsedText.setAttribute('aria-hidden','true');
    elapsedText.textContent=' · '+elapsed();
    out.dataset.status='pending';
    out.textContent='正在等待模型响应';
    out.append(elapsedText);
    const timer=setInterval(()=>{elapsedText.textContent=' · '+elapsed();},1000);
    try{
      const {test}=await post(modelPath,{action:'probe',...payload});
      out.dataset.status='ok';
      out.textContent='连接成功 · '+test.model+' · '+(test.latency_ms/1000).toFixed(1)+' 秒';
    }catch(err){
      out.dataset.status='error';
      out.textContent='连接失败 · '+elapsed()+' · '+err.message;
    }finally{
      clearInterval(timer);
      for(const el of fields)el.disabled=false;
    }
  }
  function lockProbe(out,locked){
    const row=out.closest('.cw-row');
    if(!row)return;
    for(const el of row.querySelectorAll('button')){
      if(locked&&!el.disabled){el.disabled=true;el.dataset.probeLock='';}
      if(!locked&&el.hasAttribute('data-probe-lock')){el.disabled=false;delete el.dataset.probeLock;}
    }
    const button=row.querySelector('[data-do=probe]');
    if(locked)button.setAttribute('aria-busy','true');
    else button.removeAttribute('aria-busy');
  }
  async function probeRow(button){
    const id=button.dataset.id;
    if(rowProbes.has(id))return;
    const output=button.closest('.cw-row').querySelector('.cw-probe');
    rowProbes.set(id,output);
    lockProbe(output,true);
    try{await probeModel({id},output);}
    finally{rowProbes.delete(id);lockProbe(output,false);}
  }
  function clearProbe(){
    const out=dialog.querySelector('.cw-probe');
    if(out&&out.dataset.status!=='pending')out.textContent='';
  }
  dialog.addEventListener('input',clearProbe);
  dialog.addEventListener('change',clearProbe);
  async function handleButton(b){
    const {do:op,id,index}=b.dataset;
    if(op==='cancel'){dialog.close();return;}
    if(op==='refresh')return refresh();
    if(!data)return;
    if(op==='rescan')return refresh();
    if(op==='group'){group=id;render();return;}
    if(op==='panel'){panel=id;$('.cw-evidence').innerHTML=evidence();return;}
    if(op==='services')return switchView('services');
    if(op==='base'){
      const legacy=document.getElementById('key-dialog');
      legacy.addEventListener('close',()=>{if(host.isConnected)guard(refresh);},{once:true});
      return openKeyDialog();
    }
    if(op==='defaultPicker')return editor('选择默认服务','default','',`<label>默认服务<select name="id">${serviceOptions(data.default,false)}</select></label><p>已单独分配服务的角色保持不变。更换服务后，后续模型调用可能计费。</p>`);
    if(op==='team')return teamForm(id);
    if(op==='removeTeam'&&confirm('从常用列表移除此小组？角色和历史回答将保留。'))return change({action:'team_remove',id},'已移除小组');
    if(op==='role'||op==='all')return roleForm(id);
    if(op==='service')return serviceForm(id);
    if(op==='server')return serverForm(id);
    if(op==='local')return change({action:'save',name:'合流 · 本地项目查询',transport:'stdio',command:'heliu-local',enabled:true},'已接入。点击「发现工具」读取工具清单。');
    if(op==='reply')return editor('回复问题','reply',id,'<label>回复内容<textarea name="text" rows="4" maxlength="4000" required></textarea></label>','添加回复');
    if(op==='invite')return invite(id);
    if(['resolve','reopen'].includes(op))return change({action:op,id},op==='resolve'?'已标为解决':'问题已重新打开');
    if(op==='try'){
      const form=dialog.querySelector('form');
      if(!form.reportValidity())return;
      return submit(form,true);
    }
    const item=(view==='mcp'?data.servers:data.services)?.find(x=>x.id===id);
    if(!item)return;
    if(view==='services'&&op==='repair')return repairForm(item);
    if(view==='services'&&op==='delete')return deleteForm(item);
    if(op==='runTool')return runTool(item,Number(index));
    if(op==='toggle')return change({action:'toggle',id,enabled:!item.enabled},item.enabled?'已停用':'已启用');
    if(op==='delete'&&confirm('删除「'+item.name+'」及其保存的凭据？此操作不可撤销。'))return change({action:'delete',id},'已删除');
    if(op==='probe'&&view==='mcp'){
      try{await change({action:'probe',id},'工具清单已更新');}catch(err){await refresh();throw err;}
    }
  }
  async function submit(form,probe=false){
    const action=form.dataset.form;
    const fd=new FormData(form);
    const values=Object.fromEntries(fd.entries());
    if(fd.has('project_tokens'))values.project_tokens=values.project_tokens===''?null:Number(values.project_tokens);
    const id=form.dataset.id;
    if(action==='repair')return change({action,id,repair:form.repairPlan},'接入已更新，可测试连接。');
    if(action==='delete'){
      if(values.replacement==='@clear')values.replacement='';
      return change({action,id,...values},'服务已删除');
    }
    if(action==='import'){
      const candidate=candidates.find(c=>c.id===id);
      if(!candidate?.available||candidate.registered)throw Error('检测结果已变化，请重新检测后接入。');
      const model=values.model.trim();
      if(!model)throw Error('请填写模型名称。');
      const makeDefault=fd.has('make_default');
      return change({action,candidate:id,model,make_default:makeDefault},
        makeDefault?'已接入并设为默认服务，尚未试连。':'已接入服务，尚未试连。可测试连接或分配角色。');
    }
    if(action==='services'){dialog.close();switchView('services');return;}
    if(action==='save'&&values.transport==='cli'&&!values.driver)throw Error('请先在本机授权 CLI 适配器。');
    if(action==='team_save')return change({action,id,name:values.name,roles:fd.getAll('roles')});
    if(action==='consult'){
      const roles=fd.getAll('roles');
      if(!roles.length||roles.length>3)throw Error('请选择 1 至 3 个角色。');
      return change({action,parentId:id,roles},'回答已加入项目档案');
    }
    if(action==='reply')return change({action,parentId:id,text:values.text},'已回复');
    if(action==='call'){
      let args;
      try{args=JSON.parse(values.args);}catch{throw Error('请输入有效的 JSON 参数。');}
      if(!args||typeof args!=='object'||Array.isArray(args))throw Error('参数必须是 JSON 对象。');
      const out=form.querySelector('output');
      out.textContent='正在请求工具…';
      try{
        const res=await post(endpoint,{action,id,tool:values.tool,arguments:args});
        out.innerHTML=`<strong>${res.result.isError?'工具报告错误':'调用完成'} · ${res.latency_ms} ms</strong><pre>${e(JSON.stringify(res.result.structuredContent??res.result.content,null,2))}</pre>`;
      }catch(err){out.textContent='';throw err;}
      return;
    }
    for(const input of form.querySelectorAll('input[type=checkbox]:enabled'))values[input.name]=input.checked;
    if(probe)return probeModel({id,...values},form.querySelector('.cw-probe'),form);
    if(action==='add'&&stage&&values.node!==stage)stage='';
    return change({action,id,...values});
  }
  async function guard(work,button){
    if(pending){toast('正在处理上一项操作，请稍候。');return;}
    pending=true;error();
    if(button){button.disabled=true;button.setAttribute('aria-busy','true');}
    try{await work();}catch(err){error(err.message);}
    finally{
      pending=false;
      if(button){button.disabled=false;button.removeAttribute('aria-busy');}
    }
  }
  host.addEventListener('click',event=>{
    const b=event.target.closest('button[data-do]');
    if(view==='services'&&b?.dataset.do==='probe'){
      if(pending)toast('正在更新服务，请稍候。');
      else void probeRow(b);
      return;
    }
    if(b&&b.dataset.do!=='preset')guard(()=>handleButton(b),b.dataset.do==='rescan'?null:b);
  });
  host.addEventListener('change',event=>{
    const target=event.target;
    if(target.name==='transport'&&view==='mcp')transport();
    if(target.dataset.select==='group'){group=target.value;render();}
    if(target.dataset.select==='team'){
      const team=models.teams.find(t=>t.id===target.value);
      const choices=Array.from(dialog.querySelectorAll('[name=roles]'));
      for(const el of choices)el.checked=!!team?.roles.includes(el.value);
      const missing=team&&team.roles.some(id=>!choices.some(c=>c.value===id));
      if(missing)for(const el of choices)el.checked=false;
      error(missing?'该小组有角色未配置可用模型，请先配置或改为手动选择。':'');
    }
    if(target.dataset.select==='node'){
      stage=target.value;
      const jump=$('.cw-stats [data-team-phase]');
      if(jump){jump.dataset.teamPhase=stage;jump.hidden=!stage;}
      $('.cw-compose select[name=node]').value=stage;
      $('.cw-feed').innerHTML=entries();
      $('.cw-evidence').innerHTML=evidence();
    }
    if(target.dataset.select==='filter'){filter=target.value;$('.cw-feed').innerHTML=entries();}
  });
  host.addEventListener('submit',event=>{
    event.preventDefault();
    guard(()=>submit(event.target),event.submitter);
  });
  await guard(refresh);
  if(view==='services' && ctx.agentDriver && data && host.isConnected){
    const driver=data.drivers.find(d=>d.id===ctx.agentDriver);
    if(!driver){error('本机 CLI 已变化，请刷新接入列表后重新选择。');return;}
    const existing=data.services.find(s=>visible(s)&&s.transport==='cli'&&(s.driver===driver.id||s.repair?.driver===driver.id));
    if(existing?.repair)return repairForm(existing);
    serviceForm(existing?.id||'',driver);
    dialog.querySelector('input[name=model]')?.focus();
  }else if(view==='services'&&ctx.chooseDefault&&data&&host.isConnected){
    await handleButton($('[data-do=defaultPicker]'));
  }else if(view==='services'&&ctx.openProvider&&data&&host.isConnected){
    serviceForm('');
  }
  if(view==='journal' && stage && host.isConnected && data?.nodes.some(n=>n.id===stage)){
    $('.cw-compose select[name=kind]').value='question';
    $('.cw-compose textarea').focus();
  }
}
