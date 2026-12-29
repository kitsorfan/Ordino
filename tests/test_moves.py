import errno
import json
import os
import random
from datetime import date, datetime, timedelta

import pytest

from ordino import dupes, moves
from ordino.backfill import DUPLICATES, LOOSE, RENAME, make_plan, scan_year
from ordino.dates import read_media
from ordino.library import Archive
from ordino.moves import COPY, FOLDER, History, Move, Plan, check, in_steps, plan_event

from .helpers import photo, tree

DAY = date(2026, 12, 10)
TITLE = "Γενέθλια Οδυσσέα"
FOLDER_NAME = "2026/12-Δεκέμβριος/2026-12-10-Γενέθλια Οδυσσέα"


@pytest.fixture
def archive(tmp_path):
    root = tmp_path / "Αρχείο"
    (root / "2026" / "12-Δεκέμβριος").mkdir(parents=True)
    found = Archive(root)
    found.scan()
    return found


def incoming(tmp_path, *files):
    return [read_media(photo(tmp_path / "νέες" / name, when)) for name, when in files]


def names_in(folder):
    return sorted(p.name for p in folder.iterdir())


def test_the_whole_way_and_back(archive, tmp_path):
    items = incoming(
        tmp_path, ("IMG_2.JPG", "2026-12-10 19:00:00"), ("IMG_1.JPG", "2026-12-10 18:00:00"), ("IMG_3.JPG", "2026-12-11 00:30:00")
    )
    before = tree(tmp_path)
    first = items[1].path.read_bytes()
    folder = archive.event_path(TITLE, DAY)
    assert folder == archive.root / FOLDER_NAME
    plan = Plan("x", plan_event(folder, TITLE, DAY, None, items))
    assert check(plan) == []
    history = History(archive)
    outcome = history.apply(plan)
    assert (outcome.done, outcome.failed) == (3, [])
    assert names_in(folder) == [f"2026-12-10_Γενέθλια_Οδυσσέα_00{n}.jpg" for n in (1, 2, 3)]
    assert (folder / "2026-12-10_Γενέθλια_Οδυσσέα_001.jpg").read_bytes() == first

    undone = history.undo(history.next_to_undo())
    assert (undone.done, undone.failed) == (3, [])
    assert tree(tmp_path) == before
    assert not folder.exists()
    assert history.next_to_undo() is None


def test_a_range_gives_each_file_its_own_day(archive, tmp_path):
    items = incoming(tmp_path, ("a.jpg", "2026-12-27 10:00:00"), ("b.jpg", "2026-12-28 10:00:00"))
    folder = archive.event_path("Ταξίδι", date(2026, 12, 27), date(2026, 12, 30))
    targets = [m.target.name for m in plan_event(folder, "Ταξίδι", date(2026, 12, 27), date(2026, 12, 30), items)]
    assert targets == ["2026-12-27_Ταξίδι_001.jpg", "2026-12-28_Ταξίδι_002.jpg"]


def test_a_date_that_cannot_be_right_never_gets_in_a_name(archive, tmp_path):
    items = incoming(tmp_path, ("a.jpg", "2026-12-27 10:00:00"), ("b.jpg", "1980-01-01 00:00:00"))
    folder = archive.event_path("Ταξίδι", date(2026, 12, 27), date(2026, 12, 30))
    targets = [m.target.name for m in plan_event(folder, "Ταξίδι", date(2026, 12, 27), date(2026, 12, 30), items)]
    assert targets == ["2026-12-27_Ταξίδι_001.jpg", "2026-12-27_Ταξίδι_002.jpg"]


def test_adding_to_an_event_numbers_everything_again_in_order(archive, tmp_path):
    folder = archive.event_path(TITLE, DAY)
    history = History(archive)
    late = incoming(tmp_path, ("a.jpg", "2026-12-10 18:00:00"), ("b.jpg", "2026-12-10 20:00:00"))
    history.apply(Plan("1", plan_event(folder, TITLE, DAY, None, late)))
    between = incoming(tmp_path, ("c.jpg", "2026-12-10 19:00:00"), ("d.jpg", "2026-12-10 17:00:00"))
    before = tree(tmp_path)
    existing = [read_media(p) for p in sorted(folder.iterdir())]
    plan = Plan("2", plan_event(folder, TITLE, DAY, None, between, existing))
    assert check(plan) == []
    assert history.apply(plan).failed == []
    hours = [read_media(p).taken.hour for p in sorted(folder.iterdir())]
    assert hours == [17, 18, 19, 20]
    assert history.undo(history.next_to_undo()).failed == []
    assert tree(tmp_path) == before


