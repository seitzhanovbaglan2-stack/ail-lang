"""A computer without Windows, in a window: runs what `ail build --os` makes, for `ail prog.ail --os`.

It loads the program into this process and gives it tables of functions like those of the UEFI firmware. Memory is
handed out full of garbage, as on a real computer. Text goes to the output, and the screen to a window or a picture.

python firmware.py program source folder megabytes [picture.png] [keys] [seconds]     (the last three may be empty)
"""
import ctypes
import os
import queue
import struct
import sys
import threading
import time

P, U64 = ctypes.c_void_p, ctypes.c_uint64
kernel = ctypes.WinDLL('kernel32')
kernel.VirtualAlloc.restype, kernel.VirtualAlloc.argtypes = P, (P, ctypes.c_size_t, ctypes.c_uint32, ctypes.c_uint32)
NOT_READY, NOT_FOUND, OUT_OF_MEMORY, INVALID_PARAMETER = (1 << 63 | n for n in (6, 14, 9, 2))
WIDTH, HEIGHT = 1024, 768
NAMED = {'{up}': '\ue001', '{down}': '\ue002', '{right}': '\ue003', '{left}': '\ue004', '{esc}': '\ue017', '{enter}': '\r'}
keep, blocks, taken = [], [], [0]


def guid(a, b, c, *rest):
    return struct.pack('<IHH8B', a, b, c, *rest)


GOP = guid(0x9042A9DE, 0x23DC, 0x4A38, 0x96, 0xFB, 0x7A, 0xDE, 0xD0, 0x80, 0x51, 0x6A)
FILES = guid(0x964E5B22, 0x6459, 0x11D2, 0x8E, 0x39, 0x00, 0xA0, 0xC9, 0x69, 0x72, 0x3B)
IMAGE = guid(0x5B1B31A1, 0x9562, 0x11D2, 0x8E, 0x3F, 0x00, 0xA0, 0xC9, 0x69, 0x72, 0x3B)
FILE_INFO = guid(0x09576E92, 0x6D3F, 0x11D2, 0x8E, 0x39, 0x00, 0xA0, 0xC9, 0x69, 0x72, 0x3B)


def function(action, count, result=0):
    def call(*args):
        try:
            value = action(*[a or 0 for a in args])
            return result if value is None else value
        except BaseException as e:
            leave(1, f'{type(e).__name__}: {e}')
    f = ctypes.CFUNCTYPE(U64, *[P] * count)(call)
    keep.append(f)
    return ctypes.cast(f, P).value


def missing(name):
    return function(lambda *a: leave(1, f'{name} of the firmware is not in this imitation of a computer'), 4)


def table(*fields):
    data = (U64 * len(fields))(*[f if isinstance(f, int) else missing(f) for f in fields])
    keep.append(data)
    return ctypes.addressof(data)


def text(at):
    return ctypes.wstring_at(at)


def put64(at, value):
    U64.from_address(at).value = value


def picture_bytes(screen):
    """The screen as red, green, blue for each point."""
    raw, out = bytes(screen), bytearray(WIDTH * HEIGHT * 3)
    out[0::3], out[1::3], out[2::3] = raw[2::4], raw[1::4], raw[0::4]
    return out


def save_picture(path, screen):
    import zlib
    rows, size = picture_bytes(screen), WIDTH * 3
    piece = lambda kind, data: struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
    data = zlib.compress(b''.join(b'\0' + rows[y * size:(y + 1) * size] for y in range(HEIGHT)), 6)
    with open(path, 'wb') as f:
        f.write(b'\x89PNG\r\n\x1a\n' + piece(b'IHDR', struct.pack('>IIBBBBB', WIDTH, HEIGHT, 8, 2, 0, 0, 0)) + piece(b'IDAT', data) + piece(b'IEND', b''))


