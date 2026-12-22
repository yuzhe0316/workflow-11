// Exercise the packaged app with a disposable project. Intercept the model boundary.
const assert=require('node:assert/strict'),path=require('node:path'),fs=require('node:fs');
module.exports=async(p,shot,root)=>{
  const q=s=>p.locator(s).first();
  let requests=[];
  await p.route('**/api/chat',async route=>{
    if(route.request().method()!=='POST')return route.continue();
    const data=route.request().postDataJSON();
    requests.push(data);
    if(requests.length===1)return route.fulfill({status:400,json:{error:{message:'模拟服务中断'}}});
    return route.fulfill({json:{model:'fixture',answer:'已收到参考资料。',thread:{id:'temp'}}});
  });
  p.on('pageerror',err=>console.log('UI error',err.message));
  const json=await p.evaluate(async()=>await (await fetch('/api/settings/models')).json());
  await p.route('**/api/settings/models',async route=>{
    Object.assign(json,{offline:false,codex:{available:true,models:['gpt-6.3-astra'],efforts:{'gpt-6.3-astra':['high']}},
      services:[{id:'text',name:'文本服务',model:'sample',transport:'http',enabled:true,url:'https://example.invalid'}]});
    await route.fulfill({json});
  });
  await p.reload();
  await q('#chat-model').waitFor();
  const picker=q('#attach-files');
  await q('#home-idea').fill('请按附件生成需求。');
  await picker.setInputFiles({name:'too-long.txt',mimeType:'text/plain',buffer:Buffer.from('a'.repeat(12001))});
  await q('.attach-dismiss').waitFor();
  assert.ok(await q('.compose-next').isDisabled());
  await q('.attach-dismiss').click();
  assert.ok(await q('.compose-next').isEnabled());
  await picker.setInputFiles(path.join(root,'requirements.docx'));
  await q('[data-preview-ref="0"]').click();
  const editor=q('.attach-preview textarea');
  assert.match(await editor.inputValue(),/取消订单后恢复库存/);
  await editor.fill('已核对的验收规则');
  await q('[data-confirm-ref]').click();
  await q('#home-idea').fill('帮我梳理交易流程，参考这份验收要求和界面截图。');
  const png=await q('#home-compose').screenshot();
  await p.evaluate(data=>{
    const dt=new DataTransfer();
    dt.items.add(new File([Uint8Array.from(atob(data),x=>x.charCodeAt(0))],'交易界面.png',{type:'image/png'}));
    document.querySelector('#home-idea').dispatchEvent(new ClipboardEvent('paste',{clipboardData:dt,bubbles:true,cancelable:true}));
  },png.toString('base64'));
  await q('[data-preview-ref="1"] img').waitFor();
  await q('[data-preview-ref="1"]').click();
  await q('.attach-preview img').waitFor();
  await p.keyboard.press('Escape');
  await q('#chat-model').selectOption({index:2});
  assert.ok(await q('.compose-next').isDisabled());
  assert.match(await q('.attach-area').innerText(),/原生 Codex/);
  await q('#chat-model').selectOption({index:1});
  await shot('attachments-ready');
  assert.equal(requests.length,0);
  await q('.compose-next').click();
  await q('.compose-error').waitFor();
  assert.equal(await p.locator('[data-preview-ref]').count(),2);
  await q('.compose-next').click();
  await q('.sent-files').waitFor();
  assert.equal(requests.length,2);
  assert.deepEqual(requests[0],requests[1]);
  const items=requests[1].attachments;
  assert.equal(items[0].text,'已核对的验收规则');
  assert.equal(items[1].kind,'image');
  fs.writeFileSync(path.join(root,'sent.json'),JSON.stringify(items));
  assert.equal(await p.locator('[data-preview-ref]').count(),0);
  await q('[data-recent="wb-71b92bec79"]').click();
  await q('.version-bar [data-fork]').click();
  await q('[data-add-reference]').click();
  await q('.attach-preview input').fill('spec.json');
  await q('[data-artifact-index]:visible').click();
  assert.ok((await editor.inputValue()).length>10);
  await editor.fill('只引用商品发布规则');
  await q('[data-confirm-ref]').click();
  await q('#home-idea').fill('根据这条规则补充边界用例。');
  await shot('attachments-project');
  await picker.setInputFiles({name:'ignore.txt',mimeType:'text/plain',buffer:Buffer.from('discard')});
  await q('[data-remove-ref="1"]').click();
  assert.equal(await p.locator('[data-preview-ref]').count(),1);
  await p.evaluate(()=>{
    const dt=new DataTransfer();
    dt.items.add(new File(['按最新价格排序'],'排序.md',{type:'text/markdown'}));
    document.querySelector('#home-idea').dispatchEvent(new DragEvent('drop',{dataTransfer:dt,bubbles:true,cancelable:true}));
  });
  await q('[data-preview-ref="1"]').waitFor();
  await q('.compose-next').click();
  await q('.sent-files').waitFor();
  assert.equal(requests[2].source_id,'wb-71b92bec79');
  assert.deepEqual(requests[2].attachments,[{name:'WB03 · spec.json',kind:'artifact',text:'只引用商品发布规则'},
    {name:'排序.md',text:'按最新价格排序',kind:'text'}]);
  console.log('PASS docx, excerpts, paste image, model guard, retry, isolated drafts, project reference and drop');
};
