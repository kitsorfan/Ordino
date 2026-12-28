"""The same photos in several archives, or in several events of one: a copy in each."""

import random
from datetime import date
from pathlib import Path

import pytest

from ordino import moves
from ordino.moves import COPY, History, Move, Plan, check, in_steps
from ordino.ui.dialogs import ApplyDialog

from .helpers import photo, tree
from .test_long_events import pick
from .test_places import read_temp, window  # noqa: F401
from .test_window import agree, app, apply, choose, wait  # noqa: F401

MONTH = Path("2026") / "12-Δεκέμβριος"


def files(root: Path, *but: str) -> list[str]:
    return [path for path in tree(root) if not any(name in path for name in but)]


def go(window, tmp_path, name):  # noqa: F811
    window.bar.buttons[tmp_path / name].click()


def both(window, tmp_path, title="Γιορτή"):  # noqa: F811
    """The first photo to the event in the old archive and in the new one."""
    page = window.sort_page
    page.group_list.setCurrentRow(0)
    page.title.setText(title)
    page._form_changed()
    page.btn_also.click()
    go(window, tmp_path, "new")
    page.btn_also.click()


def without_settings(root):
    found = tree(root)
    found.pop("settings.ini", None)
    return found


# ---------------------------------------------------------------- the form


def test_choosing_two_archives(window, tmp_path):  # noqa: F811
    page = window.sort_page
    read_temp(window)
    assert page.btn_also.isVisible() and not page.btn_also.isEnabled()  # it has no name yet
    assert not page.place_list.isVisible()
    page.title.setText("Γιορτή")
    page._form_changed()
    page.btn_also.click()
    group = page.groups[0]
    assert page.group is group  # it stays there, for the other one
    assert page.place_list.isVisible() and page.place_list.buttons[0].isChecked()
    assert not page.btn_also.isEnabled()
    go(window, tmp_path, "new")
    assert page.title.text() == "Γιορτή" and page.start.date().day() == 10  # the same event, to begin with
    assert "New family" in page.btn_also.text() and page.btn_also.isEnabled()
    assert not page.place_list.buttons[0].isChecked()
    assert "Παλιά" in page.btn_set.text()  # that one would take its place
    page.title.returnPressed.emit()  # Enter adds, as the button in colour does
    assert [t.archive.name for t in group.targets] == ["old", "new"]
    text = page.group_list.item(0).text()
    assert "Παλιά & νέα, New family" in text and text.count("Γιορτή") == 1
    assert "1" in page.ready_label.text() and "New family" in page.ready_label.text()

    go(window, tmp_path, "old")  # an archive's button shows what goes there
    assert page.place_list.buttons[0].isChecked() and not page.btn_also.isEnabled()
    page.place_list.buttons[1].click()
    assert window.archive.name == "New family" and page.place_list.buttons[1].isChecked()
    page.title.setText("Πάρτι")
    page._form_changed()
    page.set_event()  # in place of the one shown, and the other stays
    assert [(t.archive.name, t.title) for t in group.targets] == [("old", "Γιορτή"), ("new", "Πάρτι")]
    assert page.group is page.groups[1]
    page.group_list.setCurrentRow(0)
    page.place_list.removed.emit(group.targets[0])
    assert [t.title for t in group.targets] == ["Πάρτι"]
    page.btn_unset.click()
    assert not group.targets and not page.place_list.isVisible()


def test_choosing_another_archive_still_replaces_the_first(window, tmp_path):  # noqa: F811
    page = window.sort_page
    read_temp(window)
    choose(page, "Γιορτή")
    page.group_list.setCurrentRow(0)
    go(window, tmp_path, "new")
    page.btn_set.click()
    assert [t.archive.name for t in page.groups[0].targets] == ["new"]
    page.group_list.setCurrentRow(0)
    go(window, tmp_path, "mine")
    assert page.is_topic.isChecked()  # that archive has topics
    page.btn_also.click()
    assert [(t.archive.name, t.start) for t in page.groups[0].targets] == [("new", date(2026, 12, 10)), ("mine", None)]


def test_groups_that_share_only_one_of_their_events(window, tmp_path, monkeypatch):  # noqa: F811
    agree(monkeypatch)
    page = window.sort_page
    read_temp(window)
    both(window, tmp_path)
    go(window, tmp_path, "old")
    page.group_list.setCurrentRow(1)
    go(window, tmp_path, "old")
    pick(page, "✓")
    page.set_event()  # only to the old one, which gets longer for both
    assert [len(g.targets) for g in page.groups] == [2, 1, 0]
    assert {g.targets[0].folder.name for g in page.groups[:2]} == {"2026-12-10_12-Γιορτή"}
    apply(window, page)
    made = tmp_path / "old" / MONTH / "2026-12-10_12-Γιορτή"
    assert sorted(p.name for p in made.iterdir()) == ["2026-12-10_Γιορτή_001.jpg", "2026-12-12_Γιορτή_002.jpg"]
    assert len(files(tmp_path / "new")) == 1
    assert [m.path.name for m in page.items] == ["IMG_2.JPG"]


