"""`ail test`: runs the tests of files or folders and reports only those that fail.

The EXE made by ailc02.compile_tests writes \\1 number \\2 before each test, \\1\\2 after the last one, and for a false
`assert` \\5 line:operator:s \\2 left \\3 right \\4. A test that crashes or never ends stops the program; it is started
again from the next test.
"""
import os
import re
import sys
import time

import cache
if os.name == 'nt':
    import crash
else:
    import crash_linux as crash


def find_files(folder):
    """The .ail files below `folder` that contain tests."""
    for place, folders, names in os.walk(folder):
        folders[:] = sorted(f for f in folders if f[0] != '.')
        for name in sorted(names):
            if name.endswith('.ail'):
                path = os.path.join(place, name)
                try:
                    with open(path, 'rb') as f:
                        if b'\ntest' in b'\n' + f.read():
                            yield path
                except OSError:
                    pass


def sides(left, op, right, is_text):
    """'5 == 6 is false'; long texts are cut to where they differ."""
    pair = [left.decode('utf-8', 'replace'), right.decode('utf-8', 'replace')]
    if is_text:
        start = max(0, len(os.path.commonprefix(pair)) - 20) if max(map(len, pair)) > 80 else 0
        for i, text in enumerate(pair):
            cut = text[start:start + 80]
            for a, b in ('\\', '\\\\'), ('"', '\\"'), ('\n', '\\n'), ('\r', '\\r'), ('\t', '\\t'):
                cut = cut.replace(a, b)
            pair[i] = '...' * (start > 0) + f'"{cut}"' + '...' * (len(text) > start + 80)
    return f'{pair[0]} {op} {pair[1]} is false'


CHOICES = re.compile(rb'\x06(\d+)\x02|\x07([^\x02]*)\x02')         # what a test with many values says about them


