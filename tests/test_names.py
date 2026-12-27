from datetime import date
from pathlib import Path

import pytest

from ordino import names


def folder_for(name, year, month):
    parsed = names.parse_event(name, year, month)
    return names.event_folder(parsed.title, parsed.start, parsed.end) if parsed.start else None


def test_names_as_asked_for():
    day = date(2026, 12, 10)
    assert names.month_folder(12) == "12-Δεκέμβριος"
    assert names.event_folder("Γενέθλια Οδυσσέα", day) == "2026-12-10-Γενέθλια Οδυσσέα"
    assert names.file_stem("Γενέθλια Οδυσσέα", day, 1) == "2026-12-10_Γενέθλια_Οδυσσέα_001"


@pytest.mark.parametrize(
    "end, expected",
    [
        (date(2026, 12, 27), "2026-12-27-Ταξίδι"),
        (date(2026, 12, 30), "2026-12-27_30-Ταξίδι"),
        (date(2027, 1, 2), "2026-12-27_2027-01-02-Ταξίδι"),
    ],
)
def test_ranges_can_be_read_back(end, expected):
    start = date(2026, 12, 27)
    assert names.event_folder("Ταξίδι", start, end) == expected
    parsed = names.parse_event(expected, 2026, 12)
    assert (parsed.title, parsed.start, parsed.end or start, parsed.tidy) == ("Ταξίδι", start, end, True)


def test_range_over_two_months():
    name = names.event_folder("Κατασκήνωση", date(2019, 6, 21), date(2019, 7, 4))
    assert name == "2019-06-21_07-04-Κατασκήνωση"
    assert names.parse_event(name).end == date(2019, 7, 4)


# Names as people write them by hand, all invented, and what they should become.
BY_HAND = [
    ("6-2 Χιόνια στο βουνό", 2013, 2, "2013-02-06-Χιόνια στο βουνό"),
    ("12-4 (Παρασκευή) Συναυλία", 2019, 4, "2019-04-12-Συναυλία"),
    ("5-6 Ο χαρταετός πέταξε  (Πέμπτη)", 2014, 6, "2014-06-05-Ο χαρταετός πέταξε"),
    ("16_18-7 (Κυριακή-Τρίτη)Ταξίδι στην Ιθάκη", 2017, 7, "2017-07-16_18-Ταξίδι στην Ιθάκη"),
    ("14_27 Νησί", 2021, 7, "2021-07-14_27-Νησί"),
    ("4-10 ως 7-10 Στην κατασκήνωση", 2019, 10, "2019-10-04_07-Στην κατασκήνωση"),
    ("21-6 με 4-7 Κατασκήνωση", 2019, 6, "2019-06-21_07-04-Κατασκήνωση"),
    ("8-2-2023 Κοπή πίτας", 2023, 2, "2023-02-08-Κοπή πίτας"),
    ("2022-05-07 Βραδιά με παιχνίδια", 2022, 5, "2022-05-07-Βραδιά με παιχνίδια"),
    ("13_18-11 Νοεμβρίου Εκδρομή", 2018, 11, "2018-11-13_18-Εκδρομή"),
    ("Εκδρομή στο δάσος με τις βελανιδιές στις 9-5-2012", 2012, 5, "2012-05-09-Εκδρομή στο δάσος με τις βελανιδιές"),
    ("Εκδρομή στη λίμνη 24-4-12", 2012, 4, "2012-04-24-Εκδρομή στη λίμνη"),
    ("10α Γενέθλια-17-3-2015", 2015, 3, "2015-03-17-10α Γενέθλια"),
    ("5α Γενέθλια Περσέα-14 Ιουνίου 2015", 2015, 6, "2015-06-14-5α Γενέθλια Περσέα"),
    ("Πάρτι-Κυριακή 9 Φεβρουαρίου 2014", 2014, 2, "2014-02-09-Πάρτι"),
    ("Βάψιμο αυγών την μεγάλη Τρίτη 10 Απριλίου 2012", 2012, 4, "2012-04-10-Βάψιμο αυγών"),
    ("Στολισμός Πλατείας 2017-(Σάββατο 9 Δεκεμβρίου)", 2017, 12, "2017-12-09-Στολισμός Πλατείας 2017"),
    ("Καθαρά Δευτέρα 3 Μαρτίου", 2014, 3, "2014-03-03-Καθαρά Δευτέρα"),
    ("Γιορτή 1ης Μαΐου στην Πλατεία Παρασκευή 29 Απριλίου 2016", 2016, 4, "2016-04-29-Γιορτή 1ης Μαΐου στην Πλατεία"),
    ("Εκδρομή στην Τροία στις (13-15 Μαΐου 2011)", 2011, 5, "2011-05-13_15-Εκδρομή στην Τροία"),
    ("Στο εξοχικό από 17 εώς 24 Ιουλίου", 2014, 7, "2014-07-17_24-Στο εξοχικό"),
    ("Στην Ιθάκη-Από 6 Αυγούστου εώς 19 Αυγουστού", 2012, 8, "2012-08-06_19-Στην Ιθάκη"),
    ("Στο νησί Κυριακή 19 Ιουλίου εώς Τρίτη 21 Ιουλίου", 2015, 7, "2015-07-19_21-Στο νησί"),
    ("11 Ιουλίου 2012 στο Luna Park", 2012, 7, "2012-07-11-Στο Luna Park"),
    ("Σάββατο 16 Ιουνίου 2012 συναυλία", 2012, 6, "2012-06-16-Συναυλία"),
]


