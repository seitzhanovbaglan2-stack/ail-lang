"""Linker: compiled functions -> smallest standard PE64 file. One section holds code, constants,
unwind data and imports; a second holds global variables if there are any."""
import struct

SECTION_RVA, FILE_ALIGN, IMAGE_BASE = 0x1000, 0x200, 0x140000000


def startup(main, utf8, begin=None):
    """The entry point: exit with main's result. Returning instead of calling ExitProcess can hang,
    because Windows may keep a DLL loader thread alive. Text beyond ASCII needs the UTF-8 code page."""
    code, calls = bytearray(b'\x48\x83\xEC\x28'), []                              # SUB RSP, 40

    def call(opcode, kind, target):
        code.extend(opcode)
        calls.append((len(code), kind, target, 0))
        code.extend(bytes(4))

    if utf8:
        call(b'\xB9\xE9\xFD\0\0\xFF\x15', 'import', ('kernel32.dll', 'SetConsoleOutputCP'))  # MOV ECX, 65001; CALL
    if begin:
        call(b'\xE8', 'fn', begin)
    call(b'\xE8', 'fn', main)
    call(b'\x89\xC1\xFF\x15', 'import', ('kernel32.dll', 'ExitProcess'))           # MOV ECX, EAX; CALL
    return None, bytes(code) + b'\xCC', b'\x01\x04\x01\x00\x04\x42\x00\x00', calls


def firmware_startup(main, begin=None):
    """The entry point without Windows: a bigger stack, main, then __os_ExitProcess."""
    code = b'\x48\x83\xEC\x28\x49\x89\xE0\xE8\0\0\0\0'                       # SUB RSP, 40; MOV R8, RSP; CALL __os_start
    code += b'\x48\x89\xC4\x48\x83\xEC\x20'                                   # MOV RSP, RAX; SUB RSP, 32
    calls = [(8, 'fn', 'lib:__os_start', 0)]
    for name in (begin, main) if begin else (main,):
        calls.append((len(code) + 1, 'fn', name, 0))
        code += b'\xE8\0\0\0\0'
    calls.append((len(code) + 3, 'fn', 'lib:__os_ExitProcess', 0))
    code += b'\x89\xC1\xE8\0\0\0\0\xCC'                                     # MOV ECX, EAX; CALL
    return None, code, b'', calls


def direct_calls(entry, targets):
    """Turn calls through the import table into direct ones, for each target that `targets` gives a function for."""
    code, fixups = None, []
    for at, kind, target, tail in entry[7]:
        name = targets(target) if kind == 'import' else None
        if name:
            code = code or bytearray(entry[5])
            code[at - 2:at] = b'\x40\xE8'                                       # CALL [RIP+x] -> REX CALL x
            kind, target = 'fn', name
        fixups.append((at, kind, target, tail))
    return (*entry[:5], bytes(code), entry[6], fixups) if code else entry


def align(n, a):
    return (n + a - 1) // a * a


# DLLs that Windows takes only from its own folder, and others that belong to it. Programs using the second kind say that
# they want those of Windows, so that nobody can slip in another one by putting it beside the EXE.
FIXED = {'kernel32.dll', 'user32.dll', 'gdi32.dll', 'msvcrt.dll', 'advapi32.dll', 'shell32.dll', 'ole32.dll', 'oleaut32.dll', 'comdlg32.dll',
         'ws2_32.dll', 'shlwapi.dll', 'ntdll.dll', 'rpcrt4.dll', 'sechost.dll', 'combase.dll'}
OF_WINDOWS = {'gdiplus.dll', 'opengl32.dll', 'glu32.dll', 'winhttp.dll', 'wininet.dll', 'httpapi.dll', 'bcrypt.dll', 'ncrypt.dll', 'crypt32.dll',
              'winsqlite3.dll', 'dwmapi.dll', 'uxtheme.dll', 'winmm.dll', 'version.dll', 'iphlpapi.dll', 'comctl32.dll', 'imm32.dll', 'psapi.dll',
              'setupapi.dll', 'd3d11.dll', 'd3d12.dll', 'dxgi.dll', 'xinput1_4.dll', 'dbghelp.dll', 'userenv.dll', 'secur32.dll', 'ucrtbase.dll'}


