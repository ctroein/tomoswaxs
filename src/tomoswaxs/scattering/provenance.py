"""Sources and immutable original values for editable CT–SWAXS registration."""
from copy import deepcopy
import math

from .registration import initial_placement, migrate_registration, supplied_reference

FIELDS=('model','x_origin','y_origin','x_sign','y_sign','angle_sign','axis_x_um','axis_z_um',
        'centre_x_um','centre_z_um','sample_to_stage_deg','reference_x_um','reference_y_um',
        'beam_shift_x_um','beam_shift_y_um','sample_reflect_x')


def values(mapping, rotation_axis):
    result={key:deepcopy(mapping[key]) for key in FIELDS}
    result['rotation_axis']=rotation_axis
    for row in mapping['motors']:
        for key in ('reference','x','y'):result[f"motor.{row['name']}.{key}"]=row[key]
    return result


def record_originals(mapping, scans, rotation_axis):
    """Adopt saved registrations without changing their accepted geometry.

    Original means the value recorded when provenance tracking began for this
    sample. Existing saved overrides are supplied values unless a documented
    file value or data-derived estimate can be identified.
    """
    if mapping.get('provenance',{}).get('version')==1:return
    reference=initial_placement(scans)
    defaults=migrate_registration(reference)
    baseline=values(defaults,rotation_axis)
    current=values(mapping,rotation_axis)
    trial=supplied_reference(defaults)
    fields={}
    def source(key,label,detail):fields[key]=dict(original=deepcopy(current[key]),source=label,detail=detail)
    for key in current:
        source(key,'Supplied','Saved per-sample registration setting.' if current[key]!=baseline.get(key) else 'Application starting value for the motor-stack geometry; editable per sample.')
    source('model','Supplied','ForMAX motor-stack interpretation from the beamline description and motor-stack sketch.' if mapping['model']=='stack' else 'Selected coordinate-registration model.')
    source('rotation_axis','Supplied','Input-axis assignment: the selected CT image axis represents sample Y.')
    if current['x_origin']==baseline['x_origin']:
        source('x_origin','Estimated',f'Midpoint of the first scan’s nominal swaxs_x range. Source: {scans[0].metadata} :: /entry/title.')
    if current['y_origin']==baseline['y_origin']:
        path=('/entry/instrument/start_positioners/swaxs_y' if getattr(scans[0],'y_origin','start-position snapshot')=='start-position snapshot' else '/entry/measurement/swaxs_y')
        source('y_origin','File',f'{scans[0].metadata} :: {path}; first measurement, converted from mm to µm.')
    for row in reference['motors']:
        name=row['name'];key=f'motor.{name}.reference'
        if current.get(key)==row['reference']:
            path=reference['reference_source'] if reference['model']=='stack' else str(scans[0].metadata)
            if name in scans[0].start_positioners or reference['model']=='stack':
                source(key,'File',f'{path} :: /entry/instrument/start_positioners/{name}')
        for component in ('x','y'):
            key=f'motor.{name}.{component}'
            if current.get(key)==baseline.get(key):
                source(key,'Supplied',f'Signed {component.upper()} contribution assigned to {name} from the motor-stack interpretation, not a measured motor reference.')
    for key in ('reference_x_um','reference_y_um'):
        if current[key]==0:source(key,'Supplied','Zero additional beam-reference correction.')
    if trial:
        # Documented accepted working registration, not a fresh fit at load time.
        for key in ('axis_x_um','axis_z_um'):
            if math.isclose(current[key],defaults[key],abs_tol=1e-6):
                source(key,'Estimated','Provisional CT–SWAXS rigid registration: reflected 130° comparison and fitted translation (515.4384098900632, 372.84795151360424) µm, rewritten as a rotation-axis location. Not an independent mechanical-axis measurement.')
        for key in ('centre_x_um','centre_z_um'):
            if math.isclose(current[key],defaults[key],abs_tol=1e-6):
                source(key,'Estimated','Specimen-mask centre from the CT reference cross-section, row 661; held fixed during measurement browsing.')
        if math.isclose(current['reference_x_um'],296.4534,abs_tol=.0001):
            source('reference_x_um','Estimated','Constant X correction retained from the fitted low-q SWAXS centroid sinusoid (approximately +296.4534 µm).')
        if current['sample_to_stage_deg']==-130:
            source('sample_to_stage_deg','Estimated','Provisional 130° orientation selected from reflected CT–SWAXS tomography comparisons; −130° in the sample-to-stage convention.')
        if current['sample_reflect_x']:
            source('sample_reflect_x','Estimated','Reflection selected by comparing internal structures in CT and SWAXS tomographic sections.')
    for key,value,formula in [('beam_shift_x_um',(1454-675)*.65,'(1454 − 675) × 0.65'),('beam_shift_y_um',(949-743)*.65,'(949 − 743) × 0.65')]:
        if reference.get('camera_x') and math.isclose(current[key],value,abs_tol=1e-8):
            source(key,'Supplied',f'Mira’s reported focused/unfocused Zyla beam centres and 0.65 µm pixel size: {formula} = {value:g} µm.')
    for key in ('centre_x_um','centre_z_um'):
        if fields[key]['source']=='Supplied' and mapping.get('centre_source')=='Full CT array centre (initial estimate)':
            source(key,'Estimated','Centre of the full CT array, calculated from its origin, shape, spacing and input-axis assignment; an initial specimen-centre estimate.')
    mapping['provenance']=dict(version=1,fields=fields,
        axis_source=mapping.get('axis_source',''),centre_source=mapping.get('centre_source',''))


