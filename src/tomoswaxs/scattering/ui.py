"""Controls for selecting supplied scattering measurements."""
from trame.ui.html import DivLayout
from trame.widgets import html, quasar


def source_title(key=None,expression=None):
    entry=expression or f"saxs_registration_tags['{key}']"
    return (entry+"?.tooltip || ''",)


def build_saxs_panel(app):
    with DivLayout(app.server,'nim_saxs') as layout:
        layout.root.classes='volume-controls-panel saxs-controls'
        html.P('No SWAXS data loaded',v_if=('!saxs_available',),classes='settings-help')
        with html.Fieldset(disabled=('!saxs_available',),classes='saxs-fields'):
            with html.Div(classes='saxs-control-row'):
                html.Label('Scan / Y',raw_attrs=['for="saxs-scan"'])
                with html.Select(id='saxs-scan',v_model=('saxs_draft_scan',),change='window.nimSaxs.scan()'):
                    html.Option('{{ item.label }}',v_for='item in saxs_sources',key=('item.value',),value=('item.value',))
            for kind,label,index in [('x','swaxs_x','column'),('angle','Rotation','row')]:
                with html.Div(classes='saxs-control-row'):
                    if kind=='x':
                        html.Label('X',raw_attrs=['for="saxs-x"'])
                        with html.Select(id='saxs-x-coordinate',v_model=('saxs_x_coordinate',),
                                change='window.nimSaxs.coordinates($event.target.value)',
                                title=("saxs_x_coordinate === 'sample' ? 'Beam offset from the specimen centre along laboratory X' : 'Nominal swaxs_x motor setting'",),raw_attrs=['aria-label="Measurement X coordinates"']):
                            html.Option('relative to sample',value='sample')
                            html.Option('swaxs_x',value='motor')
                    else:html.Label(label,raw_attrs=[f'for="saxs-{kind}"'])
                    with html.Div(classes='saxs-coordinate'):
                        with html.Span(classes='axis-number saxs-list-number'):
                            html.Input(id=f'saxs-{kind}',type='text',inputmode='decimal',role='spinbutton',
                                v_model=(f'saxs_input_{kind}',),input=f"window.nimSaxs.edit('{kind}')",
                                change=f"window.nimSaxs.position('{kind}',$event.target.value)",
                                keydown_enter=f"window.nimSaxs.position('{kind}',$event.target.value)",
                                keydown_up=f"window.nimSaxs.step('{kind}',1)",keydown_down=f"window.nimSaxs.step('{kind}',-1)",
                                __events=[('keydown_enter','keydown.enter.prevent'),('keydown_up','keydown.up.prevent'),('keydown_down','keydown.down.prevent')],
                                raw_attrs=['role="spinbutton"',f'aria-label="SWAXS {"X position (µm)" if kind=="x" else "sample rotation (°)"}"',(':aria-valuenow="window.nimSaxs.axis(`x`)[saxs_draft_column]"' if kind=='x' else ':aria-valuenow="saxs_axes[saxs_draft_scan]?.angle?.[saxs_draft_row]"')])
                            html.Span('µm' if kind=='x' else '°',classes='coordinate-unit',raw_attrs=['aria-hidden="true"'])
                            with html.Span(classes='saxs-spin-arrows'):
                                for direction,icon,action in [(1,'arrow_drop_up','Next'),(-1,'arrow_drop_down','Previous')]:
                                    with html.Button(type='button',tabindex=-1,classes='saxs-spin-arrow',
                                            click=f"window.nimSaxs.step('{kind}',{direction})",
                                            raw_attrs=[f'aria-label="{action} SWAXS {kind}"','@mousedown.prevent']):
                                        quasar.QIcon(name=icon,size='14px',raw_attrs=['aria-hidden="true"'])

                html.Input(type='range',min=0,max=(f"Math.max(0,(saxs_axes[saxs_draft_scan]?.{kind}?.length || 1)-1)",),step=1,
                    v_model_number=(f'saxs_draft_{index}',),input=f'window.nimSaxs.select(false,{str(kind=="angle").lower()})',change=f'window.nimSaxs.select(true,{str(kind=="angle").lower()})',raw_attrs=[f'aria-label="SWAXS {kind} index"'])
            html.P('{{ saxs_flag }}',v_if=('saxs_flag',),classes='saxs-flag',raw_attrs=['role="status"'])
            with html.Label(classes='beam-visibility'):
                html.Input(type='checkbox',v_model=('beam_visible',))
                html.Span(' Show beam')
            with html.Details(classes='beam-size'):
                html.Summary('Beam size')
                with html.Div(classes='beam-radius-controls',role='group',aria_label='Radius (µm)'):
                    html.Span('Radius (µm)',classes='radius-label')
                    for axis in 'xy':
                        quasar.QInput(type='number',v_model=(f'radius_{axis}',),prefix=axis.upper(),
                                      outlined=True,dense=True,hide_bottom_space=True,
                                      dark=("ui_theme === 'dark'",),classes='beam-radius',disable=('volume_loading || !saxs_available',),
                                      raw_attrs=[f'aria-label="{axis.upper()} radius (µm)"',
                                                 'step="10"','min="10"','max="500"'])
            with html.Details():
                html.Summary('Measurement details')
                with html.Table(classes='saxs-readbacks'):
                    with html.Tr():
                        html.Th('Frame');html.Td('{{ saxs_frame }}')
                    for key,label in [('x_um','Motor X (µm)'),('y_um','Motor Y (µm)'),('angle','Motor rotation (°)')]:
                        with html.Tr():
                            html.Th(label);html.Td('{{ saxs_recorded.'+key+' }}')
                    with html.Tr():
                        html.Th('Y source');html.Td('{{ saxs_y_source }}')
            with html.Details(classes='saxs-registration'):
                html.Summary('CT registration')
                html.P('{{ saxs_registration_status }}',classes='settings-help')
                with html.Div(classes='registration-fields'):
                    html.Label('Model',raw_attrs=['for="registration-model"'])
                    with html.Select(id='registration-model',title=source_title('model'),v_model=('saxs_map_model',),change='window.nimSaxs.select(true)'):
                        html.Option('ForMAX motor stack',value='stack')
                        html.Option('Motor differences from CT reference',value='motors')
                        html.Option('Manual scan origin',value='manual')
                html.P('Initial CT reference: {{ saxs_registration_source.split("/").pop() }}',classes='settings-help registration-source')
                with html.Table(v_if=("saxs_map_model !== 'manual'",),classes='registration-motors'):
                    with html.Thead():
                        with html.Tr():
                            for text in ('Motor','CT ref. (mm)','X factor','Y factor'):html.Th(text)
                    with html.Tbody():
                        with html.Tr(v_for='motor in saxs_map_motors',key=('motor.name',)):
                            html.Td('{{ motor.name }}')
                            for key in ('reference','x','y'):
                                with html.Td():
                                    html.Input(type='number',step='any',title=source_title(expression=f"saxs_registration_tags['motor.' + motor.name + '.{key}']"),value=(f'window.nimSaxs.formatCoordinate(motor.{key})',),
                                        change=f"window.nimSaxs.motorPlacement(motor.name,'{key}',$event.target.value)",
                                        disabled=("saxs_map_model === 'stack' && ['tomo_xf','tomo_zf'].includes(motor.name)" if key=='y' else 'false',),
                                        raw_attrs=[f":aria-label=\"motor.name + ' {key}'\""])
                groups=[('Scan origin (µm)', [('X','x_origin'),('Y','y_origin')],"saxs_map_model === 'manual'"),
                        ('Beam reference correction (µm)', [('X','reference_x_um'),('Y','reference_y_um')],'true'),
                        ('Camera beam-centre shift (µm)', [('X','beam_shift_x_um'),('Y','beam_shift_y_um')],"saxs_map_model !== 'manual'"),
                        ('Rotation axis in CT (µm)', [('X','axis_x_um'),('Z','axis_z_um')],'true'),
                        ('Specimen centre in CT (µm)', [('X','centre_x_um'),('Z','centre_z_um')],'true')]
                for label,components,visible in groups:
                    with html.Div(classes='registration-coordinate',v_if=(visible,)):
                        with html.Div(classes='registration-heading'):
                            html.Label(label)
                        with html.Div(classes='saxs-placement-row'):
                            for axis,key in components:
                                with html.Span(classes='axis-number'):
                                    html.Span(axis,classes='axis-prefix',raw_attrs=['aria-hidden="true"'])
                                    html.Input(type='number',step=1,title=source_title(key),value=(f'window.nimSaxs.formatCoordinate(saxs_map_{key})',),
                                        change=f"window.nimSaxs.placement('{key}',$event.target.value)",raw_attrs=[f'aria-label="{label} {axis}"'])
                with html.Div(v_if=("saxs_map_model === 'manual'",)):
                    for axis in 'xy':
                        with html.Label():
                            html.Span(f'{axis.upper()} motor direction ')
                            with html.Select(title=source_title(f'{axis}_sign'),v_model_number=(f'saxs_map_{axis}_sign',),change='window.nimSaxs.select(true)'):
                                html.Option('Same',value=1);html.Option('Reversed',value=-1)
                with html.Label(classes='registration-coordinate'):
                    with html.Span(classes='registration-heading'):
                        html.Span('Sample → stage at motor zero (°)')
                    html.Input(type='number',step=1,title=source_title('sample_to_stage_deg'),value=('saxs_map_sample_to_stage_deg',),
                        change="window.nimSaxs.placement('sample_to_stage_deg',$event.target.value)",raw_attrs=['aria-label="Sample to stage angle at motor zero (°)"'])
                with html.Label():
                    html.Input(type='checkbox',title=source_title('sample_reflect_x'),checked=('saxs_map_sample_reflect_x',),change="window.nimSaxs.placement('sample_reflect_x',$event.target.checked)")
                    html.Span(' Reflect sample X in stage mapping')
                with html.Label():
                    html.Span('Sample Y from image ')
                    with html.Select(title=source_title('rotation_axis'),v_model=('rotation_axis',),raw_attrs=['aria-label="Sample Y from image"']):
                        for axis in 'xyz':html.Option(axis.upper(),value=axis)
                with html.Label():
                    html.Span('Rotation direction ')
                    with html.Select(title=source_title('angle_sign'),v_model_number=('saxs_map_angle_sign',),change='window.nimSaxs.select(true)',raw_attrs=['aria-label="SWAXS rotation direction"']):
                        html.Option('Same',value=1);html.Option('Reversed',value=-1)
                with html.Div(classes='button-row'):
                    html.Button('Adjust registration…',click="window.nimSaxs.fit('open')",disabled=('volume_loading || !has_volume || !saxs_available',))
                    html.Button('Restore originals',click='window.nimSaxs.restoreRegistration()',
                                disabled=('!saxs_registration_edited',),title='Restore all CT registration values to their recorded originals, including the input-axis assignment.')
        html.P('Loading SWAXS measurement…',v_if=('saxs_loading',),raw_attrs=['role="status"'])
        html.P('{{ saxs_error || saxs_input_notice }}',v_if=('saxs_error || saxs_input_notice',),classes='picker-error',raw_attrs=['role="alert"'])