def test_files_named_by_hand_keep_their_names(archive, tmp_path):
    folder = archive.root / "2026" / "12-Δεκέμβριος" / "10-12 Γενέθλια Οδυσσέα"
    old = read_media(photo(folder / "IMG_9.JPG", "2026-12-10 20:00:00"))
    new = incoming(tmp_path, ("a.jpg", "2026-12-10 18:00:00"))
    planned = plan_event(folder, TITLE, DAY, None, new, [old])
    assert [(m.source.name, m.target.name) for m in planned] == [("a.jpg", "2026-12-10_Γενέθλια_Οδυσσέα_001.jpg")]


def test_shots_and_sidecars_stay_together(archive, tmp_path):
    items = incoming(tmp_path, ("IMG_1.JPG", "2026-12-10 18:00:00"), ("IMG_2.JPG", "2026-12-10 19:00:00"))
    raw = tmp_path / "νέες" / "IMG_1.CR2"
    raw.write_bytes(b"raw")
    items.append(read_media(raw))
    items[-1].fixed = datetime(2026, 12, 10, 18)
    (tmp_path / "νέες" / "IMG_2.xmp").write_text("edits")
    (tmp_path / "νέες" / "IMG_2.JPG.xmp").write_text("more")
    planned = plan_event(archive.event_path(TITLE, DAY), TITLE, DAY, None, items)
    base = "2026-12-10_Γενέθλια_Οδυσσέα_00"
    assert {m.source.name: m.target.name for m in planned} == {
        "IMG_1.JPG": f"{base}1.jpg",
        "IMG_1.CR2": f"{base}1.cr2",
        "IMG_2.JPG": f"{base}2.jpg",
        "IMG_2.xmp": f"{base}2.xmp",
        "IMG_2.JPG.xmp": f"{base}2.jpg.xmp",
    }


def test_nothing_is_overwritten(archive, tmp_path):
    items = incoming(tmp_path, ("a.jpg", "2026-12-10 18:00:00"))
    folder = archive.event_path(TITLE, DAY)
    plan = Plan("x", plan_event(folder, TITLE, DAY, None, items))
    folder.mkdir(parents=True)
    plan.moves[0].target.write_bytes(b"already here")
    assert [code for code, _ in check(plan)] == [moves.TAKEN]
    outcome = History(archive).apply(plan)  # even if it appeared after the check
    assert outcome.done == 0 and len(outcome.failed) == 1
    assert plan.moves[0].target.read_bytes() == b"already here"
    assert items[0].path.exists()


def test_check_finds_missing_twice_and_no_space(archive, tmp_path):
    a, b = (m.path for m in incoming(tmp_path, ("a.jpg", None), ("b.jpg", None)))
    target = archive.root / "x.jpg"
    codes = [c for c, _ in check(Plan("x", [Move(a, target), Move(b, target), Move(tmp_path / "no.jpg", archive.root / "y")]))]
    assert codes == [moves.TWICE, moves.TWICE, moves.MISSING]
    assert check(Plan("x", [Move(a, target, COPY)]), free_space=lambda _: 10)[0][0] == moves.NO_SPACE


def apply_to_names(before, planned):
    """What the steps lead to, failing if one would overwrite something."""
    state = dict(before)
    for step in in_steps(planned):
        assert step.target not in state, step
        state[step.target] = state.pop(step.source)
    return state


def test_any_renumbering_can_be_put_in_steps(tmp_path):
    chance = random.Random(7)
    for size in range(1, 9):
        for _ in range(60):
            paths = [tmp_path / f"{n}.jpg" for n in range(size + 2)]
            sources, targets = chance.sample(paths, size), chance.sample(paths, size)
            planned = [Move(s, t) for s, t in zip(sources, targets) if s != t]
            still = {s for s, t in zip(sources, targets) if s == t}
            left = apply_to_names({s: s for s in sources}, planned)
            assert left == {**{m.target: m.source for m in planned}, **{s: s for s in still}}


