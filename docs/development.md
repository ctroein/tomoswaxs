# Development

For initial setup, see the [installation guide](installation.md).
For the web interface, see the [user guide](user-guide.md).
Near-term priorities and investigation topics are in [planned work](planned-work.md).

The optional [ForMAX equipment context](beamline-model.md) shares the µCT
renderer. `beamline/scene.py` owns its geometry, labels and presets; the model notes
record published dimensions, estimated parts and camera-state persistence.

Startup has no specimen: an invisible 2³ zero buffer only initializes VTK.
`has_sample` identifies an active sample record; `has_volume` identifies a loaded
CT image. Legacy `ct.kind='synthetic'` records remain readable as samples without
CT; new CT-less records use `kind='none'`. No generator or example-data fallback
remains. Tests use an explicit in-memory fixture in `tests/sample_fixture.py`.
Browser-local project history is in `assets/projects.js`, with eight recent
paths and a last-open path under `tomoswaxs.projects.v1`. Server history events
record successful opens/creation and explicit closes. Recovery is accepted only
once per server startup, into an empty workspace, and is suppressed by explicit
CLI project/volume arguments. Existing server state takes precedence when a
second browser connects. Missing projects produce the normal visible error;
storage failures produce a separate notice. History does not store scientific
view state or bypass the project manifest's ownership/concurrent-write checks.

## Canonical sample and laboratory frames

Scientific geometry uses a canonical sample frame. Y follows tomo_ry; X/Z retain
CT cross-section directions after input-axis assignment. Its transverse origin
is the explicit CT-reference rotation axis, not a fitted scattering centroid.
Y=0 remains the middle of the imported stack. Distances in registration records
and UI are µm; matrix/ray APIs use mm, matching VTK and volume readers.

`scattering/registration.py` separates these pure functions:

| Function | Input → output |
| --- | --- |
| `image_to_sample(mapping, axis)` | Image physical XYZ → canonical sample mm |
| `transverse_positions(scan, mapping)` | Acquired motor grid → beam relative to lower-stage axis, µm |
| `sample_to_stage(mapping)` | Sample axes → stage axes at motor zero; orientation only |
| `fine_displacement(scan, mapping)` | Fine-stage snapshots/reference → signed rotating-stage displacement, mm |
| `sample_to_laboratory(mapping, scan, angle, stage_position)` | Sample mm → laboratory mm |
| `measurement_ray(scan, mapping, row, column)` | Acquired measurement → beam origin/direction in sample coordinates |
| `ray_grid(scan, mapping)` | Acquired grid → sample-space projection normals, distances and Y |

Let A assign image axes; a=(axis_x_um,0,axis_z_um)/1000 is expressed in aligned
CT coordinates. Image→sample is T(−a) A. Q is the fixed sample→stage orientation,
including optional reflection. For signed motor angle θ and signed fine-stage
displacement d, sample→lab is T(s) R_y(θ) T(d) Q, with s the lower-axis lab
position. The laboratory beam is always X=Y=0 along +Z. Inverting that exact
matrix gives each measured beam path in sample coordinates; the tomography
reconstruction uses its normals and offsets. Registration does not independently
fit CT placement into the reconstructed SWAXS image.

`sample_pose_matrix()` is only the renderer adapter: sample→lab × image→sample.
Crop handles, Slice, stereo, camera geometry and exports use that adapter. Crop
physical labels subtract the same axis location. Cropping and camera motion do
not alter registration. The schematic stage follows its carriage hierarchy;
equipment CAD/detectors stay fixed. Fine-stage changes above tomo_ry can displace
the CT-reference axis; this is explicitly separate from the reference axis and
uses signed snapshot differences. Their units/signs remain provisional.

Runtime/view state uses `stage_x_um/stage_y_um`: signed lower-stage translation
in lab, not a beam coordinate or motor readback. A measurement selection supplies
that placement and signed motor angle. The measurement X chooser defaults to specimen-relative beam offset; raw
swaxs_x remains available. Pinned labels explicitly identify acquisition motor X. New views use
`pose_frame: "lab-stage-v1"`, and bookmarks also record source/row/column when
available. Legacy `beam_x/beam_y` are accepted only at the project-reading
boundary. Migration is idempotent; old lab cameras are not rebased again.

Registration schema `sample_frame_version: 1` separates `axis_x_um/axis_z_um`,
`sample_to_stage_deg/sample_reflect_x`, `angle_sign`, camera beam shifts,
reference corrections and motor references/factors. Axis coordinates are also
saved in per-sample `settings.sample_frame` so removing scans retains CT geometry.
Legacy estimates are preserved under `legacy_placement`. After Carl inspected
the motor-space sinograms and accepted eccentric rotation as the working
hypothesis, the accepted rigid fit is expressed as an explicit CT-reference
axis: a=−Qᵀt. There is no independent rotating `ct_x/ct_z` translation. Its
`axis_source` identifies the provisional fit and `registration_status` remains
`provisional`. This preserves that fit's implied geometry without claiming a
new mechanical calibration. The centred-axis check remains a failed comparison;
source files are unchanged.

Internal data investigation: [Bamboo/ABS file and coordinate notes](data/bamboo-abs.md)
and [multimodal storage and rebinning](data/multimodal-storage.md).
See also the [NGFF 0.6 capability investigation](data/ngff-0.6.md).

Run commands from the repository directory. `uv sync --active --locked` installs into the active
project environment. Our local setup uses the shared pyenv `nim` environment. Application code and browser assets live under
`src/tomoswaxs/`; `pyproject.toml` declares the installed `tomoswaxs` command.
Python 3.12 or newer is permitted; verification has covered Python 3.12.13
and 3.13.15. Do not exclude other versions without evidence of incompatibility.
Local verification uses the shared `nim` environment; check its actual patch
version when reporting results.

## Running and testing

Use a second port when testing edits so an existing demo session remains
available:

```bash
uv run --active --locked tomoswaxs --server --port 8081 --timeout 0
uv run --active --locked python -m unittest discover -s tests
```

The server does not reload source edits automatically. Restart it explicitly to
load changes. Announce restarts of a running demo; browser tabs must reconnect
or reload afterward. `--timeout 0` disables Trame's idle shutdown, but does not
make the process survive termination of its shell or execution session.

### Local startup on login

`tools/systemd/tomoswaxs.service` runs the checkout at `~/src/nim/nim` using
the shared pyenv `nim` environment. It starts with a graphical login, stops
with the graphical session, and restarts after a failure. Source code is loaded
directly from the checkout. It opens the demo on port 8080; the file selector
starts in `~/src/nim/data`.

Run this once from Carl's terminal to enable it and start it immediately:

```bash
systemctl --user enable --now "$HOME/src/nim/nim/tools/systemd/tomoswaxs.service"
```

Open http://127.0.0.1:8080/ in a browser. Manage the service with:

```bash
systemctl --user status tomoswaxs.service
journalctl --user -u tomoswaxs.service -f
systemctl --user restart tomoswaxs.service
```

Restart after source edits to load changes. To disable automatic startup and
stop the server, run `systemctl --user disable --now tomoswaxs.service`.
After editing the service unit itself, run `systemctl --user daemon-reload`
before restarting it.

For the dependency-free JavaScript input-queue test, if Node.js is available:

```bash
node tests/beam_input.cjs
node tests/preferences.cjs
node tests/coordinates.cjs
```

Check volume rendering, camera navigation, beam dragging and release, numeric
controls, dock panel resizing, and the About dialog in a browser after relevant
GUI changes. An application startup check alone does not verify these workflows.
The application currently has one shared state, so browser tabs on the same
server affect each other.

### Updating documentation screenshots

Run the capture tool in the shared environment with Playwright and its Chromium
browser available:

```bash
python tools/update_screenshots.py
```

It captures seven scenes at 1280×960 using the local Bamboo CT and measured
SWAXS scans. Scene settings, layouts and font sizes are in
`tools/screenshot-scenes.json`. The tool creates a scratch project under its output directory and its own
server on port 8081, then stops the server. It checks that the visible controls
fit without scrolling and waits for loading and remote frames to settle.
The endstation scene uses `3dmodel/formax-reduced/model.json` in the data directory.
The stereo close-up uses the glasses' Clip foreground mode and shorter plot panels.

Candidates go in `../data/inspection/docs-screenshots/<timestamp>/`, alongside
the exact presets, capture metadata and server log. Use `--output DIRECTORY`
for a chosen destination or `--scene slice` to regenerate one scene. Source
locations can be overridden with `--data-dir`, `--volume` and `--scattering-dir`.

After reviewing candidates, run with `--replace-docs` to capture all seven and
replace the documentation images. This updates README and documentation links
to numbered filenames in gallery order and removes their predecessors.

## Data and scope

Generated data and screenshots go in the sibling `../data/` directory. Startup
is empty or restores a project. TIFF/HDF5 pixel sizes come from supported
metadata or explicit user input. Internal spatial coordinates are mm and controls
display µm. SWAXS panels use the supplied stored I(q) and cake, and stay empty
until measured scans are attached. Beam radii affect only the visual geometry.

OME-Zarr input and TIFF/HDF5 import preserve source scalars and physical metadata.
An editable motor-stack registration estimate is implemented; its physical signs,
origin and image-to-stage registration still require beamline validation. Reconstruction,
scientific reduction, spatial/path rebinning and multi-user deployment remain
outside the current implementation. Curve comparison and q-band intensity maps
operate on the supplied integrated curves.

## Project persistence and sample lifecycle

`projects.py` owns the version-1 `nim-ct-saxs-project` manifest, stable sample IDs,
CT/scattering references, axis settings and viewing state. `project_workflow.py`
connects the model to the global Project menu, New/Settings dialogs, the direct
Open project chooser, sample selection and background loading. Header and menu
actions keep stable labels and remain visible when unavailable, with disabled
states. Directory activation navigates even when a project manifest is present;
the chooser's Open button can also open a selected project directory. Chooser
failures must be visible within the chooser, including unexpected exceptions;
unexpected exceptions are logged with tracebacks. New project names default to
the chosen directory name and can be edited before creation. Project settings
uses an explicit Rename button for later name edits. Closing discards unconfirmed names. Folder icon buttons beside path fields use the Material
`folder_open` icon.
Existing datasets are referenced; internal paths are relative and external paths
absolute. The project directory contains `project.json` and, as needed,
`data/<sample-id>/`, `results/<sample-id>/`, and `figures/<sample-id>/`.

Valid, settled changes are saved automatically with atomic manifest replacement.
Replacement manifests preserve the existing file's permission bits and group.
New manifests use normal file-creation permissions, honouring the process umask
and directory default ACL rather than forcing private temporary-file permissions.
Concurrent disk edits are detected before replacing the manifest. Saved view
values include beam X/Y and radii in µm, angle in degrees, opacity and original
intensity contrast limits; camera coordinates are in the viewer's mm space.
The manifest also identifies the active sample. A sample can be referenced by
several projects with independent settings. Output directories are established
by the model; measured analysis and batch execution remain future work.

Samples require an active project. Startup restores the last project or presents
welcome actions for New/Open and recent projects. Empty projects offer Open sample;
closing a project unloads the sample and returns to welcome. Guard data-loading
entry points in Python as well as disabling unavailable menu items. `legacy_axis()`
can read old `nim-view.json` defaults; project viewing settings remain in the
manifest, and interface preferences remain browser-local.
Closing Sample settings saves edits to import-supplied pixel size in the dataset metadata,
including all pyramid scales and translations, without rewriting chunks. New
imports record whether source pixel size existed so sources with pixel-size metadata are
excluded. The cached rendering preview is reused, with new physical geometry.

TIFF/HDF5 imports default to a project data destination and register a sample
only after conversion/preview succeeds. Users can choose an external output while
remaining in the project. New projects are empty. The CLI accepts --volume with
--project to add a sample; --import-tiff without --import-only also requires a
project. Import-only conversion remains a separate utility.

