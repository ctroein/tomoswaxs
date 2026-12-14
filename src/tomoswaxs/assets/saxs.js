/* Acquisition-grid drafts; the shared queue sends only the newest selection. */
(() => {
  const state=window.trame.state;
  let pending=null,xTarget=null;
  const editing=new Set();
  const get=name=>state.get(name);
  const formatCoordinate=value=>value==null || value==='' ? '' : Number(Number(value).toFixed(4));
  function axis(kind) {
    const axes=get('saxs_axes')?.[Number(get('saxs_draft_scan'))];
    return kind==='x' && axes?.x_rows ? (axes.x_rows[Number(get('saxs_draft_row'))] || []) : axes?.[kind] || [];
  }
  function numbers() {
    for(const [kind,key] of [['x','column'],['angle','row']]) {
      if(!editing.has(kind)) {
        const value=axis(kind)[get(`saxs_draft_${key}`)];
        state.set(`saxs_input_${kind}`,kind==='x' && value!=null ? Number(Number(value).toFixed(2)) : formatCoordinate(value));
      }
    }
  }
  function sync(force=false) {
    const current=['scan','row','column'].map(name=>get(`saxs_${name}`) || 0);
    if(!force && pending && pending.some((value,i)=>value!==current[i]))return;
    const external=force || !pending;
    pending=null;
    if(force)editing.clear();
    for(const name of ['scan','row','column']) state.set(`saxs_draft_${name}`,get(`saxs_${name}`) || 0);
    if(external)xTarget=axis('x')[get('saxs_draft_column')];
    numbers();
    state.set('saxs_input_notice','');
  }
  function select(finished=false,keepX=false) {
    const scan=Number(get('saxs_draft_scan'));
    const row=Number(get('saxs_draft_row'));let column=Number(get('saxs_draft_column'));
    if(![scan,row,column].every(Number.isInteger) || row<0 || column<0 || row>=axis('angle').length || column>=axis('x').length) return;
    if(keepX && get('saxs_x_coordinate')==='sample' && Number.isFinite(xTarget)) {
      const xs=axis('x');
      column=xs.reduce((best,value,i)=>Math.abs(value-xTarget)<Math.abs(xs[best]-xTarget) ? i : best,0);
      state.set('saxs_draft_column',column);
    } else xTarget=axis('x')[column];
    const placement={};
    for(const key of ['x_origin','y_origin','x_sign','y_sign','angle_sign','reference_x_um','reference_y_um','beam_shift_x_um','beam_shift_y_um','axis_x_um','axis_z_um','sample_to_stage_deg','centre_x_um','centre_z_um']) {
      const value=get(`saxs_map_${key}`) ?? (key.endsWith('_sign') ? 1 : 0);
      if(value === '' || value === null || !Number.isFinite(Number(value))) {
        state.set('saxs_input_notice','Enter finite CT placement values.');return;
      }
      placement[key]=Number(value);
    }
    state.set('saxs_input_notice','');
    placement.sample_frame_version=1;
    placement.sample_reflect_x=Boolean(get('saxs_map_sample_reflect_x'));
    placement.model=get('saxs_map_model') || 'manual';
    const rows=get('saxs_map_motors') || [];
    if(rows.some(row=>['reference','x','y'].some(key=>row[key] === '' || row[key] == null || !Number.isFinite(Number(row[key]))))) {state.set('saxs_input_notice','Enter finite motor registration values.');return;}
    placement.motors=rows.map(row=>({...row,reference:Number(row.reference),x:Number(row.x),y:Number(row.y)}));
    pending=[scan,row,column];
    numbers();
    window.nimCoordinates?.pause();
    window.nimUpdates.submit('saxs',{scan,row,column,placement,link_ct:get('saxs_link_ct')},finished);
  }
  window.nimSaxs={select,
    fit(action) {
      if(action==='run' || action==='apply')this.fitClampQ();
      const options={scans:(get('registration_fit_scans') || []).filter(s=>s.selected).map(s=>s.value),
        band:{low:get('registration_fit_q_low'),high:get('registration_fit_q_high')},parameters:(get('registration_fit_parameters') || []).filter(p=>p.selected).map(p=>p.key),
        sigma_um:get('registration_fit_sigma'),limit_um:get('registration_fit_limit'),
        scan:get('registration_fit_preview_scan')};
      if(action==='apply') {state.set('registration_fit_ready',false);window.nimUpdates.submit('saxs',{apply_registration_fit:get('registration_fit_token'),fit_options:options},true);}
      else window.trame.trigger('nim_registration_fit',[action,options,get('sample_context')]);
    },
    fitClampQ() {
      for(const key of ['low','high']) {
        const field='registration_fit_q_'+key,value=get(field),min=get('registration_fit_q_min'),max=get('registration_fit_q_max');
        if(value!=='' && value!=null && min!=null && max!=null && Number.isFinite(Number(value)))
          state.set(field,Math.max(min,Math.min(max,Number(value))));
      }
    },
    fitEdited() {
      state.set('registration_fit_ready',false);
      if(get('registration_fit_rows')?.length)state.set('registration_fit_status','Options changed');
    },
    fitStep(key,direction) {
      const field='registration_fit_'+key,value=get(field);
      if(value==='' || !Number.isFinite(Number(value)))return;
      let next=Number((Number(value)+direction*(key.startsWith('q_') ? .005 : 1)).toPrecision(12));
      if(key.startsWith('q_'))next=Math.max(get('registration_fit_q_min'),Math.min(get('registration_fit_q_max'),next));
      else if(next<=0)return;
      state.set(field,next);this.fitEdited();
    },
    restoreRegistration() {window.nimUpdates.submit('saxs',{restore_registration:true},true);},
    formatCoordinate,
    axis,
    coordinates(value) {editing.clear();window.trame.trigger('nim_saxs_coordinates',[value,get('sample_context')]);},
    placement(key,value) {
      state.set(`saxs_map_${key}`,typeof value==='boolean' ? value : value==='' ? '' : Number(value));
      select(true);
    },
    motorPlacement(name,key,value) {
      const rows=get('saxs_map_motors').map(row=>row.name===name ? {...row,[key]:value==='' ? '' : Number(value)} : row);
      state.set('saxs_map_motors',rows);select(true);
    },
    edit(kind) {editing.add(kind);},
    scan() {
      state.set('saxs_draft_row',Math.min(Number(get('saxs_draft_row')) || 0,axis('angle').length-1));
      state.set('saxs_draft_column',Math.min(Number(get('saxs_draft_column')) || 0,axis('x').length-1));
      select(true);
    },
    position(kind,value) {
      if(!['x','angle'].includes(kind))return;
      if(value === '' || !Number.isFinite(Number(value))) {state.set('saxs_input_notice','Enter a position or angle.');return;}
      const coordinates=axis(kind);
      if(!coordinates.length)return;
      const distance=(a,b)=>kind==='angle' ? Math.abs(((a-b)%360+540)%360-180) : Math.abs(a-b);
      const nearest=coordinates.reduce((best,v,i)=>distance(v,Number(value))<distance(coordinates[best],Number(value)) ? i : best,0);
      const relative=kind==='x' && get('saxs_x_coordinate')==='sample';
      if(!relative && distance(coordinates[nearest],Number(value))>(kind==='x' ? .00500001 : .000050001)) {editing.delete(kind);numbers();state.set('saxs_input_notice','Choose an acquired position or rotation.');return;}
      editing.delete(kind);
      if(relative)xTarget=Number(value);
      state.set(kind==='x' ? 'saxs_draft_column' : 'saxs_draft_row',nearest);select(true,relative || kind==='angle');
    },
    step(kind,direction) {
      const key=kind==='x' ? 'saxs_draft_column' : 'saxs_draft_row';
      editing.delete(kind);
      const next=Math.max(0,Math.min(axis(kind).length-1,Number(get(key))+direction));
      if(next===Number(get(key))) {numbers();return;}
      state.set(key,next);select(true,kind==='angle');
    },

  };
  state.addListener(({type,keys=[]})=>{
    if(type==='ready' || type==='refresh' || (type==='dirty-state' && keys.some(k=>['saxs_axes','sample_context'].includes(k))))sync(true);
    else if(type==='dirty-state' && keys.includes('saxs_revision'))sync();
  });
  sync();
})();
