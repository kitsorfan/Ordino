import os
from datetime import datetime, timedelta, timezone

import pytest

from ordino import dates, grouping
from ordino.dates import CAMERA, FILENAME, read_media

from .helpers import photo, video

NOW = datetime(2026, 12, 27, 12)


@pytest.mark.parametrize(
    "name, expected",
    [
        ("IMG_20260115_101112.jpg", datetime(2026, 1, 15, 10, 11, 12)),
        ("VID20200705101112.mp4", datetime(2020, 7, 5, 10, 11, 12)),
        ("WP_20170514_10_11_12_Pro_LI.jpg", datetime(2017, 5, 14, 10, 11, 12)),
        ("IMG-20230501-WA0007.jpg", datetime(2023, 5, 1)),
        ("WhatsApp Image 2023-05-01 at 10.11.12.jpeg", datetime(2023, 5, 1, 10, 11, 12)),
        ("P70614-101112.jpg", datetime(2017, 6, 14, 10, 11, 12)),
        ("20160917_101112.jpg", datetime(2016, 9, 17, 10, 11, 12)),
        ("IMG_4321.JPG", None),
        ("0-02-05-4e1cab270d5f38b6112fe38a20f21947ca13dc845a618bdd364e2006bc6b1342_d6.jpg", None),
        ("20261399_1.jpg", None),
    ],
)
def test_dates_in_names(name, expected):
    assert dates.name_datetime(name) == expected


def test_a_photos_own_date_comes_first(tmp_path):
    media = read_media(photo(tmp_path / "IMG_1.jpg", "2026-12-10 18:00:00"), NOW)
    assert (media.taken, media.source, media.camera) == (datetime(2026, 12, 10, 18), CAMERA, "Canon")
    assert not media.doubtful


def test_the_files_date_is_never_taken_for_the_photos(tmp_path):
    media = read_media(photo(tmp_path / "IMG_1.jpg", None, modified="2026-12-10 18:00:00"), NOW)
    assert media.taken is None and media.doubts == {dates.NO_DATE}


def test_a_damaged_photo_has_no_date(tmp_path):
    (tmp_path / "bad.jpg").write_bytes(b"not a photo")
    assert read_media(tmp_path / "bad.jpg", NOW).doubts == {dates.NO_DATE}


def test_doubts(tmp_path):
    assert dates.FUTURE in read_media(photo(tmp_path / "a.jpg", "2030-01-01 10:00:00"), NOW).doubts
    assert dates.TOO_OLD in read_media(photo(tmp_path / "b.jpg", "1980-01-01 10:00:00"), NOW).doubts
    clash = read_media(photo(tmp_path / "IMG_20261210_180000.jpg", "2007-03-05 10:00:00"), NOW)
    assert dates.CONFLICT in clash.doubts
    older = read_media(photo(tmp_path / "c.jpg", "2026-12-10 10:00:00", modified="2026-11-01 10:00:00"), NOW)
    assert dates.EARLIER_FILE in older.doubts


def test_a_clock_that_started_again(tmp_path):
    reset = photo(tmp_path / "a.jpg", "2007-01-01 00:03:00", "NIKON", modified="2014-05-11 10:00:00")
    items = [read_media(reset, NOW), read_media(photo(tmp_path / "b.jpg", "2014-05-11 10:00:00"), NOW)]
    dates.doubt_together(items)
    assert dates.RESET in items[0].doubts and items[0].usable_date is None
    assert not items[1].doubts


def test_a_new_years_party_is_not_a_clock_that_started_again(tmp_path):
    items = [
        read_media(photo(tmp_path / "a.jpg", "2025-12-31 23:50:00", modified="2026-02-01 10:00:00"), NOW),
        read_media(photo(tmp_path / "b.jpg", "2026-01-01 00:10:00", modified="2026-02-01 10:00:00"), NOW),
    ]
    dates.doubt_together(items)
    assert not items[1].doubts


