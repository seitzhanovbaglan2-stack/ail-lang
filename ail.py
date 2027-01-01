#!/usr/bin/env python3
"""AIL command line.

  ail new [KIND] [prog.ail]        a ready program to change; without KIND: the list of them
  ail help [WORD]                  the language on one page; WORD: a module such as window, or anything to look up
  ail prog.ail [args]              compile and run (same as: ail run prog.ail)
  ail build prog.ail [-o out.exe]  write an EXE
  ail check prog.ail               list errors only
  ail test [prog.ail | folder]     run the tests in a program or folder (default: this folder)

  ail build prog.ail -o x.html     a page for browsers with everything in it; more file names put those files in for read_file(...)
  ail build prog.ail -o x.wasm     only the program, and beside it ail.js, which starts it in a page: ailStart(canvas, bytes, {files})
  ail where prog.ail BYTE...       the lines of an error that a browser reports

  ail build prog.ail --linux [-o x]   a program for Linux (x86-64), one file that needs nothing else there
  ail prog.ail --linux             run it at once in Linux for Windows (WSL), if that is installed
  ail where prog.ail --linux X...  the lines of an error that it reported
  ./ail.sh ...                     all of this in Linux itself (Python 3.10 or newer): there --linux goes without saying, --windows makes an EXE

  ail prog.ail --os                run a program that starts without Windows, in an imitation of a computer
  ail build prog.ail --os -o x     write x.efi, or a disk to start a computer from: x.img (USB stick), x.vhd (virtual machine);
                                   more names put those files and folders on the disk

  ail prog.ail --chip              run a program for an ESP32-C6, a RISC-V chip, in an imitation of it
  ail build prog.ail --chip        write x.bin for its flash memory, address 0 (not yet tried on a real one)

  --safe                           with run, build and check: refuse everything that is not checked (addresses, extern), and
                                   files, network and other programs unless allowed: --allow files,net,run

Options: --json (result as JSON), --timeout SECONDS (for run; 10 with --json. For each test: 10).
For test: --cases N for tests with values (100), --seed N for other ones, --again also what passed and did not change.
With --os: --keys "abc{enter}{up}{esc}" types these, --picture screen.png saves the last screen (both without a window),
--memory MEGABYTES for its objects (64), --room MEGABYTES stay free on the disk.
Other words after the file name go to the program.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'compiler'))
import cache  # the compiler itself is imported only when something changed


def show_json(value):
    import json
    print(json.dumps(value))


def report(errors, path, file=None):
    """Two short lines per error: position, message and hint; then the source line."""
    from lines import short
    sources = {}
    for e in errors:
        name = e.file or file or path
        if name not in sources:
            try:
                with open(name, encoding='utf-8', errors='replace') as f:
                    sources[name] = f.read().split('\n')
            except OSError:
                sources[name] = []
        print(f"{short(name, path)}:{e.line}:{e.col}: {e.error_id} {e.message}" + (f" ({e.hint})" if e.hint else ''), file=sys.stderr)
        if 0 < e.line <= len(sources[name]):
            print(f"    {sources[name][e.line - 1].strip()}", file=sys.stderr)


def run(path, data, arguments, as_json, timeout, safe=None):
    exe = cache.executable(data)
    if exe is None:
        print("cannot write to the cache folder " + cache.FOLDER, file=sys.stderr)
        return 1
    if os.name == 'nt':
        import crash as tracer
    else:
        import crash_linux as tracer
    sys.stdout.flush()
    code, output, stop = tracer.run(exe, arguments, as_json, timeout)

    def functions():
        from ailc02 import code_map
        return code_map(path, data, safe=safe, linux=os.name != 'nt')
    crash, calls = tracer.describe(code, stop, timeout, path, functions)
    if as_json:
        result = {'ok': not crash, 'exit_code': code, 'crash': crash, 'stdout': output.decode('utf-8', 'replace'), 'exe_bytes': len(data)}
        if crash:
            result['calls'] = calls
        show_json(result)
    elif crash:
        print(f"runtime error: {crash}", *calls, sep='\n  ', file=sys.stderr)
    return 1 if crash else code & 0xFF


def run_without_windows(path, data, options, as_json):
    import subprocess
    exe = cache.executable(data)
    if exe is None:
        print("cannot write to the cache folder " + cache.FOLDER, file=sys.stderr)
        return 1
    sys.stdout.flush()
    folder = os.path.dirname(os.path.abspath(path))
    command = [sys.executable, '-S', '-E', os.path.join(cache.ROOT, 'compiler', 'firmware.py'), exe, path, folder, *options]
    done = subprocess.run(command, stdout=subprocess.PIPE if as_json else None, stderr=subprocess.PIPE if as_json else None)
    died = "runtime error: endless recursion, or memory that is not the program's own" if done.returncode > 255 else None
    if as_json:
        why = died or (done.stderr.decode('utf-8', 'replace').strip() or None if done.returncode else None)
        show_json({'ok': not why, 'exit_code': done.returncode, 'crash': why, 'stdout': done.stdout.decode('utf-8', 'replace'), 'exe_bytes': len(data)})
        return 1 if why else done.returncode
    if died:
        print(died, file=sys.stderr)
    return 1 if died else done.returncode


def run_in_wsl(data, arguments):
    """Linux for Windows runs it. Input, output and folder are those of this process."""
    import subprocess
    program = cache.executable(data, '.run')
    try:
        if program is None or subprocess.run(['wsl.exe', '-e', 'true'], capture_output=True, timeout=60).returncode:
            raise OSError
    except (OSError, subprocess.TimeoutExpired):
        print("there is no Linux on this computer (WSL). To take the program to one: ail build prog.ail --linux", file=sys.stderr)
        return 1
    drive, rest = os.path.splitdrive(program)
    sys.stdout.flush()
    return subprocess.run(['wsl.exe', '-e', f'/mnt/{drive[0].lower()}' + rest.replace('\\', '/'), *arguments]).returncode


def run_on_chip(data, as_json, timeout):
    """runtime/board.ail imitates the chip."""
    import subprocess
    from ailc02 import compile_path
    board = cache.executable(compile_path(os.path.join(cache.ROOT, 'runtime', 'board.ail')))
    program = cache.executable(data, '.bin')
    if board is None or program is None:
        print("cannot write to the cache folder " + cache.FOLDER, file=sys.stderr)
        return 1
    sys.stdout.flush()
    done = subprocess.run([board, program, str(timeout or 0), '1' if as_json else '0'], stdout=subprocess.PIPE if as_json else None,
                          stderr=subprocess.PIPE if as_json else None)
    if as_json:
        text = done.stdout.decode('utf-8', 'replace')
        crash = text.rpartition('runtime error: ')[2].split('\n')[0] if done.returncode == 1 and 'runtime error: ' in text else None
        if done.returncode == 124:
            crash = f"still running after {timeout:g} s"
        show_json({'ok': not crash, 'exit_code': done.returncode, 'crash': crash, 'stdout': text, 'pins': done.stderr.decode('utf-8', 'replace'),
                   'bin_bytes': len(data)})
    return done.returncode


def finished_file(target, data, files, room=0):
    """What to write to `target`: a program, or a disk with it."""
    kind = os.path.splitext(target)[1].lower()
    if kind not in ('.img', '.vhd'):
        return data
    import disk
    whole = disk.image(data, [disk.tree(name) for name in files], room)
    return disk.virtual_disk(whole) if kind == '.vhd' else whole


def build_for_browser(path, output, names, as_json, safe):
    """A page with everything in it, also the files `names`; or the program alone, and beside it the ail.js that starts it."""
    from ailc02 import CompileErrors, compile_path, error_dict
    import wasm
    try:
        data = compile_path(path, safe=safe, web=True)
    except CompileErrors as e:
        if as_json:
            show_json({'ok': False, 'errors': [error_dict(x, path) for x in e.errors]})
        else:
            report(e.errors, path)
        return 1
    result = {'ok': True, 'wasm_bytes': len(data), 'file': output}
    try:
        files = {}
        for name in names:
            with open(name, 'rb') as f:
                files[os.path.basename(name)] = f.read()
        if output.endswith('.html'):
            whole = wasm.page(data, os.path.splitext(os.path.basename(path))[0], files)
        else:
            whole = data
            with open(os.path.join(os.path.dirname(output), 'ail.js'), 'w', encoding='utf-8', newline='\n') as f:
                f.write(wasm.squeezed(wasm.read('web.js')) + '\n')
        with open(output, 'wb') as f:
            f.write(whole)
    except OSError as e:
        result = {'ok': False, 'error': f"Cannot write {output}: {e.strerror}"}
    show_json(result) if as_json else print(' '.join(f"{k}={v}" for k, v in result.items()))
    return 0 if result['ok'] else 1


def made_for_os(words):
    """Does the program use std/os? Then it is not one for Windows."""
    try:
        with open(next(w for w in words if w.endswith('.ail')), 'rb') as f:
            return b'\nuse "std/os"' in b'\n' + f.read()
    except (OSError, StopIteration):
        return False


def main(words):
    for stream in (sys.stdout, sys.stderr):  # never crash on a character the console lacks
        stream.reconfigure(encoding=None if stream.isatty() else 'utf-8', errors='backslashreplace')      # a pipe gets every letter
    command = words.pop(0) if words and words[0] in ('run', 'build', 'check', 'test', 'new', 'help', 'where') else 'run'
    if command in ('new', 'help'):
        import guide
        return guide.new(words) if command == 'new' else guide.explain(words, __doc__.strip())
    cases, seed, again = 100, 0, False
    as_json, timeout, output, rest, safe, chip = False, None, None, [], None, None
    linux = os.name != 'nt'
    without_windows, memory, keys, picture, room = '--os' in words or made_for_os(words), 64, '', '', 0
    while words:
        word = words.pop(0)
        if word == '--json':
            as_json = True
        elif word == '--timeout' and words:
            timeout = float(words.pop(0))
        elif command == 'test' and word in ('--cases', '--seed') and words and words[0].isdigit():
            n = min(int(words.pop(0)), 2000000000)
            cases, seed = (max(n, 1), seed) if word == '--cases' else (cases, n)
        elif command == 'test' and word == '--again':
            again = True
        elif word == '--safe':
            safe = safe or ()
        elif word == '--allow' and words:
            safe = [*(safe or ()), *words.pop(0).split(',')]
        elif word == '--os':
            pass
        elif word in ('--linux', '--windows'):
            linux = word == '--linux'
        elif word == '--chip':
            chip = 'c6'
        elif without_windows and word == '--keys' and words:
            keys = words.pop(0)
        elif without_windows and word == '--picture' and words:
            picture = words.pop(0)
        elif without_windows and word == '--memory' and words and words[0].isdigit():
            memory = min(max(int(words.pop(0)), 1), 16384)
        elif without_windows and word == '--room' and words and words[0].isdigit():
            room = min(int(words.pop(0)), 2000) << 20
        elif word in ('-o', '--output') and words and command == 'build':
            output = words.pop(0)
        else:
            rest.append(word)
    if command == 'test':
        import testing
        try:
            return testing.main(rest, as_json, timeout or 10, report, show_json, cases, seed, again)
        except KeyboardInterrupt:
            return 130
    if not rest or rest[0] in ('-h', '--help', 'help'):
        print(__doc__.strip())
        return 0 if rest else 2
    path, arguments = rest[0], rest[1:]
    if command == 'where':
        if linux:
            from ailc02 import linux_lines
            print('\n'.join(linux_lines(path, [int(x, 16) for x in arguments], safe)) or 'these numbers are not places of this program: was it changed since?')
            return 0
        from ailc02 import web_lines
        for name, file, line in web_lines(path, [int(x, 0) for x in arguments]):
            print(f"{file}:{line} in {name}" if file else f"in {name}, which belongs to the language")
        return 0
    firmware = memory if without_windows and not chip else 0
    linux = linux and not firmware and not chip and not (output or '').endswith('.exe')
    if safe is not None and set(safe) - {'files', 'net', 'run', 'windows'}:
        print("--allow takes some of files,net,run,windows", file=sys.stderr)
        return 2
    if command == 'build' and (output or '').endswith(('.html', '.wasm')):
        return build_for_browser(path, output, arguments, as_json, safe)
    data = cache.finished_build(path, cache.compiler_version(), cache.build_suffix(firmware, safe, 'linux' if linux else chip))
    if data is None:
        from ailc02 import CompileErrors, compile_path, error_dict
        try:
            data = compile_path(path, firmware, safe, chip, linux=linux)
        except CompileErrors as e:
            if as_json:
                show_json({'ok': False, 'errors': [error_dict(x, path) for x in e.errors]})
            else:
                report(e.errors, path)
            return 1
    if command != 'check' and not firmware and not chip and not linux:
        import icon
        picture_of_it = icon.wanted(path)
        if picture_of_it:
            try:
                data = icon.add_to(data, picture_of_it)
            except (OSError, ValueError) as e:
                print(f"{path}: its icon {picture_of_it}: {getattr(e, 'strerror', None) or e}", file=sys.stderr)
                return 1
    if command != 'check' and not firmware and not chip and not linux and b'AILVOICE' in data:        # it speaks: std/voice
        import voices
        data = voices.add_to(data, path, as_json)
    if command == 'run':
        try:
            if chip:
                return run_on_chip(data, as_json, timeout or (10 if as_json else None))
            if firmware:
                if as_json and not timeout:
                    timeout = 10
                return run_without_windows(path, data, [str(memory), picture, keys, str(timeout or '')], as_json)
            if linux and os.name == 'nt':
                return run_in_wsl(data, arguments)
            if not linux and os.name != 'nt':
                print("this computer has no Windows: ail build prog.ail --windows", file=sys.stderr)
                return 1
            return run(path, data, arguments, as_json, timeout or (10 if as_json else None), safe)
        except KeyboardInterrupt:
            return 130
    result = {'ok': True, 'exe_bytes': len(data)}
    if command == 'build':
        result['exe'] = output or os.path.splitext(path)[0] + ('.bin' if chip else '.efi' if firmware else '' if linux else '.exe')
        try:
            data = finished_file(result['exe'], data, arguments if firmware else (), room)
            with open(result['exe'], 'wb') as f:
                f.write(data)
            if linux and os.name != 'nt':
                os.chmod(result['exe'], 0o755)
        except (OSError, ValueError) as e:
            result = {'ok': False, 'error': f"Cannot write {result['exe']}: {getattr(e, 'strerror', None) or e}"}
    show_json(result) if as_json else print(' '.join(f"{k}={v}" for k, v in result.items()))
    return 0 if result['ok'] else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