The single Open sample action adds a member to the active project. `sample_management.py`
owns the Samples dialog (Sample → Manage samples…), its source list, rename and membership removal. Removing
an active member loads a replacement before removing its record, so a failed
replacement leaves membership intact. Removing the last member clears the view
and invalidates queued input; `has_sample` gates scientific controls and panels.
Removal updates only the manifest. Data files are retained. Sample provenance
belongs in sample information and source columns, rather than toolbar labels.

One project and sample are active per server. Cancellable background reads return
immediately from their initiating RPC. Jobs and queued coordinate/beam events
carry a sample-context token so late completion or input cannot affect a newer
selection. Sample switches preserve the old scene on read failure or cancellation.
Save failure prevents switching away from an unsaved active sample.

The Project dialog is client-only. Server-driven visibility changes must clear
Trame's state-client cache and mark the key dirty so an unchanged Python value
still reaches a browser whose local modal state differs.

Tests cover atomic saves, external edits, malformed manifests, moved projects,
independent references, legacy settings, required-project entry points, both TIFF import
choices, relinking, sample/view/camera restoration, stale input and cancelled
jobs. `tools/browser_check.py` also exercises project creation followed by TIFF import,
sample settings and switching, close/reopen and modal dismissal.

## Git and releases

See [Publishing TomoSWAXS](publishing.md) for the application/model release workflow.

Leave changes uncommitted for Carl to review unless a commit is requested.
The About dialog identifies the software with a Version link showing
`git describe --always --tags --exclude='models-*' --dirty` in a checkout,
falling back to the installed package version. Model release tags are independent
of application releases.

From a clean checkout, with the development dependencies and `uv` available, run:

```bash
./version_bump.sh patch
```

`minor`, `major` or an explicit `X.Y.Z` selects a different release increment.
`version_bump.sh` runs `tools/version_bump.py` with the active Python interpreter.
For example, `patch` from `0.2.0` chooses `0.2.1`, while `minor` chooses `0.3.0`.
Explicit versions may include the `v` prefix and must be newer than the package
version. The script requires a branch, a clean working tree,
matching package/lock versions and an `origin` remote; it rejects duplicate
local or remote release tags.

The script changes `[project].version` and only the local `tomoswaxs` package
version in `uv.lock`, preserving dependency versions and formatting. It runs
`uv lock --check --offline` with the current Python interpreter and Python
downloads disabled. A failed check restores both original files before staging.
It then commits those two files as `Release vX.Y.Z`, creates the tag, and pushes
the current branch and tag atomically to `origin`. A rejected push leaves the
release commit and tag local for retry; neither remote ref advances alone.
Running this script intentionally creates and pushes a release. It does not
create a GitHub Release entry, publish to PyPI or build installers.

`uv build` creates a wheel and source distribution. Include the matching lockfile
or requirements export when distributing a reproducible environment.

## Browser preferences

`assets/preferences.js` owns a versioned browser-local preference record and a
native Settings dialog. CSS variables in `assets/app.css` implement light/dark
appearance and relative text sizing. Plotly styles are applied locally after
server updates, preserving data and user zoom. The shared VTK viewport stays
dark. Do not put browser appearance preferences in shared Python state.
`workspace_ready`, dialog visibility and appearance values are explicitly
client-only Trame state. Dock layout JSON stays in browser-local preferences. The record also keeps viewing preferences such as Show beam, glasses settings,
crop units and Log I. Dataset references, measurement selections and
registration belong to project/sample state.

The browser preference `voxelArrayMib` restores `volume_preview_mib` and is
updated from both Crop and resolution and Settings. The server startup value supplies the
initial default and Reset preferences value. Restoring a different limit with a
CT image loaded submits a bounded rendering request. Invalid partial edits are
not persisted. Active control labels use `--text`; supplementary text uses
`--muted`, and disabled controls retain their disabled styling.

When changing settings, check light/dark/system appearance, text size, browser
zoom, dock layout persistence across reload, reset, and continued local plot styles
after a beam update. Browser storage failure must not stop the app.

## Coordinate interactions

`volume/detail.py` computes a convex camera frustum/slab in image coordinates,
intersects it with the manual crop, and reads the enclosing axis-aligned box.
Its temporary data window never overwrites `crop_bounds` or `_render_spec`, nor
changes the camera focal point. VTK clipping planes are transformed from image
coordinates to world coordinates so Freeze remains attached to the sample.
Slice thickness is a physical distance in µm and stays fixed when zooming. Its
slider maps logarithmically from the finest voxel spacing to the full source
diagonal; the separate Full endpoint covers the complete manual crop depth.
Perspective and orthographic cameras share the same planning path, including voxel spacing and sample pose.
Slice position maps linearly between the minimum and maximum projected depths
of the manual crop corners. The slab centre at 0% is their midpoint. Thickness
is independent of that position. Persist `position_reference: "crop"` alongside
`position`; legacy focal-relative positions are converted after camera restore.
Frozen image-frame depth planes retain their physical placement. The renderer
applies only the two depth clipping planes, alongside the manual XYZ crop.
`detail_region_planes()` combines those physical planes with the current camera
frustum solely for loading coverage, including while frozen. The four side
planes saved in older/current frozen records supply the Slice panel's fixed
orientation basis; they must not become permanent cuts in the displayed sample
or restrict later data coverage to the old view.
At Full depth, `slab_clip_planes()` bounds volume clipping and automatic loading
by the crop's complete projected depth. The section pose still follows Slice
position. Browser-local `slice_visible` tracks actual Dockview/child-window
visibility; position controls disable at Full when the section is hidden.
Slab clipping is independent of automatic loading: `refresh_slab()` updates the
planes at fixed levels too, while `detail_refresh()` only plans region reads when
Automatic is selected. Changing depth in fixed-level mode retains the resident
array. Leaving Automatic stops its scheduler and restores whole-crop loading
without resetting depth, position or Freeze. The optional `volume.auto_detail`
record also stores non-default slab settings when `enabled` is false, preserving
existing project-file compatibility.
The OME-Zarr chooser offers Automatic and explicit levels. Automatic uses the
view-dependent detail scheduler. Persisted level values remain `auto` or integers;
legacy `auto` records enable that scheduler regardless of the old
`auto_detail.enabled` flag, preserving their slab settings. The server stops old
detail work when switching policies and retains depth/Freeze. UI labels are
Slice thickness, Slice position and Slice; internal `detail_position` and `slice` identifiers
remain stable. The eye button toggles the existing panel ID and defaults to the left of
the SWAXS 1D panel, retaining access to the controls. Stored Dockview titles are
normalised during restoration.

Browser-local depth-centre drafts reject stale acknowledgements. Crop reset batches all three client drafts and
suppresses range callbacks through Vue's next tick before submitting one crop.

`volume/slice.py` shares the depth plane and orientation with the viewing slab,
including frozen regions. `centre_plane_frame()` projects the manual crop centre
onto that plane and derives the in-plane basis from camera orientation (or the
saved frozen basis). The extent is the complete crop/plane intersection; 3D
frustum sides, camera pan/zoom, resident-array trimming and auto-detail coverage
do not determine the 2D extent. Its independent asynchronous reader chooses the coarsest
OME-Zarr level meeting the section viewport's pixel pitch. The tab reports this
source level. `volume/plane.py` linearly interpolates 64² output tiles, reading each
tile's small 3D enclosure through the shared decoded-chunk cache. Oversized
enclosures subdivide recursively; oblique planes never require their entire
bounding volume in RAM. Dask task graphs are materialized once per section and
culled per missing block, avoiding repeated whole-graph optimization per tile.
The visible rectangle is assembled from 64² tiles on a stable plane-space grid;
edge tiles extend beyond the viewport for reuse. Output is bounded to 2048² pixels.
Background, missing intensities and points outside manual Crop are transparent.

Section reads use a separate latest-request worker and cancellation event, with
source/context/geometry checks before installation. A bounded VTK reslice of the
resident 3D array previews the requested plane immediately; if it has no coverage,
the worker first reads a coarse stored level. The tab distinguishes preview and
final source levels. Fine reads wait 80 ms for pan/zoom input to settle. Colour
changes remap cached scalar values. A separate 32 MiB LRU cache retains float32
plane tiles, including valid NaNs, keyed by source, sample context, plane pose,
crop, level and sampling pitch. Panning reuses overlapping tiles immediately;
only missing tiles receive previews and are resampled. Completed tiles survive
cancellation; cache epochs prevent late source-change results from repopulating
the cache. The decoded-chunk cache reuses a four-thread executor across reads,
with bounded submissions per request and cleanup on reset/server exit.
Section reads preserve the 3D voxel array.
Main render events coalesce section requests outside the main
render callback. A separate VTK remote view shares Dockview's detach/return
lifecycle. Existing layouts retain their topology; View → Tabs opens the section.
New layouts include it alongside the volume tab. Rendering reinitialisation
includes both VTK windows.

The initial section camera frames the polygon about the projected crop centre,
using symmetric half-extents. Save those physical reference extents per source
and manual crop; do not update them during camera rotation, depth changes,
Freeze or preview/final replacement. Default scale follows that reference and
viewport proportions. Explicit zoom is stored as screen pixels per finest-level
voxel, capped at 4:1 (or the reference fit for tiny images). Source levels and
preview sampling do not change that scale. Left/middle drag pans in plane
coordinates while zoomed; pan limits use the crop's fixed half-diagonal rather
than the changing section rectangle. Returning to minimum zoom clears pan.
Changing crop establishes new reference extents and preserves explicit zoom;
changing source resets framing. Synchronous resident-only previews use the same
`slice_plan()` and camera as asynchronous reads. Source reads cover only the
visible part of the full section. There is no separate Fit action.

Before plane-tile caching, profiling on Bamboo (2026-11-29), using an 800×600 oblique L1
section: the first read took 3.05 s, an identical cached read 0.37 s, and a
0.0004 mm pan 1.29 s. The first read retained 253 MiB of decoded chunks for a
1.83 MiB float32 image. At the 256 MiB cache cap, the tiny pan caused eviction
and repeated reads. A separate 512 MiB-cache run retained 275 MiB after the pan
and took 0.58 s; these timings include different filesystem-cache conditions.
The warm read spent most time resampling, and missed tiles each created their
own short-lived thread pool. Baseline profiles are under
`../data/inspection/plane-cost-2026-11-29/`.
With plane tiles and persistent workers, an isolated follow-up read took 1.54 s
initially, 6 ms for the same section, 4 ms for a one-pixel pan, and 0.15 s after
exposing a 128-pixel strip. Cached reads accessed no 3D chunks. The 2D cache
occupied 2.19 MiB initially and 2.50 MiB after the strip. Initial-read comparisons
are affected by filesystem-cache state. Final profiles are under
`../data/inspection/plane-tiles-2026-11-29/results-final.json`.

Automatic requests share `volume/viewing.py`'s cancellable worker. Coverage tests
use the actual visible region; fetched boxes have 12% extra coverage on each
image axis, clamped to manual Crop. Existing useful detail stays resident during
motion. A small coarse array may be retained as fallback (up to 8 MiB, normally
one eighth of the array budget); the main array uses the remaining budget, with
at least 1 MiB per array. At a 1 MiB limit, these two arrays may total 2 MiB.

There is one 100 ms settling policy, bypassing the manual worker's 150 ms
debounce for automatic requests. After each completion the latest view is
replanned. Stable views refine through at most two intermediate pyramid levels
before the target; stages already covered at equal or better spacing are skipped.
Single-scale sources can refine by stride. Results must cover the latest actual
region and satisfy the current size limit; late coarser results cannot overwrite
useful finer detail. Sample/control changes cancel queued work and reject old
generations/contexts. Refinement preserves colour mapping, camera, pose and SAXS.