def show_window(screen, changed, keys):
    """Runs in its own thread: the program keeps the main one."""
    import tkinter
    root = tkinter.Tk()
    root.title('AIL OS')
    root.resizable(False, False)
    photo = tkinter.PhotoImage(width=WIDTH, height=HEIGHT)
    tkinter.Label(root, image=photo, borderwidth=0).pack()
    scans = {'Up': 1, 'Down': 2, 'Right': 3, 'Left': 4, 'Escape': 0x17}

    def press(event):
        c = chr(0xE000 + scans[event.keysym]) if event.keysym in scans else event.char
        if c:
            keys.put(c)

    def draw():
        if changed.is_set():
            changed.clear()
            photo.configure(data=b'P6 %d %d 255\n' % (WIDTH, HEIGHT) + picture_bytes(screen), format='ppm')
        root.after(20, draw)
    root.bind('<Key>', press)
    root.protocol('WM_DELETE_WINDOW', lambda: leave(0))
    root.lift()
    root.focus_force()
    draw()
    root.mainloop()


def leave(code, why=None):
    """End the program; `why` tells what went wrong."""
    out.flush()
    if finish:
        finish.pop()()
    if why:
        print(why, file=sys.stderr, flush=True)
    os._exit(code & 0xFF)


out, finish = sys.stdout.buffer, []


