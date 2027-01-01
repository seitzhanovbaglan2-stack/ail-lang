"""A virtual computer (QEMU) without a window, to try the system: keys, mouse, pictures of the screen, what it prints.

from computer import Computer
with Computer('os.img') as c:
    c.wait('ready'); c.click(100, 200); c.keys('abc{ret}'); c.picture('a.png')
"""
import json
import os
import re
import socket
import subprocess
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PLACES = [os.environ.get('QEMU', ''), os.path.join(ROOT, 'build', 'qemu'), os.path.join(os.path.splitdrive(ROOT)[0] + os.sep, 'qemu'), os.path.join(os.environ.get('ProgramFiles', ''), 'qemu')]
QEMU = next((p for p in PLACES if p and os.path.isfile(os.path.join(p, 'qemu-system-x86_64.exe'))), '')
NAMES = {'\t': 'tab', ' ': 'spc', '\n': 'ret', '+': 'shift-equal', '*': 'shift-8', '(': 'shift-9', ')': 'shift-0', '/': 'slash', '.': 'dot', ',': 'comma', '-': 'minus',
         '=': 'equal', '\\': 'backslash', ':': 'shift-semicolon', ';': 'semicolon', '"': 'shift-apostrophe', "'": 'apostrophe', '_': 'shift-minus',
         '!': 'shift-1', '?': 'shift-slash', '<': 'shift-comma', '>': 'shift-dot', '|': 'shift-backslash', '&': 'shift-7', '%': 'shift-5', '$': 'shift-4',
         '[': 'bracket_left', ']': 'bracket_right'}


def command(image, memory='1G', extra=(), window=False):
    executable = os.path.join(QEMU, 'qemu-system-x86_64.exe')
    share = os.path.join(QEMU, 'share')
    display = 'none'
    if window:
        # The bundled QEMU's SDL window can freeze during boot on Windows.
        available = subprocess.run([executable, '-L', share, '-display', 'help'], capture_output=True).stdout.splitlines()
        display = 'gtk' if b'gtk' in available else 'sdl'
    return [executable, '-L', share, '-m', memory, '-nic', 'none', '-rtc', 'base=localtime', '-name', 'Шаңырақ',
            '-drive', 'if=pflash,format=raw,unit=0,readonly=on,file=' + os.path.join(share, 'edk2-x86_64-code.fd'),
            '-drive', f'format=raw,file={image}', '-vga', 'std',
            '-display', display, *extra]


class Computer:
    def __init__(self, image, memory='1G', extra=(), size=(1280, 800), name=''):
        """With a `name` the image stays as it is, and several can run from it at the same time."""
        with socket.socket() as s:
            s.bind(('127.0.0.1', 0))
            port = s.getsockname()[1]
        self.log, self.size = image + name + '.txt', size
        if name:
            extra = (*extra, '-snapshot')
        open(self.log, 'w').close()
        self.process = subprocess.Popen([*command(image, memory, extra), '-no-reboot', '-serial', 'file:' + self.log, '-qmp',
                                         f'tcp:127.0.0.1:{port},server=on,wait=off'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            try:
                self.line = socket.create_connection(('127.0.0.1', port), 5)
                break
            except OSError:
                if self.process.poll() is not None:
                    raise OSError('QEMU did not start: ' + ' '.join(map(str, self.process.args))) from None
                time.sleep(0.1)
        self.line.settimeout(30)
        self.talk = self.line.makefile('rw', encoding='utf-8')
        self.talk.readline()
        self.ask('qmp_capabilities')

    def ask(self, name, **arguments):
        self.talk.write(json.dumps({'execute': name, 'arguments': arguments}) + '\n')
        self.talk.flush()
        while 'event' in (answer := json.loads(self.talk.readline())):
            pass
        return answer

    def keys(self, text, pause=0.06):
        for c in re.findall(r'\{[\w-]+\}|(?s:.)', text):
            name = c[1:-1] if len(c) > 1 else NAMES.get(c) or ('shift-' + c.lower() if c.isupper() else c)
            self.ask('human-monitor-command', **{'command-line': 'sendkey ' + name + ' 40'})
            time.sleep(pause)

    def move(self, x, y):
        self.ask('input-send-event', events=[{'type': 'abs', 'data': {'axis': a, 'value': int(v * 32767 / s) + 1}}
                                             for a, v, s in (('x', x, self.size[0]), ('y', y, self.size[1]))])
        time.sleep(0.06)

    def button(self, down, which='left'):
        self.ask('input-send-event', events=[{'type': 'btn', 'data': {'down': down, 'button': which}}])
        time.sleep(0.06)

    def click(self, x, y, which='left', times=1):
        self.move(x, y)
        for _ in range(times):
            self.button(True, which)
            self.button(False, which)

    def drag(self, x1, y1, x2, y2, steps=6):
        self.move(x1, y1)
        self.button(True)
        for i in range(1, steps + 1):
            self.move(x1 + (x2 - x1) * i / steps, y1 + (y2 - y1) * i / steps)
        self.button(False)

    def picture(self, path):
        raw = os.path.abspath(path) + '.ppm'
        self.ask('screendump', filename=raw)
        for _ in range(50):
            if os.path.exists(raw) and os.path.getsize(raw) > 1000:
                break
            time.sleep(0.05)
        time.sleep(0.1)
        from PIL import Image
        with Image.open(raw) as p:
            self.size = p.size
            p.save(path)
        os.remove(raw)

    def text(self):
        with open(self.log, encoding='utf-8', errors='replace') as f:
            return re.sub(r'\x1b\[[0-9;=]*[a-zA-Z]', '', f.read()).replace('\r', '')

    def wait(self, text, seconds=60, start=0):
        end = time.time() + seconds
        while text not in self.text()[start:]:
            if time.time() > end or self.process.poll() is not None or 'fault in Жұмыс' in self.text():
                raise AssertionError(f'no "{text}" after {seconds} s: {self.text()[-1500:]}')
            time.sleep(0.1)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        if self.process.poll() is None:
            self.process.kill()
        self.process.wait()
        self.line.close()
