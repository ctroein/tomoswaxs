# Bamboo/ABS: file and coordinate investigation

Internal working notes, inspected 2026-11-18. This describes the supplied files,
not a general ForMAX file-format contract. Scan-to-sample association comes from
Mira's message and Carl's identification of this directory. Values marked
**observed** come from the files; interpretations and open questions are explicit.
Reconstruction, scientific reduction and simulation are provided by the beamline
scientists using their scripts. These notes support visualization and questions
about their supplied outputs. The companion [storage and rebinning notes](multimodal-storage.md) describe a
possible data model, not an implemented conversion.

## Files and associations

Paths below are relative to `~/src/nim/data/Bamboo/ABS/`.
`Bamboo` currently links to the external drive. There are ten HDF5 files:

| File | Role | Size |
| --- | --- | --- |
| `recon_0091.h5` | Reconstructed absorption CT for scan 91 | 43,235,542,456 bytes; 40.266 GiB |
| `Metadata_CT/Radiographs.h5` | Scan 91 metadata and recorded projection angles | 58,320 bytes |
| `Metadata_CT/Flats.h5` | Flat-field scan 92 metadata | 40,776 bytes |
| `Metadata_CT/Darks.h5` | Dark-field scan 94 metadata | 40,776 bytes |
| `Scattering data/scan-0135_eiger_integrated.h5` | Integrated scattering, scan 135 | 124,387,060,064 bytes; 115.844 GiB |
| `Scattering data/scan-0136_eiger_integrated.h5` | Integrated scattering, scan 136 | Same size |
| `Scattering data/scan-0137_eiger_integrated.h5` | Integrated scattering, scan 137 | Same size |
| `Scattering data/Metadata/scan-0135.h5` | Scan 135 motor and acquisition metadata | 1,247,786 bytes |
| `Scattering data/Metadata/scan-0136.h5` | Scan 136 motor and acquisition metadata | Same size |
| `Scattering data/Metadata/scan-0137.h5` | Scan 137 motor and acquisition metadata | Same size |

The three scattering files are three acquisitions of the same sample, rather
than three independently identified samples. Match each integrated file to the
metadata file with the same scan number. Their frame counts agree; the
integrated files do not supply the per-frame motor coordinates themselves.
Frame-index correspondence is the working association to confirm with ForMAX.

The metadata files contain external links to original camera files, e.g.
`scan-0135_eiger.h5` and `scan-0091_andor3_zyla.h5`. Those target files are absent
from the supplied directory. The integrated intensities and reconstructed CT
are stored locally in their respective files and can be read independently.

## Mira's supplied information

Mira identifies the relevant motors as `tab_x`, `tab_y`, `swaxs_x`, `swaxs_y`,
`tomo_xf`, and `tomo_zf`. CT rotation is recorded at
`/entry/measurement/pandapcap_tomo_ry`. The camera used for tomography also
measured the beam profiles, with 2560 × 2160 pixels (X × Y) and 0.65 µm/pixel.
The unfocused/full-beam centre is (675, 743); the focused-beam centre at the
sample is (1454, 949). Coordinate indexing, image orientation and precise
definitions of those centres have not been established.

The focused-minus-full centre difference is (779, 206) camera pixels, or
(506.35, 133.9) µm at that pixel size. This is an image-coordinate displacement,
not yet a signed laboratory or sample-coordinate translation.

Mira says scattering is normally intended at rotation 0° unless otherwise
agreed, and that adjacent measurements in `swaxs_x` are 5 µm apart with
overlapping beam footprints. **These particular files actually scan 90–270°.**
No numerical beam radius or profile was found in the inspected metadata.

### Motor-stack clarification received 2026-11-23

Mira supplied `data/Motor_stack_combined_formax.jpg` (outside the repository)
and a further explanation. CT was acquired with the sample at the full-beam
centre. SAXS line scans use swaxs_x, with tomo_ry increments between lines.
The sketch places tomo_zf and tomo_xf above tomo_ry, and swaxs_x and swaxs_y
below it. It labels the beam direction Z and the vertical direction Y.
The sketch does not locate tab_x/tab_y within the stack.

Mira explicitly states that tomo_zf is transverse to the beam at 0°/180°,
whereas tomo_xf is transverse at 90°/270°. Thus their horizontal projection
depends on rotation; their names must not be interpreted as fixed laboratory
axes. At intermediate angles, both contribute. The focused/full-beam camera
offset is a translation used for registration, not an extra rotation or an
offset to apply to the SAXS detector's q/azimuth axes. Her wording also mentions
beam centres on different detectors; the earlier two supplied pixel positions
were both described as Zyla measurements. No new detector pixel coordinates
were supplied, so do not reinterpret those two positions as belonging to
different detectors.

For a model using the reconstruction's rotation axis as origin, a candidate
horizontal beam-coordinate relation is:

```text
beam_X(theta) = B_X - s_swaxs_x * delta_swaxs_x - s_tab_x * delta_tab_x
                  - s_zf * delta_tomo_zf * cos(theta)
                  - s_xf * delta_tomo_xf * sin(theta)
```

All deltas here are SAXS minus CT motor positions converted to µm. The signs
and reconstructed-image orientation must be established in one shared
convention. `B_X` includes the registered beam/reference-origin displacement;
do not independently add a second camera-centre correction to it. The upper
stage deltas are used because the CT reconstruction already contains the sample
with its CT alignment settings. This equation assumes tab_x is a fixed
laboratory translation, which the sketch does not establish. It is a proposed
model, not a validated transform. Vertical translations and their signs need
the same explicit beam-relative-to-sample convention.

Before the stack-model update, the implementation used constant user-supplied XY coefficients
for every motor, with tomo_xf along fixed laboratory X and tomo_zf zero.
That could not represent the clarified stack geometry. However, scan 135 differs
from CT by only −0.04 µm in tomo_xf and −16.18 µm in tomo_zf. Correcting the
angle dependence of these deltas cannot alone resolve the approximately
815 µm X profile discrepancy reported below. A justified mapping from the
reconstruction origin to the camera/rotation-axis reference remains necessary.

Mira calls the scan-title counts numbers of points and describes 420
measurements per line. The files contain 421 × 51 measurements, including both
endpoints at 5 µm and 3.6° spacing. Retain the verified file grid; record this
terminology discrepancy rather than dropping a point or changing spacing.
The sketch's “swaxs_y (not used)” does not remove the differing Y snapshots
between scans 135–137; it is consistent with Y remaining fixed within each
X/rotation mesh, but that interpretation has not been explicitly confirmed.

## CT organization and physical metadata

The reconstructed array is `/data/recon_abs`, shape `(1486, 2697, 2697)`,
little-endian float32. Storage is contiguous, uncompressed; the array occupies
43,235,520,696 bytes. Partial reads should select regions rather than loading
the entire array.

The dataset named
`/metadata/reconstructed_vol_dimensions_Z(number-of-slices)_X(width)_Y(height)`
contains the string `(1486, 2697, 2697)`. This declares Z/X/Y terminology, but
there are no dimension scales or axis attributes on the array. Equal second
and third dimensions prevent shape alone from distinguishing their orientation.
The viewer currently maps image Z to laboratory Y as a working assignment.
The physical axis permutation and signs still need beamline confirmation; see
the axis-label follow-up under Questions for Mira / ForMAX.

Selected `/metadata/` values:

| Dataset | Stored value |
| --- | --- |
| `pixel_size_cm` | `6.5e-05` = 0.65 µm |
| `energy_keV` | 20.759 |
| `sample-detector_dist_cm` | 8 |
| `recon_algorithm` / `recon_filter_name` | `gridrec` / `parzen` |
| `phase_retrieval` | string `no` |
| `rotation_center_actual` / `rotation_center_expected` | 1351 / 674 |
| `tomo_xf_proj_mm` / `tomo_zf_proj_mm` | approximately 1.304495 / −0.482420 |
| `flat_scan_number` / `dark_scan_number` | strings `92` / `94` |
| `flats_used_for_ffc` / `darks_used_for_ffc` | strings `50 to 399` |
| `Acquisition_parameters` | `rotaryscan 11.0 0.1 0.5 0.015 0.03` |

If the declared pixel size applies isotropically to this reconstruction, its
voxel-count extents are 965.90 × 1753.05 × 1753.05 µm in stored dimension order.
This does not establish the volume origin or its position in the beamline.
The reconstruction's 2697-pixel transverse dimensions also differ from the
reported 2560-pixel camera width. We need the reconstruction/stitching/cropping
history before translating camera pixels into reconstructed voxel indices.

`Radiographs.h5` has 1800 recorded projection angles, from approximately
11.033363° to 190.933124°, with median increment 0.0999993°. Its start-positioner
snapshot says `tomo_ry ≈ 360°`, so that snapshot is not the projection-angle
array. Projection trigger spacing is approximately 0.045 seconds.
Flat and dark metadata each contain 400 points; their table X positions are
approximately −7.97127, compared with −2.97059 for radiographs.

## Scattering acquisition coordinates

All three metadata files have exactly this `/entry/title`:

```text
mesh swaxs_x -3.1 -1.0 420 tomo_ry 90.0 270.0 50 0.05 False False
```

The observed array lengths and motor trajectories support 420 X intervals
(421 measurements per row), and 50 rotation intervals (51 rows):

```text
n = 421 * row + column
row = 0..50; column = 0..420
nominal swaxs_x = -3.1 + 0.005 * column
nominal tomo_ry = 90 + 3.6 * row
421 * 51 = 21471 measurements per scan
```

Rows traverse X in the same direction, from about −3.1 to −1.0. Interpreting
linear positions as mm makes the nominal step 5 µm and span 2.1 mm, consistent
with Mira's message. **The motor datasets have no units attributes**, so the
motor-unit and sign conventions still need explicit beamline confirmation.
The last title arguments have not been interpreted beyond the observed
`albaem-e01_ti` array being uniformly 0.05.

| Scan | Start timestamp as stored | End timestamp as stored | `swaxs_y` snapshot |
| --- | --- | --- | --- |
| 135 | 2026-04-30 19:20:15.737437 | 2026-04-30 21:53:58.771412 | −2.12355 |
| 136 | 2026-04-30 22:00:34.756129 | 2026-05-01 00:34:20.713147 | −2.04650 |
| 137 | 2026-05-01 00:34:21.519322 | 2026-05-01 03:07:51.495964 | −2.19220 |

The Y offsets from scan 135 are +0.07705 and −0.06865 raw motor units. If mm,
these are +77.05 and −68.65 µm. **Interpretation:** three offset X/rotation
scans, different Y sampling locations, as also discussed with Carl. The physical direction and sample
coverage of those offsets remain unconfirmed. This is not a dense independent
X/Y/rotation grid.

