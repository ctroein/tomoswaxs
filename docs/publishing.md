# Publishing TomoSWAXS

The public repository is [ctroein/tomoswaxs](https://github.com/ctroein/tomoswaxs).
This checkout already has `origin` configured and uses `main`. Review and commit
source, tests and documentation before publishing; generated datasets, inspection
artifacts and prepared CAD meshes belong outside Git.

## Application releases

From a clean checkout with the development environment active:

```bash
python tools/version_bump.py patch
```

Use `minor`, `major` or an explicit `X.Y.Z` instead of `patch` when appropriate.
The script updates the package version and its matching `uv.lock` entry, checks
the lockfile offline, commits those two files, creates `vX.Y.Z` and atomically
pushes the current branch and tag to `origin`. It requires a clean working tree,
matching package/lock versions and a tag that does not already exist. Run the
relevant application checks before invoking it; the script checks the lockfile,
not the application test suite.

A failed lockfile check restores the original version files. A rejected push
leaves the release commit and tag local for review and retry. The script does
not create a GitHub Release page or publish a package to PyPI. See
[Git and releases](development.md#git-and-releases) for version semantics and
[installation and distribution](installation.md#updates-and-distribution) for
wheel and source-archive builds.

## Equipment-model releases

The ForMAX meshes are distributed separately as GitHub Release assets. The
application catalogue currently selects the `models-v1` bundle and downloads it
on first use. Model tags use the `models-` prefix and are excluded from the
application's displayed Git version.

Use `tools/prepare_beamline_release.py` to prepare a new immutable bundle, then
publish its ZIP and checksum and update the application catalogue as described
in [the model notes](beamline-model.md#optional-model-downloads).
