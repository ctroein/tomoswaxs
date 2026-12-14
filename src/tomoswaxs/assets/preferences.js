/* Browser-local UI preferences. No appearance values enter shared Python state. */
(function initialise(workspace) {
  if (!workspace) {
    window.addEventListener('nim-workspace-ready',()=>initialise(window.nimWorkspace),{once:true});
    return;
  }
  const {validLayout}=workspace;
  const KEY = 'nim-uct-saxs.preferences.v1';
  const defaults = () => ({version:1, theme:'system', textScale:100, plotScale:100,
                           rotationFps:20, rotationStep:1.5, voxelArrayMib:null, showAxes:false, showBeam:true,
                           stereoEnabled:false, stereoStrength:2, stereoSwap:false, stereoForeground:'reduce', cropUnits:'voxel', logIq:false, rememberLayout:true, layout:{height:66, width:50}});
  const clamp = (n, low, high, fallback) =>
    typeof n === 'number' && Number.isFinite(n) ? Math.min(high, Math.max(low,n)) : fallback;
  function normalise(raw) {
    const result = defaults();
    if (!raw || raw.version !== 1) return result;
    if (['system','light','dark'].includes(raw.theme)) result.theme = raw.theme;
    result.textScale = Math.round(clamp(raw.textScale,80,160,100)/5)*5;
    result.plotScale = Math.round(clamp(raw.plotScale,50,200,100));
    result.rotationFps = clamp(raw.rotationFps,1,60,20);
    result.rotationStep = clamp(raw.rotationStep,.1,180,1.5);
    if (typeof raw.voxelArrayMib === 'number' && Number.isFinite(raw.voxelArrayMib) && raw.voxelArrayMib >= 1) result.voxelArrayMib = raw.voxelArrayMib;
    result.rememberLayout = raw.rememberLayout !== false;
    result.showAxes = raw.showAxes === true;
    result.showBeam = raw.showBeam !== false;
    result.stereoEnabled = raw.stereoEnabled === true;
    result.stereoStrength = clamp(raw.stereoStrength,0,5,2);
    result.stereoSwap = raw.stereoSwap === true;
    if(['reduce','clip'].includes(raw.stereoForeground))result.stereoForeground=raw.stereoForeground;
    if(['voxel','um'].includes(raw.cropUnits))result.cropUnits=raw.cropUnits;
    result.logIq = raw.logIq === true;
    if (result.rememberLayout) {
      if (validLayout(raw.layout)) result.layout = JSON.parse(JSON.stringify(raw.layout));
      else {
        result.layout.height = clamp(raw.layout?.height,35,78,66);
        result.layout.width = clamp(raw.layout?.width,25,75,50);
      }
    }
    return result;
  }
  function load(storage) {
    let raw;
    try { raw = storage.getItem(KEY); }
    catch { return {prefs:defaults(), unavailable:true}; }
    try { return {prefs:normalise(JSON.parse(raw)), unavailable:false}; }
    catch { return {prefs:defaults(), unavailable:false}; }
  }
  function save(storage, prefs) {
    try { storage.setItem(KEY,JSON.stringify(normalise(prefs))); return true; }
    catch { return false; }
  }
  const palette = theme => theme === 'dark'
    ? {bg:'#101722', fg:'#e1e7ef', grid:'#2a394c', line:'#67deeb'}
    : {bg:'#ffffff', fg:'#202e3d', grid:'#d7e0e9', line:'#087e91'};
  // Plot font size is the base. Deliberate differences belong to named roles,
  // never per-figure pixel sizes or automatic shrinking in a small panel.
  const PLOT_TEXT_RATIOS=Object.freeze({body:1,axisTitle:1,tick:1,legend:1,
    colourbarTitle:1,hover:1,annotation:1,title:1.2});
  function plotFonts(scale,plotScale=100) {
    const base=14*scale/100*plotScale/100;
    return Object.fromEntries(Object.entries(PLOT_TEXT_RATIOS).map(([role,ratio])=>[role,base*ratio]));
  }
  const hoverArrays=new WeakMap();
  function heatmapHoverData(encoded) {
    if (!encoded?.bdata || !encoded.shape) return encoded;
    const cached=hoverArrays.get(encoded);
    if (cached && cached.bdata===encoded.bdata && cached.dtype===encoded.dtype && cached.shape===encoded.shape) return cached.rows;
    const shape=String(encoded.shape).split(',').map(Number);
    const Type={f8:Float64Array,f4:Float32Array,i4:Int32Array,u4:Uint32Array,
      i2:Int16Array,u2:Uint16Array,i1:Int8Array,u1:Uint8Array}[encoded.dtype];
    if (!Type || ![2,3].includes(shape.length) || !shape.every(n=>Number.isInteger(n) && n>=0)) return encoded;
    // The bundled heatmap hover code requires ordinary nested arrays.
    // Adapt once in the browser while retaining binary NumPy transport.
    const bytes=Uint8Array.from(atob(encoded.bdata),c=>c.charCodeAt(0));
    if (bytes.byteLength!==shape.reduce((a,b)=>a*b,1)*Type.BYTES_PER_ELEMENT) return encoded;
    const flat=new Type(bytes.buffer);
    const width=shape[1]*(shape[2] || 1);
    const rows=Array.from({length:shape[0]},(_,i)=>shape.length===2
      ? Array.from(flat.subarray(i*width,(i+1)*width))
      : Array.from({length:shape[1]},(_,j)=>Array.from(flat.subarray(i*width+j*shape[2],i*width+(j+1)*shape[2]))));
    hoverArrays.set(encoded,{bdata:encoded.bdata,dtype:encoded.dtype,shape:encoded.shape,rows});
    return rows;
  }
  function plotLayout(layout,theme,scale,plotScale=100) {
    const p = palette(theme), sizes=plotFonts(scale,plotScale);
    const font=(original,role)=>({...original,color:p.fg,size:sizes[role]});
    const title=typeof layout.title==='string' ? {text:layout.title} : layout.title;
    const axis = original => ({...original, color:p.fg, gridcolor:p.grid,
      zerolinecolor:p.grid, automargin:true, nticks:4,
      tickfont:font(original?.tickfont,'tick'),
      title:{...original?.title, font:font(original?.title?.font,'axisTitle')}});
    return {...layout, paper_bgcolor:p.bg, plot_bgcolor:p.bg,
      font:font(layout.font,'body'),
      title:{...title,automargin:true,font:font(title?.font,'title')},
      legend:{...layout.legend,font:font(layout.legend?.font,'legend'),
        grouptitlefont:font(layout.legend?.grouptitlefont,'legend'),
        title:{...layout.legend?.title,font:font(layout.legend?.title?.font,'legend')}},
      hoverlabel:{...layout.hoverlabel,bgcolor:p.bg,bordercolor:p.grid,font:font(layout.hoverlabel?.font,'hover')},
      annotations:(layout.annotations ?? []).map(annotation=>({...annotation,
        font:{...font(annotation.font,'annotation'),color:annotation.font?.color ?? p.fg},
        ...(annotation.hoverlabel ? {hoverlabel:{...annotation.hoverlabel,bgcolor:p.bg,bordercolor:p.grid,font:font(annotation.hoverlabel.font,'hover')}} : {})})),
      ...Object.fromEntries(Object.entries(layout || {}).filter(([key])=>/^[xy]axis[0-9]+$/.test(key)).map(([key,value])=>[key,axis(value)])),
      xaxis:axis(layout?.xaxis), yaxis:axis(layout?.yaxis)};
  }
  function plotData(data,theme,scale,plotScale=100) {
    const p = palette(theme), sizes=plotFonts(scale,plotScale);
    const font=(original,role)=>({...original,color:p.fg,size:sizes[role]});
    return data.map(trace => {
      const styled={...trace,hoverlabel:{...trace.hoverlabel,bgcolor:p.bg,bordercolor:p.grid,font:font(trace.hoverlabel?.font,'hover')},
        textfont:{...font(trace.textfont,'body'),color:trace.textfont?.color ?? p.fg},
        ...(trace.legendgrouptitle ? {legendgrouptitle:{...trace.legendgrouptitle,font:font(trace.legendgrouptitle.font,'legend')}} : {})};
      return trace.type === 'scatter'
        ? {...styled,line:{...trace.line,color:trace.meta?.pinned ? trace.line.color : p.line}}
        : {...styled,...(trace.customdata ? {customdata:heatmapHoverData(trace.customdata)} : {}),colorbar:{...trace.colorbar,nticks:3,
            tickfont:font(trace.colorbar?.tickfont,'tick'),title:{...trace.colorbar?.title,font:font(trace.colorbar?.title?.font,'colourbarTitle')}}};
    });
  }
  const adjustingPlots = new WeakSet();
  function fitPlotDecorations(root) {
    const plot=root?.matches?.('.js-plotly-plot') ? root : root?.querySelector?.('.js-plotly-plot');
    if (!plot?.isConnected || !plot._fullLayout || plot.data?.[0]?.type!=='heatmap' || adjustingPlots.has(plot)) return;
    const legend=plot.querySelector('.legend')?.getBoundingClientRect();
    const bar=plot.querySelector('.colorbar')?.getBoundingClientRect();
    if (!bar || !window.Plotly) return;
    const size=plot._fullLayout._size, font=Number(plot._fullLayout.font.size)||14;
    if (size.h<=0 || plot.clientWidth<=0) return;
    const gap=Math.ceil(font*.6), legendHeight=legend?.height||0, legendWidth=legend?.width||0;
    // Stack the key above the scale where it fits. Very short panels or large
    // text use adjacent columns instead of overlapping the key and scale.
    const beside=legendHeight>0 && size.h<legendHeight+gap+6*font;
    const right=Math.max(108,Math.ceil((beside ? bar.width+legendWidth+gap : Math.max(bar.width,legendWidth))+16));
    const width=Math.max(1,plot.clientWidth-size.l-right);
    const x=1.02+(beside ? (bar.width+gap)/width : 0);
    const length=beside ? 1 : Math.max(.1,Math.min(1,(size.h-legendHeight-(legendHeight ? gap : 0))/size.h));
    if (Math.abs((plot.data[0].colorbar?.len??1)-length)<.002 &&
        Math.abs((plot.layout.legend?.x??1.02)-x)<.002 && plot.layout.margin?.r===right) return;
    adjustingPlots.add(plot);
    Promise.resolve(window.Plotly.update(plot,{'colorbar.len':length},
      {'margin.r':right,'legend.x':x},[0])).finally(()=>{
        adjustingPlots.delete(plot);
        requestAnimationFrame(()=>fitPlotDecorations(plot));
      });
  }
  // Dependency-free unit checks can import the persistence and styling layer.
  if (typeof module !== 'undefined' && module.exports) {
    module.exports = {KEY,defaults,normalise,load,save,plotFonts,plotLayout,plotData,heatmapHoverData};
    return;
  }
  window.nimPreferences = {plotFonts,plotLayout,plotData,fitPlotDecorations,
    getLayout:()=>prefs.layout,
    updateLayout(layout) {
      if (!prefs.rememberLayout || !validLayout(layout)) return;
      prefs.layout=layout; clearTimeout(saveTimer);saveTimer=setTimeout(persist,150);
    },
  };
  let storage;
  try { storage = window.localStorage; } catch { /* storage may be disabled */ }
  let {prefs, unavailable} = load(storage);
  const media = window.matchMedia('(prefers-color-scheme: dark)');
  const state = window.trame.state;
  const initialArrayLimit=Number(state.get('volume_preview_mib'));
  let dialog, saveTimer = null, applyingViewPreferences=false;
  const viewPreferences={showBeam:'beam_visible',stereoEnabled:'draft_stereo_enabled',stereoStrength:'draft_stereo_strength',stereoSwap:'draft_stereo_swap',stereoForeground:'draft_stereo_foreground',cropUnits:'crop_units',logIq:'log_iq'};

  function updateNotice() {
    if (dialog) dialog.querySelector('[data-storage-notice]').textContent = unavailable
      ? 'Changes apply now, but browser storage is unavailable.'
      : 'Preferences saved in this browser.';
  }
  function persist() {
    unavailable = !save(storage,prefs);
    updateNotice();
  }
  function restoreLayout() { window.nimWorkspace.restore(prefs.layout); }
  function syncControls() {
    if (!dialog) return;
    dialog.querySelector('#pref-theme').value = prefs.theme;
    dialog.querySelector('#pref-scale').value = prefs.textScale;
    dialog.querySelector('#pref-scale-number').value = prefs.textScale;
    dialog.querySelector('#pref-plot-scale').value = prefs.plotScale;
    dialog.querySelector('#pref-plot-scale-slider').value = prefs.plotScale;
    dialog.querySelector('#pref-layout').checked = prefs.rememberLayout;
    dialog.querySelector('#pref-axes').checked = prefs.showAxes;
    dialog.querySelector('#pref-array-limit').value = prefs.voxelArrayMib ?? state.get('volume_preview_mib');
    updateNotice();
  }
  function apply() {
    const theme = prefs.theme === 'system' ? (media.matches ? 'dark' : 'light') : prefs.theme;
    document.documentElement.dataset.theme = theme;
    document.documentElement.style.fontSize = `${14*prefs.textScale/100}px`;
    syncControls();
    applyingViewPreferences=true;
    try {
      for(const [preference,key] of Object.entries(viewPreferences))
        if(!key.startsWith('draft_stereo_'))state.set(key,prefs[preference]);
      const restoreStereo=()=>window.nimStereo.restore({enabled:prefs.stereoEnabled,strength:prefs.stereoStrength,swap:prefs.stereoSwap,foreground:prefs.stereoForeground});
      if(window.nimStereo)restoreStereo();
      else window.addEventListener('nim-stereo-ready',restoreStereo,{once:true});
    } finally {applyingViewPreferences=false;}
    const {rotationFps,rotationStep}=prefs;
    state.set('rotation_fps',rotationFps);
    state.set('rotation_step',rotationStep);
    const limit=prefs.voxelArrayMib ?? initialArrayLimit;
    if (Number.isFinite(limit) && limit>=1) {
      prefs.voxelArrayMib=limit;
      const changed=Number(state.get('volume_preview_mib'))!==limit;
      state.set('volume_preview_mib',limit);
      if(changed && state.get('has_volume') && !state.get('volume_loading')) {
        const refresh=()=>{
          if(state.get('has_volume') && !state.get('volume_loading'))window.nimCrop.submit(true);
        };
        if(window.nimCrop)refresh();
        else window.addEventListener('nim-crop-ready',refresh,{once:true});
      }
    }
    state.set('ui_theme',theme);
    state.set('ui_text_scale',prefs.textScale);
    state.set('ui_plot_scale',prefs.plotScale);
    window.trame.trigger('nim_axes_visibility',[prefs.showAxes]).catch(console.error);
    // Plotly and the remote VTK view both observe their container dimensions.
    window.dispatchEvent(new Event('resize'));
  }
  function buildDialog() {
    dialog = document.createElement('dialog');
    dialog.className = 'settings-dialog';
    dialog.setAttribute('aria-labelledby','settings-title');
    dialog.innerHTML = `
      <form method="dialog">
        <h2 id="settings-title">Settings</h2>
        <div class="settings-row"><label for="pref-theme">Color theme</label>
          <select id="pref-theme"><option value="system">System</option><option value="light">Light</option><option value="dark">Dark</option></select></div>
        <div class="settings-row"><label for="pref-scale-number">Text size</label>
          <input id="pref-scale" aria-label="Text size slider" type="range" min="80" max="160" step="5">
          <span class="settings-number"><input id="pref-scale-number" type="number" min="80" max="160" step="5"><span>%</span></span></div>
        <div class="settings-row"><label for="pref-plot-scale">Plot font size</label>
          <input id="pref-plot-scale-slider" aria-label="Plot font size slider" type="range" min="50" max="200" step="5">
          <span class="settings-number"><input id="pref-plot-scale" title="Relative to interface text size" type="number" min="50" max="200" step="5"><span>%</span></span></div>
        <div class="settings-row"><label for="pref-array-limit">Voxel array limit (MiB)</label>
          <input id="pref-array-limit" type="number" min="1" step="1"></div>
        <label class="settings-check"><input id="pref-layout" type="checkbox"> Remember panel layout and sizes</label>
        <label class="settings-check"><input id="pref-axes" type="checkbox"> Show coordinate axes</label>
        <p class="settings-help" data-storage-notice></p>
        <div class="settings-actions"><button type="button" id="pref-reset">Reset preferences</button><button value="close">Close</button></div>
      </form>`;
    document.body.appendChild(dialog);
    const fontSliders = {'pref-scale': ['textScale','pref-scale-number'],
                         'pref-plot-scale-slider': ['plotScale','pref-plot-scale']};
    dialog.addEventListener('change', event => {
      const setting = fontSliders[event.target.id];
      if (!setting) return;
      prefs[setting[0]] = Number(event.target.value);
      prefs = normalise(prefs);
      apply();
      persist();
    });
    dialog.addEventListener('input', event => {
      const setting = fontSliders[event.target.id];
      if (setting) {
        dialog.querySelector('#'+setting[1]).value = event.target.value;
        return;
      }
      if (event.target.id === 'pref-array-limit') {
        const limit=Number(event.target.value);
        if (Number.isFinite(limit) && limit>=1) {
          state.set('volume_preview_mib',limit);
          if(state.get('has_volume') && !state.get('volume_loading'))window.nimCrop.submit();
        }
        return;
      }
      if (event.target.id === 'pref-theme') prefs.theme = event.target.value;
      if (event.target.id === 'pref-scale-number') {
        if(!event.target.value || !event.target.validity.valid)return;
        prefs.textScale = Number(event.target.value);
      }
      if (event.target.id === 'pref-plot-scale') {
        if(!event.target.value || !event.target.validity.valid)return;
        prefs.plotScale = Number(event.target.value);
      }
      if (event.target.id === 'pref-axes') prefs.showAxes = event.target.checked;
      if (event.target.id === 'pref-layout') {
        prefs.rememberLayout = event.target.checked;
        if (!prefs.rememberLayout) prefs.layout = defaults().layout;
        // Capture the current dock arrangement even when the toggle is enabled
        // after a drag (no subsequent layout-change event is needed).
        if (prefs.rememberLayout && window.nimWorkspace.currentLayout) prefs.layout=window.nimWorkspace.savedLayout(window.nimWorkspace.currentLayout);
      }
      prefs = normalise(prefs);
      apply();
      persist();
    });
    dialog.querySelector('#pref-reset').addEventListener('click', () => {
      clearTimeout(saveTimer);
      prefs = defaults();
      restoreLayout();
      apply();
      persist();
    });
    syncControls();
  }
  state.addListener(({type,keys=[]}) => {
    if(type==='dirty-state' && !applyingViewPreferences) {
      let changed=false;
      for(const [preference,key] of Object.entries(viewPreferences)) {
        if(!keys.includes(key))continue;
        const value=state.get(key);
        const valid=preference==='stereoStrength'
          ? typeof value==='number' && Number.isFinite(value) && value>=0 && value<=5
          : preference==='cropUnits' ? ['voxel','um'].includes(value)
          : preference==='stereoForeground' ? ['reduce','clip'].includes(value)
          : typeof value==='boolean';
        if(valid && prefs[preference]!==value) {prefs[preference]=value;changed=true;}
      }
      if(changed) {clearTimeout(saveTimer);saveTimer=setTimeout(persist,150);}
    }
    if(type==='dirty-state' && keys.includes('volume_preview_mib')) {
      const limit=Number(state.get('volume_preview_mib'));
      if(Number.isFinite(limit) && limit>=1) {
        prefs.voxelArrayMib=limit;
        const input=dialog?.querySelector('#pref-array-limit');
        if(input && document.activeElement!==input)input.value=limit;
        clearTimeout(saveTimer);saveTimer=setTimeout(persist,150);
      }
    }
    if (type === 'dirty-state' && keys.some(key => key === 'rotation_fps' || key === 'rotation_step')) {
      const frequency=Number(state.get('rotation_fps')),step=Number(state.get('rotation_step'));
      if (Number.isFinite(frequency) && frequency >= 1 && frequency <= 60 &&
          Number.isFinite(step) && step >= .1 && step <= 180) {
        prefs.rotationFps=frequency; prefs.rotationStep=step;
        clearTimeout(saveTimer); saveTimer=setTimeout(persist,150);
      }
    }

  });
  window.addEventListener('pagehide', () => { window.nimWorkspace.captureLayout();clearTimeout(saveTimer);persist(); });
  media.addEventListener('change', () => { if (prefs.theme === 'system') apply(); });
  document.addEventListener('click', event => {
    if (!event.target.closest('#open-settings')) return;
    if (!dialog) buildDialog();
    syncControls();
    if (!dialog.open) dialog.showModal();
  });
  restoreLayout();
  apply();
  window.dispatchEvent(new Event('nim-preferences-ready'));
})(typeof module !== 'undefined' && module.exports ? require('./workspace.js') : window.nimWorkspace);
