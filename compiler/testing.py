"""`ail test`: runs the tests of files or folders and reports only those that fail.

The EXE made by ailc02.compile_tests writes \\1 number \\2 before each test, \\1\\2 after the last one, and for a false
`assert` \\5 line:operator:s \\2 left \\3 right \\4. A test that crashes or never ends stops the program; it is started
again from the next test.
"""
import os
import sys

import cache
import crash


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


def run_file(path, testing, timeout, root):
    """Return (number of tests, failures as dictionaries). Raises CompileErrors."""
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
            lines.append(code_map(path, data, testing))
        return lines[0]

    while start < len(tests):
        code, output, stop = crash.run(exe, [str(start)], True, timeout, b'\1')
        at, last = output.find(b'\1%d\2' % start), start
        while True:
            head = at + len(b'\1%d\2' % last)
            after = output.find(b'\1%d\2' % (last + 1), head) if last + 1 < len(tests) else output.rfind(b'\1\2')
            printed = output[head:after if after >= head else None]
            file, line, name = tests[last]
            failure = {'file': file, 'line': line, 'test': name}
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
            elif after < head:
                failure['reason'], failure['calls'] = crash.describe(code, stop, timeout, root, functions)
                failure['reason'] = failure['reason'] or f"the program ended with exit code {code}"
            if 'reason' in failure:
                failure['output'] = printed.decode('utf-8', 'replace').replace('\r', '')
                failures.append(failure)
            if after < head or last + 1 == len(tests):
                break
            at, last = after, last + 1
        start = last + 1
    return len(tests), failures


def show(failure, root, source):
    """Print one failure: where, what stood there, and why."""
    line = source(failure['file'], failure['line'])
    where = f"{crash.short(failure['file'], root)}:{failure['line']}"
    print(f"FAILED {where}: {line}" if line.startswith('test') else f"FAILED {where} in {failure['test']}: {line}")
    calls = failure.get('calls') or []
    for text in [failure['reason'], *calls]:
        if text:
            print('  ' + text)
    printed = failure['output'].rstrip('\n').split('\n')
    if printed != ['']:
        print('  output: ' + '\n    '.join((['...'] if len(printed) > 10 else []) + printed[-10:]))


def main(paths, as_json, timeout, report, show_json):
    total, broken, failures, errors, read = 0, 0, [], [], {}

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
                count, failed = run_file(path, 'own' if whole else 'all', timeout, root)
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
        if whole and broken:
            summary += ', ' * bool(summary) + f"{broken} file{'s' * (broken > 1)} with errors"
        elif not summary and not errors:
            summary = "no tests; write lines such as: test add(2, 3) == 5"
        if summary:
            print(summary)
    return 0 if total and not failures and not errors else 1