def reached(entries, order, substitute):
    """All functions that these lead to, in the order they are reached; `substitute` gives functions for some imports."""
    order = list(order)
    seen = set(order)
    for name in order:  # grows while iterating
        entries[name] = direct_calls(entries[name], substitute)
        for _, kind, target, _ in entries[name][7]:
            if kind == 'fn' and target not in seen:
                seen.add(target)
                order.append(target)
    return order


def lay_code(parts, places, base):
    """Code of `parts`, (name, code, unwind data, fixups), one after another, then their constants.
    Returns (bytes, [(begin, end, unwind data)], {name: begin}, fixups, where the constants begin, {constant: place among them})."""
    image, functions, starts, fixups, strings, positions = bytearray(), [], {}, [], bytearray(), {}
    for name, code, unwind, own in parts:
        begin = starts[name] = len(image)
        image += code
        if places is not None:
            places[name] = base + begin
        if unwind:  # functions that never move RSP need no exception data
            functions.append((begin, len(image), unwind))
        for at, kind, target, tail in own:
            if kind == 'data' and target not in positions:
                found = strings.find(target) if len(strings) < 65536 else -1  # share text inside longer text
                positions[target] = len(strings) if found < 0 else found
                if found < 0:
                    strings += target
            fixups.append((begin + at, kind, target, tail))
    strings_at = len(image)
    return image + strings, functions, starts, fixups, strings_at, positions


def lay_globals(fixups, storage, rank, at):
    """Places for the global variables from `at` on: (initial bytes, size with the zeroed rest, {name: place})."""
    data, data_size, variables = bytearray(), 0, {}
    used = dict.fromkeys(target for _, kind, target, _ in fixups if kind == 'global')
    for name in sorted(used, key=rank or (lambda n: not any(storage[n][1] + storage[n][2]))):
        size, header, initial = storage[name]
        data_size = align(data_size, 8)
        if any(header + initial):
            data = data.ljust(data_size, b'\0') + header + initial
        variables[name] = at + data_size + len(header)
        data_size += len(header) + size
    return data, data_size, variables


