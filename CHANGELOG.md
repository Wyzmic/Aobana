# Changelog

## 3.6: i+1 sentences of a whole title, and ffmpeg included

### Enhancements

- **All i+1 sentences of a title, without a search.** Leave the search box empty, choose one or more titles and pick **i+0**, **i+1**, **i+2**, **i+3** or **0 known**: every sentence of those titles at that level is listed, in the order you sort by. A line a title repeats, such as an opening's, is listed once. With **♪** on, only the sentences with audio are listed, if a chosen title has any.
- **ffmpeg comes with Aobana.** Copying audio, the pause between sentences, the even loudness and exports with audio work without installing it, on Android too. The downloads are 30 to 60 MB larger for it.

**Reading mode**

- **Image size** goes to 200%, for pictures larger than they were made. It starts at 100%; a saved 80%, the old start, becomes 100%. Manga in **Single page** has it too now.
- Opening a manga line from a search, or from Reading mode's own search, lights it for a moment: the sentence in the text view, its text box on the page's picture. **Continue reading** lights the first line on the screen in the text view.

**Mac and Safari**

- Aobana now needs macOS 12 instead of 11, as the ffmpeg inside does.

### Bug Fixes

**Search**

- A link that searches for spaces alone said that nothing was found, and added an empty line to the recent searches. It now opens the Search tab as with an empty box.

**Reading mode**

- Small pictures were stretched to fill the screen, in a book up to 3 times their size and in manga up to 4 times, and looked blurry. Up to 100%, a picture now shows at its own size, and smaller only where the screen has no room.
- A picture that a book centers itself stood too far to the right in horizontal text. It now stands in the middle.
- Going to full screen (F11) and back, or resizing the window, could move the page: manga in **Vertical strip** jumped back to the start of its page, and scrolled text moved by up to a line or two. The place now stays.
- Zoomed in on a manga page, the text shown over a bubble was blurry. It's now sharp at every zoom.
- The note of a missing file and the note that your place is not saved covered each other. They now stand one above the other.

**The app**

- With Anki closed, each press of the button that reads your known words from Anki made the error message flash. It now stands still, and so do the messages of a folder that cannot be opened or used, and of a word list that cannot be read.

## 3.5: Search filters in the box, search inside words, kanji written another way, i+0 to i+3, and new sort orders

### Enhancements

- **The search filters are in the box.** A press in the search box opens a menu of **Exact**, **Contains**, **Exclude**, **Reading** and **Ruby only**, with examples, and each filter becomes a small tag in the box. A press on a tag edits it. The search boxes of Media, a title's page, Custom and Reading mode work the same way.
- **Search inside words** with `*`: `*憬*` finds 憧憬, `国*` finds words that start with 国, `*国` words that end with it, and `ば*ほど` finds 知れば知るほど. It also works in a word to leave out (`-*犬*`) and with a reading: `生*＝せい` finds 生活, `*生＝せい` finds 学生.
- **A search finds a kanji written another way**: 沢田 also finds 澤田, 高橋 finds 髙橋, and by reading 竜＝りゅう finds 龍. **Settings → General → Search → Spelling variants** can turn off old and variant kanji, other kanji for a word, and words written in hiragana or katakana, each on its own.
- **i+0 to i+3, and the words you don't know underlined.** Beside **i+1**, the menu has **i+0**, **i+2**, **i+3** and **0 known**. With any of the five or **i+1 first** picked, each word you don't know has a fine line under it. A level with no sentences shows the nearest one that has some.
- **Easiest, Hardest and Latest first**, three new orders for sentences. **Easiest** and **Hardest** go by how many words you don't know, once a known-word list is loaded, and **Latest first** starts from the last episode. Media's content search, a title's page and Custom folders sort by **Chronological** or **Latest first** too, and a Custom folder's list of files also by **Easiest** and **Hardest**.
- **The first results of a common word come from many titles.** Equally ranked lines, such as lines of the same length, take turns between the media and between a medium's titles. **Settings → General → Search → Equally ranked lines** chooses the media types, or stops the turns between them, and shows the order with colored tags.

**Search**

- New result cards: every button sits in one row at the top right, the button for the context stands beside the sentence, and the source line wraps as plain text.
- The Search tab before a search shows your recent searches in two rows, the four works you read last under **Continue reading**, each opening where you left it, and **How to search**, with an example of each way to search that runs at a press. **Search tips** below it shows ways to combine them.
- Recent searches show each search with its filters, as they were typed.
- **Exact** can stay on one word of several: `"食べて" 猫` finds 食べて only as written, with 猫 searched as always.
- **Ruby only** stays as you set it, where 3.4 set it for each search, and a press on it searches at once when the box holds a reading.
- A search that finds nothing offers to search inside words.
- A search by reading knows 4,856 more readings of kanji.
- **Speaker names in results**, under **Settings → General → Media**, shows the names in subtitle lines in gray, hides them, or keeps them as part of the line. Sounds in brackets follow it too, while the ⚟ and ☎ marks stay, in gray, when the names are hidden. **Copy sentence** copies what the line shows. Names that captions write as `名前≫` are recognized too.
- The first search after a start takes about 40% less time for a word that is not very common (1.19 s to 0.71 s over 5.7 million lines), and about half the time on a phone.
- The first results of a search show before the rest are drawn: with a long page of results on a slow computer, in 0.05 s instead of 0.32 s.
- The gray text in an empty search box says what the box searches: all sentences, a work, a folder or a file.
- The cards below a result's context glide along as it opens and closes.
- **Longest** over books and the count of a common word need far less memory on a very large library: の in 72.5 million book lines took 2.53 GB at its peak instead of 3.90 GB.

**Known words**

- Known words written in kana count as known: with 止まる known, とまる counts too. A switch in **Settings → Data → Known words** turns it off, and a second one, off at first, includes words of a single kana.

**Media**

- A Custom folder opens at once in a library of thousands of files, and a search inside a folder or a file reads the lines of that folder or file alone.

**Audiobooks**

- An audiobook in 上 and 下 (or 前編 and 後編) is one title with its parts as volumes. Reading places, bookmarks, notes and favorites move along.
- An audiobook's page in Media folds its volumes and lists each volume's chapters with their start and length. A chapter opens on its own, has its own Reading mode button, and is found by its name in the filter box.
- A chapter's name in a content search's results opens Reading mode at that chapter.
- An audiobook read again keeps the silence already found while its audio is unchanged, and its loudness while its sentences start and end where they did, and stays searchable during the run. One moved to another folder is not read again.

**Playing**

- Holding ← or →, or ⏮ or ⏭ in the audio bar, runs through the lines, twelve a second, and plays the one you let go on. In 3.4 a held key moved by one line.
- ▶ starts the sound sooner, most of all on a phone.

**Reading mode**

- **Search this work** looks in the chapter, episode or volume on screen, or in the whole work, by a switch under its box.
- A long chapter opens faster, most of all in page view: 0.7 to 1.1 s on a phone instead of 2.2 to 3.6 s in the same chapter. A chapter with thousands of notes takes 1.6 s instead of 6 s when it is opened again.
- The sliders in **Display** follow the finger in a long chapter too. Its text is laid out once the slider rests.
- A manga volume opens sooner: one of 199 pages in 0.18 s instead of 0.30 s.
- Resizing the window is faster in a long chapter: under 0.05 s instead of 0.2 to 1.3 s in an audiobook chapter of 1,327 sentences. A title's page in Media with many lines open is quicker too.
- A manga page label opens Reading mode at that page.
- The line that a search or a note opens at is lit more clearly and stands a little above the middle of the screen, in Media too.
- Shift+Enter saves a note in **Notes** and **Reading notes**, as in the box of ★.

**Library**

- **Index library** shows the files read and the files saved in one bar, learns its time estimate from earlier runs, and says when nothing had changed.
- The estimate before **Index library** counts audiobooks that changed, and lists each media type's new files, files to read again and database size apart. The notice about files from an older version names the media types.
- The library check shows what changed since the check before, and lists files by folder. A folder has a box that ticks all its files and a button that opens it.
- The library check says when its results come from an older version. The first check after this update measures every subtitle, book and Custom file again, once, because 3.5 reads some of them differently.
- **Match** uses as many workers as **Index library**, which makes it several times faster on a large library.
- **Workers** shows figures measured on your kind of machine, a PC, a Mac or a phone. A phone has its own recommended numbers.
- **Optimize tables** has its own card, with what it does and why it is offered.

**Reading your files**

- Manga: 64 more words that the text recognition misreads, such as 抽者 for 拙者, are corrected in the volumes indexed from now on.

**The app**

- **Sepia**, a warm light theme for the whole app.
- With an accent color, a button, link or row under the mouse takes that color in **Paper**, **Night** and **Midnight** too, not only in **Haze**. **Sepia** keeps its brown.
- The tag of Custom has a color of its own, a bluish gray.
- The keys 1 to 6 open the tabs, 0 starts a new search, 7 shows the keyboard shortcuts and 8 opens the quit menu.
- Dots on the tabs: blue for something new, and yellow where something waits for you, in place of the window at a version's first start that asked you to index again. **Changelog** in the Guide opens the whole changelog.
- A browser that opens Aobana for the first time starts with your settings and favorites, from a copy Aobana keeps.
- **Settings → Advanced** lists all five databases with their sizes, whichever media types are on.
- One spacing on every page, menus as wide as their longest choice, and selected text in your accent color.
- The Windows, macOS and Linux downloads come with Python 3.14.11, which has security fixes.

**Windows**

- On Windows, Aobana shows its own name and icon in its window, on the taskbar and in Task Manager, instead of Python's.

**Mac and Safari**

- On macOS, Aobana is a program of its own: one icon in the Dock and no Terminal window. A click on the icon brings the Aobana tab to the front, and a right-click → **Show Log** shows its log. macOS may ask you again whether Aobana may use your Documents folder.

**Linux**

- On Linux, Aobana is a program of its own: started from the applications menu, it runs in its own window, with its name and icon in the dock, instead of a terminal.

**Phone**

- **Browser to open**, under **Settings → Advanced**: the phone's default browser, Firefox or Edge. 3.4 always opened Firefox where it was installed.
- The sort, **i+1** and the title list's button sit in the row under the search box, with **♪** and the furigana button at the right of the box.
- The keyboard slides over the page instead of shrinking it, and windows with a text box fill the room above it.
- The note box of ★ is a card just above the keyboard.
- The audio bar has more room, with full screen and ✕ in the bar itself. The full-screen view shows the whole title and every button.
- On Android, **Index library** finds an audiobook's silence about 13 times as fast: 4.6 s for an hour of audio instead of 62 s.

### Bug Fixes

**Search**

- A word in hiragana missed katakana words that the dictionary cuts in another place: るーる did not find ルール. It now does.
- Two katakana words with a space between them found the lines with either word. They now find the lines with both.
- A katakana word that the dictionary splits found lines with one of its pieces. It must now appear whole.
- A search by reading could find a word that holds the reading only in part: 手＝ず found 上手. It no longer does.
- A search by reading missed a kanji that has only part of a word's reading: 海＝え did not find 海老, nor 文＝も 文字. Both are found now.
- A word with two readings was found by only one of them: 日本＝にほん gave 7,787 lines in one library, and now gives 22,881. Both readings find it now, in verbs such as 開く＝あく and 描く＝かく too. Where only one fits, as ほどく in 縄を解く, the words beside it decide.
- A search by reading missed lines where the dictionary gives the word another reading, as with 四月＝しがつ, 一本＝いっぽん and 父上＝ちちうえ. About 1,560 words, dates and counts are now right.
- 入る＝はいる found 気に入る, and 入る＝いる did not. Each now finds its own, and 気に入る＝きにいる finds 気に入った too.
- `A` and `Ａ` found different lines, and so did **Exact** for `TV` and `ＴＶ`. Both widths now find the same.
- 〜 and ～ could find different lines in **Exact**. They now find the same, and so does `~` in subtitles, where it found nothing.
- The dashes ―, ――, ──, ─ and —— found different lines. They now find the same.
- ⚟, ・ and some other signs searched alone found nothing. They now find their lines.
- A search with more than a thousand words to leave out stopped with an error. It now runs.
- **Exact** also marked other forms of the word in the lines it found. It now marks only what it found.
- In subtitles, a reading could sit over the wrong kanji, or over one kanji of a name instead of the whole name. It now sits over the kanji it reads.
- A word whose ruby is not kana, such as emphasis marks, or holds a half-width bracket showed its raw markup. It is now drawn as ruby, and a search by reading reads the word without it.
- A bare ママ over a word, the mark for "as in the original", counted as the word's reading. It no longer does.
- `(` and `)` in Custom, audiobook and manga lines were shown full-width. They are now shown as written.
- With a title chosen that a show and an audiobook share, switching the media type or **♪** could change to the other one. The one you chose now stays.
- **Only lines with audio** found nothing in media types without audio. It now stands aside there. Pressed far down a search, it brought the new results back at the old place; they now open at their top.
- A manga or audiobook with `/` in its title was listed under the part before the `/`. It is now one title.
- A Notion export in Custom had its results under each page's long name, so its folder listed nothing. They are now under the folder in the title list.
- A Custom folder's own search did not follow the Search tab: `"食べて"` also listed 食べた, **Exact** found hidden readings and ignored letter case, and だ, です and ます were found inside other words. Both now find the same.
- A list could go on with another search's lines after a setting was changed in a second tab. It no longer does.
- A link to a title by the other form of its name showed only the first page of a common word's results. Every page now follows.
- A selection copied from a Custom or subtitle line held the furigana as text. It now copies the text alone.
- A double click on a card's empty space selected a letter or the closed context. It now selects nothing.
- A title list, a context or a list's next page that failed to load stayed empty, or was not asked for again. Each now says so or tries again.
- **Open in Media** and Reading mode did nothing when the line's place could not be loaded. The card now says so.
- After one failed read, a media type could be left out of every search until a restart, and a search during **Index library** could fail now and then. Neither happens now.
- On a very large library, the first search of the books after a start could take many minutes, and books sorted by **Longest** could go without an answer. Only the matching lines are measured now.
- Leaving a long page of results froze for a moment, 0.7 s on a phone. It no longer does.
- After a reload of a page scrolled down, the search row was gone until the results came. It now stands in its place from the start.
- After **Back** to a page of results, the names in the top bar jumped up and down again. They now stay in place.

**Known words**

