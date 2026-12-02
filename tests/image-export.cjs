const assert=require('node:assert/strict');
const {KEY,defaults,preferences,dimensions,filename,exportLayout}=require('../src/tomoswaxs/assets/image-export.js');
assert.deepEqual(preferences({getItem:()=>null}),defaults);
assert.deepEqual(preferences({getItem:()=>'{broken'}),defaults);
const prefs={...defaults,unit:'px',width_mm:101.6,height_mm:50.8,dpi:150,format:'pdf',locked:false};
assert.deepEqual(preferences({getItem:key=>{assert.equal(key,KEY);return JSON.stringify(prefs);}}),prefs);
assert.deepEqual(dimensions(prefs),[600,300]);
assert.deepEqual(dimensions({...prefs,dpi:300}),[1200,600]);
assert.equal(filename('Sample/A','volume'),'Sample_A-volume');
assert.equal(filename('µCT example','slice'),'µCT example-slice');
const bad=preferences({getItem:()=>JSON.stringify({dpi:'600',format:'svg',locked:2})});
assert.equal(bad.dpi,300);assert.equal(bad.format,'png');assert.equal(bad.locked,true);
assert.equal(exportLayout(null,prefs,null),null);
global.window={nimPreferences:require('../src/tomoswaxs/assets/preferences.js'),trame:{state:{get:()=> 'dark'}}};
const doc={createElement:()=>({getContext:()=>({measureText:text=>({width:text.length*7})})})};
const view={layout:{font:{size:14},margin:{l:52,r:108,t:8,b:32},xaxis:{range:[.1,.3]}},traces:[
  {type:'heatmap',colorbar:{title:{text:'log I<br>(stored)'}}},
  {type:'heatmap',name:'No data',showlegend:true},{type:'heatmap',name:'Zero',showlegend:true}]};
const original=JSON.stringify(view);
const styled=exportLayout(view,defaults,doc);
assert.deepEqual(styled.layout.xaxis.range,[.1,.3],'Export must preserve the viewed q range');
assert.ok(styled.layout.font.size>13.3 && styled.layout.font.size<13.4,'Points are converted to 96-dpi layout units');
assert.equal(styled.styles[0].colorbar.title.font.size,styled.layout.font.size);
assert.equal(JSON.stringify(view),original,'Export styling must preserve the captured source layout');
assert.throws(()=>exportLayout(view,{...defaults,width_mm:20,height_mm:20},doc),/dimensions/);
delete global.window;
console.log('Export preferences, physical sizing and file names passed.');
