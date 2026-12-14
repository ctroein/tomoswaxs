"""TomoSWAXS: CT volume visualization with measured SWAXS data."""
from pathlib import Path
from .sources import is_http_url, source_location, source_name, source_stem
from dataclasses import replace
import math
import re
import asyncio
import logging
import uuid
import numpy as np
import plotly.graph_objects as go
import vtk
from vtk.util.numpy_support import numpy_to_vtk
from trame.app import get_server
from .project_info import NAME
from .volume.source import DEFAULT_PREVIEW_MIB, VolumeSource, import_tiff, tiff_spacing, is_ome_zarr, directory_entries, import_pixel_size, replace_import_pixel_size, spacing_xyz, hdf5_volumes, hdf5_spacing, hdf5_axes
from .projects import Project, legacy_axis, VIEW_FIELDS
from .project_workflow import ProjectWorkflow
from .ui import ApplicationUI
from .saved_views import SavedViews
from .volume.viewing import VolumeViewing, size_text
from .scattering.workflow import SaxsWorkflow
from .camera import CameraControls
from .beamline.scene import BeamlineContext
from .beamline.download import BeamlineDownloads
from .rendering import create_render_window, device_option, reinitialise_graphics
from .volume_shader import install_volume_ray_correction
from .volume.bounds import transparent_crop
from .exporting.images import ImageExports



def colour_mapping_step(high, low=0.):
    """Second significant place, halved for a leading 1."""
    magnitude=abs(high) or abs(low)
    if not math.isfinite(magnitude) or not magnitude:return 1.
    decade=10.**max(-323,math.floor(math.log10(magnitude)))
    return max(math.ulp(0.),decade/(20 if magnitude/decade<2 else 10))


