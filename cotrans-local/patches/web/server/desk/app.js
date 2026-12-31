'use strict';
const $ = id => document.getElementById(id);
const paths = {
 home:'M3 10 12 3l9 7v10a1 1 0 0 1-1 1h-5v-7H9v7H4a1 1 0 0 1-1-1Z',
 scan:'M3 8V4h4m10 0h4v4M3 16v4h4m10 0h4v-4M7 8h10m-5 0v9m-3 0h6',
 search:'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0Zm-2 5 6 6',
 plus:'M5 12h14M12 5v14', prev:'M15 5l-7 7 7 7', next:'M9 5l7 7-7 7',
 down:'M6 9l6 6 6-6', close:'M6 6l12 12M6 18 18 6',
 bookmark:'M6 4q0-1 1-1h10q1 0 1 1v17l-6-4-6 4Z',
 spark:'M10 3q1 8 8 9-7 1-8 9-1-8-8-9 7-1 8-9ZM19 2v6m-3-3h6',
 book:'M12 6Q7 3 2 4v15q5-1 10 2 5-3 10-2V4q-5-1-10 2v15',
 filter:'M3 5h18M6 12h12M9 19h6',external:'M14 3h7v7M21 3 10 14M10 5H4v15h15v-6',
 expand:'M3 9V3h6m6 0h6v6M3 15v6h6m6 0h6v-6',
 upload:'M12 16V3m-6 6 6-6 6 6M3 15v6h18v-6',
 sliders:'M3 6h4m4 0h10M3 18h10m4 0h4M7 3v6h4V3ZM13 15v6h4v-6Z'
};
function icon(key,size=20){
 return '<svg aria-hidden="true" width="'+size+'" height="'+size+'" viewBox="0 0 24 24" stroke="currentColor" fill="none" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round"><path d="'+paths[key]+'"/></svg>';
}
document.querySelectorAll('[data-icon]').forEach(el=>el.insertAdjacentHTML('afterbegin',icon(el.dataset.icon,el.closest('nav')?22:19)));
const favs=new Set(JSON.parse(localStorage.getItem('desk-stars')||'[]'));
const shelf=$('books'), search=$('query'), category=$('category');
let current, slide=0, saved=false, userBooks=[];
let featuredBooks=[];
const publisherArt={
 'oshi-1':'https://images.yenpress.com/imgs/9781975363178.jpg?h=612&s=0f9dc51aa837550de28a37c7fd0468d6&type=books&w=408',
 '61d932ef2144d9c154152ed30246b117':'https://images.yenpress.com/imgs/9781975325183.jpg?h=612&s=5d01cc6cd027cb48a56b59e521cd260d&type=books&w=408',
 'd760e5f14a0bdebabafe4f3f76ec5722':'https://img.hanmoto.com/bd/img/9784813765448.jpg',
 '6a56c8d909341c2bb99abfa8248d30d9':'https://production.image.azuki.co/7b765132-4b52-4c14-b8ac-cbcf589d6f78/800_5-7.webp'
};
const languageKey='desk-content-language';
const languages=new Map([...document.querySelectorAll('#config [name=language] option')].map(o=>[o.value,o.textContent]));
const initialLanguage=languages.keys().next().value;
let shelfLang=localStorage.getItem(languageKey);
if(!languages.has(shelfLang))shelfLang=initialLanguage;
const libraryApi='/api/library';
let sharedBooks=[], user=null;
let libraryError=null;
const translationFolder='/result/oshi-1-cht/';
const backupFolder='/desk/library/oshi-1-cht/';
const stageLabels={
 upload:'上傳圖片',detection:'文字偵測',ocr:'辨識日文',textline_merge:'整理文字框',
 translating:'翻譯',inpainting:'修補背景',rendering:'直排繪製',finished:'輸出譯圖',
 'mask-generation':'建立遮罩', 'after-translating':'整理譯文', saved:'儲存完成'
};
function refreshShelf(){
 const previous=category.value;
 setupLanguages();
 if([...category.options].some(o=>o.value===previous))category.value=previous;
 listing();
 if($('languages').open){
    for(const option of $('languageChoices').children){
       const amount=available().filter(b=>(b.lang||initialLanguage)===option.value).length;
       option.lastElementChild.textContent=homeText('{n} 部',amount);
    }
 }
 if(location.hash.startsWith('#read/')&&!current)route();
}
async function watchTranslation(){
 const banner=$('chapterJob');
 let delay=4500;
 try{
   let res=await fetch(translationFolder+'status.json',{cache:'no-store'});
   if(res.status===404){
      res=await fetch(backupFolder+'status.json',{cache:'no-store'});
      if(res.status===404){banner.hidden=true;setTimeout(watchTranslation,12000);return}
   }
   if(!res.ok)throw Error('status');
   const state=await res.json();
   const count=state.done;
   if(!Number.isInteger(count)||count<0||count>41||state.total!==41)return;
   if(state.state==='done'&&count===41){
      banner.hidden=true;
      await loadSharedBooks();
      return;
   }
   banner.hidden=false;
   $('chapterProgress').value=count;
   $('overall').textContent=count+' / 41 頁 · '+Math.floor(count*100/41)+'%';
   if(state.state==='error'){
      $('jobStage').textContent='第 '+state.page+' 頁處理中斷，已保留完成的頁面';
      delay=20000;
   }else if(Date.now()/1000-state.time>900){
      $('jobStage').textContent='進度暫未更新，已保留完成的頁面';
   }else{
      $('jobStage').textContent='第 '+state.page+' 頁 · '+(stageLabels[state.stage]||'處理中');
   }
 }catch{
   if(!banner.hidden)$('jobStage').textContent='正在重新取得進度…';
   delay=12000;
 }
 setTimeout(watchTranslation,delay);
}