def test_groups_for_the_same_events_become_one(window, tmp_path):  # noqa: F811
    page = window.sort_page
    read_temp(window)
    both(window, tmp_path)
    page.group_list.setCurrentRow(1)
    go(window, tmp_path, "old")
    pick(page, "✓")
    page.btn_also.click()
    assert len(page.groups) == 3  # one of them has only one place so far
    go(window, tmp_path, "new")
    pick(page, "✓")
    page.btn_also.click()
    assert [(len(g.items), len(g.targets)) for g in page.groups] == [(2, 2), (1, 0)]


# ---------------------------------------------------------------- applying


@pytest.mark.parametrize("order", [("old", "new"), ("new", "old")])
def test_a_copy_in_each_and_back_in_any_order(window, tmp_path, monkeypatch, order):  # noqa: F811
    agree(monkeypatch)
    before, first = without_settings(tmp_path), (tmp_path / "temp" / "IMG_0.JPG").read_bytes()
    page = window.sort_page
    read_temp(window)
    both(window, tmp_path)
    kinds = [[m.kind for m in plan.moves] for _, plan, _ in page.make_plans()]
    assert kinds == [["copy"], ["move"]]  # it leaves only with the last
    apply(window, page)
    old = tmp_path / "old" / MONTH / "2026-12-10-Γιορτή" / "2026-12-10_Γιορτή_001.jpg"
    (new,) = (tmp_path / "new" / "2026").rglob("*.jpg")
    assert old.read_bytes() == new.read_bytes() == first
    assert new.name == old.name and not (tmp_path / "temp" / "IMG_0.JPG").exists()
    assert len(page.items) == 2
    for name in order:
        go(window, tmp_path, name)
        window._undo_last()
        wait(lambda: not window.busy)
        assert (tmp_path / "temp" / "IMG_0.JPG").read_bytes() == first
    assert without_settings(tmp_path) == before


def test_two_events_of_one_archive(window, tmp_path, monkeypatch):  # noqa: F811
    agree(monkeypatch)
    before = without_settings(tmp_path)
    page = window.sort_page
    read_temp(window)
    choose(page, "Γιορτή")
    page.group_list.setCurrentRow(0)
    page.is_topic.setChecked(True)
    page.title.setText("Τα καλύτερα")
    page._form_changed()
    page.btn_also.click()
    apply(window, page)
    made = [path for path in files(tmp_path / "old") if "Στολισμός" not in path]
    assert len(made) == 2 and any("Γιορτή" in path for path in made) and any("Τα καλύτερα" in path for path in made)
    assert len(page.items) == 2
    window._undo_last()
    wait(lambda: not window.busy)
    assert without_settings(tmp_path) == before


def test_copying_leaves_the_originals_of_both(window, tmp_path, monkeypatch):  # noqa: F811
    agree(monkeypatch)
    page = window.sort_page
    page.how.setCurrentIndex(page.how.findData("copy"))
    read_temp(window)
    both(window, tmp_path)
    apply(window, page)
    assert (tmp_path / "temp" / "IMG_0.JPG").exists() and len(page.items) == 2
    assert len(files(tmp_path / "old", "Στολισμός")) == len(files(tmp_path / "new")) == 1


def test_going_back_at_the_second_keeps_the_photos_for_it(window, tmp_path, monkeypatch):  # noqa: F811
    page = window.sort_page
    read_temp(window)
    both(window, tmp_path)
    shown = []

    def run(dialog):
        shown.append(dialog.archive.name)
        if len(shown) == 2:
            return 0
        dialog.start()
        wait(lambda: dialog.outcome is not None)
        return 1

    monkeypatch.setattr(ApplyDialog, "exec", run)
    apply(window, page)
    assert (tmp_path / "temp" / "IMG_0.JPG").exists() and len(page.items) == 3
    assert [t.archive.name for t in page.groups[0].targets] == ["new"]
    page.add([photo(tmp_path / "more" / "x.jpg", "2026-12-20 10:00:00")])  # looks for duplicates again
    wait(lambda: page.task is None)
    assert not any(g.duplicates for g in page.groups) and page.groups[0].targets
    apply(window, page)
    assert shown == ["Παλιά & νέα", "New family", "New family"]
    assert len(files(tmp_path / "old", "Στολισμός")) == len(files(tmp_path / "new")) == 1
    assert not (tmp_path / "temp" / "IMG_0.JPG").exists()