class Demo(ImageExports, BeamlineDownloads, BeamlineContext, CameraControls, SaxsWorkflow, VolumeViewing, SavedViews, ApplicationUI, ProjectWorkflow):
    def __init__(self, server=None, volume=None, data_directory=None, preview_mib=DEFAULT_PREVIEW_MIB, restore_project=True, render_device='auto',beamline_model=None,project=None):
        if volume is not None and project is None:
            raise ValueError('Opening a sample requires a project.')
        self._beamline_model_path=beamline_model
        self.render_device=device_option(render_device)
        self.server = server or get_server(client_type='vue3')
        self.state = self.server.state
        self.state.trame__title = NAME
        self.server.enable_module(dict(serve={'nim-assets': str(Path(__file__).parent/'assets')},
                                       styles=[f"/nim-assets/app.css?v={Path(__file__).parent.joinpath('assets/app.css').stat().st_mtime_ns}"], scripts=[f"/nim-assets/{name}?v={Path(__file__).parent.joinpath('assets',name).stat().st_mtime_ns}" for name in ('array-limit.js','updates.js','stereo.js','beam.js','workspace.js','preferences.js','coordinates.js','crop.js','saxs.js','swaxs-tools.js','tomography.js','image-export.js','projects.js')]))
        self.volume, self.spacing, self.origin = np.zeros((2,2,2),dtype=np.uint16), .02, np.full(3,-.01)
        self.volume_source = None
        self.contrast = (0., 65535.)
        self.beam_limit_um = 1600
        self.beam_length = 2.7
        self.state.update(stage_x_um=0., stage_y_um=0., radius_x=60., radius_y=40.,
                          angle=0., sample_axis_x_um=0.,sample_axis_z_um=0.,sample_centre_x_um=0.,sample_centre_z_um=0.,beam_visible=True, rotation_axis='y', sample_settings_notice='',
                          sample_pixel_size_editable=False,sample_voxel_x=1.,sample_voxel_y=1.,sample_voxel_z=1.,sample_voxel_linked=True, opacity=.55, workspace_ready=False, workspace_tabs=[], workspace_detached=[], workspace_busy=[], workspace_error='',
                          status='Ready',render_reinitialising=False,render_reinitialise_error='', log_iq=False, show_about=False, show_sample_settings=False, ui_theme='dark', ui_text_scale=100,ui_plot_scale=100,
                          draft_x=0., draft_y=0., draft_angle=0., rotation_playing=False, rotation_fps=20,rotation_step=1.5,rotation_settings_open=False,
                          beam_limit_um=1600, contrast_low=0., contrast_high=65535., contrast_step=colour_mapping_step(65535.),
                          data_notice='',
                          volume_summary='No sample open', show_volume_picker=False,
                          volume_directory=str(data_directory or (volume.path.parent if volume and not is_http_url(volume.path) else Path.cwd())),
                          volume_entries=[], volume_selection='', volume_voxel_x=1., volume_voxel_y=1., volume_voxel_z=1.,
                          volume_voxel_linked=True,
                          volume_destination='', volume_prepared_path='', volume_preview_mib=preview_mib, volume_progress='',
                          volume_error='', volume_loading=False,volume_name_filter='*',volume_hdf5_datasets=[],volume_hdf5_dataset='',volume_hdf5_axes='zyx')
        self.init_projects()
        self.project=project
        self._restore_project_pending=bool(restore_project and project is None)
        self.state.restore_project_allowed=self._restore_project_pending
        self.init_saxs()
        self.init_image_exports()
        self.init_saved_views()
        self.init_camera_controls()
        self.init_volume_viewing()
        if volume is not None:
            self.active_sample_id=project.add_sample(volume.path,source_stem(volume.path),legacy_axis(volume.path))
            project.change(active_sample_id=self.active_sample_id)
            self.set_volume_data(volume)
            self.state.update(has_sample=True,has_volume=True)
        self.sync_project()
        self.configure_volume_filter()
        self.list_volume_directory()
        self.state.client_only('workspace_ready','workspace_tabs','workspace_detached','workspace_busy','workspace_error','show_about','show_sample_settings','show_project','project_menu_open','ui_theme','ui_text_scale','ui_plot_scale','draft_x','draft_y','draft_angle','rotation_playing','rotation_fps','rotation_step','rotation_settings_open')
        self.dragging_beam = False
        self.dragging_controls = False
        self._applying_pose = False
        self.server.controller.trigger("nim_beam_position")(self.receive_beam_position)
        self.server.controller.trigger("nim_pose")(self.receive_pose)
        self.server.controller.trigger('nim_axes_visibility')(self.set_axes_visibility)
        self.build_scene()
        self.build_ui()
        self.state.change('stage_x_um', 'stage_y_um', 'radius_x', 'radius_y', 'angle', 'opacity')(self.update_scene)
        self.state.change('log_iq')(self.update_plots)
        self.state.change('contrast_low', 'contrast_high')(self.update_scene)
        self.state.change('beam_visible')(self.beam_visibility_changed)
        self.state.change('beamline_level','beamline_labels')(self.update_beamline)
        self.state.change('volume_selection')(self.volume_selection_changed)
        self.state.change('volume_name_filter')(self.filter_volume_directory)
        self.state.change('rotation_axis')(self.rotation_axis_changed)
        self.state.change('sample_choice')(self.select_project_sample)
        self.state.change('volume_import_mode')(self.set_import_destination)
        self.server.controller.on_server_ready.add(self.view.update)
        self.server.controller.on_server_ready.add(self.restore_saxs)
        self.server.controller.on_server_ready.add(self.refresh_content_mapping)
        self.server.controller.on_client_connected.add(self.render_client_connected)
        self.server.controller.on_server_exited.add(self.persist_active)
        self.update_scene()
        self.update_plots()

    def render_client_connected(self,**_):
        # Trame's lifecycle dispatcher calls synchronous handlers.
        return asyncio.create_task(self.reinitialise_on_connect())

    async def reinitialise_on_connect(self,**_):
        # Browser reloads reconnect to the retained server-side VTK scene.
        while self.state.volume_loading:
            await asyncio.sleep(.05)
        await self.reinitialise_rendering()

    async def reinitialise_rendering(self,**_):
        if self.state.render_reinitialising or self.state.volume_loading:return
        self.state.update(render_reinitialising=True,render_reinitialise_error='')
        self.state.flush()
        try:
            await asyncio.sleep(0)
            reinitialise_graphics(self.window)
            reinitialise_graphics(self.slice_window)
            self.view.update()
            self.slice_view.update()
        except Exception as error:
            logging.getLogger(__name__).exception('Could not reinitialise rendering')
            self.state.render_reinitialise_error=f'Could not reinitialise rendering: {error}'
        finally:
            self.state.render_reinitialising=False
            self.state.flush()

    def set_volume_data(self, volume, rotation_axis=None):
        self.loaded_volume = volume
        self.volume, self.spacing, self.origin = volume.values, volume.spacing, volume.origin
        self.volume_source, self.contrast = volume.source, volume.contrast
        pixel_size = import_pixel_size(volume.path)
        self.state.update(sample_pixel_size_editable=pixel_size is not None,
                          **dict(zip((f'sample_voxel_{axis}' for axis in 'xyz'),map(float,volume.source.spacing*1000))),
                          sample_voxel_linked=True)
        extent = (np.array(volume.source.shape[::-1])-1)*volume.source.spacing
        centre = volume.source.origin+extent/2
        diagonal = 2*float(np.linalg.norm(np.maximum(np.abs(volume.source.origin),np.abs(volume.source.origin+extent))))
        self.beam_limit_um = max(100, math.ceil(diagonal*500/100)*100)
        self.beam_length = .6*max(4.5, diagonal*1.25)
        dimensions = ' × '.join(map(str,volume.source.shape[::-1]))
        preview = ' × '.join(map(str,self.volume.shape[::-1]))
        spacing = ' × '.join(f'{value*1000:g}' for value in volume.spacing)
        source_spacing = ' × '.join(f'{value*1000:g}' for value in volume.source.spacing)
        self.state.update(beam_limit_um=self.beam_limit_um, stage_x_um=float(centre[0]*1000), stage_y_um=float(centre[1]*1000), angle=0.,
                          rotation_axis=legacy_axis(volume.path) if rotation_axis is None else rotation_axis, sample_settings_notice='',
                          contrast_low=self.contrast[0], contrast_high=self.contrast[1],
                          contrast_step=colour_mapping_step(self.contrast[1],self.contrast[0]),
                          data_notice='CT volume · no SWAXS data',
                          volume_summary=f'{source_name(volume.path)} · {dimensions} voxels · XYZ spacing {source_spacing} µm · preview {preview} at {spacing} µm')
        self.sync_volume_controls(volume)

    def apply_import_pixel_size(self):
        if self.state.volume_loading or self.volume_source is None:
            return
        try:
            # Validate the current controls before changing the dataset.
            view = self.capture_view()
            path = self.volume_source.path
            spacing = spacing_xyz([self.state[f'sample_voxel_{axis}'] for axis in 'xyz'])
            if np.allclose(spacing,self.volume_source.spacing*1000,rtol=1e-12,atol=0):
                self.state.sample_settings_notice = ''
                return True
            replace_import_pixel_size(path,spacing)
            source = VolumeSource(path)
            cached = self.loaded_volume
            scale,origin = source.geometry(source.images[cached.level])
            origin=origin+(np.array([s.start for s in cached.selection][::-1])*scale if cached.selection else 0)
            basis_spacing=(tuple(np.asarray(cached.refinement_spacing)*source.spacing/cached.source.spacing)
                           if cached.refinement_spacing is not None else None)
            volume = replace(cached,source=source,spacing=scale*cached.stride,origin=origin,refinement_spacing=basis_spacing)
            self._applying_pose = True
            try:
                self.state.sample_context = uuid.uuid4().hex
                self.set_volume_data(volume,rotation_axis=self.state.rotation_axis)
                for key,value in view.items():
                    if key in VIEW_FIELDS:
                        if key in ('stage_x_um','stage_y_um'):
                            value = float(np.clip(value,-self.beam_limit_um,self.beam_limit_um))
                        self.state[key] = value
                self.set_image_data()
                self.reset_camera()
            finally:
                self._applying_pose = False
            self.update_scene()
            self.persist_active()
            self.state.sample_settings_notice = ''
            return True
        except (OSError,ValueError,KeyError,TypeError) as error:
            self.state.sample_settings_notice = str(error)
            return False
        finally:
            self.state.flush()

    def close_sample_settings(self, visible=False):
        if visible:
            return
        success = not self.state.sample_pixel_size_editable or self.apply_import_pixel_size()
        if success:
            self.state.sample_name_draft=(self.project.sample(self.active_sample_id)['name']
                if self.project and self.active_sample_id else '')
            self.state.sample_settings_notice=''
        self.server.clear_state_client_cache('show_sample_settings')
        self.state.show_sample_settings = not success
        self.state.dirty('show_sample_settings')
        self.state.flush()

    def reset_contrast(self):
        self.state.update(contrast_low=self.contrast[0],contrast_high=self.contrast[1])

    def rotation_axis_changed(self, **_):
        if self._applying_pose:
            return
        axis = self.state.rotation_axis
        if axis not in ('x','y','z'):
            self.state.sample_settings_notice = 'Choose image axis X, Y or Z.'
            return
        self.state.sample_settings_notice = ''
        self.publish_registration_tags()
        self.update_scene()

    def volume_selection_changed(self, **_):
        if self.state.picker_mode in ('project_directory','saxs','project','relink'):
            return
        self.state.update(volume_voxel_x=1.,volume_voxel_y=1.,volume_voxel_z=1.,volume_voxel_linked=True,
                          volume_destination='',volume_prepared_path='')
        self._import_sample_id = uuid.uuid4().hex
        self.state.volume_import_mode = 'project'
        path = Path(self.state.volume_selection)
        self.state.update(volume_hdf5_datasets=[],volume_hdf5_dataset='',volume_hdf5_axes='zyx')
        if path.suffix.lower() in ('.tif','.tiff','.h5','.hdf5') and path.is_file():
            self.state.volume_destination = str(path.with_suffix('.ome.zarr'))
            try:
                if path.suffix.lower() in ('.h5','.hdf5'):
                    self.state.volume_hdf5_axes=hdf5_axes(path)
                    choices=hdf5_volumes(path)
                    self.state.volume_hdf5_datasets=choices
                    self.state.volume_hdf5_dataset=choices[0]['value'] if len(choices)==1 else ''
                    spacing=hdf5_spacing(path)
                else:
                    spacing = tiff_spacing(path)
                if spacing is not None:
                    self.state.update(**dict(zip(('volume_voxel_x','volume_voxel_y','volume_voxel_z'),(float(f'{value:.12g}') for value in spacing))))

            except (OSError,ValueError) as error:
                self.state.volume_error = str(error)
        self.set_import_destination()
        self.state.volume_prepared_path = self.state.volume_selection

    def cancel_volume_load(self):
        if self.state.picker_mode=='project_directory':
            self.finish_project_directory(choose=False)
            return
        if self.state.volume_loading:
            self._volume_cancel.set()
            self.state.volume_progress = 'Cancelling…'
        else:
            self.state.show_volume_picker = False

    def list_volume_directory(self):
        self._list_volume_directory(self.state.volume_directory)

    def configure_volume_filter(self):
        if self.state.picker_mode=='project':
            options=[dict(value='project.json',label='Projects (project.json)')]
        elif self.state.picker_mode=='relink':
            options=[dict(value='*.ome.zarr; *.zarr',label='Existing OME-Zarr CT images (folders)')]
        elif self.state.picker_mode=='saxs':
            options=[dict(value='*_eiger_integrated.h5',label='Integrated SWAXS (*_eiger_integrated.h5)')]
        else:
            options=[dict(value='*.tif; *.tiff; *.h5; *.hdf5',label='CT images (*.tif, *.tiff, *.h5, *.hdf5; OME-Zarr folders)'),
                     dict(value='*.tif; *.tiff',label='TIFF (*.tif, *.tiff)'),
                     dict(value='*.h5; *.hdf5',label='HDF5 (*.h5, *.hdf5)')]
        options += [dict(value='*',label='All files (*)'),dict(value='custom',label='Custom pattern…')]
        self.state.update(volume_filter_options=options,volume_filter_choice=options[0]['value'],volume_name_filter=options[0]['value'])

    def choose_volume_filter(self,value):
        self.state.volume_filter_choice=value
        if value!='custom':
            self.state.volume_name_filter=value

    def filter_volume_directory(self,**_):
        self.list_volume_directory()

    def _list_volume_directory(self, requested):
        try:
            directory, entries = directory_entries(requested,projects=self.state.picker_mode == 'project',
                                                   directories_only=self.state.picker_mode == 'project_directory',scattering=self.state.picker_mode == 'saxs',
                                                   all_files=True,name_filter=self.state.volume_name_filter or '*')
            self.state.update(volume_directory=str(directory), volume_entries=entries,
                              volume_selection='', volume_error='')
        except Exception as error:
            logging.getLogger(__name__).exception('Could not list directory %s', requested)
            self.state.volume_error = f'Cannot open directory "{requested}": {type(error).__name__}: {error}'

    def parent_volume_directory(self):
        self._list_volume_directory(Path(self.state.volume_directory).expanduser().parent)

    def open_selected_volume(self, path=None, navigate=False):
        if self.state.volume_loading:
            return
        if path is not None:
            self.state.volume_selection = path
            self.state.flush()
        task = getattr(self, "_volume_task", None)
        if task is None or task.done():
            self._volume_task = asyncio.create_task(self._load_selected_volume(navigate=navigate))

    async def _load_selected_volume(self, navigate=False):
        try:
            await self.load_volume_selection(navigate=navigate)
        except Exception as error:
            selected=self.state.volume_url if self.state.volume_url_mode and self.state.picker_mode in ('volume','relink') else self.state.volume_selection
            logging.getLogger(__name__).exception('Could not open selection %s', selected)
            self.state.volume_error = f'Cannot open "{selected}": {type(error).__name__}: {error}'
        finally:
            self.state.flush()

    def display_array_key(self):
        automatic=bool(self.state.detail_enabled or self.state.render_level=='auto')
        low,high=float(self.state.contrast_low),float(self.state.contrast_high)
        threshold=low+(high-low)*9000/65535
        return (id(self.volume),automatic,threshold if automatic else None)

    def set_image_data(self):
        key=self.display_array_key()
        loaded=getattr(self,'loaded_volume',None)
        if (key[1] and loaded is not None and loaded.values is self.volume and
                loaded.display_selection is not None and loaded.display_threshold==key[2]):
            selection=loaded.display_selection
        elif loaded is not None and loaded.values is self.volume and loaded.refined_from is not None:
            selection=tuple(slice(0,n) for n in self.volume.shape)
        else:
            selection=transparent_crop(self.volume,key[2]) if key[1] else tuple(slice(0,n) for n in self.volume.shape)
        values=np.ascontiguousarray(self.volume[selection])
        origin=self.origin+np.array([s.start for s in selection][::-1])*self.spacing
        image = vtk.vtkImageData()
        image.SetDimensions(*values.shape[::-1])
        image.SetSpacing(*np.broadcast_to(self.spacing,3))
        image.SetOrigin(*origin)
        image.GetPointData().SetScalars(numpy_to_vtk(values.ravel(), deep=False))
        self.mapper.SetInputData(image)
        self._display_array_key=key
        self._display_selection=selection
        self._display_values=values
        if not self.state.detail_enabled:
            spacing=np.broadcast_to(self.spacing,3)
            self._camera_data_bounds=np.column_stack([origin-spacing/2,origin+(np.array(values.shape[::-1])-.5)*spacing])
            self._camera_data_key=(id(self.render_source),key[2])
        current=loaded if loaded is not None and loaded.values is self.volume else None
        level=current.level if current is not None else 0
        stride=current.stride if current is not None else 1
        sampling=f' (subsampled ×{stride})' if stride>1 else ''
        self.state.render_display=f"{'×'.join(map(str,values.shape[::-1]))} L{level} voxels, {size_text(values.nbytes)}{sampling}"
        source=self.volume_source if self.volume_source is not None else self._empty_source
        self.sample.GetProperty().SetScalarOpacityUnitDistance(float(np.min(source.spacing)))

    def build_scene(self):
        mapper = vtk.vtkSmartVolumeMapper()
        self.mapper = mapper
        colors = vtk.vtkColorTransferFunction()
        self.colors = colors
        self.transfer = vtk.vtkPiecewiseFunction()
        prop = vtk.vtkVolumeProperty()
        prop.SetColor(colors)
        prop.SetScalarOpacity(self.transfer)
        prop.SetScalarOpacityUnitDistance(float(np.min(self.spacing)))
        prop.SetAmbient(.4)
        prop.SetDiffuse(.6)
        prop.SetInterpolationTypeToLinear()
        prop.ShadeOn()
        self.sample = vtk.vtkVolume()
        self.sample.SetMapper(mapper)
        self.sample.SetProperty(prop)
        install_volume_ray_correction(self.sample)
        self.set_image_data()
        self.renderer = vtk.vtkRenderer()
        self.renderer.SetUseDepthPeeling(True)
        self.renderer.SetUseDepthPeelingForVolumes(True)
        self.renderer.SetMaximumNumberOfPeels(100)
        self.renderer.SetOcclusionRatio(0.)
        self.renderer.SetBackground(.045,.06,.09)
        self.renderer.AddVolume(self.sample)
        # Cylinder's native axis is Y. Rotate its geometry into laboratory Z,
        # then scale along lab X/Y to give precisely the requested semi-axes.
        cylinder = vtk.vtkCylinderSource()
        cylinder.SetRadius(1)
        cylinder.SetHeight(4.5)
        cylinder.SetResolution(64)
        transform = vtk.vtkTransform()
        transform.RotateX(90)
        geometry = vtk.vtkTransformFilter()
        geometry.SetInputConnection(cylinder.GetOutputPort())
        geometry.SetTransform(transform)
        beam_mapper = vtk.vtkPolyDataMapper()
        geometry.Update()
        self.beam_geometry = vtk.vtkPolyData()
        # A screen-width core keeps the physical beam visible in station views.
        # It shares the surface actor's colours, depth and visibility.
        core=vtk.vtkLineSource();core.SetPoint1(0,0,-2.25);core.SetPoint2(0,0,2.25)
        combined=vtk.vtkAppendPolyData();combined.AddInputConnection(geometry.GetOutputPort())
        combined.AddInputConnection(core.GetOutputPort());combined.Update()
        self.beam_geometry.DeepCopy(combined.GetOutput())
        beam_mapper.SetInputData(self.beam_geometry)
        beam_mapper.SetColorModeToDirectScalars()
        beam_mapper.ScalarVisibilityOn()
        self.beam = vtk.vtkActor()
        self.beam.SetMapper(beam_mapper)
        self.beam.GetProperty().SetColor(.25,.9,1.)
        self.beam.GetProperty().SetOpacity(.4)
        self.beam.GetProperty().LightingOff()
        self.beam.GetProperty().SetLineWidth(1.5)
        self.renderer.AddActor(self.beam)
        self.update_beam_colors()
        axes = vtk.vtkAxesActor()
        self.axes = axes
        axes.SetTotalLength(.45,.45,.45)
        axes.AxisLabelsOff()
        axes.SetPosition(-1.3,-1.,-1.3)
        axes.VisibilityOff()
        self.renderer.AddActor(axes)
        self.build_beamline()
        self.window, self.render_selection = create_render_window(self.render_device)
        self.window.SetOffScreenRendering(1)
        self.window.SetAlphaBitPlanes(1)
        self.window.SetMultiSamples(0)
        self.window.SetSize(1000,600)
        self.window.AddRenderer(self.renderer)
        interactor = vtk.vtkRenderWindowInteractor()
        interactor.SetRenderWindow(self.window)
        self.camera_style=vtk.vtkInteractorStyleTrackballCamera()
        self.camera_style.AddObserver(vtk.vtkCommand.MouseMoveEvent,self.camera_mouse_move)
        self.camera_style.AddObserver(vtk.vtkCommand.MouseWheelForwardEvent,self.camera_mouse_wheel)
        self.camera_style.AddObserver(vtk.vtkCommand.MouseWheelBackwardEvent,self.camera_mouse_wheel)
        interactor.SetInteractorStyle(self.camera_style)
        interactor.Initialize()
        self.interactor = interactor
        self.build_crop_widget()
        self.reset_camera()
        self.renderer.AddObserver(vtk.vtkCommand.StartEvent,self.limit_zoom)
        self.renderer.AddObserver(vtk.vtkCommand.StartEvent,self.update_clipping_for_render)
        self.renderer.AddObserver(vtk.vtkCommand.StartEvent,self.sync_beamline)
        self.renderer.AddObserver(vtk.vtkCommand.StartEvent,self.detail_render_start)
        self.renderer.AddObserver(vtk.vtkCommand.StartEvent,self.begin_stereo_render,-1.)
        self.renderer.AddObserver(vtk.vtkCommand.EndEvent,self.end_stereo_render,1.)
        self.renderer.AddObserver(vtk.vtkCommand.EndEvent,self.camera_rendered)

    def set_axes_visibility(self, visible):
        visible = visible is True
        if bool(self.axes.GetVisibility()) != visible:
            self.axes.SetVisibility(visible)
            self.view.update()

    def update_beam_colors(self, *_):
        """Light at the -Z source, dark downstream (+Z), independent of camera."""
        points = self.beam_geometry.GetPoints()
        z = np.array([points.GetPoint(i)[2] for i in range(points.GetNumberOfPoints())])
        fraction = (z-z.min()) / max(float(np.ptp(z)), 1e-9)
        source, downstream = np.array([.35, 1., 1.]), np.array([.12, .22, .65])
        colors = np.uint8(255*((1-fraction[:, None])*source + fraction[:, None]*downstream))
        scalars = numpy_to_vtk(colors, deep=True, array_type=vtk.VTK_UNSIGNED_CHAR)
        scalars.SetName('Distance along beam')
        self.beam_geometry.GetPointData().SetScalars(scalars)

    def scene_bounds(self):
        sample = self.visible_crop_bounds() if self.state.detail_enabled else self.sample.GetBounds()
        beam = self.beam.GetBounds()
        boxes=[sample,beam]
        if self.state.beamline_visible:boxes.append(self.beamline.bounds)
        return tuple((min if i%2==0 else max)(bounds[i] for bounds in boxes) for i in range(6))

    def reset_camera(self, beam_view=False, *, render=True):
        self._beamline_scope='sample'
        cam = self.renderer.GetActiveCamera()
        cam.SetParallelProjection(bool(beam_view))
        cam.SetPosition(*( (0,0,8) if beam_view else ((-4,3,3) if self.state.beamline_visible else (-4,-6,3)) ))
        cam.SetFocalPoint(0,0,0)
        cam.SetViewUp(0,1,0)
        centre=self.visible_crop_centre()
        points=self.camera_sample_points()
        relative=points-centre
        # A sample-centred sphere keeps the visible sample inside the window
        # throughout arbitrary camera orbits, without including the beam.
        radius=max(1e-6,float(np.linalg.norm(relative,axis=1).max()))
        aspect=max(1e-6,self.renderer.GetTiledAspectRatio())
        normal=np.asarray(cam.GetPosition())-cam.GetFocalPoint()
        normal=normal/np.linalg.norm(normal)
        cam.SetFocalPoint(*centre)
        cam.SetViewAngle(30.)
        padding=1.08
        if beam_view:
            cam.SetParallelScale(padding*radius/min(1.,aspect))
            distance=2*radius
        else:
            vertical=math.radians(cam.GetViewAngle()/2)
            horizontal=math.atan(math.tan(vertical)*aspect)
            distance=padding*radius/math.sin(min(vertical,horizontal))
        cam.SetPosition(*(centre+normal*distance))
        self.zoom_out_limit = 4*self.camera_view_span()
        if self.state.beamline_visible:
            self._beamline_sample_zoom=self.zoom_out_limit
            self.zoom_out_limit=max(self.zoom_out_limit,16000.)
        self.reset_clipping_range()
        self.sync_camera_angle()
        if render and hasattr(self,'view'):
            self.view.update()

    def camera_view_span(self):
        """Vertical extent at the focal plane, in sample coordinates."""
        camera = self.renderer.GetActiveCamera()
        if camera.GetParallelProjection():
            return 2*camera.GetParallelScale()
        return 2*camera.GetDistance()*math.tan(math.radians(camera.GetViewAngle()/2))

    def limit_zoom(self, *_):
        # Also constrain restored/programmatically changed cameras. Native input
        # is clamped before applying its transform in CameraControls.zoom_camera.
        minimum,maximum,min_distance=self.zoom_limits()
        camera=self.renderer.GetActiveCamera()
        # Use the camera's own span here: crop/depth edits can change target
        # depth without changing the view, and must not themselves cause zoom.
        span=self.camera_view_span()
        if (camera.GetDistance()<min_distance*(1-1e-9)
                or span<minimum*(1-1e-9) or span>maximum*(1+1e-9)):
            self.zoom_camera(1.,dolly=False)
        self.sync_stereo_camera()

    def parameters(self):
        specs = {'stage_x_um':(-self.beam_limit_um,self.beam_limit_um), 'stage_y_um':(-self.beam_limit_um,self.beam_limit_um),
                 'radius_x':(10,500), 'radius_y':(10,500),
                 'angle':(-180,180), 'opacity':(0.,1.)}
        result = {}
        for name,(lo,hi) in specs.items():
            try:
                value = float(self.state[name])
            except (TypeError,ValueError):
                return None
            if not math.isfinite(value) or not lo <= value <= hi:
                return None
            result[name] = value/1000 if name in ("stage_x_um", "stage_y_um", "radius_x", "radius_y") else value
        return result

    def sync_beam_geometry(self,parameters=None):
        context=self.state.beamline_level!='sample'
        self.beam.SetVisibility(bool(self.state.beam_visible and
            (context or (self.state.has_sample and self.state.saxs_available))))
        p=parameters or self.parameters()
        if p is None:return
        low,high=-self.beam_length/2,self.beam_length/2
        if context:
            bounds=self.beamline.bounds
            low=min(low,bounds[4]);high=max(high,bounds[5])
        self.beam.SetPosition(0,0,(low+high)/2)
        self.beam.SetScale(p['radius_x'],p['radius_y'],(high-low)/4.5)

    def beam_visibility_changed(self, **_):
        if hasattr(self,'beam'):
            self.sync_beam_geometry()
            self.view.update()

    def update_scene(self, **_):
        self.sync_crop_axes()
        self.sample.SetVisibility(bool(self.state.has_sample and self.state.has_volume))
        self.sync_beam_geometry()
        if self._applying_pose or self.state.volume_loading or not self.state.has_sample:
            return
        p = self.parameters()
        if p is None:
            self.state.status = 'Enter a number within the displayed limits.'
            return
        self.state.status = 'Ready'
        matrix = vtk.vtkMatrix4x4()
        transform = self.sample_pose_matrix(p['angle'])
        for row in range(4):
            for column in range(4):
                matrix.SetElement(row,column,float(transform[row,column]))
        self.sample.SetUserMatrix(matrix)
        self.sync_stage_geometry()
        self.sync_beam_geometry(p)
        self.update_beam_colors()
        self.update_crop_widget()
        try:
            low, high = float(self.state.contrast_low), float(self.state.contrast_high)
            if not (math.isfinite(low) and math.isfinite(high) and high > low):
                raise ValueError()
        except (TypeError, ValueError):
            self.state.status = 'Contrast maximum must exceed minimum; both must be finite numbers.'
            return
        self.state.contrast_step=colour_mapping_step(high,low)
        previous=getattr(self,'_display_array_key',None)
        if self.display_array_key()!=previous:
            self.set_image_data()
        if previous is not None and previous[2]!=self.display_array_key()[2]:
            self.refresh_content_mapping()
        self.transfer.RemoveAllPoints()
        scalar = lambda value: low+(high-low)*value/65535
        self.colors.RemoveAllPoints()
        for value,color in [(0,(.05,.08,.12)),(10000,(.35,.45,.60)),(24000,(.80,.65,.38)),(50000,(1.,.92,.72))]:
            self.colors.AddRGBPoint(scalar(value),*color)
        for value, alpha in [(0,0),(9000,0),(18000,.025),(35000,.12),(65535,.4)]:
            self.transfer.AddPoint(scalar(value),alpha*p['opacity'])
        self.reset_clipping_range()
        self.view.update()
        self.schedule_project_save()
        if self._saxs_config is not None and not self.dragging_beam and not self.dragging_controls:
            self.saxs_from_pose()

    def update_plots(self, **_):
        if not hasattr(self,'signal'):
            return
        q,phi,cake,iq = self.signal
        if not hasattr(self,'curve_figure'):
            common = dict(template='plotly_dark', paper_bgcolor='#101722',
                          plot_bgcolor='#101722', margin=dict(l=52,r=12,t=8,b=32),
                          font=dict(family='sans-serif',size=14), autosize=True,
                          uirevision='preserve-user-zoom')
            self.curve_figure = go.Figure(go.Scatter(mode='lines',line=dict(color='#67deeb',width=2)))
            self.curve_figure.update_layout(**common,xaxis_title='q',yaxis_title='I(q)')
            self.cake_figure = go.Figure(go.Heatmap(colorscale='Magma',
                colorbar=dict(title=dict(text='log₁₀ I<br>(stored)',side='top'),thickness=14,
                              x=1.02,xanchor='left',y=0,yanchor='bottom',len=.62,xpad=2,ypad=0),
                hoverongaps=False,connectgaps=False,zsmooth=False,
                hovertemplate='q=%{x:.3f}<br>φ=%{y:.0f}°<br>I=%{customdata:.5g}<br>log₁₀ I=%{z:.2f}<extra></extra>'))
            # Categorical overlays keep missing coverage and measured zero
            # distinct even though neither has a finite logarithm.
            for label,description,color in [('No data','No data','#84909f'),('Zero','Zero intensity','#46c9ca'),
                                            ('Negative','Negative intensity','#5494ef')]:
                self.cake_figure.add_trace(go.Heatmap(name=label,
                    colorscale=[[0,color],[1,color]],zmin=0,zmax=1,
                    showscale=False,showlegend=False,hoverongaps=False,
                    connectgaps=False,zsmooth=False,
                    hovertemplate='q=%{x:.3f}<br>φ=%{y:.0f}°<br>'+description+'<extra></extra>'))
            self.cake_figure.update_layout(**common,xaxis_title='q',yaxis_title='φ (degrees)')
            for figure in (self.curve_figure,self.cake_figure):
                figure.update_xaxes(title_standoff=2)
                figure.update_yaxes(title_standoff=4)
            self.cake_figure.update_layout(margin_r=108,
                legend=dict(orientation='v',x=1.02,xanchor='left',y=1,yanchor='top',
                            tracegroupgap=0,font_size=14))
        # Keep dense arrays as NumPy arrays: Plotly encodes them as typed binary
        # buffers instead of recursively validating/serializing Python lists.
        curve = self.curve_figure.data[0]
        curve.x,curve.y = q,iq
        heat = self.cake_figure.data[0]
        log_cake=np.full(cake.shape,np.nan,dtype=float)
        np.log10(cake,out=log_cake,where=np.isfinite(cake) & (cake>0))
        heat.x,heat.y,heat.z = q,phi,log_cake
        heat.customdata=cake
        measured=self.signal_kind=='measured'
        classes=(~np.isfinite(cake),np.isfinite(cake) & (cake==0),
                 np.isfinite(cake) & (cake<0))
        for trace,mask in zip(self.cake_figure.data[1:],classes):
            trace.x,trace.y=q,phi
            trace.z=np.where(mask,1.,np.nan).astype(np.float32)
            trace.showlegend=measured and (trace.name!='Negative' or bool(mask.any()))
        q_unit=(self.saxs_scans[self.state.saxs_scan].q_unit if self.saxs_scans else 'unknown units') if measured else ''
        q_unit=re.sub('angstrom','Å',q_unit,flags=re.IGNORECASE)
        self.curve_figure.layout.xaxis.title.text=f'q ({q_unit})' if q_unit else 'q'
        self.cake_figure.layout.xaxis.title.text=f'q ({q_unit})' if q_unit else 'q'
        self.curve_figure.layout.yaxis.title.text='I(q) (stored units)' if measured else 'I(q)'
        heat.zauto=True
        heat.zmin=None
        heat.zmax=None
        annotations=[] if measured else [dict(text='No SWAXS data loaded',xref='paper',yref='paper',x=.5,y=.5,showarrow=False)]
        self.curve_figure.layout.annotations=annotations
        self.cake_figure.layout.annotations=annotations
        self.curve_figure.layout.yaxis.type = 'log' if self.state.log_iq else 'linear'
        self.update_comparison_traces()
        self.mark_swaxs_band()
        self.curve.update(self.curve_figure)
        self.cake.update(self.cake_figure)

    @staticmethod
    def wrap_angle(value):
        return value if -180 <= value <= 180 else (value+180)%360-180

    def receive_pose(self, values, finished=True, context=None):
        """Apply the latest coordinated controls as one validated scene update."""
        if self.state.volume_loading or (context is not None and context != self.state.sample_context):
            return
        pose = {}
        for field,value in values.items():
            if field not in ('stage_x_um','stage_y_um','angle'):
                return
            try:
                value = float(value)
            except (TypeError,ValueError):
                return
            if not math.isfinite(value):
                return
            if field == 'angle':
                value = self.wrap_angle(value)
            elif not -self.beam_limit_um <= value <= self.beam_limit_um:
                return
            pose[field] = value
        self.dragging_controls = not finished
        self._applying_pose = True
        try:
            with self.state:
                for field,value in pose.items():
                    self.state[field] = value
        finally:
            self._applying_pose = False
        self.update_scene()

    def receive_beam_position(self, x, y, finished, shortcut=False, context=None):
        # Browser awaits this RPC before sending another; intermediate positions
        # replace one pending slot in beam.js. Final release always refreshes SWAXS.
        if self.state.volume_loading or (context is not None and context != self.state.sample_context):
            return
        if not shortcut:
            return
        if not self.dragging_beam:
            self._beam_drag_origin=((float(self.state.stage_x_um),float(self.state.stage_y_um)) if self._saxs_config else (0.,0.))
        self.dragging_beam = not finished
        self.drag_beam(x, y)
        if finished:
            del self._beam_drag_origin
            self.update_scene()

    def drag_beam(self, x, y, buttons=1):
        if not (int(buttons)&1):
            return
        width,height = self.window.GetSize()
        points=[]
        for depth in (0,1):
            self.renderer.SetDisplayPoint(float(x)*width,(1-float(y))*height,depth)
            self.renderer.DisplayToWorld()
            world = np.array(self.renderer.GetWorldPoint())
            points.append(world[:3]/world[3])
        direction = points[1]-points[0]
        if abs(direction[2]) < 1e-8:
            self.state.status = 'Use Beam view to position the beam from this camera angle.'
            return
        point = points[0]-points[0][2]/direction[2]*direction
        origin=getattr(self,'_beam_drag_origin',(float(self.state.stage_x_um),float(self.state.stage_y_um))) if self._saxs_config else (0.,0.)
        with self.state:
            self.state.stage_x_um = round(float(np.clip(origin[0]-point[0]*1000,-self.beam_limit_um,self.beam_limit_um)),1)
            self.state.stage_y_um = round(float(np.clip(origin[1]-point[1]*1000,-self.beam_limit_um,self.beam_limit_um)),1)