def fit_number(model,aria,step_action,title=None):
    with html.Span(classes='axis-number saxs-list-number registration-fit-number',title=title):
        html.Input(type='text',inputmode='decimal',v_model=(model,),input='window.nimSaxs.fitEdited()',
                   change='window.nimSaxs.fitClampQ()' if model.startswith('registration_fit_q_') else 'window.nimSaxs.fitEdited()',
                   keydown_up=step_action+'1)',keydown_down=step_action+'-1)',
                   __events=[('keydown_up','keydown.up.prevent'),('keydown_down','keydown.down.prevent')],
                   raw_attrs=['role="spinbutton"',aria])
        with html.Span(classes='saxs-spin-arrows'):
            for direction,icon in [(1,'arrow_drop_up'),(-1,'arrow_drop_down')]:
                with html.Button(type='button',tabindex=-1,classes='saxs-spin-arrow',click=step_action+str(direction)+')',raw_attrs=['@mousedown.prevent']):
                    quasar.QIcon(name=icon,size='14px',raw_attrs=['aria-hidden="true"'])


def build_registration_adjustment(app):
    with quasar.QDialog(v_model=('show_registration_fit',),hide="window.nimSaxs.fit('close')"):
        with quasar.QCard(classes='registration-fit-dialog',raw_attrs=['role="dialog"','aria-labelledby="registration-fit-title"']):
            with quasar.QCardSection():
                html.H2('Adjust CT–SWAXS registration',id='registration-fit-title')
                with html.Fieldset(disabled=('registration_fit_busy',),classes='registration-fit-options'):
                    with html.Div(classes='registration-fit-row'):
                        html.Span('Scans')
                        with html.Label(v_for='scan in registration_fit_scans',key=('scan.value',)):
                            html.Input(type='checkbox',v_model=('scan.selected',),change='window.nimSaxs.fitEdited()')
                            html.Span('{{ scan.label }}')
                    with html.Div(classes='registration-fit-row'):
                        html.Span('Fit')
                        with html.Label(v_for='parameter in registration_fit_parameters',key=('parameter.key',)):
                            html.Input(type='checkbox',v_model=('parameter.selected',),change='window.nimSaxs.fitEdited()')
                            html.Span('{{ parameter.label }}')
                    with html.Div(classes='registration-fit-row'):
                        html.Span('q range ({{ registration_fit_q_unit }})')
                        with html.Div(classes='registration-fit-band'):
                            for key in ('low','high'):
                                if key=='high':html.Span('to')
                                fit_number('registration_fit_q_'+key,f'aria-label="Fit q {key}"',f"window.nimSaxs.fitStep('q_{key}',")
                    with html.Div(classes='registration-fit-row'):
                        for label,key,title in [('Smoothing σ (µm)','sigma','Physical Gaussian width used for comparison.'),('Search ± (µm)','limit','Maximum change from the current registration for each selected parameter.')]:
                            with html.Label(title=title):
                                html.Span(label)
                                fit_number('registration_fit_'+key,f'aria-label="{label}"',f"window.nimSaxs.fitStep('{key}',",title)
                        html.Button('Estimate',click="window.nimSaxs.fit('run')",disabled=('registration_fit_busy',))
                with html.Div(classes='registration-fit-status',raw_attrs=['role="status"']):
                    html.Span('{{ registration_fit_status }}')
                    quasar.QSpinner(v_if=('registration_fit_busy',),size='1.2rem')
                html.P('{{ registration_fit_error }}',v_if=('registration_fit_error',),classes='picker-error',role='alert')
                html.P('{{ registration_fit_notice }}',v_if=('registration_fit_notice',),classes='settings-help')
                with html.Div(v_if=('registration_fit_rows.length',)):
                    with html.Table(classes='registration-fit-table'):
                        with html.Thead():
                            with html.Tr():
                                for text in ('Parameter','Current','Proposed','Change'):html.Th(text)
                        with html.Tbody():
                            with html.Tr(v_for='row in registration_fit_rows',key=('row.label',)):
                                for key in ('label','before','after','delta'):html.Td('{{ row.'+key+' }}',title=('row.tooltip',) if key=='label' else None)
                    with html.Table(classes='registration-fit-table',title='Mean profile correlations. Alternate angles are held out of the fit.'):
                        html.Caption('Profile correlation',style='text-align:left')
                        with html.Thead():
                            with html.Tr():
                                for text in ('Scan','Current','Proposed','Held-out current','Held-out proposed'):html.Th(text)
                        with html.Tbody():
                            with html.Tr(v_for='(score,index) in registration_fit_scores',key=('index',)):
                                for key in ('scan','before','after','validation_before','validation_after'):html.Td('{{ score.'+key+' }}')
                    with html.Div(classes='registration-fit-row'):
                        html.Label('Preview scan',v_if=('registration_fit_preview_scans.length > 1',),raw_attrs=['for="fit-preview-scan"'])
                        with html.Select(id='fit-preview-scan',v_if=('registration_fit_preview_scans.length > 1',),v_model_number=('registration_fit_preview_scan',),change="window.nimSaxs.fit('preview')",raw_attrs=['aria-label="Preview scan"']):
                            html.Option('{{ item.label }}',v_for='item in registration_fit_preview_scans',key=('item.value',),value=('item.value',))
                        html.Span('SWAXS',style='color:#008800')
                        html.Span('CT',style='color:#b000b0')
                with html.Div(classes='registration-fit-plot',v_show=('registration_fit_rows.length',)):
                    app.registration_fit_plot=app.workspace.plot('registrationFit')
                    app.registration_fit_plot.update(app.registration_fit_figure)
            with quasar.QCardActions(align='right'):
                html.Button('Close',click="window.nimSaxs.fit('close')")
                html.Button('Apply proposal',click="window.nimSaxs.fit('apply')",disabled=('volume_loading || !registration_fit_ready || registration_fit_busy',))