def test_one_camera_years_from_the_others(tmp_path):
    items = [read_media(photo(tmp_path / f"{n}.jpg", f"2026-12-10 18:0{n}:00"), NOW) for n in range(5)]
    items.append(read_media(photo(tmp_path / "x.jpg", "2019-03-05 10:00:00", "Old", "2026-12-10 20:00:00"), NOW))
    dates.doubt_together(items)
    assert items[-1].doubts == {dates.ODD}


def test_a_videos_clock_is_in_utc(tmp_path):
    when = datetime(2026, 7, 10, 18, 30, tzinfo=timezone.utc)
    media = read_media(video(tmp_path / "a.mp4", when), NOW)
    assert media.taken == when.astimezone().replace(tzinfo=None) and media.source == CAMERA


def test_a_video_from_a_camera_that_writes_local_time(tmp_path):
    clock = datetime(2026, 7, 10, 18, 30)
    path = video(tmp_path / "a.mp4", clock, modified=clock.timestamp())
    assert read_media(path, NOW).taken == clock


def test_a_videos_name_beats_its_clock(tmp_path):
    path = video(tmp_path / "VID20260710213000.mp4", datetime(2026, 7, 10, 18, 31, tzinfo=timezone.utc))
    media = read_media(path, NOW)
    assert (media.taken, media.source) == (datetime(2026, 7, 10, 21, 30), FILENAME)


def test_avi(tmp_path):
    path = tmp_path / "a.avi"
    path.write_bytes(b"RIFF\0\0\0\0AVI LIST\0\0\0\0hdrlIDIT\x1a\0\0\0Sun Dec 04 19:20:21 2011\n\0")
    assert read_media(path, NOW).taken == datetime(2011, 12, 4, 19, 20, 21)


def make(tmp_path, *times):
    return [read_media(photo(tmp_path / f"IMG_{n}.jpg", when), NOW) for n, when in enumerate(times)]


def test_groups_split_at_long_gaps(tmp_path):
    items = make(tmp_path, "2026-12-10 23:50:00", "2026-12-11 01:00:00", "2026-12-12 10:00:00", "2026-12-10 18:00:00", None)
    groups = grouping.suggest(items)
    assert [[m.path.name for m in g.items] for g in groups] == [
        ["IMG_3.jpg", "IMG_0.jpg", "IMG_1.jpg"],
        ["IMG_2.jpg"],
        ["IMG_4.jpg"],
    ]
    assert groups[0].days == (datetime(2026, 12, 10).date(),) * 2  # after midnight is still the same evening
    assert not groups[-1].dated


def test_corrected_files_join_the_group_they_belong_in(tmp_path):
    items = make(tmp_path, "2026-12-10 18:00:00", "2026-12-10 19:00:00", None)
    groups = grouping.suggest(items)
    items[2].fixed = datetime(2026, 12, 10, 18, 30)
    groups = grouping.put_back(groups, [items[2]])
    assert [[m.path.name for m in g.items] for g in groups] == [["IMG_0.jpg", "IMG_2.jpg", "IMG_1.jpg"]]
    items[2].fixed += timedelta(days=40)
    assert len(grouping.put_back(groups, [items[2]])) == 2


def test_natural_order():
    assert sorted(["IMG_10", "IMG_9", "a1"], key=grouping.natural_key) == ["a1", "IMG_9", "IMG_10"]


def test_long_paths(tmp_path):
    folder = tmp_path
    while len(str(folder)) < 280:
        folder = folder / "Φάκελος με μεγάλο όνομα"
        os.mkdir(dates.sys_path(folder))
    source = photo(tmp_path / "a.jpg", "2026-12-10 18:00:00")
    os.rename(source, dates.sys_path(folder / "a.jpg"))
    assert read_media(folder / "a.jpg", NOW).taken == datetime(2026, 12, 10, 18)
