/* Glasses drafts use the same bounded RPC queue as camera playback. */
(() => {
  const state=window.trame.state,fields=['enabled','strength','swap','foreground'];
  let pending=null,synchronising=false;
  const read=prefix=>Object.fromEntries(fields.map(field=>[field,state.get(prefix+field) ?? (field==='foreground'?'reduce':undefined)]));
  const same=(a,b)=>fields.every(field=>a[field]===b[field]);
  function write(values) {
    synchronising=true;
    try {for(const field of fields)state.set('draft_stereo_'+field,values[field]);}
    finally {synchronising=false;}
  }
  function submit() {
    const values=read('draft_stereo_');
    if(values.strength==='' || values.strength==null)return;
    values.strength=Number(values.strength);
    if(!Number.isFinite(values.strength))return;
    pending=values;
    if(window.nimUpdates)window.nimUpdates.submit('stereo',values,true);
  }
  function sync() {
    const values=read('stereo_');
    if(pending && !same(values,pending))return;
    pending=null;write(values);
  }
  window.nimStereo={restore(values) {write({foreground:'reduce',...values});submit();}};
  window.addEventListener('nim-updates-ready',()=>{
    if(pending)window.nimUpdates.submit('stereo',pending,true);
  });
  state.addListener(({type,keys=[]})=>{
    if(synchronising)return;
    if(type==='ready' || type==='refresh')sync();
    else if(type==='dirty-state') {
      if(keys.some(key=>key.startsWith('draft_stereo_')))submit();
      else if(keys.some(key=>fields.some(field=>key==='stereo_'+field)))sync();
    }
  });
  sync();
  window.dispatchEvent(new Event('nim-stereo-ready'));
})();