def test_a_photo_stays_when_one_of_its_copies_fails(window, tmp_path, monkeypatch):  # noqa: F811
    """It would be missing from the first archive for good, if it went on to the second."""
    agree(monkeypatch)
    page = window.sort_page
    photo(tmp_path / "temp" / "IMG_00.JPG", "2026-12-10 11:00:00")
    read_temp(window)
    both(window, tmp_path)
    real = moves.copy_checked

    def copy(source, target, stop=moves.never):
        if source.name == "IMG_00.JPG":
            raise OSError("The disk has had enough")
        real(source, target, stop)

    monkeypatch.setattr(moves, "copy_checked", copy)
    apply(window, page)
    assert len(files(tmp_path / "old", "Στολισμός")) == 1 and not files(tmp_path / "new")
    assert {p.name for p in (tmp_path / "temp").iterdir()} == {f"IMG_{n}.JPG" for n in ("0", "00", "1", "2")}
    left = {m.path.name: [t.archive.name for t in g.targets] for g in page.groups for m in g.items}
    assert left == {"IMG_0.JPG": ["new"], "IMG_00.JPG": [], "IMG_1.JPG": [], "IMG_2.JPG": []}  # asks about the failed one again
    assert window.btn_failed.isVisible()


def test_the_dialog_failing_altogether_moves_nothing_on(window, tmp_path, monkeypatch):  # noqa: F811
    agree(monkeypatch)
    page = window.sort_page
    read_temp(window)
    both(window, tmp_path)

    def apply_plan(self, *_):
        raise OSError("no history")

    real = History.apply
    monkeypatch.setattr(History, "apply", lambda self, *a: (apply_plan if self.archive.name == "Παλιά & νέα" else real)(self, *a))
    apply(window, page)
    assert not files(tmp_path / "new")
    assert (tmp_path / "temp" / "IMG_0.JPG").exists() and len(page.items) == 3


# ---------------------------------------------------------------- the moves themselves


def test_a_file_leaves_after_all_its_copies(tmp_path):
    chance = random.Random(3)
    for _ in range(200):
        there = [tmp_path / f"{n}.jpg" for n in range(chance.randrange(0, 5))]  # numbered again, among themselves
        renumbered = chance.sample([tmp_path / f"{n}.jpg" for n in range(9)], len(there))
        free = [tmp_path / f"{n}.jpg" for n in range(9) if tmp_path / f"{n}.jpg" not in renumbered]
        new = tmp_path / "temp" / "new.jpg"
        planned = [Move(a, b) for a, b in zip(there, renumbered) if a != b]
        planned += [Move(new, free[0]), Move(new, free[1], COPY), Move(new, free[2], COPY)]
        chance.shuffle(planned)
        state = {path: path for path in (*there, new)}
        for step in in_steps(planned):
            assert step.target not in state, step
            state[step.target] = state[step.source] if step.kind == COPY else state.pop(step.source)
        assert state == {**dict(zip(renumbered, there)), **dict.fromkeys(free[:3], new)}


def test_undo_leaves_what_took_a_copys_place(tmp_path):
    from ordino.library import Archive

    archive = Archive(tmp_path / "archive")
    archive.root.mkdir()
    archive.scan()
    source, target, other = tmp_path / "a.jpg", archive.root / "x.jpg", archive.root / "y.jpg"
    source.write_bytes(b"new")
    target.write_bytes(b"somebody else's")
    history = History(archive)
    outcome = history.apply(Plan("x", [Move(source, target, COPY), Move(source, other)]))
    assert outcome.done == 0 and source.exists() and not other.exists()
    assert outcome.missed == {target, other}
    source.unlink()
    assert history.next_to_undo() is None  # nothing was done
    assert target.read_bytes() == b"somebody else's"


def test_the_space_for_all_the_copies_is_counted(tmp_path):
    source = tmp_path / "a.jpg"
    source.write_bytes(bytes(1000))
    plans = [Plan("x", [Move(source, tmp_path / name / "a.jpg", COPY)]) for name in ("one", "two")]
    room = 50 * moves.CHUNK + 1500
    spent = {}
    found = [[code for code, _ in check(plan, lambda _: room, spent)] for plan in plans]
    assert found == [[], [moves.NO_SPACE]]
