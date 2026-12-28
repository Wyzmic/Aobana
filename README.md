<p align="center">
  <img src="static/aobana.svg" alt="" width="112">
</p>

<h1 align="center">露草 Aobana</h1>

<p align="center"><b>Japanese example sentences from the subtitles, e-books, manga, audiobooks and text files you own.</b></p>

<p align="center">
  <a href="https://github.com/Wyzmic/Aobana/releases/latest"><img src="https://img.shields.io/github/v/release/Wyzmic/Aobana" alt="Release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-GPL--3.0-blue" alt="License: GPL-3.0"></a>
</p>

<p align="center">English | <a href="README.ja.md">日本語</a></p>

---

Aobana (露草, *あおばな*) is an offline search engine for Japanese example sentences, built from
the subtitle files, e-books, manga, audiobooks and text files you own. Everything runs on your own
computer and no library text is sent to the internet. Update checks ask GitHub whether a newer
version exists, and offer the release page, or download an update when you choose to update.

![Aobana's search page: 会員 in every medium, with furigana and the known words in each sentence, in the Night theme](assets/search.en.png)

## Features
- **Your own library**: subtitles (`.srt`, `.ass`, `.ssa`), e-books (`.epub`) and manga (`.mokuro`), each indexed from one or more folders you choose; turn off what you don't use. From an `.ass` or `.ssa`, only the Japanese dialogue is read, with its furigana. A `.mokuro` file is what [mokuro](https://github.com/kha-white/mokuro) writes when it runs OCR on manga pages; the images are not needed.
- **Audiobooks**: a subtitle timed to an audiobook (`.srt`) is searched sentence by sentence. With the audio file of the same name anywhere in the audiobooks folder (`.m4b`, `.mp3` and others), or the only audio file beside the only subtitle in a folder, ▶ on a result plays from that sentence, and **Copy audio** puts its audio on an Anki card. **Pause between sentences** can stop the audio for a time you set after each sentence. **Match**, under **Audio for books** in the Library tab, finds which audiobook reads which book, and a matched book then plays its audiobook in the Media tab, Reading mode and Saved. Audiobooks are off until you turn them on in the Settings tab. Copying audio, the pause and exports with audio need [ffmpeg](https://ffmpeg.org/download.html) installed; playing does not.
- **Custom**: your own `.txt` and Markdown (`.md`) files, such as notes or a Notion export, searched and read like the other media. It is off until you turn it on in the Settings tab.
- **Search that understands Japanese**: `食べる` also finds 食べた and 食べて, and the reading `たべる` works too. Join a word and its reading to find only that reading: `好く＝すく`. A word is also found written another way (沢田 finds 澤田, 飲む finds 呑んだ), and `*` searches inside words: `*憬*` finds 憧憬. Exact matches, and excluding a word with `-`.
- **Known words and i+1**: load the words you already know under **Data → Known words** in the Settings tab: a list with one word per line, an Anki export, a Jiten or Migaku export, or your Anki decks through Aobana Reibun 1.2 or later. Then **i+1 first** puts the sentences with one word you don't know on top, and **i+1** shows just them: the word you searched, or another word if you already know that one. **i+0**, **i+2** and **i+3** show the sentences with none, two or three. With any of these picked, the words you don't know are underlined. Each result shows how many of its words you know. The Media list sorts by **Easiest** or **Hardest**, with the share of each work's words you know.
- **Furigana**: readings above Japanese text, from the author's own ruby where the book has it. One press turns it off.
- **Context**: open the lines around any sentence, or open it in the Media tab and read the whole episode or chapter in order. The Media tab's **Content** searches the lines of every work it lists, and **Titles** finds the works and the episodes, chapters and files inside them by name, the match in bold. **Open folder** shows where a file is on your computer.
- **Reading mode**: open any show, book or manga in the Media tab, or a folder of Custom `.txt` and `.md` files, to read from the original file (`.srt`, `.ass`, `.ssa`, `.epub`, `.mokuro`, `.txt`, `.md`). Vertical or horizontal text, by page or scrolling, with furigana, themes, bookmarks, notes you can copy as plain text or Markdown, and automatically saved reading progress per work; manga shows the page images with the OCR text on top, one page at a time or as a vertical strip; an audiobook reads chapter by chapter, with ▶ before each sentence.
- **Copy for Anki**: copy any sentence with its furigana and the searched word in bold, ready to paste into a card.
- **Saved, sorting and filters**: the Saved tab keeps your favorite sentences, each with a note if you like, the works to continue reading and your reading notes, and exports them, with the lines around each if you like, as text or as one page with the audio; sort results by recommended, chronological, latest first, easiest, hardest, longest, shortest or random; search one media type or all of them, or inside a single title.
- **Japanese and English UI**, five themes that can follow your device's light or dark mode, eleven accent colors or your device's own, keyboard shortcuts.

## Anki add-on: Aobana Reibun
[Aobana Reibun](https://ankiweb.net/shared/info/1429349152) fills your Anki cards with Japanese example sentences. With Aobana it picks them from your own subtitles, books, manga, audiobooks and Custom files, with furigana, the title they come from, the lines around them, for manga the page's image and for an audiobook the sentence's audio; it also takes sentences with screenshots and audio from Nadeshiko and Immersion Kit. It backfills a whole deck at once, or the card you are reviewing with one hotkey.

To install it, open **Tools → Add-ons** in Anki, press **Get Add-ons...** and enter the code **1429349152**. Its source and guide: [Wyzmic/Aobana-Reibun](https://github.com/Wyzmic/Aobana-Reibun).

## Screenshots
The menu of the search box, over a search of subtitles: words that start with 明 (**Contains**), leaving out lines with 明日 (**Exclude**), in the Paper theme with the gold accent color:

![The search box's menu with Contains and Exclude on, in the Paper theme with the gold accent color](assets/search-menu.en.png)

辛い searched by its reading からい, not つらい, leaving out からくも: found in kanji and kana and in any of its forms, with **i+1** showing only sentences with one word you don't know, in the Haze theme with the gray accent color:

![Search results for 辛い read からい with i+1, in the Haze theme with the gray accent color](assets/search-reading.en.png)

確信 with **i+1** and **Only lines with audio** (♪), the audio player open at the bottom, in the Night theme with the green accent color:

![Search results for 確信 with audio and the audio player open, in the Night theme with the green accent color](assets/search-audio.en.png)

The Media tab: a show's episodes by season, one opened to read its lines in order, in the Paper theme with the gold accent color:

![The Media tab with an episode open, in the Paper theme with the gold accent color](assets/media.en.png)

Reading mode: a book read from the original EPUB in vertical text, paginated, in the Sepia theme:

![Reading mode with a vertical book open, in the Sepia theme](assets/reader.en.png)

## Install (Windows 10 / 11, 64-bit)
1. Download `Aobana-Setup-<version>.exe` from the [latest release](https://github.com/Wyzmic/Aobana/releases/latest) and run it. It is not code-signed, so Windows SmartScreen may say *"Windows protected your PC"*: click **More info**, then **Run anyway**.
2. Follow the setup. Python and everything else are included, so nothing needs to be installed first, and it works offline.
3. Start **Aobana**. It opens in your browser at `http://127.0.0.1:5000/`, and the first time asks which media you use and where their folders go. Aobana runs in a small console window, minimized; to quit, see [Quitting](#quitting).

Your library goes in `Documents\Aobana\Subtitles`, `Documents\Aobana\Books`, `Documents\Aobana\Manga`, `Documents\Aobana\Audiobooks` and `Documents\Aobana\Custom` unless you choose other folders at the first start, and the databases and settings in `%LOCALAPPDATA%\Aobana`. You can change the folders in the Settings tab. To uninstall, open **Settings → Apps** in Windows: the uninstaller asks which of these to delete along with the program (your reading places, bookmarks and notes are a choice of their own), and never deletes a folder you chose yourself.

## Install (macOS, Apple Silicon)
1. Download `Aobana-<version>-macos-arm64.dmg` from the [latest release](https://github.com/Wyzmic/Aobana/releases/latest), open it, and drag **Aobana** into **Applications**.
2. Open Aobana. It is not signed by Apple, so the first time macOS refuses to open it, with only **Done** and **Move to Trash**: click **Done**, open **System Settings → Privacy & Security**, scroll down, and click **Open Anyway** next to Aobana. (Or, in Terminal: `xattr -dr com.apple.quarantine /Applications/Aobana.app`.)
3. Aobana's icon appears in the Dock, and the page opens in your browser at `http://127.0.0.1:5005/` (not 5000, which macOS's AirPlay Receiver uses). To quit, see [Quitting](#quitting).

Your library goes in `Documents/Aobana/Subtitles`, `Documents/Aobana/Books`, `Documents/Aobana/Manga`, `Documents/Aobana/Audiobooks` and `Documents/Aobana/Custom` unless you choose other folders at the first start, and the databases and settings in `~/Library/Application Support/Aobana`. You can change the folders in the Settings tab. To uninstall, drag **Aobana** from Applications to the Trash. That removes only the program: your library folders and `~/Library/Application Support/Aobana` stay, for you to delete if you no longer want them (in Finder, **Go → Go to Folder** opens that folder). Intel Macs: run from source.

## Install (Linux, x86-64)
Two downloads on the [latest release](https://github.com/Wyzmic/Aobana/releases/latest), the same app in each, built and tested on Ubuntu 22.04 and 24.04 and Fedora.
- **`Aobana-<version>-linux-x86_64.tar.gz`** (recommended): unpack it and run `./install.sh` in the unpacked folder. That adds **Aobana** to your applications menu and an `aobana` command. To update, press **Update automatically** on the page when a new version is out, or run the new version's `install.sh`. `~/.local/share/aobana-app/uninstall.sh` removes it.
- **`Aobana-<version>-x86_64.AppImage`**: one file, nothing installed. Make it executable (`chmod +x`) and run it. If it says FUSE is missing, run it with `--appimage-extract-and-run`.

Started from the applications menu, Aobana runs in a window of its own, minimized at first, and opens in your browser at `http://127.0.0.1:5000/`. Typed in a terminal, `aobana` runs right there. To quit, see [Quitting](#quitting). Your library goes in `Aobana/Subtitles`, `Aobana/Books`, `Aobana/Manga`, `Aobana/Audiobooks` and `Aobana/Custom` in your Documents folder (`~/Documents`, or the one your desktop names in its language, such as `~/ドキュメント`) unless you choose other folders at the first start, and the databases and settings in `~/.local/share/aobana`. Uninstalling removes only the program, its menu entry and the `aobana` command: your library folders and `~/.local/share/aobana` stay.

## Quitting
Press the **✕** at the right of the top bar:
- **Quit Aobana** stops Aobana and closes its window. A tab you have used stays open, because browsers let a page close only a tab nothing was done in; it says Aobana has quit, and opens Search the next time you start Aobana.
- **Quit and keep tabs** stops Aobana and leaves its tabs as they are. The next start picks them up at the same page instead of opening a new tab.

While an index, a library check or a match is running, Aobana does not quit: stop it first. Closing the console window (Windows) or Aobana's window (macOS, Linux) quits too; Aobana's window asks first while one of these runs. To see the window, set **Console window** (**Aobana window** on macOS and Linux) to **Shown** under **General → Appearance** in the Settings tab. On macOS, right-click the icon in the Dock and choose **Show Log** to see it at once.

## Usage
1. **Add files.** Give each show its own folder inside the subtitles folder: the folder's name becomes the show's name. A subtitle file placed directly in the subtitles folder is read as a show of its own, named after the file. Books can go anywhere in the books folder. Give each manga series its own folder inside the manga folder, one `.mokuro` file per volume. Audiobook subtitles (`.srt`) go in the audiobooks folder, paired by name with their audio files (beside them or in an audio folder). Your own `.txt` and `.md` files go in the Custom folder; a folder inside it is a category, named after the folder.
   ```
   Subtitles folder/
   ├─ Show A/
   │   ├─ Show A S01E01.srt
   │   └─ Show A S01E02.srt
   └─ Show B/
       └─ Season 1/
           └─ Show B 第01話.srt

   Books folder/
   └─ [Author] Title.epub

   Manga folder/
   └─ Series A/
       ├─ Series A 01.mokuro
       └─ Series A 02.mokuro

   Audiobooks folder/
   └─ Book A/
       ├─ Book A 01.srt
       └─ Book A 01.m4b

   Custom folder/
   └─ Lyrics/
       ├─ Song A.txt
       └─ Notes.md
   ```
2. **Build the index.** Press **Index library** in the Library tab. Before a run that adds files, Aobana estimates how big the index will get and how long it will take, and asks first if the databases would pass 10 GB. Later runs only read files that changed. While it runs you can see what it is doing, and **Stop** keeps everything finished so far. With **Stay awake during long tasks** on, under **Advanced** in the Settings tab, the computer or phone does not go to sleep until it finishes.

   **Check library**, in the same tab, lists copies of the same episode or book with one recommended to keep, files that aren't in Japanese, subtitles that aren't UTF-8 (which it can convert, keeping the original as a backup), and files that can't be read, with the reason. Nothing changes until you tick what to leave out and press the save button; no file is moved or deleted, and anything left out can be put back. **Add to next index** marks files to be read again at the next **Index library**.
3. **Search.** A search keeps running when you switch tabs.

In the Media tab, **← All media** and the browser's Back button bring back the list and your place in it. Seasons, OVAs, specials and films are grouped when their folder or file names say so. Pressing the active tab at the top scrolls back up, and **Q** jumps to the search box. Subtitles can be UTF-8, UTF-16, Shift-JIS, EUC-JP or ISO-2022-JP.

The Guide tab explains the rest.

## Reading mode
- **Open it**: on a show, book, manga or audiobook page in the Media tab, or on a Custom folder or file of `.txt` and `.md`, press **Reading mode**, or press **Open in Reading mode** on a search result to open the work at that sentence. **Continue reading** in the Saved tab takes you back to where you stopped. **Search this work** (**Q**, **Ctrl+F**, or **⌘F** on a Mac) lists the work's sentences that have a word.
- **What it reads**: the original file (`.srt`, `.ass`, `.ssa`, `.epub`, `.mokuro`, `.txt`, `.md`). A work must be indexed first; an audiobook is read from its index. If its file has moved or can't be read, the indexed text is shown instead, with a notice.
- **Display**: vertical or horizontal text, by page or scrolling, with font, size, line height, the text's width and height, side and top-and-bottom margins, furigana and theme. Subtitles, books, manga, audiobooks and Custom each keep their own settings, changed in the reader (**S**) or under **Reading mode** in the Settings tab. In vertical subtitles, manga shown as text, audiobooks and Custom files, short numbers and abbreviations stand upright, as in Japanese books; a book shown from its own file keeps that file's layout.
- **Turning pages**: ← and → (or A and D) follow the text direction; Space and Page Down go forward. In an audiobook or a book matched with one, Space plays and pauses, and while its player is open ← and → go to the sentence before or after. You can also press the edges of the screen, scroll the mouse wheel, or swipe on a touch screen. **T** opens the contents. Press **?** to see every shortcut.
- **Bookmarks and notes**: **B** adds a bookmark at your place, up to 100 per work. **N** writes a note there, quoting the text you selected. Copy notes and text with or without furigana, as plain text or Markdown. The works you read and their notes are listed in the Saved tab, and **Data** in the Settings tab exports and imports them.

## Android (Termux)
Aobana runs on an Android phone and opens in your browser there, so a pop-up dictionary such as Yomitan works on it in Firefox and Edge. It needs about 1.5 GB free, and Termux and Termux:Widget from the same store, Google Play or [F-Droid](https://f-droid.org/packages/com.termux/): builds from different stores cannot work together.

1. **Install**: paste this into Termux, and allow storage access when asked:
   ```bash
   curl -fsSL https://raw.githubusercontent.com/Wyzmic/Aobana/main/termux/install.sh | bash
   ```
   It sets up a small Ubuntu inside Termux (the Sudachi analyzer has no Android build), installs Python and the pinned packages there, puts the files Aobana runs from (nothing else) in `/storage/emulated/0/Aobana`, and adds an **Aobana** shortcut for the Termux:Widget widget. Run the same command again to update; from 1.9 on, when a new version is out, the page offers **Update now**, which does that for you and reloads. On an older version, run the command yourself.
2. **Add your library** to that folder: copy `subs.db`, `epub.db`, `manga.db`, `audio.db` and `custom.db` into its `data/db` folder from a computer where Aobana has indexed it (fastest, and identical results), or put files in `content/Subtitles`, `content/Books` and `content/Manga` there (audiobooks with their audio in `content/Audiobooks`, and your own `.txt` and `.md` in `content/Custom`, once each is on in the Settings tab) and press **Index library** in the Library tab (slow on a phone).
3. **Start**: add the Termux:Widget widget to your home screen and tap **Aobana**. The page opens in the browser picked in **Settings → Advanced → Browser to open** (or your default browser if it is not installed). Tapping **Aobana** again while it runs goes back to its tab, at the page you left.

**Quit**: press the **✕** at the right of the top bar. **Quit Aobana** stops Aobana and closes Termux; the tab stays open, says Aobana has quit, and opens Search at the next start. **Quit and keep tabs** leaves the tab on its page, to pick up at the next start. **Ctrl-C** in Termux, or closing its session, quits as **Quit Aobana** does. Quit this way rather than stopping Termux from Android's settings.

**Browser**: Yomitan works in Firefox and Edge. The shortcut opens the browser picked in **Settings → Advanced → Browser to open** (or your default browser if it is not installed). When using Firefox, keep it in your recent apps: after it has been swiped away, the shortcut opens Aobana in a new tab instead of the one already open. In Chrome and other Chromium browsers, the shortcut reuses the tab it opened for Aobana.

**Uninstall**: removes Aobana's Ubuntu, the shortcut and the app's files; in the Aobana folder only your databases, media, settings, reading places, bookmarks and notes stay, for you to delete if you no longer want them:
```bash
curl -fsSL https://raw.githubusercontent.com/Wyzmic/Aobana/main/termux/uninstall.sh | bash
```

## Run from source (Windows, macOS, Linux)
Python 3.14 is what the release is built and tested with.
```bash
git clone https://github.com/Wyzmic/Aobana.git
cd Aobana
pip install -r requirements.txt -c constraints.txt
python -m aobana
```
From a source folder, the media folders are `content/Subtitles`, `content/Books`, `content/Manga`, `content/Audiobooks` and `content/Custom` in the cloned folder, and the databases and settings go in `data/`. You can point the folders elsewhere from the Settings tab. The pins in `requirements.txt` and `constraints.txt` matter: the Sudachi dictionary decides how every sentence is indexed, so do not upgrade it on its own, and `constraints.txt` installs the same versions the release is built with.

To build the Windows installer yourself, see `release/build.py`; the macOS and Linux downloads are built by `release/build_unix.py`, which the GitHub workflow runs.

## Extra ruby data
`data/ruby/ruby.tsv` holds tab-separated tables of words that Sudachi's dictionary does not cover yet. They help Aobana draw furigana over the right characters, find words by their reading, and count known words for i+1. About two thirds of the rows come from the dictionaries JMdict and JMnedict (see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)); the rest were put together for Aobana.

## Suggestions and bug reports
Ideas for what to add are welcome, and so are reports of anything that looks wrong. Open an
[issue](https://github.com/Wyzmic/Aobana/issues) for either.

## Acknowledgments
- [Nadeshiko](https://github.com/BrigadaSOS/Nadeshiko), whose sentence search inspired many of these features.
- [Sudachi](https://github.com/WorksApplications/sudachi.rs) and its dictionary, for the morphological analysis.
- [JMdict, JMnedict and KANJIDIC](https://www.edrdg.org/), the property of the Electronic Dictionary Research and Development Group and used under the Group's [license](https://www.edrdg.org/edrdg/licence.html), for part of the reading data.
- [Noto Sans JP](https://fonts.google.com/noto/specimen/Noto+Sans+JP), the bundled font.

Third-party licenses are listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Copyright
- Aobana includes no subtitles and no books. It indexes files on your own computer; use it only with files you have the right to use.
- The screenshots quote a few short lines from the developer's own library to show how the app works. The titles shown belong to their rights holders.
- If you hold the rights to something shown and want it removed, [open an issue](https://github.com/Wyzmic/Aobana/issues) and the image will be replaced.
- Aobana sends no library text: searches and indexing run on your computer. Update checks contact GitHub, and an update downloads the new app.

## License
[GPL-3.0](LICENSE)
