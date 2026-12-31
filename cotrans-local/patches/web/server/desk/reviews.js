'use strict';
let reviewState=null, reviewInputs=[], reviewDirty=false;
const reviewImages=new Map();
function reviewElement(tag,text){const el=document.createElement(tag);if(text!==undefined)el.textContent=text;return el}
async function reviewFetch(path,options={}){
 const r=await fetch('/api/reviews'+path,{cache:'no-store',...options});
 if(r.status===401){$('accountBtn').click();throw Error('請先登入後使用訂正資料。')}
 if(!r.ok){const e=await r.json().catch(()=>({}));throw Error(typeof e.detail==='string'?e.detail:'無法讀取或保存訂正資料。')}
 return r.json();
}
function reviewStatus(text){$('reviewStatus').textContent=text}
async function showReviewHistory(){
 if(reviewDirty&&!confirm('尚有未保存的訂正，確定離開嗎？'))return;reviewDirty=false;
 const dialog=$('reviewDialog');if(!dialog.open)dialog.showModal();
 $('reviewRender').hidden=true;$('reviewVersions').replaceChildren();$('reviewComparison').replaceChildren();$('reviewComparison').style.display='none';$('reviewSave').hidden=true;$('reviewBody').replaceChildren();reviewState=null;reviewStatus('正在讀取訂正紀錄…');
 try{
  const pages=await reviewFetch('');
  $('reviewTitle').textContent='逐框翻譯訂正紀錄';
  for(const page of pages){
   const button=reviewElement('button',page.filename+' · '+engineLabel(page.model)+' · '+page.frames+' 框／已核對 '+page.approved+' 框 · '+new Date(page.created).toLocaleString());
   button.type='button';button.style.display='block';button.style.margin='8px 0';button.onclick=()=>openCorrections(page.id);
   $('reviewBody').append(button);
  }
  reviewStatus(pages.length?'顯示最近 500 頁以內的紀錄。只有已勾選核對的日文→繁中框會匯出。':'尚無紀錄。請先完成一頁新的圖片翻譯。');
 }catch(e){reviewStatus(e.message)}
}
async function openCorrections(id,preview){
 if(reviewDirty&&!confirm('尚有未保存的訂正，確定離開嗎？'))return;reviewDirty=false;
 if(preview&&!reviewImages.has(id))reviewImages.set(id,{source:URL.createObjectURL(preview.original),translated:preview.previewURL});
 const dialog=$('reviewDialog');if(!dialog.open)dialog.showModal();
 $('reviewBody').replaceChildren();$('reviewRender').hidden=true;$('reviewVersions').replaceChildren();$('reviewComparison').replaceChildren();$('reviewComparison').style.display='none';$('reviewSave').hidden=true;reviewStatus('正在載入逐框資料…');
 try{
  const page=await reviewFetch('/'+encodeURIComponent(id));reviewState=page;reviewInputs=[];
  $('reviewTitle').textContent=page.filename+' · '+engineLabel(page.model);
  const imageURLs=reviewImages.get(id)||(page.original_available?{translated:'/api/reviews/'+id+'/images/original'}:null);
  if(imageURLs){
   const wrapper=reviewElement('div');wrapper.style.cssText='position:relative;max-width:500px;margin:auto';
   const image=reviewElement('img');image.src=imageURLs.source||imageURLs.translated;image.alt='頁面與框編號';image.style.cssText='width:100%;display:block';wrapper.append(image);
   const choice=reviewElement('select');for(const [value,text] of [['source','原圖（日文）'],['translated','模型譯圖']]){if(!imageURLs[value])continue;const option=reviewElement('option',text);option.value=value;choice.append(option)}
   choice.onchange=()=>{image.src=imageURLs[choice.value]};$('reviewBody').append(choice);
   for(const frame of page.frames){
    const marker=reviewElement('button',String(frame.index+1));marker.type='button';marker.title='跳至第 '+(frame.index+1)+' 框';
    marker.style.cssText='position:absolute;background:#ff593d;color:white;border:1px solid white;min-width:26px;padding:2px;left:'+Math.max(0,Math.min(95,100*frame.bounds[0]/page.width))+'%;top:'+Math.max(0,Math.min(95,100*frame.bounds[1]/page.height))+'%';
    marker.onclick=()=>document.getElementById('correction-frame-'+frame.index)?.scrollIntoView({block:'center'});wrapper.append(marker);
   }
   $('reviewBody').append(wrapper);
  }
  for(const frame of page.frames){
   const i=frame.index,edit=page.edits[String(i)]||{};
   const box=reviewElement('fieldset');box.id='correction-frame-'+i;box.style.cssText='margin:16px 0;padding:14px;border:1px solid #ccc;border-radius:10px';
   box.append(reviewElement('legend','第 '+(i+1)+' 框'));
   const context=page.frames.slice(Math.max(0,i-2),i).map(f=>'#'+(f.index+1)+' '+f.source).join('\n')||'（本頁開頭）';
   const next=page.frames.slice(i+1,i+3).map(f=>'#'+(f.index+1)+' '+f.source).join('\n')||'（本頁結尾）';
   box.append(reviewElement('p','前文（日文 OCR）：'+context),reviewElement('p','原始日文 OCR：'+frame.source),reviewElement('p','模型原譯：'+frame.original),reviewElement('p','後文（日文 OCR）：'+next));
   const source=reviewElement('textarea');source.value=edit.source??frame.source;source.maxLength=4000;source.rows=2;
   const target=reviewElement('textarea');target.value=edit.corrected??frame.original;target.maxLength=4000;target.rows=2;
   for(const [caption,input] of [['訓練用日文（可校正 OCR，原始辨識會保留）',source],['我的修正版',target]]){
    const label=reviewElement('label',caption);input.style.cssText='display:block;width:100%;box-sizing:border-box';label.append(input);box.append(label);
   }
   const approved=reviewElement('input');approved.type='checkbox';approved.checked=!!edit.approved;
   for(const input of [source,target])input.oninput=()=>{reviewDirty=true;approved.checked=false};
   approved.onchange=()=>{reviewDirty=true};
   const label=reviewElement('label');label.append(approved,document.createTextNode(' 已核對日文與譯文，納入訓練匯出'));box.append(label);
   reviewInputs.push({frame:i,source,target,approved});$('reviewBody').append(box);
  }
  $('reviewSave').hidden=!page.frames.length;
  $('reviewRender').hidden=false;$('reviewRender').disabled=!page.render_available;
  renderReviewVersions(page);
  reviewStatus('修改後請按「保存訂正」。保存後可按「產生修正譯圖」重新排版。原始譯圖與修正版分開保留；訓練匯出仍需勾選核對。'+(page.render_available?'':'此頁為舊紀錄或未使用支援的排版方式，需重新翻譯一次才能重繪。')+'');
 }catch(e){reviewStatus(e.message)}
}
$('reviewHistory').onclick=showReviewHistory;
$('reviewBack').onclick=showReviewHistory;
$('reviewClose').onclick=()=>{if(!reviewDirty||confirm('尚有未保存的訂正，確定關閉嗎？')){reviewDirty=false;$('reviewDialog').close()}};
$('reviewDialog').addEventListener('cancel',e=>{if(reviewDirty){e.preventDefault();reviewStatus('尚有未保存的訂正，請先保存或使用關閉按鈕。')}});
window.addEventListener('beforeunload',e=>{if(reviewDirty){e.preventDefault();e.returnValue=''}});
$('reviewSave').onclick=async()=>{
 if(!reviewState)return;
 $('reviewSave').disabled=true;reviewStatus('正在保存…');
 try{
  const data=await reviewFetch('/'+reviewState.id,{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({revision:reviewState.revision,edits:reviewInputs.map(r=>({frame:r.frame,source:r.source.value,corrected:r.target.value,approved:r.approved.checked}))})});
  reviewState.revision=data.revision;reviewDirty=false;reviewStatus('已保存 '+data.saved+' 框。只有已核對的框會加入 JSONL。');
 }catch(e){reviewStatus(e.message)}finally{$('reviewSave').disabled=false}
};
$('reviewExportModel').onchange=()=>{$('reviewExport').href='/api/reviews/export.jsonl?model='+encodeURIComponent($('reviewExportModel').value)};

