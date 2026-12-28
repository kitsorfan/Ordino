# Third-party notices

Ordino's own code is under the [MIT License](LICENSE). The ready-to-run downloads (the Windows installer and zip, the AppImage and the .deb package) also contain the third-party software below, each under its own license. In an installed copy, the license texts are in the `licenses` folder next to the program.

## Pillow, with its libraries

Reads the photos' dates, and makes the thumbnails.

- Pillow: Copyright © 2010 Jeffrey 'Alex' Clark and contributors. The Python Imaging Library (PIL) it is based on: Copyright © 1997-2011 Secret Labs AB, and © 1995-2011 Fredrik Lundh and contributors. Licensed under the **MIT-CMU License** (`pillow-LICENSE`).
- Pillow contains the image libraries it is built with, each under its own license. `pillow-LICENSE` holds all of their texts. They include libjpeg-turbo (based in part on the work of the Independent JPEG Group), libpng, zlib-ng, libwebp, libavif with the aom and dav1d codecs, Little CMS, libtiff and OpenJPEG.
- Source code: <https://github.com/python-pillow/Pillow>.

## pi-heif, with libheif and libde265

Reads iPhone photos (HEIC).

- pi-heif: Copyright © Pillow-Heif contributors. Licensed under the **BSD 3-Clause License** (`pi-heif-LICENSE.txt`).
- It contains libheif and libde265: Copyright © Struktur AG and Dirk Farin. Licensed under the **GNU Lesser General Public License, version 3** (`LGPL-3.0.txt`). They are separate library files in the program's `_internal` folder, which you may replace.
- Source code: <https://github.com/bigcat88/pillow_heif>, <https://github.com/strukturag/libheif> and <https://github.com/strukturag/libde265>.

## Qt, Qt for Python (PySide6) and Shiboken6

The user interface is built with Qt 6 through PySide6.

- Copyright © The Qt Company Ltd and other contributors.
- Licensed under the **GNU Lesser General Public License, version 3** (`LGPL-3.0.txt`, together with `GPL-3.0.txt`).
- The Qt and PySide6 libraries are included unmodified, as separate library files in the program's `_internal` folder. You may replace them with your own build of the same version.
- Source code: <https://code.qt.io> and <https://download.qt.io/official_releases/QtForPython/>.

## FFmpeg

Reads the videos for their previews. It comes with Qt, whose Qt Multimedia uses it.

- Copyright © the FFmpeg developers.
- Licensed under the **GNU Lesser General Public License, version 2.1 or later**: here, version 3 (`LGPL-3.0.txt`). It's built without the parts that are under the GPL.
- Its libraries (avcodec, avformat, avutil, swresample and swscale) are included unmodified, as separate library files in the program's `_internal` folder, which you may replace.
- Source code: <https://ffmpeg.org/download.html>, and with Qt's changes: <https://code.qt.io>.

## Python

The downloads contain the Python runtime and standard library.

- Copyright © Python Software Foundation.
- Licensed under the **PSF License Agreement** (`Python-LICENSE.txt`).

## PyInstaller

The program's launcher is PyInstaller's bootloader.

- Copyright © PyInstaller Development Team.
- Licensed under the **GNU General Public License, version 2, with an exception** that allows bundled programs to be distributed under any license (`pyinstaller-COPYING.txt`).

## cryptography, with OpenSSL

Checks the signature of an update before the app installs it.

- cryptography: Copyright © individual contributors. Licensed under **either the Apache License, version 2.0, or the BSD 3-Clause License** (`cryptography-LICENSE`, `cryptography-LICENSE.APACHE` and `cryptography-LICENSE.BSD`).
- cryptography contains a copy of OpenSSL: Copyright © The OpenSSL Project Authors. Licensed under the **Apache License, version 2.0** (the same text as `cryptography-LICENSE.APACHE`). Source code: <https://www.openssl.org/source/>.
- Source code of cryptography: <https://github.com/pyca/cryptography>.

## cffi

cryptography uses its C library interface, `_cffi_backend`.

- Licensed under the **MIT No Attribution License** (`cffi-LICENSE`).
