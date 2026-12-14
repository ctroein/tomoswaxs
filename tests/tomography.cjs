const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
module.exports=async function checkTomography(){
 const values={tomo_low:.015,tomo_high:.05,tomo_ray:[[0,1],[2,3]],workspace_tabs:['tomography'],saxs_available:true,sample_context:'a'};
 const listeners=[],frames=[],calls=[];let styles=0;
 const trace={x:[],y:[]};const plot={data:[{},{},trace],_fullData:[{},{},trace]};
 const window={trame:{state:{get:k=>values[k],set:(k,v)=>values[k]=v,addListener:f=>listeners.push(f)},refs:{tomoPlot:{$el:{matches:()=>true,data:plot.data,_fullData:plot._fullData}}},trigger:(...a)=>calls.push(a)},
   Plotly:{restyle:async(p,v)=>{styles++;trace.x=v.x[0];trace.y=v.y[0];trace.visible=v.visible;window.nimTomography.ray();}}};
 const context={window,Boolean,Array,requestAnimationFrame:f=>frames.push(f)};
 vm.runInNewContext(fs.readFileSync('src/tomoswaxs/assets/tomography.js','utf8'),context);
 assert.equal(calls[0][0],'nim_tomography');assert.equal(calls[0][1][0].enabled,true);
 async function drain(){let loops=0;while(frames.length){assert.ok(++loops<10,'No after-plot/restyle feedback loop');await frames.shift()();}}
 window.nimTomography.ray();await drain();assert.equal(styles,1);
 window.nimTomography.ray();await drain();assert.equal(styles,1);
 values.tomo_ray=[[5,6],[7,8]];window.nimTomography.ray();window.nimTomography.ray();await drain();assert.equal(styles,2);
 assert.deepEqual(trace.x,[5,6]);
 values.tomo_ray_visible=false;window.nimTomography.ray();await drain();assert.equal(trace.visible,false);assert.equal(styles,3);
 values.tomo_low_input=.02;values.tomo_high_input=.1;window.nimTomography.band();
 assert.equal(calls.at(-1)[1][0].low,.02);assert.equal(calls.at(-1)[1][0].high,.1);
 values.tomo_q_min=.0013;values.tomo_q_max=.2;values.tomo_low_input=.015;
 window.nimTomography.step('low',1);assert.equal(values.tomo_low_input,.02,'Step by .005 without snapping to a grid anchored at the data minimum');
 values.tomo_low_input=.003;window.nimTomography.step('low',-1);assert.equal(values.tomo_low_input,.0013);
 values.tomo_high_input=.198;window.nimTomography.step('high',1);assert.equal(values.tomo_high_input,.2);
 const atBoundary=calls.length;window.nimTomography.step('high',1);assert.equal(calls.length,atBoundary);
 const arrow=window.nimTomography.beamArrow([[-5,5],[0,0]],[-1,1],[-1,1]);
 assert.ok(arrow.x>arrow.ax && arrow.x<0,'Arrow points downstream near the incoming visible edge');
 const reverse=window.nimTomography.beamArrow([[5,-5],[0,0]],[-1,1],[-1,1]);
 assert.ok(reverse.x<reverse.ax && reverse.x>0,'Reversing the beam reverses the arrow');
 assert.equal(window.nimTomography.beamArrow([[-5,5],[2,2]],[-1,1],[-1,1]),null);
 window.nimTomography.beam(false);assert.equal(calls.at(-1)[1][0].show_beam,false);
 values.workspace_tabs=[];listeners[0]({type:'dirty-state',keys:['workspace_tabs']});
 assert.equal(calls.at(-1)[1][0].enabled,false);
};
if(require.main===module)module.exports().catch(e=>{console.error(e);process.exitCode=1;});
