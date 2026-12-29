"""What happens to the photos that are there already, among the new ones and in an archive."""

from itertools import product

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox

from ordino.backfill import DUPLICATES, make_plan, scan_year
from ordino.dates import read_media
from ordino.dupes import mark_duplicates
from ordino.library import Archive
from ordino.moves import MOVE, History, check, set_aside
from ordino.ui.tidy_page import told_apart
from ordino.ui.viewer import Viewer

from .helpers import photo, tree
from .test_long_events import choose_rows
from .test_window import add, agree, app, apply, choose, select, wait, window  # noqa: F401


def again(original, path):
    """The same file somewhere else."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(original.read_bytes())
    return path


@pytest.fixture
def there(window):  # noqa: F811
    return window.archive.root / "2026" / "12-Δεκέμβριος" / "8-12 Στολισμός" / "IMG_1.JPG"


def aside(window):  # noqa: F811
    folder = window.archive.root / "Διπλότυπα για έλεγχο"
    return sorted("/".join(p.relative_to(folder).parts[1:]) for p in folder.rglob("*") if p.is_file())


# ---------------------------------------------------------------- which copy is kept


def test_a_photo_with_an_event_keeps_it_when_a_copy_comes_in(window, tmp_path):  # noqa: F811
    page = window.sort_page
    first = photo(tmp_path / "από το κινητό" / "φωτογραφίες" / "a.jpg", "2026-12-10 18:00:00")
    add(window, first.parent)
    choose(page, "Γιορτή")
    add(window, again(first, tmp_path / "b" / "a.jpg"))  # a shorter path, that would be kept otherwise
    (group,) = [g for g in page.groups if g.targets]
    assert [m.path for m in group.items] == [first]
    (twins,) = [g for g in page.groups if g.duplicates]
    assert twins.items[0].duplicate_of == first


def test_the_copy_in_an_events_folder_is_kept(window, tmp_path):  # noqa: F811
    loose = photo(tmp_path / "νέες" / "a.jpg", "2026-12-10 18:00:00")
    named = again(loose, tmp_path / "νέες" / "Διακοπές στην Ιθάκη" / "a.jpg")
    add(window, tmp_path / "νέες")
    assert [(g.name, [m.path for m in g.items]) for g in window.sort_page.groups if not g.duplicates] == [("Διακοπές στην Ιθάκη", [named])]


def test_the_other_copy_is_the_one_with_the_rest(tmp_path):
    archive = Archive(tmp_path / "Α")
    birthday = [photo(archive.root / "2026" / "12-Δεκέμβριος" / "2026-12-10-Γενέθλια Οδυσσέα" / f"{n}.jpg") for n in range(3)]
    again(birthday[0], archive.root / "2026" / "12-Δεκέμβριος" / "2026-12-12-Χ" / "0.jpg")  # a shorter path
    new = [read_media(again(path, tmp_path / "νέες" / path.name)) for path in birthday]
    assert mark_duplicates(new, archive) == 3
    assert [m.duplicate_of for m in new] == birthday


# ---------------------------------------------------------------- setting them aside


def test_the_only_copy_left_is_never_set_aside(window, there, tmp_path, monkeypatch):  # noqa: F811
    agree(monkeypatch)
    said = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a: said.append(a[-1]))
    page, copy = window.sort_page, again(there, tmp_path / "νέες" / "again.jpg")
    add(window, copy)
    assert page.groups[0].duplicates
    there.unlink()  # in another program, in the meantime
    apply(window, page)
    assert copy.exists() and aside(window) == [] and said
    assert [(g.duplicates, [m.path for m in g.items]) for g in page.groups] == [(False, [copy])]  # it's a new photo now


def test_an_event_renamed_in_another_program_still_has_them(window, there, tmp_path, monkeypatch):  # noqa: F811
    agree(monkeypatch)
    page = window.sort_page
    add(window, again(there, tmp_path / "νέες" / "again.jpg"))
    there.parent.rename(there.parent.with_name("8-12 Δέντρο"))
    apply(window, page)  # without a word: it isn't lost
    assert [name.rsplit("/", 1)[-1] for name in aside(window)] == ["again.jpg"] and page.items == []


def test_of_two_whose_other_copy_is_gone_one_is_new(window, there, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(QMessageBox, "information", lambda *a: None)
    page, source = window.sort_page, tmp_path / "νέες"
    first, second = again(there, source / "a.jpg"), again(there, source / "a (1).jpg")
    add(window, source)
    there.unlink()
    agree(monkeypatch)
    apply(window, page)
    assert [(g.duplicates, [m.path for m in g.items]) for g in page.groups] == [(False, [first])]
    assert not second.exists() and [name.rsplit("/", 1)[-1] for name in aside(window)] == ["a (1).jpg"]


def test_what_belongs_to_a_duplicate_goes_along(window, there, tmp_path, monkeypatch):  # noqa: F811
    agree(monkeypatch)
    source = tmp_path / "νέες"
    again(there, source / "again.jpg")
    (source / "again.xmp").write_text("edits")
    (source / "again.jpg.xmp").write_text("more edits")
    add(window, source)
    apply(window, window.sort_page)
    assert [name.rsplit("/", 1)[-1] for name in aside(window)] == ["again.jpg", "again.jpg.xmp", "again.xmp"]
    assert list(source.iterdir()) == []


def test_it_knows_where_the_other_copy_went(window, tmp_path, monkeypatch):  # noqa: F811
    agree(monkeypatch)
    page = window.sort_page
    page.aside.setChecked(False)
    first = photo(tmp_path / "νέες" / "a.jpg", "2026-12-10 18:00:00")
    second = again(first, tmp_path / "νέες" / "a (1).jpg")
    add(window, first.parent)
    page.group_list.setCurrentRow(0)
    choose(page, "Γιορτή")
    apply(window, page)
    (left,) = page.items
    assert left.path == second and left.duplicate_of.is_file()
    assert left.duplicate_of.parent.name == "2026-12-10-Γιορτή"


def test_a_raw_that_stays_keeps_what_belongs_to_both(tmp_path):
    folder = tmp_path / "νέες"
    folder.mkdir()
    for name in ("IMG_1.jpg", "IMG_1.jpg.xmp", "IMG_1.xmp", "IMG_1.cr2"):
        (folder / name).write_text(name)
    made = set_aside([(folder / "IMG_1.jpg", tmp_path / "aside" / "IMG_1.jpg")])
    assert [m.source.name for m in made] == ["IMG_1.jpg", "IMG_1.jpg.xmp"]


def test_nothing_in_the_folder_for_review_is_replaced(tmp_path):
    target = tmp_path / "aside" / "a.jpg"
    photo(target)
    ones = [photo(tmp_path / name / "a.jpg") for name in ("x", "y")]
    (tmp_path / "y" / "a.xmp").write_text("edits")
    made = set_aside([(path, target) for path in ones])
    assert [m.target.name for m in made] == ["a (2).jpg", "a (3).jpg", "a (3).xmp"]
    assert {m.kind for m in made} == {MOVE}


# ---------------------------------------------------------------- where the others are


@pytest.fixture
def many(window, there, tmp_path):  # noqa: F811
    """A new photo, two that an event has, one of a topic, and one that's twice among the new ones."""
    source = tmp_path / "νέες"
    second = photo(there.parent / "Μέρος" / "IMG_2.JPG", "2026-12-08 19:00:00")
    topic = window.archive.root / "2026" / "Γενικά Θέματα" / "Άσχετες" / "x.jpg"
    new = photo(source / "new.jpg", "2026-12-08 20:00:00")
    for n, original in enumerate((there, second, topic, new)):
        again(original, source / f"again (1){n}.jpg")
    window.refresh()
    add(window, source)
    return window.sort_page


