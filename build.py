#!/usr/bin/env python3
"""Build Ordino: an installer and a portable zip on Windows, an AppImage and a .deb package on Linux.

One-time setup, from this folder:

    python -m venv .venv
    Windows:  .venv\\Scripts\\python -m pip install -r requirements.txt
    Linux:    .venv/bin/python -m pip install -r requirements.txt

Then, for every build, run this script with that Python:

    Windows:  .venv\\Scripts\\python build.py
    Linux:    .venv/bin/python build.py

On 64-bit Windows it makes, in dist\\:
    Ordino\\Ordino.exe              the app, as a folder
    Ordino-Windows-portable.zip     that folder, zipped, to run without installing
    Ordino-Setup.exe                the installer, if Inno Setup 6 is installed ($ISCC can name its ISCC.exe)

On Linux it makes, in dist/:
    Ordino/Ordino                   the app, as a folder
    Ordino-x86_64.AppImage          if appimagetool is on PATH or named by $APPIMAGETOOL
    Ordino-amd64.deb                if dpkg-deb is installed (Debian, Ubuntu, Mint, ...)

The version comes from APP_VERSION in ordino/__init__.py.
"""

from __future__ import annotations

import importlib.metadata
import os
import platform
import shutil
import struct
import subprocess
import sys
import sysconfig
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BUILD = ROOT / "build"
DIST = ROOT / "dist"
APP_NAME = "Ordino"
EXE_NAME = "Ordino"
PACKAGE_NAME = "ordino"  # on Linux: the .deb package, its command and the .desktop file
HOMEPAGE = "https://github.com/kitsorfan/Ordino"
AUTHOR = "Kitsos Orfanopoulos"
MAINTAINER = f"{AUTHOR} <16962623+kitsorfan@users.noreply.github.com>"
SUMMARY = "Sort photos into events, in a tidy archive"
IS_WINDOWS = sys.platform == "win32"

# Machine type -> (AppImage architecture, Debian architecture)
LINUX_ARCHES = {
    "x86_64": ("x86_64", "amd64"),
    "amd64": ("x86_64", "amd64"),
    "aarch64": ("aarch64", "arm64"),
    "arm64": ("aarch64", "arm64"),
}
# The system libraries Qt needs to open windows on Linux (X11, and XWayland on Wayland desktops).
# Desktop installs nearly always have them; the .deb makes sure.
DEB_DEPENDS = [
    "libgl1",
    "libegl1",
    "libfontconfig1",
    "libdbus-1-3",
    "libxkbcommon-x11-0",
    "libxcb-cursor0",
    "libxcb-icccm4",
    "libxcb-image0",
    "libxcb-keysyms1",
    "libxcb-randr0",
    "libxcb-render-util0",
    "libxcb-shape0",
    "libxcb-xkb1",
    # and to play the videos' previews
    "libpulse0",
    "libva2",
    "libva-drm2",
    "libxrandr2",
]
# Python packages whose license files go out with the app.
LICENSED_PACKAGES = ("PySide6-Essentials", "shiboken6", "pyinstaller", "cryptography", "cffi", "pillow", "pi-heif")


# ---------------------------------------------------------------- tools and assets


def find_inno_setup() -> Path | None:
    found = os.environ.get("ISCC") or shutil.which("iscc")
    if found:
        return Path(found)
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"), os.environ.get("LOCALAPPDATA")):
        if base:
            for candidate in (Path(base) / "Inno Setup 6" / "ISCC.exe", Path(base) / "Programs" / "Inno Setup 6" / "ISCC.exe"):
                if candidate.is_file():
                    return candidate
    return None


