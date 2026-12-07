"""Move cached media out of the repository/document root without deleting originals.

Dry-run by default. Parent/operator owns execution outside this agent's scope.
Existing CC-BY downloads are preserved only under quarantine, never active music.
"""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
from media_root import media_root

WORKSPACE = Path(__file__).parent.resolve()


def digest(path):
    value = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            value.update(chunk)
    return value.hexdigest()


def migrate(destination=None, apply=False):
    root = Path(destination) if destination else media_root()
    if not root.is_absolute() or '..' in root.parts or 'htdocs' in root.parts:
        raise ValueError('Destination must be absolute and outside htdocs')
    if root == WORKSPACE or WORKSPACE in root.parents:
        raise ValueError('Media destination must be outside the source repository')
    for ancestor in (root, *root.parents):
        if ancestor.is_symlink():
            raise ValueError('Symlinked media destinations are not accepted')
    mappings = ((WORKSPACE / 'assets/backgrounds', root / 'backgrounds'),
                (WORKSPACE / 'assets/music', root / 'quarantine/cc-by-incompetech'),
                (WORKSPACE / 'media-staging/music', root / 'music'))
    count = 0
    for source, target in mappings:
        if not source.exists():
            continue
        for path in sorted(source.rglob('*')):
            if path.is_symlink() or not (path.is_dir() or path.is_file()):
                raise ValueError('Unsupported source entry: ' + str(path))
            if path.is_dir():
                continue
            output = target / path.relative_to(source)
            for ancestor in (output, *output.parents):
                if ancestor.is_symlink():
                    raise ValueError('Unsafe existing destination')
            if output.exists() and digest(path) != digest(output):
                raise ValueError('Destination content conflict: ' + str(output))
            count += 1
            if not apply:
                print(f'Would move {path.relative_to(WORKSPACE)} -> {output}')
                continue
            output.parent.mkdir(parents=True, exist_ok=True, mode=0o750)
            if not output.exists():
                temporary = output.with_name('.migrate-' + output.name)
                with path.open('rb') as original, temporary.open('xb') as copied:
                    os.chmod(temporary, 0o640)
                    shutil.copyfileobj(original, copied, 1024 * 1024)
                    copied.flush()
                    os.fsync(copied.fileno())
                if digest(path) != digest(temporary):
                    raise ValueError('Migration checksum mismatch')
                os.replace(temporary, output)
            path.unlink()  # Only after destination bytes are verified identical.
        if apply:
            for directory in sorted(source.rglob('*'), key=lambda p: len(p.parts), reverse=True):
                if directory.is_dir():
                    directory.rmdir()
            source.rmdir()
    print(f'{"Moved" if apply else "Planned"} {count} files; CC-BY quarantined; source media preserved externally.')
    return count


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--destination', type=Path)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    migrate(args.destination, args.apply)
