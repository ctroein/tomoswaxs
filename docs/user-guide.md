# TomoSWAXS user guide

TomoSWAXS lets you explore a sample’s 3D CT image alongside its SWAXS measurements.

The interface reopens the last project used in this browser when it is available.
Recent projects appear in the Project menu. Closing a project clears automatic
reopening while keeping it in the recent list. If a project is unavailable, the
interface shows the error so you can choose another project.
A **sample** brings those datasets together. A **project** groups samples and
remembers how you were viewing each one.

This guide covers the web interface. For installation and starting the
application, see the [installation guide](installation.md).

## Begin with a project

The welcome screen offers **New project…**, **Open project…** and recent projects.
A project groups your samples and saves their viewing settings. In an empty
project, choose **Open sample…** to add the first sample.

If a sample is already open, you can begin [exploring it](#explore-the-sample).
To return to saved work, choose **Project → Open project** and select the project
directory or its `project.json` file. The **Sample** menu lists its samples, with the current sample checked.
Its name is also shown beside the menu.

For new work, create a project through **Project → New project**, choosing a
folder and entering a project name. The name is independent of the folder name.
Then use **Sample → Open sample…** to add your CT image. Supported inputs
are OME-Zarr images, HDF5 volumes and [3D TIFF files](#open-and-import-ct-volumes). Scattering
measurements are attached [separately](#browse-measured-swaxs).

To rename an existing project or sample, edit **Name** in its settings and press
**Rename**. Closing the dialog discards unconfirmed name edits. Recent projects
use the saved project name.

The file chooser shows files on the computer running TomoSWAXS. When you access
a remotely hosted application, your data must be accessible on that computer.
The chooser retains symlink paths while you navigate. **Filter** lists names and
patterns together, such as **Projects (project.json)** or **TIFF (*.tif, *.tiff)**.
Opening a project, CT image or SWAXS scan selects the corresponding filter.
Choose **All files (*)** to show other files, or **Custom pattern…** to enter a
pattern such as `recon*`. Separate multiple custom patterns with semicolons.
Directories remain visible for navigation.


## Explore the sample

The **Scene** menu selects one of three levels. **Sample**, the default,
shows the CT sample and its measured beam. **Sample surroundings** adds nearby detectors,
a short tube section and a schematic motor stack. **Endstation** shows the
complete endstation model. Selecting a level fits the camera to it; drag to look around
and scroll to zoom. The selected level stays fixed as you navigate.
The sample position and motor stack are provisional while we await the
motor-stage CAD. **Component labels** switches machinery labels on and off.
Projects and saved views remember the level and label setting.
You can explore the machinery before opening data.
For installations using the downloadable model, the first equipment view fetches
it on the computer running TomoSWAXS. A progress dialog offers **Cancel**, or
**Retry** if the download fails. The installed model is reused on later runs.
**Saved views → Default camera** returns to a view fitted to the CT sample.

The **µCT volume** panel shows the sample, with a beam when SWAXS data are attached.
Click and drag to turn the view, scroll to zoom, and hold Shift while dragging
to pan. Ctrl-drag rolls the sample view; Shift+Ctrl-drag zooms. With beamline
equipment visible, orbiting keeps laboratory Y upright and stops before flipping
over. Sample surroundings and Endstation centre on the sample, so zooming in
approaches it. These gestures change
your viewpoint. Turning the view or playing camera rotation keeps the selected
scattering measurement.

Wheel zoom and drag zoom approach the same crop/slab centre used for rotation,
keeping that point at its current screen position. Magnification is limited to
about four screen pixels per finest-level voxel; very small crops can still fill
the view.

**Beam view** stops camera playback and sets an orthographic camera view along the beam.
This is useful for choosing where it passes through the sample.
Default camera and Beam view fit the visible sample with room for an orbit,
centred on the selected crop. The beam does not determine the zoom and may
extend outside the window.
The help button in the volume panel’s header provides a
reminder of the mouse controls.

Use **Opacity** to see through the sample. The **Colour mapping** minimum and
maximum set the intensity interval mapped to the display’s colour and opacity
range. The arrow step follows the scale of the upper value. **Reset** beside
these values restores the initial limits for that sample.

### Turn the camera and select a measurement

**Camera angle** turns the viewpoint around the visible cropped region. Angles
wrap around at ±180°. The play button starts continuous camera rotation; the
same button pauses it. The adjustments button beside it sets the update
frequency and angular step, and shows the resulting time per revolution.

Choose the beam position and sample rotation in **SWAXS measurements** to browse
the acquired data. The X chooser selects specimen-relative or motor coordinates in µm. **Scan / Y** identifies the acquired motor Y setting.
Changing rotation keeps the same X measurement column.
The beam stays fixed in the laboratory while the sample stage translates and rotates.
You can also hold **Alt+Shift** and drag with the left mouse button in the volume
to bring a sample position into the beam. The plots select the nearest acquired
measurement. The beam colour fades from light at the origin to dark downstream.

In **SWAXS measurements**, **Show beam** controls beam visibility. This choice is remembered in the browser.
**Beam size → Radius (µm)** sets the displayed beam’s horizontal and vertical
radii.

### Return to a useful view

**Saved views → Save current view…** records the beam position, sample angle and
camera view together. Selecting a saved name restores that combination and
pauses rotation. Saved views belong to the sample and are retained in its
project. **Saved views → Default camera** restores the initial viewpoint.

## Read the SWAXS panels

**SWAXS 1D** shows intensity I(q) against scattering coordinate q. **SWAXS cake**
shows intensity against q and azimuth φ. With measured data attached, both plots
come from the same selected measurement; I(q) is the supplied integrated curve.
Grey cake bins indicate missing data, including regions without detector
coverage. Turquoise indicates measured zero intensity. The legend and hover
labels identify these colours. The key is stacked above the colour scale (beside it in short panels);
“Zero” means zero intensity. Negative intensities, if present, appear blue.
The q axis uses the units recorded in the file.

**Log I** changes the curve’s intensity axis to a logarithmic scale. The cake
uses logarithmic colours and an automatic colour range.
Use the plot toolbar to zoom; double-click a plot to restore
its axis ranges.

The pin icon in the **SWAXS 1D** tab header keeps the displayed I(q) curve for
comparison as you browse other measurements. **Curves** opens visibility and
removal controls, including a checkbox for the current curve and **Show legend**.
These visibility choices also apply to exported plots. Pin labels identify acquired motor
X/Y and rotation; the X value is labelled swaxs_x. The Curves table gives
coordinates with up to four decimal places; hover a row for its source and motor readings.
The legend moves beside the axes in a low, wide panel and above them in a taller
panel, allowing for the label widths and chosen plot font size.
Pins are kept for the current session and cleared when another sample is opened.

Open **View → Tabs → SWAXS q-band map** to show band intensity against X
and scan rotation for the selected **Scan / Y**. Enter the q range above the map;
the shaded band in SWAXS 1D shows that same range. Map colours represent
∫ I(q) dq from the stored curves. Missing q intervals are excluded; hover shows
the fraction of the band with data. Blank cells have no covered interval.
Click a map cell to select its measurement in both SWAXS plots and the 3D view.
The outlined marker follows the current measurement. The X selector offers
**relative to sample**, the beam's sideways offset from the specimen-centre
reference, and **swaxs_x**, the nominal acquisition motor setting. The relative scale accounts for that reference's motion during rotation.
The q spinboxes step by 0.01. The lower limit is the first q bin with positive
normalization coverage in the selected scan. Entered limits outside the available
range are clipped to that range. Display precision follows
the q spacing in the data.

Choose **SWAXS**, **CT** or **Both** to compare the q-band map with CT projections.
CT shows the raw CT intensity integrated along each acquired beam path, using a
coarse full-volume overview and the sample’s registration. The zoom button limits X to the interval covered by both datasets at every
angle. Press it again to return to the full range; it works in all three modes.
Both combines green SWAXS with
magenta CT; bright overlap tends towards white. Each channel uses a separate
intensity range held constant across the map. Grey checkerboard cells mark missing data.
Hover shows both scalar values, and clicking selects the acquired measurement.
The q-band controls are disabled while displaying CT alone.

The plots remain empty until scattering data are attached. **Sample → Sample settings**
identifies the current data sources.

## Browse measured SWAXS

Choose **Sample → Load SWAXS scans…**.
Files are added to the sample's existing scans, so you can load them one at a
time. Selecting an already loaded file keeps a single entry. **Sample settings →
Data sources** lists the attached scan and metadata files.
Use **Remove** beside a scan in that table to remove it from the sample, together
with its metadata reference. The files remain on disk. Removing the selected
scan selects a remaining scan; removing the last leaves the CT sample open.
Select an integrated `scan-XXXX_eiger_integrated.h5` file, or choose **Load scans
in this directory** to attach the scans together. The corresponding motor
metadata must be in `Metadata/scan-XXXX.h5` beside the integrated files. The
reader supports integrated data from ForMAX X/rotation mesh scans.

The **SWAXS measurements** panel is below **Crop and resolution** on the right. Select a
scan under **Scan / Y**, then choose X and rotation with the list spinboxes or
sliders. The up/down arrow keys and the small arrows on the right of each field
step between acquired values. X defaults to **relative to sample**;
its chooser also offers **swaxs_x**. Changing the scale
preserves the selected measurement. In the relative scale, changing rotation
selects the acquired path nearest the last requested X. The target is retained
when it falls outside the scanned range. In the motor scale, rotation keeps the
acquired X column. In the relative scale,
a typed X selects the nearest acquired path; entering zero selects the path
nearest the chosen origin.
Typed
values are accepted only when present in the selected scan. Both plots follow
the selection. **Measurement details** contains the original motor readbacks.

Selecting a measurement translates the sample assembly to its acquired position
and rotates it about the stage’s Y axis. The beam stays aligned with the
beamline equipment.
**Measurement details** flags discrepant rotation readbacks. Y may come from a
start-of-scan snapshot, as indicated there.

### Compare a SWAXS reconstruction with CT

Open **View → Tabs → SWAXS tomography**. It reconstructs a scattering-strength
cross-section from the X/rotation scan selected under **Scan / Y**. Changing
**q band** selects which scattering contributes to the image. Start with a
low-q band when comparing the sample shape; different bands can emphasize
different internal structures.

Choose **SWAXS**, **CT** or **Overlay**. The CT view shows the registered full
section at the selected Y and uses the main Colour mapping values. In Overlay,
CT is cyan over the scattering image. Both images share physical coordinates
and scale. The displayed beam path follows the selected X and rotation.
The panel's **Show beam** checkbox controls that overlay; the arrow near its
incoming end indicates beam travel. The reconstruction remains in sample
coordinates while the path turns.

This scalar reconstruction is useful for checking registration. Orientation-
dependent scattering and background can change its contrast and outline.
Reconstruction runs in the background when q limits or the selected Y change;
changing X or rotation updates the beam path. The q limits and display choice
are saved with the sample. The panel supports the shared image export and
pop-out controls.

### Relate measurements to the CT image

**CT registration** stores the relationship between the CT and acquired
measurements with the sample. **swaxs_x** shows the absolute acquisition motor
setting, rather than a coordinate inside the CT. Measurement details contains
recorded motor readbacks.

Hover over a registration control for its source: **File**, **Estimated** or
**Supplied**. File sources include the filename and data path. Edited controls
also show their original value. **Restore originals**
restores the recorded starting values for the whole registration, including the
input-axis assignment. These originals are saved with the sample.

Choose **Adjust registration…** to estimate a shared X offset and rotation-axis
X/Z adjustment from the CT and measured SWAXS profiles. Select the scans and a q
range to compare. **Smoothing σ** sets the physical comparison scale; **Search ±**
limits changes from the current values. Y and relative orientation remain fixed
in this adjustment. For a scan with too little angular coverage to locate the
axis, select the beam X offset alone.

**Estimate** produces a proposal for review. The dialog shows current/proposed
values, comparison overlays and profile correlations. The overlays share the X
interval covered by CT and SWAXS at every angle. Held-out scores use
alternate angles omitted from fitting. Choose the preview scan to
inspect the agreement. **Apply proposal** accepts the result; **Close** leaves
the current registration in place. Applied estimates and their settings are
saved with the sample, and **Restore originals** remains available.

The common sample coordinates follow the CT, with Y along the rotation axis.
**Rotation axis in CT** specifies that axis's X/Z location in the centred,
axis-assigned CT image, in µm. **Sample → stage at motor zero** and the reflection
setting describe the CT's orientation relative to the acquisition stages.
**Sample Y from image** corrects the stored image-axis assignment.
**Specimen centre in CT** is the fixed estimated centre used for sample-relative
X. It is saved with the sample. Camera orbit follows the crop/slab centre;
cropping and camera movement leave the specimen-centre reference unchanged.

**ForMAX motor stack** uses motor differences from the CT reference, the camera
beam-centre shift and the beam reference correction. Fine-stage differences
rotate with the sample. **Motor differences from CT reference** uses constant
transverse factors; **Manual scan origin** supplies an explicit motor reference.
The reference correction adjusts where the beam crosses the stage coordinate
system. A registration notice identifies unresolved alignment.

The SWAXS tomography and its CT overlay share sample coordinates. In equipment
views, the sample is placed within the laboratory and the beam remains fixed.

## See detail in a large image

**Crop** chooses the part of the CT image to display. X/Y/Z follow the sample's
axis assignment in its zero-rotation laboratory orientation: Y is vertical and
Z follows the beam. The crop rotates with the sample.
**Units** switches the fields between voxels and µm. Physical values describe
voxel boundaries along those axes; edits snap to the nearest voxel boundary.
Switching units preserves the crop.
The end index is exclusive: X from 40 to 120 selects 80 voxels. Use the paired
slider handles or enable **3D handles** to adjust the box in the volume view.
**Copy coordinates** copies slices in the stored OME-Zarr array's ZYX order.

Choose **Automatic** under **OME-Zarr level** to concentrate the loaded data on
the current view. Zooming in can then reveal finer OME-Zarr levels. Manual Crop remains the
outer boundary. Existing detail stays visible during movement; newly exposed
regions load progressively from coarse to fine.

**Slice thickness** controls the slab thickness at either a fixed OME-Zarr level or with
Automatic. With Automatic, the slab also determines the region used to load
finer data. Thickness is a physical distance in µm, set with the slider or numeric
field, and stays fixed when zooming. The slider's right endpoint, **Full**, includes
the entire manual crop along the viewing direction. At Full thickness, Slice position
moves the 2D slice, with its controls available while that panel is visible.
**Slice position** runs from the near edge (−100%) to the far edge (+100%) of
the XYZ crop along the viewing direction. The arrows-to-middle button returns to its midpoint, 0%. Empty space inside the crop remains part of this range.
The eye button opens or closes **Slice**.
With a live slice, the slab turns with the camera and reveals different sections.
The camera orbits about the crop centre.
Use **Freeze region** to hold the slab's position, thickness and orientation on
the sample and examine that same material from other directions. **Unfreeze region** resumes following the
camera. While frozen, the orbit centre is the centre of the crop–slab intersection,
or the crop centre if that intersection is empty.

The depth diagram is a side projection of the crop outline and the coloured slice
region, with near on the left and far on the right. Up follows the camera's up
direction, and the scale stays fixed while orbiting or zooming. A subdued coarse
silhouette indicates where the object lies within the crop. The dot marks the orbit centre.
A dashed line marks the 2D section plane while the Slice panel is open.
With stereo clipping, an orange cutoff marks the excluded foreground. It continues
to follow the camera while the user slice is frozen, and can cut an oblique slice
at an angle. Hover over the orange cutoff or **Stereo clip** in the legend for
the near-plane distance.

Open **View → Tabs → Slice** for a 2D section through the middle of
the slab. Dock it beside the volume or open it in a separate window using its
tab icon. The section follows the slab's position and orientation. Freeze region
holds both on the sample. Changing Slice thickness changes the slab thickness while
keeping its centre plane. The section reads OME-Zarr independently, selecting
its resolution from its own zoom and panel size. Its tab shows the source level;
L0 is full resolution. While finer data loads, a preview of the requested plane
appears from the volume already in memory, or from a coarse OME-Zarr level. The
tab marks this as a preview. It shares the volume's colour mapping and interpolates
between voxels for oblique planes.

The section has its own framing, anchored at the projected centre of the XYZ
crop. Its scale stays steady while the sample view rotates. The initial scale
frames the section when a sample or a new crop is selected; resizing the panel
adjusts that reference framing. Scroll to zoom up to four screen pixels per
finest-level voxel. When zoomed in, drag with the left or middle mouse button to
pan. Zooming all the way out returns to the reference scale and crop-centre
anchor. Fine detail is retained during panning; newly exposed areas load as needed.


**OME-Zarr level** chooses how much image detail to load. OME-Zarr images can contain
several resolutions: level 0 is full resolution, and higher levels contain
progressively fewer voxels. **Automatic** adapts the resolution to the visible region within the
**Voxel array limit (MiB)**. Zooming in can therefore reveal finer detail.

The size limit is the memory occupied by the loaded voxel array. Total
application memory also includes cached image chunks, rendering and temporary
arrays during loading. **Rendered**
reports the resolution actually being displayed, including any further
subsampling needed to fit the limit.

Changing resolution preserves the crop’s physical region. Cropping and depth
changes keep the camera still. A live slice or Full thickness uses the crop centre for rotation. A frozen slice
uses the centre of its intersection with the crop, falling back to the crop
centre when that intersection is empty. Panning changes the framing.
Choose **Saved views → Default camera** to recentre and fit the crop. The project
remembers crop, resolution, Automatic, depth and frozen-region settings per sample.

## Open and import CT volumes

A scalar 3D OME-Zarr image opens directly through **Sample → Open sample…**.
The reader expects ZYX array order and physical X/Y/Z pixel sizes in its metadata. TIFF and HDF5 inputs must first be
converted to an OME-Zarr image; the import dialog asks where to save it. Within a
project, the destination defaults to its data folder. For an external destination,
use the folder button to choose the directory and edit the destination name as
needed. Conversion preserves
the source file and produces an image you can reopen without converting again.
Progress identifies the resolution level being written and the total number of
levels. The first is full resolution; subsequent levels are progressively coarser.

For an image hosted online, choose **URL** in **Sample → Open sample…**, paste the HTTP or
HTTPS address of the OME-Zarr image and click **Open**. Crop, fixed resolution
levels and Automatic work with the hosted image. An active project remembers its URL. The
machine running TomoSWAXS must be able to reach that address.

For hdf5-zarr-server, use the OME-Zarr image URL returned when the data service
opens a file. Keep that service running while viewing. If a service restart
changes the URL, use **Locate CT image…** in Project settings to replace it.

Check **Pixel size (µm)** before importing. Supported TIFF pixel-size metadata
supply the values when available; otherwise the fields start at 1 µm. Enter the
sizes for X, Y and Z. **Preserve XYZ ratio** changes the values proportionally
when you edit one; clear it to enter each size independently.

### Import an HDF5 volume

Select the HDF5 file through **Sample → Open sample…**. **Dataset** lists its
numeric 3D arrays with their dimensions and data types. Select the CT array;
a file containing a single candidate selects it automatically.

**Dimension order** assigns axes to the dataset’s first, second and third
dimensions. ZYX is the fallback assumption; dimension labels in the file supply
the order when available. Recognized `/metadata/pixel_size_cm` supplies an isotropic starting pixel
size in µm. Otherwise enter the pixel sizes, which initially show 1 µm.

Choose an OME-Zarr destination and import. Conversion reads blocks, preserves
scalar values at full resolution and creates coarser levels for viewing. The
result can subsequently be opened directly.

### Correct image geometry

If you supplied the pixel size during import, it can be revised under
**Sample → Sample settings → Pixel size (µm)**. Closing that dialog saves the new sizes to
the imported OME-Zarr image itself. This also changes the sizes seen by other
projects referencing that image.

**Sample → Sample settings → File direction for sample Y** corrects
which stored image direction is vertical in the viewer. For TIFF, file X means
columns, Y means rows and Z means the stack. Choose the file
direction corresponding to the sample’s rotation axis. That assignment is saved
with the sample in the project.

## Save an image

Use the download icon in a visual panel's header to open its export dialog.
Choose PNG or PDF, width and height in mm or pixels, raster resolution in dpi,
text size in points, and a white background or the current colours. The aspect
ratio initially follows the panel; unlock it to change width and height separately.
The preview shows the figure layout at the selected size, including legend placement.

**Download PNG/PDF** saves through your browser. The suggested file name includes
the sample and panel. Export settings are remembered in this browser. You can
change format and download again from the same dialog.

The export captures the view when the dialog is opened: camera, slice/crop,
colour mapping, plot ranges, visible curves and legend. Plot PDFs retain vector
curves and text. CT and Slice PDFs contain rendered images at the chosen raster
resolution. Those views read the data detail needed for the output size within
the voxel-array limit. Rendering and data reads have a progress indicator in the dialog.

## Keep work in a project

A project saves its samples, viewing settings, CT/scattering associations and
saved views automatically. **Sample → Manage samples…** lists its members and their sources and allows renaming without loading;
**Show sample** displays the selected member. Data paths are also listed under
**Sample → Sample settings → Data sources**.
**Remove from project** removes a sample’s membership and saved settings while
keeping the data files.

Existing datasets are referenced where they are. TIFF imports normally go inside
the project folder. When moving a project, keep its internal directory structure
together. Dataset references resolve symlinks. Targets inside the project directory are
stored relative to it; targets outside it are stored as absolute paths, including
sibling directories. Copying a common parent directory therefore does not
automatically repair external references. External datasets must remain accessible; if a CT dataset has moved,
use **Project → Project settings → Locate CT image…** to find the existing OME-Zarr folder again. The dialog shows the sample and
stored CT path. Relinking does not import a raw TIFF or HDF5 file.

SWAXS scan records contain separate paths for the integrated HDF5 and motor
metadata files. There is no bulk path repair or dedicated SWAXS relink action.
Load SWAXS scans adds file references to the sample. Manual `project.json` edits
should be made while the project is closed.

An imported CT image opens from its OME-Zarr alone. The original TIFF/HDF5 path
is retained as import provenance in the Zarr metadata, not as a required source
for viewing. Separate CT motor-reference metadata can be used to initialize
CT/SWAXS placement; that is distinct from the original CT voxel file.

The default voxel array size limit is 256 MiB. A saved browser preference or
`--preview-mib` can override it.

Project samples retain their viewing adjustments. Pixel-size edits change the imported dataset as described above.

## Arrange the interface

Drag panel tabs to an edge to split the workspace, or onto another tab strip to
group panels. The **Tabs** section of **View** opens and closes panels.
Reopened panels return to their former tab group or beside a surviving neighbour.
If neither is available, the default position is used. Slice defaults to
the left of SWAXS 1D.
**View → Restore default layout** resets their arrangement.
Shift-drag creates a floating panel inside the page.

The arrow beside a tab’s close button opens the panel in a separate browser
window. The arrow in that window returns it; closing the window also returns
its panels. Keep the main application window open while using these windows.

**View → Reinitialise rendering** rebuilds graphics resources from the loaded
data. Use it if the volume disappears or drawing becomes corrupted, for example
after hibernation. It preserves the camera, sample selection and viewing settings.
Reloading the GUI in the browser also reinitialises rendering.

The **Settings** gear provides **Color theme**, text size, plot font size, the
voxel array limit, **Show coordinate axes** and **Remember panel layout and sizes**.
Layout persistence remembers splitter proportions as well as panel arrangement
and is enabled by default. Changes to the limit in Crop and resolution are
remembered too.
The size sliders apply changes when released. Plot font size is a percentage of
interface text size; 100% uses matching sizes.
These preferences are saved in the browser, along with crop units and Log I. A remembered layout restores detached
panels inside the main window when the page is reloaded.

### Transparent margins in Automatic

Automatic trims transparent outer regions before displaying the loaded array.
If the smaller region fits at a finer level, it reads that level once. This can
reveal more detail within the voxel-array limit. The Rendered line describes the
array actually shown.

The initial coarse image determines which margins are transparent, so small
features absent at that resolution can be omitted. An explicit OME-Zarr level
shows the selected crop at that resolution. Changing colour mapping makes
Automatic reconsider the original region.

### Red–cyan 3D glasses

Open **3D glasses** beside **Beam view** and enable **Red–cyan 3D glasses**.
Use red over the left eye and cyan over the right, or select **Swap eyes** for
the opposite arrangement. Strength sets the nominal eye angle in degrees, from
0 to 5; zero uses the ordinary view. The convergence plane, where the two eye
images coincide, follows the orbit centre: the crop centre for a live slice, or
the crop–slab intersection centre for a frozen slice.

**Close foreground** offers two ways to handle large separation. **Reduce
separation**, the default, lowers the eye angle to keep separation within 2% of
the viewer width at the near and far material depths. **Clip** keeps the
requested strength and cuts away foreground that would exceed that limit.
Distant background can have greater separation in Clip mode. The cut affects
the 3D rendering; the crop, rotation centre and Slice view retain their geometry.
The live status shows the effective eye angle, the stereo near-plane distance
in Clip mode, and whether separation is reduced. It
also identifies zero strength, disabled glasses, or a missing visible sample region.

Stereo affects the 3D image, including the beam and axes, while the SWAXS plots
retain their normal colours. The stereo image uses brightness rather than the
normal colour mapping's hues. It renders two eye views and can be slower,
particularly with CPU rendering. The enabled state, strength, Close foreground
and Swap eyes choices are remembered in the browser. Automatic expands its loading region for
both eyes; a frozen slab remains attached to the sample until unfrozen.