def test_two_files_swap_names_and_back(archive):
    a, b = archive.root / "a.jpg", archive.root / "b.jpg"
    a.write_bytes(b"A"), b.write_bytes(b"B")
    history = History(archive)
    assert history.apply(Plan("swap", [Move(a, b), Move(b, a)])).failed == []
    assert (a.read_bytes(), b.read_bytes()) == (b"B", b"A")
    assert history.undo(history.next_to_undo()).failed == []
    assert (a.read_bytes(), b.read_bytes()) == (b"A", b"B")


def test_only_the_capitals_change(archive):
    a = archive.root / "IMG.JPG"
    a.write_bytes(b"A")
    history = History(archive)
    assert history.apply(Plan("x", [Move(a, archive.root / "img.jpg")])).failed == []
    assert "img.jpg" in names_in(archive.root)
    history.undo(history.next_to_undo())
    assert "IMG.JPG" in names_in(archive.root)


@pytest.fixture
def other_disk(monkeypatch):
    """Renames between folders fail, as they do between disks."""
    real = moves.rename_new

    def rename(source, target):
        if source.parent != target.parent:
            raise OSError(errno.EXDEV, "other disk")
        real(source, target)

    monkeypatch.setattr(moves, "rename_new", rename)


def test_between_disks_and_back(archive, tmp_path, other_disk):
    items = incoming(tmp_path, ("a.jpg", "2026-12-10 18:00:00"))
    stamp = items[0].path.stat().st_mtime
    os.chmod(items[0].path, 0o444)  # as on some cards
    before = tree(tmp_path)
    folder = archive.event_path(TITLE, DAY)
    history = History(archive)
    assert history.apply(Plan("x", plan_event(folder, TITLE, DAY, None, items))).failed == []
    (target,) = folder.iterdir()
    assert target.stat().st_mtime == pytest.approx(stamp, abs=2)
    assert not items[0].path.exists()
    assert history.undo(history.next_to_undo()).failed == []
    assert tree(tmp_path) == before


def test_a_bad_copy_never_costs_the_original(archive, tmp_path, other_disk, monkeypatch):
    items = incoming(tmp_path, ("a.jpg", "2026-12-10 18:00:00"))
    monkeypatch.setattr(moves, "full_hash", lambda *a: "something else")
    folder = archive.event_path(TITLE, DAY)
    outcome = History(archive).apply(Plan("x", plan_event(folder, TITLE, DAY, None, items)))
    assert len(outcome.failed) == 1
    assert items[0].path.exists() and names_in(folder) == []


def test_copying_leaves_the_originals_and_undo_removes_only_same_copies(archive, tmp_path):
    items = incoming(tmp_path, ("a.jpg", "2026-12-10 18:00:00"), ("b.jpg", "2026-12-10 19:00:00"))
    folder = archive.event_path(TITLE, DAY)
    history = History(archive)
    history.apply(Plan("x", plan_event(folder, TITLE, DAY, None, items, copy=True)))
    assert all(m.path.exists() for m in items)
    edited = folder / "2026-12-10_Γενέθλια_Οδυσσέα_002.jpg"
    edited.write_bytes(b"edited since")
    outcome = history.undo(history.next_to_undo())
    assert (outcome.done, len(outcome.failed)) == (1, 1)
    assert names_in(folder) == [edited.name]


def test_a_batch_cut_short_can_be_undone(archive, tmp_path):
    items = incoming(tmp_path, *[(f"{n}.jpg", f"2026-12-10 18:0{n}:00") for n in range(5)])
    before = tree(tmp_path)
    folder = archive.event_path(TITLE, DAY)
    history = History(archive)
    calls = iter([False, False, False, True, True, True, True])
    outcome = history.apply(Plan("x", plan_event(folder, TITLE, DAY, None, items)), stop=lambda: next(calls))
    assert outcome.stopped and outcome.done == 3
    batch = history.next_to_undo()
    assert not batch.finished
    with open(batch.file, "a", encoding="utf-8") as log:  # a step that was written but not done, then half a line
        log.write(json.dumps({"kind": "move", "from": str(items[4].path), "to": "2026/z.jpg"}) + '\n{"kind": "mo')
    assert history.undo(history.next_to_undo()).failed == []
    assert tree(tmp_path) == before


