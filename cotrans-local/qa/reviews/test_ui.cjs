const fs=require('fs'),vm=require('vm'),assert=require('assert');
function el(tag){return {tag,children:[],style:{},value:'',checked:false,append(...x){this.children.push(...x)},replaceChildren(...x){this.children=x},setAttribute(k,v){this[k]=v},addEventListener(){},showModal(){this.open=true},close(){this.open=false}}}
const ids=['reviewDialog','reviewSave','reviewBody','reviewStatus','reviewTitle','reviewHistory','reviewBack','reviewClose','reviewExportModel','reviewExport','accountBtn','reviewRender','reviewVersions','reviewComparison'];const nodes=Object.fromEntries(ids.map(id=>[id,el(id)]));
const page={id:'page',revision:0,filename:'test.png',model:'hymt7b',render_available:true,original_available:true,renders:[{id:'version1',revision:1,created:'2026-12-30T00:00:00Z'}],frames:[{index:0,source:'原文',original:'原譯',bounds:[0,0,10,10]},{index:1,source:'後文',original:'下句',bounds:[0,10,10,20]}],edits:{}};
let saved;
const context={$:id=>nodes[id],document:{createElement:el,createTextNode:s=>s},window:{setAttribute(k,v){this[k]=v},addEventListener(){}},engineLabel:()=> '7B',confirm:()=>true,console,fetch:async(url,opt={})=>{if(opt.method==='PUT'){saved=JSON.parse(opt.body);return {ok:true,status:200,json:async()=>({revision:1,saved:2})}}return {ok:true,status:200,json:async()=>page}}};
vm.createContext(context);vm.runInContext(fs.readFileSync('cotrans-local/patches/web/server/desk/reviews.js','utf8'),context);
(async()=>{
 await vm.runInContext('openCorrections("page")',context);
 assert.equal(nodes.reviewSave.hidden,false);assert.equal(nodes.reviewRender.disabled,false);assert(nodes.reviewVersions.children.some(x=>x.textContent==='下載原始譯圖'));
 const picker=nodes.reviewVersions.children.find(x=>x.tag==='select');picker.value='version1';nodes.reviewVersions.children.find(x=>x.textContent==='並排比較原譯與修正版').onclick();assert.equal(nodes.reviewComparison.children.length,2);assert(nodes.reviewComparison.children[1].children[0].textContent.includes('修正版'));
 vm.runInContext('reviewInputs[0].target.value="修正版";reviewInputs[0].target.oninput();reviewInputs[0].approved.checked=true;reviewInputs[0].approved.onchange();',context);
 let prevented=false;nodes.reviewExport.onclick({preventDefault(){prevented=true}});assert(prevented);
 await nodes.reviewSave.onclick();assert.equal(saved.edits[0].corrected,'修正版');assert.equal(saved.edits[0].approved,true);assert.equal(saved.edits[1].approved,false);assert.equal(page.frames[0].original,'原譯');assert(nodes.reviewStatus.textContent.includes('已保存'));
 nodes.reviewExportModel.value='hymt7b';nodes.reviewExportModel.onchange();assert(nodes.reviewExport.href.endsWith('model=hymt7b'));
 vm.runInContext('reviewInputs[0].target.oninput()',context);assert.equal(vm.runInContext('reviewInputs[0].approved.checked',context),false);
 console.log('PASS immutable original download and version comparison controls');
 console.log('PASS editor fields, preserving original text, save payload, draft protection and model export filter');
})().catch(e=>{console.error(e);process.exit(1)});
