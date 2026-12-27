"""Print the release notes for a tag: its CHANGELOG.md section, then how to download and install."""

import re
import sys
from pathlib import Path

REPO = "https://github.com/kitsorfan/Ordino"
sys.stdout.reconfigure(encoding="utf-8")
tag = sys.argv[1]
version = tag.removeprefix("v")
changelog = (Path(__file__).resolve().parents[2] / "CHANGELOG.md").read_text(encoding="utf-8")
match = re.search(rf"^## \[{re.escape(version)}\][^\n]*\n(.*?)(?=^## \[|^\[[^\]]+\]: |\Z)", changelog, re.MULTILINE | re.DOTALL)
if not match:
    sys.exit(f"CHANGELOG.md has no section for {version}.")

print(match.group(1).strip())
print(
    f"""
## Download

| Your system | Download | How to install |
| --- | --- | --- |
| **Windows 10 / 11** (64-bit) | [Ordino-Setup.exe]({REPO}/releases/download/{tag}/Ordino-Setup.exe) | Run it. No admin rights needed. |
| Windows, without installing | [Ordino-Windows-portable.zip]({REPO}/releases/download/{tag}/Ordino-Windows-portable.zip) | Unzip, then run `Ordino.exe`. |
| **Ubuntu, Debian, Linux Mint, Pop!_OS** | [Ordino-amd64.deb]({REPO}/releases/download/{tag}/Ordino-amd64.deb) | `sudo apt install ./Ordino-amd64.deb` |
| **Any Linux** (x86_64) | [Ordino-x86_64.AppImage]({REPO}/releases/download/{tag}/Ordino-x86_64.AppImage) | `chmod +x Ordino-x86_64.AppImage`, then run it. |

> [!NOTE]
> The Windows downloads aren't code-signed, so Windows may say **"Windows protected your PC"**. Click **More info**, then **Run anyway**.

`SHA256SUMS.txt` lists the checksum of every file."""
)