function setupLanguages(){
 homeStaticText();
 updateAccountControls();
 $('languageName').textContent=homeLanguageName[shelfLang];
 $('switchLang').setAttribute('aria-label',homeText('切換漫畫語言')+': '+homeLanguageName[shelfLang]);
 const genres=new Set(all().map(book=>book.genre));
 category.replaceChildren(new Option(homeText('全部類型'),''));
 for(const genre of genres) category.add(new Option(genre,genre));
}
function changeLanguage(lang){
 shelfLang=lang;
 localStorage.setItem(languageKey,lang);
 setupLanguages();
 clearFilter();
 if(current && !all().some(b=>b.id===current.id)){
   $('paper').replaceChildren();
   location.hash='home';
 }else if(!current && location.hash.startsWith('#read/')){
   route();
 }
 document.dispatchEvent(new Event('workbenchlanguagechange'));
}
function openLanguages(){
 $('languageChoices').replaceChildren();
 for(const lang of languages.keys()){
    const option=document.createElement('button');
    option.value=lang;
    option.setAttribute('aria-pressed',shelfLang===lang);
    const count=document.createElement('small');
    count.textContent=homeText('{n} 部',available().filter(b=>(b.lang||initialLanguage)===lang).length);
    option.append(document.createTextNode(homeLanguageName[lang]),count);
    option.onclick=()=>{changeLanguage(lang);$('languages').close()};
    $('languageChoices').append(option);
 }
 $('languages').showModal();
 $('languageChoices').querySelector('[aria-pressed=true]').focus();
}
$('switchLang').onclick=openLanguages;
$('languages').oncancel=e=>{if(!localStorage.getItem(languageKey))e.preventDefault()};
for(const [code,label] of languages)$('bookLang').add(new Option(label,code));
function available(){
 return [...sharedBooks,...userBooks];
}
const all=()=>available().filter(b=>(b.lang||initialLanguage)===shelfLang);
const seriesKey=b=>b.series_id||b.id;
const chapterOrder=(a,b)=>(a.chapter_number||1)-(b.chapter_number||1);
function chapterLabel(book){
 const number=homeText('第 {n} 話',book.chapter_number||1);
 const subtitle=(book.author||'').replace(/^第\s*\d+\s*話\s*(?:·\s*)?/,'');
 return subtitle?number+' · '+subtitle:number;
}
function sameSeries(book){
 return sharedBooks.filter(b=>seriesKey(b)===seriesKey(book)&&b.lang===book.lang).sort(chapterOrder);
}

