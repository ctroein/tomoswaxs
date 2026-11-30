"""Create a tagged TomoSWAXS release with matching package and lock versions."""
import argparse
from pathlib import Path
import re
import shutil
import subprocess
import sys

from packaging.version import Version
import tomlkit


ROOT = Path(__file__).resolve().parents[1]
STABLE = re.compile(r'(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\Z')


def git(root, *arguments):
    return subprocess.run(['git', *arguments], cwd=root, check=True, text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout.strip()


def next_version(current, requested):
    version = Version(current)
    if version.epoch or len(version.release) != 3:
        raise ValueError(f'Expected a three-part package version; found {current}.')
    if requested in ('major', 'minor', 'patch'):
        parts = list(version.release)
        index = ('major', 'minor', 'patch').index(requested)
        parts[index] += 1
        parts[index+1:] = [0] * (2-index)
        result = '.'.join(map(str, parts))
    else:
        result = requested.removeprefix('v')
        if not STABLE.fullmatch(result):
            raise ValueError('Choose major, minor, patch, or an explicit X.Y.Z version.')
    if Version(result) <= version:
        raise ValueError(f'Release version {result} must be newer than {current}.')
    return result


def release_documents(root, requested):
    project = tomlkit.parse((root/'pyproject.toml').read_text())
    lock = tomlkit.parse((root/'uv.lock').read_text())
    if project['project']['name'] != 'tomoswaxs':
        raise ValueError('Expected the TomoSWAXS project.')
    current = str(project['project']['version'])
    packages = [package for package in lock['package']
                if package['name'] == 'tomoswaxs' and package.get('source', {}).get('editable') == '.']
    if len(packages) != 1 or packages[0]['version'] != current:
        raise ValueError('pyproject.toml and the local TomoSWAXS entry in uv.lock must have matching versions.')
    new = next_version(current, requested)
    project['project']['version'] = new
    packages[0]['version'] = new
    return current, new, {'pyproject.toml': tomlkit.dumps(project), 'uv.lock': tomlkit.dumps(lock)}


def release(root, requested):
    root = Path(root)
    if Path(git(root, 'rev-parse', '--show-toplevel')).resolve() != root.resolve():
        raise ValueError('Run the release script from a TomoSWAXS checkout.')
    branch = git(root, 'branch', '--show-current')
    if not branch:
        raise ValueError('Check out a branch before releasing.')
    if git(root, 'status', '--porcelain'):
        raise ValueError('Working tree has uncommitted or untracked changes.')
    git(root, 'remote', 'get-url', '--push', 'origin')
    if not shutil.which('uv'):
        raise ValueError('uv is required to check the updated lockfile.')
    current, new, documents = release_documents(root, requested)
    tag = f'v{new}'
    if git(root, 'tag', '--list', tag):
        raise ValueError(f'Tag already exists: {tag}')
    remote_tags = git(root, 'ls-remote', '--tags', 'origin', f'refs/tags/{tag}')
    if remote_tags:
        raise ValueError(f'Tag already exists on origin: {tag}')

    print(f'Releasing TomoSWAXS {current} → {new}', flush=True)
    originals = {name: (root/name).read_bytes() for name in documents}
    try:
        for name, text in documents.items():
            (root/name).write_text(text)
        # Only the root package version changes; verify the existing resolution
        # offline, without installing packages or creating an environment.
        subprocess.run(['uv', 'lock', '--check', '--offline', '--no-python-downloads',
                        '--python', sys.executable], cwd=root, check=True)
    except BaseException:
        for name, contents in originals.items():
            (root/name).write_bytes(contents)
        raise

    git(root, 'add', '--', 'pyproject.toml', 'uv.lock')
    print(git(root, 'commit', '-m', f'Release {tag}'), flush=True)
    git(root, 'tag', tag)
    # Publish branch and tag together; a rejected push leaves both local for retry.
    subprocess.run(['git', 'push', '--atomic', 'origin', f'HEAD:refs/heads/{branch}',
                    f'refs/tags/{tag}'], cwd=root, check=True)
    print(f'Released {tag}', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('version', metavar='major|minor|patch|X.Y.Z')
    args = parser.parse_args()
    try:
        release(ROOT, args.version)
    except (ValueError, OSError, KeyError, subprocess.CalledProcessError) as error:
        detail = error.stderr.strip() if isinstance(error, subprocess.CalledProcessError) and error.stderr else str(error)
        print(f'Error: {detail}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
