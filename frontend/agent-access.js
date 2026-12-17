// Catalog browsing is local. No third-party requests until the user follows a link.
const groups={native:'本机 CLI',terminal:'终端工具',acp:'ACP 编辑器',cloud:'开发与云端',office:'办公与研究'};
const instructions={
  native:'检查安装状态与登录方式，可用的 CLI 可绑定到研发角色。',
  terminal:'在独立目录内打开终端，按工具说明启动，再提供 TASK.md。',
  acp:'解压交接包，用支持 ACP 的编辑器打开目录，再选择对应 Agent 并附上 TASK.md。',
  cloud:'下载后先查看交接内容，按需在对应平台手动导入项目或粘贴任务说明。',
  office:'复制任务说明给助手。发送前请检查项目资料，不需要上传源码。'
};
const badge=a=>a.driver?'可绑定':a.detected?'已发现':a.category==='native'?'未发现':a.category==='terminal'?(a.command?'手动启动':'桌面应用'):a.category==='acp'?'编辑器':'外部协作';
// Use local brand marks with their supplied colors. Unlisted tools fall back to initials.
const marks=new Set('claude codex pi opencode gemini cursor antigravity kimi hermes amp cline codebuddy deepseek-harness devin github-copilot goose grok junie kilo kiro minimax mistral-vibe openclaw qoder qwen trae snowflake-cortex poolside figma-make lovable openhands replit v0 workbuddy doubao yuanbao coze skywork flowith manus youmind'.split(' '));
function agentMark(a,escape){
  if(marks.has(a.id))return `<svg aria-hidden="true" width="21" height="21"><use href="/agent-icons.svg#${a.id}"></use></svg>`;
  const letters=a.name.match(/[A-Z]/g)||[];
  return escape(letters.length>1?letters.slice(0,2).join(''):a.id.slice(0,2).toUpperCase());
}

