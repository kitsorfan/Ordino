<div align="center">

<img src="docs/icon.png" width="96" alt="">

# Ordino

**Sort photos into events, in a tidy archive.**

Drop in a folder of photos. They come back as suggested events, you give each a name, and they go where they belong.<br>
Free and open source, for Windows and Linux, in English and Greek.

<img src="docs/screenshot.png" width="880" alt="Ordino with new photos grouped into suggested events, and one of them being named">

</div>

## What it does

```
2026/
  12-Δεκέμβριος/
    2026-12-10-Γενέθλια Οδυσσέα/
      2026-12-10_Γενέθλια_Οδυσσέα_001.jpg
      2026-12-10_Γενέθλια_Οδυσσέα_002.jpg
    2026-12-27_30-Ταξίδι στην Τροία/
      2026-12-27_Ταξίδι_στην_Τροία_001.jpg
      Το ηλιοβασίλεμα.jpg                             a photo with a name of its own
      Προετοιμασία/                                   a subfolder of the event
        2026-12-26_Προετοιμασία_001.jpg
```

An archive has a folder for each year, month and event. Ordino keeps to the folders that are there, however they're spelled, and new month folders follow the archive's language.

### Sort new photos

0. **Set the folders, once:** the temp folder, where new photos wait, and the archives they go to, such as one for the family and one for the club. Each has a name and a colour.
1. **Read the temp folder**, or drop another from a camera, a phone or a shared album.
2. **Look at the suggested events.** A subfolder with a name, such as “Διακοπές στην Ιθάκη”, is one event. Other photos are grouped by the gaps between them. Split, join, or drag photos from one to another. Double-click a photo, or press Space, to see it large, and go to the others with the arrow keys. Rest the mouse on a video, and it plays there without sound. A photo that isn't worth keeping goes to the recycle bin with Shift+Delete.
3. **Choose its archive and name it**, or pick an event from that month that's in the archive already. Type a word or two, and the list shows the events with that name. The calendar marks the days that have events. Its photos are numbered again, all together, in the order they were taken.
   What comes around every year, such as a birthday, has its name ready: one click, and it's called what it was then.
   Photos for more than one place, such as a wedding for the couple's archive and the family's, get a copy in each: **Here and elsewhere…**, then the other archive, then **Also to…**.
4. **Check every new name, one archive at a time, and apply.** Move the files, or copy them and keep the originals.

You don't have to finish in one go. Close Ordino, and the events you chose, the names you gave and the dates you corrected are there the next time.

### Events of many days

A renovation or a trip comes in as a suggestion for each day. Hold Ctrl and choose the ones that belong together, or tick **Several days**, set the last one, and let Ordino choose those between. They become one event, such as `2026-08-01_13-Ανακαίνιση κουζίνας`, and each photo's name has its own day.

When more photos come later, pick the event again: its folder gets the new days too, and its photos are numbered again. You can also leave the folder's name as it is.

### Change an event

More photos can show that an event was something else. Pick it for them, tick **Change this event**, and give it its new name or dates. To change one without new photos, press **Open an event…**: its photos come back to the list, where you can rename the event, correct dates, add photos, or move some to another event. Its folder and photos are renamed to match, once you check and apply.

**Subfolders** are for the parts of an event, such as “Preparation” in “My wedding”. Press **+ Subfolder** and type one, or select some of the event's photos and press **Subfolder…**. They have no dates of their own, and the days of their photos don't change the event's.

**Names** are for the photos you want to remember. Select one and press **Name…** or F2. It's called just that, such as `Ο πρώτος χορός.jpg`, and keeps its name when the others are numbered again. An empty name brings back the number.

### Duplicates

New photos that an archive has already, whatever they're called, are listed by the event that has them, such as “Γενέθλια Οδυσσέα, already in Family”. **See the other copy** shows it there. An event that has some of them says so when you choose where the rest go, as they're probably for it too.

When you apply, they go to the archive's folder for review, in a folder with their event's name, together with their edits (`.xmp`, `.aae`). To put them in another event as well, press **Sort them anyway**.

### Wrong dates

A date comes from the camera, or from the file's name. The file's own date is only a hint, as copying changes it. A date is marked when it's missing, in the future, too old, 1 January from a clock that started again, or at odds with the file's name.

**Correct dates** asks when one photo was really taken, and can move all the photos from that camera by as much. The photos themselves are never edited: the archive remembers the corrected dates.

### Tidy up

Choose a year, and Ordino proposes what to change: folders to rename, files that are there twice, photos outside any event, and photos from another month. Those within 2 hours of midnight are only mentioned, as the event probably ran late. It reads dates in names such as `27_30-12 Ταξίδι`, `Εκδρομή στις 9-5-2012` and `Πάρτι-Κυριακή 9 Φεβρουαρίου 2014`, and otherwise looks at the photos. What's sure is ticked, and the rest waits for you.

When a photo is in two events, that may be on purpose, so nothing happens until you choose: **Keep both**, or keep it **only in** one of them. If you tick it without choosing, it stays in the event of its day.

## Is it safe?

- You see every old and new name before anything happens.
- Nothing is overwritten, and no photo is deleted. Those you put in the recycle bin yourself can be put back from there, and on a disk without one, such as a memory card, they stay where they are. Duplicates go to a folder for review, and only while the other copy is still there.
- Between disks, each file is copied and compared before the original is removed.
- A photo that was moved or changed while Ordino was closed is left out of the work that comes back.
- **History** undoes whole batches, even one cut short by a power cut. It's kept in the archive, in `.ordino`, so it goes where the archive goes.

Keep a backup anyway. If you sync the archive with a program such as FreeFileSync, turn on its detection of moved files before renaming a lot.

## Run it from source

```
python -m venv .venv
.venv/bin/python -m pip install -r requirements.txt pytest     # Windows: .venv\Scripts\python
.venv/bin/python -m ordino
.venv/bin/python -m pytest
.venv/bin/python build.py                                      # the installer and packages, in dist/
```

Releases are made by pushing a tag such as `v1.0.0`: see [release.yml](.github/workflows/release.yml). Run `python .github/scripts/new_signing_key.py` once before that, so that the app can install its own updates.

## License

[MIT](LICENSE). The downloads include other software, under its own licenses: see [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).
