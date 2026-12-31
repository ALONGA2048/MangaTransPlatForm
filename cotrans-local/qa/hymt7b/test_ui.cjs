const fs=require('fs'),vm=require('vm'),assert=require('assert');
const source=fs.readFileSync('cotrans-local/patches/web/server/desk/translator.js','utf8');
const values={resolution:'1536',detector:'ctd',ratio:'2.3',threshold:'0.7',mask:'30',direction:'auto',size:'1024',paint:'lama_large',language:'CHT',engine:'hymt7b'};
const fields={resolution:'x',detector:'x',ratio:'x',threshold:'x',mask:'x',direction:'x',size:'x',paint:'x',language:'x',engine:'x'};
const context={form:{elements:Object.fromEntries(Object.entries(values).map(([k,value])=>[k,{value}]))},fields,usesHorizontalLayout:()=>false};
vm.createContext(context);
const helpers=source.slice(source.indexOf('const isLocal='),source.indexOf('const settingsKey='));
const build=source.slice(source.indexOf('function buildConfig('),source.indexOf('function preview('));
vm.runInContext(helpers+build+'\nresult=buildConfig("hymt7b","角色背景"); key=modelKey(result); label=engineLabel(key);',context);
assert.equal(context.result.translator.translator,'hymt');assert.equal(context.result.translator.hymt_model,'7b');assert.equal(context.key,'hymt7b');assert(context.label.includes('7B'));
vm.runInContext('result=buildConfig("hymt","");key=modelKey(result);',context);assert.equal(context.result.translator.hymt_model,'1.8b');assert.equal(context.key,'hymt');
vm.runInContext('result=buildConfig("claude","");key=modelKey(result);',context);assert.equal(context.result.translator.translator,'claude');assert(!('hymt_model' in context.result.translator));
console.log('PASS UI model mapping, persisted model identity and Claude compatibility');

function element(tag){return {tag,children:[],append(...nodes){this.children.push(...nodes)},replaceChildren(...nodes){this.children=nodes}}}
const nodes={results:element('div'),addResult:element('button')};const compareBody=element('div');
Object.assign(context,{document:{createElement:element,createTextNode:text=>text},Image:function(){return element('img')},$:id=>nodes[id],preview:file=>({src:'blob:'+file.engine}),user:null,comparePages:{querySelector:()=>compareBody,showModal(){this.open=true}}});
const resultFn=source.slice(source.indexOf('function result(file){'),source.indexOf("$('addResult').onclick="));
vm.runInContext('const translated=[];'+resultFn+';var original={};result({name:"one.png",lang:"CHT",engine:"hymt",elapsed:1.2,original});result({name:"two.png",lang:"CHT",engine:"hymt7b",elapsed:2.3,original});',context);
nodes.results.children[1].children.find(x=>x.textContent==='並排比較').onclick();
assert(compareBody.children[0].children[0].textContent.includes('1.8B'));
assert(compareBody.children[1].children[0].textContent.includes('7B'));
assert(compareBody.children[1].children[0].textContent.includes('2.3 秒'));
console.log('PASS paired comparison captions and elapsed times');
