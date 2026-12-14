# Planned work

Status reviewed against the application on 2026-12-02. Coordinate evidence is
recorded in the [Bamboo/ABS notes](data/bamboo-abs.md). Mira's motor-stack
clarification and sketch were received on 2026-11-23. The motor-stack hypothesis
is implemented,
including rotating fine stages. The empirical sinusoidal correction was retired
on 2026-12-02; the beam is now fixed in the lab and acquired coordinates move
the sample stage. The CT centre is the working rotation-axis reference.
The absolute CT–SWAXS registration still needs confirmation from the beamline
scientists.

## Completed startup changes

- Removed the generated CT specimen, generator, preview script and example
  files. Startup is empty; legacy generated-sample records have no CT image.
- Added browser-local last-project recovery and an eight-project recent list.
  Explicit startup arguments take precedence, and closing a project suppresses
  automatic reopening. Errors opening unavailable projects remain visible.
- The beam is hidden without attached SAXS data.

## Voxel-array limit

The application default is 256 MiB, shared by the command-line launcher and
volume reader. A browser-saved preference overrides that default. Raising the
default is no longer an outstanding task.

## Completed UI follow-up, 2026-11-24

- Removed repeated dataset-name and voxel information from the status row;
  status and error messages remain there.
- Fixed cake intensity hover values by adapting binary customdata to ordinary
  rows in the browser. NumPy binary transport is preserved.
- Removed the standalone Resolution heading inside Crop and resolution.
- Moved the resolution chooser beside its label and abbreviated levels as
  L0, L1, etc., preserving their numbering.
- Paired the voxel-array-limit label and field in a left-aligned row; the
  numeric contents remain right-aligned.

## Completed viewer controls and panel layout

- Camera angle, slider and Play/Pause are in the viewing toolbar. Acquired
  beam position and sample rotation are selected in SWAXS measurements.
- Cropping updates the orbit pivot while leaving camera framing unchanged.
  Default camera recentres and fits the crop. Equipment views use upright orbit.
- Expandable sections show disclosure triangles; measurement details explain
  Y recorded at scan start.
- Colour mapping bounds are always visible with a Reset button.
- Crop uses one axis label per row and a concise voxel-dimensions summary.
- Crop and resolution reports the rendered array's dimensions, source level and
  size once; the separate loaded-array and refinement-history messages are gone.

## Automatic detail

Automatic is the view-dependent OME-Zarr level option. Slice thickness is a
physical distance that stays fixed while zooming; thickness, position and Freeze
region also work at fixed levels. The detachable Slice panel follows the same
plane with independent framing, zoom, panning and resolution selection. Freeze
region holds the slab on the sample while orbiting. Useful detail stays visible
during motion. Bounded asynchronous loads refine the enclosing image-aligned array from coarse to fine, reusing a
decoded-block cache. Project samples retain the mode, depth and frozen region. The design follows Neuroglancer's
view-dependent selection and depth controls; AGAVE and ChimeraX provided manual
crop/refinement comparisons. See the user guide and development notes.

Carl is satisfied with Automatic detail selection (2026-11-26); treat further
evaluation as normal application feedback rather than a separate outstanding task.

The existing-path improvements are implemented: separate required/prefetched
coverage, keep useful detail while moving, a bounded decoded-block cache,
bounded parallel reads, one settling delay and coarse-to-fine refinement.

Measured bottlenecks, experiments and progressive-rendering options are recorded
in [Auto detail performance](auto-detail-performance.md).

Brick-based rendering was evaluated for centre-prioritised chunk display and
mixed-resolution context. Neuroglancer's inspected volume-rendering path chooses
one scale for the view and prioritises visible chunks near its centre. A finer
centre with coarser context additionally needs compatible rendering/compositing.

The [first brick-rendering prototype](brick-rendering-prototype.md) demonstrates
the memory/detail trade-off and smaller local replacement cost, but has slower
orbiting and unresolved beam transparency. Further brick work is deferred;
keep the current renderer. See the NVIDIA assessment in the prototype notes
for the conditions that would justify revisiting it.

## Pop-out windows

Carl reports that opening and closing pop-outs now works well (2026-11-26).
The old window-close failure is no longer an active to-do.

## Illustrative beamline context

The Scene menu offers Sample, Sample surroundings and Endstation in the µCT
viewer. The supplied reduced CAD assembly is integrated, with a selected local
equipment mesh and our compact coloured motor stack. The first mesh bundle is
configured for download on demand as `models-v1`. Placement estimates, mesh
selection and published dimensions are recorded in the
[model notes](beamline-model.md). The motor-stage CAD, a CT arrangement with the
microscope in place, and mechanical animation remain possible later work.

## Possible first-run profiles

Consider light/laptop, medium/desktop and heavy/workstation profiles for the
voxel-array size limit and other resource settings. Defer the profile interface
until several settings justify it. These are proposed profiles, not established
hardware requirements.

## Panel image export

Implemented a shared PNG/PDF export dialog for the 3D viewer, Slice and SWAXS
plots, with physical/pixel dimensions, resolution, text size, background and
preview. Each export captures one panel. Combining panels into publication
figures remains a possible later feature.