def icon_pngs(sizes: tuple[int, ...]) -> dict[int, bytes]:
    """The app's own drawn icon as PNG data, one image per size."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from PySide6.QtGui import QGuiApplication

    from ordino.ui.theme import render_icon

    app = QGuiApplication.instance() or QGuiApplication([])  # needed for painting
    assert app is not None
    images = {}
    for size in sizes:
        data = QByteArray()
        buffer = QBuffer(data)
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        render_icon(size).save(buffer, "PNG")
        buffer.close()
        images[size] = bytes(data)
    return images


def write_ico(dest: Path) -> None:
    """Save the icon as a multi-size Windows .ico (PNG-compressed entries)."""
    images = icon_pngs((16, 20, 24, 32, 40, 48, 64, 128, 256))
    offset = 6 + 16 * len(images)
    directory, blobs = b"", b""
    for size, png in images.items():
        # width/height 0 means 256; 1 colour plane, 32 bits per pixel
        directory += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(png), offset + len(blobs))
        blobs += png
    dest.write_bytes(struct.pack("<HHH", 0, 1, len(images)) + directory + blobs)


def write_version_info(dest: Path, version: str) -> None:
    """The details Windows shows in the exe's Properties and in Task Manager."""
    numbers = tuple(int(part) for part in (version.split(".") + ["0"] * 4)[:4])
    dest.write_text(
        f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={numbers}, prodvers={numbers}, mask=0x3f, flags=0x0,
                    OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', '{AUTHOR}'),
      StringStruct('FileDescription', '{APP_NAME}'),
      StringStruct('FileVersion', '{version}'),
      StringStruct('InternalName', '{EXE_NAME}'),
      StringStruct('LegalCopyright', 'MIT License, {AUTHOR}'),
      StringStruct('OriginalFilename', '{EXE_NAME}.exe'),
      StringStruct('ProductName', '{APP_NAME}'),
      StringStruct('ProductVersion', '{version}')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
""",
        encoding="utf-8",
    )


def collect_licenses(dest: Path) -> None:
    """Gather every license the packaged app must carry into one folder."""
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    shutil.copy2(ROOT / "LICENSE", dest / "LICENSE.txt")
    shutil.copy2(ROOT / "THIRD-PARTY-NOTICES.md", dest)
    for text in sorted((ROOT / "packaging" / "licenses").glob("*.txt")):
        shutil.copy2(text, dest)

    for candidate in (Path(sysconfig.get_path("stdlib")) / "LICENSE.txt", Path(sys.base_prefix) / "LICENSE.txt"):
        if candidate.is_file():
            shutil.copy2(candidate, dest / "Python-LICENSE.txt")
            break

    for package in LICENSED_PACKAGES:
        for file in importlib.metadata.distribution(package).files or []:
            in_metadata = any(part.endswith(".dist-info") for part in file.parts)
            looks_like_license = file.name.upper().startswith(("LICENSE", "COPYING")) or file.parent.name == "licenses"
            if in_metadata and looks_like_license and "Commercial" not in file.name:  # Qt is used under the LGPL
                shutil.copy2(Path(file.locate()), dest / f"{package}-{file.name}")


# ---------------------------------------------------------------- PyInstaller

SPEC = """# Generated by build.py; edit that instead.
a = Analysis(
    [{script!r}],
    pathex=[{root!r}],
    hiddenimports=["pi_heif", "_cffi_backend"],
    excludes=["tkinter"],
)
# A widgets-only app needs neither Qt's software OpenGL renderer (21 MB, Windows) nor Qt's
# translations: Qt has no Greek, and the app has its own.
a.binaries = [b for b in a.binaries if not b[0].lower().endswith("opengl32sw.dll")]
a.datas = [d for d in a.datas if "translations" not in d[0].replace("\\\\", "/").split("/")]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name={name!r}, console=False, {windows_options}upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name={name!r}, upx=False)
"""


def run_pyinstaller(version: str) -> None:
    windows_options = ""
    if IS_WINDOWS:
        icon = BUILD / "icon.ico"
        write_ico(icon)
        version_file = BUILD / "version_info.txt"
        write_version_info(version_file, version)
        windows_options = f"icon=[{str(icon)!r}], version={str(version_file)!r}, "

    spec = BUILD / f"{EXE_NAME}.spec"
    spec.write_text(
        SPEC.format(
            script=str(ROOT / "ordino" / "__main__.py"),
            root=str(ROOT),
            name=EXE_NAME,
            windows_options=windows_options,
        ),
        encoding="utf-8",
    )
    import PyInstaller.__main__

    PyInstaller.__main__.run(
        [str(spec), "--noconfirm", "--clean", "--distpath", str(DIST), "--workpath", str(BUILD / "pyinstaller")]
    )


# ---------------------------------------------------------------- Windows packages


def package_windows(app_dir: Path, version: str) -> list[Path]:
    built = [Path(shutil.make_archive(str(DIST / f"{EXE_NAME}-Windows-portable"), "zip", root_dir=DIST, base_dir=app_dir.name))]
    iscc = find_inno_setup()
    if iscc is None:
        print(
            "Inno Setup 6 is not installed, so no installer was made. To get one, install it\n"
            "(winget install JRSoftware.InnoSetup) and run this script again."
        )
        return built
    subprocess.run([str(iscc), "/Q", f"/DAppVersion={version}", str(ROOT / "installer.iss")], check=True)
    return built + [DIST / f"{EXE_NAME}-Setup.exe"]


# ---------------------------------------------------------------- Linux packages


def desktop_entry(command: str) -> str:
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        f"Name={APP_NAME}\n"
        "GenericName=Photo Sorter\n"
        "GenericName[el]=Τακτοποίηση φωτογραφιών\n"
        f"Comment={SUMMARY}\n"
        "Comment[el]=Τακτοποιεί φωτογραφίες σε εκδηλώσεις, σε ένα νοικοκυρεμένο αρχείο\n"
        f"Exec={command} %F\n"
        f"Icon={PACKAGE_NAME}\n"
        "Terminal=false\n"
        "Categories=Graphics;Photography;\n"
        "MimeType=inode/directory;\n"
        "Keywords=photo;sort;organize;event;archive;rename;\n"
        "Keywords[el]=φωτογραφία;τακτοποίηση;εκδήλωση;αρχείο;μετονομασία;\n"
    )


def install_icons(usr: Path, icons: dict[int, bytes]) -> None:
    for size, png in icons.items():
        folder = usr / "share" / "icons" / "hicolor" / f"{size}x{size}" / "apps"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{PACKAGE_NAME}.png").write_bytes(png)


def build_appimage(app_dir: Path, icons: dict[int, bytes], tool: str, arch: str) -> Path:
    appdir = BUILD / "AppDir"
    if appdir.exists():
        shutil.rmtree(appdir)
    shutil.copytree(app_dir, appdir / "usr" / "lib" / PACKAGE_NAME, symlinks=True)
    apprun = appdir / "AppRun"
    apprun.write_text(
        "#!/bin/sh\n"
        'HERE="$(dirname "$(readlink -f "$0")")"\n'
        f'exec "$HERE/usr/lib/{PACKAGE_NAME}/{EXE_NAME}" "$@"\n',
        encoding="utf-8",
    )
    apprun.chmod(0o755)
    (appdir / f"{PACKAGE_NAME}.desktop").write_text(desktop_entry(EXE_NAME), encoding="utf-8")
    (appdir / f"{PACKAGE_NAME}.png").write_bytes(icons[256])
    install_icons(appdir / "usr", icons)

    out = DIST / f"{EXE_NAME}-{arch}.AppImage"
    out.unlink(missing_ok=True)
    subprocess.run([tool, str(appdir), str(out)], check=True, env={**os.environ, "ARCH": arch})
    return out


def build_deb(app_dir: Path, icons: dict[int, bytes], version: str, arch: str) -> Path:
    root = BUILD / "deb"
    if root.exists():
        shutil.rmtree(root)
    shutil.copytree(app_dir, root / "opt" / PACKAGE_NAME, symlinks=True)
    (root / "usr" / "bin").mkdir(parents=True)
    (root / "usr" / "bin" / PACKAGE_NAME).symlink_to(f"/opt/{PACKAGE_NAME}/{EXE_NAME}")
    applications = root / "usr" / "share" / "applications"
    applications.mkdir(parents=True)
    (applications / f"{PACKAGE_NAME}.desktop").write_text(desktop_entry(PACKAGE_NAME), encoding="utf-8")
    install_icons(root / "usr", icons)
    doc = root / "usr" / "share" / "doc" / PACKAGE_NAME
    doc.mkdir(parents=True)
    shutil.copy2(ROOT / "LICENSE", doc / "copyright")

    installed_kb = sum(f.stat().st_size for f in root.rglob("*") if f.is_file() and not f.is_symlink()) // 1024
    (root / "DEBIAN").mkdir()
    (root / "DEBIAN" / "control").write_text(
        f"Package: {PACKAGE_NAME}\n"
        f"Version: {version}\n"
        "Section: graphics\n"
        "Priority: optional\n"
        f"Architecture: {arch}\n"
        f"Maintainer: {MAINTAINER}\n"
        f"Installed-Size: {installed_kb}\n"
        f"Depends: {', '.join(DEB_DEPENDS)}\n"
        f"Homepage: {HOMEPAGE}\n"
        f"Description: {SUMMARY}\n"
        " Drop a folder of photos on the window: they come back as suggested events, by\n"
        " when they were taken. Name each one, check the new names, and they go into\n"
        " folders by year, month and event. Every batch can be undone.\n",
        encoding="utf-8",
    )

    out = DIST / f"{EXE_NAME}-{arch}.deb"
    out.unlink(missing_ok=True)
    subprocess.run(["dpkg-deb", "--root-owner-group", "--build", str(root), str(out)], check=True)
    return out


def package_linux(app_dir: Path, version: str) -> list[Path]:
    appimage_arch, deb_arch = LINUX_ARCHES[platform.machine().lower()]
    icons = icon_pngs((48, 64, 128, 256))
    built = []

    tool = os.environ.get("APPIMAGETOOL") or shutil.which("appimagetool")
    if tool:
        built.append(build_appimage(app_dir, icons, tool, appimage_arch))
    else:
        print(
            "appimagetool was not found, so no AppImage was made. Download it from\n"
            "https://github.com/AppImage/appimagetool/releases, make it executable, and put it on\n"
            "PATH or point APPIMAGETOOL at it."
        )

    if shutil.which("dpkg-deb"):
        built.append(build_deb(app_dir, icons, version, deb_arch))
    else:
        print("dpkg-deb was not found, so no .deb package was made. It comes with Debian and Ubuntu.")
    return built


# ---------------------------------------------------------------- main


def main() -> None:
    if IS_WINDOWS:
        if struct.calcsize("P") != 8:
            sys.exit("Build with 64-bit Python to get an x64 app.")
    elif not sys.platform.startswith("linux") or platform.machine().lower() not in LINUX_ARCHES:
        sys.exit("build.py makes the Windows and Linux apps, for x86_64 and (Linux) aarch64.")

    from ordino import APP_VERSION

    BUILD.mkdir(exist_ok=True)
    licenses = BUILD / "licenses"
    collect_licenses(licenses)
    run_pyinstaller(APP_VERSION)
    app_dir = DIST / EXE_NAME
    shutil.copytree(licenses, app_dir / "licenses", dirs_exist_ok=True)
    built = package_windows(app_dir, APP_VERSION) if IS_WINDOWS else package_linux(app_dir, APP_VERSION)
    print(f"\nBuilt {app_dir / (EXE_NAME + '.exe' if IS_WINDOWS else EXE_NAME)}")
    for path in built:
        print(f"Built {path} ({path.stat().st_size / 1024 / 1024:.0f} MB)")


if __name__ == "__main__":
    main()
