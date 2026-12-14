"""Capture documentation scenes with local measured data.

Run with --help. The private --serve mode is used only by the owned child process.
"""
import argparse
from copy import deepcopy
from datetime import datetime
import hashlib
import json
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time


ROOT=Path(__file__).resolve().parents[1]
PRESETS=Path(__file__).with_name('screenshot-scenes.json')
NAMES=('mainscreen','slice','swaxs','stereo','endstation','sample-settings','export')
FILENAMES={name:f'{number:02}_{name}.png' for number,name in enumerate(NAMES,1)}
TITLES={'volume':'µCT volume','slice':'Slice','iq':'SWAXS 1D','cake':'SWAXS cake',
        'crop':'Crop and resolution','saxs':'SWAXS measurements'}


def load_presets(path):
    value=json.loads(Path(path).read_text())
    if value.get('version')!=1 or set(value.get('scenes',{}))!=set(NAMES):
        raise ValueError('Screenshot presets must contain '+', '.join(NAMES)+' scenes (version 1).')
    if len(value['viewport'])!=2 or min(value['viewport'])<640:raise ValueError('Choose a viewport of at least 640 pixels per side.')
    return value


def scene_layout(kind,width,height):
    """Dockview split tree; sizes are weights, scaled to the actual workspace."""
    leaf=lambda panel,size:dict(type='leaf',size=size,data=dict(id='docs-'+panel,views=[panel],activeView=panel))
    branch=lambda children,size:dict(type='branch',size=size,data=children)
    if kind in ('overview','closeup'):
        top=76 if kind=='closeup' else 62
        main=branch([leaf('volume',top),branch([leaf('iq',50),leaf('cake',50)],100-top)],74)
    elif kind=='slice':
        main=branch([leaf('volume',58),branch([leaf('slice',50),leaf('iq',50)],42)],74)
    elif kind=='scattering':
        main=branch([leaf('cake',64),branch([leaf('iq',50),leaf('volume',50)],36)],74)
    elif kind=='equipment':
        main=leaf('volume',74)
    else:raise ValueError('Unknown screenshot layout: '+kind)
    ids=['volume','iq','cake','crop','saxs']+(['slice'] if kind=='slice' else [])
    if kind=='slice':ids.remove('cake')
    if kind=='equipment':ids=['volume','crop','saxs']
    panels={p:dict(id=p,title=TITLES[p],contentComponent='DockPanel',params=dict(templateName='nim_'+p),
                   minimumWidth=260 if p in ('crop','saxs') else 180,minimumHeight=100) for p in ids}
    crop_height=66 if kind=='closeup' else 64
    return dict(grid=dict(width=width,height=height,orientation='HORIZONTAL',root=branch([
        main,branch([leaf('crop',crop_height),leaf('saxs',100-crop_height)],26)],100)),panels=panels,nimControlsVersion=3)


def input_paths(config,data_dir,volume=None,scattering=None):
    volume=Path(volume) if volume else data_dir/config['data']['volume']
    scattering=Path(scattering) if scattering else data_dir/config['data']['scattering']
    if not volume.is_dir():raise FileNotFoundError(f'Converted CT not found: {volume}. Supply --volume with its OME-Zarr directory.')
    scans=[]
    for number in config['data']['scans']:
        path=scattering/f'scan-{number:04}_eiger_integrated.h5'
        metadata=scattering/'Metadata'/f'scan-{number:04}.h5'
        for item in (path,metadata):
            if not item.is_file():raise FileNotFoundError(f'Measured input not found: {item}. Supply --scattering-dir if needed.')
        scans.append(dict(path=str(path.absolute()),metadata=str(metadata.absolute())))
    return volume.absolute(),scans


def replace_docs(output):
    """Replace known screenshot roles and update documentation references."""
    import re
    references=[ROOT/'README.md',*(ROOT/'docs').rglob('*.md')]
    updates={p:p.read_text() for p in references}
    old_files=set()
    for name in NAMES:
        source=output/FILENAMES[name]
        if not source.is_file():raise FileNotFoundError(source)
        pattern=rf'(?<=screenshots/)(?:\d+_)?{re.escape(name)}\.png'
        for p,text in updates.items():
            old_files.update(re.findall(pattern,text))
            updates[p]=re.sub(pattern,FILENAMES[name],text)
    target=ROOT/'docs/screenshots';target.mkdir(exist_ok=True)
    for name in NAMES:
        temporary=target/f'.{FILENAMES[name]}.tmp';shutil.copyfile(output/FILENAMES[name],temporary)
        temporary.replace(target/FILENAMES[name])
    for path,text in updates.items():
        if path.read_text()!=text:path.write_text(text)
    for name in old_files-set(FILENAMES.values()):
        # Only predecessors of the documented roles.
        old=target/name
        if old.is_file():old.unlink()