`volume/cache.py` maintains a byte-bounded decoded-block LRU through public Dask
APIs. Its limit is twice the voxel-array limit, clamped to 8–256 MiB, in addition
to rendered arrays. Hits copy only the selected voxels. Misses use up to four
workers; the largest block and array budget reduce concurrency for large blocks.
Only that bounded number of reads are submitted at once. Completed blocks can
serve later views, including after their original view becomes obsolete.
Clearing the cache advances an epoch so old completions cannot repopulate it.
Automatic reads reuse existing intensity bounds rather than calculating new
percentiles. Manual preview reading retains its original path.

The array limit describes neither total host nor GPU memory. Replacement needs
old/new arrays temporarily; cache, decoding buffers, Dask graphs and GPU textures
are additional allocations. A source block larger than the work budget still
requires one block read. See [Auto detail performance](auto-detail-performance.md)
for the motivating measurements and implementation follow-up.

`view.volume.auto_detail` optionally stores `enabled`, slider `depth`, physical
`thickness_um` (null at Full), position/reference and six `frozen_planes` (or null),
validated by `projects.py`. Legacy relative thickness is converted once after
restoring its saved camera, preserving that view's physical slab thickness.
Frozen legacy slabs use their plane spacing. New saves retain physical thickness.
The slider maps logarithmically from finest voxel spacing to the full source
diagonal, with a separate Full endpoint. A numeric value may exceed that range;
its stored physical thickness remains authoritative. Neither camera zoom nor
crop changes rescale it. Client-only numeric/slider drafts share the detail RPC
queue with position and Freeze; stale acknowledgements preserve newer edits.
Source/sample changes discard caches and pending requests. A camera
bookmark changes the camera without discarding the active auto-detail mode.

The current renderer loads an enclosing rectangular array rather than rendering
individual OME-Zarr chunks. Oblique views therefore retain some off-screen data.
Geometry, async refinement, empty regions, restoration and orbit invariants are
covered in `tests/test_auto_detail.py`.

`assets/updates.js` provides the shared bounded RPC queue for pointer gestures
and coordinate controls. It allows one request in flight and one pending update
per source. Pose patches merge the latest X/Y/angle values so simultaneous edits
are committed atomically by `Demo.receive_pose()`. Do not bind high-frequency
sliders directly to server-synchronized state.

`assets/coordinates.js` owns client-only camera-angle drafts, angle wrapping,
and camera playback. Server acknowledgements must not overwrite newer local
drafts. Camera requests use `nim_camera_angle` in the same bounded queue and
never update the sample pose or SAXS plots. Playback uses elapsed time (default
30°/s), pauses when the page becomes hidden or the volume is manipulated, and
retains the final angle on Pause. Acquired sample coordinates are selected in
the SAXS measurements panel.

Beam view is a one-shot camera action. The browser stops playback without
submitting its last angle and replaces the pending `camera` queue entry with
`beam-view`. It runs through `nim_beam_view` after any in-flight request, so an
old queued angle cannot undo the alignment. The server checks sample context;
subsequent manual camera movement works normally.
Beam view uses parallel projection along the beam, centred on the selected
crop rather than an offset beam. Parallel projection keeps both endpoints of
an offset beam at the same screen point; the beam need not be in frame.
Both presets fit a sample-centred bounding sphere with an 8% margin so arbitrary
orbits retain the sample. Cached sample-wide display bounds exclude transparent
margins when available; view-dependent Auto-detail arrays do not replace that
cache. Neither beam position nor length sets the zoom. Beam length is 60% of
the former `max(4.5, diagonal * 1.25)` rule.

`camera.py` uses the manual crop centre for live slicing and Full depth. For a
frozen slice it derives the volume centroid of the manual XYZ crop intersected
with the two saved depth-slab half-spaces. The camera
frustum does not participate. `depth_slab_planes()` computes depth geometry
independently of camera translation; `detail_view_planes()` adds frustum sides
for data-loading coverage and the saved orientation basis. Frozen regions use their saved depth
planes only when calculating the pivot. Full depth gives the crop centre; an
empty intersection also gives the crop centre. Removing the crop at Full depth
therefore gives the full volume centre. `region_centre()` integrates tetrahedra
of the convex intersection so the centre varies continuously when a slab crosses
box corners, rather than changing with the number of intersection vertices.

