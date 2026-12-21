// Project versions are distinct from the event sequence shown in replay.
const types = {custom:'独立网页',rest:'仅后端接口 · 无页面',resource:'操作页面 + 后端 + 数据库',finance:'财务系统 · 页面 + 后端 + 数据库'};
export function deliveryLabel(variant) { return types[variant] || (variant==='web'?'网页 + CLI':'Python CLI'); }
const modes = {first:'初始版本',increment:'增量修改',reuse:'沿用规格',replan:'重新规划'};

export function versionBar(run,state,e) {
  const line=run.lineage;
  if(!line || run.replay || state.replay)return '';
  const origin=line.parent_number?'基于 V'+line.parent_number:line.parent?'来源版本已移除':'初始版本';
  const disabled=state.busy?'disabled':'';
  const mode=run.replan?'重新规划':run.baseline?'增量修改':run.source_id?'沿用规格':'';
  const protection=run.version_protection;
  const atSafe=protection?.safe===run.id;
  const shortcut=protection&&line.head===protection.safe?
    `<button type="button" class="safe-switch" data-protected-run="${e(atSafe?protection.failed:protection.safe)}" ${disabled}>
      ${atSafe?'查看保留的 V'+e(protection.failed_number):'返回默认版本 V'+e(protection.safe_number)} ↗</button>`:'';
  return `<div class="version-bar"><button type="button" data-versions ${disabled} title="比较版本或恢复默认入口">
    <b>V${line.number}</b> 版本记录 <span aria-hidden="true">▾</span></button>
    <small>${e([origin,mode,line.head===run.id?'默认打开':'历史版本'].filter(Boolean).join(' · '))}</small>
    ${shortcut}
    <button type="button" data-fork ${disabled}>从此版继续 ↗</button></div>`;
}

function comparison(diff, e) {
  if (!diff)return '<p>选择另一个版本，即可对照冻结需求和源码文件。</p>';
  const changes=(items,render)=>items===null?'<p>两版都完成该阶段后可比较。</p>':
    !items.length?'<p>没有变化</p>':'<ul>'+items.map(r=>{
      const action=r.renumbered?'编号变更':!r.before?'新增':!r.after?'移除':'修改';
      return `<li><div><small>${action}</small> <b>${e(r.name)}</b></div>${render(r)}</li>`;
    }).join('')+'</ul>';
  const catalogChanges=(current,other)=>{
    if(!Array.isArray(current?.items))return '';
    const header=Object.entries({title:'标题',unit:'对象',name_label:'名称列',value_label:'数值列',value_unit:'单位',categories:'分类',statuses:'状态'})
      .filter(([k])=>current[k]!==undefined&&JSON.stringify(current[k])!==JSON.stringify(other?.[k]))
      .map(([k,label])=>`<div>${label}　${e(Array.isArray(current[k])?current[k].join('、'):current[k])}</div>`).join('');
    const rows=current.items.map((row,i)=>JSON.stringify(row)===JSON.stringify(other?.items?.[i])?''
      :`<div>第 ${i+1} 项　${e(row.join(' · '))}</div>`).join('');
    return header||rows?`<div class="version-catalog">${header}${rows}</div>`:'';
  };
  const req=r=>[['原',r.before,r.after],['现',r.after,r.before]].filter(([,v])=>v).map(([label,v,other])=>
    `<p><b>${label}</b>　${e(v.title)} · ${e(v.acceptance)}${v.element?` <code>#${e(v.element)}</code>`:''}</p>`+
    catalogChanges(v.catalog,other?.catalog)).join('');
  const file=r=>`<code>${e([r.before,r.after].filter(Boolean).map(v=>v.slice(0,12)).join(' → '))}</code>`;
  const mapping=r=>[r.before,r.after].filter(Boolean)
    .map(item=>item.contracts.length?'关联 '+e(item.contracts.join('、')):'').filter(Boolean).join(' → ');
  return `${diff.architecture_changed?'<p class="version-notice">工程形态、数据范围或领域已变更，本版需要独立验收。</p>':''}
    ${diff.commitments?.length?`<h3>产品范围与验收预期</h3>${changes(diff.commitments,mapping)}`:''}
    <h3>冻结验收条款 ${diff.requirements?'<small>沿用 '+diff.matching+' 条</small>':''}</h3>${changes(diff.requirements,req)}
    <h3>源码变更 <small>文件摘要</small></h3>${changes(diff.files,file)}`;
}

