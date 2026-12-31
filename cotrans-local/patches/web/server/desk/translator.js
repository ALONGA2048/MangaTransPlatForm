'use strict';
const form=$('config'), queue=[], translated=[];
const isLocal=engine=>engine==='hymt'||engine==='hymt7b';
const modelKey=config=>config.translator.translator==='hymt'?(config.translator.hymt_model==='7b'?'hymt7b':'hymt'):config.translator.translator;
const engineLabel=engine=>engine==='hymt7b'?'Hy-MT3 7B Q4_K_M':isLocal(engine)?'Hy-MT3 1.8B Q8_0':'Claude API';
const settingsKey='manga-translator-settings';
const fields={
 resolution:'detectionResolution',detector:'textDetector',ratio:'customUnclipRatio',
 threshold:'customBoxThreshold',mask:'maskDilationOffset',direction:'renderTextDirection',
 size:'inpaintingSize',paint:'inpainter',language:'targetLanguage',engine:'translator'
};
function saveOptions(){
 const values={};
 for(const [key,setting] of Object.entries(fields)) values[setting]=form.elements[key].value;
 localStorage.setItem(settingsKey,JSON.stringify(values));
}
function restoreOptions(){
 const values=JSON.parse(localStorage.getItem(settingsKey)||'{}');
 for(const [key,setting] of Object.entries(fields)){
   const input=form.elements[key];
   if(values[setting]==null)continue;
   input.value=values[setting];
   if(!input.value||!input.validity.valid)input.value=input.defaultValue||input.querySelector('[selected],option').value;
 }
}
restoreOptions();
const usesHorizontalLayout=()=>['ENG','KOR'].includes(form.elements.language.value);
function engineNote(engine){
 return isLocal(engine)?homeText('Hy-MT3 在私有伺服器翻譯，不會傳送至 Anthropic。書名採直接翻譯。首次使用或切換模型需等待載入，同時只載入一個模型。'):homeText('辨識文字會傳送至 Anthropic，按 Claude API 用量計費。');
}
$('bookEngine').onchange=()=>{$('bookContextField').hidden=!isLocal($('bookEngine').value);$('bookNote').textContent=engineNote($('bookEngine').value)+homeText(' 翻譯期間請保持頁面開啟。')};
function updateDirection(){
 $('contextField').hidden=!isLocal(form.elements.engine.value);
 $('engineNote').textContent=engineNote(form.elements.engine.value);
 const locked=usesHorizontalLayout();
 form.elements.direction.hidden=locked;
 form.elements.direction.disabled=locked;
 $('horizontalDirection').hidden=!locked;
}
updateDirection();
form.onchange=()=>{updateDirection();if(form.checkValidity())saveOptions()};
form.onreset=()=>setTimeout(()=>{updateDirection();saveOptions()});
function buildConfig(engine=form.elements.engine.value,notes=$('mtContext').value){
 const v=Object.fromEntries(Object.keys(fields).map(key=>[key,form.elements[key].value]));
 return {
   ocr:{ocr:'mocr',use_mocr_merge:true},
   detector:{detector:v.detector,detection_size:+v.resolution,box_threshold:+v.threshold,unclip_ratio:+v.ratio},
   force_simple_sort:true,
   render:{direction:usesHorizontalLayout()?'horizontal':v.direction,font_color:'000000:FFFFFF'},
   translator:{translator:isLocal(engine)?'hymt':engine,...(isLocal(engine)?{hymt_context:notes.trim(),hymt_model:engine==='hymt7b'?'7b':'1.8b'}:{}),target_lang:v.language,enable_post_translation_check:false,no_text_lang_skip:true},
   inpainter:{inpainter:v.paint,inpainting_size:+v.size},
   mask_dilation_offset:+v.mask
 };
}
function preview(file){
 const img=new Image();
 img.src=URL.createObjectURL(file);
 img.alt=file.name;
 return img;
}
function row(item){
 const div=document.createElement('div');
 const name=document.createElement('span');
 name.textContent=item.file.name;
 const remove=document.createElement('button');
 remove.innerHTML=icon('close');
 remove.setAttribute('aria-label',workbenchText('移除 {name}',{name:item.file.name}));
 remove.onclick=()=>{
    URL.revokeObjectURL(item.img.src);
    queue.splice(queue.indexOf(item),1);
    div.remove();
 };
 div.append(item.img,name,remove);
 $('queue').append(div);
}
function enqueue(files){
 if($('run').disabled)return;
 workbenchMessages.delete('message');$('message').textContent='';
 $('process').hidden=true;
 for(const file of order(files)){
   if(!/^image\/(png|jpeg|webp)$/.test(file.type)){
      setWorkbenchText('message','僅支援 JPG、PNG、WebP 格式。');continue
   }
   const item={file,img:preview(file)};
   queue.push(item);row(item);
 }
}
$('source').onchange=e=>{enqueue(e.target.files);e.target.value=''};
const drop=$('drop');
drop.ondragover=e=>{e.preventDefault();drop.classList.add('over')};
drop.ondragleave=()=>drop.classList.remove('over');
drop.ondrop=e=>{e.preventDefault();drop.classList.remove('over');enqueue(e.dataTransfer.files)};
window.addEventListener('paste',e=>{if(!$('translate').hidden&&e.clipboardData.files.length)enqueue(e.clipboardData.files)});
let lastBatch=[],lastConfig;
$('repeatBatch').onclick=()=>{
 if(queue.length){setWorkbenchText('message','請先處理或移除待翻譯的圖片。');return}
 form.elements.engine.value=modelKey(lastConfig)==='hymt'?'hymt7b':'hymt';
 form.elements.language.value=lastConfig.translator.target_lang;
 updateDirection();
 enqueue(lastBatch);
 $('message').textContent=homeText('已載入上批原圖，請確認模型與設定後按開始。')+engineNote(form.elements.engine.value);
};
const comparePages=$('comparePages');
$('closeCompare').onclick=()=>comparePages.close();
comparePages.onclose=()=>comparePages.querySelector('div').replaceChildren();
function result(file){
 if(translated.length&&translated[0].lang!==file.lang){
    for(const old of $('results').querySelectorAll('img'))URL.revokeObjectURL(old.src);
    translated.length=0;
 }
 if(!translated.length)$('results').replaceChildren();
 translated.push(file);
 const img=preview(file);
 const link=document.createElement('a');
 link.target='_blank';link.rel='noopener';link.href=img.src;
 link.append(img,document.createTextNode(file.name));
 const download=document.createElement('a');
 download.href=img.src;download.download=file.name;download.textContent=homeText('下載');
 const div=document.createElement('div');
 file.previewURL=img.src;
 div.append(link);
 const timing=document.createElement('p');timing.dataset.workbenchTiming=JSON.stringify({model:engineLabel(file.engine),seconds:file.elapsed.toFixed(1)});timing.textContent=workbenchText('{model} · {seconds} 秒（含等候、模型載入、辨識與排版）',JSON.parse(timing.dataset.workbenchTiming));div.append(timing);
 if(file.review?.id){
  const review=document.createElement('button');review.type='button';review.textContent='逐框訂正';
  review.onclick=()=>openCorrections(file.review.id,file);div.append(review);
 }else if(file.review?.error){const warning=document.createElement('p');warning.textContent=file.review.error;div.append(warning)}
 const other=translated.findLast(old=>old.original===file.original&&old.engine!==file.engine);
 if(other){
   const compare=document.createElement('button');
   compare.textContent=homeText('並排比較');
   compare.onclick=()=>{
     comparePages.querySelector('div').replaceChildren(...[other,file].map(page=>{
       const figure=document.createElement('figure'),caption=document.createElement('figcaption'),image=new Image();
       caption.textContent=workbenchText('{model} · {seconds} 秒（總耗時）',{model:engineLabel(page.engine),seconds:page.elapsed.toFixed(1)});
       image.src=page.previewURL;image.alt=page.name;
       figure.append(caption,image);return figure;
     }));
     comparePages.showModal();
   };
   div.append(compare);
 }
 div.append(download);$('results').append(div);
 $('addResult').hidden=user?.role!=='admin';
}
$('addResult').onclick=()=>{
 const latest=translated.at(-1);
 const pages=translated.filter(page=>page.engine===latest.engine);
 newBook(pages,titleOf(pages[0].original),latest.lang);
};
const phases={
 'detection':[12,homeText('偵測文字框')],ocr:[28,homeText('辨識文字')],textline_merge:[44,homeText('合併文字框')],
 translating:[52,homeText('翻譯中')],'after-translating':[70,homeText('整理譯文')],
 'mask-generation':[75,homeText('建立遮罩')],inpainting:[82,homeText('修補背景')],rendering:[92,homeText('排版繪製')],
 finished:[97,homeText('接收譯圖')],downscaling:[98,homeText('縮放譯圖')]
};
function displayProgress(value,label,state='active'){
 const panel=$('process');
 panel.hidden=false;
 panel.dataset.state=state;
 setWorkbenchText('phase',label);
 $('meter').value=value;
 setWorkbenchText('percent',value>0&&value<100?'約 {n}%':'{n}%',{n:value});
}
function checkTranslationAccess(response){
 if(response.status===401){
   user=null;
   updateAccountControls();
   $('accountBtn').click();
   $('accountStatus').textContent=homeText('請先登入後再使用辨識翻譯；登入後可重新按下開始。');
   throw Error(homeText('請先登入後再使用辨識翻譯；已選圖片會保留。'));
 }
 if(response.status===403)throw Error(homeText('此操作未獲授權，請使用同一個網址重新登入後再試。'));
}
async function readTranslation(data,report){
 const local=JSON.parse(data.get('config')).translator.translator==='hymt';
 const hint=local?homeText('請檢查圖片與私有伺服器 Hy-MT3 服務。'):homeText('請檢查圖片、金鑰及 Claude 額度。');
 const response=await fetch('/translate/with-form/image/stream',{method:'POST',body:data});
 checkTranslationAccess(response);
 if(!response.ok)throw Error(workbenchText('翻譯失敗（HTTP {status}）。',{status:response.status})+hint);
 const stream=response.body.getReader();
 const decode=new TextDecoder();
 // Cotrans streams a 1-byte event and a big-endian uint32 payload length.
 // One event may span several HTTP chunks.
 const header=new Uint8Array(5);
 let bytes=0,payload,used=0,reviewRecord=null;
 try{
   while(true){
     const {done,value}=await stream.read();
     if(done)throw Error(homeText('連線中斷，未收到完整的譯圖。'));
     let offset=0;
     while(offset<value.length){
       if(bytes<5){
          const size=Math.min(5-bytes,value.length-offset);
          header.set(value.subarray(offset,offset+size),bytes);
          offset+=size;bytes+=size;
          if(bytes<5)continue;
          const length=new DataView(header.buffer).getUint32(1,false);
          if(length>128*1024*1024)throw Error(homeText('回傳資料超過 128 MiB，請降低解析度後重試。'));
          payload=new Uint8Array(length);used=0;
       }
       const size=Math.min(payload.length-used,value.length-offset);
       payload.set(value.subarray(offset,offset+size),used);
       used+=size;offset+=size;
       if(used!==payload.length)continue;
       bytes=0;
       if(header[0]===5){reviewRecord=JSON.parse(decode.decode(payload));continue}
       if(header[0]===0){
          if(payload.length<100||!([137,80,78,71,13,10,26,10].every((b,i)=>b===payload[i])))throw Error(homeText('伺服器未傳回完整的譯圖。'));
          const blob=new Blob([payload],{type:'image/png'});
          await createImageBitmap(blob).then(img=>img.close());
          blob.reviewRecord=reviewRecord;
          return blob;
       }
       const status=decode.decode(payload).trim();
       if(header[0]===2||status.startsWith('error')||status==='cancelled')throw Error(homeText('辨識翻譯失敗。')+hint);
       if(header[0]===3)report(2,workbenchText('排隊中 · 順位 {n}',{n:status}));
       else if(header[0]===4)report(3,homeText('等候辨識服務'));
       else if(header[0]===1&&status==='translating')report(52,local?homeText('Hy-MT3 私有伺服器翻譯中'):homeText('Claude 翻譯中'));
       else if(header[0]===1&&Object.hasOwn(phases,status))report(...phases[status]);
     }
   }
 }finally{await stream.cancel().catch(()=>{});stream.releaseLock()}
}

