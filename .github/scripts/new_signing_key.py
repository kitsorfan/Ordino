"""Make the key that signs releases, once, after the repository is on GitHub:  python .github/scripts/new_signing_key.py

Puts the private key in the repository's UPDATE_SIGNING_KEY secret, through the GitHub CLI, and the
public one in ordino/update_signing.py. The private key isn't shown or saved anywhere else. From the
next release on, the app can update itself; until then it leads to the new version's page.
"""

import base64
import re
import subprocess
import sys
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from ordino import update_signing  # noqa: E402

if update_signing.UPDATE_KEYS:
    sys.exit("There's a key already. See UPDATE_KEYS in ordino/update_signing.py for how to change it.")
key = Ed25519PrivateKey.generate()
private = base64.b64encode(key.private_bytes_raw()).decode()
public = base64.b64encode(key.public_key().public_bytes_raw()).decode()
subprocess.run(["gh", "secret", "set", "UPDATE_SIGNING_KEY"], input=private, text=True, check=True, cwd=ROOT)
signature = update_signing.sign(update_signing.SELF_TEST_MESSAGE, private).decode().strip()
file = ROOT / "ordino" / "update_signing.py"
text = file.read_text(encoding="utf-8")
text = re.sub(r"^UPDATE_KEYS: .*$", f'UPDATE_KEYS: tuple[str, ...] = ("{public}",)', text, flags=re.M)
text = re.sub(r"^SELF_TEST_SIGNATURE = .*$", f'SELF_TEST_SIGNATURE = "{signature}"', text, flags=re.M)
file.write_text(text, encoding="utf-8", newline="\n")
(ROOT / ".github" / "signing-key-set").write_text("The release workflow signs its checksums when this file is here.\n", encoding="utf-8")
print("Done. Commit ordino/update_signing.py and .github/signing-key-set.")