Start-position snapshots at `/entry/instrument/start_positioners/`:

| Motor | CT radiographs | Scan 135 | Scan 136 | Scan 137 |
| --- | ---: | ---: | ---: | ---: |
| `tab_x` | −2.970590 | −2.098675 | −2.098830 | −2.098935 |
| `tab_y` | −36.7157025 | −40.709060 | −40.709015 | −40.7090025 |
| `swaxs_x` | −0.248700 | −0.005000 | −1.000800 | −1.000550 |
| `swaxs_y` | −5.853250 | −2.123550 | −2.046500 | −2.192200 |
| `tomo_xf` | 1.304495 | 1.304455 | 1.304460 | 1.304475 |
| `tomo_zf` | −0.482420 | −0.498600 | −0.498620 | −0.498630 |
| `tomo_ry` | 360.000019 | 90.000019 | 270.000008 | 269.999973 |
| `swaxs_ry` | 180.0001 | 180.0001 | 180.0001 | 180.0001 |

Keep the raw snapshots as well as any derived offsets. For example, scan 135's
`swaxs_x = −0.005` snapshot is outside the actual scan range. A snapshot must
not replace per-frame coordinates or be treated as a universally valid origin.

Per-frame arrays, all length 21471 and float64, under `/entry/measurement/`:

| Dataset | Observed role / limitation |
| --- | --- |
| `swaxs_x` | Recorded motor position; steps jitter around 0.005 |
| `tomo_ry` | Recorded rotation, with a few row-start anomalies below |
| `pcap_fast_axis` | Closely matches `swaxs_x`; likely a separate acquisition/processing representation, precise definition unconfirmed |
| `pcap_ts_trig` | Large second-like timestamps, consistent with Unix epoch interpretation |
| `albaem-e01_ch1`, `albaem-e01_ch3` | Recorded monitor channels; physical roles, units and normalization use unconfirmed |
| `albaem-e01_ti` | Constant 0.05; acquisition-time interpretation to confirm |

These measurement datasets are hard links to corresponding instrument datasets.
There are no per-frame `swaxs_y`, `tab_x/y`, or `tomo_xf/zf` arrays in these files.
The maximum `pcap_fast_axis` versus `swaxs_x` differences are about 0.000150,
0.0000963 and 0.0000552 raw units for scans 135, 136 and 137 respectively.

Compared with the nominal row angle, only these points differ by more than 0.01°
(indices are zero-based):

| Scan | Frame index | Recorded angle | Nominal row angle |
| --- | ---: | ---: | ---: |
| 135 | 6315 | 140.3999895° | 144.0° |
| 135 | 11367 | 183.5999939° | 187.2° |
| 136 | 6315 | 140.4000378° | 144.0° |

Each is the first point of a new 421-point row and retains the preceding row's
angle. Whether this is a stale readback or a real exposure-angle issue needs
confirmation. Preserve the values and flag them; do not silently correct them.

Stored ISO timestamps lack a timezone. Interpreting the first scan-135 trigger
as Unix seconds gives 2026-04-30 17:20:20.516 UTC, consistent with a first exposure
a few seconds after the stored start time if that time is Swedish summer time.
That timezone interpretation is an inference. Median trigger intervals are
about 0.416 seconds, substantially longer than 0.05; retain actual timestamps.

## Integrated scattering arrays

All three integrated files have the same paths, shapes, dtypes and q/azimuth
coordinates. Let `one=/entry/default/data1d/orig/` and
`two=/entry/default/data2d/orig/`:

| Path suffix | Shape | Contents |
| --- | --- | --- |
| `one/I` | `(21471, 2000)` | Stored 1D curve per measurement |
| `one/I_errors` | `(21471, 2000)` | Supplied uncertainties; exact definition to confirm |
| `one/q` | `(2000,)` | q bin centres, units attribute `1/angstrom` |
| `one/norm` | `(2000,)` | Static 1D normalization array |
| `two/cake` | `(21471, 180, 2000)` | Azimuth/q cake per measurement |
| `two/cake_errors` | Same | Supplied cake uncertainties |
| `two/q` | `(2000,)` | Identical to `one/q` |
| `two/azi` | `(180,)` | Azimuth centres 1°, 3°, …, 359°; units `degrees` |
| `two/norm` | `(180, 2000)` | Static 2D normalization array |

All these arrays are little-endian float64. NXdata `axes` attributes are
`[".", "q"]` for 1D and `[".", "azi", "q"]` for cakes: the measurement axis
is unnamed. `/entry` has default `data1d`; resolve the actual nested paths
explicitly rather than assuming that string directly names an NXdata group.

q centres run from 0.00012765875 to approximately 0.51050734125 Å⁻¹ with step
0.0002553175 Å⁻¹. In nm⁻¹ these are 0.0012765875 to 5.1050734125, step
0.002553175. Bin edges are not stored. Half-step boundaries would be a derived
convention, to record explicitly if adopted.

Intensity/error arrays are chunked in five-measurement blocks: `(5,2000)` and
`(5,180,2000)`, without compression. One cake is 2,880,000 bytes (2.747 MiB);
one five-frame cake chunk is 14,400,000 bytes. `cake` and `cake_errors` each
allocate 61,848,000,000 bytes, explaining most of the file size. A curve is
only 16,000 bytes. GUI readers should request selected measurements/chunks.

### Normalization and uncertainty observations

Sampled frames: 0, 210, 10735 and 21470 from each scan. All sampled I/cake values
were finite and nonnegative; this is not an exhaustive data-quality audit.
`one/norm` is zero in q bins 0–35, and `two/norm` is zero in 117827/360000 cells
(32.73%). Those cells require coverage-aware treatment rather than interpreting
every stored zero as a measured zero intensity.
The first q centre with nonzero 1D normalization is 0.00931908875 Å⁻¹.

The cake values are on a very different numerical scale from the stored I(q).
For the middle sampled frame (10735) in each of the three files, the following
empirical relation reproduces I(q) to maximum absolute differences below 5e−14
on bins with nonzero `one/norm`:

```text
I[q] = sum_phi(cake[phi,q] * norm2d[phi,q]) / norm1d[q]
```

In these files `norm1d[q] / sum_phi(norm2d[phi,q])` is approximately
177777777.7777778 on supported bins. A plain angular mean, or a weighted mean
whose denominator is simply `sum(norm2d)`, therefore does not reproduce I(q).
Retain both supplied normalization arrays. Their physical meaning, the scale
factor, and any absolute-intensity units have not been established.

