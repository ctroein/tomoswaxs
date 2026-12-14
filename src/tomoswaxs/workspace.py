"""Dockable volume and SWAXS panels, independent of application controls."""
from trame.ui.html import DivLayout
from .scattering.ui import build_saxs_panel
from trame.widgets import dockview, html, plotly, quasar, vtk as vtk_widgets


class DockWorkspace:
    def __init__(self, app):
        self.app = app

    def build_panels(self):
        app = self.app
        # Dockview passes its native APIs as attrs to this Trame template.
        with DivLayout(app.server, 'nim_tab'):
            with html.Div(classes='nim-tab',raw_attrs=[
                    '@vue:mounted="window.nimWorkspace.mountTab($event.el, $attrs.params)"',
                    '@vue:unmounted="window.nimWorkspace.unmountTab($event.el)"']):
                html.Span('{{ $attrs.params.api.title }}',classes='nim-tab-title')
                with html.Label(v_if=("$attrs.params.api.id === 'iq'",),classes='nim-tab-control',
                                raw_attrs=['@pointerdown.stop','@mousedown.stop','@click.stop','@keydown.stop']):
                    html.Input(type='checkbox',v_model=('log_iq',),disabled=('!has_sample',),raw_attrs=['aria-label="Log intensity"'])
                    html.Span('Log I')
                self.curve_controls()
                html.Span("{{ slice_level >= 0 ? 'L' + slice_level + (slice_preview ? ' preview' : '') : (slice_loading ? 'Loading…' : '') }}",
                          v_if=("$attrs.params.api.id === 'slice'",),classes='nim-tab-control',title=("slice_loading ? 'Loading L' + slice_target_level : 'Centre-plane source resolution'",))
                self.volume_help()
                with html.Button(v_if=("['volume','slice','iq','cake','qmap','tomography'].includes($attrs.params.api.id)",),classes='nim-tab-action',
                        click='window.nimImageExport.open($attrs.params.api.id, $event)',title='Export image…',
                        disabled=('volume_loading',),raw_attrs=[':aria-label="\'Export image: \' + $attrs.params.api.title"','@pointerdown.stop','@mousedown.stop','@click.stop']):
                    quasar.QIcon(name='file_download',size='1rem',raw_attrs=['aria-hidden="true"'])
                with html.Button(classes=("'nim-tab-action' + (workspace_detached.includes($attrs.params.api.id) ? ' is-detached' : '')",),
                        click='window.nimWorkspace.popout($attrs.params)',
                        title=("workspace_detached.includes($attrs.params.api.id) ? 'Return to main window' : 'Open in separate window'",),
                        raw_attrs=[':aria-label="(workspace_detached.includes($attrs.params.api.id) ? \'Return to main window: \' : \'Open in separate window: \') + $attrs.params.api.title"',
                                   '@pointerdown.stop','@mousedown.stop','@click.stop'],
                        disabled=('workspace_busy.includes($attrs.params.api.id)',)):
                    quasar.QIcon(name='open_in_new',size='1rem',classes='app-icon',raw_attrs=['aria-hidden="true"'])
                html.Button('×',classes='nim-tab-action nim-tab-close',
                    click='window.nimWorkspace.close($attrs.params.api.id)',title='Close tab',
                    raw_attrs=[':aria-label="\'Close tab: \' + $attrs.params.api.title"','@pointerdown.stop','@mousedown.stop','@click.stop'])
        with DivLayout(app.server, 'nim_volume') as layout:
            layout.root.style = 'width:100%;height:100%;position:relative;'
            with html.Div(id='volume-interaction',v_show=('has_sample || beamline_visible',),style=("'width:100%;height:100%;position:relative;pointer-events:' + (volume_loading ? 'none' : 'auto')",)):
                app.view = vtk_widgets.VtkRemoteView(app.window,ref='volumeView',interactive_ratio=1,interactive_quality=75,still_quality=95,
                    interactor_events=('camera_events',['EndAnimation']),EndAnimation=app.camera_rendered,
                    style='width:100%;height:100%')
                html.Span('ForMAX',v_if=('beamline_visible',),classes='beamline-caption')
                with html.Div(classes='volume-status',role='status'):
                    html.Span('Loading volume region…',v_show=('render_loading',))
                    html.Span('{{ detail_notice }}',v_if=('detail_notice',))
        with DivLayout(app.server, 'nim_iq') as layout:
            layout.root.classes = 'dock-panel swaxs-tool-panel'
            app.curve = self.plot('curve')
            with html.Div(classes='volume-status',role='alert'):
                html.Span('{{ swaxs_tools_error }}',v_if=('swaxs_tools_error',))
        with DivLayout(app.server, 'nim_cake') as layout:
            layout.root.classes = 'dock-panel'
            app.cake = self.plot('cake')
        with DivLayout(app.server,'nim_qmap') as layout:
            layout.root.classes='dock-panel swaxs-tool-panel'
            with html.Div(classes='swaxs-tool-row swaxs-band-controls'):
                with html.Select(v_model=('swaxs_map_display',),change='window.nimSwaxsTools.display($event.target.value)',
                        title='CT integrates raw intensities along each measurement’s beam path using a coarse full-volume overview.',raw_attrs=['aria-label="Map display"']):
                    html.Option('SWAXS',value='swaxs')
                    html.Option('CT',value='ct',disabled=('!has_volume',))
                    html.Option('Both',value='both',disabled=('!has_volume',))
                html.Label('X',raw_attrs=['for="swaxs-map-coordinate"'])
                with html.Select(id='swaxs-map-coordinate',v_model=('swaxs_map_coordinate',),
                        change='window.nimSwaxsTools.coordinates($event.target.value)',
                        title=("swaxs_map_coordinate === 'sample' ? 'Beam offset from the specimen centre along laboratory X' : 'Nominal swaxs_x motor setting'",),
                        raw_attrs=['aria-label="Map X coordinates"']):
                    html.Option('relative to sample',value='sample')
                    html.Option('swaxs_x',value='motor')
                with html.Button(classes='control-icon-button',click='window.nimSwaxsTools.zoom()',
                        disabled=('!has_volume || !saxs_available',),title='Zoom X to shared CT/SWAXS coverage',
                        raw_attrs=['aria-label="Zoom X to shared coverage"',':aria-pressed="swaxs_map_zoom"']):
                    quasar.QIcon(name=("swaxs_map_zoom ? 'zoom_out' : 'zoom_in'",),size='1.15rem',classes='app-icon',raw_attrs=['aria-hidden="true"'])
                with html.Div(classes='swaxs-q-fields'):
                    html.Label('q band',raw_attrs=['for="swaxs-q-low"'])
                    for key in ('low','high'):
                        if key=='high':html.Span('to')
                        with html.Span(classes='axis-number saxs-list-number'):
                            html.Input(id=f'swaxs-q-{key}',type='text',inputmode='decimal',role='spinbutton',v_model=(f'swaxs_q_{key}_input',),
                                input=f"window.nimSwaxsTools.edit('{key}')",change=f"window.nimSwaxsTools.band('{key}')",disabled=("!saxs_available || swaxs_map_display === 'ct'",),
                                keydown_up=f"window.nimSwaxsTools.step('{key}',1)",keydown_down=f"window.nimSwaxsTools.step('{key}',-1)",
                                __events=[('keydown_up','keydown.up.prevent'),('keydown_down','keydown.down.prevent')],
                                raw_attrs=['role="spinbutton"',f'aria-label="q band {key}"',':aria-valuemin="swaxs_q_min"',':aria-valuemax="swaxs_q_max"',f':aria-valuenow="swaxs_q_{key}_input"'])
                            with html.Span(classes='saxs-spin-arrows'):
                                for direction,icon,action in [(1,'arrow_drop_up','Increase'),(-1,'arrow_drop_down','Decrease')]:
                                    with html.Button(type='button',tabindex=-1,classes='saxs-spin-arrow',disabled=("!saxs_available || swaxs_map_display === 'ct'",),
                                            click=f"window.nimSwaxsTools.step('{key}',{direction})",raw_attrs=[f'aria-label="{action} q band {key}"','@mousedown.prevent']):
                                        quasar.QIcon(name=icon,size='14px',raw_attrs=['aria-hidden="true"'])
                    html.Span('{{ swaxs_q_unit }}')
            html.P('{{ swaxs_map_error }}',v_if=('swaxs_map_error',),classes='picker-error',role='alert')
            current='window.nimSwaxsTools.mapCurrent(swaxs_map_loading, swaxs_map_generation, swaxs_map_rendered, swaxs_map_scan, saxs_scan, saxs_draft_scan)'
            app.band_map=self.plot('band',click='window.nimSwaxsTools.mapClick($event)')
            app.band_map.style=(f"{{width:'100%',height:'100%',visibility: !saxs_available || ({current}) ? 'visible' : 'hidden'}}",)
            with html.Div(classes='volume-status',role='status'):
                html.Span('Loading map…',v_show=(f'saxs_available && !({current}) && !swaxs_map_error && !saxs_error',))
            app.ensure_swaxs_map()
            app.band_map.update(app.band_figure)
        with DivLayout(app.server,'nim_tomography') as layout:
            layout.root.classes='dock-panel swaxs-tool-panel'
            with html.Div(classes='swaxs-tool-row swaxs-band-controls'):
                html.Label('q band',raw_attrs=['for="tomo-q-low"'])
                for key in ('low','high'):
                    if key=='high':html.Span('to')
                    with html.Span(classes='axis-number saxs-list-number'):
                        html.Input(id=f'tomo-q-{key}',type='text',inputmode='decimal',role='spinbutton',v_model=(f'tomo_{key}_input',),
                            change='window.nimTomography.band()',disabled=('!saxs_available',),
                            keydown_up=f"window.nimTomography.step('{key}',1)",keydown_down=f"window.nimTomography.step('{key}',-1)",
                            __events=[('keydown_up','keydown.up.prevent'),('keydown_down','keydown.down.prevent')],
                            raw_attrs=['role="spinbutton"',f'aria-label="Tomography q {key}"',':aria-valuemin="tomo_q_min"',':aria-valuemax="tomo_q_max"',f':aria-valuenow="tomo_{key}_input"'])
                        with html.Span(classes='saxs-spin-arrows'):
                            for direction,icon,action in [(1,'arrow_drop_up','Increase'),(-1,'arrow_drop_down','Decrease')]:
                                with html.Button(type='button',tabindex=-1,classes='saxs-spin-arrow',disabled=('!saxs_available',),
                                        click=f"window.nimTomography.step('{key}',{direction})",raw_attrs=[f'aria-label="{action} tomography q {key}"','@mousedown.prevent']):
                                    quasar.QIcon(name=icon,size='14px',raw_attrs=['aria-hidden="true"'])
                html.Span('{{ tomo_unit }}')
                with html.Select(v_model=('tomo_display',),change='window.nimTomography.display($event.target.value)',raw_attrs=['aria-label="Tomography display"']):
                    html.Option('SWAXS',value='swaxs');html.Option('CT',value='ct');html.Option('Overlay',value='overlay')
                with html.Label(classes='beam-visibility',title='Beam path for the selected SWAXS measurement; the arrow points downstream.'):
                    html.Input(type='checkbox',checked=('tomo_show_beam',),change='window.nimTomography.beam($event.target.checked)',disabled=('!saxs_available',))
                    html.Span('Show beam')
            app.tomo_plot=self.plot('tomo')
            with html.Div(classes='volume-status',role='status'):
                html.Span('Reconstructing…',v_show=('tomo_loading',))
                html.Span('{{ tomo_error }}',v_if=('tomo_error',),classes='picker-error',role='alert')
            app.ensure_tomography();app.tomo_plot.update(app.tomo_figure)
        app.init_slab_slice()
        with DivLayout(app.server,'nim_slice') as layout:
            layout.root.style='width:100%;height:100%;position:relative;'
            layout.root.classes='slab-slice-view'
            app.slice_view=vtk_widgets.VtkRemoteView(app.slice_window,ref='sliceView',interactive_ratio=1,still_quality=95,
                style='width:100%;height:100%')
            html.P('{{ slice_error }}',v_if=('slice_error',),role='alert',classes='picker-error')
        self.build_volume_controls()
        build_saxs_panel(app)

    def curve_controls(self):
        with html.Div(v_if=("$attrs.params.api.id === 'iq'",),classes='nim-tab-control swaxs-curve-controls',
                raw_attrs=['@pointerdown.stop','@mousedown.stop','@click.stop','@keydown.stop']):
            with html.Button(id='pin-swaxs-curve',classes='nim-tab-action',title='Pin current curve',
                    click="trigger('nim_swaxs_pin', [sample_context])",disabled=('!saxs_available || saxs_loading',),
                    raw_attrs=['aria-label="Pin current curve"']):
                quasar.QIcon(name='push_pin',size='1rem',raw_attrs=['aria-hidden="true"'])
            html.Button('Curves ▾',classes='nim-tab-action curve-menu-trigger',title='Curve visibility and pinned measurements',
                click='window.nimWorkspace.viewHelp($event)',raw_attrs=['aria-label="Curves"','aria-haspopup="dialog"'])
            with html.Div(classes='view-help curve-popup',raw_attrs=['popover="auto"','role="dialog"','aria-label="Curves"']):
                with html.Label(classes='curve-legend-control'):
                    html.Input(type='checkbox',v_model=('swaxs_show_legend',))
                    html.Span('Show legend')
                with html.Table(classes='curve-table',title='Coordinates identify the acquired motor settings.'):
                    with html.Thead():
                        with html.Tr():
                            for label in ('Curve','Y (µm)','swaxs_x (µm)','Rotation (°)',''):html.Th(label)
                    with html.Tbody():
                        with html.Tr(title=('swaxs_current.details',)):
                            with html.Td():
                                with html.Label():
                                    html.Input(type='checkbox',v_model=('swaxs_show_current',),raw_attrs=['aria-label="Show current curve"'])
                                    html.Span('Current')
                            for key in ('y','x','angle'):html.Td('{{ swaxs_current.'+key+' }}')
                            html.Td()
                        with html.Tr(v_for='pin in swaxs_pins',key=('pin.id',),title=('pin.details',)):
                            with html.Td():
                                with html.Label():
                                    html.Input(type='checkbox',checked=('pin.visible',),change="trigger('nim_swaxs_visible', [pin.id, $event.target.checked, sample_context])",
                                        raw_attrs=[':aria-label="\'Show \' + pin.label"'])
                                    html.Span('●',style=("{color: pin.colour}",),raw_attrs=['aria-hidden="true"'])
                                    html.Span('Pinned')
                            for key in ('y','x','angle'):html.Td('{{ pin.'+key+' }}')
                            with html.Td():
                                html.Button('×',classes='nim-tab-action nim-tab-close',click="trigger('nim_swaxs_remove', [pin.id, sample_context])",title='Remove curve',
                                    raw_attrs=[':aria-label="\'Remove \' + pin.label"'])

    def volume_help(self):
        with html.Div(v_if=("$attrs.params.api.id === 'volume'",),classes='view-help-anchor',
                      raw_attrs=['@pointerdown.stop','@mousedown.stop','@click.stop','@keydown.stop']):
            with html.Button(classes='nim-tab-action',title='Help on view controls',click='window.nimWorkspace.viewHelp($event)',
                             raw_attrs=['aria-label="View controls"','aria-haspopup="dialog"']):
                quasar.QIcon(name='help_outline',size='1rem',raw_attrs=['aria-hidden="true"'])
            with html.Div(classes='view-help',raw_attrs=['popover="auto"','role="dialog"','aria-label="View controls"']):
                html.Strong('View controls')
                html.P('In the µCT volume viewer, click and drag with the left mouse button to view the sample from other directions. Scroll the mouse wheel to zoom in or out.')
                html.P('Hold Shift while dragging with the left button to pan. Hold both Shift and Ctrl to zoom. You can also pan with the middle button and zoom with the right button.')
                html.P('In sample view, hold Ctrl while dragging to roll the view.',v_if=('!beamline_visible',))
                html.P('With beamline equipment shown, orbiting keeps laboratory Y upright.',v_if=('beamline_visible',))
                html.P('Hold Alt+Shift and drag with the left button to move the beam.')
                html.P('The sample rotates about Y; the beam travels along Z, from light to dark.')


    def build_volume_controls(self):
        app=self.app
        with DivLayout(app.server,'nim_crop') as layout:
            layout.root.classes='volume-controls-panel'
            with html.Div(classes='detail-controls'):
                html.Button("{{ detail_frozen ? 'Unfreeze region' : 'Freeze region' }}",
                            id='freeze-region',click='window.nimCrop.freeze()',
                            disabled=('!has_volume || volume_loading',),
                            raw_attrs=[':aria-pressed="detail_frozen"'])
            with html.Div(classes='detail-depth-row'):
                html.Label('Slice thickness',raw_attrs=['for="detail-depth"'])
                html.Input(id='detail-depth',type='range',min=0,max=100,step='any',v_model_number=('detail_depth_draft',),
                           input='window.nimCrop.detail(false,null,$event.target.value)',change='window.nimCrop.detail(true,null,$event.target.value)',
                           disabled=('detail_frozen || !has_volume || volume_loading',),
                           title='Physical slice thickness. The right endpoint selects Full.')
                with html.Span(classes='coordinate-number slice-thickness-number'):
                    html.Input(id='detail-thickness',type='number',v_model=('detail_thickness_draft',),min=('detail_min_um',),step='any',placeholder='Full',
                               change='window.nimCrop.thickness($event.target.value)',
                               keydown_enter='window.nimCrop.thickness($event.target.value)',
                               __events=[('keydown_enter','keydown.enter.prevent')],
                               disabled=('detail_frozen || !has_volume || volume_loading',),raw_attrs=['aria-label="Slice thickness (µm)"'])
                    html.Span('µm',classes='coordinate-unit',raw_attrs=['aria-hidden="true"'])
            with html.Div(classes='detail-position-heading'):
                html.Label('Slice position',raw_attrs=['for="detail-position"'])
                html.Span("{{ Number(detail_position_draft).toFixed(1).replace(/\\.0$/, '') + '%' }}",classes='detail-position-value')
                unavailable='detail_frozen || !has_volume || volume_loading || (detail_depth >= 100 && !slice_visible)'
                with html.Button(classes='control-icon-button',click='window.nimCrop.resetPosition()',disabled=(unavailable,),title='Set slice position to middle',raw_attrs=['aria-label="Set slice position to middle"']):
                    quasar.QIcon(name='vertical_align_center',size='1.15rem',classes='app-icon slice-middle-icon',raw_attrs=['aria-hidden="true"'])
                with html.Button(classes='control-icon-button',id='centre-plane-toggle',click="window.nimWorkspace.toggle('slice')",disabled=('!has_volume || volume_loading',),
                        title=("workspace_tabs.includes('slice') ? 'Close Slice' : 'Open Slice'",),
                        raw_attrs=[':aria-label="workspace_tabs.includes(\'slice\') ? \'Close Slice\' : \'Open Slice\'"',
                                   ':aria-pressed="workspace_tabs.includes(\'slice\')"']):
                    quasar.QIcon(name=("workspace_tabs.includes('slice') ? 'visibility' : 'visibility_off'",),size='1.15rem',classes='app-icon',raw_attrs=['aria-hidden="true"'])
            html.Input(id='detail-position',classes='detail-position-slider',type='range',min=-100,max=100,step=.1,v_model_number=('detail_position_draft',),
                input='window.nimCrop.position($event.target.value)',change='window.nimCrop.position($event.target.value,true)',
                disabled=(unavailable,),
                title='Near (−100%) to far (+100%) crop depth; 0% is halfway.',raw_attrs=['aria-label="Slice position"'])
            html.Div(v_html=('depth_diagram_svg',),classes='depth-diagram',v_if=('has_volume',),
                     raw_attrs=[':class="{\'slice-plane-open\': workspace_tabs.includes(\'slice\')}"'],
                     style=("'font-size:' + window.nimPreferences.plotFonts(ui_text_scale, ui_plot_scale).body + 'px'",))
            html.P('{{ depth_diagram_error }}',v_if=('depth_diagram_error',),classes='picker-error',role='alert')
            with html.Div(classes='crop-units-row'):
                html.Label('Units',raw_attrs=['for="crop-units"'])
                with html.Select(id='crop-units',v_model=('crop_units',),title='Axes follow the sample’s laboratory orientation at zero rotation. Voxel end bounds are exclusive.'):
                    html.Option('Voxels',value='voxel');html.Option('µm',value='um')
                with html.Div(classes='crop-actions'):
                    with html.Label():
                        html.Input(type='checkbox',v_model=('crop_handles',),disabled=('volume_loading || !has_volume',))
                        html.Span(' 3D handles')
            draft='({x:crop_draft_x,y:crop_draft_y,z:crop_draft_z})[row.axis]'
            maximum='({x:crop_max_x,y:crop_max_y,z:crop_max_z})[row.axis]'
            with html.Div(classes='crop-axis-row',v_for='row in crop_axis_controls',key=('row.label',)):
                html.Label('{{ row.label }}',raw_attrs=[':for="\'crop-\' + row.label.toLowerCase() + \'-min\'"'])
                for side in ('min','max'):
                    if side=='max':
                        quasar.QRange(model_value=(f'window.nimCrop.alignedRange(row,{draft})',),min=('0',),max=(maximum,),step=('1',),
                            dark=("ui_theme === 'dark'",),dense=True,track_size='4px',thumb_size='14px',
                            thumb_path='M 10,0 A 10,10 0 1 1 10,20 A 10,10 0 1 1 10,0 Z',
                            update_model_value='window.nimCrop.alignedChange(row,$event)',
                            change='window.nimCrop.alignedChange(row,$event,true)',
                            disable=('volume_loading || !has_volume',),classes='crop-range',
                            raw_attrs=[':aria-label="\'Crop \' + row.label + \' range\'"'])
                    with html.Span(classes='axis-number'):
                        physical=f'window.nimCrop.alignedDisplay(row,window.nimCrop.alignedRange(row,{draft}).{side},crop_units,crop_origin_um,crop_spacing_um)'
                        commit=f"window.nimCrop.alignedCommit(row,'{side}',$event)"
                        html.Input(type='number',id=(f"'crop-' + row.label.toLowerCase() + '-{side}'",),
                            min=('window.nimCrop.alignedDisplay(row,0,crop_units,crop_origin_um,crop_spacing_um)',),
                            max=(f'window.nimCrop.alignedDisplay(row,{maximum},crop_units,crop_origin_um,crop_spacing_um)',),
                            step=("crop_units === 'um' ? crop_spacing_um['xyz'.indexOf(row.axis)] : 1",),value=(physical,),
                            raw_attrs=[f":aria-label=\"'Crop ' + row.label + ' {'start' if side=='min' else 'end'} ' + (crop_units === 'um' ? '(µm)' : 'index')\""],
                            input=f"window.nimCrop.alignedInput(row,'{side}',$event)",
                            change=commit,keydown_enter=commit,__events=[('keydown_enter','keydown.enter.prevent')],disabled=('volume_loading || !has_volume',))
            html.P('{{ crop_notice }}',v_if=('crop_notice',),role='status',classes='settings-help')
            with html.Div(classes='crop-summary-row'):
                html.Span('{{ render_target }}',classes='settings-help')
                with html.Div(classes='crop-actions'):
                    with html.Button(classes='control-icon-button',click='window.nimCrop.reset()',disabled=('volume_loading || !has_volume',),title='Reset crop',raw_attrs=['aria-label="Reset crop"']):
                        quasar.QIcon(name='refresh',size='1.15rem',classes='app-icon',raw_attrs=['aria-hidden="true"'])
                    with html.Button(classes='control-icon-button',click='window.nimCrop.copy()',disabled=('!has_volume',),title='Copy source-array slices (ZYX)',
                                     raw_attrs=['aria-label="Copy coordinates"']):
                        quasar.QIcon(name='content_copy',size='1.15rem',classes='app-icon',raw_attrs=['aria-hidden="true"'])

            with html.Div(classes='resolution-choice'):
                html.Label('OME-Zarr level',raw_attrs=['for="render-level"'])
                with html.Select(id='render-level',value=('render_level',),change='window.nimCrop.level($event.target.value)',disabled=('volume_loading || !has_volume',),
                                 title='Level 0 is full resolution. Automatic adapts resolution to the current view.'):
                    html.Option("{{ item.label }}",v_for='item in render_options',key=('item.value',),value=('item.value',),disabled=('item.disabled',))
            with html.Div(classes='resolution-limit'):
                html.Label('Voxel array limit (MiB)',raw_attrs=['for="render-limit"'])
                html.Input(id='render-limit',type='number',v_model_number=('volume_preview_mib',),min=1,step=1,
                    input='window.nimCrop.limit($event.target.value)',change='window.nimCrop.submit(true)',disabled=('volume_loading || !has_volume',),title='Maximum voxel array size loaded into RAM for rendering.')
            html.P("{{ 'Rendered ' + render_display }}",role='status',classes='loaded-array-summary')
            self.render_status()

    def render_status(self):
        html.P('{{ render_error }}',v_if=('render_error',),role='alert',classes='picker-error')

    def build(self):
        self.dock = dockview.DockView(ref='nimDock',theme=("ui_theme === 'dark' ? 'Dark' : 'Light'",),
            v_show=('has_sample || beamline_visible',),
            components=('{defaultTabComponent: \'nim_tab\'}',),popout_url='/nim-assets/popout.html',
            classes='dock-workspace',raw_attrs=[':aria-busy="!workspace_ready"'],default_renderer='always',floating_group_bounds='boundedWithinViewport',
            ready='window.nimWorkspace.ready(() => trame.refs.nimDock)',
            layout_changed='window.nimWorkspace.changed($event)',
            remove_panel='window.nimWorkspace.removed($event)',
            panel_visibility='window.nimWorkspace.visibility($event)')

    def plot(self, name,**events):
        if name=='band':events.update(display_mode_bar=False,scroll_zoom=False)
        after_plot=('window.nimSwaxsTools.fitCurveLegend(trame.refs.curvePlot?.$el)' if name=='curve' else f'window.nimPreferences.fitPlotDecorations(trame.refs.{name}Plot?.$el)')
        if name=='band':after_plot='window.nimSwaxsTools.mapRendered(trame.refs.bandPlot?.$el)'
        if name=='tomo':after_plot='window.nimTomography?.ray()'
        figure = plotly.Figure(ref=f'{name}Plot',after_plot=after_plot,classes='plot',v_show=('has_sample',),style='width:100%;height:100%',display_logo=False,mode_bar_buttons_to_remove=("['toImage']",),responsive=True,**events)
        figure.layout = (f"window.nimPreferences.plotLayout({figure.key}.layout, ui_theme, ui_text_scale, ui_plot_scale)",)
        figure.data = (f"window.nimPreferences.plotData({figure.key}.data, ui_theme, ui_text_scale, ui_plot_scale)",)
        if name=='curve':
            figure.layout=(f"window.nimSwaxsTools.curveLayout(window.nimPreferences.plotLayout({figure.key}.layout, ui_theme, ui_text_scale, ui_plot_scale), trame.refs.curvePlot?.$el, {figure.key}.data)",)
        return figure