def names_of(page):
    return [(g.name, [m.path.name for m in g.items]) for g in page.groups if g.duplicates]


def test_they_are_grouped_by_the_event_that_has_them(window, there, many, monkeypatch):  # noqa: F811
    page = many
    assert [g.duplicates for g in page.groups] == [False, True, True, True]
    assert names_of(page) == [
        ("Στολισμός", ["again (1)0.jpg", "again (1)1.jpg"]),  # one in the event, and one in a subfolder of it
        ("Άσχετες", ["again (1)2.jpg"]),
        ("", ["again (1)3.jpg"]),
    ]
    text = page.group_list.item(1).text()
    assert "Στολισμός" in text and "Αρχείο" in text and "8 December 2026" in text
    assert "among the new" in page.group_list.item(3).text()
    page.group_list.setCurrentRow(0)  # the new one is from the same evening
    assert any("Στολισμός\n2 duplicates" in page.near.item(n).text() for n in range(page.near.count()))

    agree(monkeypatch)
    apply(window, page)
    assert aside(window) == ["8-12 Στολισμός/again (1)0.jpg", "8-12 Στολισμός/again (1)1.jpg", "again (1)3.jpg", "Άσχετες/again (1)2.jpg"]
    assert [m.path.name for m in page.items] == ["new.jpg"]


