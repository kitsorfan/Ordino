import os
import shutil

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture(autouse=True)
def recycle_bin(tmp_path_factory, monkeypatch):
    """A folder that takes the place of the system's recycle bin, so that no test puts anything in the real one."""
    from ordino import trash

    folder = tmp_path_factory.mktemp("bin")

    def to_bin(path):
        try:
            shutil.move(path, folder / path.name)
        except OSError:
            return False
        return True

    monkeypatch.setattr(trash, "_to_bin", to_bin)
    return folder