export function showVersions(run,{api,e,date,statusText,selectRun,begin,toast}) {
  const url='/api/runs/'+encodeURIComponent(run.id)+'/versions';
  const dialog=document.createElement('dialog');
  dialog.className='version-dialog';
  dialog.setAttribute('aria-labelledby','version-heading');
  dialog.innerHTML=`<header><h2 id="version-heading">版本记录</h2><button type="button" aria-label="关闭" data-close>×</button></header>
    <div role="alert" hidden></div><div class="version-body"><p>读取项目记录…</p></div>`;
  document.body.append(dialog);
  const body=dialog.querySelector('.version-body'), alert=dialog.querySelector('[role="alert"]');
  let data, request=0, saving=false;
  dialog.onclose=()=>dialog.remove();
  dialog.oncancel=event=>{if(saving)event.preventDefault();};
  dialog.showModal();

  function paint(){
    const {versions,head,target,base,diff,delivery}=data;
    const row=versions.find(v=>v.id===target);
    const numerals=new Map(versions.map(v=>[v.id,'V'+v.number]));
    const label=delivery==='verified'?'正式验收记录':delivery==='preview'?'预览交付':statusText(row.status);
    const list=versions.map(v=>`<button type="button" data-target="${e(v.id)}" ${target===v.id?'aria-current="true"':''}>
        <span><b>V${v.number}</b>${v.parent?' ← '+(numerals.get(v.parent)||'已移除'):''}${v.id===head?' · 默认':''}</span>
        <strong>${e(v.title)}</strong><small>${modes[v.mode]} · ${e(date(v.created_at))}</small></button>`).join('');
    const options=versions.filter(v=>v.id!==target).map(v=>`<option value="${e(v.id)}" ${v.id===base?'selected':''}>V${v.number} · ${e(v.title)}</option>`).join('');
    const button=(key,title,primary=false)=>`<button type="button" class="button button-small ${primary?'':'button-secondary'}" data-${key}>${title}</button>`;
    body.innerHTML=`<nav aria-label="选择项目版本">${list}</nav><section>
      <div class="version-detail"><small>${e(types[row.variant])} · ${e(label)}</small>
      <h2>V${row.number}　${e(row.title)}</h2>
      ${row.note?`<p>${e(row.note)}</p>`:''}
      ${row.sha256?`<p>已登记的交付包　<code title="${e(row.sha256)}">${e(row.sha256.slice(0,16))}</code></p>`:''}
      ${options?`<label>对比基准 <select aria-label="对比基准"><option value="" disabled ${base?'':'selected'}>选择版本</option>${options}</select> → V${row.number}</label>
      ${comparison(diff,e)}`:'<p>从此版继续开发后，可以在这里对比需求和源码变化。</p>'}
      <p class="version-note">恢复默认版本只切换项目入口。其他版本、对话和已用额度均保留。继续开发会另存新版本。</p></div>
      <footer>${target!==head&&delivery==='verified'?button('restore','恢复为默认版本'):''}
        ${target!==run.id?button('open','查看此版'):''}${button('resume','从此版继续',true)}</footer>
      </section>`;
  }
  function fail(err){alert.textContent=err.message;alert.hidden=false;}
  async function load(target,base,focus){
    const seq=++request;
    alert.hidden=true;
    body.inert=true;
    try{
      const result=await api(url+'?'+new URLSearchParams({target,...(base?{base}:{})}));
      if(!dialog.open||seq!==request)return;
      const top=body.querySelector('nav')?.scrollTop||0;
      data=result;paint();
      body.inert=false;
      body.querySelector('nav').scrollTop=top;
      if(focus)body.querySelector(focus)?.focus({preventScroll:true});
    }catch(err){if(seq===request)fail(err);}
    finally{if(seq===request)body.inert=false;}
  }
  dialog.onchange=event=>{if(event.target.matches('select'))load(data.target,event.target.value,'select');};
  dialog.onclick=async event=>{
    const b=event.target.closest('button');
    if(!b||saving)return;
    if(b.hasAttribute('data-close')){dialog.close();return;}
    if(b.dataset.target)return load(b.dataset.target,null,'[aria-current="true"]');
    const {target,head}=data;
    const row=data.versions.find(v=>v.id===target);
    saving=true;body.inert=true;
    try{
      if(b.hasAttribute('data-restore')){
        if(!confirm('将 V'+row.number+' 设为项目默认打开的版本？其他版本仍可查看和继续开发。'))return;
        await api(url,{method:'POST',body:JSON.stringify({head,target,sha256:row.sha256})});
        dialog.close();
        toast('默认入口已恢复到 V'+row.number);
        await selectRun(target);
      }else if(b.hasAttribute('data-open')){
        dialog.close();await selectRun(target);
      }else if(b.hasAttribute('data-resume')){
        const source=await api('/api/runs/'+encodeURIComponent(target));
        if(!dialog.open)return;
        dialog.close();await begin(source);
      }
    }catch(err){fail(err);}
    finally{saving=false;body.inert=false;}
  };
  load(run.id);
}