def serve(args,config,volume,scans):
    import asyncio
    import numpy as np
    from tomoswaxs.app import Demo
    from tomoswaxs.volume.source import VolumeSource
    from tomoswaxs.projects import Project
    from tomoswaxs.scattering.registration import transverse_positions
    from tomoswaxs.beamline.mesh import default_beamline_model

    source=VolumeSource(volume)
    project=Project.create(Path(tempfile.mkdtemp(prefix='capture-project-',dir=args.output)),config['project_name'])
    app=Demo(project=project,volume=source.preview(min(16,config['voxel_array_mib'])),
             preview_mib=config['voxel_array_mib'],restore_project=False,
             beamline_model=default_beamline_model(args.data_dir))
    project.update_sample(app.active_sample_id,name=config['sample_name'],settings={'rotation_axis':config['rotation_axis']})
    app.sync_project()

    async def prepare():
        app.state.rotation_axis=config['rotation_axis']
        mapping=deepcopy(config['placement'])
        mapping['reference_source']=str(args.data_dir/mapping['reference_source'])
        await app.attach_saxs(scans,dict(placement=mapping))
        if app._saxs_task:await app._saxs_task
        if app.state.saxs_error:raise RuntimeError(app.state.saxs_error)
    asyncio.run(prepare())
    frames={'volume':0,'slice':0}
    app.window.AddObserver('EndEvent',lambda *_:frames.__setitem__('volume',frames['volume']+1))
    app.slice_window.AddObserver('EndEvent',lambda *_:frames.__setitem__('slice',frames['slice']+1))

    async def apply_scene(name):
        import uuid
        spec=config['scenes'][name]
        app.state.sample_context=uuid.uuid4().hex
        app.cancel_render_load();app.cancel_slab_read()
        app._detail_frozen=None;app._detail_key=None;app._slab_key=None
        if app.state.beamline_level!='sample':app.select_beamline_level('sample')
        app.state.update(detail_frozen=False,detail_depth=100.,detail_thickness_um=None,detail_position=0.,
                         contrast_low=config['contrast'][0],contrast_high=config['contrast'][1],opacity=config['opacity'],
                         beam_visible=spec['beam'],crop_handles=False,log_iq=spec.get('log_iq',False))
        for pin in list(app.state.swaxs_pins):
            app.remove_swaxs_curve(pin['id'],app.state.sample_context)
        app.receive_volume_view(dict(crop=source.crop_bounds(),level='auto',limit=config['voxel_array_mib']),app.state.sample_context)
        if app._render_task:await app._render_task
        scan_index=config['data']['scans'].index(spec['scan']);scan=app.saxs_scans[scan_index]
        row=spec['row'];x,_=transverse_positions(scan,app._saxs_config['placement'])
        xs=x.reshape(scan.index.shape)[row]
        column=int(np.argmin(abs(xs-spec['x_um'])))
        for pin_x in spec.get('pinned_x_um',[]):
            pin_column=int(np.argmin(abs(xs-pin_x)))
            app.request_saxs_frame(scan_index,row,pin_column,drive_pose=False)
            await app._saxs_task
            app.pin_swaxs_curve(app.state.sample_context)
            if app.state.swaxs_tools_error:raise RuntimeError(app.state.swaxs_tools_error)
        app.apply_saxs_pose(scan,row,column)
        app.request_saxs_frame(scan_index,row,column,drive_pose=False)
        await app._saxs_task
        app.reset_camera(render=False)
        camera=app.renderer.GetActiveCamera();centre=app.visible_crop_centre()
        direction=np.asarray(spec['camera_direction'],dtype=float);direction/=np.linalg.norm(direction)
        camera.SetPosition(*(centre+direction*camera.GetDistance()/spec['zoom']))
        camera.SetFocalPoint(*centre);camera.SetViewUp(*spec['camera_up']);camera.OrthogonalizeViewUp()
        camera.Roll(spec.get('camera_roll',0.))
        app._slice_zoom=None;app._slice_pan[:]=0
        slab=dict(enabled=True,depth=100,thickness_um=spec.get('thickness_um'),position=spec.get('position',0),freeze='thickness_um' in spec)
        app.receive_auto_detail(slab,app.state.sample_context)
        if 'orbit_after_freeze' in spec:
            app.orbit_camera(*spec['orbit_after_freeze'])
            app._slice_zoom=spec['slice_zoom'];app._slice_pan[:]=spec['slice_pan_mm']
        if spec.get('equipment'):
            if app._beamline_model_path is None:
                raise FileNotFoundError('The endstation screenshot needs 3dmodel/formax-reduced/model.json in --data-dir.')
            app.select_beamline_level(spec['equipment'])
            focus=np.asarray(camera.GetFocalPoint())
            camera.SetPosition(*(focus+(np.asarray(camera.GetPosition())-focus)/spec.get('equipment_zoom',1.)))
        if spec.get('shift_down') or spec.get('shift_right'):
            # Move the framing, leaving the sample and scientific pose unchanged.
            height=app.camera_view_span()
            up=np.asarray(camera.GetViewUp())
            right=np.cross(camera.GetDirectionOfProjection(),up)
            right/=np.linalg.norm(right)
            offset=up*height*spec.get('shift_down',0.)-right*height*app.renderer.GetTiledAspectRatio()*spec.get('shift_right',0.)
            camera.SetPosition(*(np.asarray(camera.GetPosition())+offset))
            camera.SetFocalPoint(*(np.asarray(camera.GetFocalPoint())+offset))
        app.receive_stereo(dict(enabled=spec.get('stereo',False),strength=spec.get('stereo_strength',2.),
                                swap=False,foreground=spec.get('stereo_foreground','reduce')))
        app.reset_clipping_range();app.sync_camera_angle();app.update_scene();app.view.update();app.schedule_slab_slice()
        app._docs_selection=(scan_index,row,column)
        app.state.flush()
        return dict(scene=name,measurement=dict(scan=spec['scan'],row=row,column=column))

    def status():
        errors={k:app.state[k] for k in ('render_error','slice_error','saxs_error','depth_diagram_error') if app.state[k]}
        busy=any(app.state[k] for k in ('volume_loading','render_loading','slice_loading','saxs_loading'))
        busy=busy or app._detail_busy or app._render_pending is not None or app._slice_pending is not None or app._detail_timer is not None or app._slice_timer is not None
        for name in ('_render_task','_slice_task','_saxs_task'):
            task=getattr(app,name,None);busy=busy or (task is not None and not task.done())
        task=app._diagram_data._task;busy=busy or (task is not None and not task.done())
        selection=tuple(app.state[k] for k in ('saxs_scan','saxs_row','saxs_column'))
        busy=busy or selection!=getattr(app,'_docs_selection',selection)
        return dict(ready=not busy,errors=errors,frames=frames,view=app.capture_view(),rendered=app.state.render_display,
                    slice_level=app.state.slice_level,slice_preview=app.state.slice_preview,
                    equipment=app.state.beamline_level,stereo=app.state.stereo_enabled,
                    stereo_foreground=app.state.stereo_foreground)

    app.server.controller.trigger('docs_scene')(apply_scene)
    app.server.controller.trigger('docs_status')(status)
    # Trame parses its own CLI; tool arguments have already been handled.
    sys.argv=[sys.argv[0],'--server']
    app.server.start(host='127.0.0.1',port=args.port,timeout=0,open_browser=False)


