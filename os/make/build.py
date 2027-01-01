"""Makes the disk of the system, and starts it in a virtual computer.

python build.py                 writes os/build/shangyraq.img: for a USB stick (written as a whole, with Rufus for example) or QEMU
python build.py --vhd           os/build/shangyraq.vhd instead: for Hyper-V (generation 2, without Secure Boot) and others
python build.py --run           starts it in a window with QEMU; the image is made first if it is missing or --new is there too
  --room MEGABYTES              free place on the disk (200)
python build.py --update D:     a newer system on a USB stick that already has it, as one file; what was saved there stays

On the disk: the sample programs for Android and iOS, some programs of examples/ made for Windows, and everything in os/disk:
put your own .exe, .apk, .ipa into os/disk/Programs, and a Linux with bin, lib, usr, ... into os/disk/Linux.
What programs save lives in the image; making it again starts from nothing.
"""
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
OS, ROOT = os.path.dirname(HERE), os.path.dirname(os.path.dirname(HERE))
OWN, OUT = os.path.join(OS, 'disk'), os.path.join(OS, 'build')
WINDOWS = {'games/snake_ui.ail': 'Snake.exe', 'games/mario.ail': 'Mario.exe', 'games/bakery.ail': 'Bakery.exe', 'programs/loan.ail': 'Loan.exe'}


def ail(*words):
    done = subprocess.run([sys.executable, os.path.join(ROOT, 'ail.py'), *words], cwd=ROOT, capture_output=True, text=True, encoding='utf-8')
    if done.returncode:
        sys.exit(done.stdout + done.stderr)


def collect(folder):
    """Puts everything for the disk into this folder."""
    if os.path.isdir(OWN):
        shutil.copytree(OWN, folder, dirs_exist_ok=True)
    for name in ('Windows', 'Android', 'iOS'):
        os.makedirs(os.path.join(folder, 'Programs', name), exist_ok=True)
    for source, name in WINDOWS.items():
        path = os.path.join(ROOT, 'examples', *source.split('/'))
        if os.path.isfile(path):
            ail('build', path, '-o', os.path.join(folder, 'Programs', 'Windows', name))
    for system, end in (('android', '.apk'), ('ios', '.ipa')):
        samples = os.path.join(OS, 'samples', system)
        for name in os.listdir(samples):
            if name.endswith(end):
                shutil.copy(os.path.join(samples, name), os.path.join(folder, 'Programs', {'android': 'Android', 'ios': 'iOS'}[system], name.capitalize()))


def make(target, room):
    os.makedirs(OUT, exist_ok=True)
    with tempfile.TemporaryDirectory() as folder:
        collect(folder)
        ail('build', os.path.join(OS, 'os.ail'), '--os', '--memory', '256', '--room', str(room), '-o', target,
            *(os.path.join(folder, x) for x in sorted(os.listdir(folder))))
    print(target, os.path.getsize(target) >> 20, 'MB')


def update(place):
    """Changes only the system on a stick that was written before."""
    target = os.path.join(place + os.sep if place.endswith(':') else place, 'EFI', 'BOOT', 'BOOTX64.EFI')
    if not os.path.isfile(target) or not os.path.isdir(os.path.join(target, '..', '..', '..', 'Programs')):
        sys.exit(f'{place} has no Shangyraq on it. Write os/build/shangyraq.img to the stick first.')
    with tempfile.TemporaryDirectory() as folder:
        made = os.path.join(folder, 'new.efi')
        ail('build', os.path.join(OS, 'os.ail'), '--os', '--memory', '256', '-o', made)
        with open(made, 'rb') as f:
            data = f.read()
    with open(target, 'r+b') as f:
        f.write(data)
        f.truncate()
        f.flush()
        os.fsync(f.fileno())
    with open(target, 'rb') as f:
        if f.read() != data:
            sys.exit(f'{target} was not written well. Write the whole image again.')
    print(target, len(data), 'bytes: updated')


def main(words):
    if '-h' in words or '--help' in words:
        print(__doc__)
        return
    if '--update' in words:
        update(words[words.index('--update') + 1])
        return
    room = int(words[words.index('--room') + 1]) if '--room' in words else 200
    image = os.path.join(OUT, 'shangyraq' + ('.vhd' if '--vhd' in words else '.img'))
    if '--run' not in words or '--new' in words or not os.path.isfile(image):
        make(image, room)
    if '--run' in words:
        sys.path.insert(0, HERE)
        import computer
        if not computer.QEMU:
            sys.exit('QEMU was not found in: ' + ', '.join(p for p in computer.PLACES if p) + '\nInstall it (https://www.qemu.org) or set QEMU to its folder.')
        subprocess.run(computer.command(image, window=True))


if __name__ == '__main__':
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding='utf-8', errors='backslashreplace')
    main(sys.argv[1:])