def main():
    import argparse
    import sys
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument('--project',type=Path,help='Open a TomoSWAXS project file or directory')
    parser.add_argument('--volume',help='Add an OME-Zarr directory or HTTP(S) URL to --project')
    parser.add_argument('--import-tiff',type=Path,help='Import TIFF into OME-Zarr and add to --project, or use --import-only')
    parser.add_argument('--output',type=Path,help='New OME-Zarr import destination')
    parser.add_argument('--import-only',action='store_true',help='Finish after conversion without starting the viewer')
    parser.add_argument('--voxel-size-um',type=float,nargs='+',help='Explicit TIFF voxel spacing: one value or X Y Z, in µm')
    parser.add_argument('--preview-mib',type=float,default=DEFAULT_PREVIEW_MIB,help=f'Maximum loaded voxel array size in MiB (default: {DEFAULT_PREVIEW_MIB})')
    parser.add_argument('--data-dir',type=Path,help='Initial directory for the GUI file selector')
    parser.add_argument('--render-device',default='auto',help='Graphics selection: auto (default), system, or egl:N')
    parser.add_argument('--beamline-model',type=Path,help='Prepared beamline model.json; defaults to data/3dmodel/formax-reduced/model.json when available')
    args, remaining = parser.parse_known_args()
    if '-h' in remaining or '--help' in remaining:
        parser.print_help()
        return
    sys.argv[1:] = remaining
    try:
        device_option(args.render_device)
        if not math.isfinite(args.preview_mib) or args.preview_mib < 1:
            raise ValueError('Voxel array size limit must be at least 1 MiB.')
        if args.import_only and not args.import_tiff:
            raise ValueError('--import-only requires --import-tiff.')
        if (args.volume or args.import_tiff) and not args.project and not args.import_only:
            raise ValueError('Opening sample data requires --project. Conversion alone can use --import-only.')
        if args.project:Project.load(args.project)
        path = source_location(args.volume) if args.volume else None
        if args.import_tiff:
            if path is not None or args.output is None:
                raise ValueError('--import-tiff requires --output and is separate from --volume.')
            path = import_tiff(args.import_tiff,args.output,args.voxel_size_um,
                               progress=lambda text: print(text,flush=True))
            if args.import_only:
                return
        if path and not is_http_url(path) and path.suffix.lower() in ('.tif','.tiff'):
            raise ValueError('Import TIFF using --import-tiff FILE --output DESTINATION, or the GUI selector.')
    except (OSError, ValueError) as error:
        parser.error(str(error))
    from .beamline.mesh import default_beamline_model
    model=args.beamline_model or default_beamline_model(args.data_dir)
    app = Demo(data_directory=args.data_dir,preview_mib=args.preview_mib,
               restore_project=not (args.project or path),render_device=args.render_device,beamline_model=model)
    from .rendering import renderer_name
    print(f'Graphics: {renderer_name(app.window)} ({app.window.GetClassName()}, {app.render_selection["device"]})',flush=True)
    if args.project:
        async def open_startup():
            await app.open_project_path(args.project,activate=path is None)
            if app.project and path is not None:await app.load_sample(path,app.project)
        asyncio.run(open_startup())
        if app.project is None:
            parser.error(app.state.project_error)
        if path is not None and app.state.volume_error:parser.error(app.state.volume_error)
    app.server.start(host='127.0.0.1')


if __name__ == '__main__':
    main()
