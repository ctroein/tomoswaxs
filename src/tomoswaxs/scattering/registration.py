"""Editable CT/SAXS registration estimates, separate from acquisition readbacks."""
from pathlib import Path
import math
import h5py
import numpy as np
from ..orientation import sample_rotation

MOTORS=('tab_x','tab_y','swaxs_x','swaxs_y','tomo_xf','tomo_zf')


def motor_rows(reference):
    return [dict(name=name,reference=float(reference.get(name,0)),x=float(name in ('tab_x','swaxs_x','tomo_xf')),
                 y=float(name in ('tab_y','swaxs_y'))) for name in MOTORS]


def stack_rows(reference):
    rows=motor_rows(reference)
    # These are signed beam-coordinate factors. Retain the existing provisional
    # lower-stage signs; upper-stage factors specify the transverse amplitude.
    next(row for row in rows if row['name']=='tomo_zf')['x']=1.
    return rows


def rotation_warning(scan):
    """The current stack hypothesis assumes swaxs_ry remains at 180 degrees."""
    value=scan.start_positioners.get('swaxs_ry')
    if value is not None and abs((value-180+180)%360-180)>.01:
        return f'swaxs_ry is {value:g}°. Confirm its effect on the motor geometry with the beamline scientists.'
    return ''


def initial_placement(scans,discover=True):
    first=scans[0].index
    result=dict(model='manual',x_origin=float(np.mean(first.nominal_x_um[[0,-1]])),y_origin=float(first.y_um[0]),
                x_offset=0.,y_offset=0.,x_sign=1.,y_sign=1.,angle_offset=0.,angle_sign=1.,camera_x=0.,camera_y=0.,
                motors=motor_rows(scans[0].start_positioners),reference_source='No CT motor reference')
    reference=scans[0].path.parent.parent/'Metadata_CT'/'Radiographs.h5'
    if discover and reference.is_file():
        with h5py.File(reference,'r') as f:
            group=f['/entry/instrument/start_positioners']
            positions={name:float(group[name][()]) for name in MOTORS}
        result.update(model='stack',motors=stack_rows(positions),reference_source=str(reference))
        # Identified supplied Bamboo bundle: beam profiles reported by Mira.
        # Camera-to-view signs and CT origin remain editable starting assumptions.
        if math.isclose(positions['swaxs_x'],-.2487,abs_tol=1e-6) and math.isclose(positions['swaxs_y'],-5.85325,abs_tol=1e-6):
            result.update(camera_x=(1454-675)*.65,camera_y=(949-743)*.65,axis_hint='z')
    return result


# Matrix/ray APIs use mm. Transverse/grid helpers explicitly return µm.
# Persisted registration distances use µm; motor references remain in mm.
FRAME_VERSION=1


def supplied_reference(mapping):
    refs={row['name']:row['reference'] for row in mapping.get('motors',[])}
    return (tuple(Path(mapping.get('reference_source','')).parts[-4:])==
            ('Bamboo','ABS','Metadata_CT','Radiographs.h5') and mapping.get('model')=='stack' and
            math.isclose(refs.get('swaxs_x',math.inf),-.2487,abs_tol=1e-6) and
            math.isclose(refs.get('swaxs_y',math.inf),-5.85325,abs_tol=1e-6))


