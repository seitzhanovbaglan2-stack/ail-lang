"""Builds the sample programs for iOS: python build.py name ...

CLANG: clang, or the cc1 of one (any that knows arm64-apple-ios). Nothing of Apple is needed: include/ holds our own
descriptions of the system, link.py puts the program together. The .ipa is not signed: an iPhone will not take it, this system does."""
import os
import plistlib
import subprocess
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from link import link

ABOUT = {"tasks": ("kz.ail.tasks", "Тапсырмалар", "Tasks"), "game": ("kz.ail.game2048", "2048", "Game"), "check": ("kz.ail.test", "iOS тексеру", "Check")}


def compile_one(src, out):
    clang = os.environ["CLANG"]
    include = os.path.join(HERE, "include")
    if os.path.basename(clang).startswith("cc1"):
        how = ["-cc1", "-triple", "arm64-apple-ios9.0.0", "-emit-obj", "-O2", "-mrelocation-model", "pic", "-pic-level", "2", "-mdisable-fp-elim", "-fblocks", "-fobjc-runtime=ios-9.0.0", "-fobjc-arc",
               "-fobjc-exceptions", "-fexceptions", "-target-cpu", "cyclone", "-target-abi", "darwinpcs", "-x", "objective-c"]
    else: how = ["-target", "arm64-apple-ios9.0.0", "-c", "-O2", "-fobjc-arc", "-nostdinc"]
    subprocess.run([clang, *how, "-std=gnu11", "-w", "-I", include, "-o", out, src], check=True)


def build(name):
    id_, title, program = ABOUT[name]
    src = os.path.join(HERE, name)
    with tempfile.TemporaryDirectory() as d:
        parts = []
        for f in sorted(os.listdir(src)):
            if not f.endswith(".m") or f == "base.m": continue
            parts.append(os.path.join(d, f + ".o"))
            compile_one(os.path.join(src, f), parts[-1])
        link(parts, os.path.join(d, program))
        info = {"CFBundleIdentifier": id_, "CFBundleExecutable": program, "CFBundleName": program, "CFBundleDisplayName": title, "CFBundleVersion": "1", "CFBundleShortVersionString": "1.0", "CFBundlePackageType": "APPL",
                "MinimumOSVersion": "9.0", "LSRequiresIPhoneOS": True, "UIDeviceFamily": [1], "UIRequiredDeviceCapabilities": ["arm64"], "CFBundleIcons": {"CFBundlePrimaryIcon": {"CFBundleIconFiles": ["AppIcon60x60"]}}}
        out = os.path.join(HERE, name + ".ipa")
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            at = "Payload/" + program + ".app/"
            z.writestr(at + "Info.plist", plistlib.dumps(info, fmt=plistlib.FMT_BINARY))
            z.write(os.path.join(d, program), at + program)
            if os.path.exists(os.path.join(src, "icon.png")): z.write(os.path.join(src, "icon.png"), at + "AppIcon60x60@3x.png")
            res = os.path.join(src, "res")
            for folder, _, files in os.walk(res):
                for f in files: z.write(os.path.join(folder, f), at + os.path.relpath(os.path.join(folder, f), res).replace(os.sep, "/"))
        print(out, os.path.getsize(out))


if __name__ == "__main__":
    for name in sys.argv[1:] or ABOUT: build(name)
