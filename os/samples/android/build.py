"""Builds the sample programs for Android: python build.py name ... (needs the tools of the Android SDK and a JDK)

ANDROID_TOOLS: the folder with aapt2, d8, zipalign and apksigner; ANDROID_JAR: android.jar; JAVA_HOME: a JDK."""
import glob
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))


def sums():
    """What the Java of this computer says to check/src/.../Sums.java: the program compares its own answers with it."""
    java, src = os.path.join(os.environ["JAVA_HOME"], "bin"), os.path.join(HERE, "check", "src", "kz", "ail", "check", "Sums.java")
    with tempfile.TemporaryDirectory() as d:
        subprocess.run([os.path.join(java, "javac"), "-encoding", "UTF-8", "-nowarn", "-Xlint:none", "-d", d, src], check=True)
        subprocess.run([os.path.join(java, "java"), "-Duser.language=en", "-Duser.country=US", "-Dline.separator=\n", "-Dfile.encoding=UTF-8", "-cp", d, "kz.ail.check.Sums", os.path.join(HERE, "check", "assets", "sums.txt")], check=True)


def build(name):
    if name == "check": sums()
    tools, jar, java = os.environ["ANDROID_TOOLS"], os.environ["ANDROID_JAR"], os.path.join(os.environ["JAVA_HOME"], "bin")
    src, end = os.path.join(HERE, name), ".exe" if os.name == "nt" else ""
    run = lambda *a: subprocess.run(a, check=True)
    with tempfile.TemporaryDirectory() as d:
        at = lambda *x: os.path.join(d, *x)
        for x in ("gen", "classes"): os.makedirs(at(x))
        res = os.path.join(src, "res")
        parts = []
        if os.path.isdir(res):
            run(os.path.join(tools, "aapt2" + end), "compile", "--dir", res, "-o", at("res.zip"))
            parts = [at("res.zip")]
        run(os.path.join(tools, "aapt2" + end), "link", "-o", at("a.apk"), "-I", jar, "--manifest", os.path.join(src, "AndroidManifest.xml"), "--java", at("gen"), "--min-sdk-version", "21", "--target-sdk-version", "29", *(["-A", os.path.join(src, "assets")] if os.path.isdir(os.path.join(src, "assets")) else []), *parts)
        files = glob.glob(os.path.join(src, "src", "**", "*.java"), recursive=True) + glob.glob(at("gen", "**", "*.java"), recursive=True)
        run(os.path.join(java, "javac" + end), "-nowarn", "-encoding", "UTF-8", "-source", "8", "-target", "8", "-bootclasspath", jar + os.pathsep + os.path.join(tools, "core-lambda-stubs.jar"), "-classpath", jar, "-d", at("classes"), *files)
        run(os.path.join(java, "jar" + end), "cf", at("c.jar"), "-C", at("classes"), ".")
        run(os.path.join(java, "java" + end), "-cp", os.path.join(tools, "lib", "d8.jar"), "com.android.tools.r8.D8", "--release", "--min-api", "21", "--lib", jar, "--output", d, at("c.jar"))
        import zipfile
        with zipfile.ZipFile(at("a.apk"), "a", zipfile.ZIP_DEFLATED) as z: z.write(at("classes.dex"), "classes.dex")
        out = os.path.join(HERE, name + ".apk")
        run(os.path.join(tools, "zipalign" + end), "-f", "4", at("a.apk"), at("b.apk"))
        shutil.copy(at("b.apk"), out)
        print(out, os.path.getsize(out))


if __name__ == "__main__":
    for name in sys.argv[1:] or [x for x in os.listdir(HERE) if os.path.isdir(os.path.join(HERE, x))]: build(name)