def wait_server(process,port,timeout):
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        if process.poll() is not None:raise RuntimeError('Screenshot server exited; see server.log.')
        try:
            with socket.create_connection(('127.0.0.1',port),timeout=.2):return
        except OSError:time.sleep(.2)
    raise TimeoutError('Screenshot server did not start; see server.log.')


def capture(args,config):
    from playwright.sync_api import sync_playwright
    from tomoswaxs.project_info import BUILD
    width,height=config['viewport'];manifest=dict(viewport=[width,height],version=BUILD,scenes={},
        inputs=dict(volume=str(args.volume),scattering=str(args.scattering_dir)),preset_sha256=hashlib.sha256(args.presets.read_bytes()).hexdigest())
    with sync_playwright() as playwright:
        browser=playwright.chromium.launch(headless=True)
        try:
            for name in args.scenes:
                spec=config['scenes'][name]
                context=browser.new_context(viewport=dict(width=width,height=height),device_scale_factor=1,color_scheme=config['theme'])
                page=context.new_page();errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
                prefs=dict(version=1,theme=config['theme'],textScale=config['text_scale'],plotScale=config['plot_scale'],
                           voxelArrayMib=config['voxel_array_mib'],showBeam=spec['beam'],stereoEnabled=spec.get('stereo',False),
                           stereoStrength=spec.get('stereo_strength',2.),stereoForeground=spec.get('stereo_foreground','reduce'),showAxes=False,
                           logIq=False,rememberLayout=True,layout=scene_layout(spec['layout'],width,height))
                context.add_init_script('localStorage.setItem("nim-uct-saxs.preferences.v1",'+json.dumps(json.dumps(prefs))+');')
                page.set_default_timeout(args.timeout*1000)
                try:
                    page.goto(f'http://127.0.0.1:{args.port}/')
                    page.wait_for_function('window.trame?.state?.get("workspace_ready")')
                    selection=page.evaluate('name=>window.trame.trigger("docs_scene",[name])',name)
                    page.wait_for_function('''async () => {
                      const status=await window.trame.trigger('docs_status');
                      if(Object.keys(status.errors).length)throw new Error(JSON.stringify(status.errors));
                      return status.ready && status.frames.volume>0 && (!window.trame.state.get('slice_visible') || !status.slice_preview);
                    }''',polling=250,timeout=args.timeout*1000)
                    overflow=page.locator('.volume-controls-panel').evaluate_all('''panels => panels.filter(e=>e.checkVisibility()).map(e=>({
                      panel:e.closest('[role="tabpanel"]')?.getAttribute('aria-label') || e.className,
                      height:e.clientHeight,content:e.scrollHeight,width:e.clientWidth,contentWidth:e.scrollWidth
                    })).filter(e=>e.content>e.height+1 || e.contentWidth>e.width+1)''')
                    if overflow:raise RuntimeError('Panel content does not fit the capture viewport: '+json.dumps(overflow))
                    if spec.get('dialog')=='sample-settings':
                        page.get_by_role('button',name='Sample',exact=True).click()
                        page.get_by_role('menuitem',name='Sample settings',exact=True).click()
                        page.get_by_role('dialog',name='Sample settings',exact=True).wait_for()
                    elif spec.get('dialog')=='export':
                        page.get_by_title('Export image…',exact=True).first.click()
                        page.locator('.image-export-dialog').wait_for()
                        page.wait_for_function('''() => {
                          const error=document.querySelector('.export-error');
                          if(error && !error.hidden)throw new Error(error.textContent);
                          const preview=document.querySelector('.export-preview');
                          return preview?.getAttribute('aria-busy')==='false' && preview.querySelector('img')?.naturalWidth>0;
                        }''')
                    page.evaluate('document.activeElement?.blur()');page.mouse.move(0,0)
                    page.evaluate('document.fonts.ready')
                    # Check actual pixels as well as server work queues: the
                    # final remote frame must have reached the browser.
                    previous=None;stable=0;deadline=time.monotonic()+args.timeout
                    while time.monotonic()<deadline:
                        status=page.evaluate('window.trame.trigger("docs_status")')
                        if status['errors']:raise RuntimeError(str(status['errors']))
                        browser_ready=page.evaluate('''() => !window.trame.state.get('render_loading') && !window.trame.state.get('slice_loading') &&
                            (!window.trame.state.get('slice_visible') || !window.trame.state.get('slice_preview')) &&
                            Array.from(document.images).filter(e=>e.checkVisibility()).every(e=>e.complete && e.naturalWidth>0) &&
                            !Array.from(document.querySelectorAll('.volume-status span')).some(e=>e.checkVisibility() && e.textContent.trim())''')
                        if not status['ready'] or not browser_ready:
                            stable=0;previous=None;page.wait_for_timeout(250);continue
                        current=page.screenshot(animations='disabled',caret='hide')
                        stable=stable+1 if current==previous else 0
                        if stable>=4:break
                        previous=current;page.wait_for_timeout(250)
                    else:raise TimeoutError('The screenshot did not become visually stable.')
                    if errors:raise RuntimeError('Browser errors: '+'; '.join(errors))
                    status=page.evaluate('window.trame.trigger("docs_status")')
                    if not status['ready']:raise RuntimeError('Loading resumed during capture; rerun the scene.')
                    target=args.output/FILENAMES[name];target.write_bytes(current)
                    target.with_stem(target.stem+'-failure').unlink(missing_ok=True)
                    metrics=page.evaluate('''() => ({font_px:parseFloat(getComputedStyle(document.documentElement).fontSize),
                      panels:Array.from(document.querySelectorAll('.volume-controls-panel')).filter(e=>e.checkVisibility()).map(e=>({
                        height:e.clientHeight,content:e.scrollHeight,width:e.clientWidth,contentWidth:e.scrollWidth})),
                      toolbar_height:document.querySelector('.controls').clientHeight})''')
                    manifest['scenes'][name]=dict(selection=selection,status=status,sha256=hashlib.sha256(current).hexdigest())
                    manifest['scenes'][name]['layout']=metrics
                    print(f'{target} ({status["rendered"]})',flush=True)
                except Exception:
                    page.screenshot(path=str((args.output/FILENAMES[name]).with_stem(Path(FILENAMES[name]).stem+'-failure')))
                    raise
                finally:context.close()
        finally:browser.close()
    (args.output/'capture.json').write_text(json.dumps(manifest,indent=2)+'\n')