- A word with furigana counted twice, so a line with furigana was seldom i+1. It now counts once, and so does a book's word with its reading in brackets.
- Names, sounds such as えっ and はあ, and endings such as さん and たち counted as words you don't know. They no longer do, so i+1 finds more sentences: leaving out the names alone took 今日 from 2,725 subtitle lines to 2,910.
- i+1 with a word typed in kana left out the lines that write it in kanji, and everyday words such as 一つ, とる and よう could not be searched with it. Both now work.
- A speaker's name at the start of a Custom line counted as words to learn. It no longer does.
- A word imported with furigana on part of it, or with several readings, kept only part of its reading and could mark another word as known. The whole reading is kept now, and **Settings → Data** names the lists to import again.
- An Anki list whose deck was deleted in Anki opened **Change** without a word. The missing decks are now named.
- A damaged file could make the known words show 0. The count is now made again from your lists, and a damaged list is named, with a button to remove it.
- In Media's title list, one damaged database made the count for **Easiest** and **Hardest** start over without end. The other media types are now sorted and the damaged one is named.
- The page said that an i+1 sentence is one whose only unknown word is the word searched. It is any sentence with one word you don't know, and the page now says that.

**Media**

- A text file directly in the Custom folder, or alone in a folder of its own name, could not be opened: its page said "Could not load.", and **Open in Reading mode** did nothing. It now opens.
- Loading lines flashed for a moment even when the answer was quick: at a search inside a title or in Media's list, and when an episode, a line's context, the lists in **Saved** or Reading mode opened. They now show only when it takes longer.
- A page reloaded drew its counts and buttons in steps, and the page of a title no longer in the library showed a search row first. Each now shows at once, in place.
- A content search or a next page that failed showed as no results, or loaded without end. It now says that it failed.
- When a title's index could not be read, its page said the title was not in the library, or listed no files. It now says that it could not be loaded.
- One damaged database left the whole **Media** tab at its loading line. The other media types are now listed and the damaged one is named.
- A four-digit number that starts with 0 in a show's own name could be read as an episode number. It no longer is.
- A subtitle named `【code】title` showed the code as part of its name. It now shows the title.
- A manga volume loose in the manga folder counted repeated lines each time. A line now counts once, as in a series.
- With some media types turned off, a button beside them dropped to a second line in some windows. It now stays in its row.
- When only one media type had been on, Media stayed on it after more were turned on. It now shows **All** again.
- A title's page now and then opened with its search box focused, so ↓ did not pick the first episode. It now always does.
- The small ▸ beside a folder's name stood too high or too low. It is now level with the name.
- With the keyboard, the frame around a row of Media's list was cut off. It is now whole.
- In a selected line that wraps in Media, the color of one row overlapped the next. The rows now stand clear of each other.

**Playing**

- ▶ on a line whose audio file was gone or half copied did nothing, or played the start of the book. It now says why, and **Autoplay** goes on to the next result.
- An `.mp3` audiobook found by its title or store ID had no ▶. It now has one where ffmpeg can read its length.
- In the full-screen audio view, a long line squeezed the title at the top until it was cut. The title now stays whole.
- In Chrome and Edge, skipping from one audio line to the next in Search's results, or jumping to another place in an audiobook, could give a click. The sound now fades out and in, in an instant.
- In the full-screen audio view, **Back** left the page. It now leaves the full screen.
- **Pause between sentences** named its second choice **Custom**, the name of a media type. It is now **Set time**.
- A clip cut past the end of a half-copied file put an empty sound on the card. It is now an error.
- After a jump to a line, from Search, **Saved** or a note, Space scrolled the page or played the first line on the screen. It now plays the line jumped to.
- The audio bar's progress line stood still for a moment and hopped while the sound was good. It now moves evenly.
- Until the next sound had loaded, the audio bar went pale at each skip, and its progress fell to the start on ▶ after ⏸. Both now stay as they were.

**Reading mode**

- The reading place could be lost or moved: when a page was opened in a tab behind, while a chapter was still loading, on a page that is only a picture, after **Back** from the contents, when the tab was closed right after turning a page, or when the work was open on a second device. It is kept now.
- Opening a search result in Reading mode moved your saved place. It is now only a look, until you press **Save place** in the notice or set a bookmark. **Continue reading** and a title's own button save as before.
- Forward after leaving Reading mode with Back opened the title's page in Media. It now opens Reading mode again where it was.
- A two-finger sideways swipe on a touchpad turned the page, forward in a vertical book even on the swipe for Back. It now goes back and forward, as on any page.
- A chapter could show the start of the next one when a book keeps both in one file. It now ends at its own last line.
- In **Search this work**, a short line could open the same words elsewhere in the part. It now opens the line you chose.
- A note over 10,000 characters was cut without a word. It is now refused and stays in its box. A note changed in two tabs keeps both texts.
- In **Notes**, what you typed while the note before it was saving was erased, **Edit** on an older note dropped a new note being typed, and notes that could not be loaded showed as none. Text being typed is kept now, and a failed load says so.
- A place or bookmark on a sentence with 𠮟 or an emoji was not saved. It is now.
- A work opened from **Saved** did not light the line where you left off, as **Continue reading** on its own page does. It now does.
- The light on the line that a search opens at lay twice over its furigana. It is now even, and the furigana stays clear.
- With a mouse, a click on a manga text box pinned it, and selecting text in it closed it. It now stays open while its text is selected, and a click outside only closes it.
- When a book worded a short sentence differently from its audiobook, the highlighted sentence could jump far ahead. It now stays with the audio.
- At the end of a part, a next part that could not be loaded played the old part again. The audio now goes on only once the next part has loaded.
- A chapter that failed to load stayed empty. ← or → now asks for it again.
- Space on a button turned the page or played the audio, and Tab could leave Reading mode. Space now presses the button, and Tab stays inside.
- With a window open over Reading mode, such as the one after an update, Esc and a phone's **Back** closed the book behind it. They now close the window first.
- Between two manga pages the screen went dark for a moment. When Aobana opened in Reading mode, the title's page in **Media** showed first, and with a theme of its own, Reading mode opened on the app's background for a moment. None of this happens now.
- A book whose pages are in UTF-16, Shift-JIS or EUC-JP opened as its indexed text. It now opens from the book itself.
- Subtitles in Reading mode could differ from the lines in the index where a time was written unusually. Both now read them the same way.

**Saved and exports**

- A note could be lost when the browser's storage was full, or when the list was drawn again while you typed. It stays in its box now, and a favorite that could not be saved goes back with a warning.
- A favorite whose sentence changed in the index was removed. It now stays in **Saved** with its note, marked **Text changed**.
- Favorites that could not be read were passed over in silence. **Saved** now says so, and offers the kept data to download or delete.
- Saving or deleting a note that failed said nothing. It now shows an error.
- With the box of ★ open, the page's keys still acted on the cards behind it, and **Back** left the page. The keys now wait, and **Back** closes the box. The keys no longer act behind the **Export** window either.
- **Undo** in **Continue reading** went away before it was saved. It now stays until then.
- **Back** from a work opened in **Saved** led to the work's page in Media. It now leads to **Saved**.
- One damaged favorite could stop every page from loading. It no longer does.
- **Replace** with an imported list went on when the old list could not be backed up. It now stops. An import into full browser storage says that, not that the file is wrong.
- Markdown exports: a line or note that starts with `#`, `-`, `1.` or the like became a heading or a list. It now reads as written.
- HTML exports: a button's name with a quote in it could stop the page's script, a long value was cut without a mark, and the Dark Reader extension darkened the page. A cut now ends in `…`, and the other two no longer happen. Pages exported before are rewritten once with these repairs, their cards as they were.
- An export gave up after one failed check of its progress, a clip that vanished was not counted as missing, and a file name could be cut inside an emoji. All three are repaired.

**Library**

- A folder that could not be opened, or a drive that was not connected, could empty the index, and the library check passed over the folder in silence. The lines now stay, and both name the folder.
- Two audiobooks whose files you put together into one book kept the reading place, bookmarks and notes of one of them only, and the old lines stayed beside the new. Everything is kept now, and the old lines go.
- An audiobook that was renamed lost its reading place, bookmarks and notes. They now move with it.
- An audiobook with two subtitles was indexed in one run and removed in the next, or read although it was left out of the index. It now stays as you set it.
- After an update that builds a new index, files missing from their folder were removed without a question. Aobana now asks, as in any other run.
- **Remove anyway** removed every file missing at that moment, not only the ones it had listed. If the number has changed, it now removes nothing and shows the new one.
- A damaged list of the files left out, of the subtitles kept as shows or of the files to read again could lose every choice or stop each run. What can be read is now kept.
- With two tabs open, changing a media type's folders in one could drop a folder added in the other. Both changes stay now.
- An **Index library** run that started while a backup or a virus scanner held the settings file could index the default folders instead of yours. It now waits for the file, or stops.
- A media type pointed at a parent folder or a subfolder of its old one indexed every file twice. A file found under its new path now replaces the old entry.
- When Aobana or the computer was shut off in the middle of an index run, the Library tab could stay at its loading line and that media type could not be searched. The unfinished write is now undone at the next start.
- **Stop** while one media type's index was built anew could delete the next one's. It now stops the whole run.
- Two books, manga volumes or text files whose names look alike but are stored differently, as after a copy from a Mac, stopped the whole **Index library**. One is now read, and the notice names the other.
- An audiobook with two subtitles whose audio was added later stopped the indexing of all audiobooks. It no longer does.
- One `.md` file that could not be read stopped the indexing of all Custom files, and so did an older SQLite on Linux and phones. Such a file is now named and the rest is read, and the older SQLite works.
- When the system ended a helper process because memory ran out, **Index library** and the library check stood still for good. They now end and say why.
- **Stop** on the check of a large subtitle library took about two minutes, and **Stop** while **Index library** prepared changed files did not stop the run. Both now stop at once.
- An index run failed with "database is locked" while a search was reading, and **Delete database** could delete an index that another program was writing. The run now waits, and the delete is refused.
- The progress of **Index library** or a check could end or freeze while the database was busy. It now goes on.
- An **Index library** run that could not start said nothing. It now says why.
- Errors such as a full disk, a read-only database or a missing folder showed as "exited with code 1" or as no change. They are now named.
- One media type whose figures could not be counted left the others updating without end, and a damaged cache made every check fail. Each media type is now counted on its own, and the cache is made again.
- **Index library**'s bar stood full from the last file read to the end of the run. It now starts again for each step after the files.
- The time left after the files, while an audiobook's silence and loudness are measured, could be many times too long. It now follows the audio still to read.
- The estimate for an audiobook's silence was the same on every device, so a phone was told 21 minutes and took hours. It now goes by your own device.
- The warning before an index grows past 10 GB gave search times several times too long, measured on an early version. It now gives today's.
- The messages about a finished run and about files that could not be read came back until the next run or a restart. They now go once you leave the Library tab.
- Reloading the page during a library check hid the last report and the files left out, and a list that could not be loaded showed as empty. The report now stays, and the list says so.
- The library check's list of files left out by the filter list was empty on Windows, and a UTF-16 or Shift-JIS subtitle with garbled lines was listed twice. Both lists are right now.
- A subtitle in EUC-JP or ISO-2022-JP with garbled lines was listed among the files to convert, which cannot convert it. It is now listed under **Garbled text**.
- A file with a tab or a line break in its name was left out of the index under another name. It is now refused with a message, and the other choices are saved.
- **Move to Audiobooks**: a read-only subtitle left a second copy behind, the list of files to move by hand could name a whole folder with files it had not looked at, and shows with lines between ＊ marks were offered. None of this happens now.
- With the databases' drive not connected, Aobana showed an empty library, and **Index library** made a new one. It now names the missing folder.
- **Update automatically** closed Aobana in the middle of an index run or a move of the databases. It now waits for a move, and stops a run with its work saved.
- A full disk could leave gigabytes of temporary files after a stopped run. They are now removed.
- **Match** on a books index from an older version failed partway. It now says to press **Optimize tables** first.
- **Workers**' buttons moved the page. It now stays in place.

**Reading your files**

- A file already in the index takes these repairs the next time it is read.
- Subtitles: an `.srt` whose hours have one digit read no line, a time written in an unusual way became part of the text, and an unclosed `{` hid the rest of its line. All are read now.
- `.ass` subtitles: lines in half-width katakana, song lines drawn a little smaller and lines of kana above another line were lost, and files with an empty name at the end of their format line read empty. They are kept now.
- `.ass` furigana: a reading could be lost, shifted, or put on a line or kanji beside its own. It now goes on the text it is drawn over, or is left out where it belongs to none.
- Furigana written in HTML without its closing tags became part of the text. It is now read as furigana.
- An EUC-JP subtitle was read as Shift-JIS, and two kinds of broken files were indexed as empty. The first now reads as Japanese, and the others are named as unreadable.
- Books: picture captions, text in a box beside a paragraph and loose text beside a nested list were left out. They are now read.
- Books: where paragraphs sit inside other paragraphs, each line was read once per level. Each is now read once.
- Books: a sentence said twice in a row was stored once, marks such as `!?` and closing brackets became lines of their own, and a note ended with the arrow of its back link. The text now reads as printed.
- Books: a 「 that never closes kept the rest of its paragraph as one line. The line now ends at each 。 as in other text.
- Books: a word with emphasis marks inside it was not found by a search. It now is.
- Books: a book moved to another folder got its author's name added to its title, and two titles that differ only by `_` and a space became one. Both keep their own titles.
- Books: a book with a damaged or oddly named package file could lose its title and the order of its chapters. Both are now read.
- Audiobooks: lines the narrator says too fast to cut out were left out of search and Reading mode. They are now there, without a ▶.
- Audiobooks: a space could stay inside a word, and `?` and `!` after full-width digits were half-width. Lines now read as the book prints them: over 1,737 audiobook subtitles, 1,360 changed.
- Audiobooks: a line written between two ＊ lost the first ＊ and was taken for words that are not in the book's text. It is now kept as written.
- Audiobooks: a subtitle without cue numbers lost a line that ends in a number, and lines whose times have four or more decimals were lost or joined to the line before. Both are read as written now.
- Audiobooks: a chapter's heading, such as エピローグ or あとがき, shared a line with the chapter's first sentence when the pause after it was under 2 seconds. It now has a line of its own, and so do a chapter's number, a date read out by itself (四月三十日) and the names in a glossary (用語解説).
- Audiobooks: a sentence that goes on after a title or a speech in brackets, such as 「手帳」は… or 「行こう」と彼は言った。, was cut in two after the bracket. It is one line now.
- Audiobooks: a line of more than 30 seconds was cut where the time ran out, which could be inside a word. It is now cut at its longest silence, and a word or a 」 that a silence split from its sentence is joined to it.
- Audiobooks: the publisher's page at the end of a book (address, ISBN, copyright) was found by search, and its ▶ played something else. It is left out now, and the narrators' talk after the book is one line, フリートーク, that search does not find. The author's profile there is still shown and played, but not found either, because its text often differs from what is said.
- Custom: in a `.md` file, lists and links inside a code block were changed. They stay code now.