def test_corrected_dates_are_found_again_after_renaming(archive, tmp_path):
    items = incoming(tmp_path, ("a.jpg", None))
    items[0].fixed = datetime(2026, 12, 10, 18, 5)
    folder = archive.event_path(TITLE, DAY)
    History(archive).apply(Plan("x", plan_event(folder, TITLE, DAY, None, items), corrected=items))
    (target,) = folder.iterdir()
    os.rename(target, folder / "other.jpg")
    media = read_media(folder / "other.jpg")
    fresh = Archive(archive.root)
    fresh.corrections.apply(media)
    assert media.fixed == datetime(2026, 12, 10, 18, 5)


def test_duplicates(archive, tmp_path):
    a, b, c = incoming(tmp_path, ("a.jpg", None), ("a (1).jpg", None), ("c.jpg", None))
    b.path.write_bytes(a.path.read_bytes())
    inside = archive.root / "2026" / "12-Δεκέμβριος" / "10-12 Χ" / "z.jpg"
    inside.parent.mkdir()
    inside.write_bytes(c.path.read_bytes())
    items = [read_media(m.path) for m in (a, b, c)]
    assert dupes.mark_duplicates(items, archive) == 2
    assert [m.duplicate_of for m in items] == [None, a.path, inside]


def test_same_size_is_not_enough(tmp_path):
    big = bytes(300_000)
    (tmp_path / "a.jpg").write_bytes(big)
    (tmp_path / "b.jpg").write_bytes(big[:150_000] + b"x" + big[150_001:])  # differs only in the middle
    (tmp_path / "c.jpg").write_bytes(big)
    groups = dupes.same_files([(300_000, [tmp_path / n for n in ("a.jpg", "b.jpg", "c.jpg")])])
    assert [sorted(p.name for p in g) for g in groups] == [["a.jpg", "c.jpg"]]


# ---------------------------------------------------------------- the archive, and backfilling it


def old_archive(root):
    month = root / "2018" / "8-Αυγούστου"
    for n in range(3):
        photo(month / "9-8 Βόλτα" / f"IMG_{n}.JPG", f"2018-08-09 1{n}:00:00")
        photo(month / "Διακοπές στην Ιθάκη" / f"IMG_{n}.JPG", f"2018-08-1{n} 10:00:00")
    copy = month / "9-8 Βόλτα - Copy" / "IMG_1.JPG"
    copy.parent.mkdir()
    copy.write_bytes((month / "9-8 Βόλτα" / "IMG_1.JPG").read_bytes())
    photo(month / "IMG_77.JPG", "2018-08-20 10:00:00")
    photo(root / "2018" / "Γενικά Θέματα" / "Άσχετες" / "x.jpg", "2018-02-01 10:00:00")
    photo(root / "-2010" / "2003" / "02-Απόκριες 2003" / "y.jpg", "2003-03-01 10:00:00")
    archive = Archive(root)
    archive.scan()
    return archive


def test_an_archive_made_by_hand(tmp_path):
    archive = old_archive(tmp_path / "Α")
    assert archive.language == "el"
    assert archive.month_path(date(2018, 8, 1)).name == "8-Αυγούστου"  # the folder that's there, however it's spelled
    assert archive.month_path(date(2018, 9, 1)).name == "9-Σεπτέμβριος"
    assert archive.year_path(2004) == archive.root / "-2010" / "2004"
    assert archive.year_path(2030) == archive.root / "2030"
    assert [e.title for e in archive.near(date(2018, 8, 10))][:1] == ["Βόλτα"]
    assert [e.title for e in archive.topics(2018)] == ["Άσχετες"]


def test_backfill_and_back(tmp_path):
    archive = old_archive(tmp_path / "Α")
    before = tree(archive.root)
    proposals = scan_year(archive, 2018)
    renames = {p.path.name: p for p in proposals if p.kind == RENAME}
    assert renames["9-8 Βόλτα"].ticked
    holiday = renames["Διακοπές στην Ιθάκη"]
    assert (holiday.ticked, holiday.start, holiday.end) == (False, date(2018, 8, 10), date(2018, 8, 12))
    assert [len(p.files) for p in proposals if p.kind == LOOSE] == [1]
    (twins,) = [p for p in proposals if p.kind == DUPLICATES]
    assert twins.ticked and twins.path.name == "9-8 Βόλτα - Copy"

    holiday.ticked = True
    plan = make_plan(archive, [p for p in proposals if p.ticked], "2018", rename_files=True)
    assert check(plan) == []
    history = History(archive)
    assert history.apply(plan).failed == []
    month = archive.root / "2018" / "8-Αυγούστου"
    assert names_in(month) == ["2018-08-09-Βόλτα", "2018-08-10_12-Διακοπές στην Ιθάκη", "IMG_77.JPG"]
    assert names_in(month / "2018-08-09-Βόλτα")[0] == "2018-08-09_Βόλτα_001.jpg"
    assert names_in(month / "2018-08-10_12-Διακοπές στην Ιθάκη")[2] == "2018-08-12_Διακοπές_στην_Ιθάκη_003.jpg"
    assert (archive.root / "Διπλότυπα για έλεγχο/2018/8-Αυγούστου/9-8 Βόλτα - Copy/IMG_1.JPG").exists()

    archive.scan()
    assert not [p for p in scan_year(archive, 2018) if p.kind != LOOSE]  # nothing left to propose
    assert history.undo(history.next_to_undo()).failed == []
    assert tree(archive.root) == before


