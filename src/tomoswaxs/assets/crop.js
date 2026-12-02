/* Crop drafts stay local; complete requests share the bounded update queue. */
(() => {
  const state=window.trame.state;
  let batching=0,positionDirty=false,thicknessDirty=false,physicalDraft=null;
  const draftPosition=()=>Number(state.get('detail_position_draft') ?? state.get('detail_position') ?? 0);
  const draftDepth=()=>Number(state.get('detail_depth_draft') ?? state.get('detail_depth') ?? 100);
  const thickness=()=>draftDepth()>=100 ? null : physicalDraft;
  function syncThickness(force=false) {
    const depth=Number(state.get('detail_depth') ?? 100),value=state.get('detail_thickness_um') ?? '';
    if(!force && thicknessDirty && ((depth>=100)!==(draftDepth()>=100) || Math.abs(Number(value)-Number(thickness()))>.000001))return;
    thicknessDirty=false;
    physicalDraft=value==='' ? null : Number(value);
    state.set('detail_depth_draft',depth);
    state.set('detail_thickness_draft',value==='' ? '' : Number(Number(value).toPrecision(6)));
  }
  function detailSpec() {
    return {enabled:!!state.get('detail_enabled'),depth:draftDepth(),thickness_um:thickness(),position:draftPosition()};
  }
  async function setDrafts(crop) {
    batching++;
    try {
      await state.update(Object.fromEntries([...'xyz'].map((axis,i)=>[`crop_draft_${axis}`,{min:crop[i][0],max:crop[i][1]}])));
      await window.Vue.nextTick();
    } finally {batching--;}
  }
  function syncDrafts() {
    const crop=state.get('crop_bounds');
    if(!Array.isArray(crop) || crop.length!==3)return;
    return setDrafts(crop);
  }
  state.addListener(({type,keys=[]})=>{
    if(type==='ready' || type==='refresh' || keys.includes('sample_context')) {
      positionDirty=false;
      syncThickness(true);
      state.set('detail_position_draft',Number(state.get('detail_position')) || 0);
    }
    if(type==='dirty-state') {
      if(keys.includes('detail_depth') || keys.includes('detail_thickness_um'))syncThickness();
      if(keys.includes('detail_position')) {
        const canonical=Number(state.get('detail_position'));
        if(!positionDirty || Math.abs(canonical-draftPosition())<.001) {
          positionDirty=false;state.set('detail_position_draft',canonical);
        }
      }
    }
    if(type==='ready' || type==='refresh' || (type==='dirty-state' && keys.some(key=>key==='crop_revision' || key==='sample_context'))) syncDrafts();
  });
  state.set('detail_position_draft',Number(state.get('detail_position')) || 0);
  syncThickness(true);
  syncDrafts();
  function selection() {
    const crop='xyz'.split('').map(axis=>{
      const pair=state.get(`crop_draft_${axis}`);
      return [pair?.min,pair?.max];
    });
    if(crop.some(([a,b],i)=> !Number.isInteger(a) || !Number.isInteger(b) || a<0 || a>=b || b>state.get(`crop_max_${'xyz'[i]}`))) {state.set('crop_notice','Enter whole voxel indices with start smaller than end, within the sample.');return null;}
    const limit=Number(state.get('volume_preview_mib'));
    if(!Number.isFinite(limit) || limit<1) {state.set('crop_notice','Enter a voxel array size limit of at least 1 MiB.');return null;}
    return {crop,level:state.get('render_level'),limit,detail_enabled:!!state.get('detail_enabled')};
  }
  function submit(finished=false) {
    if(batching)return;
    const spec=selection();
    if(spec) {state.set('crop_notice','');window.nimUpdates.submit('volume',spec,finished);}
  }
  function display(axis,index,units=state.get('crop_units')) {
    if(index === '' || index == null)return '';
    const i='xyz'.indexOf(axis);
    const value=units==='um' ? state.get('crop_origin_um')[i]+Number(index)*state.get('crop_spacing_um')[i] : Number(index);
    return Number(value.toPrecision(12));
  }
  function alignedRange(row,pair=state.get(`crop_draft_${row.axis}`)) {
    const n=state.get(`crop_max_${row.axis}`);
    const flip=value=>value==='' || value==null ? value : n-value;
    return row.sign<0 ? {min:flip(pair.max),max:flip(pair.min)} : {...pair};
  }
  function alignedOrigin(row) {
    const i='xyz'.indexOf(row.axis),o=state.get('crop_origin_um')[i];
    return row.sign<0 ? -o-state.get(`crop_max_${row.axis}`)*state.get('crop_spacing_um')[i] : o;
  }
  function alignedDisplay(row,index,units=state.get('crop_units')) {
    if(index==='' || index==null)return '';
    const value=units==='um' ? alignedOrigin(row)+Number(index)*state.get('crop_spacing_um')['xyz'.indexOf(row.axis)] : Number(index);
    return Number(value.toPrecision(12));
  }
  function alignedEdit(row,side,raw,finished=false) {
    const i='xyz'.indexOf(row.axis);
    let value=raw==='' ? '' : state.get('crop_units')==='um'
      ? Math.round((Number(raw)-alignedOrigin(row))/state.get('crop_spacing_um')[i]) : Number(raw);
    if(row.sign<0) {
      side=side==='min' ? 'max' : 'min';
      if(value!=='')value=state.get(`crop_max_${row.axis}`)-value;
    }
    const key=`crop_draft_${row.axis}`;
    state.set(key,{...state.get(key),[side]:value});submit(finished);
  }
  window.nimCrop={submit,display,
    alignedRange,alignedDisplay,
    alignedInput(row,side,event) {
      if(state.get('crop_units')!=='um')alignedEdit(row,side,event.target.value);
    },
    alignedCommit(row,side,event) {
      alignedEdit(row,side,event.target.value,true);
      event.target.value=alignedDisplay(row,alignedRange(row)[side]);
    },
    alignedChange(row,value,finished=false) {
      const n=state.get(`crop_max_${row.axis}`);
      this.change(row.axis,row.sign<0 ? {min:n-value.max,max:n-value.min} : value,finished);
    },
    level(value) {
      state.set('detail_enabled',value==='auto' || value==='detail');
      state.set('render_level',value==='detail' ? 'auto' : value);
      submit(true);
    },
    detail(finished=false,enabled=null,depth=null) {
      if(enabled!==null)state.set('detail_enabled',!!enabled);
      if(depth!==null) {
        depth=Number(depth);thicknessDirty=true;state.set('detail_depth_draft',depth);
        const minimum=Number(state.get('detail_min_um')),maximum=Number(state.get('detail_max_um'));
        physicalDraft=depth>=100 ? null : Math.max(minimum,Number((minimum*(maximum/minimum)**(depth/99)).toPrecision(5)));
        state.set('detail_thickness_draft',physicalDraft ?? '');
      }
      window.nimUpdates.submit('detail',detailSpec(),finished);
    },
    thickness(value) {
      if(value==='') {this.detail(true,null,100);return;}
      const number=Number(value),minimum=Number(state.get('detail_min_um')),maximum=Number(state.get('detail_max_um'));
      if(!Number.isFinite(number) || number<minimum) {state.set('crop_notice',`Slice thickness must be at least ${minimum} µm.`);return;}
      state.set('crop_notice','');thicknessDirty=true;
      physicalDraft=number;
      state.set('detail_thickness_draft',number);
      state.set('detail_depth_draft',Math.max(0,Math.min(99,99*Math.log(number/minimum)/Math.log(maximum/minimum))));
      this.detail(true);
    },
    position(value,finished=false) {
      positionDirty=true;
      state.set('detail_position_draft',Number(value));this.detail(finished);
    },
    resetPosition() {this.position(0,true);},
    freeze() {
      window.nimUpdates.submit('detail',{...detailSpec(),
        freeze:!state.get('detail_frozen')},true);
    },
    input(axis,side,event) {
      if(state.get('crop_units')!=='um')this.edit(axis,side,event.target.value);
    },
    commit(axis,side,event) {
      this.editDisplay(axis,side,event.target.value);
      event.target.value=display(axis,state.get(`crop_draft_${axis}`)[side]);
    },
    editDisplay(axis,side,raw) {
      const i='xyz'.indexOf(axis);
      const index=raw==='' ? '' : state.get('crop_units')==='um'
        ? Math.round((Number(raw)-state.get('crop_origin_um')[i])/state.get('crop_spacing_um')[i]) : Number(raw);
      const key=`crop_draft_${axis}`;
      state.set(key,{...state.get(key),[side]:index});submit(true);
    },
    limit(value) {state.set('volume_preview_mib',value==='' ? '' : Number(value));submit();},
    edit(axis,side,value) {
      const key=`crop_draft_${axis}`;
      state.set(key,{...state.get(key),[side]:value==='' ? '' : Number(value)});
      submit();
    },
    change(axis,value,finished=false) {
      if(batching || !['x','y','z'].includes(axis))return;
      // A range slider can collapse its handles; keep at least one voxel.
      const max=state.get(`crop_max_${axis}`);
      let lo=Math.min(max-1,Math.max(0,Math.round(value.min)));
      let hi=Math.min(max,Math.max(lo+1,Math.round(value.max)));
      state.set(`crop_draft_${axis}`,{min:lo,max:hi});
      submit(finished);
    },
    async reset() {
      await setDrafts([...'xyz'].map(axis=>[0,state.get(`crop_max_${axis}`)]));
      submit(true);
    },
    async copy() {
      const spec=selection();
      if(!spec)return;
      const text='['+[...spec.crop].reverse().map(([a,b])=>`${a}:${b}`).join(', ')+']';
      try {await navigator.clipboard.writeText(text);state.set('crop_notice',`Copied ${text}`);}
      catch {state.set('crop_notice',`Coordinates: ${text}`);}
    },
  };
  window.dispatchEvent(new Event('nim-crop-ready'));
})();
