const assert = require('node:assert/strict');
const fs=require('node:fs'), vm=require('node:vm'), path=require('node:path');
const {createLatestUpdates} = require('../src/tomoswaxs/assets/updates.js');
const {wrapAngle,createRotation,createPixelSizes} = require('../src/tomoswaxs/assets/coordinates.js');
module.exports = async function checkCoordinates() {
  assert.equal(wrapAngle(185),-175);
  assert.equal(wrapAngle(-185),175);
  assert.equal(wrapAngle(180),180);
  assert.equal(wrapAngle(1085),5);
  let clock=0, angle=179, callback, cancelled=false, playing=false, finals=0;
  const rotation=createRotation({getAngle:()=>angle,setAngle:value=>{angle=value;},
    setPlaying:value=>{playing=value;},finish:()=>{finals++;},now:()=>clock,
    setTimer:fn=>{callback=fn;return 1;},clearTimer:()=>{cancelled=true;}});
  rotation.play();
  clock=200;callback();
  assert.equal(angle,-175);
  clock=1200;callback();
  assert.equal(angle,-145,'Rotation uses elapsed time, not queued ticks');
  rotation.pause();
  assert.equal(playing,false);
  assert.equal(cancelled,true);
  assert.equal(finals,1);
  clock=2000;callback();
  assert.equal(angle,-145,'Paused callbacks cannot move the sample');

  let frequency=10, step=2, delay;
  clock=0;angle=0;
  const adjustable=createRotation({getSettings:()=>({frequency,step}),getAngle:()=>angle,
    setAngle:value=>{angle=value;},setPlaying:value=>{playing=value;},finish(){},now:()=>clock,
    setTimer:(fn,ms)=>{callback=fn;delay=ms;return 1;},clearTimer(){}});
  adjustable.play();
  assert.equal(delay,100);
  clock=100;callback();assert.equal(angle,2);
  frequency=40;step=.5;adjustable.configure();
  assert.equal(delay,25);
  clock=125;callback();assert.equal(angle,2.5);
  clock=1125;callback();assert.equal(angle,22.5,'Late ticks advance to the current pose without replaying missed frames');
  frequency=0;adjustable.configure();assert.equal(playing,false,'Invalid playback settings pause rotation');

  const sizes={sample_voxel_x:2,sample_voxel_y:3,sample_voxel_z:5,sample_voxel_linked:true};
  const linked=createPixelSizes({get:key=>sizes[key],set:(key,value)=>{sizes[key]=value;}});
  linked.begin('sample');sizes.sample_voxel_x=4;linked.change('sample','x','4');
  assert.deepEqual([sizes.sample_voxel_x,sizes.sample_voxel_y,sizes.sample_voxel_z],[4,6,10]);
  linked.begin('sample');sizes.sample_voxel_y=3;linked.change('sample','y','3');
  assert.deepEqual([sizes.sample_voxel_x,sizes.sample_voxel_y,sizes.sample_voxel_z],[2,3,5]);
  sizes.sample_voxel_linked=false;linked.begin('sample');sizes.sample_voxel_z=8;linked.change('sample','z','8');
  assert.deepEqual([sizes.sample_voxel_x,sizes.sample_voxel_y,sizes.sample_voxel_z],[2,3,8]);
  sizes.sample_voxel_linked=true;linked.begin('sample');
  assert.deepEqual([sizes.sample_voxel_x,sizes.sample_voxel_y,sizes.sample_voxel_z],[2,3,8],'Locking preserves existing dimensions');
  sizes.sample_voxel_z=4;linked.change('sample','z','4');
  assert.deepEqual([sizes.sample_voxel_x,sizes.sample_voxel_y,sizes.sample_voxel_z],[1,1.5,4]);
  linked.begin('sample');sizes.sample_voxel_x=0;linked.change('sample','x','0');linked.begin('sample');
  sizes.sample_voxel_x=2;linked.change('sample','x','2');
  assert.deepEqual([sizes.sample_voxel_x,sizes.sample_voxel_y,sizes.sample_voxel_z],[2,3,8],'An invalid edit preserves the last valid ratio');

  const values={stage_x_um:250,stage_y_um:0,angle:35,camera_angle:35,draft_camera_angle:0,rotation_playing:false};
  const listeners=[],submitted=[],handlers={};let controls,browserClock=0,browserTimer;
  const state={get:key=>values[key],addListener:fn=>listeners.push(fn),set(key,value){
    if(values[key]===value)return;
    values[key]=value;listeners.forEach(fn=>fn({type:'dirty-state',keys:[key]}));
  }};
  vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../src/tomoswaxs/assets/coordinates.js'),'utf8'),{
    window:controls={trame:{state},nimUpdates:{submit:(kind,value)=>submitted.push([kind,value])}},
    document:{addEventListener:(name,fn)=>{handlers[name]=fn;},hidden:false},
    performance:{now:()=>browserClock},setTimeout:fn=>{browserTimer=fn;return 1;},clearTimeout(){},console,
  });
  assert.equal(values.draft_camera_angle,35);
  assert.equal(submitted.length,0);
  state.set('draft_camera_angle',185);
  assert.equal(values.draft_camera_angle,-175);
  assert.equal(submitted.at(-1)[0],'camera');
  assert.equal(submitted.at(-1)[1].angle,-175);
  assert.equal(values.angle,35,'Camera drafts leave the sample angle unchanged');
  state.set('camera_angle',170);
  assert.equal(values.draft_camera_angle,-175,'Old acknowledgements preserve newer camera drafts');
  state.set('camera_angle',-175);assert.equal(values.draft_camera_angle,-175);
  const before=submitted.length;
  state.set('stage_x_um',700);state.set('angle',90);
  assert.equal(values.draft_x,700);assert.equal(values.draft_angle,90);
  assert.equal(submitted.length,before,'Measurement poses do not submit camera or sample changes');
  state.set('draft_camera_angle','');state.set('camera_angle',0);
  assert.equal(values.draft_camera_angle,'');
  state.set('sample_context','next-sample');
  assert.equal(values.draft_camera_angle,0);

  let sent=0, queueClock=0, requestedFrequency=2, retry;
  const paced=createLatestUpdates(async()=>{sent++;}, {
    now:()=>queueClock,interval:()=>1000/requestedFrequency,
    setTimer:fn=>{retry=fn;return 1;},clearTimer(){},
  });
  paced.submit('pose',{values:{angle:1}});
  await new Promise(setImmediate);
  queueClock=100;paced.submit('pose',{values:{angle:2}});
  assert.equal(sent,1);
  requestedFrequency=20;queueClock=150;retry();
  assert.equal(sent,2,'Playback frequency replaces the fixed interaction interval');
  await new Promise(setImmediate);

  values.rotation_fps=20;values.rotation_step=1.5;
  const clickTarget=id=>({target:{closest:selector=>selector.split(',').some(part=>part.trim()===id) ? {} : null}});
  handlers.click(clickTarget('#rotation-toggle'));
  assert.equal(values.rotation_playing,true);
  browserClock+=50;browserTimer();
  assert.equal(submitted.at(-1)[1].finished,false,'Playback frames are intermediate camera updates');
  const duringPlayback=submitted.length;
  handlers.focusout({target:{matches:()=>true}});
  assert.equal(submitted.length,duringPlayback,'Focus changes do not submit a final update during playback');
  browserClock+=50;browserTimer();
  assert.equal(submitted.at(-1)[1].finished,false,'Playback ticks remain intermediate updates');
  handlers.click(clickTarget('#rotation-toggle'));
  assert.equal(values.rotation_playing,false,'Clicking the playing button pauses rotation');
  assert.equal(submitted.at(-1)[1].finished,true,'Pause submits the final camera update');
  handlers.click(clickTarget('#rotation-toggle'));
  assert.equal(values.rotation_playing,true);
  handlers.click(clickTarget('#saved-views'));
  assert.equal(values.rotation_playing,false,'Opening saved views pauses playback before capture or recall');
  handlers.click(clickTarget('#rotation-toggle'));
  state.set('draft_camera_angle',70);
  const beforeBeam=submitted.length;
  controls.nimCoordinates.beamView();
  assert.equal(values.rotation_playing,false,'Beam view stops camera animation');
  assert.equal(submitted.length,beforeBeam+1,'Stopping for Beam view does not send another old angle');
  assert.equal(submitted.at(-1)[1].action,'beam-view');
  state.set('camera_angle',0);
  assert.equal(values.draft_camera_angle,0,'Beam view clears dirty angle drafts');
  handlers.focusout({target:{matches:()=>true}});
  assert.equal(submitted.length,beforeBeam+1,'Leaving the angle control cannot restore the old angle');

  const calls=[], resolvers=[];
  const queue=createLatestUpdates((kind,value)=>{
    calls.push([kind,value]);return new Promise(resolve=>resolvers.push(resolve));
  },{now:()=>1000,setTimer:()=>1,clearTimer(){}});
  queue.submit('pose',{values:{angle:1},finished:false});
  for(let i=2;i<=1000;i++) queue.submit('pose',{values:{angle:i},finished:false});
  queue.submit('pose',{values:{stage_x_um:500},finished:false});
  queue.submit('pose',{values:{stage_y_um:-200},finished:true},true);
  queue.submit('beam',[.5,.5,true,true],true);
  assert.equal(calls.length,1,'Controls and pointer share one in-flight request');
  resolvers.shift()();await new Promise(setImmediate);
  assert.deepEqual(calls[1],['pose',{values:{angle:1000,stage_x_um:500,stage_y_um:-200},finished:true}]);
  resolvers.shift()();await new Promise(setImmediate);
  assert.equal(calls[2][0],'beam','Pending pointer update is serviced after the latest pose');
  resolvers.shift()();await new Promise(setImmediate);
  assert.equal(calls.length,3,'No stale frames remain after final positions');

  let sample='first';
  const tagged=[],complete=[];
  const taggedQueue=createLatestUpdates((kind,value,context)=>{
    tagged.push({kind,value,context});return new Promise(resolve=>complete.push(resolve));
  },{context:()=>sample,now:()=>1000,setTimer:()=>1,clearTimer(){}});
  taggedQueue.submit('pose',{values:{angle:1},finished:false});
  taggedQueue.submit('pose',{values:{stage_x_um:400},finished:false});
  sample='second';
  taggedQueue.submit('pose',{values:{angle:37},finished:true},true);
  complete.shift()();await new Promise(setImmediate);
  assert.deepEqual(tagged[1],{kind:'pose',value:{values:{angle:37},finished:true},context:'second'},
    'Pending values must never merge across sample contexts');
  complete.shift()();await new Promise(setImmediate);

  const cameraCalls=[],cameraDone=[];
  const cameraQueue=createLatestUpdates((kind,value)=>{
    cameraCalls.push(value);return new Promise(resolve=>cameraDone.push(resolve));
  },{now:()=>1000,setTimer:()=>1,clearTimer(){}});
  cameraQueue.submit('camera',{angle:10});
  cameraQueue.submit('camera',{angle:20});
  cameraQueue.submit('camera',{action:'beam-view'},true);
  cameraDone.shift()();await new Promise(setImmediate);
  assert.deepEqual(cameraCalls,[{angle:10},{action:'beam-view'}],
    'Beam view replaces queued angles and runs after the in-flight request');
  cameraDone.shift()();await new Promise(setImmediate);
  assert.equal(cameraCalls.length,2,'Beam view runs only once');
};
if(require.main===module)module.exports().then(()=>console.log('Coordinate checks passed.')).catch(e=>{console.error(e);process.exitCode=1;});