def migrate_registration(values):
    """Make the axis implied by an accepted legacy fit explicit; retain its provenance."""
    from copy import deepcopy
    m=deepcopy(values)
    if m.get('sample_frame_version')==FRAME_VERSION:
        return specimen_defaults(m)
    legacy=deepcopy(m)
    trial=supplied_reference(m)
    m.update(sample_frame_version=FRAME_VERSION,axis_x_um=0.,axis_z_um=0.,
             sample_to_stage_deg=float(m.get('angle_offset',0.))-float(m.get('ct_turn',130. if trial else 0.)),
             sample_reflect_x=m.get('ct_reflect',trial),
             reference_x_um=float(m.get('x_offset',0.)),reference_y_um=float(m.get('y_offset',0.)),
             beam_shift_x_um=float(m.get('camera_x',0.)),beam_shift_y_um=float(m.get('camera_y',0.)),
             legacy_placement=legacy,
             registration_status='provisional',axis_source='Unverified CT reference axis')
    if trial or 'ct_x' in legacy or 'ct_z' in legacy:
        # Carl accepted the eccentric-axis hypothesis after inspecting raw motor-space
        # sinograms. Express the existing rigid registration as an explicit CT axis,
        # rather than retaining a free rotating translation. This is a hypothesis,
        # not a new independent measurement of the mechanical axis.
        turn=float(legacy.get('ct_turn',130. if trial else 0.))
        q=sample_rotation('y',-turn)
        if m['sample_reflect_x']:q[:,0]*=-1
        shift=np.array([legacy.get('ct_x',515.4384098900632 if trial else 0.),0.,
                        legacy.get('ct_z',372.84795151360424 if trial else 0.)])
        axis=-q.T @ shift
        m.update(axis_x_um=float(axis[0]),axis_z_um=float(axis[2]),
                 axis_source='Provisional eccentric axis from CT–SWAXS rigid registration')
    for key in ('ct_turn','ct_reflect','ct_x','ct_z','angle_offset','x_offset','y_offset','camera_x','camera_y','pivot_x','pivot_z'):
        m.pop(key,None)
    return specimen_defaults(m)


def specimen_defaults(mapping):
    """A fixed CT reference line, independent of crop, slab and camera history."""
    trial=supplied_reference(mapping)
    mapping.setdefault('centre_x_um',-1.2476796605675418 if trial else 0.)
    mapping.setdefault('centre_z_um',-2.568284274728171 if trial else 0.)
    mapping.setdefault('centre_source','CT specimen-mask centre, reference section' if trial else 'CT reference origin (initial estimate)')
    return mapping


def image_to_sample(mapping,axis='y'):
    """Image physical XYZ mm → canonical sample mm, origin on CT reference axis."""
    matrix=np.eye(4)
    matrix[:3,:3]=sample_rotation(axis,0.)
    matrix[:3,3]=[-mapping.get('axis_x_um',0.)/1000,0.,-mapping.get('axis_z_um',0.)/1000]
    return matrix


def sample_to_stage(mapping):
    """Canonical sample → rotating-stage orientation at motor zero; no translation."""
    matrix=sample_rotation('y',mapping.get('sample_to_stage_deg',0.))
    if mapping.get('sample_reflect_x',False):matrix[:,0]*=-1
    return matrix


def angles(scan,mapping):
    """Mechanical motor angles, independent of fixed CT image registration."""
    values=scan.index.nominal_angles*mapping.get('angle_sign',1.)
    return np.where((values>=-180)&(values<=180),values,(values+180)%360-180)


def transverse_positions(scan,mapping):
    """Beam relative to lower-stage axis, µm; excludes all rotating fine stages."""
    m=mapping if mapping.get('sample_frame_version')==FRAME_VERSION else migrate_registration(mapping);index=scan.index
    nominal=np.tile(index.nominal_x_um,index.shape[0])
    if m.get('model','manual')=='manual':
        return (m.get('x_sign',1.)*(nominal-m.get('x_origin',0.))+m['reference_x_um'],
                m.get('y_sign',1.)*(index.y_um-m.get('y_origin',0.))+m['reference_y_um'])
    x=np.full(len(nominal),m['reference_x_um']+m['beam_shift_x_um'],dtype=float)
    y=np.full(len(nominal),m['reference_y_um']+m['beam_shift_y_um'],dtype=float)
    for row in m['motors']:
        name=row['name']
        if m['model']=='stack' and name in ('tomo_xf','tomo_zf'):continue
        if name=='swaxs_x':value=nominal/1000
        elif name=='swaxs_y':value=index.y_um/1000
        elif name in scan.start_positioners:value=scan.start_positioners[name]
        else:
            if row['x'] or row['y']:raise ValueError(f'Missing {name} snapshot in {scan.metadata.name}')
            continue
        delta=(value-row['reference'])*1000
        x+=row['x']*delta;y+=row['y']*delta
    return x,y