Rechecked on 2026-11-23 using the saved frame 10735 exports from all three
scans: maximum absolute I(q) residuals are 4.97e−14, 3.55e−14 and 4.62e−14.
The ratio is numerically equal to `1 / (75e-6 m)**2`, the inverse area of a
75 µm square pixel. This suggests an area convention in the upstream reduction,
but does not establish that convention or the physical intensity units. The
recorded azint commit could not be found in the public maxiv-science/azint
repository. Current [azint source documentation](https://maxiv-science.github.io/azint/azint-reference/)
normalizes its returned intensity during integration; its current normalization
arrays do not explain the differing 1D/2D conventions in these older files.
Do not divide the stored cake or I(q) by their normalization arrays again, or
silently apply an inferred pixel-area correction. The viewer preserves the
stored values and labels the cake colour scale as stored intensity.
After the original HDF5 files became available again on 2026-11-23, five frames
per scan (0, 210, 10651, 10735 and 21470) were checked directly. Their weighted
cake-to-I(q) relation agrees to relative L2 residuals below 1.6e−15; the largest
absolute residual is 1.37e−12 in a brighter sample frame. All three saved frame
10735 exports match the source arrays exactly. The application reader returns
the source cake and I(q) unchanged in covered bins and masks unsupported bins.
The 15 checked frames include covered zeros, with no covered negative or
non-finite intensities. All three coverage arrays have the same 117827 missing
bins and the same pixel-area scale ratio. This is a sampled consistency check,
not validation of the upstream reduction or absolute intensity calibration.
Numerical details are in `data/inspection/bamboo-abs/normalization-recheck.json`
outside the repository.

Cake display: positive finite values use log10 and the Magma scale. Grey cells
and the “No data” legend identify unavailable/non-finite values, including bins
with no normalization coverage. Covered zero intensity is turquoise, separately
labelled and hoverable. Negative finite values, if encountered, use a third
categorical colour because a real logarithm is undefined there. Missing cells
are not interpolated across.

Applying the usual independent-error quadrature to `cake_errors * norm2d`
does **not** exactly reproduce `I_errors`: middle-frame relative L2 differences
are approximately 4.44%, 4.38% and 4.32%. Error semantics, pixel-splitting
correlations and processing details need investigation before uncertainty rebinning.

### Processing provenance

`/entry/azint/input/` records `program="C++Azint"`, version
`commit 446eba533e22fd6d8dd52286e7a934fa174063dd`, `n_splitting=8`,
`polarization_factor=0.997` and literal `error_model="possion"`.
Processing dates differ: scan 135 on August 18, scans 136 and 137 on August 17,
2026; acquisition was April 30–May 1.

`/entry/eiger/poni` embeds this detector geometry text:

```text
Detector: Eiger2_4M
Detector_config: { }
Distance: 2.51834
Poni1: 0.0895356
Poni2: 0.0815797
Rot1: -0.000468653
Rot2: 0.000225302
Rot3: 1.43338e-11
Wavelength: 5.97255e-11
```

The geometry's filename attribute and `mask_file` reference beamline paths
ending in `saxs-122.poni` and `saxs-mask_2026_122.npy`. The geometry text is
embedded, while the mask content is not. Preserve both the text and original
path references. No intensity units, sample identifier, or explicit CT
registration transform were found in the integrated-file headers.

## Questions for Mira / ForMAX

1. What is the transformation from the listed motor positions and camera
   centres to sample coordinates, including signs, stage order and rotation
   pivot? How do `swaxs_ry=180°` and `tomo_ry` combine physically?
2. Which reconstructed array direction is the physical rotation axis? What
   stitching/cropping/flipping led to the reconstructed dimensions and centres
   1351/674, and how are camera pixel coordinates transferred to this array?
   Axis-label follow-up (2026-11-24): Carl observes that Crop's image Z is the
   direction called Y in the ForMAX viewer/laboratory frame, suggesting X/Z/Y
   labels for the three current Crop rows. The supplied reconstruction metadata
   calls its slice direction Z (`Z(number-of-slices)_X(width)_Y(height)`), and
   the current image-Z-to-lab-Y alignment is a working assignment. Confirm with
   the beamline scientists whether this slice direction is physically ForMAX Y,
   and establish the full axis permutation and signs before treating the alignment as verified.
   Distinguish stored array order, reconstructed-image axes and laboratory axes
   explicitly in the agreed convention.
   UI follow-up (2026-12-01): Crop now applies the sample's existing axis
   assignment, including signs, in its zero-rotation laboratory frame. For the
   current assignment its Y row uses image Z and its Z row uses reversed image Y.
   This follows the viewer model without changing the imported array or claiming
   independent confirmation of the physical assignment.
3. Which CT coordinates/regions do the sampled `swaxs_y` locations cover?
   What were the beam footprint and
   positional uncertainties?
4. Does integrated frame n correspond exactly to metadata measurement n?
   Which of `swaxs_x` and `pcap_fast_axis` should locate each exposure? How should
   the three anomalous angle readbacks be treated?
5. What corrections and normalization distinguish `cake`, `I`, and their norm
   arrays? What are the intensity and uncertainty units/definitions? Which
   monitor channel, if any, should be applied to these already processed arrays?
6. Does “rebinning” refer to averaging nearby parallel paths represented by a
   display region at the current zoom? What weights account for the beam profile
   and overlapping footprints? What should the measured and proposed
   single-scattering simulated displays represent, and which scripts/results
   should the viewer consume?

## Inspection record and reproducibility

Source files were opened read-only with installed `h5ls`/`h5dump` 1.14.6 and
small numeric exports analyzed using NumPy. The complete CT and scattering
volumes were not loaded into RAM or scanned. All small motor arrays were read;
the intensity sampling extent is stated above.

Generated inspection material is outside the repository at
`~/src/nim/data/inspection/bamboo-abs/`: full header/storage/attribute dumps for
all ten files, scalar metadata dumps, motor arrays, `summary.json`, `checks.json`,
and one representative frame per scan in `.npz` form. The extraction script is
retained there as `inspect_bamboo_abs.py`; it does not modify source HDF5 files.
`verify_relationships.py` rechecks shapes, shared coordinate/normalization arrays,
the angle exceptions and the sampled cake-to-I relation from the small exports.
The exported arrays are working inspection material, not a new science format.

Example commands, from `Bamboo/ABS`:

```bash
h5ls -r 'Scattering data/scan-0135_eiger_integrated.h5'
h5dump -pH 'Scattering data/scan-0135_eiger_integrated.h5'
h5dump -d /entry/title 'Scattering data/Metadata/scan-0135.h5'
h5dump -d /entry/default/data1d/orig/I -s 10735,0 -c 1,2000 'Scattering data/scan-0135_eiger_integrated.h5'
```

For `h5dump` subsets, put `-s`/`-c` immediately after the corresponding `-d`,
before output-format options. This was required by the installed CLI parser.

## Viewer extent sanity check (2026-11-19)

### Rotation-reference review (2026-11-23)

Historical interpretation, superseded by the fixed-beam review below.

A further check uses every stored I(q) curve in scans 135 and 136, averaging
over 0.05 < q < 0.2 Å⁻¹. For each of the 51 angle rows, subtract that row's
median, clip negative excess to zero and calculate its weighted centroid in
nominal swaxs_x (µm). Least-squares fits to
`a + b*cos(theta) + c*sin(theta)`, with theta the nominal motor angle, give:

| Scan | a (µm) | b (µm) | c (µm) | RMS residual (µm) |
| --- | ---: | ---: | ---: | ---: |
| 135 | −1922.0291 | 518.5493 | 372.1916 | 2.6386 |
| 136 | −1925.0484 | 512.3310 | 368.8938 | 2.6667 |

This is a modal-intensity centroid, not a direct measurement of the sample's
mass centre. Nevertheless, the consistent roughly 630–640 µm sinusoidal
amplitude strongly supports a significant displacement of the scattering
feature from the physical rotation axis. It cannot be explained by the roughly
16 µm change in the upper alignment motors between CT and SAXS. In CT slice 543,
the positive-intensity centroid is about (8.4, 20.6) µm from the array centre;
visual inspection also places the object near the array centre. CT density and
SAXS centroids need not coincide, but the present evidence does not justify
treating the CT array centre as the physical rotation axis.

Separate three concepts before revising registration: reconstructed array
origin, physical rotation-axis location, and specimen position relative to that
axis. A constant beam shift and rotation-dependent fine-stage deltas alone do
not establish these. The CT-to-viewer rotation currently uses the array centre.

The reconstruction's acquisition timestamps and fine-stage positions exactly
match Radiographs.h5. A mismatched CT scan is not supported by those checks.
However, `rotation_center_expected=674`, `rotation_center_actual=1351`, and
reconstruction width 2697 need their original processing definitions. The
arithmetic `2697 = 2*1349 - 1` suggests investigating padding/cropping conventions,
but does not establish a particular reconstruction procedure. Do not subtract
full-camera beam coordinates from these centres without identifying their
coordinate frames. The original Zyla file containing camera/ROI metadata is an
unavailable external-link target in the supplied metadata bundle.

Clarification needed from the beamline/reconstruction workflow: where is the
physical rotation axis in the final reconstructed XY array, how are original
Zyla coordinates transformed into that array (ROI, padding/cropping, flips and
angular origin), and where do tab_x/tab_y and swaxs_ry sit relative to the sketch?
swaxs_ry is approximately 180° in both CT and SAXS snapshots. Its relevance to
motor direction signs depends on the unprovided stack geometry.

### Provisional sinusoid-derived registration test

Retired on 2026-12-02 at Carl's request. Both measurements use tomo_ry; the
current viewer uses a fixed lab beam and a centred-CT stage model without this
angular correction. The fit below remains an observation about scattering
profiles, not a physical rotation-axis estimate. Its earlier GUI correction is
historical. Current alignment checks are recorded below when available.

At Carl's request, the implemented stack model was tested using all 51 line
profiles in scan 135. Mean I(q) over 0.05–0.2 Å⁻¹ supplies each profile; weights
are positive excess above its row median. Fit even-indexed angle rows to
`A + B*cos(theta) + C*sin(theta)` in the current **beam-coordinate** mapping,
including the rotating fine-stage corrections. The fitted coefficients are
(-296.4534, 500.2100, 372.7972) µm. Odd-indexed rows, excluded from the fit,
have 3.1317 µm RMS and 13.1359 µm maximum absolute centroid residual.

CT slice 543 is retained from the existing Y mapping, at −129.675 µm. The
positive reconstructed intensity has aligned X/Z centroid
(8.4061, −20.6294) µm. Using the implemented transform
`R_y(theta) * (aligned_image - pivot)`, the candidate parameters are:

| Parameter | Candidate (µm) |
| --- | ---: |
| CT offset X | +296.4534 |
| Trajectory correction X (JSON `pivot_x`) | −491.8039 |
| Trajectory correction Z (JSON `pivot_z`) | −393.4266 |

Correction after GUI testing: these coefficients must be applied to beam X as
`pivot_x*cos(view_angle) + pivot_z*sin(view_angle)`, leaving the rendered CT
centred. The initial implementation instead translated the CT by `-R*pivot`.
Although that preserved the relative transverse ray geometry used by the
profile comparison, it made the specimen orbit around a distant point in the
GUI. It was incorrect for the intended centred CT viewer. The fitted sinusoid
does not independently establish a physical axis location in the reconstruction.
The coefficients and constant X offset retain their numerical values; only the
coordinate-frame representation changes. The helper also restores the camera
focal point to the CT centre while retaining view direction and zoom.

All other reference positions, factors, camera shifts, Y mapping and image-axis
orientation remain those of the existing Bamboo starting estimate. The constant
term requires the fitted CT offset X; changing only the rotation axis cannot
remove it. A scattering centroid is not independently a physical axis marker:
this derivation assumes its average location corresponds to the positive CT
centroid in this slice.

CT projection **shapes**, which were not fitted, support the candidate. Positive
CT voxels are projected geometrically into the 5 µm SAXS coordinate bins. Median
Pearson correlation with the measured SAXS profiles over all 51 scan-135 angles
improves from −0.2872 to 0.9299. Relative-amplitude plots at held-out angles
93.6°, 180° and 266.4° show the previously displaced signal regions overlapping.
Fine CT features and SAXS contrast remain different, as expected for distinct
measurements; correlation does not validate absolute intensity normalization.

Without refitting, apply the same registration to scans 136 and 137 at 90°,
126°, 180°, 234° and 270°. Their existing Y coordinates select CT slices 661
and 437 respectively. Centroid residual RMS is 4.6506 and 7.7359 µm; shape
correlations span 0.8425–0.9574 and 0.8328–0.9670. This cross-scan agreement is
evidence for a useful provisional registration, not independent metrology of
the physical axis or proof of the camera-origin convention.

Reproducible scripts and results are in
`data/inspection/bamboo-abs/registration-review/` outside the repository:
`estimate_axis.py`, `check_axis_transfer.py`, `plot_axis_comparison.py`,
`135-axis-estimate.json`, `axis-transfer.json`,
`135-candidate-placement.json` and `axis-alignment-comparison.png`.
The inspection scripts save the candidate separately. Carl subsequently asked
for those parameters to be applied to the test project; the application does not
automatically apply that dataset-specific fit to other projects or samples.

### Earlier single-row extent comparison

The current ForMAX hypothesis retains the angle-dependent upper-stage
projections, with no empirical angular correction. The constant-factor model
remains available for custom registrations. Per Carl's working assumptions,
swaxs_y and tomo_ry share the vertical direction, tomo_xf is a centring stage,
and swaxs_ry has no further effect at 180°. A different swaxs_ry snapshot is
flagged for beamline clarification. The table/Y snapshots are retained as data,
including differences between separately acquired Y scans.

The current imported CT has XYZ dimensions 2697 × 2697 × 1486 and 0.65 µm
spacing. Its voxel-edge X/Y bounds are −876.525…876.525 µm and Z bounds are
−482.95…482.95 µm. Each SAXS line spans 2100 µm (421 positions, 420 × 5 µm).
That is 346.95 µm wider than a single image-X interval. Offsets or signs cannot
make that complete interval fit inside image X while retaining those scales.
The comparison also needs the sample rotation: with image Z aligned to lab Y,
the CT box projects to lab-X width 1753.05 × (|cos(theta)|+|sin(theta)|) µm.
An axis-aligned CT box at 90° or 180° is still narrower than the complete scan;
at intermediate angles the projected box may be wider. Scanned background or
reconstruction cropping could explain this, but neither is established by the
available metadata. No coordinate rescaling or filtering of outlying scan
positions is justified just to force agreement with these bounds.

With the starting estimate before the sinusoid-derived correction, scan 135
mapped to X −1473.075…626.925 µm,
Y −129.7575 µm. The offset of that range remains unvalidated. This is a physical
registration uncertainty, not a unit conversion between raw mm and displayed
µm: a raw swaxs_x step of 0.005 is consistent with Mira's stated 5 µm.

A direct profile comparison at the nominal 180° SAXS row adds evidence that the
entire scan range is not a sample-width measurement. For scan 135, mean I(q)
over 0.05 < q < 0.2 Å⁻¹ is near 6.08 for most positions, rising to 15.15 in a
localized region. Positions above median + 20% of peak contrast span columns
87–178 (raw swaxs_x −2665…−2210 µm). The CT slice at index 543 (chosen using the
current Y estimate) has a positive projected-density feature near its centre.
Baseline-subtracted positive profile centroids lie at approximately −815 µm
under the current SAXS mapping and −1 µm in the CT at 180°. This suggests a
substantial X offset error in the starting estimate. These are different
modalities, and the Y estimate and feature correspondence are unconfirmed;
centroid matching is not sufficient evidence for automatically correcting the
registration. The measurements and image scales have not been changed.


## Fixed-beam review (2026-12-02)

Carl confirms tomo_ry as the working rotation motor for both acquisitions.
The laboratory beam is now fixed; swaxs_x/y translate the sample assembly, and
the fine-stage reference differences rotate above tomo_ry. The CT array centre
is the current rotation-axis reference. The empirical sinusoid correction is
retired, including its editable controls and the approximate-X lock. This does
not establish the reconstruction's physical origin.

A read-only check of all stored I(q) curves in scans 135–137 repeats the
0.05–0.2 Å⁻¹ band calculation, with positive excess above each row median.
Fits to acquired motor-X centroids give the following coefficients for
`a + b*cos(theta) + c*sin(theta)` (µm):

| Scan | a | b | c |
| --- | ---: | ---: | ---: |
| 135 | −1922.03 | 518.55 | 372.19 |
| 136 | −1925.04 | 512.34 | 368.90 |
| 137 | −1929.35 | 510.11 | 370.01 |

The CT comparison uses the saved image-Z-to-lab-Y assignment and the existing
Y mapping, including the 133.9 µm beam-centre shift. A 16 MiB L4 preview supplies
the corresponding rows (33, 41 and 27). Positive CT intensity centroids are
roughly X=13–17 µm and Z=−24…−30 µm from the image centre. Without the retired
angular correction, their projected centroids differ from the mapped SWAXS
centroids by 441–446 µm RMS over angle. The fitted constant X offset of
296.4534 µm has been retained; no further registration has been fitted or
applied to the source project by this check.

Bounding nonzero CT voxels is a weak test: the median fraction of SWAXS excess
inside those projected bounds is above 99%, but an illustrative positive CT
threshold of 0.0002472 reduces it to 1–6%. Low-density reconstruction background
can therefore make the volume bounds look reassuring while its visible material
is elsewhere. Neither threshold is a segmentation or registration standard.

Observation: the repeatable SWAXS sinusoid survives removal of the old
correction. Its cause is still unresolved. Different modality weighting,
reconstruction origin conventions and the provisional motor/camera mapping
have not been separated by this check. In particular, use of the same rotation
motor does not by itself supply the reconstructed array's offset from that axis.
Do not infer a replacement mechanical pivot from these centroids.

Reproducible script and numeric results are in
`data/inspection/stage-frame-20261202/alignment.py` and `alignment.json`.
The GUI checks in that directory use a scratch project and leave the supplied
CT, scattering files and original project unchanged.


## Diagnostic SWAXS slice reconstruction (2026-12-02)

At Carl's request, scalar filtered back-projection was tested to recover the
outer shape, rather than interpret local scattering quantitatively. Source files
and the application/project settings were unchanged. Investigation dependencies
scikit-image 0.26.0 and SciPy 1.18.1 were installed by Carl in the shared environment;
application requirements and the lockfile were unchanged.

`data/inspection/swaxs-shape-reconstruction-20261202/reconstruct.py` reads all
stored I(q) curves in scans 135–137 once, caching three q-band integrals:
0.015–0.05, 0.05–0.2 and 0.2–0.5 Å⁻¹. It subtracts the median of the first/last
30 X positions at each angle, without clipping before reconstruction or
normalizing angle-dependent totals. The ray coordinates use the current constant
registration offset and subtract rotating fine-stage displacement. The 270°
endpoint is excluded so the reconstruction uses 50 equally weighted directions
over 180°. Data are interpolated onto a symmetric 5 µm grid and reconstructed
with `skimage.transform.iradon`, a Hann filter, and no circular support constraint.
An off-centre phantom checks image handedness and centre through a Radon/inverse
Radon round trip. No CT shape or origin-offset hypothesis constrains the
SWAXS reconstruction. Its absolute position still uses the existing constant
registration, including the previously fitted X offset.

The two lower q bands give coherent outer shapes at all three Y levels.
The coefficient of variation of each complete X-line signal across angle is
1.9–5.1% for the lowest band and 6.8–9.7% for the middle band. Forward projection
of these reconstructions has 3.4–6.0% relative L2 error against the input
sinograms. This is a consistency check using the same measurements, not
independent validation. The high-q band varies more strongly (13–28% CV);
its corresponding reprojection error is 15–26%.

Intersection of projection-support strips supplies a convex outer envelope,
using smoothed profiles above the larger of five background-noise standard
deviations or 5%/10% of each profile peak. These envelopes are displayed
separately from reconstructed intensity; they cannot establish concavities.
The low-q 5% envelopes span approximately 540×500, 585×515 and 505×470 µm
in stage-frame X×Z for scans 135, 136 and 137. Finite beam width and the
signal threshold can broaden or contract these outlines.

`compare_outlines.py` smooths CT to 5 µm before extracting connected filled
outer masks. It compares translated, unscaled CT masks with SWAXS envelopes.
With CT thresholds of 5–10% of the smoothed peak, the preferred relative image
turns are about 54–68° clockwise under the present axis conventions, rather
than 11°. Shape-overlap Dice scores are approximately 0.86–0.96 after turning.
This remains a threshold-dependent shape comparison of fairly rounded objects,
using the existing unvalidated Y mapping; it is not an established motor-angle
correction. The 20% CT threshold fragments the sample and is unsuitable for
an outer-shape comparison. No angular or registration correction was applied.

The side-by-side CT images in `reconstructed-shapes.png` use the separate
440.05 µm X/Z origin-offset hypothesis for their display placement, without
an angle correction. `outline-orientation.png` independently centres the
outlines to compare shape and orientation, with no rescaling. Numeric results,
cached band integrals and scalar reconstructions are saved alongside the scripts.


## Coordinate-convention and reflection review (2026-12-02)

The previous 54–68° outline turns were descriptive fits under one handedness,
not established CT–motor angle corrections. That search only covered image
turns from −90° to +90° and omitted reflections. A further review tests a full
360° and both handedness choices, with no change to application/sample state.

Current data transformations:

- HDF5 import selects ZXY from the presence of the descriptive
  `reconstructed_vol_dimensions_Z(number-of-slices)_X(width)_Y(height)`
  metadata field. `Hdf5Blocks` consequently transposes the stored two slice
  dimensions on import. The existing NGFF provenance confirms `source_axes=zxy`.
- The image-Z-to-lab-Y assignment maps image X to lab X and image Y to −lab Z
  at zero sample angle. Thus the current raw CT slice uses X=first slice index,
  Z=minus the second index, with the origin provisionally at the array centre.
- The SWAXS scalar reconstruction uses ray position
  `s=X*cos(theta)+Z*sin(theta)`, with positive plotted Z upward. An independent
  analytic point-projection test (not using the forward Radon implementation)
  reconstructs the prescribed (350,200) µm location at (350,200) µm. This validates
  the chosen numerical convention, not its unprovided physical relationship
  to the CT export.

Swapping the two CT transverse array dimensions is an orientation-reversing
map: in the current aligned coordinates it gives (X,Z)→(−Z,−X). Reversing the
angular sign also mirrors a scalar reconstruction, since changing theta to
−theta in the projection formula is equivalent to changing Z to −Z. Reversing
only the scan-X sign instead gives a 180° image turn when all ray coordinates
are reversed. These alternatives must not be conflated. The reconstruction
file provides no dimension scales, signed physical axis attributes, projection
ROI or export transform to resolve them. Equal transverse dimensions prevent
a shape-only check of the stored dimension order.

`data/inspection/coordinate-conventions-20261202/check_handedness.py` compares
centred, unscaled CT outlines with SWAXS envelopes over a full turn, including
reflection. For the lowest q band and lower CT threshold, Dice overlap scores
without/with reflection are 0.9105/0.9107 (135), 0.9091/0.9099 (136), and
0.9379/0.9405 (137). The reflected outline fits slightly better but the small
improvement is insufficient to establish physical handedness. The middle band
has the same weak preference. Full-turn searches also expose near-180°
alternatives because these outer shapes are fairly rounded.

An independent forward-projection comparison uses CT density and filled outer
CT masks, comparing each predicted/measured line profile after centring its
shape. This excludes the uncertain origin and modality-dependent centroid
trajectory from the handedness test. Angular sign +1 with a free phase and
sign −1 with a free phase both fit the outer profiles closely. For example,
scan 135 low-q outline projections give mean correlations 0.9791 and 0.9806;
scan 137 gives 0.9751 and 0.9754. Density comparisons are not consistently
better under either handedness across scans and q bands.

Simple 90° axis/sign conventions combined with 0°/±11° offsets also give
good but not uniquely preferred profile matches. The free-fit ~60° phase
therefore does not by itself identify a motor offset or explain a reflection.
The unresolved evidence needed is the actual reconstruction code constructing
theta and writing `/data/recon_abs`, including transposes/flips/cropping between
those operations. No reflection or angular correction was applied.


## Internal-structure handedness comparison (2026-12-03)

Carl pointed out that the low-q internal structures, especially at CT slice 661,
carry stronger handedness information than the rounded outer outlines. Direct
2D interior-image registration supports this. This supersedes the earlier weak
conclusion based on outlines and separately centred projection profiles.

Scripts and results are in
`data/inspection/internal-structure-comparison-20261203/`. CT is integrated
before sampling at 5 µm and compared at Gaussian smoothing σ=10, 20 and 30 µm
with the 0.015–0.05 Å⁻¹ SWAXS reconstruction. The comparison fits reflection,
rotation and translation, with no spatial rescaling or deformation. The score
is Pearson intensity correlation within the intersection of both sample masks
eroded by 30 µm.

Unrestricted interior fits can select translations that overlap different
regions while failing the outer-shape alignment. The `shape-constrained/`
results therefore require outline Dice within 0.025 of its best value for
that sample and allow translations up to 40 µm from centred outlines. The
interior score then discriminates between placements of the same sample area.
At σ=20 µm the correlations without/with reflection are:

| Scan / CT slice | Without reflection | With reflection |
| --- | ---: | ---: |
| 135 / 543 | 0.511 | 0.762 |
| 136 / 661 | 0.495 | 0.802 |
| 137 / 437 | 0.492 | 0.602 |

Reflection is preferred at all three smoothing scales in all three samples
under that placement constraint. For slice 661, excluding a deeper 60 µm
boundary region also prefers reflection (0.576 versus 0.831 at σ=20 µm).
Thus the stronger agreement is not restricted to the outermost boundary.
The reflected image turns are approximately 126° for slice 661 and 132–133°
for slices 543/437, defined as a left/right reflection of the current CT
display followed by an image-plane counter-clockwise turn. These descriptive
registrations are not direct tomo_ry offsets.

This supports a reflected relative coordinate transform between the current
CT and SWAXS representations. It does not identify which CT export axis/sign
or motor-angle convention causes it. The physical convention and Y mapping
remain unconfirmed; application registration and project settings were unchanged.


## Provisional application registration (2026-12-03)

Carl authorized a shared reflected 130° CT registration and a linked SWAXS
tomography panel. The fixed-angle translation uses CT slice 661 / scan 136 as
the reference, rather than independently centring each comparison. The fit is
saved in `data/inspection/internal-structure-comparison-20261203/fixed130/`:
`shared-registration.json` and the fixed-angle comparison results.

C maps the current aligned CT coordinates to the zero-angle SWAXS frame:
reflect X, turn counter-clockwise by 130°, then translate by
(515.4384098900632, 0, 372.84795151360424) µm. The fitted reference comparison
has interior correlation 0.7843 at fixed 130°. These numbers retain the
existing motor registration, including constant X offset 296.4534 µm. They
are a joint provisional coordinate convention, not independent measurements.
Subtract the rotating fine-stage difference after applying C. Both the 3D
viewer and CT overlay use this same C; all Y scans share its translation.

`ct_defaults()` applies this estimate only to the explicitly identified
Bamboo/ABS/Metadata_CT/Radiographs.h5 reference and its recorded SWAXS X/Y
reference values. Generic samples use identity defaults; saved settings override
the starting estimate. No new empirical angular beam correction is used.
The measurement controls continue to show acquired motor X and tomo_ry.


## Canonical sample frame and centred-axis check (2026-12-04)

This supersedes the application placement in the 2026-12-03 section. The 130°
reflected orientation is still provisional. Its fitted (515.438,372.848) µm
translation had been placed *inside* the motor rotation, producing roughly
647 µm eccentric CT motion. Image registration did not independently establish
a physical axis. The new implementation has explicit CT axis coordinates and
separate sample→laboratory placement. Old estimates survive as migration history.
The centred trial uses aligned CT X=Z=0, with no free rotating CT translation.

Measured low-q intensity-centroid positions, fitted directly against nominal
motor angle with `a+b cos(theta)+c sin(theta)` and recorded X readbacks, have
amplitudes 645.1/641.4/635.7 µm for scans 135/136/137, with RMS residuals
1.0/1.9/1.0 µm. Outermost 10%-of-row-peak support midpoints independently have
amplitudes 636.7/636.0/636.0 µm. The boundaries as well as the intensity centre
move. Under a fixed laboratory beam and the assumed lower-stage swaxs_x geometry,
this is strong evidence for eccentric rotation. It contradicts the initial
expectation that the sample was centred to a few µm; it does not identify which
stage or coordinate interpretation explains the eccentricity.

CT section mask centres at rows 543/661/437 are approximately
(2.15,−6.31)/(−1.12,−2.26)/(1.53,−6.65) µm in aligned X/Z. Comparing CT projections
at the provisional reflection/angle with the measured profiles, fitting a
constant reference correction and testing axis coordinates within ±5 µm per
component of each section centre, does not reconcile the trajectories.
The constant-only centroid residual RMS is about 304–306 µm. The best mean
profile correlations in that small neighbourhood are approximately 0.45.
These are diagnostics, not a new successful registration.

`rotation_center_actual=1351` is three pixels (1.95 µm) from the final cross-section
midpoint 1348 *if* that number is an index in the final array. It alone does not
specify both axis coordinates or establish how reconstruction padding was treated.
Keep this interpretation explicit and unconfirmed.

Read-only results and motor-space figure:
`data/inspection/centred-sample-registration-20261204/` contains results.json,
profiles.npz, measured-swaxs-motion.json and measured-swaxs-motion.png.
Reproduce with tools/check_sample_registration.py and tools/plot_swaxs_motion.py;
pass the supplied reconstruction/scans and the prior band-cache directory.
The cached band is the trapezoidal integral over 0.015–0.05 Å⁻¹. Row-background
subtraction uses the median outer 30 points at each end. No per-angle intensity
normalization or CT-derived trajectory correction is applied.


After viewing the raw sinograms, Carl accepted eccentric rotation as the working
hypothesis. The application's accepted rigid fit is therefore rewritten as an
explicit CT-reference axis a=−Qᵀt: X=−45.699322, Z=+634.510773 µm in aligned
CT coordinates. The scan-136 fine-stage difference places its actual axis at
approximately X=−56.085670, Z=+646.943191 µm in that frame. This retains the
accepted fit's geometry, now with an explicit axis and separate laboratory
placement. It is not a new independent calibration. Generic samples retain
an explicit zero-axis starting assumption.

The eccentric-hypothesis check in the same inspection directory verifies a
stationary mechanical axis through all selected angles (spread below 2e−17 mm)
and the forward/inverse beam identity (error below 2e−16). Its CT/SWAXS interior
correlations vary substantially across Y; the previous rigid fit is not a
validated structural registration. No per-Y displacement was applied to improve
those scores. Further fitting/convention checks remain scientific follow-up.


## CT/SWAXS map registration comparison (2026-12-06)

Read-only comparison of the saved project registration against scans 135–137,
using cached measured bands 0.015–0.05, 0.05–0.2 and 0.2–0.5 Å⁻¹. A fresh
scan-135 low-band integration matched the cache within 9.8e−15. CT projections
use the application's physical ray sampler, including the existing 133.9 µm Y
beam-centre shift. No project registration was changed.

The raw L4 overview map gives mean row correlations 0.831/0.780/0.748 in the
lowest band. Raw projections are sensitive to CT sampling level and fine axial
structure. Gaussian smoothing at sigma 20 µm in all three physical directions
makes L3/L4 results agree within about 0.002 correlation; the adjacent pyramid
levels themselves match 2×2×2 averaging to relative RMS 5.1e−8. At this fitting
scale, low-band whole-profile correlations are 0.936/0.936/0.927. Those scores
include air and support boundaries and must not be interpreted as interior
agreement or a geometric calibration accuracy.

A local shared fit with orientation/reflection and Y fixed, using the first two
bands and alternate rotation rows, proposes changes in µm:

- Effective constant X origin: +6.04925.
- CT rotation-axis X: +18.50058.
- CT rotation-axis Z: −22.71265.

This corresponds to axis X/Z ≈ (−27.19875, 611.79813) µm. Representing the X
origin change in beam_shift_x_um gives 512.39925 µm while retaining the existing
296.45344 µm reference correction. Only their sum is identified; these are not
independently measured beam and reference corrections. Exact ray re-evaluation
improves all three scans at both fitting bands, including held-out angle rows.
At 0.05–0.2 Å⁻¹, interior-only mean row correlations improve
0.666→0.752, 0.701→0.789, 0.410→0.455. The diagnostic interior mask is the joint
10%-of-row-peak support eroded by 20 µm; it is fixed between each before/after
comparison. Fitting the low band alone gives somewhat different deltas
(+7.36,+15.23,−19.83); fitting the middle band gives (+6.04,+22.72,−27.09).

Y is not settled: a wide −250…+250 µm search with the small X/axis candidate
fixed has a competing maximum near an additional −175 µm. It improves scan 137
but worsens low-band matching for 135/136. The mean score changes only
0.94269→0.94708 across the six scan/band combinations. This is a candidate for
radiograph-based checking, not a recommended Y correction. The local angle
profile also trades strongly against axis X: around ±3° changes can be offset
by roughly ±33 µm of axis-X movement with very similar scores. The angle/axis
parameters therefore need joint review rather than independent confident updates.

Projection-cache experiment: resampling all three fixed-orientation maps for
constant-X and axis-X/Z changes takes about 3 ms, with 0.14% relative RMS error
against exact re-projection on the scan interior at the 20 µm fitting scale.
Measured band integrals never depend on registration. The application currently
reuses those integrals and the CT overview, and excludes specimen-centre and
provenance edits from projection geometry. Its CT cache still invalidates for
all listed geometry fields, including some inactive fields. A reusable fitter
should cache CT projections by physical CT height, projection direction and ray
distance, then map acquisition coordinates into that field. X/axis changes are
per-angle distance resampling; angular alignment/reflection remap direction and
distance where cached coverage permits; Y requires other heights. A full-source
change, pixel-size change or input-axis reassignment invalidates the field.

Reproduction scripts, numeric reports and figures are under
`data/inspection/map-registration-20261206/`: `compare.py`, `explore.py`,
`resolution_check.py`, `convergence.py`, `refine.py`, `y_wide.py`, `figures.py`;
`summary.json` records the baseline and candidate. `registration-comparison.png`
shows current/candidate overlays and remaining row-shift diagnostics;
`current-maps.png` shows the raw current maps. Diagnostic normalization and
smoothing are applied to comparison arrays, not to the source files.

## Raw radiograph–CT comparison, 2026-12-08

The new `ABS/scan-0091_radiographs.h5` contains uint16 data at
`/entry/instrument/zyla/data`, shape `(1800,1486,1349)`, one uncompressed chunk per
projection. Sequence numbers are 0–1799. The 1800 companion `Metadata_CT/Radiographs.h5`
angle readbacks run from 11.033363° to 190.933124°. Raw flat/dark image stacks
remain unavailable; the existing Flats/Darks files contain metadata only.

Read-only diagnostics are under
`data/inspection/radiograph-ct-registration-20261208/`: the reproducible scripts,
`report.json`, `fine-validation.json`, `independent-ray-check.json` and
`radiograph-ct-comparison.png`. The earlier sparse-row extraction is in
`data/inspection/radiography-20261207/`. No application or project registration
was changed.

### Confirmed image correspondence

Original detector rows 300, 661, 900 and 1200 match the **same-numbered first
indices** of `/data/recon_abs`. A reversed row assignment was tested and fits
poorly. Let `u` be the original CT last-dimension index, `v` the middle-dimension
index, and `c` the detector column. Forward projections use the explicit normal
`(cos(alpha), -sin(alpha))` in `(u,v)`. Search over both angular signs and all
360° offsets selects `alpha ≈ +tomo_ry`, with no additional reflection in this
specified array/detector convention. This is also the normal obtained from the
application's existing `rotation_axis='z'` alignment before any SWAXS registration
turn/reflection. Absolute laboratory detector handedness still needs its physical
motor/camera convention; line integrals cannot distinguish opposite travel
along the same ray.

For comparison, take `-log(raw)` and subtract its angle mean independently at
each detector column. This suppresses stationary multiplicative illumination
if the additive dark signal is negligible. It is a structural diagnostic, not
flat/dark normalization or a comparison of absolute attenuation values.
The fit also applies modest common spatial smoothing. Internal trajectories,
not just the outer support, agree in the comparison figure.

A shared fit to four rows at four-pixel sampling gives mean structural
training correlation 0.931 (0.917 across all extracted angles), versus 0.138 for the best reversed-angle branch and about
0.05 for reversed detector rows. A two-pixel CT calculation at row 661 gives
training/held-out correlations 0.955/0.952, using every fifth available angle
for fitting and the other 240 angles for validation. Scale fixed at one changes
the held-out score by less than 0.00001. These are normalized correlations of
angle-varying image structure; they are not calibration uncertainties.

### Detector centre and padding interpretation

The fitted geometry is written in original pixels as

```
(u-1348) cos(alpha) - (v-1348) sin(alpha)
    = scale*(c-674) + d + au*cos(alpha) - av*sin(alpha)
alpha = tomo_ry + angle_offset
```

The fine, scale-fixed row-661 fit gives `d=-3.181`, `au=0.878`, `av=-1.173`
pixels, and `angle_offset=-0.0330°`. Thus the raw detector rotation centre is
approximately `674-d = 677.18`, and the reconstructed rotation axis is near
`(u,v)=(1348.88,1346.83)`, about 1 µm from the cross-section midpoint. Treat the
subpixel values as fit results, not established physical precision. The small
angular correction is consistent with the difference between nominal angles
(start 11°) and the approximately +0.033° recorded readbacks, but angular-grid
interpolation can favour that result. Treat the offset as approximately zero;
this analysis does not independently establish a physical 0.033° correction.

The arithmetic now strongly supports **674 pixels of symmetric detector padding**:

```
1349 + 2*674 = 2697
raw rotation centre ≈ 677; 677 + 674 = 1351
```

This explains `rotation_center_actual=1351` naturally as a centre in the padded
**projection input**, rather than a declaration of the axis voxel in the output
reconstruction. The field `rotation_center_expected=674` is the midpoint of the
unpadded detector. Exact padding values and reconstruction implementation cannot
be recovered uniquely from this comparison, but this interpretation agrees with
both the measured geometry and stored dimensions. Earlier suggestions that the
padding implies a physical ~440 µm CT translation remain unsupported.

This constrains the CT side of the registration strongly. It does **not** explain
the provisional SWAXS-derived ~130° turn/reflection. Those cannot now be attributed
simply to an unaccounted CT reconstruction turn or reflected row order. The CT-to-radiograph orientation is distinct from the empirical SWAXS-relative
placement. This result does not authorize resetting either that placement or its
accepted eccentric motion. The project registration remains unchanged.

## Rejected centred-axis test, 2026-12-08

**This test mistakenly removed the accepted SWAXS eccentricity. Its failure is
not evidence against the existing SWAXS mapping, and its fitted displacements
are not registration candidates. The retained-eccentricity comparison below
supersedes its interpretation.**

Following the radiograph comparison, fit only a **shared laboratory beam X/Y
displacement** for SWAXS scans 135–137. Fix the axis at the radiographic estimate
(approximately sample X/Z +0.571/+0.763 µm from the CT midpoint), turn at 0°,
reflection off, and mechanical angle sign +1. CT motor references are read from
Metadata_CT/Radiographs.h5. Keep the existing provisional lower-stage factors
and the recorded rotating fine-stage changes. Set the additional reference X/Y
corrections to zero so they cannot duplicate the fitted beam displacement.
No per-scan or per-angle translations, axis fitting or orientation fitting enter.

Reproducible scripts/results are in
`data/inspection/fixed-ct-swaxs-20261208/`: `fit_beam_displacement.py`,
`plot_comparison.py`, `report.json`, `maps.npz`, `fixed-ct-comparison.png` and
`centroid-trajectories.png`. Cached measured integrals for 0.015–0.05, 0.05–0.2
and 0.2–0.5 Å⁻¹ come from the earlier validated HDF5 reads. Only the lowest band
and even angle rows train the fit; odd rows and the other bands check it.
The project manifest SHA-256 is identical before/after.

A full CT overview at 10.4 µm spacing is Gaussian-smoothed at sigma 20 µm.
Precomputed projections allow a broad two-dimensional displacement search;
independent physical-ray integration agrees at 0.58% relative RMS (correlation
0.99998). Search all available shared CT heights and all X offsets allowing an
acquired path to intersect the CT. Coarse starting values are retained alongside
both global and local refinements, avoiding replacement by a poorer local fit.

The displacement-only model **does not reconcile the data**. The best searched
compromise is beam X ≈1307 µm and Y ≈655 µm. Y reaches the upper search boundary:
this moves the compared sections to original CT rows approximately 1345, 1463
and 1239, near the bottom of the available CT overview, rather than the previous
near-tip sections. It is not a credible proposed registration.

| Scan | Held-out correlation, fitted X/Y | Held-out correlation, Y fixed at 133.9 µm |
| --- | ---: | ---: |
| 135 | 0.474 | 0.390 |
| 136 | 0.487 | 0.388 |
| 137 | 0.444 | 0.385 |

Keeping the camera-derived Y displacement at 133.9 µm gives fitted X ≈1310 µm
and retains CT rows near 543/661/437. This also fails visually. Free-Y fits give
similarly poor held-out results in the two higher-q bands (roughly 0.43–0.49).
These correlations compare normalized profiles, not absolute CT/SWAXS intensity.

The main mismatch is angle-dependent. SWAXS intensity-centroid sinusoid amplitudes
are 645/641/636 µm for scans 135/136/137. Measured 10%-of-peak support midpoints
independently have amplitudes 637/636/636 µm. The fitted fixed-CT support midpoints
have amplitudes only 9/5/18 µm. Recorded CT-to-SWAXS rotating fine-stage changes
have transverse amplitudes about 16.2 µm. A constant beam-centre displacement
cannot remove this trajectory discrepancy.

Corrected interpretation: this was another test of the already-rejected
centred-SWAXS model. The observed trajectory mismatch is the accepted eccentricity
that this test wrongly removed. It does not show that fitting the beam displacement
with eccentricity retained will fail. The project was not modified.

## Beam displacement with eccentricity retained, 2026-12-08

**This is the corrected comparison. Retain the accepted eccentric SWAXS placement.**
The radiographs constrain CT-array/detector correspondence for the CT acquisition;
they do not remove the eccentric placement established from the SWAXS data.
The preceding centred-axis test mistakenly did that, and its interpretation has
been retracted. Its failure is not evidence against the accepted registration.

Read-only scripts and outputs are in
`data/inspection/eccentric-ct-swaxs-20261208/`: `fit_retained_eccentricity.py`,
`plot_retained_comparison.py`, `retained-eccentricity-comparison.png`,
`retained-trajectories.png`, and per-case `report.json`/`maps.npz` under
`accepted/` and `zero_orientation/`. Both reports include project hashes before,
after and at final verification; all match. No project registration changed.

The primary case retains the complete saved SWAXS-relative turn/reflection and
axis, including the accepted eccentricity, motor references and fine-stage
changes. Only shared beam X/Y displacement is fitted. The fixed reference X
correction remains 296.453 µm; it is not an additional fitted displacement.
Thus the reported beam X is conditional on that existing reference correction,
not an independent determination of every constant camera/reference offset.

A historical second case tested zero relative turn and no reflection **while retaining the
same physical eccentric motion**. Let `c` be the saved specimen-centre reference,
`a` the axis in CT-aligned sample coordinates, and `Q` the fixed sample-to-stage
orientation. Preserve `e = Q(c-a)`, not the numerical axis coordinates after
changing Q. Set `a_new = c - Q_new^T e`. Explicit checks give zero change in the
rotating specimen-centre trajectory for every acquired angle in both cases.
This prevents a repeated centred-axis test disguised as an orientation change.
The saved case uses axis X/Z −31.265/+616.467 µm; the zero-orientation case uses
−494.751/−377.482 µm to retain exactly that trajectory. These are two fixed
orientation hypotheses, not two fitted eccentricities.

Both comparisons use the same measured bands, CT overview, smoothing, search,
training/held-out angles and independent-ray check as the preceding diagnostic.
The accelerated projections agree with physical-ray integration to approximately
0.57% relative RMS in both cases (correlation 0.99998).

| Scan | Accepted orientation: held-out 0.015–0.05 Å⁻¹ | Rejected zero-turn/unreflected: held-out 0.015–0.05 Å⁻¹ |
| --- | ---: | ---: |
| 135 | 0.9394 | 0.9246 |
| 136 | 0.9395 | 0.9159 |
| 137 | 0.9331 | 0.9109 |

For the accepted placement, fitted beam X/Y is **512.81/130.00 µm**, compared
with saved **513.11/133.90 µm**: changes of −0.30/−3.90 µm. Held-out scores
improve by at most about 0.0003 in the fitted band; one scan decreases slightly.
Other local Y matches have nearly the same score. These data/this comparison do
not justify treating the tiny displacement change, or Y=130 specifically, as a
new calibration. Keeping Y=133.9 also fits well.

The accepted placement is stronger in the two bands excluded from fitting too:
held-out scores are 0.9510/0.9531/0.9386 for 0.05–0.2 Å⁻¹, and
0.9398/0.9432/0.9206 for 0.2–0.5 Å⁻¹. The zero-turn alternative gives
0.9123/0.9040/0.9085 and 0.9020/0.8935/0.8914 respectively. Its fitted beam
X/Y is 502.22/411.26 µm; it changes the compared heights substantially and still
fits less well. At Y=133.9 its fitted-band scores are approximately 0.90.

Conclusion: **the accepted eccentric placement still agrees well, and fitting
beam displacement yields no material improvement to the saved registration**.
The radiograph result has not explained or eliminated the empirical SWAXS-relative
turn/reflection. Retain the established eccentricity in future comparisons and
keep CT-acquisition orientation distinct from SWAXS-relative placement.


### Rejected orientation alternative

Carl explicitly rejected the zero-turn/unreflected SWAXS-relative orientation
on 2026-12-08: the reconstructed SWAXS cross-sections establish the accepted
orientation more clearly than the smoothed full-profile correlations above.
The zero-orientation diagnostics are historical, not an active alternative.
Retain the accepted turn/reflection and eccentricity in subsequent Y and beam
shift comparisons. Do not infer the SWAXS-relative orientation from the separate
CT/radiograph correspondence.

## Independent CT Y scans, 2026-12-08

At Carl's request, vary only CT height independently for each SWAXS scan. Keep
the accepted turn/reflection, eccentric placement, motor factors, fine-stage
changes and saved beam X=513.106 µm fixed. The horizontal plotting variable is
an additional Y offset relative to the saved beam Y=133.9 µm; positive selects
larger original CT slice indices. No parameter is applied to the project.

Scripts/results are under `data/inspection/y-offset-scan-20261208/`:
`scan_ct_y.py`, `plot_y_scan.py`, `y-correlation-detail.png`,
`y-correlation-full.png`, `report.json`, `resolution-check.json`, and the finer
calculation under `fine/`. Reproduce the finer scan with `scan_ct_y.py --fine`.
Project hashes before and after each calculation match.

Each ordinate is the mean over acquired angles of the Pearson correlation
between the measured q-band integral across X and the corresponding CT line
integral profile. Intensities are not compared on an absolute scale. All three
bands are independent outputs; X and the eccentric trajectory are not refitted
at each Y. The existing modest 5-µm X smoothing is retained. The CT is Gaussian
smoothed at a fixed physical sigma of 20 µm. Scan the full available height range,
not just the vicinity of the previous location.

The main curves use a 5.2-µm CT overview and 2.6-µm Y increments; these increments
are sampling, not localization precision. A 10.4-µm overview/5.2-µm increment
check gives the same qualitative peak pattern; maxima move by at most about
13 µm between the two calculations. Markers in the detail figure are maxima,
not recommended registration corrections. The companion full-range figure
retains the entire correlation ordinate range.

| Scan | Saved CT slice | Peak offset, 0.015–0.05 Å⁻¹ | Peak offset, 0.05–0.2 Å⁻¹ | Peak offset, 0.2–0.5 Å⁻¹ |
| --- | ---: | ---: | ---: | ---: |
| 135 | 543 | +65 µm | −242 µm | −242 µm |
| 136 | 661 | +153 µm | −315 µm | −315 µm |
| 137 | 437 | −169 µm | −177 µm | −177 µm |

For the lowest band, mean correlations improve from 0.9403/0.9389/0.9315 at the
saved heights to 0.9454/0.9427/0.9511. The middle band improves from
0.9512/0.9533/0.9377 to 0.9709/0.9606/0.9684. Alternate-angle checks reproduce
the peak preferences, so they are not confined to the angles used for selecting
Y. However, the two higher bands place all scans near **the same CT section**,
rows approximately 171/177/165, despite their distinct recorded Y positions.
The lowest band chooses rows approximately 643/897/177 instead.

Interpretation: profile correlation gives reproducible but q-dependent preferred
heights, not an unambiguous registration correction. In particular, similar
profile shapes at one CT section can score well for different SWAXS heights.
This comparison alone cannot assign the residual SWAXS contrast to CT density,
cellulose structure or orientation. Do not apply these peak offsets as a common
Y shift, nor treat the higher-band common peak as evidence that all three scans
were acquired at one height.

Relevant physical context: Lin Yang (2024), [X-ray scattering based scanning
tomography for imaging and structural characterization of cellulose in
plants](https://doi.org/10.1107/S1600577524004387), discusses why azimuthal
integration can remove microfibril-angle redistribution under its aligned-fibre
geometry assumptions, while the SAXS fibril-correlation intensity still depends
on nanostructure rather than simply material abundance. Applicability to this
sample's residual contrast has not been established by the Y scan.

## Y-shift map and tomography overlays, 2026-12-08

No supplied metadata value was found that accounts for an additional −177 µm Y
correction. The supplied camera-centre difference remains 133.9 µm vertically.
Recorded tab_y/swaxs_y differences give scan 136 +77.095 µm and scan 137
−68.5925 µm relative to scan 135 under the existing factors; those are already
included. Reconstruction metadata has no vertical crop-origin/shift field, and
no position/shift/ROI-like dataset paths were found in the integrated scattering
files. This is absence of supporting metadata, not proof that no correction exists.

Read-only comparisons at q=0.2–0.5 Å⁻¹ are under
`data/inspection/y-offset-overlays-20261208/`. To avoid conflating CT row indices
around 177 with a −177 µm shift, prepare two explicitly labelled cases:

| Case | Scan 135 offset | Scan 136 offset | Scan 137 offset | Resulting original CT rows |
| --- | ---: | ---: | ---: | --- |
| Shared shift | −177 µm | −177 µm | −177 µm | 271 / 389 / 165 |
| Individual higher-q peaks | −242 µm | −315 µm | −177 µm | 171 / 177 / 165 |

Each case has `*-maps.png` and `*-tomography.png`. Columns show measured SWAXS,
overlay at saved Y, and overlay at shifted Y; green is SWAXS and magenta is CT.
Display channel limits are held fixed between saved/shifted comparisons; CT
black is zero so air does not acquire a bright magenta baseline. Negative CT
contrast is clipped for this display only. Data arrays remain unchanged.

The map CT values use the application's raw CT preview/projection path, rather
than the 20-µm-smoothed comparison field used for the Y-correlation curves. CT
sections use the application's `ct_plane()` path with its independent level
selection. SWAXS tomograms use the application's unchanged reconstruction and
verified positive normalization coverage throughout this q interval. Changing
Y alone changes only the CT comparison; the measured maps and SWAXS tomograms
are reused identically. Accepted orientation, reflection, eccentricity, X and
fine-stage corrections remain fixed. Project hashes before/after/final match;
neither interpretation was applied to the saved project.

## Low-q binary overlap versus Y and shared CT threshold, 2026-12-09

At Carl's request, threshold the low-q X × rotation maps and scan common Y
offsets over ±200 µm against a single absolute CT threshold shared by scans
135–137. Keep the accepted orientation/reflection, eccentric placement, X and
motor reference/fine-stage handling unchanged. No project registration changes.

Reproducible scripts/results: `data/inspection/mask-overlap-y-threshold-20261209/`
contains `scan_overlap.py`, `plot_overlap.py`, `overlap-grid.npz`, `report.json`,
`overlap-y-threshold.png`, `overlap-full-threshold.png`, `binary-mask-check.png`
and `overlap-y-sensitivity.png`. Before/after/final project hashes match.

SWAXS input is the stored 0.015–0.05 Å⁻¹ band integral, without additional X
smoothing. The measured edge-air medians are approximately 0.23; the largest
observed edge-air value across the three scans is 0.278. Use one fixed SWAXS
threshold **0.30** for all scans and Y candidates. Thresholds 0.27 and 0.40 are
separate sensitivity checks. Masks are direct `image > threshold` comparisons;
no hole filling, per-angle normalization or forced foreground intervals.

CT uses the existing 5.2-µm preview field with physical 3D Gaussian sigma 20 µm,
but no extra X smoothing. Sweep a common Y increment of 2.6 µm (including exact
−200/0/+200 endpoints) and absolute CT thresholds −0.008 to +0.035 CT×µm,
with denser sampling near zero. No per-scan or per-Y CT intensity normalization
or foreground-area matching is applied. Compute Dice separately per acquired
angle, average angles within each scan, then weight scans equally. A sorted-count
implementation was independently checked with direct Boolean-mask intersections;
the largest score difference is below 3e−8.

For SWAXS threshold 0.30, the best point **within the requested window** is
Y=+200 µm and CT threshold=0, mean Dice=0.9653 (individual scans
0.9571/0.9676/0.9711). At saved Y, the best shared CT threshold is also zero,
mean Dice=0.9180. The best common Y is also +200 µm for SWAXS thresholds 0.27
and 0.40. This is a boundary maximum, not a resolved Y correction.

Direct mask images show CT foreground narrower than SWAXS at the saved Y;
increasing Y widens the CT footprint and improves overlap. Even at +200 µm,
CT covered areas are 24.75/26.20/24.07% versus SWAXS
26.95/27.72/25.21%. In this representation negative CT thresholds mark zero-valued
air/padding as foreground, giving an abrupt loss of overlap below zero. The
surface therefore retains beam-footprint/threshold-width sensitivity; do not
interpret its boundary maximum as an independently established +200 µm shift.
The shared threshold surface and masks, rather than only its maximizing point,
are the scientific output of this test.

## Extended overlap scan with positive CT thresholds, 2026-12-09

At Carl's request, extend the shared Y search across the common valid height
range of the existing 5.2-µm CT projection field: **−282.0 to +529.1125 µm**
relative to the saved positions. This excludes extrapolation beyond stored
preview centres (original CT rows approximately 3.5–1475.5); the native file's
outermost few rows are not represented by this field. Sweep only positive CT
thresholds **0.001–0.006 CT×µm**. Low-q band, accepted orientation/eccentricity,
X, SWAXS masks and other processing remain as in the preceding mask experiment.

Read-only scripts/results are in
`data/inspection/mask-overlap-fullheight-20261209/`: `scan_overlap.py`,
`plot_fullheight.py`, `overlap-grid.npz`, `report.json`, `overlap-full.png`,
`overlap-detail.png`, `overlap-fixed-threshold-curves.png`, and
`masks-at-maximum.png`. Before/after/final manifest hashes agree. Direct Boolean
masks reproduce the reported joint-optimum scores within 3e−8.

The Y dependence now turns over within the searched range. With SWAXS threshold
0.30 the highest mean Dice is **0.97303 at Y=+278.2 µm, CT threshold=0.001**.
Individual Dice scores at that shared point are 0.97140/0.97147/0.97622; CT
sections are near original rows 971/1089/865. The optimum CT threshold is still
at the lower edge of the deliberately positive threshold interval, so this is
conditional on that interval, not an unconstrained calibration result.

The surface has a broad threshold/Y ridge. For shared CT thresholds
0.001/0.002/0.003/0.004/0.005/0.006, preferred Y offsets are approximately
278/335/348/354/359/364 µm, with mean Dice 0.9730/0.9725/0.9727/0.9722/0.9716/0.9703.
Changing the fixed SWAXS threshold to 0.27 or 0.40 moves the joint Y maximum to
351 or 221 µm. This sensitivity prevents identifying a unique physical Y shift
from these mask scores alone. No shift was applied.

For visualization use Turbo, positive CT thresholds only, and one linear
normalization shared by all four panels within each figure. Bounds are computed
from all four arrays actually displayed, not from excluded threshold rows or
from individual panels. The full-height view contains genuine zero overlap
near CT sections before the specimen tip; its scale is 0–0.97853. The detail
view (about −200 µm through the positive-height limit) has actual bounds
0.82431–0.97853. No manual colour clipping is used. At the joint maximum,
thresholded SWAXS and CT masks are shown separately in black/white and together
with blue SWAXS-only, orange CT-only and white overlap.

## Lower positive CT-threshold sweep, 2026-12-09

At Carl's request, repeat the full common-height low-q mask-overlap scan with
shared CT thresholds **0.2–1.0 ×10⁻³ CT×µm**, sampled in increments of
0.005 ×10⁻³. Keep Y range −282 to +529.1125 µm, accepted geometry/eccentricity,
SWAXS threshold 0.30 and all other processing unchanged. Results/scripts are in
`data/inspection/mask-overlap-lowthreshold-20261209/`; before/after/final project
hashes match.

The joint optimum is now interior to the threshold interval: **Y=+270.4 µm,
CT threshold=0.275 ×10⁻³, mean Dice=0.973585**. Individual scan scores are
0.971991/0.972251/0.976513. At the original Y positions, the best tested shared
CT threshold is the lower bound **0.2 ×10⁻³**, mean Dice=0.917023 (individual
0.906730/0.915960/0.928379). Direct Boolean-mask calculations reproduce both
conditions within 3e−8. No registration changes were applied.

`overlap-detail.png` and `overlap-full.png` retain Turbo and a single linear
colour normalization across their four displayed arrays. The detail range is
0.854277–0.978843, the actual extrema across all four panels; only positive
thresholds are displayed. `masks-saved.png` and `masks-best.png` show separate
SWAXS/CT binary images and overlays, with the optimum threshold for each Y
condition. `overlays-saved-vs-best.png` places the overlays side by side. These
comparisons use different, explicitly labelled best CT thresholds at saved and
fitted Y, rather than silently reusing one condition's threshold for the other.

## Fixed SWAXS 0.6 / CT 1e−4 masks, 2026-12-09

Carl chose conservative fixed thresholds **SWAXS >0.6** and **CT >1e−4 CT×µm**.
Repeat the low-q common-Y scan over the same valid range, retaining accepted
geometry/eccentricity and X. No threshold optimization is performed at any Y.
CT still uses the 3D sigma20-µm field; SWAXS has no added X smoothing. Project
hashes before/after/final match.

Read-only scripts/results are in
`data/inspection/mask-fixed060-0001-20261209/`: `compare_fixed_thresholds.py`,
`curves-and-masks.npz`, `report.json`, `overlap-y-full.png`,
`overlap-y-detail.png`, and `overlays-saved-vs-best.png`.

The shared overlap maximum is **Y=+122.2 µm**, mean Dice **0.981264**, versus
**0.965164** at saved Y. Per-scan saved scores are 0.951778/0.963426/0.980288;
at the common maximum they are 0.979056/0.983519/0.981217. Individual maximum
locations are +187.2/+132.6/+72.8 µm, so the common maximum is a compromise,
not coincident independent optima. These maxima remain conditional on the
chosen thresholds and beam-footprint approximation. No Y correction was applied.

## SWAXS 0.65 and halved CT lower bound, 2026-12-09

Repeat the common Y/shared CT-threshold search with SWAXS fixed at **0.65**
and CT thresholds **5e−5 to 1e−3 CT×µm** (step 2.5e−6). Retain the same
−282 to +529.1125 µm Y range, low-q band, eccentric geometry and smoothing.
Results/scripts: `data/inspection/mask-swaxs065-ctlower005-20261209/`.

The highest tested mean Dice is **0.982328 at Y=+88.4 µm and CT=5e−5**.
The CT threshold is again at the lower search boundary; this has **not located
an interior joint optimum** and is not an established registration correction.
At saved Y the best tested CT threshold also hits 5e−5, with mean Dice 0.968989.
Per-scan scores at the shared best point are 0.979148/0.983452/0.984382;
individual best Y values at that threshold are +163.8/+117.0/+57.2 µm.
Direct Boolean-mask scores agree with the sweep within 3e−8.

The four overlap surfaces share Turbo and actual displayed extrema
(detail: 0.873883–0.987262; full: 0–0.987262). Overlays compare saved Y
with +88.4 µm, both using CT=5e−5 and SWAXS=0.65. Project hashes remain
unchanged. Present scientific figures as separate file links, as Carl requests.

## SWAXS 0.7 and CT lower bound 2.5e−5, 2026-12-09

Repeat the common Y/shared CT-threshold sweep with SWAXS fixed at **0.7**,
CT thresholds **2.5e−5 to 1e−3 CT×µm** (step 2.5e−6), and all geometry,
smoothing and Y sampling unchanged. Scripts, arrays and figures are in
`data/inspection/mask-swaxs070-ctlower0025-20261209/`. Project hashes match.

The joint maximum is **Y=+85.8 µm, CT threshold=3e−5, mean Dice=0.983156**.
The threshold is interior, although only two grid increments above the lower
bound. At saved Y the best threshold still hits the lower bound **2.5e−5**,
with mean Dice 0.972375. Scores at the shared joint maximum for scans
135/136/137 are 0.981284/0.986210/0.981973; their independent best Y values
at CT=3e−5 are +163.8/+85.8/+41.6 µm. Direct Boolean-mask scores reproduce
the sweep within 4e−8. No registration changes were applied.

Figures retain one shared Turbo scale across the four displayed surfaces;
mask overlays compare the optimized thresholds at saved Y and joint-best Y.

## SWAXS 0.75 and CT lower bound zero, 2026-12-09

Repeat the common Y/shared CT-threshold sweep with SWAXS fixed at **0.75**,
CT thresholds **0 to 1e−3 CT×µm** (step 2.5e−6), retaining the same
geometry, eccentricity, smoothing and Y sampling. Masks use strict greater-than
comparisons, including CT>0 at the zero threshold. Scripts, arrays and figures:
`data/inspection/mask-swaxs075-ctlower0-20261209/`. Project hashes match.

The joint maximum is **Y=+72.8 µm, CT threshold=4.55e−4, mean Dice=0.983189**;
both coordinates are interior to the searched range. At saved Y the best CT
threshold is still the lower bound **0**, mean Dice 0.974865. Per-scan scores
at the shared maximum are 0.981387/0.986061/0.982119. Independent best Y
values at that shared threshold are +153.4/+78.0/+36.4 µm. Direct mask
calculations reproduce sweep scores within 3e−8. No registration changes.

The four overlap surfaces share Turbo and the actual displayed extrema.
Overlays compare saved Y (CT>0) and joint-best Y (CT>4.55e−4), both with
SWAXS>0.75; thresholds are explicitly labelled.

## SWAXS 0.8, CT range 0–1e−4, 2026-12-09

Repeat the common Y/shared CT-threshold sweep with SWAXS fixed at **0.8**,
CT thresholds **0 to 1e−4 CT×µm** (step 2.5e−6), retaining geometry,
eccentricity, smoothing and Y sampling. Results/scripts/figures are in
`data/inspection/mask-swaxs080-ct0to0001-20261209/`. Project hashes match.

The joint maximum is **Y=+72.8 µm, CT threshold=8.5e−5, mean Dice=0.982623**.
At saved Y the best CT threshold is the lower bound **0**, mean Dice 0.976952.
At the shared maximum, scan scores are 0.983162/0.987032/0.977675.
Individual best Y values at CT=8.5e−5 are +72.8/+83.2/−49.4 µm.
Direct Boolean-mask scores agree with the sweep within 3e−8. No registration
changes were applied. Overlap surfaces use one shared Turbo scale across
all four panels; overlays label the different optimized CT thresholds.

## Extended CT plotting range at SWAXS 0.8, 2026-12-09

Extend the CT threshold range to 0–1e−3 (same 2.5e−6 step) to keep the
fitted maximum within the plotted bounds as the SWAXS threshold changes.
The joint maximum is Y=+75.4 µm, CT threshold=7.575e−4, mean Dice=0.983483;
it is interior. Saved-Y optimum remains CT=0, mean Dice=0.976952.
All geometry and processing are retained; project checksum unchanged.
Figures/scripts: `data/inspection/mask-swaxs080-ct0to001-20261209/`.

## Independent Dice maxima against absolute CT Y, 2026-12-10

Reuse the SWAXS 0.8 / CT 0–1e−3 sweep. At every sampled Y, maximize
Dice over CT threshold separately for each scan; then plot against absolute
CT Y, not the shared offset. CT Y = −482.625 µm + 0.65 µm × source slice index.
The cached common-offset range gives different absolute-Y domains per scan.

Independent peaks for scans 135/136/137 respectively are CT Y
−59.5575/+25.3375/−180.15 µm, source slices 650.873/781.481/465.346,
and offsets +70.2/+78.0/+18.2 µm. Peak Dice values are
0.983227/0.988271/0.985699, at CT thresholds 0/0.000505/0.000965.
The scan-135 threshold optimum remains on the lower boundary.
These are distinct absolute heights. Earlier repeated star positions marked
one common-offset/shared-threshold optimum of the equal-scan mean, copied
onto each surface; they were not independent scan optima. Avoid presenting
those repeated markers as evidence of agreement among individual optima.
Scripts, curves and figure: `data/inspection/dice-absolute-y-20261210/`.
Project checksum unchanged.

## Q-band maps at scan 136's Dice peak, 2026-12-14

Carl requested a common Y displacement anchored to scan 136's independent
Dice peak from the SWAXS 0.8 curves: **+78 µm**. Keep the recorded inter-scan
Y differences, orientation, eccentricity and X unchanged. This gives source
CT rows 662.873/781.481/557.346 for scans 135/136/137, versus saved rows
542.873/661.481/437.346. No project registration changes; hashes match.

Read-only comparison in `data/inspection/plus78-lowq-20261214/` shows raw
low-q integrated SWAXS (0.015–0.05 Å⁻¹), CT projections at saved and shifted
heights, and green-SWAXS/magenta-CT overlays. CT retains the 3D sigma20-µm
smoothing; neither map receives added X smoothing. CT display limits are
shared between each scan's saved/shifted pair; SWAXS has its own channel
limits. These are continuous maps, not thresholded Dice masks. The selected
offset is a diagnostic comparison, not a confirmed registration correction.