**The app**

- A tab out of sight during an update kept the old version until a reload. It now loads again when it is shown.
- With two tabs open at an update, the window with the new version's main changes could open in the tab out of sight. It now opens in the one on screen.
- A damaged settings file went back to the defaults. Settings, reading places and notes are now taken back from what can still be read and from the last good copy, and a notice says so.
- A power cut right after a save could leave an empty settings file. The file is now written to the disk before it replaces the old one.
- After **Reset all settings to default**, the setup card kept only the first folder of each media type, and turning on a media type set up in an older version could put the default folder in place of yours. Your folders stay now.
- Unplugging the drive with the databases during a search ended Aobana. It now names the missing folder.
- The "Aobana is not running" page could reload without end, or come back each time in a browser that blocks its helper. It now waits longer between tries, and loads Aobana without the helper.
- A notice about a finished run could go away unseen, or not show at all in a window that had the focus while it loaded. It now shows until you have seen it.
- The search row and Media's rows vanished for a moment on a fast scroll down, and the search row could stay pinned at the top of the page with some of its buttons hidden. They now stay in place.
- A press on the open tab, while the page was still gliding from a scroll, could stop after a step. It now always reaches the top.
- In a narrow window, the row of tabs inside Settings, Saved and the Library hid the tab beside the one picked, and the **i+1** menu opened over the title list. Both now show whole.
- The Dark Reader extension darkened the light themes. It now leaves Aobana alone.
- Icons, close buttons and text boxes that sat a little off their middle are level now, among them the folder boxes of the first setup and the name beside the logo in Safari.
- Titles and rows moved by a pixel as something near them opened, closed or scrolled. They now stay still.
- Tags, counts and small buttons sank into a row under the mouse. They now stand out in every theme and accent color.
- A quit during a long search left its helper processes running, with their memory. They now end with Aobana, also when it is killed, and a stopped count of known words ends its own too.
- A folder that could not be saved because Aobana could not be reached was said not to exist. The message now says that Aobana cannot be reached.
- A title with ² or ① in it could show a server error. It is now read as text.
- The message about a port in use gave a `config.json` that did not work. It now gives one that does.
- The console window filled with lines while the Library tab was open. It no longer does.

**Mac and Safari**

- In Safari, a long chapter in vertical writing took seconds to open, and seconds more at each change of the text size. It now opens in about a second.
- In Safari, Back to a tab came back at the top of the page, not where you were, and a ★ taken off in **Saved** still looked on. Both are right now.
- In Safari, the readings over words stood too high and made their lines taller. They now sit as in other browsers.
- In Safari on a narrow screen, a line opened in **Media** jumped to the top of the page. The page now stays on the line.
- In Safari, **Copy sentence** carried the page's text color into Anki. It no longer does.
- On a Mac, **Font** did not list the fonts downloaded from Apple. It now does.
- Moving the databases to an exFAT drive on a Mac could say that it failed because of the Mac's own hidden files. It no longer does.

**Windows**

- On Windows, a settings page read at the moment another one saved could reset the folders and media choices. It now waits for the save.
- On Windows, uninstalling with **Settings and logs** ticked also deleted reading places, bookmarks and notes. They now have a choice of their own.
- On Windows, starting Aobana twice in a row could open two copies of it. The second start now opens the page of the first.
- On Windows, `Aobana.bat` opened its window in front, and an error closed the window at once, on Linux too. It now starts minimized, and the window stays open after an error.
- On Windows, the `.txt` files in a Custom subfolder were listed out of order. They are now in the order of their names.
- **Open folder** on Windows opened Documents for a folder with a comma in its name, and could not find a book named `.Epub`. It now opens the right folder.
- On Windows, a window or a list moved sideways when it grew long enough to scroll. It now stays in place.

**Linux**

- On Linux, an AppImage started with `--appimage-extract-and-run` did not start again after an update, and did not start from a menu entry. It now does both.
- On Android and Linux, installing into a folder with `&` in its name failed. It now works.

**Phone**

- On a phone without Firefox, each start opened one more tab. Aobana now keeps one tab.
- In Chrome and Edge, the address bar stayed in place while the Search page scrolled, and the keyboard's bar of passwords and cards covered a search box. The address bar now hides, as on other pages, and that bar no longer shows.
- On a phone, scrolling the settings with a finger on a slider changed the slider, there and in the player. It no longer does.
- On a phone, dragging a zoomed manga page stopped after a few pixels, and after reading a book, a sideways swipe on a zoomed page could turn the page. The page now follows the finger and stays.
- The title list jumped and shrank to a few titles while its filter was typed in, and its last titles stayed under the audio bar. It now keeps its place and size, and scrolls to its last title.
- The page behind the box of ★ or a dialog scrolled under a finger. It now stays.
- A long note in Reading mode's **Notes** pushed the panel's title and ✕ off the screen. They now stay.
- In Edge, rows that hide on a scroll down came back for a moment. They now stay hidden.
- An update that did not go through said "Updating" for good. It now says that it failed.
- **Index library** on a very large library ended in an error in Termux. It now finishes.
- In the **Workers** tables, words broke in two. A wide table now scrolls sideways.
- Known words showed **Import from Anki** and the update of an Anki list, which cannot work on a phone. They are hidden there.
- Uninstalling left a running Aobana open. It now stops it first.
- On a phone, **Autoplay** stopped at the third audiobook line of Search's results once another app was in front. It now plays on.
- In the phone's media controls, the progress bar jumped back for a moment after a tap on it (Chrome and Edge), or fell to 0:00 when a chapter reached its next line (Firefox). It now shows the right place.
- On Android, some audiobooks gave no sound. They now play.
- On a phone, scrolling a long file or chapter stopped for a moment as the browser's own bar slid away. It now goes on.
- On a phone, a page left near its end came back up to 500 px higher after a reload. It now comes back where it was.

## 3.4: Audiobooks in vertical text and page view, exported pages with their own player, and staying awake while indexing

### Enhancements

- **Audiobooks in vertical text and page view**, set in Reading mode's **Display** as for a book. The sentence playing stays on screen, and in page view the page turns with it.
- **Exported pages have their own player.** A page exported with audio has a **▶** before each line, **Play all**, **Play with context** on each card, a speed from 0.25× to 3× and a volume. Space plays and pauses, and ← and → go to the line before or after; with nothing played yet, Space starts the first card on the screen.
- **Stay awake while indexing.** A switch under **Settings → Advanced**, off by default. On, the computer or phone does not go to sleep until **Check**, **Index library** or **Match** finishes. The screen may still turn off, and closing a laptop's lid still puts it to sleep. On a phone, the end of a run lets go of Termux's wake lock, even one you took yourself. Where the system offers no way to do this, the switch is greyed out.

**Reading mode**

- In an audiobook or a book matched with one, Space plays and pauses, and while the player is open ← and → (A and D) go to the sentence before or after, following the text direction, also after a click on a button of the player bar. With the player closed, ← and → turn pages, and Space plays from the last sentence played if it is on screen, or else from the first sentence on screen.
- **Jump** on a reading note, in Reading mode's notes or in **Saved**, lights what the note holds, as a search result's jump lights its sentence: the text you selected, or the sentence where a note without a selection was written. In scroll view it sits in the middle of the screen; a passage taller than the screen shows from its start.
- **Continue reading** lights the saved place in scroll view: the first character at the top of the screen, to the end of its sentence.
- A new **Writing direction** or **Layout** lights the sentence you were on, since a page of the other kind holds more or less text and starts elsewhere.
- A book matched with its audiobook follows the sentence playing as an audiobook does, scrolling a little before the sentence nears the edge of the screen, in vertical text too. With **Follow text** off, the page moves or turns only when the sentence runs off it.

**Saved and exports**

- A reading note's export keeps the sentence or line it was written on, in every media, with or without **Include the context**. The text you selected is marked in it: in the page's text color with the rest of the line dimmed, between 「」 in `.txt`, and in bold in `.md`.
- An exported page has a theme button with Aobana's four themes, and opens in the theme the app had when you exported it, following your device's light or dark mode if the app did. A small square button, **あ** or **A**, switches the page's own words between Japanese and English; the cards stay as written. Neither choice is kept: the page opens as before the next time.
- **Open exports folder**, beside the heading of **Favorites** and **Reading notes**, opens the folder that list's exports go to (not on a phone). Where that folder would overlap a media folder, it is not made, and a line under the button says so.
- Pages exported by 3.2 and 3.3, and reading notes exported before as a page, `.txt` or `.md`, are rewritten once in the new format, so they get the player, the theme and language buttons, and the notes' whole lines. Each file keeps its date and is copied first to `export-backup` in Aobana's data folder; a notice at the bottom right shows the progress. A file that cannot be rewritten, or one made read-only, stays as it was, and the notice says how many.

**Settings and the app**

- **Animations**, under **Settings → General → Appearance**, on by default. Off, every fade and slide ends at once; scrolling stays smooth.
- **Quit** no longer stops a running index, library check or **Match**: Aobana stays open and says to stop it first.
- **Audio for books** shows how much of a book each matched audiobook reads as a percentage, such as **80.00% of sentences found**.
- The databases folder in **Settings → Advanced** lists the database sizes on one line.
- On a title's page in **Media**, its name in the path at the top opens the page again as new: at the top, every chapter closed, with no search.
- Notices at the bottom right stack in the order they came: the newest at the bottom, pushing the older ones up.

### Bug Fixes