def test_several_of_them_can_be_chosen_together(many):
    page = many
    choose_rows(page, 1, 2, 3)
    assert page.group.duplicates and len(page.model.items) == 4 and "3 chosen" in page.summary.text()
    page.set_event()  # they aren't an event
    page.join()
    assert len(page.groups) == 4
    page.include_duplicates()
    assert not any(g.duplicates for g in page.groups) and sum(len(g.items) for g in page.groups) == 5


def test_only_the_selected_ones_are_sorted_anyway(many):
    page = many
    page.group_list.setCurrentRow(1)
    select(page, 1)
    page.include_duplicates()
    assert [len(items) for _, items in names_of(page)] == [1, 1, 1]


def test_seeing_the_other_copy(window, there, many):  # noqa: F811
    page = many
    page.group_list.setCurrentRow(1)
    assert page.btn_copy.isVisibleTo(page) and page.btn_include.isVisibleTo(page) and not page.btn_new.isVisibleTo(page)
    select(page, 1)
    page.view_copy()
    (viewer,) = window.findChildren(Viewer)
    assert viewer.path == there.parent / "Μέρος" / "IMG_2.JPG" and len(viewer.paths) == 2
    viewer.finish()
    page.group_list.setCurrentRow(3)
    page.view_copy()
    assert [v.path.name for v in window.findChildren(Viewer) if v.isVisible()] == ["new.jpg"]


def test_they_follow_an_event_that_gets_another_name(window, many, monkeypatch):  # noqa: F811
    agree(monkeypatch)
    page = many
    page.aside.setChecked(False)
    page.group_list.setCurrentRow(0)
    page._existing_chosen(next(page.near.item(n) for n in range(page.near.count()) if "Στολισμός" in page.near.item(n).text()))
    page.change.setChecked(True)
    page.title.setText("Στολισμός δέντρου")
    page._form_changed()
    page.set_event()
    apply(window, page)
    assert names_of(page)[0] == ("Στολισμός δέντρου", ["again (1)0.jpg", "again (1)1.jpg", "again (1)3.jpg"])
    assert all(m.duplicate_of.is_file() for m in page.items)


def test_without_its_archive_a_photo_is_new(window, many):  # noqa: F811
    page = many
    page.set_archives({})
    assert names_of(page) == [("", ["again (1)3.jpg"])]  # the one that's among the new ones


# ---------------------------------------------------------------- tidying up


@pytest.fixture
def shared(tmp_path):
    """An archive with a photo that's in three events, and one that's in two of them."""
    month = tmp_path / "Α" / "2018" / "8-Αύγουστος"
    first = photo(month / "2018-08-09-Α" / "1.jpg", "2018-08-09 10:00:00")
    other = photo(month / "2018-08-09-Α" / "2.jpg", "2018-08-09 11:00:00")
    for event in ("2018-08-09-Βήτα", "2018-08-09-Γάμμα"):
        again(first, month / event / "1.jpg")
    again(other, month / "2018-08-09-Βήτα" / "2.jpg")
    archive = Archive(tmp_path / "Α")
    archive.scan()
    return archive


def test_a_photo_stays_in_the_event_of_its_day(tmp_path):
    month = tmp_path / "Α" / "2018" / "8-Αύγουστος"
    right = photo(month / "2018-08-09-Γενέθλια Οδυσσέα" / "1.jpg", "2018-08-09 10:00:00")
    again(right, month / "2018-08-12-Χ" / "1.jpg")  # a shorter path
    archive = Archive(tmp_path / "Α")
    archive.scan()
    (twins,) = [p for p in scan_year(archive, 2018) if p.kind == DUPLICATES]
    assert twins.keep == right.parent and not twins.ticked


def test_the_user_says_which_copies_stay(shared):
    beta, _ = [p for p in scan_year(shared, 2018) if p.kind == DUPLICATES]
    here, there, size = beta.path, beta.keep, beta.size
    assert (here.name, there.name, beta.ticked) == ("2018-08-09-Βήτα", "2018-08-09-Α", False)
    beta.swap()
    assert (beta.path, beta.keep, beta.size) == (there, here, size)
    plan = make_plan(shared, [beta], "x")
    assert check(plan) == [] and sorted(m.source for m in plan.moves) == [there / "1.jpg", there / "2.jpg"]