def concise_detail(key, entry):
    """Present concise sources, including provenance saved by earlier versions."""
    detail=entry['detail']
    if ' :: ' in detail:
        left,right=detail.split(' :: ',1)
        filename=left.rsplit('/',1)[-1]
        path=right.split(';',1)[0].rstrip('.')
        prefix='Scan midpoint: ' if key=='x_origin' else ''
        return f'{prefix}{filename} :: {path}'
    if 'Zyla beam centres' in detail:
        formula=detail.split(': ',1)[-1].split(' =',1)[0]
        return f'Mira’s Zyla beam centres: {formula} µm.'
    replacements={
        'Saved per-sample registration setting.':'Sample setting.',
        'Application starting value for the motor-stack geometry; editable per sample.':'Motor-stack starting value.',
        'ForMAX motor-stack interpretation':'ForMAX motor-stack sketch.',
        'Selected coordinate-registration model.':'Selected registration model.',
        'Input-axis assignment:':'CT image axis used for sample Y.',
        'Zero additional beam-reference correction.':'Initial beam-reference correction.',
        'Provisional CT–SWAXS rigid registration:':'Provisional CT–SWAXS fit (reflected, 130°).',
        'Specimen-mask centre from':'CT specimen-mask centre, section 661.',
        'Constant X correction retained':'SWAXS centroid sinusoid fit.',
        'Provisional 130° orientation':'CT–SWAXS section alignment.',
        'Reflection selected':'CT–SWAXS internal-structure comparison.',
        'Centre of the full CT array,':'Full CT array centre.',
    }
    for prefix,text in replacements.items():
        if detail.startswith(prefix):return text
    if 'contribution assigned to' in detail:
        _,motor,component=key.split('.')
        return f'{motor}: signed {component.upper()} factor from the motor-stack sketch.'
    return detail


def tags(mapping, rotation_axis):
    current=values(mapping,rotation_axis);result={};changed=False
    for key,entry in mapping.get('provenance',{}).get('fields',{}).items():
        edited=current.get(key)!=entry['original'];changed|=edited
        original=entry['original']
        estimate=mapping.get('estimation',{})
        estimated=key in estimate.get('values',{}) and current.get(key)==estimate['values'][key]
        text=(f"Estimated: CT–SWAXS profile fit (σ={estimate['sigma_um']:g} µm)." if estimated else f"{entry['source']}: {concise_detail(key,entry)}")
        if edited:
            display=format(original,'.10g') if type(original) in (float,int) else str(original)
            text+=f'\nOriginal: {display}'
        result[key]=dict(label='Edited' if edited else entry['source'],tooltip=text)
    return result,changed


def restore_originals(mapping):
    restored=deepcopy(mapping);provenance=restored['provenance'];axis=provenance['fields']['rotation_axis']['original']
    restored.pop('estimation',None)
    for key,entry in provenance['fields'].items():
        if key.startswith('motor.'):
            _,name,component=key.split('.')
            next(row for row in restored['motors'] if row['name']==name)[component]=deepcopy(entry['original'])
        elif key!='rotation_axis':restored[key]=deepcopy(entry['original'])
    for key in ('axis_source','centre_source'):restored[key]=provenance[key]
    return restored,axis