- In an EPUB whose title page also names the next chapter, a chapter could end at its first file, leaving the rest of its text out of Reading mode. The chapter now runs to its last line.
- **Repeat**, in a book matched with its audiobook, repeated only part of a sentence that the audiobook reads in several. It now repeats the whole sentence that is lit.
- With **Repeat** on, ← or → onto a sentence shorter than the one repeating played it once, then repeated the sentence after it. It now repeats the sentence you moved to.
- Pressing **▶** on a sentence in a book could move the page. The sentence now stays where it is.
- In a book matched with its audiobook, in page view, a page the audio turned left the footer's page and percentage where you had last turned by hand, and saved that place. They now follow the page the audio is on.
- Pausing just as a line started, such as ← then Space at once, paused it, and then the line played anyway. The pause now holds.
- Dragging the bar in the Mac's **Now Playing** jumped back to where it was. The audio now goes to where you drag it.
- The sentence playing lost its mark when a display setting changed. It now stays marked.
- Audio playing in the **Media** tab kept playing when Reading mode opened. It now stops, and a book's audio stops when Reading mode closes.
- The saved place in scroll view showed a sliver of the line above it at the top of the screen. The screen now starts with the saved line, whole.
- Reading mode's short messages appeared over the **▶** of the player bar. They now appear above it.
- In horizontal text, labels that a book sets out to the left, such as those of a colophon, could be cut off at the edge of the page. They now show whole.
- A long run of text with no place to break, such as a URL, ran past the edge of Reading mode's page. It now wraps.
- On a Mac or Linux, a file or folder with a `\` in its name opened in Reading mode, the export and the Library as its indexed text, with a notice that the file was missing. It now opens the file itself.
- After an export from **Select**, the selection bar stayed open. **Select** now ends once the export is written.
- A reading note's quote playing in **Saved** drew its blue bar beside the grey edge. The edge itself now turns blue.
- When a file or folder could not be opened, the message could read "Cannot open it:" with nothing after it, or a code such as `network`. It now gives the reason in words, or says that Aobana cannot be reached.
- In **Library Check**, a change made while Aobana could not be reached failed with "Error: network", or said the files might have changed. It now says that Aobana cannot be reached, and no other refusal shows a code.
- **Quit Aobana** after Aobana had already quit said it could not quit. It now says Aobana has already quit.
- The note under the quit menu was cut to the menu's width and broke inside words. It now lines up with the menu and breaks between words.
- In Japanese, the page shown after quitting could start a line with を on a phone. Its text now breaks only after 、 and 。 and before 「.
- "Another program is using the file" appeared at the foot of the page, over the player bar's buttons. It now appears with the other notices at the bottom right.
- A search for a common word such as する, sorted by **Recommended**, **Shortest** or **Longest**, showed only "Searching..." for its first seconds, with no percentage or time left. It now shows how much it has searched, then "Sorting the results...", then the time left.
- **Match**'s progress line sat right under its buttons. It now has the same space around it as **Index library**'s.
- Tapping **Media** at the top of a title's page opened far down stopped at the top of the lines loaded, which then loaded more above. It now goes all the way to the first line, loading the lines above on the way; a touch, the wheel or a key stops it.
- On a reload, or coming back from another tab, a page in **Media** could show in steps: in **Custom**, the Media list's buttons, then half the page; **Reading mode** changing to **Continue reading**, or pushed aside by the counts; **No more results** near the top; the top bar at the top before jumping to where you were; on a phone, a large folder in **Custom** showed its top and **No more results** before its list came. A page now shows once, drawn and in place.
- On a reload of a search scrolled down, the sidebar could show above the window, then move down into place, and its title filter could move down as the media buttons appeared above it. The sidebar now stays in place from the start.
- On a reload of a search scrolled down, or coming back to one, results that took more than 4 seconds showed the top of the page, then jumped back to where you were. The page now stays where you were, with the search's progress shown there, until the results come.
- A search reloaded while it was still running showed no percentage or time left for its first 3 seconds, though it showed one before the reload. It now shows it at once.
- On a phone, on a reload of a search scrolled down, or coming back to one, the search box showed under the top bar as if you had scrolled up. It now shows only when you scroll up.
- On a phone, scrolling back up to the top of a title's page, the path docked under the top bar showed for a moment under the bar as it let go. It now goes back into the page at once.
- In Chrome and Edge, on a busy computer, the top bar could show for a moment with every tab's name and none selected. The page now appears once the bar is ready.
- Some on/off switches, in **Settings**, Reading mode's **Display**, the export window and the notes' copy settings, put **On** first. Every switch now reads **Off**, then **On**.

## 3.3: Audio for books, exports with their context, and the Library tab in three parts

### Enhancements

- **Audio for books.** **Match**, on the **Library** tab, finds which audiobook reads which book from their sentences. A book paired with its audiobook then plays that audio: **▶** on its lines in **Media**, **▶** in Reading mode's top bar, which plays the chapter from the sentence on screen, and **▶** on its favorites and reading notes in **Saved**.
- **Exports with their context.** **Include the context** adds the lines around each favorite and reading note, each with its own **▶** in the page with audio, a book's from its audiobook. What an export wrote shows **Exported** and the day, and **Tick not exported** ticks the rest.
- **The Library tab in three parts:** **Overview** (**Index library**, the index by media, the library check at a glance and the workers), **Folders** and **Library Check**.
- **Easier title searches.** In the title filters, spaces and the name dot ・ no longer count, and each word you type can be in the title or the author, in any order: 夏目漱石 finds 夏目 漱石. This works in the **Media** list, Search's title list, a work's page, Custom's title search and Reading mode's **Contents**.

**Audio for books**

- **Match** reads up to 30 sentences of each audiobook, one from each stretch of it, and looks for them in the books. A second edition is paired as well, and a book written with other kanji is found by the sentences' readings. The card lists the pairs, and says when the index has changed since they were found.
- In **Media**, a paired book's chapter plays on through the chapter, past the lines its audiobook does not say. A line it says in several sentences plays them all.
- A paired book's lines in **Content** results in **Media** have **▶** too.
- In Reading mode, the sentence playing is lit and kept on screen; in paged view the page turns with it. Notes, the saved place and a selection stay as they are.
- On a reading note, **▶** plays the sentences its quote stands on, whole.
- Where two editions of a book's audiobook read the same part, a clip an export takes from the second one names that edition under its player.

**Saved and exports**

- **Select**, in **Favorites** and now **Reading notes**, gives each item a checkbox, and a bar at the bottom counts the ticks, with **Tick all**, **Untick all**, **Tick not exported**, **Export** and **Done**. Another pane, or leaving **Saved**, ends it.
- **Include the context**, on by default: a favorite gets the three lines before and after it that Search's context shows, a reading note the sentences around its quote. In `.txt` the saved line is marked with `▶`, and in `.md` it is bold. **Include the context's audio** is on by default too.
- The export window says how many items take their audio from an audiobook.
- The **Exported** day is kept after a restart: a favorite's in the browser with the favorites, a note's in the notes file.

**Search and Media**

- After the update, the names inside the works are prepared once more for the title filters, in the background: under a second on most libraries. Until then, a filter in **Media** shows the works, then the names below them once ready.
- An audiobook shows its author under its title in the **Media** list, and the title filters find it by author.
- Names now show furigana too, not only sentences. Where an episode, chapter, folder or file name writes a word's reading in brackets after it, such as 星空（ほしぞら）, the reading shows over the word instead of in brackets: in the **Media** list and on a work's page, in Search's title list, in the title line of a search result and in Reading mode's **Contents**. The title filters find the name by the word or by its reading. A bracket that is not the word's reading, such as a translation, stays as written.
- **Chronological** order with search workers takes about 6% less time: 13 s instead of 14 s for て in every media on a library of 2.6 million rows.

**Library**

- **Overview** lists the index by media, largest first, with each one's share and database size. Selecting one opens it on **Folders**, and **Back** returns to the same place.
- The **Library Check** sub-tab shows a dot when its results may be out of date, and the check's duplicates step shows the time left.
- With every media turned off, **Folders** and **Library Check** say so, with a link to **Settings**.

**Tabs and pages**

- Selecting the tab you are already on slides its page to the top, on the same sub-tab, without loading it again. **Saved** and **Library** bring their lists and counts up to date in place.
- **Library**, **Settings** and **Saved** open on the sub-tab last open.
- A search page comes back at the same result after a reload, as it does after **Back**.

**Reading mode**

- Subtitles are spaced like an audiobook's sentences: two subtitles are one line of **Line height** apart, with **Subtitle line spacing** added, so at 0 they sit like the lines of a wrapped subtitle.
- **Image size** works in page view too, for books. **Default** draws each picture at its own size, shrunk only to fit the page, as before. **Custom** fits each picture to a share of the page, from 25% to 100%, starting at 80% as in scroll view. In **Settings**, books have **Image size (paginated)** and **Image size (scroll)**.

### Bug Fixes

- Pages came back after **Back**, **Forward** or a reload showing their top, with the top bar floating, then jumped to where they were left. **Library**, **Settings**, **Saved**, the **Media** list, a work's page and a search now open where they were left, with the bar in place from the first frame.
- A work's page reloaded could come back a few episodes further down. It now comes back at the same line.
- While a page opened, other tabs could show the Search page and a top bar with every label for a moment. A page now shows only its own tab.
- **Saved**, **Library** and **Settings** drew their parts one after another, moving the text each time. They now appear in one go.
- In Chrome, the top bar could show different labels on different tabs, drop a label while a page loaded, and widen under a dialog. The page now uses the browser's own scrollbar, so the bar is the same on every tab.
- Picking a title in Search's title list emptied the results and showed **Searching...** for a moment, and could count every other title again. The results now stay until the new ones are ready.
- A search loaded with a title chosen showed that title alone, then the whole list, then scrolled down to it. The list is now drawn once, at the chosen title.
- A cut-off title in Search's title list no longer showed its full name on hover. It shows it again.
- A result picked with **D**, **A**, **↓** or **↑** could stop under the top bar or the search row, and the first one stayed half hidden. Each result now shows whole.
- A work's page pushed its search box down when its counts arrived. The box now stays put.
- The **Media** list and a work's page left at the top could open slightly scrolled down in a narrower window. They now open at the top.
- Resizing the window or turning a phone moved a **Media** page away from the line on screen. The line now stays.
- In **Media**, the titles of books, audiobooks and Custom sat lower against their tag than those of subtitles and manga. Every title now sits the same against its tag.
- In **Content** results in **Media**, and a Custom folder's search, **▶** was a round button and the tag sat beside the title alone. **▶** is now plain, as on a work's page, and the tag is centred on the title and its line.
- When the server returned an error, Aobana could show an empty library, every media as not set, a loading line that never ended, or an empty pane. It now says the data could not be loaded, or that the index is busy and asks again.
- Settings that could not load said so only in the **Advanced** pane. They now say so in whichever pane is open.
- **Delete database** for a database already deleted from another window said the data could not be loaded. It now says it is already deleted.
- **Settings → Media**: **Delete database** for a media turned off sat right against its switch. It now has the same space as a folder row.
- On a slow computer, the **General** settings pane grew a row about half a second after it appeared. It now appears whole.
- During **Index library**, **Library** and **Settings** could wait 5 s and then show **Custom** pauses as unavailable. They now answer at once.
- The file counts on **Folders** were only updated after a restart, a settings change or an index run. They are now counted again each time the **Library** tab opens, for every media but Custom.
- Several pages loading at once held each other up for seconds while checking whether files needed reading again. They no longer wait for each other.
- **Index library**'s time left for subtitles was about 20% too low throughout. It now follows the files' size.
- Audio that cannot be played only said it was skipped. The notice now gives the browser's reason.
- A link to the **Library** tab's workers could land behind the top bar. It now lands below it.
- Reading mode: a subtitle's time sat too high, or too far to the side in vertical text, when its first line had furigana. It now stays on the middle of that line.
- Reading mode: in Chrome, a drag starting on a paragraph's indent selected nothing. It now selects from the paragraph's first character.
- Reading mode: on a slow computer, the progress bar at the bottom first stretched across the whole width, then shrank to its place. It now appears once, at its own width.
- Reading mode: the power button at the top of **Display** quit Aobana at the first tap. It now opens the same menu as the top bar's **✕**: **Quit Aobana**, after which the next start opens Reading mode where it was, and **Quit and keep tabs**, which leaves the book on screen.
- Reading mode: **Search this work** could show the whole library's count instead of the work's, after the same words had been searched in that media in **Chronological** order or in **Media**'s **Content** results. It now shows the work's count.
- On macOS and Linux, a search made while **Index library** was running could now and then fail and say the data could not be loaded. It no longer fails.
- A damaged index file that still looked like a database made Search find nothing in its media, and **Index library** stopped there every time. **Index library** now keeps the damaged file aside, named `.damaged-` with the time, and builds a new index.
- **Settings → Media**: turning on a media whose default folder overlaps another media's folder was refused, but still made that empty folder. It now makes none.
- One Markdown note in **Custom** that Aobana was not allowed to read stopped **Index library** for all of Custom, and for the audiobooks after it. That note is now listed as failed and the rest is indexed.
- With the databases in a folder whose path has `#` or `?`, every search found nothing, and some paths with `%` made every search fail. Such folders now work.
- On Linux and Windows, a file copied from a Mac whose name has kana such as ブ opened from the index in Reading mode, and its book pictures or manga pages did not load. It now opens from the file.
- On Linux, one file whose name is not UTF-8, such as a file from a Japanese zip made on Windows, stopped **Index library** for its whole media and the media after it. That file is now listed as failed, with a note to rename it, and the rest is indexed.
- On Linux in another language, a new library was made in an English `~/Documents/Aobana`, beside the desktop's own Documents folder such as `~/ドキュメント`. A new library now goes in the desktop's Documents folder; one made before stays where it is.
- On Android, the server wrote times in UTC, so an export's file name could be hours off. It now uses the phone's time zone from the next time Aobana is started after this update.
- On Android, after a few quick tab switches the next tab could take up to a minute to open. It now opens in about a second.

## 3.2: Audiobooks, notes on favorites and exports, and Reading mode from a result

### Enhancements

- **Audiobooks.** Aobana reads audiobooks as a fifth media, beside subtitles, books, manga and Custom. A subtitle timed to an audiobook (`.srt`) is searched sentence by sentence, and with its audio file (`.m4b`, `.mp3` and others) **▶** plays a result from that sentence, then the next. An audiobook also reads in Reading mode, chapter by chapter, with its audio. Audiobooks are off until turned on in the **Settings** tab.
- **Notes on favorites, and exports.** **★** opens a box where a note can go with the sentence, and **Saved** shows each note under its sentence. **Export** saves favorites and reading notes as `.txt`, `.md` or `.html`, or as one page that plays each sentence's audio offline.
- **Reading mode from a result.** **Open in Reading mode**, beside **Open in Media** on a result, opens the work at that sentence, and **Back** returns to the search. In Reading mode, **Search this work** (**Q**, or **Ctrl+F**; **⌘F** on a Mac) lists every sentence of the work that has a word, in the work's order, and goes to the one you choose.

**Audiobooks**

- An audiobook's audio is the audio file of the same name, beside its subtitle or anywhere in the audiobooks folders, or the only audio file beside the only subtitle in a folder. **Settings → Media → Audiobooks** has **Subtitles folders**, and **Audio folders** for audio kept apart. A subtitle without its audio is searched too, with no **▶**.
- Each result is a whole sentence, under its book, volume, chapter and time. A quote the subtitle split at a pause is one sentence, and a quote whose timing starts late starts at its first word or cry.
- The volumes of a series are one title, in the order of their number and part (上 before 下), and chapters are the audio file's own. Where the file gives every chapter the next one's title, each title is put back in its place.
- Every audiobook plays at the same loudness, measured once from its spoken sentences when it is indexed.
- Lines are tidied as the book's text: no space after 。、？！ or a closing bracket, `?` and `!` beside Japanese are full-width, and runs of dots or dashes are written `…` and `――`, as subtitles write them. A search is tidied the same way.
- Lines transcribed from the audio rather than taken from the book carry **＊**. A switch in **Settings → Media → Audiobooks** leaves them out of search results.
- **Only lines with audio** (**♪**), beside the search box, keeps only the audiobook sentences whose audio file is there.
- The player's bar has **Previous line**, **Next line**, **Speed**, **Volume**, **Follow text** and **Repeat**, and with **Autoplay** a result plays on into the next. While audio plays, ← and → step a sentence and Space plays and pauses. The card playing is marked and stays in view, and a phone's lock screen and a headset's buttons control the player.
- **Copy audio** on a sentence copies a link to its clip; pasted into Anki, the card gets the audio.
- **Quit Aobana** stops the audio, and **Quit and keep tabs** lets it play on.
- In Reading mode each sentence has **▶**, which plays on to the end of the chapter, and **Play from here to the end** plays on through every chapter and volume. **Sentence timestamps**, off by default, show each sentence's time. Audiobooks have their own display settings.
- **Pause between sentences**: **Default** plays the audio as it is, and **Custom** waits the time set, 0 to 10 s, after each sentence before the next. It is set for **Search** and **Media**, and apart for Reading mode. **Custom** pauses only where the audio is silent, so no word is cut.
- **Find silences in the audio**, on the audiobooks card of the **Library** tab and on by default, finds where each book is silent during **Index library**, so that **Custom** can pause there. It reads each book's audio once: about 1 to 4 minutes per 100 hours of audio. Until a book's silences are found, **Custom** is grayed, with the reason.
- **Check library** lists audiobook subtitles kept with the shows' subtitles. **Move to Audiobooks** moves them with their audio, **Move back** undoes it, and **Keep as shows** leaves them.
- The first-run setup has an **Audiobooks** switch, and **Index library**'s estimate counts audiobooks: how many, the database's size and the time.
- **Easiest** and **Hardest** in **Media** sort audiobooks with the rest, by the share of their words you know.
- Copying audio, the even loudness, the silences, a quote's start and exports with audio need ffmpeg installed. Playing does not.
- Aobana Reibun reads audiobook sentences only where its **Audiobooks** box is ticked. Aobana Reibun 1.9, which has no such box, gets none.

**Saved**

- In the note box, Enter starts a new line, and **Save**, Shift+Enter or Ctrl+Enter (⌘+Enter on a Mac) saves. Removing **★** from a sentence with a note asks first. In **Favorites**, each note has **Edit**, and a favorite without one has **Add a note**.
- **Favorites** has an order menu (**Newest first**, **Oldest first**, **By work**, **With notes first**), a menu of works when the favorites come from more than one, and **Select** to tick favorites for an export.
- **Export** is on each list, on each favorite and note, and on each work in **Reading notes**. **Include where it's from**, when off, leaves out each sentence's title and place. The files go to `Documents/Aobana/Exports` (on a phone, `exports` in the Aobana folder), and a notice opens the file or its folder.
- The favorites file keeps the notes. An import takes the newer note for a sentence already saved.
- Reading mode's **Notes** saves a quote without a memo, and the panel and **Reading notes** list notes and quotes apart.

**Reading mode**

- **Side margin** and **Top and bottom margin**, from 0 to 72 px, and **Content width (scroll)** and **Content height (scroll)** apart. A width or height of 10% now gives the text that size.
- **Paragraph spacing** (books and Custom), **Subtitle line spacing**, and **Card spacing** for manga shown as text, from 0 to 1 line.
- In vertical subtitles, Custom files and manga shown as text, one or two half-width digits, or `!` and `?`, sit side by side in one character's space, and longer numbers and capital abbreviations (`2010`, `NHK`) stand upright. A book shown from its own file keeps that file's layout.
- A paragraph's indent is no longer selected or copied.
- **Quit, and open here next time**, the power button at the top of **Display**, quits Aobana, and the next start opens Reading mode where it was.
- Manga shown as text has a font list, and the keys of books: ← and → turn the page in vertical text, and A and D move in scroll view.
- With text selected, the first click or tap at a page edge clears the selection, and the mouse wheel or a swipe turns no page.
- **Search this work** has **Exact** and **Ruby only**, as Search does.
- With a mouse, Yomitan reads the chapter titles and volume names in **Contents**. On a touch screen a tap opens the chapter, with no lookup.
- The top bar's previous and next chapter arrows made room for **Search this work**. **Contents**, the buttons at a part's end, and [ and ] still move between parts.
- On a phone, page view waits for the browser's address bar to settle before it lays out the page.