function feature(n){
 if(!featuredBooks.length)return;
 slide=(n+featuredBooks.length)%featuredBooks.length;
 const book=featuredBooks[slide];
 $('featuredTitle').textContent=book.title;
 $('featuredTitle').title=book.title;
 $('tagline').textContent=chapterLabel(book)+' · '+homeText('{n} 頁',book.pages.length);
 const cover=$('featureCover');
 const fallback=book.coverUrl||book.pages[0];
 cover.onerror=()=>{
    cover.onerror=null;
    cover.src=fallback;
 };
 cover.src=publisherArt[seriesKey(book)]||fallback;
 $('featureNav').hidden=featuredBooks.length<2;
 $('dots').replaceChildren();
 featuredBooks.forEach((entry,k)=>{
   const dot=document.createElement('button');
   dot.setAttribute('aria-label',entry.title);
   dot.setAttribute('aria-current',slide===k?'true':'false');
   dot.classList.toggle('current',slide===k);
   dot.onclick=()=>feature(k);
   $('dots').append(dot);
 });
}
$('featureCover').onload=event=>{
 const cover=event.currentTarget;
 document.querySelector('#hero .art').style.setProperty('--feature-art','url("'+cover.currentSrc+'")');
};
$('prev').onclick=()=>feature(slide-1);
$('next').onclick=()=>feature(slide+1);
$('readFeature').onclick=()=>{
 if(featuredBooks[slide])location.hash='read/'+featuredBooks[slide].id;
};
function card(b){
 const article=document.createElement('article');
 const link=document.createElement('a');
 link.href='#read/'+b.id;
 const cover=document.createElement('span');
 cover.className='cover';
 cover.style.background='url('+(b.coverUrl||b.pages[0])+') center / cover';
 const title=document.createElement('strong'),meta=document.createElement('small');
 title.textContent=b.title;
 const chapters=b.shared?sameSeries(b):[];
 meta.textContent=chapters.length>1?b.genre+'　·　'+homeText('{n} 話',chapters.length):
    (b.author&&b.pages?chapterLabel(b):b.genre)+'　·　'+(b.pages?homeText('{n} 頁',b.pages.length):b.author);
 link.append(cover,title,meta);
 const mark=document.createElement('button');
 mark.className='mark';
 mark.innerHTML=icon('bookmark',17);
 mark.setAttribute('aria-label',homeText('收藏')+' '+b.title);
 const favoriteIds=chapters.length?chapters.map(book=>book.id):[b.id];
 const isFavorite=()=>favoriteIds.some(id=>favs.has(id));
 mark.setAttribute('aria-pressed',isFavorite());
 mark.onclick=()=>{
    if(isFavorite())favoriteIds.forEach(id=>favs.delete(id));else favs.add(b.id);
    localStorage.setItem('desk-stars',JSON.stringify([...favs]));
    mark.setAttribute('aria-pressed',isFavorite());
    if(saved) listing();
 };
 article.append(link,mark);
 return article;
}
function listing(){
 const term=search.value.trim().toLowerCase();
 const groups=new Map();
 for(const book of all().sort(chapterOrder)){
    const key=seriesKey(book);
    if(!groups.has(key))groups.set(key,[]);
    groups.get(key).push(book);
 }
 const matches=[...groups.values()].filter(books=>books.some(b=>(!category.value||category.value===b.genre)&&
    [b.author,b.title,b.genre].join(' ').toLowerCase().includes(term)))
    .filter(books=>!saved||books.some(b=>favs.has(b.id))).map(books=>books[0]);
 $('shelf').textContent=category.value&&!term&&!saved?category.value:homeText(term?'搜尋結果':saved?'我的收藏':'全部漫畫');
 const selectedSeries=featuredBooks[slide]&&seriesKey(featuredBooks[slide]);
 const recent=new Map();
 for(const book of all()){
    const key=seriesKey(book);
    const previous=recent.get(key);
    if(!previous||chapterOrder(book,previous)>0)recent.set(key,book);
 }
 featuredBooks=[...recent.values()];
 $('hero').hidden=!featuredBooks.length||!!term||saved||!!category.value;
 if(!$('hero').hidden)feature(Math.max(0,featuredBooks.findIndex(book=>seriesKey(book)===selectedSeries)));
 $('saved').setAttribute('aria-pressed',saved);
 shelf.replaceChildren(...matches.map(card));
 $('empty').hidden=matches.length>0||!!libraryError;
 $('libraryNotice').hidden=!libraryError;
 $('libraryMessage').textContent=libraryError?homeText(libraryError.status===401?'請先登入以查看書架漫畫。':'書架載入失敗，請重新載入。'):'';
 $('librarySignIn').hidden=libraryError?.status!==401;
 $('libraryRetry').hidden=!libraryError||libraryError.status===401;
}
search.oninput=category.onchange=listing;
$('saved').onclick=()=>{saved=!saved;listing()};
function clearFilter(){saved=false;search.value=category.value='';listing()}
$('resetSearch').onclick=clearFilter;
$('libraryLink').onclick=()=>{if(location.hash==='#home'||!location.hash){clearFilter();window.scrollTo(0,0)}};
function drawChapter(){
 const paper=$('paper');
 const strip=document.createDocumentFragment();
 current.pages.forEach((src,index)=>{
    const img=new Image();
    img.alt=current.title+' 第 '+(index+1)+' 頁';
    img.decoding='async';
    img.loading=index<2?'eager':'lazy';
    if(current.id==='oshi-1'||current.id==='oshi-1-cht'){
       img.width=836;img.height=1180;
    }else{
       // Reserve space for browser imports until their actual dimensions are known.
       img.style.aspectRatio='auto 2 / 3';
    }
    img.onload=updatePosition;
    img.src=src;
    strip.append(img);
 });
 paper.replaceChildren(strip);
 updatePosition();
}
let readingFrame=0;
let readerScrollY=window.scrollY;
function showReaderControls(show){
 $('reader').classList.toggle('controls-hidden',!show);
}
function updatePosition(){
 if(!current||readingFrame)return;
 readingFrame=requestAnimationFrame(()=>{
    readingFrame=0;
    if(!current)return;
    const pages=$('paper').querySelectorAll('img');
    if(!pages.length)return;
    const toolbarBottom=$('reader').classList.contains('controls-hidden')?0:$('readerToolbar').getBoundingClientRect().bottom;
    const mid=Math.max(innerHeight*.5,toolbarBottom+12);
    let lo=0,hi=pages.length-1;
    while(lo<hi){
       const middle=(lo+hi)>>1;
       if(pages[middle].getBoundingClientRect().bottom<mid)lo=middle+1;
       else hi=middle;
    }
    const atEnd=window.scrollY+innerHeight>=document.documentElement.scrollHeight-2;
    const index=atEnd?pages.length:lo+1;
    $('counter').textContent=index+' / '+pages.length;
    $('readMeter').max=pages.length;
    $('readMeter').value=index;
    $('counter').setAttribute('aria-label','閱讀進度 '+index+' / '+pages.length);
 });
}
window.addEventListener('scroll',()=>{
 if(current&&Math.abs(window.scrollY-readerScrollY)>4)showReaderControls(false);
 readerScrollY=window.scrollY;
 updatePosition();
},{passive:true});
window.addEventListener('resize',updatePosition);
let readerPointer=null;
$('reader').addEventListener('pointerdown',event=>{readerPointer={x:event.clientX,y:event.clientY,moved:false}});
$('reader').addEventListener('pointermove',event=>{
 if(readerPointer&&Math.hypot(event.clientX-readerPointer.x,event.clientY-readerPointer.y)>8)readerPointer.moved=true;
});
$('reader').addEventListener('click',event=>{
 if(event.target.closest('a,button,input,select,label')||readerPointer?.moved||window.getSelection()?.toString())return;
 showReaderControls(true);
 updatePosition();
});
$('reader').addEventListener('keydown',event=>{
 if(event.key==='Escape')showReaderControls(false);
 if(event.key==='Enter'&&event.target===$('paper'))showReaderControls(true);
});
$('paper').tabIndex=0;
$('paper').setAttribute('aria-label','漫畫閱讀區，按 Enter 顯示工具列');
$('zoom').onclick=()=>{
 const sheet=$('paper');
 const focus=[...sheet.children].find(x=>x.getBoundingClientRect().bottom>innerHeight/2);
 const ratio=focus?(innerHeight/2-focus.getBoundingClientRect().top)/focus.offsetHeight:0;
 const big=sheet.classList.toggle('large');
 $('zoom').innerHTML=icon('expand')+(big?'縮小':'放大');
 if(focus)window.scrollBy(0,focus.getBoundingClientRect().top+focus.offsetHeight*ratio-innerHeight/2);
 updatePosition();
};
function route(){
 const [dest,id]=location.hash.slice(1).split('/');
 current=dest==='read'?available().find(b=>b.id===id):null;
 const tab=current?'reader':dest==='translate'?'translate':'home';
 for(const key of ['home','reader','translate']) $(key).hidden=key!==tab;
 $('libraryLink').toggleAttribute('aria-current',tab!=='translate');
 $('toolLink').toggleAttribute('aria-current',tab==='translate');
 if(!current)$('paper').replaceChildren();
 if(current){
   $('bookName').textContent=current.title+(current.series_id?' · '+chapterLabel(current):
      current.pages&&current.author?' · '+current.author:'');
   drawChapter();
   const chapters=current.shared?sameSeries(current):[];
   const index=chapters.findIndex(b=>b.id===current.id);
   $('chapterPicker').hidden=chapters.length<2;
   $('chapterList').replaceChildren(...chapters.map(b=>new Option(chapterLabel(b),b.id)));
   $('chapterList').value=current.id;
   const previous=chapters[index-1], next=index>=0?chapters[index+1]:null;
   for(const [id,book,label] of [['previousChapter',previous,'上一話'],['nextChapter',next,'下一話']]){
      const link=$(id);
      link.hidden=!book;
      if(book){link.href='#read/'+book.id;link.textContent=label+' · 第 '+book.chapter_number+' 話'}
   }
   $('previousChapter').parentElement.hidden=!previous&&!next;
 }
 updateAccountControls();
 document.title=(current?.title||homeText(tab==='home'?'漫畫首頁':'辨識翻譯'))+' · '+homeText('漫譯所');
 window.scrollTo(0,0);
 readerScrollY=window.scrollY;
 showReaderControls(true);
}
$('chapterList').onchange=()=>location.hash='read/'+$('chapterList').value;
window.onhashchange=route;
document.onkeydown=e=>{
 if(e.target.matches('input,select,textarea')||document.querySelector('dialog[open]'))return;
 if(current){
    if(e.key==='Escape')location.hash='home';
 }else if(!$('home').hidden&&e.key==='/'&&!e.ctrlKey&&!e.metaKey){
    e.preventDefault();search.focus();
 }
};
function database(mode,action){
 return new Promise((resolve,reject)=>{
    const req=indexedDB.open('manga-desk',1);
    req.onupgradeneeded=()=>req.result.createObjectStore('shelf',{keyPath:'id'});
    req.onerror=()=>reject(req.error);
    req.onsuccess=()=>{
       const db=req.result;
       const tx=db.transaction('shelf',mode);
       const result=action(tx.objectStore('shelf'));
       tx.oncomplete=()=>{db.close();resolve(result.result)};
       tx.onabort=()=>{db.close();reject(tx.error)};
    };
 });
}
function addBook(b){
 userBooks.unshift({...b,localFiles:b.pages,pages:b.pages.map(file=>URL.createObjectURL(file))});
}
let pending=[], editing=null, importJob=null, importing=false;
function updateTargets(){
 const source=$('bookLang').value;
 for(const input of $('targetLanguages').querySelectorAll('input')){
    input.disabled=input.value===source;
    input.parentElement.hidden=input.disabled;
    if(input.disabled)input.checked=false;
 }
}
for(const [code,label] of languages){
 const option=document.createElement('label');
 const input=document.createElement('input');
 input.type='checkbox';
 input.value=code;
 option.append(input,document.createTextNode(' '+label));
 $('targetLanguages').append(option);
}
$('bookLang').onchange=()=>{
 updateTargets();
 if(!editing&&$('series').value)$('series').onchange();
};
$('series').onchange=()=>{
 const books=sharedBooks.filter(b=>seriesKey(b)===$('series').value).sort(chapterOrder);
 const currentLanguage=books.filter(b=>b.lang===$('bookLang').value);
 const reference=currentLanguage[0]||books[0];
 if(!reference){$('chapterNumber').value=1;return}
 $('name').value=reference.title;
 $('genreName').value=reference.genre;
 $('chapterNumber').value=Math.min(9999,Math.max(0,...currentLanguage.map(b=>b.chapter_number))+1);
};
async function newBook(pages,title,lang=shelfLang,book=null){
 if(user?.role!=='admin'){$('accountBtn').click();return}
 if(importJob){openUploadHistory();return}
 const options=await libraryRequest('/import-options').catch(()=>null);
 if($('importer').open||importJob)return;
 pending=pages;
 editing=book;
 $('bookForm').reset();
 $('bookEngine').value=$('config').elements.engine.value;
 $('bookEngine').onchange();
 $('bookFields').disabled=false;
 $('bookLang').value=lang;
 const groups=new Map();
 for(const entry of sharedBooks.filter(b=>languages.has(b.lang)).sort(chapterOrder)){
    const key=seriesKey(entry);
    if(!groups.has(key)||entry.lang===lang&&groups.get(key).lang!==lang)groups.set(key,entry);
 }
 $('series').replaceChildren(new Option('新增作品',''),...[...groups].map(([key,b])=>new Option(b.title,key)));
 $('seriesField').hidden=$('numberField').hidden=$('translationChoices').hidden=!!book||!options;
 $('coverField').hidden=!options;
 updateTargets();
 $('name').value=title;
 $('chapterName').value=book?.author||'';
 $('genreName').value=book?.genre||'漫畫';
 $('replaceOption').hidden=!book;
 $('choose').hidden=!!book||!!pages.length;
 $('pages').disabled=!!book;
 $('pages').required=!book&&!pages.length;
 $('importTitle').textContent=book?'修改漫畫':'匯入漫畫';
 $('saveBook').textContent=book?'儲存修改':'加入書架';
 $('info').textContent=!options?'服務重啟後可使用自訂封面、話數及匯入翻譯。':book?'上傳自訂封面只會更新書架上的封面。':
    pages.length?pages.length+' 頁圖片將加入共用書架。':'一次選取多張 JPG、PNG 或 WebP（每頁一張，依檔名排序）。PDF 請先逐頁匯出成圖片。每話最多 200 頁。';
 $('importer').showModal();
}
$('close').onclick=()=>$('importer').close();
$('importer').oncancel=e=>{if(importing)e.preventDefault()};
$('importBtn').onclick=()=>newBook([],'');
function order(files){return [...files].sort((a,b)=>a.name.localeCompare(b.name,'zh-TW',{numeric:true}))}
function titleOf(file){return file.name.replace(/\.[^.]+$/,'')}
$('replacePages').onchange=()=>{
 const replace=$('replacePages').checked;
 $('choose').hidden=!replace;
 $('pages').disabled=!replace;
 $('pages').required=replace;
};
$('pages').onchange=()=>{
 if(!$('name').value&&$('pages').files.length)$('name').value=titleOf(order($('pages').files)[0]);
};
$('bookForm').onsubmit=async e=>{
 e.preventDefault();
 if(importing)return;
 const replace=!!editing&&$('replacePages').checked;
 const pages=editing&&!replace?[]:pending.length?pending:order($('pages').files);
 if((!editing&&!pages.length)||!$('name').value.trim()){
    $('info').textContent='請填寫名稱並選擇 JPG、PNG 或 WebP 漫畫圖片。';return;
 }
 const data=new FormData();
 data.set('title',$('name').value);
 data.set('chapter',$('chapterName').value);
 data.set('genre',$('genreName').value);
 data.set('lang',$('bookLang').value);
 if(editing)data.set('book_id',editing.id);
 if(replace)data.set('replace_pages','true');
 const cover=$('coverImage').files[0];
 if(cover)data.set('cover',cover);
 if(!editing){
    data.set('series_id',$('series').value);
    data.set('chapter_number',$('chapterNumber').value);
    if(!data.get('chapter').trim())data.set('chapter','第 '+data.get('chapter_number')+' 話');
 }
 for(const file of pages)data.append('pages',file);
 const targets=editing?[]:[...$('targetLanguages').querySelectorAll('input:checked')].map(input=>input.value);
 if(!editing){
    const occupied=sharedBooks.find(b=>seriesKey(b)===data.get('series_id')&&
       b.chapter_number===Number(data.get('chapter_number'))&&targets.includes(b.lang));
    if(occupied){$('info').textContent='這一話已有'+languages.get(occupied.lang)+'版本，請取消勾選該語言。';return}
    importJob={data,pages,targets,outputs:[],sourceSaved:false,savedPages:0,
       config:targets.length?buildConfig($('bookEngine').value,$('bookContext').value):null,owner:user.name,
       record:{id:crypto.randomUUID(),bookIds:[],title:data.get('title').trim(),
          chapter:data.get('chapter').trim(),total:pages.length*(targets.length||1),
          stage:'準備上傳',state:'running',value:0}};
    $('importer').close();
    openUploadHistory();
    await completeImport();
    return;
 }
 const submit=e.submitter;submit.disabled=true;
 try{
   await libraryRequest('/books',data);
   await loadSharedBooks();
   $('importer').close();
   route();
 }catch(error){$('info').textContent=error.message}
 finally{submit.disabled=false}
};

