// Local regression only. Reject any upload that does not explicitly select hymt.
const {chromium}=require('playwright-core');
const assert=require('node:assert/strict');
const fs=require('node:fs');
(async()=>{
 const browser=await chromium.launch({channel:'chrome',headless:true});
 const p=await browser.newPage();
 let requests=0;
 try {
  await p.addInitScript(()=>localStorage.setItem('desk-content-language','CHT'));
  await p.route('**/translate/with-form/image/stream',r=>{
   const body=r.request().postDataBuffer().toString('utf8');
   if(++requests!==1||!body.includes('"translator":"hymt"')||body.includes('"translator":"claude"'))return r.abort();
   return r.continue();
  });
  await p.goto('http://127.0.0.1:5003/#translate');
  assert.equal((await (await p.request.get('http://127.0.0.1:5003/hymt/status')).json()).ready,true);
  await p.selectOption('[name=engine]','hymt');
  await p.fill('#mtContext','戰後眾人討論自己的未來。');
  await p.setInputFiles('#source',process.env.USERPROFILE+'/Downloads/Test_01.jpg');
  const start=Date.now();
  await p.click('#run');
  await p.waitForFunction(()=>!document.querySelector('#run').disabled,null,{timeout:480000});
  assert.equal(await p.locator('#results img').count(),1,await p.innerText('#message'));
  const image=await p.locator('#results img').evaluate(async el=>{await el.decode();return [el.naturalWidth,el.naturalHeight]});
  assert.deepEqual(image,[1070,1600]);
  const download=p.waitForEvent('download');
  await p.click('#results a[download]');
  const file=__dirname+'/local.png';
  await (await download).saveAs(file);
  assert.equal(fs.readFileSync(file).readUInt32BE(0),0x89504e47);
  await p.click('#repeatBatch');
  assert.equal(await p.inputValue('[name=engine]'),'claude');
  assert.equal(requests,1);
  console.log(JSON.stringify({image,bytes:fs.statSync(file).size,seconds:(Date.now()-start)/1000,requests,selectedAfter:'claude'}))
 } finally {await browser.close()}
})()