**Search and Media**

- A one-word search that matches many lines shows its first page sooner: の, which matches 2.6 million lines, in 1.3 s, and a later page in 0.03 s. Switching between **Recommended**, **Shortest** and **Longest** reads no line again.
- **Go to this sentence**, on each line of **Content** results in **Media**, opens the line on its own page.
- **★** is on **Search** cards only: the lines in the **Media** tab no longer have one.
- An Anki list of known words replaces the other Anki lists of the same decks and note types, and any list whose cards it all counts. The notice says which.

**The app**

- **Settings → Media** shows each media in its own frame, with its folders and settings.
- The keyboard's focus ring is in the accent color.
- The Guide has sections on Reading mode and on **Saved** and exports.
- The menu and furigana buttons have a name for screen readers.
- On a phone, **Settings** leaves out **Hide top bar (hover top)**, which needs a mouse.
- The terminal shows fewer lines: no burst of update checks at start, and nothing after quitting.

### Bug Fixes

- A word written with ～ (as Windows types it) and with 〜 (as a Mac types it) gave different results: う～ん and う〜ん were read as different words. Both are now one word in every search, with no re-index: a library indexed before also finds the lines it read the other way.
- With a title chosen in **Search** and **Subs**, **Books** or **Manga** selected, a new search showed **Something went wrong.** It now shows the results.
- A search stopped by a newer one could leave every later search slower until Aobana restarted. It no longer does.
- A common word sorted **Chronological** started over after 5 s. It now runs to the end: の in **All** takes 9 to 12 s, where it took 10 to 16 s.
- **About … left** under a long search could say a minute for a search of 9 s, and on a phone it could say nothing was left for the last 6 s. It now follows the speed this computer or phone took in its earlier searches, and shows nothing until it can tell. A long search it can't time yet, such as た on a phone, shows how much of it is done, then **Sorting the results...**. **Almost done** also stayed until a long search or index run ended; after 2 s it now says **Taking a little longer...**.
- The **Media** tab's first count could say about 15 s for a count of 0.2 s, and the count for **Easiest** and **Hardest** jumped to 24 s with 4 s left. Both are now close to the real time.
- A damaged or empty database made searches show **Something went wrong.** and stopped **Index library** every time. It now reads as no index, and **Index library** builds a new one, keeping the damaged file under another name.
- On a phone with Aobana in shared storage, **Index library** stopped at once with "Another index writer owns this database." and then did nothing. It now runs. A folder that cannot lock files says so in the run log.
- A title list put 下 before 上 and 後編 before 前編. They now come in order.
- Opening a title in **Media** during **Index library** showed it empty after a while. It now says that indexing is running.
- A **Media** page for a title not in the library, from an old link or a title removed since, was empty. It now says that the title is not in the library.
- With only manga on, in one folder, the first **Index library** asked **Check the library before indexing?**, and **Check first** then started nothing. It now indexes at once.
- When most of a Custom folder's files were missing at once, **Index library** kept them, as it should, but their Markdown pages showed their file names in place of their titles until the files came back. They now keep their titles.
- **Back**, **Forward** and the path's ← and → in **Media** could bring a page back without its search. They now bring it back as you left it, with its search, results and scroll.
- Two open tabs could drop each other's **★**. A **★** or a note in one tab now shows in the others.
- On a phone with the keyboard open, the first tap on a button beside a text field only closed the keyboard. One tap now does what the button does.
- On a phone, tapping a recent search under the search box, or a part's title on a **Media** page, also started a Yomitan lookup. It now only runs the search or opens the part.
- On a phone, a tapped button stayed lit until the next tap somewhere else. It no longer does.
- In Firefox, leaving a page while it loaded (a tab, a link, **Back** or a reload) showed **Something went wrong.** for a moment. The page now waits for the next one.
- After a click on a button, a key that picks another result or turns a page left the focus ring on that button, and Enter pressed it again. The ring now goes, and Enter opens the result picked.
- **Back** to a search opened the context of the card pressed, open or not, and closed the others. It now opens exactly the contexts that were open, with the card at the same height and no other page flashing first.
- In **Media**, narrowing the window could show the search row pinned at the top on two lines, or flicker between one and two. What does not fit is now left out at once.
- In a narrow window, **Exact** and **Ruby only** in **Media** moved to the left when they went under the search box. They now keep the right end, as the sort does.
- Moving the databases to another folder left empty folders behind. It no longer does.
- In **Library**, **Use recommended** under **Workers** left the number saved before in the box until the page was reloaded. The box now shows the recommended number at once.
- On Windows, the installer's last page named the databases' folder as the one that keeps the settings. It now names `%LOCALAPPDATA%\Aobana`.
- A tab kept by **Quit and keep tabs** went on asking Aobana five times a second after it was back. It stops now.
- A window opened at a narrow width could name fewer tabs in the top bar than fit. The top bar now names the same tabs however the window came to its width.
- On a phone, a tab loaded while Aobana was stopped showed Firefox's own error page until **Try Again**. It now shows **Aobana is not running** and loads by itself once Aobana starts.
- A save while another program held the file showed an error page. It now says to close that program and try again; on Windows the save first retries for a moment.
- On Windows, a search or an index run with a character the console cannot print could fail. It no longer does.
- On Linux, Aobana started from the menu with no display exited at once. It now runs.
- A file named as a manga page could run a script as Aobana's own page: an `.html`, or an SVG. A manga page now opens only as an image, and an SVG loads nothing from another server.
- In Reading mode, resizing the window could move the place back by thousands of characters. It now keeps the place.
- In page view, Reading mode's percentage at the bottom fell back on a page that is only a picture: 100% at the end of the text, then 50% on the picture after it. It now keeps the share of the text read.
- Reading mode opened from a folder inside a Custom work saved its place apart, so the work could have two **Continue reading** rows. It now keeps one.
- Code in a vertical book ran past the bottom of the page and over the next page's text. It is now a box drawn across, cut between lines so that each part fits a page.
- A book whose converter left Markdown in a code box showed raw `##` and `**`. Such a box now shows as text, with its headings, bold and lists.
- A window 720 px wide or less on a computer switched Reading mode to the phone layout. Only a phone's touch screen does now.
- **Line height** also pushed subtitles apart, and the cards of manga shown as text. It now spaces only the lines of one subtitle, and **Subtitle line spacing** and **Card spacing** space two.
- In vertical text, a subtitle's timestamp ran into its text. It now keeps a gap.
- In vertical text, the blank lines between a Custom file's verses were narrower than in horizontal text. They are now half a line in both.
- With an accent color, the line a jump lands on stayed lit, then went dark at once. It now fades out, sits in the middle of the page below the top bar, and lights again on a second jump to it.
- With **Scroll to turn page** on, the mouse wheel did not turn manga pages. It now does.
- A book's own styles could override the margins and **Font weight**. They no longer do.
- An installed Japanese font whose name macOS cannot read was missing from Reading mode's font list. It is now listed, and draws the text.
- Reading mode's **Notes** hid **Save** while a long note was typed. It now stays in view.
- In Reading mode's **Notes**, Ctrl+Enter pressed while a Japanese input method was still converting saved the note half-typed. It no longer saves until the text is entered.
- On a phone, **Always show** in **Settings → Reading mode** read "Always sh…". Each button is now as wide as its label.
- On a phone, the Guide left a large empty space below its last section. It no longer does.
- On a phone, a dialog such as the Welcome card could run past the bottom of the screen and hide its buttons. It now fits the screen.
- On a phone, the **Filter by title or author** sheet had a line along its sides and bottom too. It now has one along its top only, as Reading mode's **Display** sheet.

## 3.1: Quit from the page, Yomitan on a phone, and minimized console

### Enhancements

- **Quit from the page.** The **✕** at the right of the top bar quits Aobana. **Quit Aobana** stops it and shows that it has quit; the next start opens **Search**. **Quit and keep tabs** leaves every tab on its page, and the next start uses them again instead of opening a new tab.
- **Yomitan on a phone.** A tap on a menu, a sheet, a title, a row, a link in a book or the Guide's contents no longer starts a lookup, and a long press no longer opens the browser's link menu. With a mouse, titles and rows are still looked up.
- **The console window starts minimized.** The window Aobana runs in (the Terminal on macOS and Linux) starts minimized and comes back by itself if Aobana fails to start. **Console window** in the **Settings** tab shows it again.

**The app**

- Starting Aobana while one of its tabs is still open uses that tab instead of opening another, also after the console window or Terminal was closed. When Aobana comes back on a new build, such as after an update, a kept tab reloads in place and reopens Reading mode at the same page.
- A tab that loads while Aobana is not running says so (**Aobana is not running**) and loads the page by itself once Aobana runs, instead of the browser's error page.
- The browser's **Back**, and a phone's back gesture, close what is open first, the topmost first: a window, a menu, the title sheet of **Search**, the Guide's contents, Reading mode's panels, then Reading mode itself. Only then does it leave the page.
- The filter chip of **Search** can no longer be selected, like a row in **Media**.
- The top bar's tabs have a name for screen readers when only their icon shows.

**Reading mode**

- **Scroll to turn page** (**Swipe to turn page** on a touch screen): when it is off, the mouse wheel, a trackpad and a swipe turn no page in page view; the keys and the page edges still do. It is in Reading mode's display panel and the **Settings** tab, for books, subtitles, manga and Custom, and on by default.
- On a phone, a tap on a page edge turns the page (**Tap edges to turn page**, **Tap zone width**). One of the two switches always stays on: turning off the last one turns the other back on. While text is selected, an edge tap only clears the selection, and the next one turns the page. Moving **Tap zone width** tints both edges.
- The display panel shows the two page-turn switches only where they work: in page view, and for manga in single pages.
- **Content width** and **Content height** are a share of the screen, from 10% to 100%, so the text area stays the same when the font size changes. A window smaller than the text area makes it smaller, down to a thin margin. Scroll view has a size of its own, **Content size (scroll)** in the **Settings** tab. While one of them moves, the margins around the text are tinted. A width or height set in 3.0 goes back to the new defaults: 75% wide, 85% high, 75% in scroll view.
- **Font size** goes from 8 px to 72 px, and **Subtitle timestamps** are on by default. In the display panel, **Subtitle timestamps** is hidden when subtitles are shown from the index (which does not store times).
- **Click zone width** (**Tap zone width** on a touch screen) is 25% by default and goes up to 40%. In page view a zone stops at the edge of the text or the manga page, so it never covers them, and at least a 30 px strip stays free on each side so an edge can always be clicked or tapped without touching the text.
- Notes are copied as plain text by default, with quotes in 「」 (Japanese) or `"..."` (English). A **Copy as Markdown** switch sits beside **Include furigana** in the Notes panel, the **Saved** tab, and **Settings** (shared by every medium).
- Manga shown as text, when its page images are missing or it is read from the index, scrolls in vertical writing, the cards running right to left, and looks more compact. **Writing direction** in the display panel switches it to horizontal writing.
- Custom's .txt and .md files open from the file, and a .md keeps its formatting: bold, italic, strikethrough, highlights, inline code, lists, quotes and code blocks. When the file is missing, the indexed text is shown, with a notice, as for subtitles, books and manga.
- Links in a Custom .md work in Reading mode. A link to a subpage, such as an album's songs exported from Notion, or to another page of the library opens that page, and **Back** returns to the link. A web address opens in a new tab. On a phone, a tap on a link does not start Yomitan.
- **Missing file notice** in the **Settings** tab turns off the notice that Reading mode is showing the indexed text because the original file is missing. It is on by default.
- Going back to a chapter or volume with the arrow keys or the top bar's previous and next buttons opens it where you left it, until Reading mode closes. A chapter not yet opened, **Contents** and the buttons at a chapter's end open at the start.

### Bug Fixes

- On a phone, tapping an open menu or sheet, such as the theme and accent menus in **Settings**, the sort menus, the i+1 menu or the title sheet, made Yomitan look up the page text under it. A tap outside an open menu closed it, started Yomitan and also opened what was under the finger. A tap on a menu now only does what the menu does, and a tap outside it only closes it. With Yomitan's scan key on a computer, the text under an open menu is no longer looked up either.
- On a phone, tapping a title in **Search**, a row in **Media** or the filter chip made Yomitan look up its name, and so did tapping the folder path of **Media**, Reading mode's font list, bookmark names and note places, the Anki deck names, the columns when importing known words, the ✕ of recent searches and filter chips, and the Guide's contents. A tap on them no longer starts a lookup. With a mouse, titles and rows are still looked up.
- On a phone, choosing a section in the Guide's contents made Yomitan look up the text that scrolled under the finger. It no longer does.
- On a phone, jumping to the last sections in the **Guide**'s contents could leave them partly hidden behind the browser's bar. The last section now scrolls to the top of the screen.
- On a phone, tapping a link inside a book, such as the contents or a footnote, started Yomitan. It now goes to the link without a lookup.
- A long press on a title in **Search**, a section of the Guide's contents, or a link inside a book on a touch screen opened the browser's link menu for an address that leads nowhere. It no longer does.
- In Reading mode's page view, changing a setting such as the font size, line height or width could show the text after the page you were reading and put its first lines on the page before. The page you are reading now stays, and a setting changed back shows the same page again.
- In Reading mode's page view, moving a slider such as the width or height could show the start of the next sentence at the end of the page, and leave it there after letting go. The page now ends at a whole sentence while the slider moves.
- Switching a manga from single pages to the scroll strip could move to the next page. It now keeps the page you were on, and the page counter follows the strip as you scroll.
- In Reading mode opened from **Search**, **Back** after following a link reloaded the page and closed Reading mode. It now returns to the link.
- Opening Reading mode on a fresh page load (such as jumping to a bookmark or note from **Saved**, or reloading a kept tab) could land one page early in page view. It now opens on the target page.
- On a phone, the shortcut opened a second Aobana tab, or showed Firefox's last tab, whatever it was. It now opens the Aobana tab last on screen, at the page you left; Chrome reuses the tab it opened for Aobana.
- On a phone, Ctrl-C in Termux, or closing its session, left Aobana running with no session to stop it. It now quits Aobana.
- The phone installer asked to allow Termux *Display over other apps*, which Termux from Google Play does not offer. It now says how to quit Aobana.