def link(entries, storage, main, places=None, rank=None, firmware=False, begin=None):
    """Return the bytes of an EXE.

    entries: {id: (_, _, _, _, non-ASCII text?, code, unwind data, fixups)}
    storage: {id: (size, header, initial data)} for global variables
    places:  filled with {id: address of its code}, if given
    rank:    order of global variables, if not the usual one
    firmware: make a program that UEFI starts instead of Windows
    begin:   a function to call before main
    """
    # Collect what main reaches, in the order it is reached.
    def substitute(target):
        dll, symbol = target
        if dll == 'code':                               # machine code given in the source
            entries.setdefault('code:' + symbol, ('', (), '', (), False, bytes.fromhex(symbol), b'', ()))
            return 'code:' + symbol
        return f'lib:__os_{symbol}' if firmware and f'lib:__os_{symbol}' in entries else None

    order = [main, 'lib:__os_start', 'lib:__os_ExitProcess'] if firmware else [main]
    order += [begin] if begin else []
    order = reached(entries, order, substitute)
    parts = [firmware_startup(main, begin) if firmware else startup(main, any(entries[name][4] for name in order), begin)]
    parts += [(name, *entries[name][5:8]) for name in order]

    image, functions, starts, fixups, strings_at, positions = lay_code(parts, places, SECTION_RVA)

    def pad(n):
        image.extend(bytes(align(len(image), n) - len(image)))

    # Exception table.
    pad(4)
    infos = {}
    for _, _, info in functions:
        if info not in infos:
            infos[info] = SECTION_RVA + len(image)
            image += info
    pdata_at = len(image)
    for begin, end, info in functions:
        image += struct.pack('<III', SECTION_RVA + begin, SECTION_RVA + end, infos[info])
    pdata_size = len(image) - pdata_at

    # Imports: address tables, directory, then names.
    dlls = {}
    for _, kind, target, _ in fixups:
        if kind == 'import':
            dlls.setdefault(target[0], {})[target[1]] = None
    import_at = import_size = iat_at = iat_size = 0
    if dlls:
        pad(8)
        iat_at = len(image)
        for names in dlls.values():
            for name in names:
                names[name] = len(image)
                image += bytes(8)
            image += bytes(8)
        iat_size = len(image) - iat_at
        import_at = len(image)
        import_size = 20 * (len(dlls) + 1)
        image += bytes(import_size)
        for i, (dll, names) in enumerate(dlls.items()):
            for name, slot in names.items():
                pad(2)
                struct.pack_into('<Q', image, slot, SECTION_RVA + len(image))
                image += b'\0\0' + name.encode('utf-8') + b'\0'
            struct.pack_into('<IIIII', image, import_at + 20 * i, 0, 0, 0, SECTION_RVA + len(image),
                             SECTION_RVA + min(names.values()))
            image += dll.encode('utf-8') + b'\0'

    names = {dll.lower() for dll in dlls}
    settings_at = None
    if names - FIXED and names <= FIXED | OF_WINDOWS:
        pad(8)
        settings_at = len(image)
        image += struct.pack('<I74xH192x', 272, 0x800)      # IMAGE_LOAD_CONFIG_DIRECTORY64: DependentLoadFlags = only System32

    # Global variables. Those with initial values come first; the zeroed rest takes no room in the file.
    data_rva = SECTION_RVA + align(len(image), 0x1000)
    data, data_size, variables = lay_globals(fixups, storage, rank, data_rva - SECTION_RVA)

    for at, kind, target, tail in fixups:
        if kind == 'data':
            place = strings_at + positions[target]
        elif kind == 'fn':
            place = starts[target]
        elif kind == 'import':
            place = dlls[target[0]][target[1]]
        else:
            place = variables[target]
        struct.pack_into('<i', image, at, place - at - 4 - tail)

    gui = 'CreateWindowExW' in dlls.get('user32.dll', ())  # such programs open no console
    raw, data_raw = align(len(image), FILE_ALIGN), align(len(data), FILE_ALIGN)
    directories = [(0, 0)] * 16
    if dlls:
        directories[1] = (SECTION_RVA + import_at, import_size)
        directories[12] = (SECTION_RVA + iat_at, iat_size)
    if settings_at is not None:
        directories[10] = (SECTION_RVA + settings_at, 272)
    if pdata_size:
        directories[3] = (SECTION_RVA + pdata_at, pdata_size)
    out = bytearray(b'MZ' + bytes(58) + struct.pack('<I', 64))
    out += b'PE\0\0' + struct.pack('<HHIIIHH', 0x8664, 2 if data_size else 1, 0, 0, 0, 240, 0x0022)
    out += struct.pack('<HBBIIIII', 0x20B, 1, 0, raw, data_raw, 0, SECTION_RVA, SECTION_RVA)
    out += struct.pack('<QIIHHHHHHIIIIHH', IMAGE_BASE, 0x1000, FILE_ALIGN, 6, 0, 0, 0, 6, 0, 0,
                       data_rva + align(data_size, 0x1000), FILE_ALIGN, 0, 10 if firmware else 2 if gui else 3, 0x100 if firmware else 0x8160)  # ASLR, DEP
    out += struct.pack('<QQQQII', 0x800000, 0x1000, 0x100000, 0x1000, 0, 16)           # 8 MB stack reserve
    for d in directories:
        out += struct.pack('<II', *d)
    out += struct.pack('<8sIIIIIIHHI', b'.text', len(image), SECTION_RVA, raw, FILE_ALIGN, 0, 0, 0, 0, 0x60000020)
    if data_size:
        out += struct.pack('<8sIIIIIIHHI', b'.data', data_size, data_rva, data_raw, FILE_ALIGN + raw if data_raw else 0,
                           0, 0, 0, 0, 0xC0000040)
    return bytes(out.ljust(FILE_ALIGN, b'\0') + image.ljust(raw, b'\0') + data.ljust(data_raw, b'\0'))