def test_folders_only_leaves_the_files_alone(tmp_path):
    archive = old_archive(tmp_path / "Α")
    proposals = [p for p in scan_year(archive, 2018, duplicates=False) if p.ticked]
    plan = make_plan(archive, proposals, "2018")
    assert {m.kind for m in plan.moves} == {FOLDER}


def test_two_events_with_the_same_new_name_are_caught(tmp_path):
    root = tmp_path / "Α"
    photo(root / "2018" / "8-Αύγουστος" / "9-8 Βόλτα" / "a.jpg", "2018-08-09 10:00:00")
    photo(root / "2018" / "8-Αύγουστος" / "Βόλτα 9-8-2018" / "a.jpg", "2018-08-09 11:00:00")
    archive = Archive(root)
    archive.scan()
    plan = make_plan(archive, [p for p in scan_year(archive, 2018) if p.kind == RENAME], "x")
    assert {code for code, _ in check(plan)} == {moves.TWICE}


def test_a_photo_in_the_wrong_month(tmp_path):
    root = tmp_path / "Α"
    for n in range(3):
        photo(root / "2018" / "8-Αύγουστος" / "9-8 Βόλτα" / f"{n}.jpg", f"2018-08-09 1{n}:00:00")
    photo(root / "2018" / "8-Αύγουστος" / "9-8 Βόλτα" / "stray.jpg", "2018-05-02 10:00:00")
    photo(root / "2018" / "8-Αύγουστος" / "9-8 Βόλτα" / "clock.jpg", "2007-05-02 10:00:00")
    archive = Archive(root)
    archive.scan()
    (stray,) = [p for p in scan_year(archive, 2018) if p.kind == "wrong_month"]
    assert [p.name for p in stray.files] == ["stray.jpg"] and not stray.can_do
    assert not stray.only_information


def test_an_event_that_ran_past_midnight(tmp_path):
    root = tmp_path / "Α"
    party = root / "2018" / "8-Αύγουστος" / "10α Γενέθλια"  # no date in its name to go by
    photo(party / "evening.jpg", "2018-08-31 23:00:00")
    photo(party / "late.jpg", "2018-09-01 01:14:57")
    photo(party / "early.jpg", "2018-07-31 22:30:00")
    photo(party / "next day.jpg", "2018-09-01 02:30:00")
    photo(root / "2018" / "12-Δεκέμβριος" / "Ρεβεγιόν" / "new year.jpg", "2019-01-01 00:20:00")
    archive = Archive(root)
    archive.scan()
    found = [p for p in scan_year(archive, 2018) if p.kind == "wrong_month"]
    assert sorted((sorted(f.name for f in p.files), p.only_information) for p in found) == [
        (["early.jpg", "late.jpg"], True),
        (["new year.jpg"], True),
        (["next day.jpg"], False),
    ]


def test_many_files_quickly(archive, tmp_path):
    items = [read_media(photo(tmp_path / "n" / "a.jpg", "2026-12-10 18:00:00"))] * 1
    base = items[0]
    many = []
    for n in range(3000):
        media = type(base)(tmp_path / "n" / f"{n}.jpg", 1, base.modified, base.read_date + timedelta(seconds=n), "camera")
        many.append(media)
    began = datetime.now()
    planned = plan_event(archive.event_path(TITLE, DAY), TITLE, DAY, None, many)
    in_steps(planned)
    assert planned[-1].target.name.endswith("_3000.jpg") and planned[0].target.name.endswith("_0001.jpg")
    assert datetime.now() - began < timedelta(seconds=10)