function uploadRecords(owner){
 try{return JSON.parse(localStorage.getItem('manga-upload-history:'+owner))||[]}
 catch{return []}
}

function renderUploadHistory(){
 if(user?.role!=='admin'||!$('uploadHistory').open)return;
 const job=importJob?.owner===user.name?importJob:null;
 const saved=uploadRecords(user.name).filter(entry=>entry.id!==job?.record.id);
 const entries=job?[job.record,...saved]:saved;
 const bookIds=new Set(entries.flatMap(entry=>entry.bookIds));
 for(const book of sharedBooks){
   if(!/^[a-f0-9]{32}$/.test(book.id)||bookIds.has(book.id))continue;
   entries.push({title:book.title,chapter:book.author,value:book.page_count,total:book.page_count,
      stage:languages.get(book.lang)+' · 上傳完成',state:'done'});
 }
 const rows=entries.map(entry=>{
   const row=document.createElement('div');
   row.className='uploadEntry';
   const title=document.createElement('strong');
   title.textContent=[entry.title,entry.chapter].filter(Boolean).join(' · ');
   const status=document.createElement('p');
   const live=entry===job?.record;
   status.textContent=!live&&entry.state==='running'?'上次進度 · '+entry.stage:entry.stage;
   const progress=document.createElement('progress');
   progress.max=entry.total;
   progress.value=entry.value||0;
   progress.setAttribute('aria-label',title.textContent+'進度');
   row.append(title,status,progress);
   if(live&&entry.state==='paused'){
      const actions=document.createElement('div');
      actions.className='uploadEntryActions';
      const retry=document.createElement('button');
      retry.textContent='重試';
      retry.onclick=()=>completeImport();
      const stop=document.createElement('button');
      stop.textContent='結束';
      stop.onclick=()=>{
         if(importing)return;
         saveUploadProgress(job,'已結束 · '+entry.stage,'stopped');
         importJob=null;
         renderUploadHistory();
      };
      actions.append(retry,stop);
      row.append(actions);
   }
   return row;
 });
 $('uploadHistoryList').replaceChildren(...(rows.length?rows:['目前沒有上傳紀錄。']));
}