export async function mountAccess(host,ctx){
  const {run,api,escape:e,icon,toast,switchView,replay}=ctx;
  const $=s=>host.querySelector(s);
  const content=$('.cw-content'),err=$('.cw-error'),reload=$('[data-do=refresh]');
  const favorites=new Set(ctx.preferences.agentFavorites||[]);
  const tasks=run?.work_plan?.length?run.work_plan:run?.plan?.tasks||[];
  const base=run&&!replay?'/api/runs/'+encodeURIComponent(run.id):'';
  let task=ctx.agentTask||'', category='native', term='', current='', items=[], terminal=false, revision=0;
  function fail(message=''){err.hidden=!message;err.textContent=message;}
  function draw(){
    const byId=id=>items.filter(x=>x.category===id);
    content.innerHTML=`<div class="ax-tools"><div class="ax-tabs" role="group" aria-label="按接入方式筛选">
      ${Object.entries(groups).map(([id,label])=>`<button data-filter-id="${id}" aria-pressed="${id===category}">${label}<small>${byId(id).length}</small></button>`).join('')}
      <button data-filter-id="fav" aria-pressed="${category==='fav'}">收藏<small>${items.filter(a=>favorites.has(a.id)).length}</small></button></div>
      <label class="ax-search">${icon('zoom')}<input type="search" placeholder="搜索全部 ${items.length} 个工具" value="${e(term)}" aria-label="搜索全部工具"></label></div>
      <div class="ax-space"><section aria-label="工具列表" class="ax-left"><div class="ax-info"></div><div class="ax-items"></div></section>
      <aside class="ax-right" aria-label="工具与项目交接"></aside></div>`;
    list();
  }
  function list(){
    const query=term.trim().toLowerCase();
    const rows=items.filter(a=>query?[a.name,a.command,a.id,groups[a.category]].join(' ').toLowerCase().includes(query):
      category==='fav'?favorites.has(a.id):category===a.category);
    const chosen=rows.find(a=>a.id===current)||rows[0];
    current=chosen?.id||'';
    $('.ax-info').textContent=query?('全部分类中有 '+rows.length+' 个匹配项'):category==='native'?
      '本机发现 '+items.filter(a=>a.detected).length+' 个 · 可绑定 '+items.filter(a=>a.driver).length+' 个 · 检测不会启动程序':category==='fav'?'收藏保存在本机工作区':instructions[category];
    $('.ax-items').innerHTML=rows.map(a=>`<button data-agent-id="${e(a.id)}" aria-pressed="${current===a.id}">
      <span class="ax-monogram" aria-hidden="true">${agentMark(a,e)}</span><span class="ax-name">${e(a.name)}<small>${e(a.command||groups[a.category])}</small></span>
      <span class="ax-status ${a.detected?'found':''}">${badge(a)}</span></button>`).join('')||'<p class="cw-empty">暂无工具。试试搜索名称或切换分类。</p>';
    $('.ax-items').scrollTop=0;
    detail(chosen);
  }
  function detail(a){
    ++revision;
    fail();
    if(!a){$('.ax-right').innerHTML='<p class="cw-empty">选中一个工具后，可在这里查看接入方式。</p>';return;}
    const fav=favorites.has(a.id);
    $('.ax-right').innerHTML=`<header><div><small>${groups[a.category]}　/　${badge(a)}</small><h2>${e(a.name)}</h2></div>
      <button class="cw-btn" data-ax="star" aria-pressed="${fav}">${fav?'★ 已收藏':'☆ 收藏'}</button></header>
      <p>${e(a.summary)}</p>
      ${a.command?`<div class="ax-command"><code>${e(a.command)}</code><button data-ax="command">复制命令</button></div>`:''}
      <p>${e(a.note||instructions[a.category])}</p>
      <div class="cw-actions">${a.driver?'<button class="cw-btn" data-primary data-ax="bind">添加 CLI 服务</button>':''}
        <a class="ax-doc" href="${e(a.url)}" target="_blank" rel="noopener noreferrer">使用说明 ↗</a>
      </div>
      <section class="ax-send"><h3>项目交接</h3>
      ${base?`<p>${e(run.title)} · v${e(run.version)}</p>
        <label>交接范围<select data-scope><option value="">整个项目</option>${tasks.map(t=>{
          const key=t.id||t.task_id;
          return `<option value="${e(key)}" ${task===key?'selected':''}>${e(key)} · ${e(t.title)}</option>`;
        }).join('')}</select></label>
        ${run.flow==='whitebox'&&run.status==='completed'&&run.package?.verified?
          '<label class="ax-include"><input type="checkbox" data-include-source>附上整个项目的交付源码与说明</label>':''}
        <div class="ax-preview" aria-live="polite"></div>`:`<p>${replay?'请先退出回放。':'打开项目后可按任务交接。'}</p>`}
      </section>`;
    if(base)preview(a);
  }
  const url=(a,op)=>base+'/'+op+'?'+new URLSearchParams({agent:a.id,task,version:run.version,
    source:$('[data-include-source]')?.checked?'1':'0'});
  async function preview(a){
    const n=++revision, box=$('.ax-preview');
    box.textContent='正在核对任务与交付包…';
    try{
      const result=await api(url(a,'handoff'));
      if(n!==revision||!host.isConnected)return;
      const canStart=terminal&&a.command&&['native','terminal'].includes(a.category);
      box.innerHTML=`<details><summary>预览 TASK.md · ${result.files.length?result.files.length+' 个源码及说明文件':'仅任务资料'}</summary>
        <pre>${e(result.brief)}</pre>${result.files.map(f=>`<code>${e(f)}</code>`).join('')}</details>
        ${task&&result.files.length?'<p>任务筛选仅影响说明，交接包会附带整个项目的交付源码。</p>':''}
        <div class="cw-actions"><button class="cw-btn" data-ax="copy">复制任务</button>
        <a class="cw-btn" href="${e(url(a,'handoff.zip'))}" download>下载交接包</a>
        ${canStart?'<button class="cw-btn" data-ax="terminal">打开终端</button>':''}</div>
        <p>交接包只保存在本机，外发前请检查内容。${canStart?'终端在独立项目副本中打开，需手动启动工具。':''}</p>
        <output></output><button class="ax-doc" data-ax="receipt">记录外部反馈 ↗</button>`;
    }catch(ex){if(n===revision)box.textContent=ex.message;}
  }
  async function refresh(){
    if(reload.disabled)return;
    reload.disabled=true;fail();
    try{
      const data=await api('/api/settings/agents');
      if(!host.isConnected)return;
      terminal=data.terminal;
      items=data.items.sort((a,b)=>Number(b.detected)-Number(a.detected));
      draw();
    }catch(ex){fail(ex.message);if(!items.length)content.textContent='接入目录暂不可用，请重新扫描。';}
    finally{reload.disabled=false;}
  }
  reload.title='重新扫描本机 CLI';
  reload.setAttribute('aria-label',reload.title);
  reload.onclick=refresh;
  content.oninput=ev=>{if(ev.target.matches('input[type=search]')){term=ev.target.value;current='';list();}};
  content.onchange=ev=>{
    if(!ev.target.matches('[data-scope],[data-include-source]'))return;
    if(ev.target.matches('[data-scope]')){
      task=ev.target.value;
      const source=$('[data-include-source]');
      if(source)source.checked=false;
    }
    preview(items.find(a=>a.id===current));
  };
  content.onclick=async ev=>{
    const b=ev.target.closest('button');
    if(!b)return;
    const {filterId,agentId,ax}=b.dataset;
    if(filterId){category=filterId;term='';current='';draw();return;}
    if(agentId){
      current=agentId;
      content.querySelectorAll('[data-agent-id]').forEach(el=>el.setAttribute('aria-pressed',String(el===b)));
      detail(items.find(a=>a.id===current));return;
    }
    const a=items.find(x=>x.id===current);
    if(!a)return;
    fail();
    try{
      if(ax==='star'){
        b.disabled=true;
        if(favorites.has(a.id))favorites.delete(a.id);else favorites.add(a.id);
        if(!await ctx.savePreferences({agentFavorites:[...favorites]})){
          favorites.clear();
          for(const id of ctx.preferences.agentFavorites||[])favorites.add(id);
        }
        const y=$('.ax-items').scrollTop;draw();$('.ax-items').scrollTop=y;
      }
      if(ax==='bind')switchView('services',{agentDriver:a.driver});
      if(ax==='copy'||ax==='command'){
        await navigator.clipboard.writeText(ax==='command'?a.command:$('.ax-preview pre').textContent);
        toast(ax==='command'?'已复制命令':'已复制任务说明');
      }
      if(ax==='terminal'&&confirm('在用户目录 Heliu-Handoffs 下创建本次任务副本并打开 PowerShell？不会自动执行项目或启动 Agent。')){
        b.disabled=true;
        const out=$('.ax-preview output');
        const data=await api(url(a,'terminal'),{method:'POST',body:JSON.stringify({confirm:'new-snapshot'})});
        out.textContent='已打开 '+data.folder;
      }
      if(ax==='receipt'){
        const dialog=host.querySelector('dialog');
        const scope=task||'整个项目';
        dialog.innerHTML=`<form><header><h2 id="cw-caption">记录外部反馈</h2></header>
          <div class="cw-fields"><p>${e(a.name)} · ${e(scope)} · v${e(run.version)}</p>
          <label>反馈与验证结果<textarea name="note" rows="6" maxlength="3500" required></textarea></label>
          <p>作为人工笔记写入项目档案，不改变验收结果。</p><p class="cw-error" hidden></p></div>
          <footer><button class="cw-btn" type="button">取消</button><button class="cw-btn" data-primary>保存到档案</button></footer></form>`;
        dialog.querySelector('button').onclick=()=>dialog.close();
        dialog.querySelector('form').onsubmit=async event=>{
          event.preventDefault();
          const note=dialog.querySelector('textarea').value.trim();
          if(!note)return;
          event.submitter.disabled=true;
          try{
            await api(base+'/journal',{method:'POST',body:JSON.stringify({action:'add',kind:'note',node:'',
              text:`[外部反馈 · ${a.name} · ${scope} · v${run.version}]\n${note}`})});
            dialog.close();toast('已写入项目档案');
          }catch(ex){const msg=dialog.querySelector('.cw-error');msg.hidden=false;msg.textContent=ex.message;}
          finally{event.submitter.disabled=false;}
        };
        dialog.showModal();
      }
    }catch(ex){fail(ex.message);}
    finally{b.disabled=false;}
  };
  await refresh();
}
