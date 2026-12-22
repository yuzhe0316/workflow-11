// Drafts are memory-only. Convert screenshots before preview so the user sees the exact pixels sent.
const MB=1024*1024;
const chars=text=>Array.from(text).length;
const count=items=>items.reduce((n,f)=>n+(f.text?chars(f.text):0),0);
const cleanName=value=>value.split(/[\\/]/).pop().replace(/[\p{C}\p{Z}]/gu,' ').trim();
const supported='.txt,.md,.csv,.json,.docx,.png,.jpg,.jpeg';

export function attachmentButtons(source,disabled){
  return `<input type="file" id="attach-files" multiple accept="${supported}" hidden ${disabled}>
    <button type="button" data-add-file aria-label="添加文件或图片" title="添加文件或图片，也可拖入文件、粘贴截图" ${disabled}>
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="M20 11 11 20a6 6 0 0 1-8-9l9-9a4 4 0 1 1 6 6l-9 9a2 2 0 0 1-3-3l8-8"/></svg></button>
    ${source?.artifacts?.length?`<button type="button" data-add-reference title="引用此版本的节点产物" ${disabled}>引用产物</button>`:''}`;
}
function asBase64(file){
  return new Promise((resolve,reject)=>{
    const reader=new FileReader();
    reader.onload=()=>resolve(reader.result.split(',')[1]);
    reader.onerror=()=>reject(Error('文件无法读取。'));
    reader.readAsDataURL(file);
  });
}
async function screenshot(file,name){
  if(file.size>8*MB)throw Error('单张图片不能超过 8 MB。');
  const bitmap=await createImageBitmap(file).catch(()=>{throw Error('图片无法解码，请使用 PNG 或 JPEG。')});
  try{
    const scale=Math.min(1,2048/Math.max(bitmap.width,bitmap.height));
    const canvas=document.createElement('canvas');
    canvas.width=Math.max(1,Math.round(bitmap.width*scale));
    canvas.height=Math.max(1,Math.round(bitmap.height*scale));
    canvas.getContext('2d').drawImage(bitmap,0,0,canvas.width,canvas.height);
    const blob=await new Promise(resolve=>canvas.toBlob(resolve,'image/png'));
    if(!blob||blob.size>4*MB)throw Error('转换后的截图超过 4 MB，请裁剪后重试。');
    return {name,kind:'image',data:await asBase64(blob),size:blob.size,dimensions:canvas.width+' × '+canvas.height};
  }finally{bitmap.close();}
}
async function readFile(file,api){
  const name=cleanName(file.name);
  const ext=name.slice(name.lastIndexOf('.')).toLowerCase();
  if(!supported.split(',').includes(ext))throw Error('支持 TXT、Markdown、CSV、JSON、DOCX、PNG 和 JPEG。');
  if(/\.(png|jpe?g)$/.test(ext))return screenshot(file,name);
  let text;
  if(ext==='.docx'){
    if(file.size>4*MB)throw Error('Word 文档不能超过 4 MB。');
    const data=await asBase64(file);
    text=(await api('/api/chat/document',{method:'POST',body:JSON.stringify({data})})).text;
  }else{
    if(file.size>64*1024)throw Error('文本文件过大，请仅保留需要的内容。');
    const raw=await file.arrayBuffer();
    try{text=new TextDecoder('utf-8',{fatal:true}).decode(raw);}
    catch{throw Error('文件不是 UTF-8 文本，请转换编码。');}
  }
  return {name,kind:'text',text};
}
export function mountAttachments({form,chat,e,icon,api,update,model}){
  const files=chat.attachments, picker=form.querySelector('#attach-files');
  const area=form.querySelector('.attach-area'), tray=area.querySelector('.attach-items');
  const status=area.querySelector('[role=status]');
  const dismiss=document.createElement('button');
  dismiss.type='button';dismiss.textContent='忽略本批';dismiss.className='attach-dismiss';
  area.append(dismiss);
  dismiss.onclick=()=>{chat.readError='';hint();};
  const mismatch=()=>files.some(f=>f.kind==='image')&&model()?.service_id!=='@codex';
  const blocked=()=>chat.reading||!!chat.readError||mismatch();
  function hint(){
    const warning=chat.readError||(mismatch()?'截图需选择原生 Codex。请切换模型或移除截图。':'');
    dismiss.hidden=!chat.readError;
    status.classList.toggle('invalid',!!warning);
    status.textContent=chat.reading?'正在本机读取…':warning||(files.length?
      (count(files)?count(files).toLocaleString()+' / 12,000 字 · ':'')+'点开核对，仅本轮发送。聊天记录保留名称，回复或需求可能包含摘录。':'');
    area.hidden=!status.textContent;
    picker.disabled=!!chat.reading;
    update();
  }
  function paint(){
    tray.innerHTML=files.map((f,i)=>`<div>
      <button type="button" data-preview-ref="${i}" title="${e(f.name)}">
      ${f.data?`<img alt="" src="data:image/png;base64,${f.data}">`:icon(f.kind==='artifact'?'archive':'doc')}
      <span>${e(f.name)}<small>${f.dimensions||((/\.docx$/i.test(f.name)?'正文与表格':f.kind==='artifact'?'产物摘录':'文本')+' · '+chars(f.text)+' 字')}</small></span>
      </button><button type="button" data-remove-ref="${i}" aria-label="移除 ${e(f.name)}">×</button></div>`).join('');
    hint();
  }
  function validate(f,others){
    if(others.length>=6)throw Error('每轮最多添加 6 份资料。');
    if(!f.name||chars(f.name)>180)throw Error('请缩短附件名称。');
    if(f.data){
      const images=others.filter(x=>x.data);
      if(images.length>=2||images.reduce((n,x)=>n+x.size,f.size)>4*MB)throw Error('每轮最多 2 张截图，处理后合计不超过 4 MB。');
    }else{
      if(!f.text?.trim()||/[\x00-\x08\x0b\x0c\x0e-\x1f]/.test(f.text))throw Error('资料为空或含不可读字符。');
      if(count(others)+chars(f.text)>12000)throw Error('本轮正文总计超过 12,000 字，请摘录重点。');
    }
  }
  async function add(batch){
    if(chat.reading||picker.disabled||!batch.length)return;
    chat.readError='';chat.reading=true;hint();
    try{
      if(files.length+batch.length>6)throw Error('每轮最多添加 6 份资料。');
      const ready=[];
      for(const file of batch){
        const f=await readFile(file,api);
        validate(f,[...files,...ready]);ready.push(f);
      }
      files.push(...ready);
    }catch(err){chat.readError='本批未添加。'+err.message;}
    finally{chat.reading=false;chat.refreshAttachments?.();}
  }
  function modal(title,html){
    const dialog=document.createElement('dialog');
    dialog.className='dialog attach-preview';
    dialog.setAttribute('aria-label',title);
    dialog.innerHTML=`<header class="dialog-header"><h2>${e(title)}</h2><button type="button" aria-label="关闭">×</button></header>${html}`;
    dialog.querySelector('button').onclick=()=>dialog.close();
    dialog.onclose=()=>dialog.remove();
    form.after(dialog);
    dialog.showModal();
    return dialog;
  }
  function preview(f,index){
    if(f.data){
      modal(f.name,`<img alt="截图预览" src="data:image/png;base64,${f.data}"><p>将向本次所选的 Codex 模型发送此图 · ${f.dimensions}</p>`);
      return;
    }
    const dialog=modal(f.name,`<p>可删去敏感信息或仅保留需要的段落。修改只作用于本次引用。</p>
      <textarea aria-label="本轮发送的正文"></textarea>
      <footer><span role="status"></span><button class="button" data-confirm-ref>${index<0?'加入对话':'保存摘录'}</button></footer>`);
    const input=dialog.querySelector('textarea'), ok=dialog.querySelector('[data-confirm-ref]');
    input.value=f.text;
    input.oninput=()=>{
      const others=files.filter((x,i)=>i!==index);
      const info=dialog.querySelector('[role=status]');
      try{validate({...f,text:input.value},others);info.textContent=chars(input.value)+' 字';ok.disabled=false;}
      catch(err){info.textContent=err.message;ok.disabled=true;}
    };
    input.oninput();
    ok.onclick=()=>{
      const item={...f,text:input.value};
      if(index<0)files.push(item);else files[index]=item;
      dialog.close();paint();
    };
  }
  function choose(){
    const {artifacts,id}=chat.source;
    const dialog=modal('引用当前版本产物',`<input type="search" placeholder="搜索节点或文件名" aria-label="搜索节点或文件名">
      <div class="reference-list">${artifacts.map((a,i)=>`<button type="button" data-artifact-index="${i}">${icon('doc')}<span>${e(a.label)}</span>${e(a.name)}</button>`).join('')}</div>
      <p role="status">选择一份文本产物，核对内容后加入本轮对话。</p>`);
    const note=dialog.querySelector('p');
    dialog.querySelector('input').oninput=ev=>{
      let n=0;
      for(const b of dialog.querySelectorAll('[data-artifact-index]')){
        b.hidden=!b.textContent.toLowerCase().includes(ev.target.value.trim().toLowerCase());
        if(!b.hidden)n++;
      }
      note.textContent=n?'选择后可预览并摘录正文。':'未找到匹配的产物。';
    };
    dialog.querySelector('.reference-list').onclick=async ev=>{
      const b=ev.target.closest('button');
      if(!b||dialog.ariaBusy==='true')return;
      const a=artifacts[b.dataset.artifactIndex];
      dialog.ariaBusy='true';note.textContent='正在读取…';
      try{
        const data=await api('/api/runs/'+encodeURIComponent(id)+'/nodes/'+encodeURIComponent(a.node));
        const row=data.artifacts.find(item=>item.id===a.id);
        if(!dialog.open||!dialog.isConnected)return;
        if(row?.content==null)throw Error('此产物没有可引用的文本。');
        const text=typeof row.content==='string'?row.content:JSON.stringify(row.content,null,2);
        dialog.close();
        preview({kind:'artifact',name:a.code+' · '+cleanName(a.name),text},-1);
      }catch(err){note.textContent=err.message;}
      finally{dialog.ariaBusy='false';}
    };
  }
  tray.onclick=ev=>{
    const b=ev.target.closest('button');
    if(!b||chat.reading)return;
    if(b.dataset.removeRef!==undefined){files.splice(+b.dataset.removeRef,1);paint();}
    else preview(files[b.dataset.previewRef],+b.dataset.previewRef);
  };
  picker.onchange=()=>{add([...picker.files]);picker.value='';};
  form.querySelector('[data-add-file]').onclick=()=>picker.click();
  const ref=form.querySelector('[data-add-reference]');
  if(ref)ref.onclick=()=>{if(!chat.reading)choose();};
  form.ondragover=ev=>{if(ev.dataTransfer.types.includes('Files')){ev.preventDefault();form.classList.add('dragging');}};
  form.ondragleave=ev=>{if(!form.contains(ev.relatedTarget))form.classList.remove('dragging');};
  form.ondrop=ev=>{
    form.classList.remove('dragging');
    if(ev.dataTransfer.files.length){ev.preventDefault();add([...ev.dataTransfer.files]);}
  };
  form.onpaste=ev=>{if(ev.clipboardData.files.length){ev.preventDefault();add([...ev.clipboardData.files]);}};
  chat.refreshAttachments=paint;
  return {paint,blocked,hint};
}
