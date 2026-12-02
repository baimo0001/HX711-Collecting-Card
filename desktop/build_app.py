# SPDX-License-Identifier: MIT
"""Build and smoke-test a release ZIP with the local Python and Tk runtime."""

from importlib.metadata import distribution
import json
import os
from pathlib import Path
import platform
import shutil
from subprocess import run
import sys
import sysconfig
from tempfile import TemporaryDirectory

from hx711_host import __version__


DESKTOP = Path(__file__).resolve().parent
NAME = "HX711-Host"


def copy_licenses(destination: Path):
    destination.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(DESKTOP.parent / "LICENSES" / "MIT.txt", destination / "HX711-Host.txt")
    for source in (DESKTOP / "third-party").glob("*.txt"):
        shutil.copyfile(source, destination / source.name)

    candidates = (Path(sys.base_prefix) / "LICENSE.txt", Path(sysconfig.get_path("stdlib")) / "LICENSE.txt")
    python_license = next((path for path in candidates if path.is_file()), None)
    if python_license is None:
        raise RuntimeError("Use a Python distribution that includes the Python license")
    shutil.copyfile(python_license, destination / "Python.txt")
    pyinstaller = distribution("pyinstaller")
    for entry in pyinstaller.files:
        if "licenses" in entry.parts and Path(pyinstaller.locate_file(entry)).is_file():
            shutil.copyfile(pyinstaller.locate_file(entry), destination / f"PyInstaller-{entry.name}")


def main():
    dist = DESKTOP / "dist"
    build = DESKTOP / "build"
    mac = sys.platform == "darwin"
    if not mac and (sys.platform != "win32" or platform.machine().lower() not in {"amd64", "x86_64"}):
        raise RuntimeError("Build on macOS with universal2 Python or on Windows with x64 Python")

    args = [
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--windowed", "--onedir", "--noupx",
        "--name", NAME, "--paths", str(DESKTOP),
        "--distpath", str(dist), "--workpath", str(build / "pyinstaller"), "--specpath", str(build),
    ]
    if mac:
        args.extend(("--target-architecture", "universal2", "--osx-bundle-identifier", "com.baimo0001.hx711host"))
    run([*args, str(DESKTOP / "hx711_host" / "__main__.py")], check=True, cwd=DESKTOP)

    if mac:
        bundle = dist / f"{NAME}.app"
        executable = bundle / "Contents" / "MacOS" / NAME
        run(["codesign", "--verify", "--deep", "--strict", str(bundle)], check=True)
        label = "macOS-universal"
    else:
        executable = dist / NAME / f"{NAME}.exe"
        label = "Windows-x64"

    result = build / "bundled-gui-smoke.json"
    result.unlink(missing_ok=True)
    runtime_overrides = {"DYLD_FRAMEWORK_PATH", "DYLD_LIBRARY_PATH", "PYTHONHOME", "PYTHONPATH",
                         "TCL_LIBRARY", "TK_LIBRARY"}
    environment = {key: value for key, value in os.environ.items() if key not in runtime_overrides}
    process = run([str(executable), "--smoke-test", str(result)], timeout=50, env=environment)
    print(result.read_text(encoding="utf-8") if result.exists() else "No GUI test result was written.")
    process.check_returncode()
    if not json.loads(result.read_text(encoding="utf-8"))["ok"]:
        raise RuntimeError("The bundled GUI smoke test did not pass")
    filename = dist / f"{NAME}-{__version__}-{label}"
    if mac:
        with TemporaryDirectory() as package:
            package_dir = Path(package)
            run(["ditto", "--norsrc", str(bundle), str(package_dir / bundle.name)], check=True)
            copy_licenses(package_dir / "Licenses")
            run(["ditto", "-c", "-k", "--norsrc", str(package_dir), str(filename) + ".zip"], check=True)
    else:
        copy_licenses(dist / NAME / "Licenses")
        shutil.make_archive(str(filename), "zip", dist, NAME)
    print(str(filename) + ".zip")


if __name__ == "__main__":
    main()
