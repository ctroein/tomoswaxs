/* Shared, browser-local export dialog; host snapshots retain scientific data. */
(() => {
  const KEY='tomoswaxs.image-export.v1',dialogs=new WeakMap();
  const defaults={unit:'mm',width_mm:180,height_mm:120,dpi:300,font_pt:10,background:'white',format:'png',locked:true};
  function preferences(storage) {
    let raw;try{raw=JSON.parse(storage.getItem(KEY));}catch{}
    const result={...defaults};
    for(const key of ['width_mm','height_mm','dpi','font_pt'])if(Number.isFinite(raw?.[key]) && raw[key]>0)result[key]=raw[key];
    for(const [key,allowed] of Object.entries({unit:['mm','px'],background:['white','current'],format:['png','pdf']}))if(allowed.includes(raw?.[key]))result[key]=raw[key];
    if(typeof raw?.locked==='boolean')result.locked=raw.locked;
    return result;
  }
  const clean=value=>JSON.parse(JSON.stringify(value,(key,v)=>key.startsWith('_') || typeof v==='function' ? undefined : v));
  function dimensions(prefs) {return [prefs.width_mm,prefs.height_mm].map(mm=>Math.round(mm/25.4*prefs.dpi));}
  function plotView(panel) {
    const ref={iq:'curvePlot',cake:'cakePlot',qmap:'bandPlot',tomography:'tomoPlot'}[panel];
    const root=ref && window.trame.refs[ref]?.$el;
    const plot=root?.matches?.('.js-plotly-plot') ? root : root?.querySelector('.js-plotly-plot');
    if(!plot)return null;
    const layout=clean(plot.layout);
    for(const axis of ['xaxis','yaxis'])if(plot._fullLayout?.[axis]?.range)
      layout[axis]={...layout[axis],range:clean(plot._fullLayout[axis].range),autorange:false};
    const traces=plot.data.map(t=>clean(Object.fromEntries(['type','name','visible','showlegend','meta','line','marker','colorbar','textfont','legendgrouptitle'].filter(k=>t[k]!==undefined).map(k=>[k,t[k]]))));
    return {layout,traces,visible:plot.data.map(t=>t.visible ?? true),root};
  }
  function exportLayout(view,prefs,doc) {
    if(!view)return null;
    const theme=prefs.background==='white' ? 'light' : window.trame.state.get('ui_theme');
    const scale=prefs.font_pt*96/72/14*100;
    let layout=window.nimPreferences.plotLayout(clean(view.layout),theme,100,scale);
    const styles=window.nimPreferences.plotData(clean(view.traces),theme,100,scale);
    const w=prefs.width_mm/25.4*96,h=prefs.height_mm/25.4*96;
    if(view.traces[0]?.type==='scatter') {
      layout=window.nimSwaxsTools.curveLayout(layout,{ownerDocument:doc,getBoundingClientRect:()=>({width:w,height:h})},view.traces);
      if(layout.showlegend && layout.legend.orientation==='h') {
        const ctx=doc.createElement('canvas').getContext('2d');ctx.font=`${layout.font.size}px ${layout.font.family || 'sans-serif'}`;
        const widest=Math.max(0,...view.traces.filter(t=>t.visible!==false && t.showlegend!==false).map(t=>ctx.measureText(t.name || '').width+48));
        if(widest>w-layout.margin.l-layout.margin.r)throw new Error('Increase the image width or reduce the text size to fit the legend labels.');
      }
    }
    else {
      const font=layout.font.size,entries=styles.filter(t=>t.showlegend);
      const ctx=doc.createElement('canvas').getContext('2d');ctx.font=`${font}px ${layout.font.family || 'sans-serif'}`;
      const textWidth=text=>ctx.measureText(String(text).replace(/<[^>]*>/g,'')).width;
      const title=styles[0]?.colorbar?.title?.text || '';
      const bar=Math.max(font*4.5,...String(title).split(/<br\s*\/?>/i).map(textWidth))+16;
      const key=Math.max(0,...entries.map(t=>textWidth(t.name)+48));
      const height=h-(layout.margin?.t || 8)-(layout.margin?.b || 32);
      const keyHeight=entries.length ? entries.length*(font*1.5+4)+font : 0;
      const beside=keyHeight>0 && height-keyHeight<font*7;
      const right=Math.ceil(beside ? bar+key+font : Math.max(bar,key)+8);
      layout.margin={...layout.margin,r:right};
      layout.legend={...layout.legend,orientation:'v',x:1.02+(beside ? (bar+font)/Math.max(1,w-52-right) : 0),y:1,xanchor:'left',yanchor:'top'};
      if(styles[0]?.colorbar)styles[0].colorbar={...styles[0].colorbar,x:1.02,xanchor:'left',len:beside ? 1 : Math.max(.1,(height-keyHeight)/height),y:0,yanchor:'bottom'};
    }
    if(layout.yaxis?.scaleanchor==='x' && layout.xaxis?.range?.length===2 && layout.yaxis?.range?.length===2) {
      const innerW=w-(layout.margin?.l || 0)-(layout.margin?.r || 0),innerH=h-(layout.margin?.t || 0)-(layout.margin?.b || 0);
      const spanX=Math.abs(layout.xaxis.range[1]-layout.xaxis.range[0]),spanY=Math.abs(layout.yaxis.range[1]-layout.yaxis.range[0]);
      const ratio=layout.yaxis.scaleratio || 1;
      if(innerW>0 && innerH>0 && spanX>0 && spanY>0) {
        const dx=Math.min(1,innerH*spanX/(ratio*spanY*innerW)),dy=Math.min(1,innerW*ratio*spanY/(spanX*innerH));
        layout.xaxis.domain=[(1-dx)/2,(1+dx)/2];layout.yaxis.domain=[(1-dy)/2,(1+dy)/2];
        if(styles[0]?.colorbar)styles[0].colorbar={...styles[0].colorbar,x:layout.xaxis.domain[1],y:.5,len:dy,yanchor:'middle'};
      }
    }
    layout.annotations=(layout.annotations || []).map(a=>a.name==='tomo-beam-direction' ? {...a,arrowcolor:styles[2]?.line?.color || a.arrowcolor} : a);
    if(w-(layout.margin?.l || 52)-(layout.margin?.r || 12)<layout.font.size*6 || h-(layout.margin?.t || 8)-(layout.margin?.b || 32)<layout.font.size*4)
      throw new Error('Increase the image dimensions or reduce the text size to fit the plot labels.');
    return {layout,styles};
  }
  function blob(result) {
    const bytes=Uint8Array.from(atob(result.data),c=>c.charCodeAt(0));
    return new Blob([bytes],{type:result.mime});
  }
  function filename(name,panel) {return `${name || 'sample'}-${panel}`.replace(/[\\/:*?"<>|\x00-\x1f]/g,'_').slice(0,160);}
  if(typeof module!=='undefined' && module.exports){module.exports={KEY,defaults,preferences,dimensions,filename,exportLayout};return;}
  window.nimImageExport={async open(panel,event) {
    window.nimCoordinates?.pause();
    const doc=event.currentTarget.ownerDocument,win=doc.defaultView;
    dialogs.get(doc)?.close();
    let storage;try{storage=window.localStorage;}catch{}
    let prefs=preferences(storage),token=null,closed=false,previewUrl=null,revision=0,inFlight=false,pending=false,saving=false,timer;
    const view=plotView(panel),root=view?.root || (panel==='volume' ? window.trame.refs.volumeView?.$el : window.trame.refs.sliceView?.$el);
    const rect=root?.getBoundingClientRect();const aspect=rect?.height>0 ? rect.width/rect.height : 1.5;
    if(prefs.locked)prefs.height_mm=prefs.width_mm/aspect;
    const dialog=doc.createElement('dialog');dialog.className='image-export-dialog';dialog.setAttribute('aria-labelledby','image-export-title');
    dialog.innerHTML=`<form>
      <h2 id="image-export-title">Export image</h2>
      <div class="export-options">
        <label for="export-format">Format</label><select id="export-format"><option value="png">PNG</option><option value="pdf">PDF</option></select>
        <label for="export-width">Size</label><div class="export-size"><input id="export-width" type="number" min="0.01" step="any" aria-label="Image width"><span>×</span><input id="export-height" type="number" min="0.01" step="any" aria-label="Image height"><select id="export-unit" aria-label="Size unit"><option value="mm">mm</option><option value="px">px</option></select><label title="Preserve the panel aspect ratio"><input id="export-lock" type="checkbox">Lock ratio</label></div>
        <label for="export-dpi">Resolution</label><span class="export-number"><input id="export-dpi" type="number" min="1" max="2400" step="1" list="export-dpi-options"><span>dpi</span><datalist id="export-dpi-options"><option value="150"><option value="300"><option value="600"></datalist></span>
        <label for="export-font">Text size</label><span class="export-number"><input id="export-font" type="number" min="4" max="72" step="any"><span>pt</span></span>
        <label for="export-background">Background</label><select id="export-background"><option value="white">White</option><option value="current">Current colours</option></select>
        <label for="export-name">File name</label><input id="export-name" type="text">
      </div>
      <div class="export-preview" aria-busy="true"><img alt="Export preview" hidden></div>
      <div class="export-status-row"><span role="status" class="export-status">Preparing preview…</span><button type="button" class="export-retry" hidden>Retry</button><progress aria-label="Preparing image"></progress></div>
      <p class="export-error picker-error" role="alert" hidden></p>
      <div class="settings-actions"><button type="button" class="export-close">Close</button><button type="submit" class="export-save" disabled>Download PNG</button></div>
    </form>`;
    doc.body.appendChild(dialog);dialogs.set(doc,dialog);
    const $=selector=>dialog.querySelector(selector),status=$('.export-status'),error=$('.export-error'),save=$('.export-save'),progress=$('progress');
    const showError=message=>{error.textContent=message;error.hidden=!message;$('.export-retry').hidden=!message;};
    const persist=()=>{try{storage?.setItem(KEY,JSON.stringify(prefs));}catch{}};
    const displaySize=()=>{
      const values=prefs.unit==='px' ? dimensions(prefs) : [prefs.width_mm,prefs.height_mm].map(n=>Number(n.toFixed(3)));
      $('#export-width').value=values[0];$('#export-height').value=values[1];
    };
    $('#export-format').value=prefs.format;$('#export-unit').value=prefs.unit;$('#export-dpi').value=prefs.dpi;
    $('#export-font').value=prefs.font_pt;$('#export-background').value=prefs.background;$('#export-lock').checked=prefs.locked;displaySize();
    const updateStatus=()=>{const [w,h]=dimensions(prefs);status.textContent=`${w}×${h} pixels`;save.textContent=`Download ${prefs.format.toUpperCase()}`;};
    function valid() {
      if(!dialog.querySelector('form').reportValidity())return false;
      const [w,h]=dimensions(prefs);
      if(w<16 || h<16 || Math.max(w,h)>16384 || w*h>64000000){showError('Choose dimensions from 16 to 16384 pixels per side, up to 64 million pixels in total.');return false;}
      return true;
    }
    async function preview() {
      if(closed || !token || saving)return;
      if(inFlight){pending=true;return;}
      if(!valid()){save.disabled=true;return;}
      pending=false;inFlight=true;const wanted=revision;
      progress.hidden=false;status.textContent='Preparing preview…';save.disabled=true;showError('');$('.export-preview').setAttribute('aria-busy','true');
      try {
        const result=await window.trame.trigger('nim_export_render',[token,prefs,exportLayout(view,prefs,doc),true]);
        if(closed || wanted!==revision)return;
        if(result.error)throw new Error(result.error);
        if(previewUrl)URL.revokeObjectURL(previewUrl);
        previewUrl=URL.createObjectURL(blob(result));const img=$('.export-preview img');img.src=previewUrl;img.hidden=false;
        updateStatus();save.disabled=false;
      }catch(e){if(!closed){showError(e.message);status.textContent='Preview failed.';}}
      finally {
        inFlight=false;
        if(!closed){progress.hidden=true;$('.export-preview').setAttribute('aria-busy','false');if(pending)preview();}
      }
    }
    dialog.addEventListener('change',e=>{
      const id=e.target.id;
      if(id==='export-name')return;
      if(id==='export-unit'){prefs.unit=e.target.value;displaySize();}
      else {
        if(id==='export-dpi')prefs.dpi=Number(e.target.value);
        const factor=prefs.unit==='px' ? 25.4/prefs.dpi : 1;
        prefs.width_mm=Number($('#export-width').value)*factor;prefs.height_mm=Number($('#export-height').value)*factor;
        prefs.locked=$('#export-lock').checked;
        if(prefs.locked) {
          if(id==='export-height')prefs.width_mm=prefs.height_mm*aspect;
          else prefs.height_mm=prefs.width_mm/aspect;
        }
        prefs.format=$('#export-format').value;prefs.background=$('#export-background').value;prefs.font_pt=Number($('#export-font').value);
        displaySize();
      }
      if(!valid()){save.disabled=true;return;}
      persist();revision++;save.disabled=true;clearTimeout(timer);timer=setTimeout(preview,300);
    });
    $('.export-retry').addEventListener('click',preview);
    $('.export-close').addEventListener('click',()=>dialog.close());
    dialog.addEventListener('close',()=>{
      closed=true;clearTimeout(timer);if(previewUrl)URL.revokeObjectURL(previewUrl);
      if(token)window.trame.trigger('nim_export_close',[token]);dialog.remove();
    });
    dialog.querySelector('form').addEventListener('submit',async e=>{
      e.preventDefault();if(!token || saving || inFlight || !valid())return;
      saving=true;save.disabled=true;progress.hidden=false;status.textContent='Loading data and preparing image…';showError('');
      dialog.querySelectorAll('.export-options input,.export-options select').forEach(el=>el.disabled=true);
      try {
        const result=await window.trame.trigger('nim_export_render',[token,prefs,exportLayout(view,prefs,doc),false]);
        if(closed)return;if(result.error)throw new Error(result.error);
        const url=URL.createObjectURL(blob(result)),a=doc.createElement('a');a.href=url;
        const base=$('#export-name').value.trim().replace(/\.(png|pdf)$/i,'') || 'image';a.download=base+'.'+prefs.format;
        doc.body.appendChild(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),4000);status.textContent='Image downloaded.';persist();
      }catch(e){if(!closed){showError(e.message);status.textContent='Export failed.';}}
      finally {saving=false;if(!closed){save.disabled=false;progress.hidden=true;dialog.querySelectorAll('.export-options input,.export-options select').forEach(el=>el.disabled=false);}}
    });
    dialog.showModal();
    try {
      const snapshot=await window.trame.trigger('nim_export_open',[panel,view ? {layout:view.layout,visible:view.visible} : {},window.trame.state.get('sample_context')]);
      if(snapshot.error)throw new Error(snapshot.error);
      token=snapshot.token;if(closed){window.trame.trigger('nim_export_close',[token]);return;}
      $('#image-export-title').textContent=`Export ${snapshot.title}`;$('#export-name').value=filename(snapshot.sample,panel);
      persist();preview();
    }catch(e){if(!closed){showError(e.message);status.textContent='Could not prepare export.';progress.hidden=true;$('.export-retry').hidden=true;}}
  }};
})();
