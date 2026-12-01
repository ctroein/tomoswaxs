const assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm');
const {nextLimit}=require('../src/tomoswaxs/assets/array-limit.js');
const sequence=[1,2,3,4,6,8,12,16,24,32,48,64,96,128,192,256,384,512,768,1024];
for(let i=1;i<sequence.length;i++) {
  assert.equal(nextLimit(sequence[i-1],1),sequence[i]);
  assert.equal(nextLimit(sequence[i],-1),sequence[i-1]);
}
assert.equal(nextLimit(75,1),96);assert.equal(nextLimit(75,-1),64);
assert.equal(nextLimit(1,-1),1);
const handlers={},window={};
const document={addEventListener:(type,fn)=>handlers[type]=fn,removeEventListener:type=>delete handlers[type]};
vm.runInNewContext(fs.readFileSync(require.resolve('../src/tomoswaxs/assets/array-limit.js'),'utf8'),{window,document});
for(const id of ['render-limit','pref-array-limit']) {
  const target={id,value:'128'};
  handlers.focusin({target});target.value='129';handlers.input({target});
  assert.equal(Number(target.value),192);
  target.value='191';handlers.input({target});assert.equal(Number(target.value),128);
  target.value='75';handlers.input({target,inputType:'insertText'});
  assert.equal(Number(target.value),75,'Typing keeps arbitrary values');
  target.value='74';handlers.input({target});assert.equal(Number(target.value),64);
}
const other={};
const detach=window.nimArrayLimit.attach({addEventListener:(type,fn)=>other[type]=fn,removeEventListener:type=>delete other[type]});
assert.ok(other.input);detach();assert.deepEqual(other,{});
console.log('array-limit checks passed');