$('reviewExport').onclick=e=>{if(reviewDirty){e.preventDefault();reviewStatus('尚有未保存的訂正，請先保存後再匯出。')}};

function reviewImageURL(page,version,download=false){return '/api/reviews/'+page+'/images/'+version+(download?'?download=true':'')}
function renderReviewVersions(page){
 const panel=$('reviewVersions');panel.replaceChildren();
 if(page.original_available){const a=reviewElement('a','下載原始譯圖');a.href=reviewImageURL(page.id,'original',true);a.download='original.png';panel.append(a)}
 const versions=page.renders||[];
 if(!versions.length)return;
 const picker=reviewElement('select');picker.setAttribute('aria-label','修正譯圖版本');
 for(const v of versions){const option=reviewElement('option','訂正版本 '+v.revision+' · '+new Date(v.created).toLocaleString());option.value=v.id;picker.append(option)}
 const download=reviewElement('a','下載修正譯圖');download.download='corrected.png';
 const compare=reviewElement('button','並排比較原譯與修正版');compare.type='button';
 function draw(){
  const body=$('reviewComparison');body.replaceChildren();body.style.cssText='display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:12px';
  for(const [label,version] of [['原始模型譯圖','original'],['修正版（訂正版本 '+versions.find(v=>v.id===picker.value).revision+'）',picker.value]]){
   const figure=reviewElement('figure'),caption=reviewElement('figcaption',label),img=reviewElement('img');img.src=reviewImageURL(page.id,version);img.alt=label;img.style.width='100%';figure.style.margin='0';figure.append(caption,img);body.append(figure);
  }
 }
 picker.onchange=()=>{download.href=reviewImageURL(page.id,picker.value,true);if($('reviewComparison').style.display!=='none')draw()};
 download.href=reviewImageURL(page.id,versions[0].id,true);compare.onclick=draw;panel.append(document.createTextNode(' · '),picker,download,compare);
}
$('reviewRender').onclick=async()=>{
 if(!reviewState)return;
 if(reviewDirty){reviewStatus('請先保存訂正，再產生修正譯圖。');return}
 $('reviewRender').disabled=true;reviewStatus('正在使用已保存的訂正重新排版，不會重跑模型翻譯…');
 const page=reviewState;
 try{
  const version=await reviewFetch('/'+page.id+'/render',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({revision:page.revision})});
  await openCorrections(page.id);reviewStatus('已產生訂正版本 '+version.revision+' 的譯圖，可下載或並排比較。原始譯圖未變更。');
 }catch(e){reviewStatus(e.message)}finally{$('reviewRender').disabled=!reviewState?.render_available}
};
