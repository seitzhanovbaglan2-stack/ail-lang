"""Runs a program for Linux and turns the places of a crash into lines. A program stops itself at a fault (__fault in runtime/linux.ail)
and writes why and where: for people, or, if the variable AIL_TRACE names one, into a file of this process."""
import os
import signal
import struct
import subprocess
import time
from bisect import bisect_right
from threading import Thread

from lines import explain, short


class Stop:
    """`frames` holds (offset in the program, is it the innermost call) from the inside out."""
    def __init__(self, why, places, data):
        self.why, self.frames, self.data = why, [(p, i == 0) for i, p in enumerate(places)], data

    def sort_out(self, functions):
        """The stack also holds places of calls that are over. A call counts if it leads to the function of the one before."""
        starts, kept, before = [f[0] for f in functions], [], None
        for at, inner in self.frames:
            if not inner and self.data[at - 5] == 0xE8 and before is not None:
                if at + struct.unpack_from('<i', self.data, at - 4)[0] != before:
                    continue
            kept.append((at, inner))
            i = bisect_right(starts, at - (not inner)) - 1
            before = starts[i] if i >= 0 and at - (not inner) < functions[i][1] else None
        self.frames = kept


def run(exe, arguments, capture, timeout, sign=None):
    """Return (exit code or None after a timeout, output, Stop or None). If the program writes the byte `sign`, the time starts again."""
    source, sink = os.pipe()
    output, begun = [], [time.monotonic()]
    process = subprocess.Popen([exe, *arguments], stdout=subprocess.PIPE if capture else None, pass_fds=[sink], env={**os.environ, 'AIL_TRACE': str(sink)})
    os.close(sink)

    def read():
        while part := os.read(process.stdout.fileno(), 65536):
            output.append(part)
            if sign and sign in part:
                begun[0] = time.monotonic()
    reader = Thread(target=read, daemon=True)
    if capture:
        reader.start()
    late = False
    while True:
        try:
            code = process.wait(max(begun[0] + timeout - time.monotonic(), 0.001) if timeout else None)
            break
        except subprocess.TimeoutExpired:
            if time.monotonic() < begun[0] + timeout:
                continue
            late = True
            process.send_signal(signal.SIGTRAP)                     # it tells where it is
            try:
                process.wait(1)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            code = None
            break
        except BaseException:
            process.kill()
            raise
    if capture:
        reader.join(5)
    os.set_blocking(source, False)                                  # a program that it started may still hold the other end
    told = b''
    try:
        while part := os.read(source, 65536):
            told += part
    except BlockingIOError:
        pass
    os.close(source)
    stop = None
    for text in told.decode('utf-8', 'replace').split('\x01')[1:]:
        who, _, rest = text.partition(' ')
        why, _, places = rest.partition('\n')
        if who == str(process.pid):
            with open(exe, 'rb') as f:
                stop = Stop(why, [int(p, 16) for p in places.split()], f.read())
    if code is not None and code < 0:
        stop = stop or Stop(f"stopped by signal {-code}", [], b'')
        code = 128 - code
    return None if late else code, b''.join(output), stop


def describe(code, stop, timeout, path, functions):
    """Return (why the program did not end well or None, lines like 'a.ail:3 in f: x = y[i]')."""
    if code is None:
        why = f"still running after {timeout:g} s"
    elif stop:
        why = stop.why
    else:
        return None, []
    known = functions() if stop and stop.frames else []
    if not known:
        return why + " (endless loop?)" * (code is None), []
    stop.sort_out(known)
    top, calls = explain(stop, path, known)
    if code is None:
        why += " (waiting for input)" if 'getc' in top else " (endless loop?)"
    return why, calls
