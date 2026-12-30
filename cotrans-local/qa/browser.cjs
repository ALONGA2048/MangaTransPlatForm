const {chromium}=require('playwright-core');
const {execFileSync}=require('node:child_process');
const assert=require('node:assert/strict');
const crypto=require('node:crypto');
const password=crypto.randomUUID();
const user='qa'+password.slice(0,6);
const origin='http://127.0.0.1:5013';
const file=process.env.USERPROFILE+'/Downloads/Test_01.jpg';
const script="from server.library import database,add_account;import sys;db=database();conn=db.__enter__();add_account(conn,input(),input(),'admin');db.__exit__(None,None,None)";
execFileSync('docker',['exec','-i','cotrans-hymt-qa','python','-c',script],{input:user+'\n'+password+'\n'});
(async()=>{
const b=await chromium.launch({channel:'chrome',headless:true});
const p=await b.newPage();
try{
 p.on('pageerror',e=>console.log(e.message));
 await p.addInitScript(()=>localStorage.setItem('desk-content-language','CHT'));
 await p.goto(origin+'/#translate');
 assert.equal((await (await p.request.get(origin+'/claude/status')).json()).configured,false);
 await p.selectOption('[name=engine]','hymt');
 await p.fill('#mtContext','戰後眾人討論自己的未來。');
 await p.setInputFiles('#source',file);
 await p.click('#run');
 await p.waitForFunction(()=>!document.querySelector('#run').disabled,null,{timeout:420000});
 console.log(await p.innerText('#message'));
 assert.equal(await p.locator('#results img').count(),1);
 const dl=p.waitForEvent('download');await p.click('#results a[download]');await (await dl).saveAs('qa/optimized.png');
 await p.click('#repeatBatch');
 assert.equal(await p.inputValue('[name=engine]'),'claude');
 await p.click('#run');await p.waitForFunction(()=>document.querySelector('#message').textContent.includes('ANTHROPIC_API_KEY'));
 console.log('Claude preflight stopped without key');
 await p.goto(origin+'/#home');
 await p.click('#accountBtn');await p.fill('#accountForm [name=name]',user);await p.fill('#accountForm [name=password]',password);
 await p.click('#accountForm [value=login]');await p.click('#importBtn');
 await p.selectOption('#bookLang','JPN');await p.setInputFiles('#pages',file);
 await p.fill('#name','明日の空'+user.slice(-6));await p.selectOption('#bookEngine','hymt');
 await p.check('#targetLanguages [value=CHT]');
 await p.fill('#bookContext','戰後眾人討論自己的未來。');
 await p.click('#saveBook');
 await p.waitForFunction(()=>Object.keys(localStorage).some(k=>k.startsWith('manga-upload-history:')&&/"state":"(done|paused)"/.test(localStorage[k])),null,{timeout:420000});
 const books=await (await p.request.get(origin+'/api/library/books')).json();
 const source=books.find(x=>x.title==='明日の空'+user.slice(-6)&&x.lang==='JPN');
 const pair=books.filter(x=>x.series_id===source.series_id);
 assert.equal(pair.length,2);assert(pair.every(x=>x.page_count===1));console.log(pair.map(x=>[x.lang,x.title,x.page_count]));
 assert.equal(pair[0].series_id,pair[1].series_id);
 const translated=pair.find(x=>x.lang==='CHT');
 const png=await (await p.request.get(origin+'/api/library/books/'+translated.id+'/pages/1')).body();
 assert.equal(png.readUInt32BE(0),0x89504e47);console.log('shelf PNG',png.length);
}finally{console.log(await p.textContent('#info'),await p.textContent('#uploadHistoryList'));await b.close()}
})()
