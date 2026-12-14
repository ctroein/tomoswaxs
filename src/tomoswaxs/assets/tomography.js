/* Tomography controls keep acquired SWAXS coordinates unchanged. */
(() => {
  const state=window.trame.state,get=name=>state.get(name);
  let enabled=null,scheduled=false,busy=false,pending=false;
  function ray() {
    pending=true;
    if(scheduled || busy)return;
    scheduled=true;requestAnimationFrame(async()=>{
      scheduled=false;pending=false;
      const root=window.trame.refs.tomoPlot?.$el;
      const plot=root?.matches?.('.js-plotly-plot') ? root : root?.querySelector('.js-plotly-plot');
      const value=get('tomo_ray');
      if(!plot?.data?.[2] || !value || !window.Plotly)return;
      const trace=plot._fullData?.[2] || plot.data[2];
      const same=(a,b)=>a?.length===b?.length && Array.from(a).every((v,i)=>v===b[i]);
      const visible=get('tomo_ray_visible')!==false;
      busy=true;
      try {
        if(!same(trace.x,value[0]) || !same(trace.y,value[1]) || (trace.visible!==false)!==visible)
          await window.Plotly.restyle(plot,{x:[value[0]],y:[value[1]],visible},[2]);
        const layout=plot._fullLayout;
        if(!layout?.xaxis || !layout?.yaxis || !window.Plotly.update)return;
        const x=layout.xaxis,y=layout.yaxis;
        // Equal physical X/Z scale can shrink the axis domains inside the panel.
        // Anchor the scale to the image domain, rather than the paper's right edge.
        const bar={x:x.domain[1],y:(y.domain[0]+y.domain[1])/2,len:y.domain[1]-y.domain[0]};
        const currentBar=plot._fullData?.[0]?.colorbar || plot.data[0].colorbar || {};
        const changes={};
        for(const [key,target] of Object.entries(bar))
          if(Math.abs((currentBar[key] ?? Infinity)-target)>1e-8)changes[`colorbar.${key}`]=target;
        const annotations=plot.layout.annotations || [];
        const previous=annotations.find(a=>a.name==='tomo-beam-direction');
        const arrow=visible ? beamArrow(value,x.range,y.range) : null;
        if(arrow)arrow.arrowcolor=trace.line?.color || '#5dd9ff';
        const fields=['x','y','ax','ay'];
        const arrowChanged=Boolean(previous)!==Boolean(arrow) ||
          (arrow && (fields.some(key=>Math.abs(previous[key]-arrow[key])>1e-8) || previous.arrowcolor!==arrow.arrowcolor));
        const update=arrowChanged ? {annotations:[...annotations.filter(a=>a.name!=='tomo-beam-direction'),...(arrow ? [arrow] : [])]} : {};
        if(Object.keys(changes).length || arrowChanged)await window.Plotly.update(plot,changes,update,[0]);
      }
      finally {busy=false;if(pending)ray();}
    });
  }
  function beamArrow(points,xrange,yrange) {
    if(points?.[0]?.length!==2 || points?.[1]?.length!==2 || !xrange || !yrange)return null;
    const origin=[points[0][0],points[1][0]],delta=[points[0][1]-origin[0],points[1][1]-origin[1]];
    let entry=0,exit=1;
    for(const [i,range] of [xrange,yrange].entries()) {
      const low=Math.min(...range),high=Math.max(...range);
      if(Math.abs(delta[i])<1e-12) {if(origin[i]<low || origin[i]>high)return null;continue;}
      const a=(low-origin[i])/delta[i],b=(high-origin[i])/delta[i];
      entry=Math.max(entry,Math.min(a,b));exit=Math.min(exit,Math.max(a,b));
    }
    if(exit-entry<1e-10)return null;
    const head=entry+.12*(exit-entry),tail=entry+.05*(exit-entry);
    return {name:'tomo-beam-direction',text:'',showarrow:true,xref:'x',yref:'y',axref:'x',ayref:'y',
      x:origin[0]+head*delta[0],y:origin[1]+head*delta[1],
      ax:origin[0]+tail*delta[0],ay:origin[1]+tail*delta[1],
      arrowhead:2,arrowsize:1.2,arrowwidth:1.5,arrowcolor:'#5dd9ff'};
  }
  const submit=options=>window.trame.trigger('nim_tomography',[options,get('sample_context')]);
  function sync() {
    state.set('tomo_low_input',get('tomo_low'));
    state.set('tomo_high_input',get('tomo_high'));
  }
  function open(force=false) {
    const next=Boolean(get('workspace_tabs')?.includes('tomography') && get('saxs_available'));
    if(force || next!==enabled) {enabled=next;submit({enabled:next});}
  }
  window.nimTomography={ray,beamArrow,beam(value){submit({show_beam:value});},band(){
      for(const key of ['low','high']) {
        const value=get(`tomo_${key}_input`),min=get('tomo_q_min'),max=get('tomo_q_max');
        if(value!=='' && value!=null && min!=null && max!=null && Number.isFinite(Number(value)))
          state.set(`tomo_${key}_input`,Math.max(min,Math.min(max,Number(value))));
      }
      submit({low:get('tomo_low_input'),high:get('tomo_high_input')});
    },
    step(key,direction) {
      if(!['low','high'].includes(key))return;
      const raw=get(`tomo_${key}_input`),low=get('tomo_q_min'),high=get('tomo_q_max');
      if(raw==='' || raw==null || low==null || high==null || ![Number(raw),low,high].every(Number.isFinite))return;
      const next=Math.max(low,Math.min(high,Number((Number(raw)+direction*.005).toPrecision(12))));
      if(next===Number(raw))return;
      state.set(`tomo_${key}_input`,next);this.band();
    },
    display(value){submit({display:value});}};
  state.addListener(({type,keys=[]})=>{
    const ready=type==='ready' || type==='refresh';
    if(ready || keys.some(k=>['tomo_ray','tomo_ray_visible'].includes(k)))ray();
    if(ready || keys.some(k=>['tomo_low','tomo_high','sample_context'].includes(k)))sync();
    if(ready || keys.some(k=>['workspace_tabs','saxs_available','sample_context'].includes(k)))open(ready || keys.includes('sample_context'));
  });
  sync();open();
})();