@pytest.mark.parametrize("name, year, month, expected", BY_HAND, ids=[row[0] for row in BY_HAND])
def test_names_made_by_hand(name, year, month, expected):
    assert names.parse_event(name, year, month).sure
    assert folder_for(name, year, month) == expected


def test_a_holidays_name_is_only_a_guess():
    parsed = names.parse_event("Παρέλαση 25ης Μαρτίου 2009", 2009, 3)
    assert (parsed.title, parsed.start, parsed.sure) == ("Παρέλαση 25ης Μαρτίου 2009", date(2009, 3, 25), False)


@pytest.mark.parametrize("name", ["Χριστούγεννα 2009", "2ο Φεστιβάλ Κιθάρας 2017", "40α Γενέθλια Οδυσσέα", "31-2 Λάθος"])
def test_no_date(name):
    assert names.parse_event(name, 2018, 2).start is None


def test_months():
    assert names.month_of_folder("8-Αυγούστου") == 8
    assert names.month_of_folder("05-May") == 5
    assert names.month_of_folder("5-Ιούνιος") is None
    assert names.month_of_folder("02-Απόκριες 2003") is None


def test_clean_leaves_only_what_both_systems_allow():
    assert names.clean('  Βάφτιση: Άλφα/Βήτα "2026"? . ') == "Βάφτιση. Άλφα-Βήτα '2026'"
    assert names.clean("CON") == "CON_"
    assert names.clean("Μάϊος") == "Μάϊος"  # accents typed separately become one letter


def test_long_names_fit():
    title = "Επίσκεψη " + "στο Φανταστικό Μουσείο Παλιών Πραγμάτων " * 6
    folder = names.event_folder(title, date(2017, 3, 15))
    assert len(folder.encode()) <= 240
    limit = names.title_limit(200)
    stem = names.file_stem(title, date(2017, 3, 15), 12, limit=limit)
    assert len(str(Path("x" * 200) / f"{stem}.jpeg")) <= names.MAX_PATH
    assert stem.endswith("_012")
    assert len((names.file_stem(title, date(2017, 3, 15), 1) + ".jpeg").encode()) < 255


def test_file_number():
    assert names.file_number("2026-12-10_Γενέθλια_Οδυσσέα_012", "Γενέθλια Οδυσσέα") == 12
    assert names.file_number("Αυτοκίνητα_007", "Αυτοκίνητα") == 7
    assert names.file_number("IMG_0012", "Γενέθλια Οδυσσέα") is None
    assert names.file_number("2026-12-10_Γενέθλια_Κίρκης_012", "Γενέθλια Οδυσσέα") is None


def test_copies():
    assert names.looks_like_a_copy("Εκδρομή - Copy")
    assert names.looks_like_a_copy("Αντίγραφο από Sunset.jpg")
    assert names.looks_like_a_copy("FILE0031 - Αντίγραφο.JPG")
    assert not names.looks_like_a_copy("Κατασκήνωση (Αίαντας)")


def test_names_with_the_month_first():
    names_there = ["10-31 Παρέλαση", "4-20 Εκδρομή", "10-5 Εκδρομή"]
    assert names.month_first(names_there) and not names.month_first(["31-10 Α", "20-4 Β", "4-20 Γ"])
    assert names.parse_event("10-31 Παρέλαση", 2021).start == date(2021, 10, 31)
    assert names.parse_event("10-5 Εκδρομή", 2019).start == date(2019, 5, 10)
    assert names.parse_event("10-5 Εκδρομή", 2019, None, True).start == date(2019, 10, 5)
    assert names.parse_event("10-5 Εκδρομή", 2019, 5, True).start == date(2019, 5, 10)  # the month's folder decides
    game = names.parse_event("10_7 Αγώνας Βόλεϊ", 2021, 10)
    assert (game.start, game.end, game.title) == (date(2021, 10, 7), None, "Αγώνας Βόλεϊ")


def test_days_before_the_months_name():
    found = names.parse_event("1-6 Δεκεμβρίου Σεμινάριο στην Τροία", 2025, 12)
    assert (found.start, found.end) == (date(2025, 12, 1), date(2025, 12, 6))
