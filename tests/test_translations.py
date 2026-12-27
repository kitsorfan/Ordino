"""Every text the app shows has a Greek translation, with the same fields."""

import ast
import re
from pathlib import Path

import pytest

from ordino import el, i18n

SOURCE = Path(__file__).resolve().parents[1] / "ordino"


def marked() -> dict[str, bool]:
    """Every text in tr(), N_() and ntr(), and whether it has a singular and a plural."""
    found = {}
    for file in SOURCE.rglob("*.py"):
        for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("tr", "N_", "ntr"):
                if node.args and isinstance(node.args[0], ast.Constant):
                    found[node.args[0].value] = node.func.id == "ntr"
    return found


def test_everything_is_translated():
    texts = marked()
    assert len(texts) > 150
    assert sorted(set(texts) - set(el.TRANSLATIONS)) == []
    assert sorted(set(el.TRANSLATIONS) - set(texts)) == []


def test_the_fields_match():
    for text, plural in marked().items():
        greek = el.TRANSLATIONS[text]
        assert isinstance(greek, tuple) == plural, text
        for form in greek if plural else (greek,):
            assert set(re.findall(r"{(\w*)}", form)) == set(re.findall(r"{(\w*)}", text)), text


@pytest.fixture
def greek():
    i18n.set_language("el")
    yield
    i18n.set_language("en")


def test_counts(greek):
    assert i18n.ntr("{n} file", "{n} files", 1) == "1 αρχείο"
    assert i18n.ntr("{n} file", "{n} files", 1200) == "1.200 αρχεία"


def test_the_systems_language():
    assert i18n.pick_language(["fr-FR", "el-GR"]) == "el"
    assert i18n.pick_language(["fr-FR"]) == "en"