function openUploadHistory(){
 if(user?.role!=='admin')return;
 if(!$('uploadHistory').open)$('uploadHistory').showModal();
 renderUploadHistory();
}
$('uploadHistoryBtn').onclick=openUploadHistory;
$('closeUploadHistory').onclick=()=>$('uploadHistory').close();

function saveUploadProgress(job,stage,state='running',pageProgress=0){
 const entry=job.record;
 entry.stage=stage;
 entry.state=state;
 entry.value=job.savedPages+job.outputs.length+pageProgress;
 const entries=uploadRecords(job.owner).filter(item=>item.id!==entry.id);
 try{localStorage.setItem('manga-upload-history:'+job.owner,JSON.stringify([entry,...entries]))}catch{}
 renderUploadHistory();
}

async function completeImport(){
 if(importing||!importJob||user?.role!=='admin'||user.name!==importJob.owner)return;
 const job=importJob;
 const confirmLeaving=event=>event.preventDefault();
 window.addEventListener('beforeunload',confirmLeaving);
 importing=true;
 try{
   if(!job.sourceSaved){
      saveUploadProgress(job,'正在上傳原始圖片…');
      const saved=await libraryRequest('/books',job.data);
      job.seriesId=saved.series_id;
      job.record.bookIds.push(saved.id);
      job.sourceSaved=true;
      if(!job.targets.length)job.savedPages=job.pages.length;
      else saveUploadProgress(job,'正在準備翻譯…');
      await loadSharedBooks().catch(()=>{});
   }
   while(job.targets.length){
      const lang=job.targets[0], label=languages.get(lang);
      const config=structuredClone(job.config);
      config.translator.target_lang=lang;
      if(job.data.get('lang')!=='JPN')config.ocr={ocr:'48px'};
      if(lang==='ENG'||lang==='KOR')config.render.direction='horizontal';
      else config.render.direction='auto';
      if(!job.title){
         saveUploadProgress(job,label+' · 正在翻譯漫畫名稱');
         const title=new FormData();
         title.set('title',job.data.get('title'));
         title.set('lang',lang);
         title.set('engine',modelKey(config));
         job.title=(await libraryRequest('/translate-title',title)).title;
      }
      while(job.outputs.length<job.pages.length){
         const index=job.outputs.length;
         const page=new FormData();
         page.set('image',job.pages[index]);
         page.set('config',JSON.stringify(config));
         const status=(percent,stage)=>saveUploadProgress(job,
            label+' · 第 '+(index+1)+' / '+job.pages.length+' 頁 · '+stage,
            'running',Math.min(percent,99)/100);
         status(0,'正在上傳');
         job.outputs.push(await readTranslation(page,status));
      }
      saveUploadProgress(job,'正在儲存'+label+'版…');
      const edition=new FormData();
      edition.set('title',job.title);
      edition.set('chapter','第 '+job.data.get('chapter_number')+' 話');
      edition.set('lang',lang);
      edition.set('genre',job.data.get('genre'));
      edition.set('series_id',job.seriesId);
      edition.set('chapter_number',job.data.get('chapter_number'));
      if(job.data.has('cover'))edition.set('cover',job.data.get('cover'));
      job.outputs.forEach((blob,index)=>edition.append('pages',blob,String(index+1)+'.png'));
      const saved=await libraryRequest('/books',edition);
      job.record.bookIds.push(saved.id);
      job.savedPages+=job.pages.length;
      job.targets.shift();
      job.outputs=[];
      job.title=null;
      await loadSharedBooks().catch(()=>{});
   }
   const stage=job.config?'翻譯完成':'上傳完成';
   saveUploadProgress(job,stage+' · '+job.savedPages+' / '+job.record.total+' 頁','done');
   importJob=null;
 }catch(error){
   saveUploadProgress(job,(job.sourceSaved?'翻譯暫停':'上傳失敗')+' · '+error.message,'paused');
 }finally{
   window.removeEventListener('beforeunload',confirmLeaving);
   importing=false;
 }
}

