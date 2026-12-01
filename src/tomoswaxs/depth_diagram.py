"""Side projection of crop, viewing slab, stereo cutoff and orbit centre."""
from itertools import product
import numpy as np

from .auto_detail import region_vertices


def hull(points):
    values=np.asarray(points,dtype=float)
    if not len(values):return []
    origin=values.mean(axis=0)
    scale=float(np.ptp(values,axis=0).max())
    if not scale:return [tuple(values[0])]
    # Intersections on one clipping edge can differ by roundoff in X. With
    # exact sorting and a tolerant cross product, those nearly vertical runs
    # could discard the actual top/bottom corners. Snap in normalized diagram
    # coordinates first, then construct the hull with a consistent ordering.
    points=sorted(set(map(tuple,np.round((values-origin)/scale,12))))
    def cross(a,b,c):return (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])
    def chain(items):
        result=[]
        for point in items:
            while len(result)>1 and cross(result[-2],result[-1],point)<=0:result.pop()
            result.append(point)
        return result
    result=chain(points)[:-1]+chain(reversed(points))[:-1] if len(points)>2 else points
    return [tuple(np.asarray(point)*scale+origin) for point in result]


def depth_diagram(app):
    if not app.state.has_volume:return ''
    camera=app._stereo_main_camera or app.renderer.GetActiveCamera()
    direction=np.array(camera.GetDirectionOfProjection())
    pose=app.sample_pose_matrix()
    bounds=np.asarray(app.crop_world_bounds(app.state.crop_bounds)).reshape(3,2)
    corners=np.array(list(product(*bounds)))
    planes=(app._detail_frozen if app._detail_frozen is not None else app.depth_slab_planes(report_depth=False))
    # Keep camera-up even as a frozen slab passes through parallel. Choosing
    # the slab's transverse normal made this basis swivel and reverse sign.
    side=np.array(camera.GetViewUp())
    side-=direction*(side@direction)
    side/=np.linalg.norm(side)
    centre=app.visible_crop_centre()
    basis=np.column_stack([direction,side])
    def project(points):
        world=(np.column_stack([points,np.ones(len(points))])@pose.T)[:,:3]
        return (world-centre)@basis
    crop=project(corners)
    # Fixed physical scale per diagram axis, derived only from the manual crop.
    radius=max(float(np.linalg.norm(np.ptp(bounds,axis=1)))/2,1e-12)
    def screen(points):return np.column_stack([140+points[:,0]/radius*130,28-points[:,1]/radius*20])
    def polygon(points,kind):
        if not len(points):return ''
        pairs=' '.join(f'{x:.2f},{y:.2f}' for x,y in screen(np.array(hull(points))))
        return f'<polygon class="{kind}" points="{pairs}"/>'
    region=(corners if float(app.state.detail_depth)>=100 else region_vertices(planes[-2:],bounds))
    crop_shape=polygon(crop,'depth-crop')
    slab_shape=polygon(project(region),'depth-slab') if len(region) else ''
    # Trace the 2D section in the diagram's depth/up plane through the crop
    # centre. Use the actual depth planes, including a frozen slab and Full.
    normal=planes[-2,:3]
    world_normal=np.linalg.solve(pose[:3,:3].T,normal)
    coefficients=world_normal@basis
    length=float(np.linalg.norm(coefficients))
    section=''
    if length>1e-10:
        anchor=bounds.mean(axis=1)
        depth=(planes[-1,3]-planes[-2,3])/2
        anchor+=normal*(depth-normal@anchor)
        offset=float(project(anchor[None])[0]@coefficients)
        foot=coefficients*offset/length**2
        tangent=np.array([-coefficients[1],coefficients[0]])/length
        a,b=screen(np.array([foot-radius*4*tangent,foot+radius*4*tangent]))
        section=(f'<g class="depth-section" clip-path="url(#depth-crop-outline)"><title>2D slice plane</title>'
                 f'<line x1="{a[0]:.2f}" y1="{a[1]:.2f}" x2="{b[0]:.2f}" y2="{b[1]:.2f}"/></g>')
    silhouette=app._diagram_data.silhouette(bounds,basis,pose,radius)
    pivot=(app.orbit_pivot()-centre)@basis
    x,y=screen(pivot[None])[0]
    cut='';cutoff=None;tip=''
    model=app._stereo_model
    if app.window.GetStereoRender() and model is not None and model['clip_near']>0:
        near=max(camera.GetClippingRange()[0],model['clip_near'])
        cutoff=(np.array(camera.GetPosition())-centre)@direction+near
        cx=float(screen(np.array([[cutoff,0.]]))[0,0])
        clipped=float(np.clip(cx,10,270))
        tip=f'Stereo near plane: {near*1000:.5g} µm from camera'
        cut=(f'<g clip-path="url(#depth-crop-outline)"><rect class="depth-cut" x="10" y="8" width="{max(0.,clipped-10):.2f}" height="40"/></g>'
             + (f'<g><title>{tip}</title><line class="depth-cut-target" x1="{cx:.2f}" x2="{cx:.2f}" y1="5" y2="51"/>'
                f'<line class="depth-cut-line" x1="{cx:.2f}" x2="{cx:.2f}" y1="5" y2="51"/></g>' if 10<=cx<=270 else ''))
    label='Frozen slice' if app._detail_frozen is not None else 'Slice'
    legend=f'<span class="depth-key crop-key">Crop</span><span class="depth-key slab-key">{label}</span>'
    if silhouette:legend+=f'<span class="depth-key object-key" title="Approximate object silhouette (L{app._diagram_data.level})">Object</span>'
    if cutoff is not None:legend+=f'<span class="depth-key cut-key" title="{tip}">Stereo clip</span>'
    legend+='<span class="depth-key pivot-key">Orbit centre</span>'
    return (f'<svg viewBox="0 5 280 46" role="img" aria-label="Side projection of crop, slice and orbit centre; near is left and far is right">'
            f'<defs><clipPath id="depth-crop-outline">{crop_shape}</clipPath></defs>{crop_shape}'
            f'<g clip-path="url(#depth-crop-outline)">{silhouette}</g>{slab_shape}{cut}{section}'
            f'<circle class="depth-pivot" cx="{x:.2f}" cy="{y:.2f}" r="3"/>'
            '</svg><div class="depth-axis-labels"><span>Near</span><span>Far</span></div>'
            f'<div class="depth-legend">{legend}</div>')
