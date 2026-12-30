# Third-party notices

露草 / Aobana is licensed under the GNU General Public License v3.0 (`LICENSE`). The Windows
installer and the macOS and Linux downloads also ship the software below, each under its own
license. The full license text of every package is installed with it: `python\LICENSE.txt` for
Python on Windows, `python/lib/python3.14/LICENSE.txt` on macOS and Linux, and each package's
`<package>.dist-info` folder under `site-packages` for the rest. FFmpeg's is `ffmpeg/LICENSE` on
Windows and Linux; on macOS it is the same text as Aobana's own `LICENSE`. Aobana runs FFmpeg as a
separate program.

| Component | Version | License | Copyright |
|---|---|---|---|
| Python (embeddable package) | 3.14.11 | PSF License 2.0 | © 2001 Python Software Foundation; includes OpenSSL, libffi, SQLite, zlib and others, listed in `python\LICENSE.txt` |
| Python (python-build-standalone, macOS and Linux) | 3.14.11 | PSF License 2.0 | © 2001 Python Software Foundation; built by Astral's python-build-standalone (BSD-3-Clause); includes OpenSSL, libffi, SQLite, zlib and others |
| AppImage runtime (Linux, the `.AppImage` only) | 20251108 | MIT | © 2004–2023 probonopd; includes musl, libfuse (LGPL 2.1), squashfuse, zstd and zlib, each under its own license, listed in https://github.com/AppImage/type2-runtime/blob/20251108/LICENSE |
| FFmpeg (Windows) | 9.1 | GPL 3.0 | © 2000–2026 the FFmpeg developers; built by gyan.dev; source: https://ffmpeg.org/releases/ffmpeg-9.1.tar.xz and https://github.com/GyanD/codexffmpeg/releases/tag/9.1 |
| FFmpeg (macOS) | 9.1 | GPL 3.0 | © 2000–2026 the FFmpeg developers; built by Martin Riedl; source: https://ffmpeg.org/releases/ffmpeg-9.1.tar.xz and https://git.martin-riedl.de/ffmpeg/build-script |
| FFmpeg (Linux) | 9.1 | LGPL 3.0 | © 2000–2026 the FFmpeg developers; built by BtbN; source: https://github.com/FFmpeg/FFmpeg/commit/b19b76de55 and https://github.com/BtbN/FFmpeg-Builds/tree/autobuild-2026-11-30-12-45 |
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

The word and reading lists in `data/ruby/` include data from **JMdict**, **JMnedict** and
**KANJIDIC**, the property of the
[Electronic Dictionary Research and Development Group](https://www.edrdg.org/), used under its
[license](https://www.edrdg.org/edrdg/licence.html), partly through
[JmdictFurigana](https://github.com/Doublevil/JmdictFurigana) by Doublevil. Aobana selected and
changed the entries; they are shared under
[CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). Project pages:
[JMdict](https://www.edrdg.org/wiki/index.php/JMdict-EDICT_Dictionary_Project),
[KANJIDIC](https://www.edrdg.org/wiki/index.php/KANJIDIC_Project).

## Acknowledgments

- **[Nadeshiko](https://github.com/BrigadaSOS/Nadeshiko)** (AGPL-3.0) inspired several of the
  search page's features. No code was copied from it.
- **[mokuro](https://github.com/kha-white/mokuro)** (GPL-3.0) writes the `.mokuro` files that Aobana
  reads for manga. Aobana reads only those files; no mokuro code is included.
