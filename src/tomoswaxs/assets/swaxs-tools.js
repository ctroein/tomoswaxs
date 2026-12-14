/* Link the q-band map to the shared, bounded measurement selection queue. */
(() => {
  const state=window.trame.state;
  const edited=new Set();
  const get=key=>state.get(key);
  const observed=new WeakMap(),adjusting=new WeakSet(),canvases=new WeakMap();
  function legendPlacement(width,height,textWidths,fontSize) {
    const w=Math.max(1,width-64),h=Math.max(1,height-40),line=fontSize*1.45+4;
    const entries=textWidths.map(width=>width+48);
    const column=Math.max(0,...entries);
    const side=w/h>1.8 && w-column>=Math.max(150,w*.45);
    let rows=1,used=0;
    for(const entry of entries) {
      if(used && used+entry>w){rows++;used=0;}
      used+=entry;
    }
    const legendHeight=Math.min(rows*line,Math.max(line,height*.25));
    return side ? {orientation:'v',x:1.02,xanchor:'left',y:1,yanchor:'top',maxheight:h,
      right:Math.ceil(column+20),top:8} :
      {orientation:'h',x:0,xanchor:'left',y:1.02,yanchor:'bottom',maxheight:legendHeight,
       right:12,top:Math.ceil(legendHeight+12)};
  }
  function curveLayout(layout,root,data) {
    const doc=root?.ownerDocument;
    let ctx=doc && canvases.get(doc);
    if(doc && !ctx){ctx=doc.createElement('canvas').getContext('2d');canvases.set(doc,ctx);}
    const size=Number(layout.legend?.font?.size || layout.font?.size || 14);
    if(ctx)ctx.font=`${size}px ${layout.font?.family || 'sans-serif'}`;
    const widths=(data || []).filter(t=>t.visible!==false && t.showlegend!==false)
      .map(t=>{const name=(t.name || '').replace(/<[^>]*>/g,'');return ctx ? ctx.measureText(name).width : name.length*size*.6;});
    const shown=layout.showlegend && widths.length>0;
    const box=root?.getBoundingClientRect();
    const placement=legendPlacement(box?.width || 400,box?.height || 300,widths,size);
    const {right,top,...legend}=placement;
    return {...layout,legend:{...layout.legend,...legend},
      margin:{...layout.margin,l:52,b:32,r:shown ? right : 12,t:shown ? top : 8}};
  }
  function fitCurveLegend(root) {
    if(!root?.isConnected || root.ownerDocument?.defaultView?.closed){if(root){observed.get(root)?.disconnect();observed.delete(root);}return;}
    const plot=root.matches?.('.js-plotly-plot') ? root : root.querySelector('.js-plotly-plot');
    if(!plot?.layout || !window.Plotly || adjusting.has(plot))return;
    const frame=callback=>(root.ownerDocument.defaultView || window).requestAnimationFrame(callback);
    if(!observed.has(root)) {
      const observer=new ResizeObserver(()=>frame(()=>fitCurveLegend(root)));
      observed.set(root,observer);observer.observe(root);
    }
    const next=curveLayout(plot.layout,root,plot.data),changes={};
    for(const key of ['orientation','x','xanchor','y','yanchor','maxheight'])
      if(next.legend[key]!==plot.layout.legend?.[key])changes[`legend.${key}`]=next.legend[key];
    for(const key of ['l','r','t','b'])if(next.margin[key]!==plot.layout.margin?.[key])changes[`margin.${key}`]=next.margin[key];
    if(!Object.keys(changes).length)return;
    adjusting.add(plot);
    Promise.resolve(window.Plotly.relayout(plot,changes)).finally(()=>{
      adjusting.delete(plot);frame(()=>fitCurveLegend(root));
    });
  }
  function formatQ(value) {
    if(value==null || value==='')return '';
    return Number(Number(value).toFixed(get('swaxs_q_decimals') ?? 6));
  }
  function boundValue(key) {
    const draft=get(`swaxs_q_${key}_input`),canonical=get(`swaxs_q_${key}`);
    // Formatting a field is not an edit of its scientific bound.
    const value=canonical!=null && String(draft)===String(formatQ(canonical)) ? canonical : draft;
    return get('swaxs_q_min')!=null && get('swaxs_q_max')!=null && value!=='' && value!=null && Number.isFinite(Number(value))
      ? Math.max(get('swaxs_q_min'),Math.min(get('swaxs_q_max'),Number(value))) : value;
  }
  function syncInputs(force=false) {
    if(force)edited.clear();
    for(const key of ['low','high'])if(!edited.has(key))state.set(`swaxs_q_${key}_input`,formatQ(get(`swaxs_q_${key}`)));
  }
  const open=()=>{
    if(get('workspace_tabs')?.includes('qmap') && get('saxs_available'))
      window.trame.trigger('nim_swaxs_map_open',[get('sample_context')]);
  };
  window.nimSwaxsTools={
    legendPlacement,curveLayout,fitCurveLegend,
    mapCurrent(loading,generation,rendered,mapScan,scan,draftScan) {
      return !loading && generation===rendered && mapScan===scan && mapScan===draftScan;
    },
    mapRendered(root) {
      const plot=root?.matches?.('.js-plotly-plot') ? root : root?.querySelector?.('.js-plotly-plot');
      const meta=plot?.layout?.meta;
      if(meta?.map_generation===get('swaxs_map_generation') && meta?.map_scan===get('swaxs_map_scan'))
        state.set('swaxs_map_rendered',meta.map_generation);
      window.nimPreferences?.fitPlotDecorations(root);
    },
    edit(key) {edited.add(key);},
    band(key) {
      const low=boundValue('low'),high=boundValue('high');
      if(['low','high'].includes(key)) {
        state.set(`swaxs_q_${key}_input`,formatQ(key==='low' ? low : high));edited.delete(key);
      }
      window.trame.trigger('nim_swaxs_band',[low,high,get('sample_context')]);
    },
    step(key,direction) {
      if(!['low','high'].includes(key))return;
      const raw=boundValue(key),low=get('swaxs_q_min'),high=get('swaxs_q_max');
      if(raw==='' || raw==null || low==null || high==null || ![Number(raw),low,high].every(Number.isFinite))return;
      const next=Math.max(low,Math.min(high,Number((Number(raw)+direction*.01).toPrecision(12))));
      if(next===Number(raw))return;
      edited.add(key);state.set(`swaxs_q_${key}_input`,next);this.band(key);
    },
    zoom() {window.trame.trigger('nim_swaxs_map_zoom',[!get('swaxs_map_zoom'),get('sample_context')]);},
    coordinates(value) {window.trame.trigger('nim_swaxs_coordinates',[value,get('sample_context')]);},
    display(value) {window.trame.trigger('nim_swaxs_map_display',[value,get('sample_context')]);},
    mapClick(event) {
      if(!this.mapCurrent(get('swaxs_map_loading'),get('swaxs_map_generation'),get('swaxs_map_rendered'),get('swaxs_map_scan'),get('saxs_scan'),get('saxs_draft_scan')) || !get('saxs_available'))return;
      const point=event?.points?.[0];
      if(!point || point.curveNumber!==0)return;
      const nearest=(values,value)=>values.reduce((best,x,i)=>Math.abs(x-value)<Math.abs(values[best]-value) ? i : best,0);
      const x=get('swaxs_map_x') || [],angles=get('swaxs_map_angles') || [];
      if(!x.length || !angles.length)return;
      const row=nearest(angles,point.y),displayColumn=nearest(x,point.x);
      const columns=get('swaxs_map_columns');
      const column=columns?.length ? columns[row]?.[displayColumn] : displayColumn;
      if(!Number.isInteger(column) || column<0)return;
      state.set('saxs_draft_scan',get('swaxs_map_scan'));
      state.set('saxs_draft_row',row);
      state.set('saxs_draft_column',column);
      window.nimSaxs.select(true);
    },
  };
  state.addListener(({type,keys=[]})=>{
    const force=type==='ready' || type==='refresh' || keys.some(k=>['sample_context','saxs_scan'].includes(k));
    if(type==='ready' || type==='refresh' || (type==='dirty-state' && keys.some(k=>['swaxs_q_low','swaxs_q_high','swaxs_q_decimals','sample_context','saxs_scan'].includes(k))))
      syncInputs(force);
    if(type==='ready' || type==='refresh' || (type==='dirty-state' && keys.some(k=>['workspace_tabs','saxs_available','saxs_revision','sample_context'].includes(k))))open();
  });
  syncInputs();
  open();
})();