def main(argv=None):
    parser=argparse.ArgumentParser(description='Generate repeatable documentation screenshots from local Bamboo data.')
    parser.add_argument('--data-dir',type=Path,default=ROOT.parent/'data',help='Directory containing Bamboo/.')
    parser.add_argument('--volume',type=Path,help='Override the converted OME-Zarr CT directory.')
    parser.add_argument('--scattering-dir',type=Path,help='Override the integrated SWAXS directory (with Metadata/).')
    parser.add_argument('--presets',type=Path,default=PRESETS)
    parser.add_argument('--output',type=Path,help='Candidate directory; defaults to data/inspection/docs-screenshots/TIMESTAMP.')
    parser.add_argument('--scene',dest='scenes',action='append',choices=NAMES,help='Capture only this scene (repeatable).')
    parser.add_argument('--port',type=int,default=8081)
    parser.add_argument('--timeout',type=int,default=180,help='Seconds allowed for startup/loading/settling.')
    parser.add_argument('--replace-docs',action='store_true',help='Replace the documentation images and update their links after successful capture.')
    parser.add_argument('--serve',action='store_true',help=argparse.SUPPRESS)
    args=parser.parse_args(argv);args.scenes=args.scenes or list(NAMES)
    if not 1<=args.port<=65535:parser.error('Choose a TCP port from 1 to 65535.')
    if args.port==8080:parser.error('Port 8080 is reserved for the interactive application.')
    if args.replace_docs and set(args.scenes)!=set(NAMES):parser.error('--replace-docs requires all scenes.')
    config=load_presets(args.presets)
    args.output=args.output or args.data_dir/'inspection/docs-screenshots'/datetime.now().astimezone().strftime('%Y%m%d-%H%M%S')
    args.output=args.output.absolute();args.output.mkdir(parents=True,exist_ok=True)
    volume,scans=input_paths(config,args.data_dir,args.volume,args.scattering_dir)
    if args.serve:return serve(args,config,volume,scans)
    args.volume=volume;args.scattering_dir=Path(scans[0]['path']).parent
    # Freeze the exact presets shared by the child server and browser driver.
    captured=args.output/'presets.json';captured.write_text(json.dumps(config,indent=2)+'\n');args.presets=captured
    with socket.socket() as check:
        check.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
        try:check.bind(('127.0.0.1',args.port))
        except OSError:parser.error(f'Port {args.port} is already in use; the tool requires its own server.')
    command=[sys.executable,str(Path(__file__).resolve()),'--serve','--port',str(args.port),'--output',str(args.output),
             '--data-dir',str(args.data_dir.absolute()),'--presets',str(args.presets.absolute()),'--volume',str(volume),
             '--scattering-dir',str(Path(scans[0]['path']).parent)]
    with (args.output/'server.log').open('w') as log:
        process=subprocess.Popen(command,cwd=ROOT,stdin=subprocess.DEVNULL,stdout=log,stderr=log)
        try:
            wait_server(process,args.port,args.timeout);capture(args,config)
            if args.replace_docs:replace_docs(args.output);print('Updated documentation screenshots and links.')
        finally:
            process.terminate()
            try:process.wait(timeout=15)
            except subprocess.TimeoutExpired:process.kill();process.wait()


if __name__=='__main__':main()