The pivot is calculated on demand from current geometry. There is no pivot
cache, last-valid fallback, gesture-start retarget, or pivot lock. New camera
records omit `orbit_pivot`; existing records containing it remain readable and
the obsolete field is ignored. Crop/depth/Freeze changes preserve camera framing.
Saved-view recall restores camera and region settings, from which the pivot is
derived again. Equipment presets focus and orbit on the current sample crop
centre, or laboratory origin (the model's sample location) without a loaded
volume. Their viewing distance fits the selected equipment bounds around that
sample focus, so zoom approaches the sample. Default camera uses the sample scope.

Orbiting rotates camera position, focal point and view-up together about the
state-derived pivot. A live slab changes orientation during a turn without
changing that pivot or adding a compensating camera translation. Separate small angle
edits compose like one large edit, and full turns return to the starting pose
for cropped, thin and frozen selections. Camera angle deltas use the exact
geometric heading, never rounded UI state. Zoom, projection and camera distance
remain unchanged by rotation. Panning remains an explicit framing change.

Mouse rotation/roll and toolbar yaw share this transform. The TrackballCamera
MouseMove observer handles rotation and delegates pan/dolly to VTK. Equipment
views keep lab Y upright, limit elevation to ±89° and disable roll; sample mode
retains free orbit and Ctrl-roll. Camera geometry remains separate from CT–SAXS
registration. Camera tests cover repeated finished edits and playback through
full turns, direct-versus-intermediate angle equivalence, frustum independence,
empty frozen intersections, restore compatibility, and native modifier controls.

`zoom_camera()` is shared by wheel zoom, right-drag and Shift+Ctrl-drag. The
TrackballCamera style intercepts native wheel and Dolly-mode MouseMove events;
Trame's remote wheel handler dispatches those same native events. Zoom uses the
derived orbit pivot rather than VTK's previous focal point. Position and focal
point change together to preserve viewing direction and the pivot's screen
position. The focal point is placed at the pivot's depth along the view axis,
preserving intentional off-centre framing. Physical slab thickness and both
live/frozen orbit centres remain fixed during zoom.

`zoom_limits()` uses finest source spacing, excluding coarser resident-array
spacing. The minimum vertical span is viewport height × finest spacing / 4,
capped by the crop's bounding-sphere fit span so tiny crops can fill the view.
Perspective target depth stays at least two finest voxels, with a coordinate-
precision floor. If that distance prevents further dolly, the field of view
supplies the remaining permitted magnification. Parallel zoom keeps target
depth and changes scale/transverse framing. Without a volume, equipment limits
use a small fraction of its physical size instead of an invented voxel size.
The existing `zoom_out_limit` still bounds maximum span.

`assets/stereo.js` owns client-only `draft_stereo_*` controls. Submit enabled,
strength, eye swap and foreground mode as one `stereo` item through `nimUpdates`; the
`nim_stereo` RPC validates and applies that tuple with one rendering update.
Ordinary Trame state flushes wait while RPCs are busy and can starve during
continuous camera playback. Keep glasses controls off that path. Server
acknowledgements reconcile drafts only when they match the latest selection.
Browser preference restoration uses the same queue. `tests/stereo.cjs` covers
continuous camera traffic, coalescing, old acknowledgements and preference
restoration; `test_stereo.py` checks atomic application and rendered output.

The glasses popup displays `stereo_status` and the actual `stereo_eye_angle`,
updated at render time. Distinguish glasses off, zero strength, renderer off,
missing visible region, and activation of the projected-disparity cap. A
nonzero camera angle does not prove that the rendered images contain valid
depth cues.

A depth-marker diagnostic on 2026-12-01 exposed a GPU volume stereo defect with
VTK 9.7.2, also reproduced on the NVIDIA RTX 4070 Laptop GPU. At camera distance 2, two markers at Z=±0.23 gave red-minus-cyan
centroid offsets +2.23/−1.76 pixels as surface geometry and +2.17/−1.73 with
CPU volume ray casting. The GPU volume path gave +2.88/+2.88: essentially a
whole-image shift instead of the expected depth-dependent disparity. Both
perspective and parallel GPU volume rendering showed the problem. Keep the
CPU rendering comparison diagnostic; no application fallback was introduced.
Diagnostics are under `../data/inspection/stereo-depth-model-2026-12-01/`.
The camera-matrix values originally sampled after rendering had stereo disabled
and are not a valid reference; use the measured surface/CPU images.
A related [VTK report](https://discourse.vtk.org/t/stereo-problem-with-gpu-volume-mappers/7512)
describes unchanged per-eye ray origins. In the 9.7.2 sources, GPU volume
perspective rays use `in_eyePosObjs` from the inverse model-view transform;
parallel rays use the central camera direction. Built-in camera stereo instead
applies a shear in the projection matrix.

`volume_shader.py` corrects GPU rays through the public shader-replacement hook
on the sample's `vtkShaderProperty`. Unproject each fragment at two depths with
the current eye's inverse projection, then transform the resulting direction
into dataset coordinates using inverse model-view and volume transforms. Use
an interior depth instead of the far plane to avoid near-zero homogeneous W.
The proxy geometry supplies the ray entry point. Keep the parallel-direction
uniform declaration because other generated VTK shader functions reference it.
This leaves VTK's sampling, cropping, clipping and volume-aware depth peeling
in place; the CPU mapper ignores the replacement. Install it when constructing
the sample volume, including scenes rebuilt during rendering recovery.

`test_volume_shader.py` compares rendered near/far marker disparities against
CPU ray casting in perspective and parallel projection, with swapped eyes,
sample rotation, cropping, frozen slabs and cameras inside the volume box.
It also checks native/corrected mono agreement and opaque/transparent beam
occlusion with stereo enabled. The initial five tests passed on the system renderer
and NVIDIA RTX 4070 Laptop GPU on 2026-12-01. In the initial NVIDIA diagnostic,
corrected perspective offsets were +2.57/−2.01 pixels versus CPU +2.55/−2.05;
parallel offsets were +2.25/−2.25 versus CPU +2.27/−2.25 (nominal eye angle 2°).
Repair diagnostics and timing scripts are under
`../data/inspection/stereo-ray-repair-2026-12-01/`.
An 800×600 NVIDIA comparison using the Bamboo CT at L3 (80.15 MiB), fixed
sampling and three alternating native/corrected batches measured stereo frame
medians of 16.90–17.32 ms native and 16.97–17.13 ms corrected. Mono medians were
3.51–3.70 ms and 3.24–3.75 ms respectively. These are warmed rendering timings,
excluding data loading, shader compilation and browser image delivery; they
show no material overhead in this scene, rather than a general frame-rate
guarantee.

`stereo_projection()` replaces the old zoom/nearest-depth multipliers. Strength
is the nominal eye angle S. With convergence distance C, the nominal baseline is
B = 2 C tan(S/2). At each visible depth z, predicted horizontal disparity is
f B |1/z − 1/C| for perspective, where f is the pixel focal length; in parallel
projection it is p B |1 − z/C|, where p is pixels per world unit. Evaluate both
near and far limits and reduce B only when the maximum exceeds 2% of viewer
width (`STEREO_DISPARITY_FRACTION`, an initial tuning value). Field of view,
parallel scale and viewport size enter through these projection formulas.
A plane at convergence retains the nominal eye angle regardless of zoom.

Convergence is the camera-axis depth of the orbit pivot (crop centre for live
slicing, crop–slab centroid for frozen slicing). If that centre is behind the camera, use a positive visible-depth
midpoint: harmonic for perspective, arithmetic for parallel. Empty visible
regions retain an explicit zero-angle diagnostic. These calculations are pure
functions of current geometry; no previous convergence value is retained.

`begin_stereo_render()` uses a separate camera clone with the same position,
viewing direction, up vector, lens and parallel scale, but with its focal depth
at convergence. It runs after ordinary render-start calculations (priority −1).
`end_stereo_render()` restores the navigation camera before other end observers
(priority +1). Never rebase the navigation focal point to implement convergence:
that changes `camera_view_span()` and feeds back into zoom.
Camera bookmarks, crop/slab controls and ordinary framing keep their existing
navigation state. The rendering-only camera does not persist in projects.

`stereo_visible_depths()` uses `stereo_depth.py` to find the positive near/far
range of opacity-bearing material in the resident rendered image. Intersect
individual voxel interpolation-support boxes with the manual crop, physical
depth slab (including Freeze), and all six centre-camera frustum planes.
Empty space inside an enclosing box must never determine the disparity cap.
This estimates possible opacity contributions, not visibility after occlusion
by other material. Retain faint positive opacity without an arbitrary intensity
epsilon. The linear opacity mapping gives exact scalar support; a nonlinear
midpoint/sharpness setting conservatively retains its positive ramp segments.

Cache packed occupancy in 8³ blocks per image geometry/scalar modification and
opacity-function signature. Rebuilding identical transfer-function nodes must
not invalidate it. Reject blocks before examining individual occupied voxels
at the depth extremes; constrain search bounds by the crop/slab/frustum
intersection to avoid repeatedly searching a whole slice boundary. Memoize the
last geometric query, with no history-dependent smoothing. Camera navigation
needs no source reads or occupancy rebuild. A resident-image replacement or
opacity-mapping change invalidates occupancy.

The empty-padding close-up regression in `test_volume_shader.py` checks both
projections, preserved signed disparity against CPU rendering, opacity changes
and cache reuse. `test_stereo_depth.py` checks sparse blocks, clipping, negative
intensities, exact-zero/faint opacity and empty intersections. On 2026-12-01 the
reproduced Bamboo close-up changed from 0.00082° to 0.904°; its supported material
starts 419 µm away, rather than at the 0.8 µm near clipping plane. For an 80 MiB
L3 array, occupancy construction plus the initial query took 57 ms; changed-view
queries had a 4.4 ms median (24.6 ms maximum over 24 positions), and repeated
identical queries took 0.34 ms. Packed occupancy used 0.32 MiB for that sample.
Diagnostics are under `../data/inspection/stereo-cap-2026-12-01/`.
The 3D glasses popup offers `stereo_foreground`: `reduce` (default) or `clip`.
Include it in the queued stereo tuple and browser preferences. Clip mode keeps
the nominal baseline B and solves the foreground disparity equation for its
near plane: z = 1/(1/C + limit/(f B)) for perspective, and
z = max(0, C (1 − limit/(p B))) for parallel. Here f is pixel focal length,
p is pixels per world unit, C is convergence and limit is 2% of viewer width.
Only the render-only stereo camera receives the increased near clipping depth;
its far plane extends only if needed to keep a valid clipping interval. The
navigation camera, crop, pivot and Slice geometry stay unchanged. Automatic
loading continues to cover both eyes; the independent stereo cut is applied at
render time.
Both eyes use the same camera-parallel cut, applied to all 3D props through
ordinary renderer clipping. Disabling glasses or selecting Reduce separation
restores ordinary clipping on the next render. Clip mode leaves background
disparity uncapped. A future mixed policy should be named **Both**, not Combine;
only Reduce separation and Clip are currently implemented.

`test_stereo_clipping.py` checks the disparity equations in both projections,
rendered removal/restoration of foreground, nominal strength, navigation/slab/
Slice invariants and atomic rejection of invalid modes. The rendering checks
passed on the system renderer and NVIDIA RTX 4070 Laptop GPU on 2026-12-01.
`volume/diagram.py` projects the manual crop and its slab intersection onto camera
depth and orthogonalized camera-up. Keep this basis independent of the slab
normal, including when a frozen slab passes through parallel. Anchor at the
manual crop centre and use its half-diagonal as a constant physical reference
for each schematic axis. Do not refit either axis to each rotated projection.
The SVG shows the crop outline, slice region, independent stereo near-plane
exclusion and orbit-centre dot. Near-plane distance is a native tooltip on the
cutoff and legend entry, with a widened transparent pointer target for the line;
there is no separate distance caption. Render-end updates run after restoring
the navigation camera.
Near/Far labels are HTML beside the SVG, sharing the centred legend's physical
font size with Plotly (14 × text scale × plot scale). Do not scale their text
with the SVG viewport. The diagram has no extra top margin. Transient loading
and no-sample-in-view notices are absolute overlays in the lower-right corner
of the 3D viewer, so navigation does not add/remove rows in Crop and resolution.
Browser checks with a delayed L3 read retained the controls panel's 328 px height
and 568 px scroll height before/during/after loading; diagram and plot labels
matched at 14 px and 21 px. Diagnostics are under
`../data/inspection/view-status-2026-12-01/`.

Normalize and snap projected hull coordinates before sorting, then use a
consistent cross-product ordering. Exact sorting of roundoff-separated clipping
edge coordinates combined with a tolerant cross product discarded true corners.
For live slabs, the projected slice must equal the projected crop clipped at its
near/far X limits. `test_diagram_data.py` checks this over orientations and scales,
including the serialized SVG polygons, rather than only testing framing stability.

`volume/diagram_data.py` supplies a full-sample object silhouette independently of all
Automatic detail arrays and Slice data. It prefers L4 when it fits a separate
16 MiB overview budget, otherwise a fitting coarser level or bounded automatic
sampling. One asynchronous worker reads the overview and retains it through
navigation and changes of rendering resolution. Colour-mapping cutoff edits
reuse the scalar overview. The silhouette uses the mapping's first positive
opacity threshold, independently of the overall opacity slider; it is visual
context, not a segmentation. Max-pool occupancy into at most 32,768 representative
cells, retaining isolated positive voxels, and project their supports to a small
binary silhouette. Cache identical projections, including during zoom. Use
source/context/epoch checks and cancellation to reject obsolete results. Overview
failures are logged and shown beside the diagram. Source changes and server exit
clear retained arrays and cancel obsolete work.

With the Bamboo CT, the overview was L4 (9.91 MiB); the bounded cloud contained
21,437 cells and complete diagram generation over 36 orientations took a median
3.53 ms (maximum 4.49 ms). The initial higher-point-count L4 diagnostic is
retained under `../data/inspection/depth-silhouette-2026-12-01/`; its timings JSON
predates the 32,768-cell bound. Browser checks verified an L4 silhouette, unchanged
silhouette/crop framing during zoom and Automatic refinement, frozen slicing,
tooltip distance and absence of the old caption row, with no console errors.

`test_diagram_data.py` covers read reuse, contrast changes, source-switch races,
visible errors, bounded occupancy, stable scale/basis and independence from
resident preview replacement. Physical-thickness/orbit checks remain in
`test_slice_controls.py`.

Browser checks with the CT showed the same close-up at nominal 5° in Clip mode
and reduced 0.288° in Reduce separation mode, and verified preference restoration
after reload. Browser logs are under `../data/inspection/stereo-clip-2026-12-01/`.

Build the frustum independently of the rendered eye and previous angle.
Auto-detail side-plane padding uses
max tan(A/2) |C − z| over source-crop depths, covering both rendering frusta.

`test_stereo.py` covers near/far caps in both projection modes, unchanged nominal
angles for thin depth ranges, actual surface-image disparity, convergence and
slab-thickness independence, return from a complete rendered orbit, and anaglyph
composition. `GetCompositeProjectionTransformMatrix` and `GetFrustumPlanes`
disable stereo for picking; compose `GetProjectionTransformMatrix` with the
view matrix when testing the actual per-eye frusta.


The render-start guard also constrains restored/programmatic lens/scale changes
and degenerate focal distances, without relying on previous camera state. It
uses camera span for validation, so merely selecting a different crop/depth
does not retarget zoom. Native input is clamped before applying its transform.
Tests reproduce a cropped solid region becoming entirely invisible under old
VTK focal-point zoom, then verify visible pixels and bounded repeated zoom in
both directions, native drag modifiers, parallel/live-slab anchoring, tiny
crops, and lens/focal-distance recovery.

## Dependency-update trials

Runtime dependencies have minimum versions and upper bounds at the next minor
release. Patch releases are admitted within those ranges. `uv.lock` records the
complete tested resolution, including transitive dependencies.

One-time browser setup:

```bash
uv sync --active --locked
uv run --active --locked python -m playwright install chromium
```

Run an update trial and automatically accept it if all checks pass:

```bash
uv run --active --locked python tools/try_dependency_updates.py
```

Use `--check-only` to retain a successful candidate without changing the checkout.
The default test port is 8081; `--port` selects another test port. An occupied
port fails the trial. Port 8080 is reserved for the running demo.

Each trial snapshots the source, removes upper runtime dependency bounds while
preserving minimums and exclusions, builds a wheel, and installs it into an
isolated environment with current stable dependencies. Document any bounds that
must remain in `[tool.dependency-trial.keep]`. Equality and compatible-release
specifiers require a documented exception or conversion to explicit bounds.

The trial runs Python and JavaScript checks, verifies installed dependencies,
and starts the installed application from outside the checkout. Playwright
checks rendering, coordinate fields and sliders, wrapping and playback,
Alt+Shift beam movement, beam radius, dock resizing and tab docking, persisted settings and
About resources. For JavaScript unit tests, the tool uses system Node when
available, otherwise the Node executable bundled with Playwright.

After a successful first pass, bounds expand to the next minor version after
each newly admitted direct dependency. The tool resolves a candidate lockfile,
installs the bounded package as a non-editable installation, and repeats the
checks against that environment. Successful trials replace `pyproject.toml`
and `uv.lock`. Concurrent source edits abort acceptance. A write failure rolls
back both configuration files. The tool leaves changes for review and commit.

Trials and diagnostics stay in `.dependency-trials/<timestamp>/`: `setup.log`,
`installed.json`, `result.json`, source snapshot, built distributions, and the
`latest-checks/` and `locked-checks/` directories. Failed checks retain
`checks.log`, `server.log`, and, for browser failures, `browser-trace.zip` and
`browser-errors.txt`. Open a trace using:

```bash
uv run --active --locked python -m playwright show-trace /path/to/browser-trace.zip
```

Inspect these diagnostics when a trial fails, correct the application or its
requirements, and rerun the trial. Browser executable or system-library errors
require repairing the development browser environment before retrying. Trials
leave the user-facing server running. These synthetic-data checks cover GUI
compatibility; scientific validation requires representative measured data.

Reproducibility covers the resolved Python packages. VTK rendering must also be
verified against the target machine's graphics libraries and drivers.

## OME-Zarr volume access and TIFF import

`volume/source.py` uses ngff-zarr 0.53 for native OME-Zarr access. `VolumeSource` exposes
metadata, lazy levels, region reads and point sampling. Its bounded preview is
separate from source data. VTK uses that preview.

HTTP(S) sources use `ngff-zarr[remote]` and obstore. `sources.py` preserves URL
identity independently of filesystem paths. Project CT records contain either
`{"format":"ome-zarr","path":"…"}` or `{"format":"ome-zarr","url":"…"}`;
existing path records retain their meaning. Remote metadata supplies spacing and
translation; remote sources have no local import sidecar to edit.

`volume/http.py` uses ngff-zarr's public bytes-mapping reader for Zarr v2,
fetching complete objects through obstore. This supports GET-only services such
as hdf5-zarr-server. Native partial reads against that service otherwise issue
HEAD requests, receive 405, and can silently substitute fill values. The mapping
turns only missing objects (404) into KeyError; other HTTP failures propagate.
ngff-zarr handles codecs, ragged edge chunks and lazy array assembly. Zarr v3
uses the native remote backend, including byte-range reads for sharded data.
The existing decoded-chunk cache, bounded preview and Automatic scheduler apply
to both local and remote sources.

`tests/test_http_volumes.py` checks real HTTP reads, crops, physical metadata,
project reopening and failures. Its optional hdf5-zarr-server check runs the
installed service against chunked HDF5 fixtures, compressed and uncompressed,
and compares voxel values including edge chunks. To enable that check, install
`git+https://github.com/maxiv-science/hdf5-zarr-server.git` in the development
environment. The data service is not an application dependency. Supplied service
URLs are stored verbatim; registering HDF5 files or renewing service handles is
outside the current client integration.

TIFF import writes OME-Zarr 0.5 with 64³ chunks and DASK_BIN_SHRINK block-mean
levels. Level zero retains source dtype and values. Supported ImageJ/OME-TIFF
pixel size is read, or the user explicitly supplies XYZ spacing in µm. No
scale is inferred from filenames or other samples. Provenance is stored in
`nim_import` root attributes. TIFF coordinates are centred on the full volume;
ngff-zarr records the per-level centre shifts and spacing changes.

The TIFF adapter copies only requested blocks, honours the on-disk byte order,
and closes each memory mapping. Big-endian float and integer stacks are covered
by round-trip and pyramid tests.
Compressed multipage TIFFs are read page by page. Compressed layouts that
cannot be handled this way fail before conversion. Dask conversion and reads
use a single-threaded scheduler to bound concurrent buffers. Existing OME-Zarr
chunks over 256 MiB are rejected with a rechunking message. Preview arrays are
limited by the requested byte budget. If no stored level fits, power-of-two stride
sampling of the coarsest level supplies a bounded array. There is no separate
axis-length cap.

Imports are staged in hidden `.NAME.importing-UUID` directories and renamed on
success. Staged directories are rejected by the viewer. Cooperative cancellation
is checked between Dask tasks; failed/cancelled imports remove their staging
output. An abrupt process termination can leave a hidden staging directory for
manual removal. Existing destinations are never intentionally replaced.

The Open RPC starts an asyncio task and returns immediately so the connection
can process Cancel. Reading/conversion runs via `asyncio.to_thread`; VTK changes
stay on the server loop. Progress callbacks are throttled. Test cancellation
through a real browser connection, since an awaited long-running RPC prevents
that same connection from delivering Cancel promptly.

To exercise import/reopen in the browser check, add `--volume /path/to/test.tif
--import-output /path/to/new-visible-name.ome.zarr`. That optional fixture check
uses an TIFF without pixel-size metadata with explicitly entered 10 µm test spacing and tests
positions beyond the seed's ±1600 µm range. Use `--dataset IMAGE.ome.zarr` to
check reopening an existing dataset. The default dependency trial creates a
small TIFF/OME-Zarr fixture in its artifacts directory and opens it explicitly;
it needs no external dataset and uses no application specimen generator.

The verified full-TIFF benchmark processed 5,942,796,678 bytes in about
74 seconds with a sampled peak process RSS of 165 MiB, including an 11 MiB
preview and independent TIFF/Zarr value checks. This was a conversion-only process, not the VTK server. Test-only
pixel size and converted output were discarded afterward. Performance depends
on data, chunk layout, codecs, filesystem and graphics environment.

## Numeric controls and axis labels

For grouped axis components, put X, Y and Z inside their numeric fields as
prefixes. Use a shared descriptive label, such as Pixel size, with units in that
label or as field suffixes. A single-axis control can put the axis in its label,
as Crop and SWAXS X position do. Apply this convention to import dialogs, sample
settings and viewing controls. User-entered pixel sizes are described as pixel sizes. Preserve XYZ
ratio scales the current components proportionally, including anisotropic data.
Sample pixel-size edits are validated and saved when Sample settings closes;
invalid values keep the dialog open with an explanation.

## SWAXS plot updates

The Python Plotly figures and layouts are created once. Subsequent poses replace
the trace arrays in the existing figures. Keep q, phi, I(q) and the log cake as
NumPy arrays: Plotly serializes these as typed, base64-encoded buffers with shape
metadata, which the bundled Plotly.js decodes. Converting these arrays to nested
Python lists reintroduces expensive per-element validation, copying and JSON
processing. Regression checks decode the transmitted buffers and compare their
values and shapes with the scattering output.

## Measured SWAXS adapter and selection

`scattering/data.py` reads integrated ForMAX HDF5 files and accompanying motor
metadata with h5py, always read-only. `MeasurementIndex` keeps per-frame recorded
X/Y/angle arrays separately from nominal title-derived X/rotation axes. The
initial adapter accepts `mesh swaxs_x … tomo_ry …`, validates frame and axis
shapes, and uses X-fastest ordering. It supports any number of matching scans;
there is no three-scan or fixed-Y-count assumption. Y is read per measurement
when present, otherwise from the explicitly labelled start-position snapshot.
Navigation currently selects among X/rotation meshes and their scan Y levels.

`IntegratedScan.read()` retrieves one curve and cake together. It masks bins
whose respective normalization array is nonpositive, preserves stored intensity
values and q units, and lazily caches normalization. It retains at most 18 MiB
of frame arrays (or one frame when larger), plus q/phi and normalization arrays.
The workflow clears inactive scan caches. HDF5 storage chunks may cover more
than the requested frame. Errors and uncertainty in units/placement must remain
visible. The stored I(q) is not a simple cake mean.

`scattering/workflow.py` owns source attachment, sample lifecycle, persisted selection,
parameterized CT registration and a single latest-pending background reader. Blocking
h5py work runs through `asyncio.to_thread`. Generation and sample-context tokens
discard obsolete results. CT-driven reads do not snap the continuous CT pose.
Sources and plots change together; a failed source attachment preserves the
previous source. `scattering/ui.py` defines the detachable `nim_saxs` panel.
GUI `attach_saxs_path()` merges scan references by resolved integrated-file path,
retaining existing indices, selection, registration and pinned curves. Loading
one file or a directory repeatedly does not duplicate entries. Low-level
`attach_saxs()` still replaces the set for project restoration. A failed addition
retains the previous set. `tests/test_saxs_attachment.py` covers sequential
addition, duplicates, persistence/restoration and failed additions.
`remove_saxs_scan()` removes the integrated scan and metadata references as one
operation in Sample settings. Save the manifest before changing the loaded set;
surface save failures and retain the prior set. Keep the active scan when it
survives, otherwise select an adjacent survivor. Reindex retained pins and drop
pins belonging to the removed scan. Change sample_context to invalidate queued
scan-index selections and map/reader results. Removing the last scan persists
`kind: none`, clears scattering panels and leaves the CT sample intact. Never
delete source files. `tests/test_saxs_removal.py` covers these transitions.
`assets/saxs.js` keeps drafts and incomplete numeric edits local and submits full
selection requests through the existing interaction queue. Server revisions must
not replace a newer pending selection or a number being typed.

`scattering/provenance.py` records immutable originals and field sources under
`placement.provenance` (version 1). Adoption of an existing project snapshots its
current accepted registration without changing its geometry. Classify origins
by checking motor references against CT/scan metadata and matching documented
estimates; saved overrides are Supplied project settings. File tooltips name the
filename and HDF5 dataset path; estimated/supplied values briefly name the method
or beamline information. Keep full source records in the project; format concise
tooltips for older records too.
File, Estimated and Supplied are the source categories; Edited is a comparison
with the recorded original. Original values retain full precision and survive
validation, persistence and scan additions. Never replace them on an edit/reopen.
Include model, motor reference/factors, numeric registration, reflection and the
input-axis assignment. `saxs_registration_tags` supplies individual control
tooltips; provenance has no visible badges. Display original values only after
an edit. Axis-assignment edits also refresh the tooltips. Restore originals submits a `restore_registration` action
through the same bounded SWAXS queue, respects the sample context, restores the
axis assignment and source descriptions, and requests the selected measurement
with the restored geometry. It does not open or modify acquisition files.

The browser receives the nominal acquired motor-X grid and per-angle displayed X
values. Motor-mode angle edits preserve the acquired column; specimen-relative
angle edits choose the nearest path to the retained target. Display X to two
decimal places and other coordinates to four, accepting the displayed rounded
value without changing source coordinates. Scan labels use measured/snapshot
swaxs_y values. Selection drafts always identify original acquired frames.

The per-sample `datasets.scattering` record uses `kind: "formax-integrated"`,
`scans: [{path, metadata}]`, `selection: {scan, row, column}`, `placement` (X/Y
motor references, sample-axis coordinates, orientation and signs) and `link_ct`.
The obsolete `restrict_y` flag is ignored when reading existing records.
Paths inside a project are relative; external paths remain absolute.
This stage references HDF5 sources directly. The future multimodal OME-Zarr
representation is described in the internal storage notes, not implemented by
this adapter. Registration and physical averaging rules require beamline input.

Focused checks: `test_scattering_data.py` covers paired frame identity, masks,
nominal/recorded coordinates, persistence, sample switching, visible read errors
and superseded reads. `saxs.cjs` covers browser draft preservation and selection.
Real-data browser checks used Bamboo scans 135–137, including a flagged angle
readback, rapid selection, linked CT positioning and detached-panel return.

## SWAXS comparison and q-band map

`measurement_x_grid()` in scattering/registration.py supplies all displayed X
scales. Sample-centred X is minus the laboratory X of the fixed specimen-centre
reference under measurement_pose, so it vanishes when the beam crosses that
reference. centre_x_um/centre_z_um are aligned CT coordinates, distinct from
axis_x_um/axis_z_um. They and their provenance persist per sample; crop, slab,
contrast and camera are excluded. The supplied reference-section estimate is
(−1.2476796606, −2.5682842747) µm. Generic data start with an explicitly labelled
full-CT-array centre when CT geometry is available, otherwise a labelled
CT-origin reference, editable in CT registration. Camera pivots remain crop/slab
centres and never enter this scientific conversion.

The measurement chooser's saxs_axes.x remains the raw immutable motor vector;
x_rows supplies per-angle displayed values. The browser selects the row using
the latest angle draft. Relative-mode angle edits select the path nearest a retained
X target; keep that target through server acknowledgements, scan-boundary clamps
and slider release, without accumulating snapping error. Explicit X selections
replace the target; external selections and coordinate-mode changes reset it.
Motor-mode angle edits preserve acquired-column identity.
Coordinate-scale changes do not request new measurements. Both map scales
reuse the same band integrals. For angle-dependent row offsets,
scattering/map_coordinates.py displays nearest measured values on a common grid
at the acquired pitch and retains original-column lookup per cell. Unmeasured
cells stay blank. Click lookup and the current-measurement marker use the
original acquired indices; no intensity averaging or source modification occurs.


The q-map X selector offers nominal swaxs_x and sample-centred beam offset.
The internal lower-stage laboratory X remains available for geometry and diagnostics. Reuse map integrals
when switching scales or editing registration. The axis and cell lookup use the
displayed X grid, including descending motor scales; the marker retains the
exact converted coordinate of the selected acquired frame. Require monotonic
uniform spacing within each angle row and surface invalid mappings.
The q controls step by 0.01 and clamp arrow actions to measured q endpoints.


`scattering/tools.py` owns session-local pinned curve snapshots (maximum 16) and the
optional `qmap` dock panel. Pinning copies the completed measurement's q/I arrays,
not an in-flight selection. Individual removal and current-curve visibility
control the actual Plotly traces, including exported figures. Pins reset when
the sample changes. Adding scans preserves existing pins. Preserve pinned trace identities, NumPy
transport and explicit comparison colours through `plotData()` theme styling.
Pinning and the Curves popover live in the `nim_tab` header, leaving the curve
panel body for the plot. Visibility is explicit server state for the current
curve, each pin and the legend, so exports use the displayed choices. The popup
table uses acquired motor X/Y and registered rotation with units in the headings;
its tooltips retain file/frame and recorded motor coordinates. Registered angle labels are
recomputed from their measurement references when CT registration changes;
the captured q/I arrays remain unchanged.

`curveLayout()` in `assets/swaxs-tools.js` chooses a vertical side legend for
low, wide panels when the measured label widths leave sufficient axis space,
otherwise a horizontal top legend. It accounts for the plot font size, wraps
entries and bounds the legend height. A deferred ResizeObserver and after-plot
check maintain placement across resizing and pop-outs. Hidden legends restore
the plot margins. The final Plotly layout is also used for image export.

The map uses nominal acquisition swaxs_x × tomo_ry, independently of the
angle-dependent CT registration. `IntegratedScan.band_map()` reads only stored
1D I(q) in bounded blocks (up to 256 frames / approximately 4 MiB). It integrates
linearly between neighbouring q samples, clips endpoint intervals to the
requested bounds, and excludes intervals with nonpositive normalization or a
non-finite endpoint. Zero and negative stored intensities retain their signs.
Coverage is the valid q width / requested width, not a renormalization of the
integral. No detector cake reads or extra normalization factors are involved.

One background map worker retains only the latest request; generation/context
checks discard obsolete maps and stop reads between blocks. Map clicks in
`assets/swaxs-tools.js` use `nimSaxs.select()` and the existing interaction queue,
so linked plots and CT placement share the usual selection lifecycle. Selection
changes reuse the map and update only its marker unless the scan/q band changed.
The q band is shaded in the 1D figure, and errors remain visible in the map.
`tests/test_swaxs_tools.py` covers comparisons, exact endpoint integration,
coverage, cancellation, stale results and linked selection markers.
`tests/swaxs-tools.cjs` covers initial/reloaded q drafts, newer edits surviving
older acknowledgements and explicit map picks.
Measured-data browser checks exercised pinning/removal, hidden-current PNG
export, map selection driving CT pose, light/dark styling and detached q-band
editing/return. A local scan-135 map (421×51, q 0.05–0.1 Å⁻¹) took 0.14 s in
one run with filesystem caching; this is not a cold-storage benchmark.

## Panel image export

`exporting/images.py` owns bounded export snapshots and PNG/PDF generation;
`assets/image-export.js` provides one browser-local dialog in the panel's own
document, including detached windows. Its preferences are stored separately at
`tomoswaxs.image-export.v1`. The header export action replaces Plotly's separate
PNG-only modebar action. Downloads are browser Blobs, with no host output path.

Opening the dialog freezes scientific state. Plot data remain on the host as
NumPy arrays; the client supplies current axis ranges, trace visibility and
layout. Preview/final output reflow that captured layout for the chosen physical
size, font and background. Kaleido renders Plotly PNG/PDF with Chrome; PDF
curves/text remain vector. Logical layout units use 96 pixels/inch; text points
are converted by 96/72. PNG gets the exact requested dimensions and pHYs DPI.
ReportLab places rendered VTK PNGs at the physical PDF page size.

`exporting/scene.py` snapshots camera, pose, crop/depth planes, lookup/opacity
functions, stereo settings and visible props. It clones scene props/mappers and
uses worker-owned rendering windows and graphics resources. No live window size,
camera, transfer function or resident image is modified. Automatic 3D selection
uses output pixel pitch and the voxel-array budget, including the existing single
transparent-margin refinement. Fixed levels are retained. Stereo ROI includes
both eyes. Slice independently selects its level and samples the captured
oblique plane, preserving its framing/pan. Source reads use a bounded cache and
cancel event; each snapshot retains only its last prepared volume/plane.

Preview jobs are serial with the newest draft retained, and render to at most
1000 pixels on the longest side. Final exports use the requested raster size.
Export limits are 16384 pixels per side and 64 million pixels total; overly
small plot layouts report a visible sizing error. Closing cancels reads, releases
the snapshot and discards late results. At most three host snapshots are retained.
Failures are logged and surfaced in the dialog. `test_image_export.py` covers
physical sizing, vector PDF, DPI, detail selection, cancellation and live-scene
invariants; `image-export.cjs` covers browser preferences and conversions.
Measured-data browser checks downloaded PNG and PDF from all five visual panels,
including a detached pinned-only curve view. Equipment captures covered both
background choices and caption isolation. Generated PDFs were checked with
Poppler; PNG dimensions/DPI and unchanged live camera/crop were verified.

## Icon sources

The current icon inventory is in `src/tomoswaxs/assets/icons/README.md`.
Application icons use Quasar’s Material Icons names through `QIcon` in `ui.py`,
`workspace.py` and `scattering/ui.py`. CSS supplies the theme accent. Rotation settings
uses `tune`; panel pop-out/return uses `open_in_new`, rotated for return.

## UI and dock workspace structure

`app.py` coordinates scientific state, VTK rendering and plot data. `ui.py` builds
application controls and dialogs. `workspace.py` builds the volume, Slice, SWAXS 1D, cake,
q-band map and Crop and resolution templates, plus the shared tab header and
Dockview widget. `scattering/ui.py` builds the SWAXS measurements template. Build these named templates outside the
main layout context so Dockview can host them without duplicate root content.

`assets/workspace.js` manages docking, panel recovery and default arrangements
through the wrapper’s public component methods. The **View** menu groups panel
toggles under **Tabs**, followed by layout reset and rendering reinitialisation.
`preferences.js` saves complete Dockview JSON
only when Remember panel layout is enabled. `savedLayout()` normalizes the grid
to 1×1, storing splitter sizes and floating positions as fractions;
`sizeLayout()` expands those fractions to the visible workspace dimensions.
Legacy pixel layouts migrate through the same conversion. Old splitter percentages are used
as initial proportions. The workspace and preferences scripts signal readiness
explicitly because Trame may load them in either order. Layout remains local to
the browser, separate from project and sample state. Show beam and the stereo
enabled/strength/swap/foreground choices, crop units and Log I
also persist in browser preferences and are applied
to the shared renderer when the page loads. Invalid strength edits retain the
last valid saved value.

Explicit closes through the tab button or panel toggle record the group, tab
index and neighbouring panels in `nimClosedPanels` layout metadata. Reopening
uses a surviving original group member at the saved index, then the nearest
surviving split neighbour, then the panel default. Resetting the layout clears
these records. Dockview remove events also occur during moves and pop-outs;
record positions before explicit closes rather than in those events.

Restore waits until the workspace is visible. Hidden startup previously restored
into Dockview's temporary 100×100 grid and saved the resulting minimum-size
layout over the preferred proportions. Hidden and programmatic layout events
are now excluded from persistence. A ResizeObserver reapplies the preferred
fractions after window resizing settles; minimum widths on a small display do
not overwrite the preferred sizes for a larger display. Resizing with a pop-out
uses native resizing so detached panels remain in their windows. Page exit
captures pending user splitter changes before flushing preferences.
`tests/workspace.cjs` covers normalization, migration and deferred restore.
Browser checks on 2026-11-27 covered 1100–1900 px window widths, minimum-width
round trips, splitter drags, reloads, hidden/reveal transitions and pop-out resize
and return. Diagnostics are in `data/inspection/layout-2026-11-27/`.

The default renderer keeps hidden tabs mounted. Dockview observes panel sizes;
VTK and Plotly observe their own containers. The installed wrapper supports
Shift-drag floating groups within the page. A `nim_tab` template supplies the
per-panel pop-out/return and close buttons. Dockview passes its native panel and
container APIs through Vue `$attrs.params`, so the custom tab can call
`addPopoutGroup(panel)` without patching the Trame wrapper. Use the panel object,
not its group, to detach only the requested tab. To return a panel, create a
main-grid group with `containerApi.addGroup()` and pass it explicitly to
`panelApi.moveTo({group, position:'center'})`. A position-only call to the panel
API targets its own group; the group API has different defaults. Panel API
facades share one underlying workspace, so bind lifecycle events only once.

`assets/popout.html` is the same-origin host page; the live Vue components and
Trame connection remain owned by the main window. `workspace.js` manages child
window lifecycle, theme/text-size propagation, tab state and resize notifications.
`beam.js` exposes document attachment with cleanup so Alt+Shift beam gestures
share the existing update queue in either window. Window listeners and API
subscriptions are disposed on close/unmount.

`mainWindowLayout()` removes pop-out window records from persisted layouts and
places detached panels back in the main grid. Restoration cannot replay saved
window URLs or create popups. Existing docking and floating positions are kept.
`tests/popouts.cjs` exercises lifecycle and failure handling; `browser_check.py`
includes real child-window rendering, updates, beam gestures and return checks.

## Saved pose and camera views

`saved_views.py` manages named per-sample bookmarks. Each optional `saved_views`
entry in a project sample has a stable ID, a unique name and a `view` containing
`stage_x_um`, `stage_y_um`, `angle`, optional measurement identity and the existing camera representation. Validation
reuses the camera/view checks in `projects.py`. Existing version-1 manifests
without this optional field remain valid. Bookmarks are stored only in their project sample.

The Saved views menu pauses playback. Capture accepts the latest client pose so
an in-flight pose update does not save an older angle. Recall applies pose and
camera under `_applying_pose`, changes the sample-context token to invalidate
queued input, and renders once. Existing opacity, contrast and radii remain in
effect. Project settings, Sample settings and Manage samples rename only through their Rename buttons. Closing
or dismissing a dialog restores the committed name; relinking also discards an
unconfirmed project-name draft. Successful project rename republishes the open
project history event with the current name and original logical path, updating
browser history without adding a second entry for a symlink target.

## Volume crop and resolution

`volume/viewing.py` owns control state, crop-box interaction and a single
background rendering-load worker. `VolumeSource` in `volume/source.py` plans crops
at each stored level before computing any array. Crop bounds are XYZ integer
cell indices at full resolution, with exclusive ends. Physical level transforms
(including translated downsampling centres) map these bounds to ZYX chunk reads.
The VTK image receives the selected level’s spacing and the cropped origin.
Cropping planes enforce the exact physical region at coarse levels.

Crop controls display laboratory XYZ in the sample's zero-rotation reference
orientation. `sync_crop_axes()` derives a signed permutation from
`sample_rotation(rotation_axis, 0)`, shared with rendering. The client maps each
row onto its image-axis draft; reversed voxel endpoints are `[N-end,N-start]`.
Their physical origin is `-origin-N*spacing`, with positive display spacing.
This changes presentation only: canonical bounds, persistence, reads and copied
ZYX array slices retain source-image coordinates. Changing the assignment keeps
the selected voxels, and sample rotation keeps the control basis fixed. The
crop-dimensions summary follows displayed XYZ order. `test_crop_axes.py` and
`crop.cjs` cover permutations, signs, physical edges and inverse edits.

Explicit levels are loaded without additional subsampling and must fit the
voxel-array size limit. Automatic uses the view-dependent scheduler described
under Coordinate interactions, with byte-bounded stride sampling when no stored
level fits. The lower-level `VolumeSource.preview(level='auto')` chooses the
finest fitting level for a supplied crop. Array size,
not a hidden axis-length cap, controls this selection. The limit excludes total
process and GPU allocation overhead.

`workspace.py` defines the combined Crop and resolution template, `nim_crop`.
Layout migration version 3 folds the former `nim_resolution` panel into it.
`crop.js` keeps numeric/range drafts local and submits complete requests through
the existing bounded queue. Server acknowledgements leave newer drafts intact;
reload and sample changes restore drafts from canonical bounds. The rendering
worker coalesces requests, cancels old chunk reads and checks generation/source/
sample context before installing an array. Stale completions are discarded
without rolling back current controls or requeuing their obsolete crop. There
is no manual rendering-load cancellation entry point. Tests use completed reads
that ignore cooperative cancellation to exercise the generation/context guards.
Crop handles use the same controller
on release; intermediate handle movement clips the loaded volume. Rendering
resolution changes preserve the camera. Crop changes update the independent orbit
pivot from the crop centre, or the crop–slab intersection for a frozen slice,
while leaving camera framing unchanged. Both preserve sample pose, colour mapping and measured scattering.

Projects save `view.volume = {crop: [[x0,x1],[y0,y1],[z0,z1]], level: "auto" | int}`.
Layout snapshots carry `nimControlsVersion`
so old three-panel arrangements gain the new controls once, while controls
closed afterwards remain closed. Test coverage is in `test_volume_viewing.py`,
`crop.cjs`, `workspace.cjs` and the installed-browser smoke check.

## Source map and naming

The Python distribution, command and import package are `tomoswaxs`; the displayed
application name is TomoSWAXS. `project_info.py` holds the About identity and
copyright attribution. The root `LICENSE` is included in built packages.

The Python source is grouped by domain:

```text
src/tomoswaxs/
  app.py                 application composition and command-line entry point
  ui.py, workspace.py    shared controls, dialogs and dock workspace
  volume/                CT sources/import, caching, crop/detail and Slice
  scattering/            measured SWAXS data, registration, controls and tools
  beamline/              equipment geometry, CAD, downloads and release catalogue
  exporting/             image export and independent scene snapshots
  assets/                browser scripts, styles, icons and logos
```

`projects.py` validates and saves manifests; `project_workflow.py` and
`sample_management.py` manage project/sample operations. `saved_views.py` manages
pose/camera bookmarks. Shared camera navigation, graphics-device selection,
orientation and stereo helpers remain at the package root. Root `sources.py`
handles local/URL identity; `volume/source.py` reads and imports CT image data.

Each subpackage has a lightweight `__init__.py`. Import implementations directly,
for example `from tomoswaxs.volume.source import VolumeSource`. `app.py` composes
the domain workflows; the command and `tomoswaxs.app` entry point remain stable.
The model catalogue is packaged beside its loader as `beamline/release.json`.

Python integration tests and JavaScript checks are in `tests/`.
`tools/browser_check.py` exercises the installed GUI;
`tools/try_dependency_updates.py` tests dependency updates and packaging.
Root `app.py` is a launch wrapper.

The saved-project format remains `nim-ct-saxs-project` for compatibility with
existing files. Internal `nim` browser keys, asset routes and RPC names also
remain stable; these are implementation identifiers, not the application name.

## Test fixtures

Tests that require an active CT sample use `tests/sample_fixture.py`, which
supplies an explicit in-memory array. TIFF, HDF5 and OME-Zarr tests create small
temporary datasets. Application startup has no generated specimen; the former
specimen generator and static-preview script have been removed.

## HDF5 CT import

`Hdf5Blocks` reads requested hyperslabs through short-lived read-only h5py handles,
permuting the selected stored axis order into ZYX. The GUI lists numeric 3D datasets;
multiple candidates require a choice. A scalar `/metadata/pixel_size_cm` supplies
an isotropic initial spacing, subject to user confirmation. The known ForMAX
Z/X/Y dimension-label metadata initializes ZXY; other inputs default to ZYX.
`import_hdf5` and TIFF import share the atomic, cancellable OME-Zarr pyramid writer.
Provenance includes source format, dataset path and axis order. No full Bamboo
conversion is part of the automated checks; small fixtures cover conversion,
axis permutation, source preservation and cancellation. A bounded block of the
actual Bamboo reconstruction was read separately.

## Coordinate registration model

The canonical sample/laboratory definitions and pure APIs are documented above.
`stack` models lower translations and rotating fine-stage differences; `motors`
uses constant transverse factors; `manual` specifies scan origins/directions.
New CT-referenced attachments use `stack`. `initial_placement()` reads the
companion CT motor snapshot and recognizes the supplied bundle's camera shift
and image-axis hint. All uncertain signs, reference corrections, orientation and
axis coordinates remain explicit. Nominal acquisition coordinates are immutable.
Nearest-frame browsing compares lower-stage translations and signed motor angles,
not CT coordinates or reconstructed intensity centroids.

The 2026-12-04 centred-axis check and raw motor-space plots are recorded in
[data/bamboo-abs.md](data/bamboo-abs.md#canonical-sample-frame-and-centred-axis-check-2026-12-04).
`tools/check_sample_registration.py` compares CT projections with measured line
profiles and tests a small axis neighbourhood. `tools/plot_swaxs_motion.py`
shows raw motor-space sinograms, support bounds and fitted signal-centroid motion.
Neither tool changes the project. Supplying a band cache uses the earlier
0.015–0.05 Å⁻¹ integral; without it the reader integrates that band directly.

## Compact SWAXS navigation and physical crop units

The default right column contains Crop and resolution above SWAXS measurements.
Layout migration version 2 placed SAXS below the former separate Resolution
panel; version 3 merges Crop and Resolution. Later user arrangements are retained. SAXS controls contain no
loading action or coverage grid. The text inputs have spinbutton roles with
explicit keyboard stepping over acquired values; commits reject off-grid values.
Motor readbacks are structured fields in Measurement details.

Crop keeps integer full-resolution XYZ bounds as its canonical representation.
Client-local `crop_units` changes only numeric presentation. `crop_origin_um`
locates the cell edge half a voxel before source.origin (the first voxel centre);
physical fields use edge + index × spacing and commit to the nearest boundary.
The range sliders and copy-as-Python-slice operation retain voxel indices. The
displayed physical coordinates follow the signed sample-axis assignment at zero
rotation; canonical indices remain in the stored image frame.

Validation note, 2026-11-19: the real-Bamboo project-copy browser check passed
right-column ordering, compact/list-valued SAXS controls, rejection of off-grid
values, and crop µm/voxel edits. The broader browser check passed rendering,
coordinate/playback controls, beam interaction, crop/level changes and layout
reload (comparing proportions when container height changes). At that time it failed
when closing a popped-out cake window: five main-window tabs remain rather
than six, with repeated ResizeObserver notifications. This failure is retained
in the browser check, not filtered out. Explicit pop-out return worked in the
focused prior checks. Update, 2026-11-26: Carl reports that opening and closing
pop-outs now works well; this historical failure is no longer an active task.


Crop and Resolution now share the `nim_crop` panel, titled Crop and resolution.
Dock layout migration version 3 removes the legacy resolution panel, transferring
its space to Crop when adjacent and recovering it as Crop when Crop was closed.
Browser preferences persist `plotScale` (50–200%, default 100) relative to the
14 px interface base and text scale. `ui_plot_scale` is browser-local. Applied
text/plot font settings update the presentation and survive reload.

### Plot typography policy

The plot font setting defines a base size:
`14 px × (Text size / 100) × (Plot font size / 100)`.
`plotFonts()` and `PLOT_TEXT_RATIOS` in `assets/preferences.js` own the named
relative sizes. Use these roles in presentation adapters and diagram labels.

| Roles | Base multiplier |
| --- | ---: |
| Body/trace text, axis titles, ticks, legends (including titles/groups), colourbar titles, hover text, annotations | 1.00 |
| Plot titles | 1.20 |

Ordinary annotations, including empty-data messages, use the base size explicitly;
Plotly/template defaults must not determine a separate size. Any deliberate
future difference needs a named role and relative multiplier in that shared
table. Keep per-figure pixel sizes out of the browser presentation. Adapt tick
density, wrapping, margins and legend placement to the panel while preserving
the selected font size. Axis and plot-title margins are automatic.

`plotLayout()` styles layout text and each annotation; `plotData()` styles trace
labels/hover text and colourbars. Preserve annotation positions, non-size font
attributes and explicit annotation/trace-text colours. Both adapters retain
scientific arrays and leave the shared Python figures unchanged. The depth
diagram calls the same `plotFonts()` helper for its labels and legend.
`tests/preferences.cjs` checks overrides of small legacy font sizes, named
title scaling, annotations, trace labels and preservation of scientific data.
Browser verification at base 21 px showed 21 px ticks/annotations/diagram labels
and a 25.2 px plot title. Diagnostics are under
`../data/inspection/plot-font-policy-2026-12-01/`.

The Plotly presentation adapter in `assets/preferences.js` reshapes binary 2D
heatmap customdata into ordinary browser-side rows, as required by the bundled
Plotly hover code. Binary NumPy transport and figure reuse remain intact. A
WeakMap caches decoded rows, invalidating them when the encoded frame changes.
Do not replace dense scientific arrays with nested Python lists to fix hover text.

## Graphics device selection

`rendering.py` benchmarks the native window and Linux EGL devices in isolated
subprocesses before creating the application window. The probe includes GPU volume
ray casting, shading and volume-aware depth peeling with a translucent beam.
Errors, crashes and timeouts reject a candidate. The fastest working hardware
renderer wins, with a 10% tolerance favouring the earlier/system candidate.
The small benchmark is a heuristic rather than a guarantee for every workload.

Selection is cached outside the checkout in the user's XDG cache. Its fingerprint
includes the boot ID, VTK version and available DRM devices; startup verifies the
cached renderer and OpenGL version. Explicit graphics environment settings and
GPU allocation variables suppress automatic probing. `--render-device system`
and `--render-device egl:N` provide application-level overrides.

Most application tests and `tools/brick_rendering.py` explicitly use `system`:
this avoids benchmark overhead and preserves deliberate per-process GPU choices
when comparing renderers. `tests/test_rendering.py` exercises ranking, cache
invalidation, environment precedence and probe failures with mocked devices.

### Missing volume in a long-running process, 2026-11-27

The server started the previous evening displayed the beam and CAD geometry but
no CT volume, including after Saved views → Default camera. Read-only wslink
inspection confirmed a visible vtkVolume, a 217.88 MiB float image with valid
scalar range, nonzero opacity transfer function and the expected sample matrix.
There were no application loading errors. A separate process rendered the same
Bamboo data and saved startup camera successfully. Carl restarted the server,
after which the volume appeared correctly.

Carl subsequently confirmed that the failure appeared after hibernation. The
data are on an external disk; whether it was unmounted/remounted is unconfirmed.
The valid resident CT array and absence of loading errors favour a rendering
resource problem over a failed source read for this incident.

The exact mechanism is unresolved. The installed NVIDIA driver reports
PreserveVideoMemoryAllocations=0; loss of GPU resources across hibernation is a
hypothesis, not a demonstrated cause. A same-settings volume-input rebuild was
also tried, but occurred after Carl's restart, so it does not establish a
recovery method for the failed process. No rendering-code change was made.
Diagnostic state and independent-process captures are under
`data/inspection/missing-sample-2026-11-27/`.

### Rendering recovery

**View → Reinitialise rendering** calls `reinitialise_graphics()` on the rendering
thread. It releases the window's GPU resources, including framebuffer objects,
shader caches and mapper resources, then calls `OpenGLInit()` and renders again.
The explicit OpenGL initialization is necessary after VTK replaces its state
cache during resource release. CPU image/mesh objects, the camera and viewing
state remain in place. The action is guarded while loading a sample or while
another reset is running. Python exceptions and observed VTK errors are shown
in the interface. It operates on the existing OpenGL context; recovery from a
destroyed context is not established. Each main GUI connection, including a
browser reload, schedules the same recovery after any sample load finishes.
Trame's synchronous lifecycle dispatcher needs an explicit asyncio task here.
Never-rendered windows are skipped: no resources have been uploaded, and the
unused EGL centre-plane viewer can crash if rebuilt before its first render.
Automatic resume detection is not included.

`tests/test_rendering_recovery.py` checks repeated native resource rebuilding,
rendered volume pixels, retained CPU objects/camera/settings, visible failure
and busy guards. Real post-hibernation recovery still needs verification when
the original failure recurs.

## Early-development dependency updates

Accept newer stable dependencies when the available checks show that they work.
The lockfile records the current working environment; it is not a reason to
retain old versions indefinitely. Widen dependency bounds as needed for tested
updates. Keep Python compatibility broad unless a specific incompatibility is
found. Verification should be proportionate to early research development.

For the shared local `nim` environment, Carl installs or updates dependencies.
Do not create isolated test environments or download replacement tools without
explicit authorization. The dependency-trial tool described above creates
isolated environments and therefore requires that authorization before use.

Validation, 2026-11-24: Python 3.13.15 with the updated locked dependencies
passed all 122 Python tests, all JavaScript checks and `uv pip check`. Hatchling
built both the wheel and source archive. The browser check passed volume/plot
rendering, camera controls/playback, beam dragging, crop/level changes, reload,
and explicit pop-out return. Closing a popped-out cake window still leaves
four main-window tabs instead of five, reproducing the previously documented
pop-out lifecycle issue with the current combined Crop and resolution panel.
The assertion remains in place. Other browser steps after that assertion were
not reached. This is a historical result, superseded by later pop-out checks
recorded under UI and dock workspace structure and Panel image export. The test
runner launches Python tests from the source directory
so tests can import repository tools; its detached-panel count is corrected to
four main-window tabs while one of five panels is in a separate window.

### Single-pass transparent-margin refinement

`volume.bounds.refine_preview` scans the initial array, maps retained cell edges
to full-resolution coordinates and performs at most one finer read within the
budget. It also allows subsampled single-level data to reach native spacing
when the retained region fits. The manual crop and requested level remain
unchanged. `refinement_crop` tracks the actual finer read; `refinement_spacing`
retains the initial coarse spacing for conservative Automatic coverage checks.
The UI reports the rendered array only. The Crop and resolution panel has no
manual rendering-load cancel action.
The Open sample dialog still exposes Cancel during loading/import; its handler
sets the cooperative cancellation event. Stale requests and sample changes also
cancel work internally.

Tests cover the one-pass limit, translated anisotropic levels, stride recovery,
cancellation, colour-mapping restoration and the actual VTK array summary.

Saved array limits are applied after the client crop controller becomes ready
(`nim-crop-ready`), including a reload of a CLI-preloaded array when necessary.
This prevents the displayed saved limit from disagreeing with the initial read
budget. JavaScript checks cover that deferred startup submission.


## Linked scalar SWAXS tomography

The local Show beam checkbox is persisted with the sample's tomography settings.
It updates only the line/overlay state. `assets/tomography.js` clips the directed
beam to the visible axes to place its arrow near the incoming end, and anchors
the colourbar to the constrained image domain. Recompute these decorations on
plot/viewport changes with equality and in-flight guards; never resend images
for these updates. Export layout preserves equal physical scale and places the
colourbar beside that image domain; the captured beam annotation carries through.


`scattering/tomography.py` owns bounded scalar reconstruction, registered CT
plane requests and ray geometry. `scattering/tomography_workflow.py` owns the
latest-request worker, four-entry band/reconstruction caches, figure reuse and
per-sample settings. `assets/tomography.js` owns compact q drafts and line-only
Plotly restyles. The optional `tomography` Dockview panel opens through View.
It participates in pop-out/return, layout persistence and PNG/PDF export.

Tomograms and CT overlays use canonical sample X/Z coordinates and the same
physical scale. Acquisition orientation/reflection enters the projection normals,
not the CT overlay. CT overlays invert only image→sample. Mechanical stage angle
and fixed image orientation are separate. General axes start at the aligned CT
origin, with explicit editable axis coordinates. The supplied-sample fit is
provisional. Carl accepted its eccentric-axis interpretation after viewing the
raw motor-space sinograms; migration makes that axis explicit and retains the
original fit as provenance. The failed centred-axis comparison is documented
separately, rather than applied as a correction.

Tomography uses stored I(q) integrated over covered q intervals. Background is
the median of the outer min(30, N_X/10) points at either end of each line. Do not
normalize separate angle totals or clip background-subtracted data before FBP.
Uniform 180° scans are supported; a duplicate endpoint is omitted. The grid
is symmetric about the sample origin and bounded to roughly 520² pixels.
`iradon` uses Hann filtering and no circular-support mask. An independent
analytic Gaussian projection fixture checks signed X/Z recovery.

CT overlays use `volume/plane.py` and the shared decoded cache, independently
of the 3D crop, rendered array and viewing camera. Invert image→sample to read
the same physical Y plane. Sampling is lazy, tiled and bounded. Tests verify a
linear scalar field, sample-axis offsets, invariance to acquisition orientation,
and the forward/inverse laboratory-ray identity.

Only scan/Y, q, source, axis or registration changes schedule worker work.
X/rotation changes update the figure's ray snapshot and tiny shared ray state;
the browser coalesces `Plotly.restyle` calls for the line. Never resend both
image arrays for a ray update, and avoid after-plot/restyle feedback loops.
Display mode and Colour mapping repaint cached data. Generations, contexts and
cooperative cancellation reject stale reads; closing a tab invalidates its job.
The sample's `scattering.tomography` record saves low/high/display. Merely
opening a restored panel must not overwrite those values with initial defaults.

An explicit measurement selection retains priority over renderer-triggered
nearest-frame updates while its requested pose is unchanged. A newer manual
pose still supersedes it. This prevents a background render from undoing a
selected Y scan before that scan's measurement has loaded.


Q-map scan transitions hide the previous figure immediately on a local scan
selection. Each map request publishes a generation; the finished Plotly layout
carries that generation and its scan index. `mapRendered()` acknowledges the
actual after-plot event in browser-local `swaxs_map_rendered` state. Reveal the
figure only when requested, committed and rendered identities agree and loading
has ended. Keep the plot mounted with CSS visibility so its dimensions remain
stable. Obsolete redraws cannot acknowledge a newer request. Read errors clear
loading and leave the stale map hidden with an error message.

### CT projections in the q-band map

The q-map display modes are swaxs, ct and both. `scattering/projection.py`
computes CT line integrals (raw CT × µm) on the acquired scan grid. Use the same
`sample_to_laboratory` and `image_to_sample` transforms as the 3D view, including
rotating fine-stage deltas, reflection, axis location and all reference offsets.
Integrate trilinear samples through voxel-cell bounds. Outside rays contribute
zero; missing sampled voxels propagate NaN. This is a central-ray CT projection,
not a predicted scattering signal or a beam-footprint average.

Read a full-source OME-Zarr overview with its own 32 MiB budget, independent of
camera, rendering crop/slab, transfer function and voxel-array preference. Cache
that overview per source. `scattering/projection_cache.py` adds a bounded canonical
projection field indexed by input-axis assignment, CT height, direction (1°
brackets) and transverse ray distance. Store full-box profiles at quarter-preview-
voxel pitch and interpolate acquired rays through the field. X/axis translations
reuse those profiles; Y and angular changes lazily request missing height/direction
brackets. Reflection remaps direction/distance. Projection-volume storage is
bounded to 256 MiB and profile storage to 32 MiB. Cache keys use monotonic volume
tokens and physical geometry; clear epochs reject stale inserts. Keep the final
sampled map cache per scan/physical registration/context as a second layer. Exclude provenance and the display-only specimen
centre from geometry keys. Reuse q-band integrals across display changes and CT
projections across q-band changes. The single latest-request worker checks
sample/generation cancellation during reads and ray blocks. CT-only mode does
not read q-band integrals. Changing samples clears caches and restores SWAXS.

Both uses a lossless green–magenta PNG under a transparent heatmap, preserving
scalar arrays and coverage in a three-channel customdata buffer for hover.
Adapt that typed buffer to nested arrays in `heatmapHoverData`. Each raw channel
uses its whole-map 1st/99th-percentile range, shared between its standalone and
composite presentation; never normalize individual rows. Grey checks distinguish
missing values from black zero. Coordinate display remaps both arrays through
the same acquired-column lookup. Keep hover/picking, linked marker, fixed axes
and image export operational in every mode. Embedded PNG and colour-key
annotations are included in PNG/PDF exports.


### Registration adjustment and review

`scattering/adjustment.py` fits a shared X-origin correction and axis X/Z using
bounded Powell optimization against normalized per-angle CT/SWAXS profiles.
`fit_parameters()` puts the X correction in reference_x_um for a manual origin,
otherwise beam_shift_x_um, preserving the other offset. The review table shows
the beam X offset from the CT reference (or from the manual scan origin). It holds Y, orientation, reflection, motor
factors and the specimen-centre reference fixed. Rank/conditioning checks on
selected angle normals reject unidentifiable parameter combinations. Alternate
angle rows train the fit; the other rows are validation only. Flat/no-improvement
results never become arbitrary bound-hitting proposals. Missing values are
masked during scoring, with penalties for missing predicted support. All profile
smoothing/normalization is local to comparison arrays.

`scattering/adjustment_workflow.py` runs one latest-request, cancellable worker.
It shares a 16-entry/64 MiB measured-band LRU and the canonical projection cache with
the q-map. A separate 128 MiB CT overview is physically Gaussian-smoothed at the
chosen sigma (default max of four scan pitches and twice the overview spacing).
The user chooses scans, one q range, fitted parameters and search range.
The dialog in `scattering/ui.py` shows current/proposed numeric values, all-angle
and held-out scores, and side-by-side green/magenta overlays. Current-frame X
coordinates and common intensity ranges are used for both previews. The preview
X range is the common geometric CT/acquisition coverage at every angle, shared
between current and proposed registration. The optional X zoom toggle in the main map uses the same
coverage rule in SWAXS/CT/Both; full range is the default. It uses full-resolution
CT metadata bounds without reading voxels or recomputing projections. Zero intensity is valid; ray/volume intersections determine CT
coverage. If no common interval exists, retain the full range for diagnosis.
Display clipping leaves the scientific arrays and fitting inputs unchanged.

Estimation never changes active scientific state or project registration. Keep
an immutable baseline signature (sample context, CT source, image-axis mapping,
scan identities, complete registration) with each proposal. Close/sample changes
invalidate pending jobs/results. Queue `apply_registration_fit` through the same
SWAXS interaction queue as manual edits; validate token, current signature and
options before applying through `receive_saxs_selection`. A changed baseline or
options requires another estimate. Record the accepted method, bands, smoothing,
inputs, parameter values and scores under placement.estimation; source tooltips
recognize matching estimated values. Preserve placement.provenance originals and
clear estimation on Restore originals. New runs and browser reloads never apply
proposals automatically. Multi-axis subplot typography follows the shared plot
font policy.

Verification covers independent physical-ray vs cached projections (including
axis assignment, reflection and eccentricity), reuse under translations and new
heights, known injected parameter recovery, cancellation, stale proposals/options,
review without mutation, explicit application, persistence and restoration.


### Dialog typography and action spacing

Dialog titles share `--ui-title-size` with the application name. Section headings
use `--ui-section-size`; body controls inherit the dialog text size and secondary
text uses `--ui-small-size`. Apply these shared rules to both Quasar and native
HTML dialogs. Group related buttons in `.button-row` or the appropriate shared
actions container; `--action-gap` supplies spacing, rather than individual margins.


Typed q-band endpoints in the map, tomography and registration adjustment clamp
to the applicable scan range (the common range for a fit). Browser drafts clamp
on commit even if the server's canonical value is unchanged. Host validation
uses `clamp_q_band()` as well. Reject non-finite or collapsed/reversed bands;
include the available limits in the latter error. Scan changes clamp each bound
individually and fall back to the full range only if no increasing interval remains.


### Retaining eccentricity in radiograph-informed comparisons

The 2026-12-08 retained-eccentricity comparison is recorded in
[data/bamboo-abs.md](data/bamboo-abs.md#beam-displacement-with-eccentricity-retained-2026-12-08).
Its predecessor incorrectly replaced the accepted SWAXS axis with the near-centred
CT-acquisition axis; that interpretation is retracted. CT/radiograph pixel geometry
and empirical SWAXS-relative placement are distinct constraints. Preserve the
accepted eccentric trajectory when fitting beam displacement. For an explicit
orientation-alternative diagnostic, preserve e=Q(c-a) and verify the full rotating
centre trajectory; copying a unchanged after changing Q changes its phase.
The corrected comparison retains good agreement and gives no material improvement
to the saved beam displacement. Neither diagnostic modified the project.
