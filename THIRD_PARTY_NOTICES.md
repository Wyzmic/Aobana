# Third-party notices

露草 / Aobana is licensed under the GNU General Public License v3.0 (`LICENSE`). The Windows
installer and the macOS and Linux downloads also ship the software below, each under its own
license. The full license text of every package is installed with it: `python\LICENSE.txt` for
Python on Windows, `python/lib/python3.14/LICENSE.txt` on macOS and Linux, and each package's
`<package>.dist-info` folder under `site-packages` for the rest.

| Component | Version | License | Copyright |
|---|---|---|---|
| Python (embeddable package) | 3.14.11 | PSF License 2.0 | © 2001 Python Software Foundation; includes OpenSSL, libffi, SQLite, zlib and others, listed in `python\LICENSE.txt` |
| Python (python-build-standalone, macOS and Linux) | 3.14.11 | PSF License 2.0 | © 2001 Python Software Foundation; built by Astral's python-build-standalone (BSD-3-Clause); includes OpenSSL, libffi, SQLite, zlib and others |
| AppImage runtime (Linux, the `.AppImage` only) | 20251108 | MIT | © 2004–2023 probonopd; includes musl, libfuse (LGPL 2.1), squashfuse, zstd and zlib, each under its own license, listed in https://github.com/AppImage/type2-runtime/blob/20251108/LICENSE |
| SudachiPy | 0.6.11 | Apache License 2.0 | © Works Applications Co., Ltd. |
| SudachiDict-core | 20260723 | Apache License 2.0 | © Works Applications Co., Ltd. |
| Flask | 3.1.3 | BSD-3-Clause | © 2010 Pallets |
| Werkzeug | 3.1.9 | BSD-3-Clause | © 2007 Pallets |
| Jinja2 | 3.1.6 | BSD-3-Clause | © 2007 Pallets |
| MarkupSafe | 3.0.4 | BSD-3-Clause | © 2010 Pallets |
| itsdangerous | 2.2.0 | BSD-3-Clause | © 2011 Pallets |
| click | 8.5.1 | BSD-3-Clause | © 2014 Pallets |
| blinker | 1.9.0 | MIT | © 2010 Jason Kirtland |
| Beautiful Soup | 4.15.0 | MIT | © Leonard Richardson |
| soupsieve | 4.1.5 | MIT | © 2018–2026 Isaac Muse |
| typing_extensions | 4.16.0 | PSF License 2.0 | © Python Software Foundation |
| Noto Sans JP | — | SIL Open Font License 1.1 | © 2014–2021 Adobe; `static/fonts/OFL.txt` |

The source repository includes only Noto Sans JP from this list (`static/fonts/`, with its
`OFL.txt`); `requirements.txt` names the Python packages, which pip installs from PyPI.

## Data

About two thirds of the rows of `data/ruby/ruby.tsv` (24,693) come from JMdict and JMnedict:
its `jukujikun`, `reading_splits`, `katakana` and `sounds` rows, below.

`data/ruby/ruby.tsv` holds, as its `jukujikun` rows, 3,222 words that JMdict reads as a whole
(他人事 ひとごと, 一人 ひとり), so that a subtitle's reading is never drawn over part of one.

- This product includes data from **JMdict**, the property of the Electronic Dictionary Research
  and Development Group (EDRDG), used under the Group's license
  (https://www.edrdg.org/edrdg/licence.html): Creative Commons Attribution-ShareAlike 4.0. The
  projects' pages: https://www.edrdg.org/wiki/index.php/JMdict-EDICT_Dictionary_Project and
  https://www.edrdg.org/wiki/index.php/KANJIDIC_Project.
- The words were taken from `SpecialReadings.txt` of **JmdictFurigana** by Doublevil
  (https://github.com/Doublevil/JmdictFurigana), version 2.3.1+2026-11-25. Its code is under the MIT
  License, © 2025 Doublevil; its furigana data is under JMdict's license.
- Aobana keeps only the word and its reading, for words of two kanji or more read in hiragana.
- Its `reading_splits` rows (5,901) say which part of a word's reading each kanji takes (文字 も|じ),
  so that a reading search finds it: words from JmdictFurigana's `JmdictFurigana.txt`, and names
  from its `JmnedictFurigana.txt`, which come from **JMnedict**, also the EDRDG's and under the same
  license. Aobana keeps only those where its own split differs, a name only where each kanji's piece
  is a reading Aobana already knows for it.
- Its `katakana` rows (15,302) are katakana words JMdict knows and Aobana's dictionary does not
  (サーヴァント), so that i+1 counts them as words: JMdict's spellings alone, taken from the Yomitan
  build of JMdict (without its names).
- Its `sounds` rows (268) are forms that are only a sound (かちゃかちゃ, はくしょん), so that i+1 does not
  count them: chosen from JMdict's sound words by their meanings.
- `data/ruby/kanji_readings.tsv` lists each kanji's readings with how many dictionaries give each.
  One of those dictionaries is **KANJIDIC** (kanjidic2, 2026-351), also the EDRDG's and under the
  same license: its on and kun readings (the kun without okurigana), taken from the Yomitan build of
  KANJIDIC.
- These rows, and KANJIDIC's readings in that list, are shared under CC BY-SA 4.0 (https://creativecommons.org/licenses/by-sa/4.0/); the
  rest of Aobana keeps its own license.

## Acknowledgments

- **[Nadeshiko](https://github.com/BrigadaSOS/Nadeshiko)** (AGPL-3.0) inspired several of the
  search page's features. No code was copied from it.
- **[mokuro](https://github.com/kha-white/mokuro)** (GPL-3.0) writes the `.mokuro` files that Aobana
  reads for manga. Aobana reads only those files; no mokuro code is included.