form.onsubmit=async e=>{
 e.preventDefault();
 const message=$('message');
 if(!queue.length){setWorkbenchText('message','請先選擇要翻譯的圖片。');return}
 const config=buildConfig();
 displayProgress(0,homeText('正在準備…'));
 saveOptions();
 const inputs=document.querySelectorAll('#config input,#config textarea,#config select,#config button,#queue button,#source,#repeatBatch');
 inputs.forEach(el=>el.disabled=true);
 try{
   setWorkbenchText('message','正在確認翻譯服務…');
   if(isLocal(modelKey(config)))displayProgress(0,homeText('首次使用或切換模型需要載入，請稍候'));
   if(config.translator.translator==='hymt'){
     const service=await fetch('/hymt/status',{cache:'no-store'});
     checkTranslationAccess(service);
     if(!service.ok)throw Error(workbenchText('無法查詢 {model} 狀態（HTTP {status}），請稍後再試。',{model:'Hy-MT3',status:service.status}));
     if(!(await service.json()).ready)throw Error(homeText('Hy-MT3 尚未就緒，請稍後重試或檢查 Docker 的 hymt 服務。'));
   }else{
   const key=await fetch('/claude/status',{cache:'no-store'});
   checkTranslationAccess(key);
   if(!key.ok)throw Error(workbenchText('無法查詢 {model} 狀態（HTTP {status}），請稍後再試。',{model:'Claude',status:key.status}));
   if(!(await key.json()).configured)throw Error(homeText('請先在 cotrans-local/.env 設定 ANTHROPIC_API_KEY。'));
   }
   const total=queue.length;
   lastBatch=queue.map(item=>item.file);
   lastConfig=structuredClone(config);
   for(let n=1;n<=total;n++){
     const {file,img}=queue[0];
     setWorkbenchText('message','正在辨識與翻譯第 {n} / {total} 頁：{name}',{n,total,name:file.name});
     const data=new FormData();
     data.append('image',file);
     data.append('config',JSON.stringify(config));
     const progress=(fraction,stage)=>{
        const percent=Math.floor(100*(n-1+fraction/100)/total);
        displayProgress(Math.max($('meter').value,percent),workbenchText('第 {n} / {total} 頁 · {stage}',{n,total,stage:homeText(stage)}));setWorkbenchText('phase','第 {n} / {total} 頁 · {stage}',{n,total,stage});
     };
     progress(1,homeText('正在上傳'));
     const started=performance.now();
     const blob=await readTranslation(data,progress);
     const elapsed=(performance.now()-started)/1000;
     progress(99,homeText('已完成'));
     const output=new File([blob],titleOf(file)+'-'+modelKey(config)+'.png',{type:blob.type});
     output.lang=config.translator.target_lang;
     output.original=file;
     output.engine=modelKey(config);
     output.elapsed=elapsed;
     output.review=blob.reviewRecord;
     result(output);
     $('repeatBatch').hidden=!form.elements.engine.querySelector('[value=hymt]');
     URL.revokeObjectURL(img.src);queue.shift();$('queue').firstElementChild.remove();
   }
   $('process').hidden=true;
   setWorkbenchText('message','已完成 {total} 頁翻譯。可按「換模型重用上批原圖」比較 1.8B／7B；各頁顯示總耗時。',{total});
 }catch(err){displayProgress($('meter').value,homeText('處理中斷'),'error');workbenchMessages.delete('message');message.textContent=err.message}
 finally{inputs.forEach(el=>el.disabled=false);updateDirection()}
};

function refreshTranslationLanguage(){
 updateDirection();
 refreshWorkbenchMessages();
 $('queue').querySelectorAll('button').forEach((button,index)=>{
    if(queue[index])button.setAttribute('aria-label',workbenchText('移除 {name}',{name:queue[index].file.name}));
 });
 document.querySelectorAll('[data-workbench-timing]').forEach(element=>element.textContent=workbenchText('{model} · {seconds} 秒（含等候、模型載入、辨識與排版）',JSON.parse(element.dataset.workbenchTiming)));
}
document.addEventListener('workbenchlanguagechange',refreshTranslationLanguage);
refreshTranslationLanguage();