def fine_displacement(scan,mapping):
    """Signed sample displacement mm in rotating-stage axes since CT reference.

    This is explicitly separate from the CT axis and lower-stage translation.
    Motor differences/signs remain provisional; no intensity-centroid fit enters.
    """
    result=np.zeros(3)
    if scan is None or mapping.get('model')!='stack':return result
    rows={row['name']:row for row in mapping['motors']}
    for motor,axis in [('tomo_zf',0),('tomo_xf',2)]:
        row=rows[motor]
        result[axis]=-row['x']*(scan.start_positioners.get(motor,row['reference'])-row['reference'])
    return result


def sample_to_laboratory(mapping,scan,angle,stage_position):
    """Canonical sample mm → laboratory mm; stage_position is lower-axis XYZ mm."""
    rotate=sample_rotation('y',angle)
    matrix=np.eye(4)
    matrix[:3,:3]=rotate @ sample_to_stage(mapping)
    matrix[:3,3]=np.asarray(stage_position)+rotate @ fine_displacement(scan,mapping)
    return matrix


def measurement_pose(scan,mapping,row,column):
    """One acquired frame → sample-to-lab matrix, keeping the laboratory beam fixed."""
    x,y=transverse_positions(scan,mapping);n=scan.index.frame(row,column)
    return sample_to_laboratory(mapping,scan,float(angles(scan,mapping)[row]),[-x[n]/1000,-y[n]/1000,0.])


def measurement_ray(scan,mapping,row,column):
    """One acquired frame → beam origin and unit direction in canonical sample mm."""
    inverse=np.linalg.inv(measurement_pose(scan,mapping,row,column))
    return inverse[:3,3],inverse[:3,:3] @ np.array([0.,0.,1.])


def ray_grid(scan,mapping):
    """Parallel-ray normal angles, transverse distances and heights in sample frame.

    Output: angle per row (degrees), distance per frame (µm), Y per frame (µm).
    Derived from the very same inverse used for the 3D laboratory placement.
    """
    x,y=transverse_positions(scan,mapping);shape=scan.index.shape
    x=x.reshape(shape);y=y.reshape(shape);q=sample_to_stage(mapping)
    normals=[];distances=[]
    fine=fine_displacement(scan,mapping)
    for row,angle in enumerate(angles(scan,mapping)):
        rotation=sample_rotation('y',float(angle))
        normal=(rotation @ q)[0]
        normals.append(np.rad2deg(np.arctan2(normal[2],normal[0])))
        distances.append(x[row]-(rotation @ fine)[0]*1000)
    return np.asarray(normals),np.asarray(distances),y


COORDINATE_LABELS={'motor':'swaxs_x','sample':'X relative to sample'}


def measurement_x_grid(scan,mapping,mode):
    """Display X per acquired frame (µm), without changing measurement identity.

    Sample-centred X is beam minus specimen-centre laboratory X. It vanishes
    when the fixed beam crosses that reference line; positive is lab +X from it.
    """
    if mode=='motor':return np.broadcast_to(scan.index.nominal_x_um,scan.index.shape)
    x,_=transverse_positions(scan,mapping);x=x.reshape(scan.index.shape)
    if mode=='stage':return -x
    if mode!='sample':raise ValueError('Choose an available X coordinate scale.')
    centre=np.array([mapping.get('centre_x_um',0.)-mapping.get('axis_x_um',0.),0.,
                     mapping.get('centre_z_um',0.)-mapping.get('axis_z_um',0.)])/1000
    rotating=sample_to_stage(mapping)@centre+fine_displacement(scan,mapping)
    projected=np.array([sample_rotation('y',float(a))[0]@rotating for a in angles(scan,mapping)])*1000
    return x-projected[:,None]
