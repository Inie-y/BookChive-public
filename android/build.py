"""Build the Android app without Gradle: aapt2, javac, d8, zipalign, apksigner.

    python android/build.py [tools folder, default ~/android-dev]

The tools folder holds jdk/ and sdk/ (platforms/android-35, build-tools/35.0.0). The signing key lives there too, never
in the repository: an update installs over the old app only when it is signed with the same key, so keep that folder.
"""
import secrets
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

APP = Path(__file__).resolve().parent
TOOLS = Path(sys.argv[1]) if len(sys.argv) > 1 else Path.home() / "android-dev"
JDK = next((TOOLS / "jdk").iterdir()) / "bin"
BUILD_TOOLS = TOOLS / "sdk" / "build-tools" / "35.0.0"
ANDROID_JAR = TOOLS / "sdk" / "platforms" / "android-35" / "android.jar"
OUT = TOOLS / "out"
WORK = OUT / "work"
KEY = TOOLS / "bookchive.keystore"
KEY_PASS = TOOLS / "bookchive.keystore.pass"


def run(*command):
    subprocess.run([str(part) for part in command], check=True)


def java(jar, *args):
    run(JDK / "java.exe", "-cp", BUILD_TOOLS / "lib" / jar, *args)


def main():
    shutil.rmtree(WORK, ignore_errors=True)
    for name in ("gen", "classes", "dex"):
        (WORK / name).mkdir(parents=True)
    run(BUILD_TOOLS / "aapt2.exe", "compile", "--dir", APP / "res", "-o", WORK / "res.zip")
    unaligned = WORK / "unaligned.apk"
    run(BUILD_TOOLS / "aapt2.exe", "link", "-I", ANDROID_JAR, "--manifest", APP / "AndroidManifest.xml",
        "--java", WORK / "gen", "--min-sdk-version", "26", "--target-sdk-version", "34",
        "--version-code", int(time.time() // 60), "--version-name", time.strftime("%Y.%m.%d"),
        "-o", unaligned, WORK / "res.zip")
    sources = [*(APP / "src").rglob("*.java"), *(WORK / "gen").rglob("*.java")]
    run(JDK / "javac.exe", "-encoding", "utf-8", "-source", "11", "-target", "11", "-classpath", ANDROID_JAR,
        "-d", WORK / "classes", "-Xlint:-options", *sources)
    java("d8.jar", "com.android.tools.r8.D8", "--lib", ANDROID_JAR, "--min-api", "26", "--output", WORK / "dex",
         *(WORK / "classes").rglob("*.class"))
    with zipfile.ZipFile(unaligned, "a", zipfile.ZIP_DEFLATED) as apk:
        apk.write(WORK / "dex" / "classes.dex", "classes.dex")
    aligned = WORK / "aligned.apk"
    run(BUILD_TOOLS / "zipalign.exe", "-f", "4", unaligned, aligned)
    if not KEY.exists():
        KEY_PASS.write_text(secrets.token_urlsafe(24), encoding="ascii")
        # keytool reads the pass file itself, so it never appears on a command line
        run(JDK / "keytool.exe", "-genkeypair", "-keystore", KEY, "-storepass:file", KEY_PASS, "-keypass:file", KEY_PASS,
            "-alias", "bookchive", "-keyalg", "RSA", "-keysize", "2048", "-validity", "10000", "-dname", "CN=BookChive")
    result = OUT / "BookChive.apk"
    signer = BUILD_TOOLS / "lib" / "apksigner.jar"
    run(JDK / "java.exe", "-jar", signer, "sign", "--ks", KEY, "--ks-pass", f"file:{KEY_PASS}", "--out", result, aligned)
    run(JDK / "java.exe", "-jar", signer, "verify", result)
    print(f"built {result} ({result.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