async function libraryRequest(path,data){
 const options={cache:'no-store'};
 if(data)Object.assign(options,{method:'POST',body:data});
 const response=await fetch(libraryApi+path,options);
 if(!response.ok){
    const error=await response.json().catch(()=>null);
    throw Object.assign(Error(typeof error?.detail==='string'?error.detail:'書架服務暫時無法使用。'),{status:response.status});
 }
 return response.json();
}
async function loadSharedBooks(){
 let catalog;
 try{
    catalog=await libraryRequest('/books');
    libraryError=null;
 }catch(error){
    libraryError=error;
    if(error.status===401){sharedBooks=[];user=null;updateAccountControls()}
    refreshShelf();
    throw error;
 }
 const version=Date.now();
 sharedBooks=catalog.map(book=>({
    ...book,shared:true,author:book.chapter,
    coverUrl:book.has_cover?libraryApi+'/books/'+book.id+'/cover?v='+version:null,
    pages:Array.from({length:book.page_count},(_,i)=>libraryApi+'/books/'+book.id+'/pages/'+(i+1)+'?v='+version)
 }));
 refreshShelf();
 renderUploadHistory();
}

function updateAccountControls(){
 const admin=user?.role==='admin';
 $('accountBtn').textContent=user?(admin?homeText('管理員'):homeText('會員')+' '+user.name):homeText('會員登入');
 $('importBtn').hidden=!admin;
 $('uploadHistoryBtn').hidden=!admin;
 if(!admin&&$('uploadHistory').open)$('uploadHistory').close();
 $('addResult').hidden=!admin||!$('results').querySelector('img');
 $('editBook').hidden=!(admin&&(current?.shared||current?.localFiles));
 $('editBook').textContent=current?.localFiles?'發佈到書架':'修改';
 $('downloadBook').hidden=!user || !current?.shared;
 $('downloadBook').href=current?.shared?libraryApi+'/books/'+current.id+'/download':'#home';
 $('downloadBook').textContent=user?'下載 ZIP':'登入下載';
 $('accountForm').hidden=!!user;
 $('logout').hidden=!user;
}
$('editBook').onclick=()=>{
 if(current?.localFiles)newBook(current.localFiles,current.title,current.lang);
 else if(current?.shared)newBook([],current.title,current.lang,current);
};
$('downloadBook').onclick=e=>{
 if(user)return;
 e.preventDefault();
 $('accountBtn').click();
};
$('accountBtn').onclick=()=>{
 if(!user&&$('demoLogin')){
    const demo=JSON.parse($('demoLogin').textContent);
    const form=$('accountForm');
    form.elements.namedItem('name').value=demo.name;
    form.elements.namedItem('password').value=demo.password;
 }
 $('accountTitle').textContent=homeText(user?(user.role==='admin'?'管理員帳號':'會員帳號'):'會員登入');
 $('accountStatus').textContent=user?user.name:homeText(libraryError?.status===401?'請先登入以查看書架漫畫。':'登入後即可下載整話 ZIP。');
 $('accountDialog').showModal();
};
$('closeAccount').onclick=()=>$('accountDialog').close();
$('librarySignIn').onclick=()=>$('accountBtn').click();
$('libraryRetry').onclick=()=>loadSharedBooks().catch(console.error);
$('accountDialog').addEventListener('close',()=>$('accountForm').reset());
$('accountForm').onsubmit=async e=>{
 e.preventDefault();
 const form=e.currentTarget;
 const data=new FormData(form);
 const action=e.submitter.value;
 const buttons=[...form.querySelectorAll('button')];
 buttons.forEach(button=>button.disabled=true);
 try{
    if(action==='register')await libraryRequest('/register',data);
    user=await libraryRequest('/login',data);
    await loadSharedBooks();
    updateAccountControls();
    $('accountDialog').close();
 }catch(error){$('accountStatus').textContent=error.message}
 finally{buttons.forEach(button=>button.disabled=false)}
};
$('logout').onclick=async()=>{
 if(importing){
    $('accountStatus').textContent='漫畫正在上傳或翻譯，請等作業完成再登出。';
    return;
 }
 try{
    await libraryRequest('/logout',new FormData());
    sharedBooks=[];
    refreshShelf();
    loadSharedBooks().catch(()=>{});
    location.hash='home';
    importJob=null;
    user=null;
    updateAccountControls();
    $('accountDialog').close();
 }catch(error){$('accountStatus').textContent=error.message}
};
setupLanguages();listing();route();
if(!localStorage.getItem(languageKey))openLanguages();
database('readonly',s=>s.getAll()).then(books=>{books.forEach(addBook);refreshShelf()}).catch(console.error);
loadSharedBooks().catch(console.error);
libraryRequest('/session').then(account=>{user=account;updateAccountControls()}).catch(console.error);
watchTranslation();
