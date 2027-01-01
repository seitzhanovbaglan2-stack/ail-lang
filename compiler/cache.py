"""Build cache on disk. Imports almost nothing, so an unchanged program starts at once."""
import marshal
import os
import sys
import time

try:
    from _blake2 import blake2b
except ImportError:
    from hashlib import blake2b

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if os.name == 'nt':
    FOLDER = os.path.join(os.environ.get('TEMP') or os.environ.get('LOCALAPPDATA') or ROOT, 'ail-cache')
else:
    FOLDER = os.path.join(os.path.expanduser('~'), '.cache', 'ail')


def digest(data):
    return blake2b(data, digest_size=16).hexdigest()


def compiler_version():
    """Changes whenever the compiler or its library does."""
    parts = [sys.version, ROOT]                                     # another copy of AIL has its own library
    for name in ('compiler/cache.py', 'compiler/checker.py', 'compiler/friendly.py', 'compiler/habits.py', 'compiler/function_parser.py', 'compiler/function_codegen.py',
                 'compiler/ailc02.py', 'compiler/riscv.py', 'compiler/chip.py', 'compiler/pe64_compact.py', 'compiler/elf64.py', 'runtime/linux.ail', 'runtime/prelude.ail', 'runtime/uefi.ail',
                 'runtime/chip.ail', 'runtime/chip_series.ail', 'runtime/chip_virt.ail', 'runtime/chip_c6.ail', 'compiler/wasm.py', 'runtime/web.ail', 'runtime/web.js'):
        info = os.stat(os.path.join(ROOT, name))
        parts.append(f'{info.st_mtime_ns}.{info.st_size}')
    return digest(' '.join(parts).encode())


def location(path, suffix):
    return os.path.join(FOLDER, digest(os.path.normcase(os.path.abspath(path)).encode()) + suffix)


def load(path, suffix, version):
    """What `save` stored for `path`, or None if absent, damaged or from another compiler."""
    try:
        with open(location(path, suffix), 'rb') as f:
            stored, value = marshal.loads(f.read())
        return value if stored == version else None
    except (OSError, ValueError, EOFError, TypeError):
        return None


def save(path, suffix, version, value):
    write(location(path, suffix), marshal.dumps((version, value)))


def write(target, data):
    """Write via a temporary name so that parallel builds never see half a file."""
    temporary = f'{target}.{os.getpid()}.tmp'
    try:
        os.makedirs(FOLDER, exist_ok=True)
        with open(temporary, 'wb') as f:
            f.write(data)
        os.replace(temporary, target)
        return True
    except OSError:  # the cache is only an optimisation
        return False


def finished_build(path, version, suffix='.build'):
    """The EXE built from `path` if none of its source files changed since."""
    build = load(path, suffix, version)
    if not build:
        return None
    for source, stamp in build[0]:
        try:
            with open(source, 'rb') as f:
                if digest(f.read()) != stamp:
                    return None
        except OSError:
            return None
    return build[1]


def build_suffix(firmware=0, safe=None, chip=None):
    """Tells apart the programs that one source gives with different options."""
    return ('.build' if not firmware and not chip else f'.{chip}' if chip else f'.os{firmware}') + ('' if safe is None else '.safe-' + '-'.join(sorted(safe)))


def executable(data, kind='.exe' if os.name == 'nt' else '.run'):
    """A path holding exactly `data`, reused between runs."""
    path = os.path.join(FOLDER, digest(data) + kind)
    if os.path.exists(path):
        return path
    if not write(path, data):
        return None
    if os.name != 'nt':
        os.chmod(path, 0o755)
    for entry in os.scandir(FOLDER):  # drop programs not built for a day
        if entry.name.endswith(('.exe', '.run', '.bin')) and entry.stat().st_mtime < time.time() - 86400:
            try:
                os.remove(entry.path)
            except OSError:
                pass  # still running
    return path