def simplest(exe, number, case, seed, timeout):
    """A case that failed: (its values as text, what its run gave: exit code, output, stop). Fewer and smaller choices are tried as long as it still fails."""
    def attempt(choices=None):
        """What these choices lead to if the test still fails: (the choices that it took, its values, the run)."""
        words = [str(number), str(number + 1), '1', str(seed), str(case)]
        if choices is not None:
            words.append(','.join(map(str, choices)) or '-')
            if len(words[-1]) > 30000:
                return None
        code, output, stop = crash.run(exe, words, True, min(timeout, 2), b'\1')
        if output.endswith(b'\1\2') and b'\5' not in output:
            return None
        taken, shown, at = [], [], output.find(b'\x06') + 1
        for choice, value in CHOICES.findall(output[output.find(b'\2', at):]):
            taken.append(int(choice)) if choice else shown.append(value.decode('utf-8', 'replace'))
        return taken, shown, (code, output, stop)

    best, end = attempt(), time.monotonic() + 5
    if not best:
        return [], None

    def better(choices):
        nonlocal best
        if time.monotonic() > end:
            return False
        found = attempt(choices)
        if found and (len(found[0]), found[0]) < (len(best[0]), best[0]):
            best = found
            return True
        return False

    while time.monotonic() < end:
        before = best
        size = max(len(best[0]) // 2, 1)
        while size:                                     # leave parts out
            at = 0
            while at < len(best[0]) and time.monotonic() < end:
                if not better(best[0][:at] + best[0][at + size:]):
                    at += size
            size = size // 2 if size != 3 else 2
        at = 0
        while at < len(best[0]) and time.monotonic() < end:     # make each smaller
            low = 0 if best[0][at] else None
            if low is not None and not better(best[0][:at] + [0] + best[0][at + 1:]):
                while at < len(best[0]) and best[0][at] - low > 1:
                    middle = (low + best[0][at]) // 2
                    if not better(best[0][:at] + [middle] + best[0][at + 1:]):
                        low = middle
                    if time.monotonic() > end:
                        break
            at += 1
        if best == before:
            break
    return best[1:]


def run_file(path, testing, timeout, root, cases=100, seed=0, again=False):
    """Return (number of tests, failures as dictionaries, how many passed before and were not run). Raises CompileErrors."""
    data = cache.finished_build(path, cache.compiler_version(), '.' + testing)
    if data is None:
        from ailc02 import compile_tests
        data = compile_tests(path, testing)
    data, tests = data
    failures, lines, start = [], [], 0
    exe = data and cache.executable(data)
    if data and not exe:
        raise OSError("cannot write to the cache folder " + cache.FOLDER)

    def functions():
        if not lines:
            from ailc02 import code_map
            lines.append(code_map(path, data, testing, linux=os.name != 'nt'))
        return lines[0]

    def judge(test, printed, complete, code, stop):
        """What to tell about a test that wrote this, or None if it passed."""
        file, line, name, _ = test
        failure = {'file': file, 'line': line, 'test': name.strip()}
        mark = printed.rfind(b'\5')
        if mark >= 0 and printed[-1:] == b'\4':
            about, _, values = printed[mark + 1:-1].partition(b'\2')
            about = about.decode().split(':')
            failure['line'] += int(about[0])
            failure['reason'] = ''
            if len(about) > 1:
                left, _, right = values.partition(b'\3')
                failure['reason'] = sides(left, about[1], right, about[2])
            printed = printed[:mark]
        elif complete:
            return None
        else:
            failure['reason'], failure['calls'] = crash.describe(code, stop, timeout, root, functions)
            failure['reason'] = failure['reason'] or f"the program ended with exit code {code}"
        failure['output'] = printed.decode('utf-8', 'replace').replace('\r', '')
        return failure

    proofs = [t[3] and f'{t[3]} {cases if t[2][-1:] == " " else 1} {seed}' for t in tests]
    passed = set(() if again else cache.load(path, '.passed', cache.compiler_version()) or ())
    skip = [bool(p) and p in passed for p in proofs]
    while start < len(tests):
        if skip[start]:
            start += 1
            continue
        stop_at = next((i for i in range(start, len(tests)) if skip[i]), len(tests))
        code, output, stop = crash.run(exe, [str(start), str(stop_at), str(cases), str(seed)], True, timeout, b'\1')
        at, last = output.find(b'\1%d\2' % start), start
        while True:
            head = at + len(b'\1%d\2' % last)
            after = output.find(b'\1%d\2' % (last + 1), head) if last + 1 < stop_at else output.rfind(b'\1\2')
            printed = output[head:after if after >= head else None]
            case = None
            if tests[last][2][-1:] == ' ':
                begin = printed.rfind(b'\x06')
                number, _, printed = printed[begin + 1:].partition(b'\2') if begin >= 0 else (b'', b'', printed)
                case = int(number) if number.isdigit() else None
            failure = judge(tests[last], printed, after >= head, code, stop)
            if failure:
                values, same = simplest(exe, last, case, seed, timeout) if case is not None else ([], None)
                if same:
                    code_, output_, stop_ = same
                    simple = CHOICES.sub(b'', output_[len(b'\1%d\2' % last):].removesuffix(b'\1\2'))
                    failure = judge(tests[last], simple, output_.endswith(b'\1\2'), code_, stop_) or failure
                    failure['with'], failure['case'] = values, case + 1
                failures.append(failure)
                passed.discard(proofs[last])
            elif proofs[last]:
                passed.add(proofs[last])
            if after < head or last + 1 == stop_at:
                break
            at, last = after, last + 1
        start = last + 1
    if tests:
        cache.save(path, '.passed', cache.compiler_version(), sorted(passed & set(proofs)))
    return len(tests), failures, sum(skip)


def show(failure, root, source):
    """Print one failure: where, what stood there, and why."""
    line = source(failure['file'], failure['line'])
    where = f"{crash.short(failure['file'], root)}:{failure['line']}"
    print(f"FAILED {where}: {line}" if line.startswith('test') else f"FAILED {where} in {failure['test']}: {line}")
    calls = failure.get('calls') or []
    if failure.get('with'):
        print('  with ' + ', '.join(failure['with']) + f"    (the simplest found; first in case {failure['case']})")
    for text in [failure['reason'], *calls]:
        if text:
            print('  ' + text)
    printed = failure['output'].rstrip('\n').split('\n')
    if printed != ['']:
        print('  output: ' + '\n    '.join((['...'] if len(printed) > 10 else []) + printed[-10:]))


def main(paths, as_json, timeout, report, show_json, cases=100, seed=0, again=False):
    unchanged, total, broken, failures, errors, read = 0, 0, 0, [], [], {}

    def source(file, line):
        if file not in read:
            with open(file, encoding='utf-8-sig', errors='replace') as f:
                read[file] = f.read().split('\n')
        return read[file][line - 1].strip() if line <= len(read[file]) else ''

    for given in paths or ['.']:
        whole = os.path.isdir(given)
        root = os.path.join(given, 'x') if whole else given
        for path in find_files(given) if whole else [given]:
            try:
                count, failed, skipped = run_file(path, 'own' if whole else 'all', timeout, root, cases, seed, again)
            except OSError as e:
                print(e, file=sys.stderr)
                return 1
            except Exception as e:
                if e.__class__.__name__ != 'CompileErrors':
                    raise
                errors += [(x, path) for x in e.errors]
                broken += 1
                if not as_json:
                    report(e.errors, root if whole else path, path)
                continue
            total += count
            unchanged += skipped
            failures += failed
            if not as_json:
                for failure in failed:
                    show(failure, root, source)
    if as_json:
        result = {'ok': bool(total) and not failures and not errors, 'passed': total - len(failures), 'failed': failures}
        if errors:
            from ailc02 import error_dict
            result['errors'] = [error_dict(x, path) for x, path in errors]
        show_json(result)
    else:
        summary = f"{len(failures)} of {total} tests failed" if failures else f"{total} test{'s' * (total > 1)} passed" if total else ''
        if total and unchanged:
            summary += f" ({unchanged} unchanged since they passed: not run again)"
        if whole and broken:
            summary += ', ' * bool(summary) + f"{broken} file{'s' * (broken > 1)} with errors"
        elif not summary and not errors:
            summary = "no tests; write lines such as: test add(2, 3) == 5"
        if summary:
            print(summary)
    return 0 if total and not failures and not errors else 1