def main(program, source, folder, megabytes, picture='', typed='', seconds=''):
    for name, key in NAMED.items():
        typed = typed.replace(name, key)
    keys, screen, changed, windows = queue.SimpleQueue(), (ctypes.c_uint32 * (WIDTH * HEIGHT))(), threading.Event(), []
    quiet = bool(picture or typed or seconds)                      # a test: no window, and no person to type
    memory = (int(megabytes) * 2 << 20) + (64 << 20)
    for c in typed.replace('\\n', '\r').replace('\n', '\r'):
        keys.put(c)
    if picture:
        finish.append(lambda: save_picture(picture, screen))
    if seconds:
        clock_out = threading.Timer(float(seconds), lambda: leave(1, f'still running after {float(seconds):g} s'))
        clock_out.daemon = True
        clock_out.start()

    def console():                                                 # keys typed in the terminal
        if sys.stdin and sys.stdin.isatty():
            import msvcrt
            arrows = {'H': 1, 'P': 2, 'M': 3, 'K': 4}
            while True:
                c = msvcrt.getwch()
                if c in '\0\xe0':
                    c = chr(0xE000 + arrows.get(msvcrt.getwch(), 0))
                if c == '\x03':
                    leave(130)
                keys.put(chr(0xE017) if c == '\x1b' else c)
        elif sys.stdin:
            for c in sys.stdin.buffer.read().decode('utf-8', 'replace').replace('\r\n', '\n'):
                keys.put('\r' if c == '\n' else c)
        keys.put('')                                               # nothing more will come

    if quiet:
        keys.put('')
    else:
        threading.Thread(target=console, daemon=True).start()

    def show(_, s):
        out.write(text(s).replace('\r\n', '\n').encode('utf-8', 'replace'))
        out.flush()

    def pages(kind, use, count, at):
        size = count << 12
        if taken[0] + size > memory:
            return OUT_OF_MEMORY
        taken[0] += size
        p = kernel.VirtualAlloc(None, size, 0x103000, 0x40)  # from the top, above the stacks that Windows watches
        ctypes.memset(p, 0xCD, size)
        blocks.append((p, size))
        put64(at, p)

    waiting = []

    def next_key(wait):
        """Move the next key into `waiting`. False if there is none."""
        if waiting:
            return True
        try:
            c = keys.get(wait, None if wait else 0)
        except queue.Empty:
            return False
        if not c:                                                  # the input has ended
            keys.put('')
            if not wait:
                return False
            if windows:                                            # only the window is left to type in
                while not c:
                    keys.get()
                    c = keys.get()
                    keys.put('')
            else:
                leave(1 if quiet else 0, 'waiting for a key, but no more were given (--keys "abc{enter}")' if quiet else None)
        waiting.append(c)
        return True

    def read_key(_, key):
        if not next_key(False):
            return NOT_READY
        c = ord(waiting.pop(0))
        scan, char = (c - 0xE000, 0) if 0xE000 <= c < 0xE100 else (0, c if c < 0x10000 else 0xFFFD)
        ctypes.memmove(key, struct.pack('<HH', scan, char), 4)

    def wait(count, events, index):
        next_key(True)
        put64(index, 0)

    def open_file(this, new, name, mode, _):
        path = os.path.join(folder, text(name).replace('\\', os.sep))
        mode &= (1 << 64) - 1
        if mode not in (1, 3, 1 << 63 | 3):                        # real firmware takes nothing else
            return INVALID_PARAMETER
        if not os.path.isfile(path) and not mode >> 63:
            return NOT_FOUND
        flags = os.O_BINARY | (os.O_RDWR if mode & 2 else os.O_RDONLY) | (os.O_CREAT if mode >> 63 else 0)
        put64(new, make_file(os.open(path, flags), path))

    def make_file(fd, path):
        def read(this, size, to):
            data = os.read(fd, U64.from_address(size).value)
            ctypes.memmove(to, data, len(data))
            put64(size, len(data))

        def delete(this):
            os.close(fd)
            os.remove(path)

        def info(this, kind, size, to):
            assert ctypes.string_at(kind, 16) == FILE_INFO, 'wrong kind of file information'
            ctypes.memmove(to, struct.pack('<QQQ', 80, os.fstat(fd).st_size, 0), 24)
            put64(size, 80)
        return table(0x10000, function(open_file, 5), function(lambda this: os.close(fd) if fd is not None else None, 1), function(delete, 1),
                     function(read, 3), function(lambda this, size, p: os.write(fd, ctypes.string_at(p, U64.from_address(size).value)) * 0, 3),
                     'GetPosition', function(lambda this, at: os.lseek(fd, at, 0) * 0, 2), function(info, 4), 'SetInfo', function(lambda this: 0, 1))

    def blt(this, buffer, what, sx, sy, dx, dy, width, height, delta):
        what &= 0xFFFFFFFF
        assert what in (0, 2) and dx + width <= WIDTH and dy + height <= HEIGHT, f'bad picture {what} {dx} {dy} {width} {height}'
        for y in range(height):
            to = ctypes.addressof(screen) + ((dy + y) * WIDTH + dx) * 4
            if what == 0:
                ctypes.memmove(to, ctypes.string_at(buffer, 4) * width, width * 4)
            else:
                ctypes.memmove(to, buffer + (sy + y) * (delta or width * 4) + sx * 4, width * 4)
        changed.set()
        if not quiet and not windows:
            windows.append(threading.Thread(target=show_window, args=(screen, changed, keys), daemon=True))
            windows[0].start()

    def protocol(kind, to):
        kind = ctypes.string_at(kind, 16)
        if kind not in protocols:
            return NOT_FOUND
        put64(to, protocols[kind])

    def reset(kind, *_):
        leave(0)

    def clock(to, _):
        t = time.localtime()
        ctypes.memmove(to, struct.pack('<HBBBBBBIhBB', t.tm_year, t.tm_mon, t.tm_mday, t.tm_hour, t.tm_min, t.tm_sec, 0, 0, 2047, 0, 0), 16)

    with open(program, 'rb') as f:
        data = f.read()
    pe, = struct.unpack_from('<I', data, 60)
    count, = struct.unpack_from('<H', data, pe + 6)
    entry, = struct.unpack_from('<I', data, pe + 40)
    size, headers = struct.unpack_from('<II', data, pe + 80)
    assert struct.unpack_from('<H', data, pe + 92)[0] == 10, 'not a UEFI program'
    base = kernel.VirtualAlloc(None, size, 0x3000, 0x40)
    ctypes.memmove(base, data, headers)
    for i in range(count):
        length, at, raw, start = struct.unpack_from('<IIII', data, pe + 264 + 40 * i + 8)
        ctypes.memmove(base + at, data[start:start + min(raw, length)], min(raw, length))

    simple = lambda n: function(lambda *a: 0, n)
    output = table(simple(2), function(show, 2), 'TestString', 'QueryMode', 'SetMode', simple(2), simple(1), simple(3), simple(2), 0)
    event = 0x1234
    keyboard = table(simple(2), function(read_key, 2), event)
    info = (ctypes.c_uint32 * 9)(0, WIDTH, HEIGHT, 1, 0, 0, 0, 0, WIDTH)
    keep.append(info)
    mode = table(1, ctypes.addressof(info), 36, ctypes.addressof(screen), len(screen) * 4)
    protocols = {IMAGE: table(0x1000, 0, 0, 0x99, 0, 0, 0, 0, base, size), GOP: table('QueryMode', 'SetMode', function(blt, 10), mode),
                 FILES: table(0x10000, function(lambda this, root: put64(root, make_file(None, folder)), 2))}
    boot = table(0, 0, 0, 'RaiseTPL', 'RestoreTPL', function(pages, 4), function(lambda *a: 0, 2), 'GetMemoryMap', 'AllocatePool', 'FreePool',
                 'CreateEvent', 'SetTimer', function(wait, 3), 'SignalEvent', 'CloseEvent', 'CheckEvent', 'Install', 'Reinstall', 'Uninstall',
                 function(lambda handle, kind, to: protocol(kind, to), 3), 0, 'Notify', 'LocateHandle', 'LocatePath', 'InstallTable', 'LoadImage',
                 'StartImage', function(lambda image, code, n, p: leave(code), 4), 'UnloadImage', 'ExitBootServices', 'Count',
                 function(lambda us: time.sleep(us / 1e6), 1), simple(4), 'Connect', 'Disconnect', 'Open', 'Close', 'Information',
                 'HandlesOf', 'HandleBuffer', function(lambda kind, key, to: protocol(kind, to), 3))
    runtime = table(0, 0, 0, function(clock, 2), 'SetTime', 'GetWakeup', 'SetWakeup', 'SetMap', 'Convert', 'GetVariable', 'NextVariable',
                    'SetVariable', 'Monotonic', function(reset, 4))
    system = table(0, 0, 0, 0, 0, 0, keyboard, 0, output, 0, output, runtime, boot)

    def crashed(about):
        """Called by Windows for any exception; those of the program end it."""
        record, state = (U64 * 2).from_address(about)
        code, rip = ctypes.c_uint32.from_address(record).value, U64.from_address(state + 0xF8).value
        if not 0 <= rip - base < size and (rip or code != 0xC0000005):  # a null function leaves RIP at 0
            return 0
        from crash import CRASHES, NULL, Module, Stop, explain
        why = CRASHES.get(code) or (NULL if code == 0xC0000005 else f'stopped by the processor, code {code:#x}')
        if code == 0xC000001D:                                     # the trap says which check failed
            why = {b'\xFF\xC0': NULL, b'\xB9\xC0': CRASHES[0xC0000420], b'\xB9\xC1': CRASHES[0xC00000FD]}.get(ctypes.string_at(rip + 1, 2), why)
        if code == 0xC0000096:
            why = 'a privileged instruction: it works on a real computer, but not in this imitation'
        calls = []
        try:
            from ailc02 import code_map
            stop = Stop.__new__(Stop)
            stop.frames = []
            registers = list((U64 * 16).from_address(state + 0x78))
            rest = next(at + n - registers[4] for at, n in blocks if at <= registers[4] < at + n)
            read = lambda at, n: ctypes.string_at(at, min(n, base + size - at)) if base <= at < base + size else None
            stop.walk(read, [Module(read, base)], registers, rip, registers[4], ctypes.string_at(registers[4], rest))
            calls = explain(stop, source, code_map(source, data, firmware=int(megabytes)))[1]
        except Exception:                                          # the reason alone is useful too
            pass
        why = '\n  '.join([why, *calls])
        leave(1, f'runtime error: {why}')
        return 0

    handler = ctypes.WINFUNCTYPE(ctypes.c_long, P)(crashed)
    keep.append(handler)
    kernel.AddVectoredExceptionHandler.argtypes = ctypes.c_ulong, P
    kernel.AddVectoredExceptionHandler(1, ctypes.cast(handler, P))
    ctypes.CFUNCTYPE(U64, U64, U64)(base + entry)(0x77, system)


if __name__ == '__main__':
    main(*sys.argv[1:])