## 3.0: Titles in more than one media, and three more accent colors

### Enhancements

- **Titles in more than one media.** A title found in two media, such as an anime and its manga with the same name, is one entry per media in the title list of **Search**, each with its media's badge, and its counts and filter keep them apart.
- **Three more accent colors.** **Settings** has Cyan, Indigo and Gold, eleven accent colors in all.
- Shutting a fold near the end of a page keeps it where it was, instead of moving the page down.
- In the **Haze** theme with an accent color, the sidebar, cards and text boxes take the accent's tint too, not only the page behind them.
- In the **Paper** theme, the ending of a highlighted word in the results (such as the た of 食べた) is darker and easier to read.

### Bug Fixes

- The subtitles badge (**SUBS**, **字幕**) changed color with the accent color. It is now the same blue with every accent color, in **Search** and **Media**.
- Clicking or tapping a fold's or an episode's header several times quickly selected the text below it. It no longer does.
- On a Mac, scrolling past the top of **Search** or **Media** could open a gap under the top bar where the results showed through. The bars now move together.
- Double-clicking a title in the title list of **Search** picked it and dropped it again. It is now picked once.
- On a phone, a thin line of the list showed between the top bar of **Media** and the folder path under it. It no longer does.
- A Custom library indexed on Windows and opened on macOS, Linux or Android showed its `.md` folders empty. They now open.

## 2.9: A faster Easiest and Hardest, and keyboard use

### Enhancements

- **A faster Easiest and Hardest.** The count behind the two Media sorts runs on the index workers set in **Settings**, about 5× faster on a large library, and its figures are kept after a restart. Its notice stays at the bottom right on every tab until closed.
- **Keyboard use.** The dropdowns work with ↓ ↑ Home End, Enter and Escape, and an open window keeps the keyboard until it closes. **Enter** opens the sentence card picked with **D** and **A** in **Media**.

**Reading mode**

- The footer's count, % and bar count the text up to the end of the screen, so a part's last page or screen shows 100%. The saved place and a bookmark's % stay the first character on screen; a manga volume shows 100% on its last page.
- **Contents** shows a file's folders as a tree that opens and shuts, with a filter from 20 items.
- Deleting a note asks once, as in **Saved**. In both, the second **Delete** appears where the first one was, with **Cancel** before it, so notes can be deleted one after another by pressing one place.

**The app**

- **Index library** and **Check library** are grayed while the Easiest and Hardest count runs, and the count waits for an index run or a check to end.
- The notices stack in one column at the bottom right, the newest lowest, with **Saved**'s **Undo** in the same column.
- The tab strips of **Settings** and **Saved** scroll a tapped tab fully into view and take ← → Home End.
- ↓ and ↑ scroll the page when there are no sentence cards, and Escape closes the phone's title sheet.
- Screen readers hear the windows as dialogs, and the search, filter and port fields have names.
- When the server cannot be reached, bookmarks, notes and Reading mode settings, the changes in **Settings** and a search say so, instead of looking saved or leaving the old results.

### Bug Fixes

- Two tabs open on one work could undo each other's bookmarks. Adding or deleting a bookmark, there or in **Saved**, now changes only that bookmark.
- A media folder the app was not allowed to read showed 0 files. The Library and **Settings** now say it cannot be read, and so for folders inside it.
- A media folder renamed or deleted while Aobana ran kept its files in the Library's figures. It is now counted again.
- A `.json` file that is not a word list from Aobana Reibun, such as a reading-data or favorites backup, was read as known words. It is now refused.
- A favorites file from a newer version was accepted, and one too big for the browser's storage showed as imported but was gone after a reload. Both now get the "could not be read" note, and the list stays as it was.
- A `config.json` that could not be read was overwritten with the defaults at the next save. It is now kept as `config.json.bad`.
- With **Match device**, Chrome on Android could show another accent color until the page was touched. It now reads the device's accent again after the page opens.
- On a phone, the app's icon appeared in the gallery. It no longer does.

## 2.8: Bookmarks, Easiest and Hardest, and Settings → Data

### Enhancements

- **Bookmarks.** A work in Reading mode holds up to 100 bookmarks. **B** adds one at the current place, or removes the one there. The bookmark button lists them, newest first; **Contents** has a **Bookmarks** tab beside the contents, and **Saved → Continue reading** lists each work's bookmarks. A 2.7 bookmark becomes the first of the list.
- **Easiest and Hardest.** With known words imported, the Media list sorts by **Easiest** or **Hardest**, and each work shows the share of its words known and of its sentences with no unknown word (i+0) and with one (i+1).
- **Settings → Data.** A **Data** tab holds the known words, the favorites' export and import, and an export and import of reading data (places, bookmarks and notes in one file).

**Reading mode**

- Outside manga a bookmark's place is its chapter and line, so a font or size change keeps it.
- Importing reading data shows what is new, newer here, newer in the file and the same, for works, bookmarks and notes, and offers **Keep newer**, **Merge** (bookmarks from both) or **Replace**. Each import first backs up the reading data in the data folder, keeping the newest 5.
- Importing favorites shows how many are new and offers **Add to these** or **Replace**.
- The browser's Back returns to the place before a jump from **Contents**, a bookmark or a note.
- In vertical text and in manga, the top bar's **Next** is on the left with a left arrow and **Previous** on the right.
- A manga bubble of several OCR lines is one sentence for Yomitan; copying inside one bubble gives one line.
- Screen readers hear the page count on a page turn and the part's title on a part change, and no longer read furigana shown only on hover.

**Known words and i+1**

- The Anki import has **Leave out suspended cards**: a note counts only if one of its cards is not suspended (Aobana Reibun 1.9 or later).
- The Easiest and Hardest count runs in the background, once, then only for the files an index run changed (about 17 s for 4.3 million lines on a Mac), with a progress notice on a large library.

### Bug Fixes

- A link in a book, such as a note number, could open the page before its target. It now opens the target's page.
- A manga page in Reading mode could show an OCR box twice. It now shows one, by the rule the search index already used.
- Speaker and sound tags in subtitles, such as `（拍手）`, counted as unknown words for i+1 and **Recommended**. They no longer count; a line that is only `（…）` still does.
- Words with rare kanji (CJK Extensions B to J) did not count as words for i+1, **Recommended** and the Media sorts. They now do.
- Kanji of CJK Extension J were not read as kanji in ruby, the reading search and a book's kanji checks. They now are.

## 2.7: Reading notes, the Saved tab, and Appearance

### Enhancements