def test_one_of_each_photo_always_stays(shared):
    before = set(tree(shared.root).values())
    for ticked in product((None, False, True), repeat=2):  # not ticked, as proposed, or the other way round
        proposals = [p for p in scan_year(shared, 2018) if p.kind == DUPLICATES]
        for proposal, swapped in zip(proposals, ticked):
            if swapped:
                proposal.swap()
        plan = make_plan(shared, [p for p, how in zip(proposals, ticked) if how is not None], "x")
        history = History(shared)
        assert history.apply(plan).failed == [] and bool(plan.moves) == (ticked != (None, None))
        left = {data for path, data in tree(shared.root).items() if path.startswith("2018/")}
        assert left == before, ticked
        if plan.moves:
            assert history.undo(history.next_to_undo()).failed == []


def test_a_copy_that_is_gone_since_keeps_the_other(shared):
    proposals = [p for p in scan_year(shared, 2018) if p.kind == DUPLICATES]
    for name in ("1.jpg", "2.jpg"):
        (proposals[0].keep / name).unlink()
    assert make_plan(shared, proposals, "x").moves == []


def test_folders_are_told_apart(tmp_path):
    year = tmp_path / "2018"
    assert told_apart([year / "Θέματα" / "Α", year / "Θέματα" / "Β"]) == ["Α", "Β"]
    assert told_apart([year / "8-Αύγουστος" / "Α", year / "9-Σεπτέμβριος" / "Α"]) == ["8-Αύγουστος/Α", "9-Σεπτέμβριος/Α"]
    assert told_apart([year / "Θέματα" / "Α", year / "Θέματα" / "Α" / "Μέρος"]) == ["Α", "Α/Μέρος"]


def test_copies_in_the_same_folder(window, there, monkeypatch):  # noqa: F811
    agree(monkeypatch)
    again(there, there.with_name("IMG_1 (1).JPG"))
    window.refresh()
    page = window.tidy_page
    window.go_to(page)
    page.years.setCurrentRow(0)
    wait(lambda: page.task is None)
    page.tick_all(False)
    (row,) = [
        section.child(0)
        for section in map(page.tree.topLevelItem, range(page.tree.topLevelItemCount()))
        if section.child(0).data(0, Qt.ItemDataRole.UserRole).kind == DUPLICATES
    ]
    page.tree.setCurrentItem(row)
    only, second = page.keep_in
    assert not second.isVisibleTo(page) and not page.btn_open_other.isVisibleTo(page) and page.keep_all.isChecked()
    only.click()
    assert row.text(1) == "Only one of each. The rest go for review"
    apply(window, page)
    assert there.exists() and aside(window) == ["12-Δεκέμβριος/8-12 Στολισμός/IMG_1 (1).JPG"]


def test_keeping_the_others_in_the_window(window, there, monkeypatch):  # noqa: F811
    agree(monkeypatch)
    other = again(there, there.parent.parent / "9-12 Βόλτα" / "a.jpg")
    window.refresh()
    page = window.tidy_page
    window.go_to(page)
    page.years.setCurrentRow(0)
    wait(lambda: page.task is None)
    section = next(page.tree.topLevelItem(n) for n in range(page.tree.topLevelItemCount()) if "twice" in page.tree.topLevelItem(n).text(0))
    page.tick_all(False)
    page.tree.setCurrentItem(section.child(0))
    goes, stays = page.current.files[0], page.current.copies[0][1]
    row = section.child(0)
    assert {goes, stays} == {there, other} and page.choice.isVisibleTo(page) and not page.btn_apply.isEnabled()
    assert page.keep_all.isChecked() and row.text(1) == "As now, in both"
    assert row.text(0) == "1 file: “8-12 Στολισμός” and “9-12 Βόλτα”"
    assert [made.text() for made in page.keep_in] == ["Only in “8-12 Στολισμός”", "Only in “9-12 Βόλτα”"]

    row.setCheckState(0, Qt.CheckState.Checked)  # a tick is for the one that was proposed
    assert [made.isChecked() for made in page.keep_in] == [folder == stays.parent for folder in page.current.folders]
    before = row.text(0)
    page.keep_in[page.current.folders.index(goes.parent)].click()
    assert row.text(0) == before and row.text(1) == f"Only in “{goes.parent.name}”. The other copy goes for review"
    page.task = object()  # while a plan is being made, it can't be changed
    page.keep_all.click()
    page.task = None
    assert not page.keep_all.isChecked() and page.current.ticked and page.current.keep == goes.parent
    page.keep_all.click()
    assert row.checkState(0) == Qt.CheckState.Unchecked and not page.btn_apply.isEnabled()
    page.keep_in[page.current.folders.index(goes.parent)].click()
    assert row.checkState(0) == Qt.CheckState.Checked
    apply(window, page)
    assert goes.exists() and not stays.exists()
