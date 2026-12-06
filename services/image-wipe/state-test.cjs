const vm = require('node:vm');
const fs = require('node:fs');
const assert = require('node:assert/strict');
const html = fs.readFileSync(process.argv[2],'utf8');
assert.match(html,/default-src 'none'; img-src blob: data:/);
assert.match(html,/#before\{[^}]+clip-path:inset\(0 calc\(100% - var\(--split\)\) 0 0\)/);
assert.match(html,/#after\{[^}]+clip-path:inset\(0 0 0 var\(--split\)\)/);
const el = Object.fromEntries([...html.matchAll(/ id="([^"]+)"/g)].map(([,id])=>[id,{
  files:[],attrs:{},handlers:{},value:'50',src:'',style:{setProperty(k,v){this[k]=v;}},
  setAttribute(k,v) {this.attrs[k]=v;}, removeAttribute(k){this[k]='';},
  addEventListener(k,f){this.handlers[k]=f;}, fire(k){this.handlers[k]();},
  async decode(){
    const source = this.src;
    const obj = source.startsWith('data:image/svg+xml,') ? {w:960,h:530} : blobs.get(source);
    if (!obj || obj.bad) throw Error('decode failure');
    if (obj.defer) await obj.defer;
    if (this.src !== source) throw Error('superseded');
    this.naturalWidth=obj.w; this.naturalHeight=obj.h;
  },
}]));
let seq=0;
const blobs=new Map();
vm.runInNewContext(html.match(/<script>([\s\S]*?)<\/script>/)[1], {
  document:{getElementById:id=>el[id]},
  URL:{createObjectURL(file){const url='blob:'+(++seq);blobs.set(url,file);return url;},revokeObjectURL(url){assert.ok(blobs.delete(url));}},
});
const flush=()=>new Promise(r=>setImmediate(r));
const png=(w=120,h=60,options={})=>({type:'image/png',w,h,...options});
async function select(a,b){
  el.a.files=a?[a]:[];el.b.files=b?[b]:[];el.b.fire('change');await flush();
}
(async()=>{
  await flush();assert.equal(el.frame.hidden,false);assert.match(el.state.textContent,/見本/);
  await select(png());assert.equal(el.frame.hidden,true);assert.equal(blobs.size,0);
  await select(png(),png());assert.equal(el.frame.hidden,false);assert.match(el.state.textContent,/120×60/);
  el.allAfter.fire('click');assert.equal(el.frame.style['--split'],'0%');assert.equal(el.line.hidden,true);
  el.allBefore.fire('click');assert.equal(el.percent.value,'100%');assert.equal(el.line.hidden,true);
  el.split.value='43';el.split.fire('input');assert.equal(el.percent.value,'43%');assert.equal(el.line.hidden,false);
  await select(png(),png(121));assert.match(el.state.textContent,/サイズが違う/);assert.equal(el.split.disabled,true);assert.equal(blobs.size,0);
  await select(png(),png(120,60,{bad:true}));assert.match(el.state.textContent,/画像を開けなかった/);assert.equal(blobs.size,0);
  await select(png(),{type:'image/svg+xml'});assert.match(el.state.textContent,/形式|AVIF/);assert.equal(blobs.size,0);
  let resolve;const defer=new Promise(r=>resolve=r);
  await select(png(120,60,{defer}),png());assert.match(el.state.textContent,/読み込み中/);
  await select(png(240),png(240));resolve();await flush();
  assert.match(el.state.textContent,/240×60/);assert.equal(el.frame.hidden,false);assert.equal(blobs.size,2);
  el.demo.fire('click');await flush();assert.match(el.state.textContent,/見本/);assert.equal(el.split.value,50);assert.equal(blobs.size,0);
  console.log('PASS demo, one input, paired, slider and extremes, mismatch, decode failure, type, fast replacement, reset and object URL cleanup');
})().catch(err=>{console.error(err);process.exitCode=1;});