- **Notes in Reading mode.** **Notes** (or `N`) writes a note or a question at your place in the work, with the selected text as its quote when you select some first. Notes can be jumped to, edited, deleted and listed for the part or the whole work. Copy buttons copy the notes as Markdown with or without quotes, the part's full text, or the current page or area, with or without furigana.
- **Saved tab.** **Favorites** became **Saved**, with **Favorites** (saved sentences, as before), **Continue reading** (every work opened in Reading mode, latest first, with its place and bookmark, filtered by media; ✕ removes a work and **Undo** brings it back) and **Reading notes** (every work's notes, to jump to, copy, edit or delete).
- **Appearance.** **Settings → General → Appearance** sets the theme mode (**Match device**, **Light**, **Dark**), the light and dark theme, an accent color (**Default (blue)**, teal, green, purple, pink, red, orange, gray, or **Match device**) and the language. The accent colors buttons, links, the active tab, search hits and the app icon. The language and theme menus moved out of the top bar.

**Reading mode**

- Custom folders of `.txt` and `.md` files, and those files, have a **Reading mode** button: pages or scrolling, vertical or horizontal text, furigana, bookmarks and notes, as for books.
- One **Layout** setting (**Paginated** or **Scroll**), separate from the writing direction; subtitles default to **Scroll**, other media to **Paginated**. 2.6's settings carry over.
- New settings: **Content height**, **Image size** (books and manga strips), **Hide top bar (hover top)** and **Hide top bar on scroll**.
- The reading position is kept to the character across setting changes, window resizes, layout and direction switches, **Continue reading**, bookmarks, notes and links, and to the line in scrolling layouts, also when pictures load late.
- **Click zone width** and **Click edges to turn page** no longer change which text is on the page.
- A book's blank line is drawn as one blank line in both directions.
- A bookmark or note whose part no longer exists after re-indexing opens at the last place read, with a notice.
- The keyboard shortcuts window has **App** and **Reading mode** tabs and opens on the Reading mode keys while reading; the Guide has a button for it, on phones too.

**Media and Custom**

- **Recently read** sorts the Media list and a Custom folder's subfolders by when each work was last read in Reading mode, with an **Unread** line above the first work not read yet.

**Settings**

- **Settings** has **General**, **Reading mode** and **Advanced** subtabs, and Reading mode's settings show one media at a time.

**Updates**

- Updating from inside Aobana works from 2.2 or newer. The code that only moved settings from before 2.0 and removed files installed by 1.0–1.6 is removed; on an older version, install 2.7 from the release page.

### Bug Fixes

- Books that set their own line height ignored **Line height**. It now applies to every book.
- Vertical text had no gap between paragraphs. It now matches horizontal text.
- Reading mode's font list could include Chinese and Korean fonts. It now lists Japanese fonts only.

## 2.6: Reading mode

### Enhancements

- **Reading mode.** Press **Reading mode** on a show, book or manga page in **Media** (or the reader icon on any episode, chapter or volume) to read from the original file (`.srt`, `.ass`, `.ssa`, `.epub`, `.mokuro`). Books and subtitles offer vertical or horizontal text, paginated or scrolling layouts, furigana controls, themes and bookmarks; manga shows the page images with the OCR text on top, one page at a time or as a vertical strip. Aobana remembers your place per work, and falls back to the indexed text with a notice if the original file cannot be read.

**Reading mode**

- **Settings** has a **Reading mode** card with separate defaults for subtitles, books and manga, shown only for media that are turned on: theme (including **Sepia**), writing direction and default layout for vertical and horizontal text, furigana (**Show**, **Hover / tap**, **Hide**), font (**Default (Noto Sans JP)**, **Serif (device)**, or any Japanese font installed on your device), weight, size, line height, content width, progress bar, edge-click page turning, subtitle timestamps, and manga layout and text boxes. **More in Settings** inside Reading mode opens that media's section, and **Restore defaults** resets the open media's display settings.
- A book's chapter is found in the `.epub` by its text, so it starts at its own heading (also a heading on a page of its own) and ends where the next chapter begins, even when the book quotes the chapter's lines elsewhere.
- Links inside an `.epub` book (contents, notes and back links) open their target, including across chapters. The browser's Back button returns to the place before the link, Forward redoes the jump, and Back from the opening place closes Reading mode.
- A **Contents** drawer lists the work's episodes, chapters or volumes, and a bookmark can be set, jumped to, moved or cleared per work. Skipping quickly through parts cancels earlier loads and opens only the last one.
- A manga volume with no page images shows each page's text on a card using the manga text settings, with furigana that the OCR fused into the line shown as ruby. Double-clicking or double-tapping a zoomed manga page resets the zoom.
- Keyboard shortcuts work throughout Reading mode: arrow keys and `A`/`D` turn pages or scroll (holding a key in a scrolling layout scrolls steadily until released, and `↑`/`↓` or `←`/`→` step between parts depending on the layout), `[` / `]` switch parts, `T` opens **Contents**, `B` opens bookmarks, `F` cycles furigana, `S` opens **Display**, `0` resets manga zoom and `Esc` closes open panels or Reading mode.

**Media and Custom**

- Custom is faster on large libraries: Markdown titles are cached instead of scanned per result, a folder's **Content** search reads only that folder's lines, and single-file folders are found in one pass.

**Library and indexing**

- An **Index library** run where nothing changed finishes sooner: each file is checked once, no extra indexing processes start, and Custom skips re-reading Markdown pages and clean-up passes. Indexing also skips the ruby pass on subtitle and manga lines that contain no `(`, and finds each book sentence's furigana once instead of twice.
- **Check library** cleans each subtitle line once instead of twice and reads the file list once.
- A book page that only shows a part's title, above the chapters of that part, is no longer indexed as a chapter of its own. This applies to newly indexed books; books already in the index keep their chapters until they are read again.

### Bug Fixes

- A damaged pending book filter file (for example after an interrupted run) stopped every later book index run until it was deleted by hand. Aobana now sets the damaged file aside and logs it so indexing can continue.
- A `.mokuro` file saved with a UTF-8 byte order mark (BOM) could not be read. It is now read normally.
- With Custom on, the time left shown under **Preparing the names inside the works...** in **Media** did not count Custom's files.

## 2.5: See what a title search found

### Enhancements

- **See what a title search found.** Every title search shows the matching part of each name in bold: the Media list, a work's episodes and chapters, the Search sidebar's titles, and Custom's folders, files and headings.
- **Folders first in Custom.** A Custom page's **Titles** filter lists the folders whose name matches first, then the files whose own name matches, under **Inside the folders**.

**Media and Custom**

- The names inside the works are saved beside the databases, so after the first start the Media list's **Titles** filter finds them in seconds: 3.1 s on a library of 127,978 subtitle files and 590,495 chapters, where 2.4 took 36.7 s at every start.

### Bug Fixes

- On a large library, the Media list's **Titles** filter could take half a minute or more to answer, and longer while a word was typed with a Japanese input method. It now answers at once with the works and shows **Preparing the names inside the works...** with the time left, then adds the names inside the works when they are ready.
- A book's chapters matched the Media list's **Titles** filter by the book's author, so a filter for an author listed every chapter of their books under **Inside the works**. A chapter now matches by its own name; the books still match by author.
- A book's chapter in search results could show without its author until Aobana was restarted.
- On a Mac, a folder spelled in another case than one already chosen (`SUBS` beside `subs`) was accepted in the **Settings** tab as a second folder. It is now refused, as on Windows.
- Werkzeug, the library Aobana's server runs on, is updated to 3.1.9, which fixes how it checks file paths on Windows.

## 2.4: Search the lines in the Media list

### Enhancements

- **Search the lines in the Media list.** The Media list now has **Titles** and **Content**, as a work's page does. **Content** searches the lines of every work on the tab, with **Exact** and **Ruby only**, and a hit opens its work at that line.
- **Find names inside the works.** The Media list's **Titles** filter also finds the episodes, chapters, volumes, and Custom folders and files whose names match, listed under **Inside the works** after the works. An episode, chapter or volume opens its work with that file open.

**Media and Custom**

- A show's page has a **Specials** group, after **OVA** and before **Movies**, for files marked as specials (`SP`, `S00E01`, スペシャル, 特別編 and the like).
- A page's search in **Media** comes back only with the browser's Back, Forward or reload. A page opened by a click (the path, a row, a tab) opens at the top with an empty search box.
- A **Content** hit on a Custom folder page opens its file at that line.
- A Custom folder page loads its next 500 rows as you scroll, as the rest of **Media** does.

**The page**

- **Read more** in the window shown after an update opens the changelog in Aobana. The changelog's **View on GitHub** opens the release page.

### Bug Fixes

- On a show's page, an episode with a season mark (`S01E01`) went to **Movies** when its title or the show's name held a word for a film. It now stays in its season. 映画 before another kanji (映画館, 映画祭) is no longer read as a film, and `OAD`, `OAV` and `OVA01` count as OVA.
- Some Notion exports write a folder twice on disk. In such a Custom folder, a **Content** hit opened a page that showed the folder twice in its path and failed to load. The hit's title, the Search card's title and Aobana Reibun's lookup showed the folder twice too.
- A word typed with a Japanese input method in a Custom page's **Titles** box did not filter until the page was reloaded. It now filters when the word is confirmed.
- At phone width, scrolling a work's or folder's page swapped the search row's chips and the **Titles** | **Content** switch between lines, and switching between **Titles** and **Content** moved the list by a pixel or two.

## 2.3: Sort a file's sections

### Enhancements

- **Sort a file's sections.** The sort menu on a Custom file page now orders the file's sections, by title or by number of lines. A file opens in its own order until you sort it.

**Search**

- The kanji reading list that search by reading uses is updated: it gives readings for 46,170 kanji, where 2.2's gave 44,450.

**Media and Custom**

- **Most entries** and **Fewest entries** are offered only where they change the order: in **Media** when the titles listed hold different numbers of episodes, chapters or volumes, and in a Custom folder when its items hold different numbers of files.
- A card's context opens only the database of its own media: one for a manga or Custom line, where 2.2 opened all four.

**Library and indexing**

- An index run no longer reads the whole Sudachi dictionary (217 MB) to check it while the dictionary's size and modified time are as recorded.

**The page**

- Search results and the reader's lines no longer light up when the mouse passes over them or when they are tapped. Folders, section headers, menus and buttons still do.

### Bug Fixes

- With **Exact** on, a search by reading such as `行く＝ゆく` missed a word in a book when the book's furigana sat inside the word: 飛行(とびゆ)く, shown as 飛行く with its furigana.
- In a Custom folder, a new sort left the page where it was scrolled. It now goes to the top, as in **Media**.

## 2.2: Copy a sentence, and smaller search pages

### Enhancements

- **Copy a sentence.** A copy button on every Search card copies the sentence with its furigana, while furigana is shown, and the search match in bold, as Aobana Reibun puts it on a card. Pasted into Anki or another rich editor, the ruby and bold stay; pasted as plain text, the reading follows its word in （）.
- **Smaller, faster search pages.** A page of results is less than half the size it was, and **Longest** shows its first 100 cards sooner; more load 500 at a time as before.
- **Exclude one written form.** An exclusion in quotes, `-"なる"`, leaves out only the lines with なる written as it is; `-なる` still leaves out every form (なった, なって). On the Search tab and in a Custom title's box.

**Search**

- **Ruby only** searches by reading keep only the places whose reading the author's ruby gives. A place with no ruby, such as なま written in kana for `生＝なま`, is not kept.
- **Add context** on a subtitle card no longer reads every book and manga line when the first search finds it.
- Searches are still kept in memory while Aobana runs. The **Search cache** setting is gone, and the update deletes the cache file an older version made.

**Library and indexing**

- **Index library** with nothing changed no longer reads every file again: a file whose size and modified time are as recorded is skipped unread. After updating, the first run reads every file once more, to record them.
- Indexing loads the Sudachi dictionary once per process instead of twice, reads a changed file twice instead of three times, and writes less per line. A manga index run takes about a sixth less time, and the clean-up rules skip lines that need none of them.
- While a run goes on, the **Library** tab asks only for the log lines it has not shown yet.

**The page**

- The page font is downloaded again only when it changes, not at every update.

### Bug Fixes

- A known word imported from an Anki field whose `<ruby>` has a class was imported with no reading, so it never counted as known. Import such a list again.
- In the **Media** tab's search, a phrase in full-width quotes, as a Japanese keyboard types them, found its words apart, not the phrase.
- In a Custom title's own search box, `約束 -守る` left out only 守る as written. It now leaves out the same lines as the Search tab.
- With Anki open but busy, Aobana said Anki was not open. It now says Anki is not answering.
- One unreadable database, for example after a power cut, kept the **Library** tab at "Loading library information..." forever. The other media's figures now show.
- After an index run that stopped with an error, the **Library** tab blamed a closed window, even after a later run finished. It now says the run stopped with an error.
- During a subtitle index run, each "show more" in **Check library**'s results rebuilt the whole view.
- The **Copy** buttons of the Library log, the Guide and the update notice copied nothing on a page opened from another device, such as a phone on the same network.
- In a Custom title's boxes, the Enter that confirms a Japanese conversion could also start the search.
- Two numbers in **Settings** were written in the browser's number format, not the page's.
- On a phone, a menu wider than its button opened off the left edge of the screen, such as a file page's sort menu.
- On a phone, the search results could end in a screen of blank space after the keyboard was closed with the search box still selected.
- On a phone, Custom's sort stays at the right end. On the next line it sits under **Titles** / **Content**, one gap below it; docked at the top, it takes the switch's place.

## 2.1: Title counts that match the results

### Enhancements

- **Title counts match the results.** On the Search page, the number beside each title is the number of sentences its list shows, and **All** is their sum. A line that a title repeats, such as a line of the opening in every episode, counts once, except under **Chronological**, which lists every line.
- **Faster searches on a large library.** A new search takes over the search processes within about 2 seconds, instead of waiting for the one it replaces. A search by reading inside one title reads only that title's lines: under a second on a 142 GB test library, where 2.0 took 31 seconds.

**Search**

- **Index library** and **Optimize tables** mark the lines each title repeats, so the counts can leave them out without reading the text. The marks take about 6.7 MB for 53.6 million subtitle lines; on 12 processes the first build took 15 seconds for those lines and 2.5 minutes for 137 million book lines. Later runs redo only the titles whose files changed.
- Until **Optimize tables** has run, a picked title's count can include its repeated lines; a note under the search bar then gives its number of sentences.
- After a search, Aobana stays ready for the next one for 1 minute, not 5, so the memory it holds for that (about 1.3 GB with 12 search processes) is freed sooner.
- A search that only excludes words, like `ーっ`, says so and how to search for it, instead of finding nothing.

**Library and indexing**

- After updating from 2.0, press **Optimize tables** in the **Library** tab once to build the marks; a notice asks for it. From 1.9, run **Check library**, then **Index library**.
- When the recommendations of **Check library** are not saved yet, **Index library** first says how many duplicates and files the check recommends leaving out and how many subtitles to read again, and which buttons save them. **See check results** goes to them; **Index anyway** carries on.
- **Convert to UTF-8** keeps each original file at its own folder and name inside the `backups/encoding` folder of Aobana's data folder, such as `backups/encoding/Show/ep01.srt.bak`.
- **Index library** shows the marking as **Finding repeated lines...** with the lines done, and its time estimate counts it.
- Where the Library's progress shows two numbers, it says what they count: lines or files.
- The notice asking for **Optimize tables** says what the index gains, appears again for a later version that needs it, and its **Open Library** button goes straight to **Optimize tables**.
- Updating from 1.9, the notice asking for **Index library** also says that the **Media** tab's subtitle list appears once it has run.
- Backups made by 2.0's **Convert to UTF-8** move to the new folders at start, file by file, while the page is already open.

**Media and the page**

- On a phone, the sheet of titles on the Search page is 65% of the screen high, not 85%.
- The **Media** list shows "Loading..." until its first answer.

### Bug Fixes

- Under **All**, a line found in two titles was listed once, under the first title only.
- On an index from before 2.0, not yet rebuilt by **Index library**, each search process first read every line with ruby before searching: on a 142 GB test library, over 21 minutes and 11 GB of memory each.
- The time left for a search by reading was guessed from the database's size: on a 142 GB test library it said 840 seconds at the start and rose to 1,121. It now follows the search: about 65 seconds at the start of a search that takes 110.
- A search by reading for an adjective, like `辛い＝からい`, also found its stem in kana where those kana were another word, such as the から of 暑いからさ. Inflected forms in kana, like からそう or からすぎる, are still found.
- A search in kana left the kanji it found unmarked when the book gave each kanji of the word its own ruby: かみ in 紙吹雪 (かみふぶき).
- A manga series or a Custom folder picked before searching could leave out a few volumes or files that **Index library** had read again.
- With nothing searched, **All** in the title list showed 0.
- On a phone, the search box's example did not fit in the box. It is now `見る, 丸=がん, 飲む -酒`.
- On a phone, the changelog window's buttons were at the very end of the changelog. They now stay at the top beside its title, and the text scrolls under them.
- On a phone, the scrollbar of the title sheet ran past its rounded top corner.
- With Custom on, **Index library** took longer with every `.txt` and `.md` file even when none had changed, growing with the square of their number: 25.6 seconds for 16,000 files, now 6.4.
- In **Media**, Custom's **Content** search and the search in a file did not take `ー` before a word as an exclusion, `- ない` as one exclusion, or a compatibility kanji such as U+FA5B as its ordinary form, 者 (U+8005).
- A title's page in **Media** waited for the Media list's count before listing its episodes, chapters or volumes: after an index run, until the whole list was counted, and on an index from before 2.0, forever.
- On an index from before 2.0, the **Media** list asked Aobana for its state every 0.7 seconds for as long as the page was open, in a background tab too.
- **Convert to UTF-8** refused a file when an earlier backup of it did not match. Another original at the same path is now kept beside the first, as `ep01.srt (2).bak`.
- `/api/search` with an empty query and a Custom title answered with an error instead of the title's lines.

## 2.0: i+1 sentences, search by reading, and Custom

### Enhancements

- **i+1 sentences.** Load the words you know (a word list, an Anki export, Jiten, Migaku, or your Anki decks through Aobana Reibun 1.2). **i+1 first** and **i+1 only** bring forward the sentences where the searched word is the only one you don't know, and each result shows how many of its words you know.
- **Search by reading.** Join a word and its reading to find only that reading: `好く＝すく`, or `丸＝がん`, which also finds 弾丸. **Ruby only** keeps the lines where the reading is the author's own furigana.
- **Custom.** Your own `.txt` and Markdown (`.md`) files are a fourth media, searched and read like the others. Each folder is a category, and a Notion export keeps its pages' order.
- **Several folders per media.** Each media can read from more than one folder, added and removed in **Settings**.
- **Library check.** Duplicates are grouped with one recommended copy each, subtitles that are not UTF-8 can be converted with a backup kept, and nothing is saved until you press **Save choices** or indexed until you press **Index library**.
- **Open in Media.** The Media icon on a search result opens the Media reader at that line.

**Search**

- **i+1** has its own menu beside the sort, shown once a known-word list is loaded. Under **Recommended**, **i+1 first** lists the i+1 sentences, then those with one other unknown word, then two. For a word you already know, an i+1 sentence is one with a single other unknown word.
- Every result shows its known words (**5/8 known**) when a list is loaded, with i+1 off too. A switch in **Settings** hides the counts.
- Search by reading takes a dictionary form (`行った＝おこなう` searches 行う), a leading kana (`お茶＝ちゃ`), and readings with pitch marks or dots (`たべ↓る`, `た・べる`). A reading guessed by the dictionary rather than written by the author is underlined with dots.
- A search by reading looks only at the lines that hold the word's kanji, so it stays fast. 2.0's index is about 8% larger than 1.9's.
- A search right after another one starts faster: Aobana stays ready for 5 minutes after the last search.
- Extra spaces, full-width spaces, and spaces after `-` or around `＝` no longer change a search.
- In a Japanese query, `ー` (the long-vowel mark, which the `-` key types with Japanese input on) before a word excludes it like `-`, so there is no need to switch to half-width.
- Recent searches each have a ✕ to remove them; 20 are kept.
- A result's context shows the 3 lines before and after it, in every media.

**Known words**

- **Settings** has a **Known words** card: import a list with a preview and a choice of column, see your lists, and remove one.
- **Import from Anki** reads your decks through Aobana Reibun 1.2 while Anki is open: choose the decks, which cards count (mature at 21 days by default) and each note type's word and reading fields, with a live count. **Update from Anki** reads the same choice again.

**Custom**

- An Explorer-style browser with a Titles and Content search, a reader with ★ on each line, and a sort menu.
- `漢字(かな)` written in a text file is shown as furigana and searchable by its reading; a switch in **Settings** turns it off.
- Spaces at the start and end of each line are trimmed by default; a switch in **Settings** keeps them.
- Markdown headings are sections; marks, links, images and table borders are left out.
- **Check library** finds Custom's duplicates, files with no Japanese, bilingual files, and files that are empty or have no line breaks.

**Library and indexing**

- Subtitles are read strictly as UTF-8, UTF-16, Shift-JIS, EUC-JP or ISO-2022-JP, by their real format whatever the extension, and **Check library** says why a file can't be read.
- **Convert to UTF-8** first saves the original files to the `backups` folder in Aobana's data folder, and the window shows its full path. Uninstalling never deletes it.
- On Windows, uninstalling can now also delete the Manga and Custom folders and your known words. One box ticks every media folder. A folder you chose yourself is never deleted.
- **Index library** shows its phase and the time left.
- Files you marked in **Check library** to be read again are listed, and the next **Index library** reads them.
- The time estimate before indexing counts the files to read again, and manga and Custom too.
- A media's folders are read in the order listed. A file at the same path in two of them is read from the first, and **Check library** lists it.
- A folder can't be added if it is, holds or sits inside another media's folder; the message names that folder.
- A media turned off in **Settings** is never indexed or checked.

**Reading files**

- Subtitles with HTML ruby show it as furigana.
- A subtitle's full-width `漢字（かな）` is drawn as furigana where it reads as one.
- `.ass` times are read as a video player reads them, and a line that ends at or before its start is left out.
- ♫, ♩ and 🎵 lines are left out like ♪; dashes, middle dots and runs of dots are stored in one form.
- Chinese credits and notes are left out, and a Japanese line with one simplified character is kept.
- Books: contents pages label chapters better, and when two quotes share a paragraph (「…。」「…」), each is its own line.
- A book whose pages are copy-protected (DRM) is listed by **Check library**, not indexed.
- Manga: furigana that the OCR read as part of the line is shown as furigana again.

**Media and the page**

- Media remembers where you were, and a show's seasons, OVAs and films are grouped.
- Every Media detail page has a path bar with ← and →, docked under the top bar while you scroll.
- A Media page ends with "No more results" once nothing more is loading.
- On a phone, the Search page's titles open in a sheet from the bottom, and the search row hides while scrolling down.
- Esc closes every window the way its **Cancel**, **Later** or **Close** button does, so nothing starts or changes by accident.
- The **Guide** has a **Contents** button and sections for i+1 and Custom.

### Bug Fixes

- **Stop** did not reach a run that was still reading files, cleaning up or optimizing tables, and indexing processes could outlive Aobana. **Stop** now answers within a second and keeps everything indexed up to there; the next **Index library** carries on from where it stopped.
- A search during an index run could show no results instead of saying the index is busy.
- On a large library, **Check library** sent its whole report to the page (341 MB on a 128,000-file test library), which froze it while loading. The results now come as counts, and each list's rows 200 at a time.
- A query of symbols alone, like `♪`, found nearly every line instead of the lines that hold it.
- An `=` in a query was dropped, so `2+2=4` found unrelated lines.
- A word typed alone could be searched as another word: 好く found いい and よい.
- **Chronological** listed a show's files by file name, so its seasons, OVAs and films were mixed. They now follow the Media tab's order.
- A tap on a button, tab or menu could open Yomitan.
- Books: text placed directly on a page, outside a paragraph, was not read.
- A long sentence searched as typed often found nothing, while the same sentence ending in 。 found it.
- A search with an exclusion that held the searched word, like `チェーン -チェーンロック`, dropped every line.
- A word split by a symbol was found as the word: `海賊船` found （海賊）船.
- A `"` inside a word made the search find nothing.
- With **Exact** ticked, `?` and `!` typed half-width found no subtitle line.
- Opening a line in a very large book index could take minutes.
- macOS `._` files showed as empty episodes.
- Captions written inside `[…]` were not read.
- A book with a placeholder title, or a title wholly in square brackets, showed an empty title.
- Book titles with `～` or `－` were sorted as if those were missing.
- After a re-index, only the first 5,000 Favorites were matched to their lines in the new index.
- **Optimize tables** was offered for media that **Index library** reads again anyway, and "Table optimization finished." appeared twice.
- An update download without a SHA-256 digest was installed unchecked; it is now refused before it is downloaded.

## 1.9: Open folder scrolls to the file

### Enhancements

- Updating from inside Aobana works from 1.4 or newer. The code that only moved files and settings from 1.3 and older is removed; on an older version, install 1.9 from the release page.

### Bug Fixes

- **Open folder** on Windows scrolls to the selected file, which 1.8 could leave out of view.
- **Open folder** on a show's or manga series' page opens the deepest folder that holds all its files, so a show kept in a single season folder opens that season folder.
- The folder icon on a title's episode and volume rows in **Media** sits level with the row's arrow.

## 1.8: Open folder from Media and Search

### Enhancements

- **Open folder.** A title's page in **Media** has an **Open folder** button that opens the folder holding the title. A folder icon on each episode or volume, and on each Search result, opens its folder with that file selected, ready to open in the program you choose. On Linux the folder opens without the file selected, and on Termux the buttons are hidden.

### Bug Fixes

- The Japanese **Guide** names Anki's menu 「ツール」, as a Japanese Anki shows it, in the Aobana Reibun section.

## 1.7: Safer indexing, duplicate selection, and organized source code

### Enhancements

- **Aobana Reibun.** A new Anki add-on fills cards with example sentences and media from Aobana, Nadeshiko and Immersion Kit. The **Guide** tab's **Anki add-on: Aobana Reibun** section explains how to install it.
- **Safer library indexing.** When more than half of a media library's indexed files are missing, Aobana pauses their removal and asks you to confirm. A file that is present but cannot be read keeps its existing index and is tried again on the next run.
- **Duplicate selection.** **Select all** selects duplicate copies while keeping the chosen original. The button changes to **Deselect all** when every eligible file is selected.
- Furigana rendering handles long sentences in linear time, with the same displayed text and readings.
- Library progress uses structured events so filenames and titles containing line breaks do not interrupt progress reporting.
- The source code is organized into an `aobana` package, with separate search, indexing, and server modules. Run from source with `python -m aobana`.
- Page styles, translations, and scripts are separate files that the browser can cache.

### Bug Fixes

- **Remove anyway** retries only the media whose missing files were held for confirmation.
- Parallel search workers leave the update check and library warm-up to the server.
- Imported and stored Favorites keep supported fields and safe furigana markup.
- Search treats `%` and `_` in excluded terms literally, and title filters match the selected folder exactly.
- Concurrent Settings changes preserve each saved value, and resetting search caches clears title counts too.
- Book titles stored with escaped characters such as `&#12354;` display as text, and image-only books whose pages are all labelled `page` are listed as image-only instead of indexed as text. To find them, **Check library** reads books of up to 200 sentences once more after the update; a 46,859-book test library held 6.
- Request threads release furigana database connections and share a bounded tokenizer pool.
- On Termux, folder paths remain visible while unsupported **Open folder** buttons are hidden.
- Updating from 1.6 removes the earlier root program files. Windows, macOS, Linux, and Termux launchers use the package entry point.

## 1.6: One-time table optimization, image-only book filtering, and faster Settings

### Enhancements

- **Optimize tables** appears beside **Index library** only when an existing subtitle, book, or manga database needs its display-length or furigana lookup table. It includes databases for media turned off in Settings and reads the existing index without rereading files. New libraries and indexes with complete tables do not show the button.
- **Image-only books.** **Check library** lists `.epub` files with no extractable text under **Image-only (no text)** so they can be excluded from the index. **Index library** automatically excludes zero-sentence files and checks them again if they change. Previously short books are read again once to recover chapters missed by older EPUB reading rules; established long books keep their index and library-check cache.
- **Updating an existing library.** After the normal What's New screen, returning users with a database see a one-time reminder to run **Check library**, review its findings, and then run **Index library**. Books with 30% to 50% Japanese among language-bearing lines appear under **Review language** and are left unticked for a decision. **Left out of the index** groups excluded files by the same categories as the check above, and each section has **Select all**.
- The table build uses the chosen indexing worker count, up to all detected CPU threads. The first-use indexing speed popup has been removed; the worker control remains below the Library buttons.
- Settings shows its saved values immediately from a snapshot beside the databases, then refreshes them from the live app.

### Bug Fixes

- The EPUB reader recovers previously short books whose prose sits directly inside `<body>` or in `<span>` and `<br>` runs, and resolves chapter or table-of-contents paths with `..` relative segments (recovering 91 previously empty books — 348,997 sentences across 1,119 chapters — in a measured test library).
- Generic image labels are no longer counted as book sentences. Files already left out of the index remain excluded until restored in Library.
- Table optimization uses the current indexer code when Aobana is started with packaged Python, so it no longer stops after building display lengths because an older furigana helper was loaded.

## 1.5: Filtered search, faster chosen-title search, CPU workers, manga page images

### Enhancements

- **Filtered search and pinned titles.** The **Filtered** switch next to **Exact** controls how title clicks work. It starts off: a click searches one title and scrolls to it. Turn it on to search several titles together. Titles you have chosen stay above a divider until you remove them with their × buttons, click the Aobana logo, or close the browser tab. **All** clears the current choice while keeping those pins.
- **Faster searches within chosen titles.** Aobana reads only the chosen books, subtitle shows, or manga series, then counts matches in the other titles in the background. On the measured large test libraries, a chosen-title search that previously scanned the whole library for minutes returned in under a second. A choice with no matching lines says so immediately.
- **CPU workers for search and indexing.** Separate Settings cards control each worker count. Automatic uses half the usable CPU threads. Long searches can start extra workers after a configurable delay (10 seconds by default, or zero to start them immediately); the remaining search and other-title counting then run across those workers.
- **Manga page images.** A manga result's page number in Search, Favorites, or the Media reader opens its image in a reusable browser tab when the image is available beside the `.mokuro` file.
- **Media and search navigation.** Media sits next to Search in the top bar. Its titles can be sorted by name, episode/chapter/volume count, or line count in either direction. The Media list and search sidebar load 500 titles at a time, and the search options wrap one by one on narrow windows.
- **Moving databases and reading large reports.** Moving the database folder in Settings includes its companion files and shows bytes and time remaining. Check library draws long reports as you scroll and keeps selections across the full report.
- **Long-task notices.** Another Aobana tab wakes when indexing or a library check starts, and notices can be dismissed across tabs. Future manga re-index notices include manga as well.

### Bug Fixes

- Leaving a search tab or starting a new search cancels the old server search, so it does not keep using CPU in the background.
- A chosen title with no results, or one outside the selected media category, no longer starts a whole-library search. Opening a very large library no longer briefly says **Your library is empty** while its first title list is loading.
- **Manga only** indexing starts without a subtitle/book estimate; Check library is disabled for that scope, and the completed run lists manga in its summary.
- An EPUB with an unreadable chapter is listed as failed with the file and reason, and Check library reports it. Older books indexed with no chapters are checked once on the next index run.
- Open folder in Library and Settings now reports a failure instead of appearing to do nothing. On Windows, it opens Explorer directly and brings the folder window above the browser.
- Search worker guidance no longer claims a fixed slowdown above 16 workers; the benefit and memory use depend on the machine and query.
- A direct Termux update from 1.0–1.3 moves the earlier settings and database layout into `data/` and `data/db/` while keeping media files and custom folder choices.

## 1.4: Manga, `.ass` furigana, Settings, in-app setup

### Enhancements

- **Manga.** Aobana searches `.mokuro` OCR text as a third media type, with a folder per series, its own switch, database (`manga.db`), and Media list. Results include page numbers. Aobana uses the text saved by mokuro and puts pages of a spread in reading order.
- **`.ass` furigana.** Small furigana lines are placed over their kanji. The first index run after updating re-reads `.ass` and `.ssa` files; `.srt` files and books stay as they are.
- **Settings tab.** Media, folders, databases, search cache, favorites, port, and reset controls moved out of Library. Each media can be hidden while its index is kept, or its database deleted after a confirmation.
- **Setup in the app.** New installs choose media and folders at first start. Updates from 1.3 or earlier show that setup once with existing folder choices filled in. Reset all settings to default brings it back.
- **Furigana lookups in the index.** An older index builds its lookup table once through Update or an index run. On a measured 122 GB library, this avoided a roughly 20-minute delay when opening a book.
- **Check library.** Files directly in a media folder take priority over copies in subfolders. Duplicate lists have **Invert selection**, and the estimate remains until files change.

### Bug Fixes

- Windows setup can update a running Aobana and can update a per-user install when launched as administrator. Uninstall leaves optional data removal unticked.
- Searching a media type that is off or has no database no longer returns results from another type.
- The sidebar lists all titles again when the chosen titles have no match.

## 1.3: Faster large-library search and search inside a title

### Enhancements

- **Faster searches.** A one-time index table stores displayed line lengths, about 10 bytes per line. Together with the search changes, common-word searches took about 45% less time in the measured library.
- **Optional search cache.** Searches that take a while can be kept on disk, up to 1 GB, to appear at once after a restart. The cache starts off and can be cleared without removing the index.
- **Search inside a title.** An open show or book in Media has a search bar for episode/chapter names and sentence text, with results grouped in reading order.
- **Several titles at once.** Sidebar clicks add or remove titles from the search filter; **All** clears the choice.
- Library shows saved folder counts immediately and updates them in the background. Long indexing and library checks show a notice on every tab. The Guide shows the version and a Changelog button.
- Databases and their companion files moved into `db` inside Aobana's data folder at first start. A custom database folder stayed where it was. Large book libraries gained a chapter table built by the next index run.
- Check library counts steadily and Stop responds promptly; chapters named only by file number show their place in the book.

### Bug Fixes

- Very long EPUB paragraphs no longer break the results page.
- Opening the context around a book line no longer hangs on a large library.

## 1.2: Automatic updates, folder pickers, and settings across ports

### Enhancements

- **Update automatically.** The update window can download, verify, install, and restart Aobana on Windows, macOS, and Linux. Android uses **Update now**. An unsuccessful desktop install starts the old version again.
- The first start after an update shows the release's notable changes.
- **Change folder** opens the system folder dialog on Windows, macOS, and Linux. The text field remains available, including on Android.
- Changing the port keeps browser settings, language, theme, and favorites. **Reset all settings to default** keeps the library and its index.
- The top bar stays visible on every tab. Japanese and English wording was revised, and icon-only controls gained screen-reader labels.

### Bug Fixes

- A search for a lone auxiliary such as `は` finds that form rather than unrelated forms.
- The Windows welcome and what's-new windows keep a consistent text size, and their icon can no longer be dragged away.

## 1.1: macOS, Linux, `.ass` subtitles, and Check library

### Enhancements

- Added an Apple Silicon `.dmg`, a Linux tarball installer, and an AppImage. macOS uses port 5005 because AirPlay Receiver can use 5000.
- `.ass` and `.ssa` Japanese dialogue can be indexed, including bilingual subtitle files; signs, drawings, and other-language lines are left out.
- **Check library** finds non-Japanese subtitles, alternate episode rips, SubPlz output sets, and duplicate books. Ticked files are excluded from the index without being deleted and can be put back.
- Indexing can use several processes, run one media type at a time, estimate size and duration, and warn before adding more than 10 GB. Unreadable files are reported while the rest continue.
- Indexing and Check library can be stopped after a confirmation; completed work is kept so the next run resumes.
- Subtitle titles lose release tags and recognize more episode number formats. Book titles keep volume numbers; chapters follow reading order, including numbered headings in one-chapter books.
- Media and search sidebars load in pages, long searches show time remaining, and short-word furigana is centered.
- Default folders became `Subtitles` and `Books`; a 1.0 update renamed the original defaults once. Android installation creates those folders. Android's update window can skip a version.

### Bug Fixes

- Invisible direction marks and written-out HTML codes are removed from subtitle text.
- Random sorting keeps its order across tab changes, and a cancelled search stops promptly.
- The 1.0 index can be re-read from Library without losing Favorites.

## 1.0: First public release

### Enhancements

- Offline search over your own Japanese `.srt` subtitles and `.epub` books, including conjugations, kana readings, exact matches, and excluded words.
- Furigana on sentences, using book ruby when available, with a one-click visibility switch.
- Context around results and full episodes and chapters in Media.
- Favorites, recommended/chronological/length/random sorting, and media and title filters.
- Japanese and English interface, four themes, keyboard shortcuts, and a phone-sized layout.
- An English/Japanese Windows installer including Python and required packages, with per-user or all-user installation.
- Android installation through Termux and a release check at startup.
