"""Build 露草 / Aobana's Windows installer, and export the public repository.

    python release/build.py              export, bundle, installer
    python release/build.py export       only release/repo/ (the git repository that is pushed)
    python release/build.py bundle       only release/build/app/ (the install image)
    python release/build.py installer    bundle, then ISCC -> release/dist/Aobana-Setup-<ver>.exe
    python release/build.py check        release/repo/ carries no comments but the kept ones
    python release/build.py ci           on a fresh Windows (GitHub's runner): fetch the tools, installer

Run it with a Python 3.14 that has pip and Pillow (for the icon); it also needs Chrome or Edge
(the icon), Inno Setup 7 (the installer) and the .NET Framework 4 compiler every Windows has.
It never installs anything into that Python: the packages go into the bundled one, from the
wheel cache in release/vendor/wheels, with no network. release/vendor/ is not in the
repository; fill it once, and refill the wheels only when requirements.txt changes:

    python-3.14.11-embed-amd64.zip   from python.org (its SHA-256 is PY_ZIP_SHA256 below)
    ffmpeg-9.1-windows.zip           fetched by the first build, from the address in FFMPEG below
    python -m pip download -r requirements.txt -c constraints.txt --only-binary=:all: --platform win_amd64
        --python-version 3.14 --implementation cp -d release/vendor/wheels
"""
import hashlib
import os
import re
import shutil
import stat
import subprocess
import sys
import urllib.request
import zipfile

RELEASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(RELEASE)
# The program's own folder: app/ in the development tree, the top itself in a clone of the repository
APP = os.path.join(ROOT, "app") if os.path.isdir(os.path.join(ROOT, "app", "aobana")) else ROOT
with open(os.path.join(APP, "aobana", "server", "app.py"), encoding="utf-8") as _fh:
    VERSION = re.search(r'^VERSION = "([^"]+)"', _fh.read(), re.M).group(1)
VENDOR = os.path.join(RELEASE, "vendor")
WHEELS = os.path.join(VENDOR, "wheels")
PY_ZIP = os.path.join(VENDOR, "python-3.14.11-embed-amd64.zip")
PY_ZIP_SHA256 = "52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964"
BUILD = os.path.join(RELEASE, "build")
IMAGE = os.path.join(BUILD, "app")
REPO = os.path.join(RELEASE, "repo")
DIST = os.path.join(RELEASE, "dist")
PUBLIC = os.path.join(RELEASE, "public")
CSC = os.path.join(os.environ.get("WINDIR", os.environ.get("SystemRoot", "")),
                   "Microsoft.NET", "Framework64", "v4.0.30319", "csc.exe")
ISCC = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Inno Setup 7", "ISCC.exe")

APP_FILES = [
    "aobana/__init__.py", "aobana/__main__.py", "aobana/paths.py", "aobana/utils.py", "aobana/media.py", "aobana/custom_source.py",
    "aobana/server/__init__.py", "aobana/server/app.py", "aobana/server/launcher.py",
    "aobana/server/routes_search.py", "aobana/server/reader/routes_reader.py",
    "aobana/server/routes_lines.py", "aobana/server/reader/reader_state.py",
    "aobana/server/reader/reader_backup.py",
    "aobana/server/reader/__init__.py", "aobana/server/reader/reader_epub.py", "aobana/server/reader/reader_parts.py",
    "aobana/server/reader/reader_subtitles.py", "aobana/server/reader/reader_audiobook.py", "aobana/server/reader/reader_custom.py", "aobana/server/routes_media.py",
    "aobana/server/library/routes_library.py", "aobana/server/routes_settings.py", "aobana/server/routes_learn.py",
    "aobana/server/update/__init__.py", "aobana/server/update/routes_update.py", "aobana/server/routes_audiobook.py", "aobana/server/audio_cut.py", "aobana/server/audio_mark.py",
    "aobana/server/export/__init__.py", "aobana/server/export/routes_export.py",
    "aobana/server/export/export_lines.py", "aobana/server/export/export_page.py", "aobana/server/export/export_upgrade.py",
    "aobana/server/export/export_stream.py",
    "aobana/server/library/__init__.py", "aobana/server/library/library.py",
    "aobana/server/switches.py",
    "aobana/server/browser_handoff.py",
    "aobana/server/library/open_folder.py",
    "aobana/server/reader/reader_manga.py", "aobana/server/library/check_view.py", "aobana/server/update/updater.py", "aobana/server/library/folder_picker.py",
    "aobana/server/system_fonts.py", "aobana/server/keep_awake.py",
    "aobana/server/index.html",
    "aobana/search/__init__.py", "aobana/search/engine.py", "aobana/search/furigana.py",
    "aobana/search/titles.py", "aobana/search/result_cache.py", "aobana/search/media_tab.py", "aobana/search/custom.py",
    "aobana/search/custom_search.py", "aobana/search/custom_pages.py",
    "aobana/search/reading.py", "aobana/search/iplusone.py", "aobana/search/known_words.py",
    "aobana/search/anki_link.py", "aobana/search/coverage.py", "aobana/search/audiobook.py",
    "aobana/search/lazy_order.py", "aobana/search/pairing.py", "aobana/search/wildcard.py",
    "aobana/search/kanji_forms.py",
    "aobana/search/folder_counts.py", "aobana/search/foreground.py", "aobana/search/kept.py", "aobana/search/line_firsts.py", "aobana/search/progress.py",
    "aobana/indexing/__init__.py", "aobana/indexing/indexer.py", "aobana/indexing/epub_indexer.py",
    "aobana/indexing/manga_indexer.py", "aobana/indexing/custom_indexer.py", "aobana/indexing/custom_rows.py",
    "aobana/indexing/manga_fused.py", "aobana/indexing/ass_ruby.py",
    "aobana/indexing/analyser.py",
    "aobana/indexing/estimate.py", "aobana/indexing/custom_markdown.py",
    "aobana/indexing/audiobook_indexer.py", "aobana/indexing/audiobook_input.py", "aobana/indexing/audiobook_voice.py", "aobana/indexing/audio_pace.py",
    "aobana/indexing/source_ranges.py", "aobana/indexing/kanji_table.py", "aobana/indexing/line_repeats.py",
    "aobana/indexing/run_control.py",
    "aobana/indexing/rebuild.py",
    "aobana/indexing/preparation.py", "aobana/indexing/process_tree.py",
    "aobana/indexing/subtitle_input.py", "aobana/indexing/duplicate_rules.py",
    "aobana/indexing/subtitle_ruby.py", "aobana/indexing/speaker_marks.py",
    "aobana/indexing/repair.py", "aobana/indexing/apply_choices.py",
    "aobana/indexing/pending_reindex.py", "aobana/indexing/encoding_repair.py", "aobana/indexing/audiobook_move.py", "aobana/indexing/audio_names.py",
    "Aobana.bat", "aobana.sh", "requirements.txt", "constraints.txt",
    "data/ruby/ruby.tsv", "data/ruby/kanji_readings.tsv",
    "static/app.css", "static/search/search.css", "static/media/media.css", "static/saved/saved.css", "static/library/library.css", "static/windows.css", "static/layouts.css", "static/search/learn.css", "static/reader/reader.css", "static/i18n.js", "static/core.js", "static/saved/favorites.js", "static/theme.js", "static/search/search.js", "static/search/sidebar.js", "static/search/search_bar.js", "static/search/cards.js",
    "static/media/media.js", "static/media/media_title.js", "static/reader/reader_prefs.js", "static/reader/reader_anchors.js", "static/reader/reader_core.js", "static/reader/reader_audio.js",
    "static/reader/reader_layout.js", "static/reader/reader_ui.js", "static/reader/reader_search.js", "static/reader/reader_manga.js", "static/reader/reader_notes.js",
    "static/saved/saved.js", "static/saved/exports.js", "static/media/custom.js", "static/settings/settings.js", "static/settings/backup.js",
    "static/library/library.js", "static/library/library_check.js", "static/guide.js", "static/notices.js", "static/search/learn.js", "static/app.js", "static/alive.js", "static/sw.js",
    "static/player/player.js", "static/player/player-ui.js", "static/player/player.css",
    "static/aobana.svg", "static/fonts/NotoSansJP.ttf", "static/fonts/OFL.txt",
]
NOT_EXPORTED = {}
NOT_EXPORTED_DIRS = {
    "static/icons/": "local launcher shortcut art; never part of the web app or release",
}
PUBLIC_CODE = os.path.join(RELEASE, "public-code")


def public_code():
    versions, dev_only, words = {}, {}, {}
    listing = os.path.join(PUBLIC_CODE, "files.tsv")
    if not os.path.isfile(listing):
        return versions, dev_only, words
    with open(listing, encoding="utf-8") as fh:
        for n, line in enumerate(fh, 1):
            if not line.strip():
                continue
            cells = line.rstrip("\r\n").split("\t")
            if len(cells) != 3 or cells[0] not in ("public", "dev-only", "word"):
                sys.exit(f"build: release/public-code/files.tsv:{n}: expected kind, path, value")
            {"public": versions, "dev-only": dev_only, "word": words}[cells[0]][cells[1]] = cells[2]
    return versions, dev_only, words


PUBLIC_VERSIONS, DEV_ONLY, DEV_WORDS = public_code()
def _ruby_width():
    import ast
    with open(os.path.join(APP, "aobana", "utils.py"), encoding="utf-8") as f:
        tables = next(ast.literal_eval(n.value) for n in ast.parse(f.read()).body
                      if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "RUBY_TABLES")
    return 1 + max(map(len, tables.values()))


TSV_COLUMNS = {"ruby.tsv": _ruby_width(), "kanji_readings.tsv": 3}
PUBLIC_FILES = ["README.md", "README.ja.md", "LICENSE", "THIRD_PARTY_NOTICES.md", "CHANGELOG.md"]
REPO_ONLY = {"README.md", "README.ja.md", "requirements.txt"}
PUBLIC_ASSETS = [f"{view}.{lang}.png" for view in ("search", "search-menu", "search-reading", "search-audio", "media", "reader")
                 for lang in ("en", "ja")]
REPO_FILES = ["termux/install.sh", "termux/aobana-shortcut.sh", "termux/uninstall.sh"]
BUILD_FILES = ["build.py", "launcher/Aobana.cs", "launcher/make_icon.py", "installer/aobana.iss",
               "build_unix.py", "unix/AobanaWindow.swift", "unix/aobana-run.sh",
               "unix/window.py", "unix/install.sh", "unix/uninstall.sh", "unix/aobana.desktop", "unix/Info.plist",
               "unix/aobana.png", "unix/aobana.icns", "unix/dmg/DS_Store", "unix/smoke.py"]
WORKFLOWS = {"github/build.yml": ".github/workflows/build.yml", "github/FUNDING.yml": ".github/FUNDING.yml"}


def step(msg):
    print(f"\n== {msg}", flush=True)


FFMPEG_VERSION = "9.1"
FFMPEG = {
    "windows": ("https://github.com/GyanD/codexffmpeg/releases/download/9.1/ffmpeg-9.1-essentials_build.zip",
                "b9bbbb3acece000cbeec994f856649354e52c773807841e78908374b24d658fd",
                "ffmpeg-9.1-essentials_build/bin/ffmpeg.exe", "ffmpeg-9.1-essentials_build/LICENSE"),
    "mac": ("https://github.com/Wyzmic/Aobana/releases/download/ffmpeg-9.1-macos/ffmpeg-9.1-macos-arm64.zip",
            "1f66e9a690a7f1c9e60b012379f8869c11818d1797f45b21dbb2f2564ba61ae1", "ffmpeg", None),
    "linux": ("https://github.com/BtbN/FFmpeg-Builds/releases/download/autobuild-2026-11-30-12-45/"
              "ffmpeg-n9.1-7-gb19b76de55-linux64-lgpl-9.1.tar.xz",
              "bf268ec74d429d326b1aabcce78012d463f383ada0a2d1c438f9343a753cb1d6",
              "ffmpeg-n9.1-7-gb19b76de55-linux64-lgpl-9.1/bin/ffmpeg",
              "ffmpeg-n9.1-7-gb19b76de55-linux64-lgpl-9.1/LICENSE.txt"),
}


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def rmtree(path):
    def open_up(folder):
        os.chmod(folder, stat.S_IRWXU)
        with os.scandir(folder) as found:
            for one in list(found):
                if one.is_dir(follow_symlinks=False):
                    open_up(one.path)

    def clear_and_retry(func, p, _exc):
        os.chmod(p, stat.S_IRWXU)
        func(p)
    if os.path.exists(path):
        open_up(path)
        if sys.version_info >= (3, 12):
            shutil.rmtree(path, onexc=clear_and_retry)
        else:
            shutil.rmtree(path, onerror=clear_and_retry)


def run(cmd, **kw):
    print("  $ " + " ".join(f'"{c}"' if " " in c else c for c in cmd), flush=True)
    subprocess.run(cmd, check=True, **kw)


def app_source(filename):
    if filename in PUBLIC_VERSIONS:
        return os.path.join(PUBLIC_CODE, filename)
    if filename == "Aobana.bat":
        private = os.path.join(ROOT, "launchers", filename)
        if os.path.isfile(private):
            return private
    return os.path.join(APP, filename)


def check_whitelist():
    missing = [f for f in APP_FILES if not os.path.isfile(app_source(f))]
    missing += [f for f in REPO_FILES if not os.path.isfile(os.path.join(ROOT, f))]
    if missing:
        sys.exit(f"build: whitelisted files missing from the dev tree: {missing}")
    check_public_code()
    unsized = [f for f in APP_FILES if f.endswith(".tsv") and os.path.basename(f) not in TSV_COLUMNS]
    if unsized:
        sys.exit(f"build: {unsized} not in TSV_COLUMNS - say how many columns the loader reads")
    listed = set(APP_FILES + REPO_FILES)
    for folder, pattern in (("aobana", r".*\.(py|html)$"), ("static", r".*"), ("data/ruby", r".*\.tsv$"),
                            ("termux", r".*")):
        top = ROOT if folder == "termux" else APP
        for dirpath, dirs, files in os.walk(os.path.join(top, folder)):
            dirs[:] = [d for d in dirs if d != "__pycache__"]
            for f in files:
                # Finder's folder settings on a Mac, made again whenever a folder is opened
                if f == ".DS_Store":
                    continue
                rel = os.path.relpath(os.path.join(dirpath, f), top).replace("\\", "/")
                if (re.match(pattern, f) and rel not in listed and rel not in NOT_EXPORTED
                        and rel not in DEV_ONLY and not rel.startswith(tuple(NOT_EXPORTED_DIRS))):
                    sys.exit(f"build: {rel} is not in APP_FILES - add it, or say why it stays out")
    check_imports_shipped()
    check_ruby_merged()


def check_public_code():
    stale = []
    for rel, base in sorted(PUBLIC_VERSIONS.items()):
        dev = os.path.join(APP, rel)
        if rel not in APP_FILES:
            sys.exit(f"build: release/public-code/{rel} is a public version of a file that does not ship")
        if not os.path.isfile(os.path.join(PUBLIC_CODE, rel)):
            sys.exit(f"build: release/public-code/{rel} is missing")
        if not os.path.isfile(dev) or sha256(dev) != base:
            stale.append(rel)
    if stale:
        sys.exit("build: changed since their public version was made - make the copy in "
                 "release/public-code/ again and its sha256 in files.tsv:\n  " + "\n  ".join(stale))
    if PUBLIC_VERSIONS:
        sys.path.insert(0, RELEASE)
        import public_split
        differ = []
        for rel in sorted(PUBLIC_VERSIONS):
            data, why = public_split.remake("app", rel, keep_rej=False)
            with open(os.path.join(PUBLIC_CODE, rel), "rb") as fh:
                if data != fh.read():
                    differ.append(f"{rel}: {why or 'other bytes'}")
        if differ:
            sys.exit("build: a public version is not what its saved cut makes from the development "
                     "file - python release/public_split.py check:\n  " + "\n  ".join(differ))
    shipped = sorted(set(DEV_ONLY) & set(APP_FILES))
    if shipped:
        sys.exit(f"build: dev-only files in APP_FILES: {shipped}")


def check_no_dev_words(folder):
    hits = []
    for f in APP_FILES:
        p = os.path.join(folder, f)
        if not os.path.isfile(p) or STRIPPERS.get(os.path.splitext(f)[1]) is None:
            continue
        with open(p, encoding="utf-8") as fh:
            for n, line in enumerate(fh, 1):
                hits += [f"{f}:{n}: {w}: {line.strip()[:90]}" for w in DEV_WORDS
                         if re.search(w, line, re.I)]
    if hits:
        sys.exit(f"build: {len(hits)} dev-only words in the published program:\n  " + "\n  ".join(hits[:40]))
    if DEV_WORDS:
        print(f"  none of the {len(DEV_WORDS)} dev-only words in the published program")


def check_ruby_merged():
    if not os.path.isfile(os.path.join(ROOT, "data", "ruby_dev", "public", "make", "merge_ruby.py")):
        return
    sys.path.insert(0, os.path.join(ROOT, "data", "ruby_dev", "public", "make"))
    import merge_ruby
    with open(os.path.join(APP, "data", "ruby", "ruby.tsv"), encoding="utf-8", newline="") as f:
        if f.read() != merge_ruby.merged_text():
            sys.exit("build: data/ruby/ruby.tsv is stale - python data/ruby_dev/public/make/merge_ruby.py")


def check_imports_shipped():
    lists = {}
    for script in ("install.sh", "uninstall.sh"):
        with open(os.path.join(ROOT, "termux", script), encoding="utf-8") as fh:
            m = re.search(r'^PHONE_FILES="([^"]*)"', fh.read(), re.M)
        lists[script] = set(m.group(1).split()) if m else set()
    phone = lists["install.sh"]
    if lists["uninstall.sh"] != phone:
        sys.exit("build: termux/uninstall.sh's PHONE_FILES differs from install.sh's: "
                 f"install only {sorted(phone - lists['uninstall.sh'])}, "
                 f"uninstall only {sorted(lists['uninstall.sh'] - phone)}")
    roots = ["aobana/__main__.py", "aobana/server/app.py", "aobana/indexing/indexer.py",
             "aobana/indexing/epub_indexer.py", "aobana/indexing/manga_indexer.py", "aobana/indexing/custom_indexer.py",
             "aobana/indexing/audiobook_indexer.py", "aobana/indexing/analyser.py"]
    seen, todo = set(), list(roots)
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen.add(name)
        parts = name.split("/")
        for i in range(1, len(parts)):
            init = "/".join(parts[:i] + ["__init__.py"])
            if init not in seen:
                todo.append(init)
        with open(app_source(name), encoding="utf-8") as fh:
            text = fh.read()
        mods = re.findall(r"^\s*import\s+(aobana(?:\.\w+)*)", text, re.M)
        for pkg, paren, names in re.findall(
                r"^[ \t]*from[ \t]+(aobana(?:\.\w+)*)[ \t]+import[ \t]+(?:\(([^)]*)\)|([\w \t,]+))", text, re.M):
            names = paren or names
            mods.append(pkg)
            mods += [f"{pkg}.{n.split(' as ')[0].strip()}" for n in names.split(",") if n.strip()]
        for mod in mods:
            rel = mod.replace(".", "/")
            for cand in (rel + ".py", rel + "/__init__.py"):
                if os.path.isfile(os.path.join(APP, cand)) and cand not in DEV_ONLY:
                    todo.append(cand)
    if not {"aobana/search/engine.py", "aobana/utils.py", "aobana/paths.py"} <= seen:
        sys.exit(f"build: check_imports_shipped followed only {sorted(seen)} - it no longer reads the imports")

    def on_phone(f):
        return any(f == p or f.startswith(p.rstrip("/") + "/") for p in phone)
    for name in sorted(seen):
        if name not in APP_FILES:
            sys.exit(f"build: the app needs {name}, which is not in APP_FILES")
        if not on_phone(name):
            sys.exit(f"build: the app needs {name}, which termux/install.sh's PHONE_FILES does not download")
    for name in APP_FILES:
        if name.startswith(("aobana/", "static/")) and not on_phone(name):
            sys.exit(f"build: {name} ships, but termux/install.sh's PHONE_FILES does not download it")


KEEP_MODULE_DOC = ("build.py", "make_icon.py", "build_unix.py", "smoke.py")


def _eol(line):
    return line[len(line.rstrip("\r\n")):]


def _strip_py(text, name=""):
    import ast
    import io
    import tokenize
    lines = text.splitlines(keepends=True)
    drop, repl = set(), {}
    for node in ast.walk(ast.parse(text)):
        if not isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        body = node.body
        if not (body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)):
            continue
        if isinstance(node, ast.Module) and name in KEEP_MODULE_DOC:
            continue
        d = body[0]
        first, last = lines[d.lineno - 1], lines[d.end_lineno - 1]
        if first[:d.col_offset].strip() or last[d.end_col_offset:].strip():
            sys.exit(f"build: {name}:{d.lineno}: a docstring shares its line with code")
        span = range(d.lineno, d.end_lineno + 1)
        if len(body) == 1:
            repl[d.lineno] = first[:d.col_offset] + "pass" + _eol(first)
            drop.update(n for n in span if n != d.lineno)
        else:
            drop.update(span)
    text = "".join(repl.get(n, line) for n, line in enumerate(lines, 1) if n not in drop)
    lines = text.splitlines(keepends=True)
    cuts = {}
    for tok in tokenize.generate_tokens(io.StringIO(text).readline):
        if tok.type == tokenize.COMMENT:
            cuts[tok.start[0]] = (tok.start[1], tok.string)
    out = []
    for n, line in enumerate(lines, 1):
        if n in cuts:
            col, com = cuts[n]
            code = line[:col].rstrip()
            if com.startswith("#:"):
                line = line[:col] + "#" + com[2:] + _eol(line)
            elif not code:
                continue
            else:
                line = code + _eol(line)
        out.append(line)
    text = "".join(out)
    tidy = re.sub(r"(\r?\n)(?:[ \t]*\r?\n){3,}", r"\1\1\1", text)
    return tidy if ast.dump(ast.parse(tidy)) == ast.dump(ast.parse(text)) else text


def _strip_hash(text, name="", marker="#", keep="#:"):
    out = []
    for n, line in enumerate(text.splitlines(keepends=True), 1):
        s = line.lstrip()
        if n == 1 and s.startswith("#!"):
            out.append(line)
        elif s.startswith(keep):
            out.append(line[:len(line) - len(s)] + marker + s[len(keep):])
        elif s.upper().startswith(marker.upper()):
            continue
        else:
            out.append(line)
    return "".join(out)


def _strip_iss(text, name=""):
    out, code = [], False
    for line in text.splitlines(keepends=True):
        s = line.strip()
        ind = line[:len(line) - len(line.lstrip())]
        if s.startswith("[") and s.endswith("]"):
            code = s.lower() == "[code]"
        if s.startswith(";:"):
            out.append(ind + ";" + line.lstrip()[2:])
        elif code and s.startswith("//:"):
            out.append(ind + "//" + line.lstrip()[3:])
        elif s.startswith(";") or (code and s.startswith("//")):
            continue
        else:
            if code and "  // " in line:
                line = line[:line.index("  // ")].rstrip() + _eol(line)
            out.append(line)
    return "".join(out)


def _template(s, i, end):
    while i < end:
        if s[i] == "\\":
            i += 2
        elif s[i] == "`":
            return i + 1, False
        elif s.startswith("${", i):
            return i + 2, True
        else:
            i += 1
    return end, False


def _js_comments(s, i, end, css=False):
    spans = []
    prev, word = "", ""
    regex_after = set("(,=:[!&|?{};+-*%<>~^")
    keywords = {"return", "typeof", "case", "do", "else", "in", "of", "new", "delete", "void",
                "throw", "yield", "await", "instanceof"}
    subs, depth = [], 0
    while i < end:
        c = s[i]
        if c == "/" and s.startswith("//", i) and not css:
            j = s.find("\n", i)
            j = end if j < 0 or j > end else j
            spans.append((i, j))
            i = j
        elif c == "/" and s.startswith("/*", i):
            j = s.find("*/", i + 2)
            if j < 0 or j > end:
                sys.exit("build: an unclosed /* comment")
            spans.append((i, j + 2))
            i = j + 2
        elif c in "'\"":
            j = i + 1
            while j < end and s[j] != c and s[j] != "\n":
                j += 2 if s[j] == "\\" else 1
            i, prev, word = j + 1, "a", ""
        elif c == "`" and not css:
            i, opened = _template(s, i + 1, end)
            if opened:
                subs.append(depth)
                depth += 1
                prev, word = "{", ""
            else:
                prev, word = "a", ""
        elif c == "}" and subs and depth - 1 == subs[-1]:
            depth -= 1
            subs.pop()
            i, opened = _template(s, i + 1, end)
            if opened:
                subs.append(depth)
                depth += 1
                prev, word = "{", ""
            else:
                prev, word = "a", ""
        elif c == "/" and not css and (prev in regex_after or prev == "" or word in keywords):
            j, cls = i + 1, False
            while j < end and s[j] != "\n":
                if s[j] == "\\":
                    j += 2
                    continue
                if s[j] == "[":
                    cls = True
                elif s[j] == "]":
                    cls = False
                elif s[j] == "/" and not cls:
                    break
                j += 1
            j += 1
            while j < end and s[j].isalnum():
                j += 1
            i, prev, word = j, "a", ""
        else:
            if c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
            if c.isalnum() or c in "_$":
                word = word + c if prev == "w" else c
                prev = "w"
            elif not c.isspace():
                prev, word = ("a" if c in ")]" else c), ""
            i += 1
    return spans


def _cut(s, spans, keep=None):
    out, last = [], 0
    for a, b in spans:
        if keep and s.startswith(keep, a):
            continue
        ls = s.rfind("\n", 0, a) + 1
        le = s.find("\n", b)
        le = len(s) if le < 0 else le
        if not s[ls:a].strip() and not s[b:le].strip():
            a, b = max(ls, last), min(le + 1, len(s))
        else:
            while a > ls and s[a - 1] in " \t":
                a -= 1
        out.append(s[last:a])
        last = b
    out.append(s[last:])
    return "".join(out)


def _html_spans(text):
    spans = []
    for m in re.finditer(r"<(script|style)\b[^>]*>(.*?)</\1>|<!--.*?-->", text, flags=re.S | re.I):
        if m.group(0).startswith("<!--"):
            spans.append((m.start(), m.end()))
        else:
            spans += _js_comments(text, m.start(2), m.end(2), css=m.group(1).lower() == "style")
    return spans


def _strip_html(text, name=""):
    return _cut(text, _html_spans(text), keep="//:").replace("//:", "//")


def _strip_svg(text, name=""):
    return _cut(text, [m.span() for m in re.finditer(r"<!--.*?-->", text, flags=re.S)])


def _strip_cs(text, name=""):
    return _cut(text, _js_comments(text, 0, len(text)))


def _strip_js(text, name=""):
    return _cut(text, _js_comments(text, 0, len(text)), keep="//:").replace("//:", "//")


def _strip_css(text, name=""):
    return _cut(text, _js_comments(text, 0, len(text), css=True))


def _strip_tsv(text, name=""):
    n = TSV_COLUMNS[name]
    return "".join("\t".join(line.rstrip("\r\n").split("\t")[:n]) + _eol(line)
                   for line in text.splitlines(True))


STRIPPERS = {".py": _strip_py, ".html": _strip_html, ".svg": _strip_svg, ".cs": _strip_cs,
             ".js": _strip_js, ".css": _strip_css, ".swift": _strip_js,
             ".sh": _strip_hash, ".txt": _strip_hash, ".iss": _strip_iss, ".tsv": _strip_tsv,
             ".yml": _strip_hash,
             ".bat": lambda t, name="": _strip_hash(t, name, marker="REM", keep="REM:")}
DEV_NOTE = re.compile(r"§|docs/|task-\d|\b20\d\d-\d\d-\d\d\b|\bthe user\b|verify\.py|measure_state|"
                      r"known-facts|manual-decisions|CHANGELOG \d|\bv[1-8]\.\d\b|subagent|Gemini|"
                      r"\b500[13]\b|\bdev (?:library|Mac|PC|phone|corpus|subtitles|books)\b|ゲーム|media_extra|"
                      r"\b(?!UTF-|SHA-|ISO-|JIS-|EUC-|GPL-|CC-|CP-|MS-|PC-)[A-Z]{1,3}-\d{1,3}\b(?!\.\d)")


def comments(src, text):
    ext = os.path.splitext(src)[1]
    if ext == ".py":
        import ast
        import io
        import tokenize
        for tok in tokenize.generate_tokens(io.StringIO(text).readline):
            if tok.type == tokenize.COMMENT:
                yield tok.start[0], tok.string
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                doc = ast.get_docstring(node, clean=False)
                if doc:
                    for i, line in enumerate(doc.splitlines()):
                        yield node.body[0].lineno + i, line
        return
    if ext in (".html", ".cs", ".js", ".css", ".swift"):
        spans = (_html_spans(text) if ext == ".html"
                 else _js_comments(text, 0, len(text), css=ext == ".css"))
        for a, b in spans:
            yield text.count("\n", 0, a) + 1, text[a:b]
        return
    if ext == ".tsv":
        n = TSV_COLUMNS.get(os.path.basename(src), 0)
        for i, line in enumerate(text.splitlines(), 1):
            extra = line.split("\t")[n:]
            if extra:
                yield i, "\t".join(extra)
        return
    marker = {".iss": r"^\s*(;|//)", ".sh": r"^\s*#(?!!)", ".txt": r"^\s*#", ".yml": r"^\s*#",
              ".bat": r"(?i)^\s*rem\b", ".svg": r"<!--"}[ext]
    for n, line in enumerate(text.splitlines(), 1):
        if re.search(marker, line):
            yield n, line


def public_text(src):
    strip = STRIPPERS.get(os.path.splitext(src)[1])
    if strip is None or os.path.basename(src) in ("OFL.txt",):
        return None
    with open(src, encoding="utf-8", newline="") as fh:
        text = fh.read()
    return strip(text, os.path.basename(src))


def copy_checked(pairs):
    leaks = []
    for src, dst in pairs:
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        text = public_text(src)
        if text is None:
            shutil.copy2(src, dst)
            continue
        with open(dst, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
        for n, note in comments(src, text):
            if DEV_NOTE.search(note):
                leaks.append(f"{os.path.relpath(src, ROOT)}:{n}: {note.strip()[:100]}")
    if leaks:
        sys.exit("build: a kept comment carries a development note:\n  "
                 + "\n  ".join(leaks))
    bad = []
    for src, dst in pairs:
        text = public_text(src)
        if text is None:
            if sha256(src) != sha256(dst):
                bad.append(dst)
        else:
            with open(dst, encoding="utf-8", newline="") as fh:
                if fh.read() != text:
                    bad.append(dst)
    if bad:
        sys.exit(f"build: copies differ from their source: {bad}")
    return len(pairs)


def program_pairs(dest, image=False):
    pairs = [(app_source(f), os.path.join(dest, f)) for f in APP_FILES
             if not (image and f in REPO_ONLY)]
    for f in PUBLIC_FILES:
        if image and f in REPO_ONLY:
            continue
        src = next((p for p in (os.path.join(PUBLIC, f), os.path.join(ROOT, f)) if os.path.isfile(p)), None)
        if src is None:
            sys.exit(f"build: {f} not found in release/public or the repository root")
        pairs.append((src, os.path.join(dest, f)))
    return pairs


def export():
    step(f"export -> {REPO}")
    check_whitelist()
    missing = [f for f in PUBLIC_FILES + [f"assets/{a}" for a in PUBLIC_ASSETS]
               if not os.path.isfile(os.path.join(PUBLIC, f))]
    if missing:
        sys.exit(f"build: release/public is missing {missing}")
    pairs = program_pairs(REPO)
    pairs += [(os.path.join(PUBLIC, "assets", a), os.path.join(REPO, "assets", a)) for a in PUBLIC_ASSETS]
    pairs += [(os.path.join(RELEASE, f), os.path.join(REPO, "release", f)) for f in BUILD_FILES]
    pairs += [(os.path.join(RELEASE, src), os.path.join(REPO, dst)) for src, dst in WORKFLOWS.items()]
    pairs += [(os.path.join(ROOT, f), os.path.join(REPO, f)) for f in REPO_FILES]
    pairs.append((os.path.join(PUBLIC, "gitignore"), os.path.join(REPO, ".gitignore")))
    pairs.append((os.path.join(PUBLIC, "gitattributes"), os.path.join(REPO, ".gitattributes")))
    wanted = {os.path.normcase(os.path.abspath(dst)) for _, dst in pairs}
    if os.path.isdir(REPO):
        for dirpath, dirs, files in os.walk(REPO):
            dirs[:] = [d for d in dirs if d != ".git"]
            for f in files:
                p = os.path.join(dirpath, f)
                if os.path.normcase(os.path.abspath(p)) not in wanted:
                    print(f"  removed stale {os.path.relpath(p, REPO)}")
                    os.remove(p)
    print(f"  {copy_checked(pairs)} files, byte-checked against the dev tree")
    check_published(REPO)
    check_no_dev_words(REPO)


def _kept_comments():
    kept = set()
    workflows = [os.path.join("release", w) if os.path.isfile(os.path.join(RELEASE, w)) else d
                 for w, d in WORKFLOWS.items()]
    for f in APP_FILES + REPO_FILES + [os.path.join("release", b) for b in BUILD_FILES] + workflows:
        p = app_source(f) if f in APP_FILES else os.path.join(ROOT, f)
        if STRIPPERS.get(os.path.splitext(p)[1]) is None:
            continue
        with open(p, encoding="utf-8") as fh:
            for line in fh:
                m = re.match(r"\s*(#:|//:|;:|REM:)(.*)", line)
                if m:
                    kept.add(m.group(2).strip())
    return kept


def check_published(folder):
    kept, left = _kept_comments(), []
    icons = os.path.join(folder, "static", "icons")
    if os.path.isdir(icons) and any(os.scandir(icons)):
        sys.exit("build: private launcher icons must not ship")
    for dirpath, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if d not in (".git", "python", "__pycache__", "assets")]
        for f in files:
            p = os.path.join(dirpath, f)
            if STRIPPERS.get(os.path.splitext(f)[1]) is None or f == "OFL.txt":
                continue
            with open(p, encoding="utf-8", newline="") as fh:
                text = fh.read()
            module_doc = set()
            if f in KEEP_MODULE_DOC:
                import ast
                tree = ast.parse(text)
                if ast.get_docstring(tree):
                    d = tree.body[0]
                    module_doc = set(range(d.lineno, d.end_lineno + 1))
            for n, note in comments(p, text):
                if n in module_doc:
                    continue
                body = re.sub(r"^\s*(#|//|;|REM\b)", "", note.strip(), flags=re.I).strip()
                if body not in kept:
                    left.append(f"{os.path.relpath(p, folder)}:{n}: {note.strip()[:90]}")
    if left:
        sys.exit(f"build: {len(left)} comments would be published (mark one #: to keep it):\n  "
                 + "\n  ".join(left[:40]))
    try:
        display_folder = os.path.relpath(folder, ROOT)
    except ValueError:
        display_folder = os.path.abspath(folder)
    print(f"  no comments in {display_folder} but the {len(kept)} kept lines")


def pinned_requirements():
    pins = {}
    with open(os.path.join(APP, "requirements.txt"), encoding="utf-8") as fh:
        for line in fh:
            m = re.match(r"\s*([A-Za-z0-9_.-]+)==(\S+)", line)
            if m:
                pins[re.sub(r"[-_.]+", "-", m.group(1)).lower()] = m.group(2)
    return pins


def bundle_python():
    py = os.path.join(IMAGE, "python")
    if sha256(PY_ZIP) != PY_ZIP_SHA256:
        sys.exit("build: the embeddable Python zip does not match python.org's SHA-256")
    with zipfile.ZipFile(PY_ZIP) as z:
        z.extractall(py)
    pth = os.path.join(py, "python314._pth")
    with open(pth, encoding="utf-8") as fh:
        text = fh.read()
    if "#import site" not in text:
        sys.exit("build: python314._pth no longer looks as expected; check it by hand")
    text = text.replace("#import site", "import site").replace(".\n", ".\nLib\\site-packages\n..\n", 1)
    with open(pth, "w", encoding="utf-8") as fh:
        fh.write(text)
    site = os.path.join(py, "Lib", "site-packages")
    run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "--no-index",
         "--find-links", WHEELS, "--only-binary=:all:", "--no-compile", "--target", site,
         "--platform", "win_amd64", "--python-version", "3.14", "--implementation", "cp",
         "--abi", "cp314",
         "-r", os.path.join(APP, "requirements.txt")])
    rmtree(os.path.join(site, "bin"))
    return py, site


def check_packages(py, exe=None, wheels_dir=WHEELS, ignore=()):
    code = ("import importlib.metadata as md, json; "
            "print(json.dumps({d.metadata['Name']: d.version for d in md.distributions()}))")
    out = subprocess.run([exe or os.path.join(py, "python.exe"), "-c", code], check=True,
                         capture_output=True, text=True).stdout
    import json
    got = {re.sub(r"[-_.]+", "-", k).lower(): v for k, v in json.loads(out).items()}
    got = {k: v for k, v in got.items() if k not in ignore}
    wheels = {}
    for w in os.listdir(wheels_dir):
        name, ver = w.split("-")[:2]
        wheels[re.sub(r"[-_.]+", "-", name).lower()] = ver
    bad = [f"{k} {v} (wanted {pinned_requirements().get(k) or wheels.get(k)})"
           for k, v in got.items() if v != (pinned_requirements().get(k) or wheels.get(k))]
    if bad or set(got) != set(wheels):
        sys.exit(f"build: bundled packages differ: {bad or sorted(set(got) ^ set(wheels))}")
    for k in sorted(got):
        print(f"  {k} {got[k]}")
    notices = next(p for p in (os.path.join(PUBLIC, "THIRD_PARTY_NOTICES.md"),
                               os.path.join(ROOT, "THIRD_PARTY_NOTICES.md")) if os.path.isfile(p))
    rows = {}
    with open(notices, encoding="utf-8") as fh:
        for line in fh:
            cells = [c.strip() for c in line.split("|")]
            if len(cells) > 3:
                rows[re.sub(r"[^a-z0-9]", "", cells[1].lower())] = cells[2]
    alias = {"beautifulsoup4": "beautifulsoup"}
    stale = [f"{k} {v}" for k, v in got.items()
             if rows.get(alias.get(k, re.sub(r"[^a-z0-9]", "", k))) != v]
    if stale:
        sys.exit(f"build: THIRD_PARTY_NOTICES.md does not list: {stale}")
    print("  THIRD_PARTY_NOTICES.md lists every bundled package at its version")


def add_ffmpeg(system, image):
    url, digest, member, licence = FFMPEG[system]
    path = fetch_checked(url, os.path.join(VENDOR, f"ffmpeg-{FFMPEG_VERSION}-{system}{'.zip' if url.endswith('.zip') else '.tar.xz'}"), digest)
    folder = os.path.join(image, "ffmpeg")
    rmtree(folder)
    os.makedirs(folder)
    exe = os.path.join(folder, "ffmpeg.exe" if system == "windows" else "ffmpeg")
    wanted = [(member, exe)] + ([(licence, os.path.join(folder, "LICENSE"))] if licence else [])
    if url.endswith(".zip"):
        with zipfile.ZipFile(path) as z:
            for name, dst in wanted:
                with z.open(name) as src, open(dst, "wb") as out:
                    shutil.copyfileobj(src, out)
    else:
        import tarfile
        with tarfile.open(path) as tf:
            for name, dst in wanted:
                with tf.extractfile(name) as src, open(dst, "wb") as out:
                    shutil.copyfileobj(src, out)
    os.chmod(exe, 0o755)

    def ask(*args):
        return subprocess.run([exe, "-hide_banner", *args], check=True, stdin=subprocess.DEVNULL, capture_output=True,
                              text=True, encoding="utf-8", errors="replace").stdout
    about = subprocess.run([exe, "-version"], check=True, stdin=subprocess.DEVNULL, capture_output=True,
                           text=True, encoding="utf-8", errors="replace").stdout
    first = about.splitlines()[0]
    if not re.match(rf"ffmpeg version n?{re.escape(FFMPEG_VERSION)}\b", first):
        sys.exit(f"build: the bundled ffmpeg says {first!r}, not {FFMPEG_VERSION}")
    if "--enable-nonfree" in about:
        sys.exit("build: this ffmpeg has nonfree parts and may not be passed on")
    have = {kind: {w for line in ask(f"-{kind}").splitlines() for w in line.split()[1:2]} for kind in ("filters", "encoders")}
    missing = {"silencedetect", "ebur128", "amovie", "concat", "aformat"} - have["filters"]
    missing |= {"libopus", "libmp3lame"} - have["encoders"]
    if missing:
        sys.exit(f"build: the bundled ffmpeg lacks {sorted(missing)}")
    print(f"  {first.split(' Copyright')[0]}: {os.path.getsize(exe) / 2**20:.0f} MB")


def smoke(py, exe=None, image=IMAGE):
    exe = exe or os.path.join(py, "python.exe")
    cwd = os.path.dirname(image)
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
    env["PYTHONIOENCODING"] = "utf-8"
    tok = subprocess.run([exe, "-c",
                          "from sudachipy import dictionary; t = dictionary.Dictionary().create(); "
                          "print(' '.join(m.surface() for m in t.tokenize('食べられなかった')))"],
                         check=True, capture_output=True, env=env, cwd=cwd,
                         encoding="utf-8").stdout.strip()
    if tok != "食べ られ なかっ た":
        sys.exit(f"build: Sudachi smoke test gave {tok!r}")
    print(f"  Sudachi: {tok}")
    mods = ("aobana.paths, aobana.utils, aobana.server.library.library, aobana.indexing.indexer, "
            "aobana.indexing.epub_indexer, aobana.indexing.manga_indexer, aobana.indexing.custom_indexer, "
            "aobana.indexing.audiobook_indexer, aobana.search.engine")
    subprocess.run([exe, "-c", f"import sys; sys.path.insert(0, sys.argv[1]); import {mods}", image],
                   check=True, env=env, cwd=cwd)
    print(f"  {mods}: import")
    stray = [f for f in os.listdir(image) if f.endswith((".db", ".db-wal", ".db-shm", ".json"))
             or f in ("logs", "content", "aobana.installed")]
    stray += ["data/" + f for f in os.listdir(os.path.join(image, "data")) if f != "ruby"]
    if stray:
        sys.exit(f"build: the smoke test left files in the install image: {stray}")


def compile_launcher():
    out = os.path.join(BUILD, "launcher")
    os.makedirs(out, exist_ok=True)
    ico = os.path.join(out, "aobana.ico")
    run([sys.executable, os.path.join(RELEASE, "launcher", "make_icon.py"), ico])
    shutil.copy2(os.path.join(RELEASE, "launcher", "Aobana.cs"), out)
    v = VERSION + ".0.0"
    with open(os.path.join(out, "AssemblyInfo.cs"), "w", encoding="utf-8") as fh:
        fh.write("using System.Reflection;\n"
                 '[assembly: AssemblyTitle("Aobana")]\n[assembly: AssemblyProduct("Aobana")]\n'
                 f'[assembly: AssemblyVersion("{v}")]\n[assembly: AssemblyFileVersion("{v}")]\n')
    run([CSC, "-nologo", "-codepage:65001", "-target:winexe", "-win32icon:aobana.ico",
         "-r:System.Windows.Forms.dll", "-out:Aobana.exe", "Aobana.cs", "AssemblyInfo.cs"], cwd=out)
    copy_checked([(os.path.join(out, "Aobana.exe"), os.path.join(IMAGE, "Aobana.exe"))])
    return ico


def bundle():
    step(f"bundle -> {IMAGE}")
    check_whitelist()
    rmtree(BUILD)
    print(f"  {copy_checked(program_pairs(IMAGE, image=True))} program files, byte-checked")
    check_published(IMAGE)
    check_no_dev_words(IMAGE)
    py, site = bundle_python()
    check_packages(py)
    smoke(py)
    add_ffmpeg("windows", IMAGE)
    ico = compile_launcher()
    run([os.path.join(py, "python.exe"), "-m", "compileall", "-q", "-f", "-j", "0",
         "--invalidation-mode", "checked-hash", "-s", IMAGE, IMAGE])
    total = sum(os.path.getsize(os.path.join(d, f)) for d, _, fs in os.walk(IMAGE) for f in fs)
    print(f"  install image: {total / 2**20:.0f} MB")
    return ico


def installer(ico):
    step(f"installer -> {DIST}")
    if not os.path.isfile(ISCC):
        sys.exit(f"build: Inno Setup 7 not found at {ISCC}")
    iss = os.path.join(BUILD, "aobana.iss")
    with open(os.path.join(RELEASE, "installer", "aobana.iss"), encoding="utf-8-sig") as fh:
        text = fh.read()
    with open(iss, "w", encoding="utf-8-sig") as fh:
        fh.write(text)
    os.makedirs(DIST, exist_ok=True)
    run([ISCC, "/Qp", f"/DAppVersion={VERSION}", f"/DSourceDir={IMAGE}", f"/DIconFile={ico}",
         f"/O{DIST}", iss])
    out = os.path.join(DIST, f"Aobana-Setup-{VERSION}.exe")
    print(f"  {out}: {os.path.getsize(out) / 2**20:.0f} MB, sha256 {sha256(out)}")


PY_ZIP_URL = "https://www.python.org/ftp/python/3.14.11/python-3.14.11-embed-amd64.zip"
INNO_URL = "https://github.com/jrsoftware/issrc/releases/download/is-7_1_1/innosetup-7.1.1-x64.exe"
INNO_SHA256 = "8a5a6711c3766a6e5fb74f280ba0e3551e719ce94538d901fdbd1f8f9920b3f0"


def fetch_checked(url, path, digest):
    if not (os.path.isfile(path) and sha256(path) == digest):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        print(f"  download {url}", flush=True)
        urllib.request.urlretrieve(url, path + ".part")
        os.replace(path + ".part", path)
    if sha256(path) != digest:
        sys.exit(f"build: {os.path.basename(path)} does not match its pinned SHA-256")
    return path


def ci():
    if sys.platform != "win32":
        sys.exit("build: ci builds the Windows installer, on Windows")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    step("ci: the embeddable Python, the wheels, Inno Setup")
    fetch_checked(PY_ZIP_URL, PY_ZIP, PY_ZIP_SHA256)
    rmtree(WHEELS)
    run([sys.executable, "-m", "pip", "download", "--disable-pip-version-check", "--only-binary=:all:",
         "--platform", "win_amd64", "--python-version", "3.14", "--implementation", "cp",
         "-d", WHEELS, "-r", os.path.join(APP, "requirements.txt"),
         "-c", os.path.join(APP, "constraints.txt")])
    if not os.path.isfile(ISCC):
        setup = fetch_checked(INNO_URL, os.path.join(VENDOR, INNO_URL.rsplit("/", 1)[1]), INNO_SHA256)
        run([setup, "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CURRENTUSER",
             f"/DIR={os.path.dirname(ISCC)}"])
    installer(bundle())


def notes_path():
    path = os.path.join(RELEASE, f"notes-{VERSION}.md")
    kept = os.path.join(RELEASE, "notes", f"notes-{VERSION}.md")
    return kept if not os.path.isfile(path) and os.path.isfile(kept) else path


def check_release_notes():
    path = notes_path()
    if not os.path.isfile(path):
        sys.exit(f"build: {os.path.relpath(path, ROOT)} is missing - write the release notes first "
                 "(Downloads, What's Changed > Notable Changes; docs/releases/writing-release-notes.md)")
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    sys.path.insert(0, APP)
    from aobana.server.update import updater
    lines = updater.notable_from_notes(text)
    if not lines:
        sys.exit(f"build: {os.path.basename(path)} has no '### Notable Changes' lines")
    print(f"  release notes: {len(lines)} notable changes")


def check_changelog():
    path = os.path.join(PUBLIC, "CHANGELOG.md")
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    if not re.search(rf"^## {re.escape(VERSION)}(:|\s*$)", text, re.M):
        sys.exit(f"build: {os.path.relpath(path, ROOT)} has no '## {VERSION}' section - write the public "
                 "changelog first (the Guide shows it)")
    section = re.search(rf"^## {re.escape(VERSION)}\b[^\n]*\n(.*?)(?=^\*\*[^*\n]+\*\*\s*$|^## |\Z)", text, re.M | re.S)
    if not re.search(r"^- ", section.group(1), re.M):
        sys.exit(f"build: the '## {VERSION}' section has no items before its first bold heading: the what's-new "
                 "window (static/notices.js mainChanges) shows those, and would not open")
    print(f"  public changelog: a {VERSION} section, with its main changes at the top")


def check_reibun_code():
    with open(os.path.join(APP, "static", "guide.js"), encoding="utf-8") as fh:
        text = fh.read()
    if "const REIBUN_CODE = " not in text:
        raise SystemExit("static/guide.js has no REIBUN_CODE: the check would pass on nothing")
    empty = re.search(r"const REIBUN_CODE = ''", text)
    left = ["static/guide.js (REIBUN_CODE)"] if empty else []
    for name in ("README.md", "README.ja.md"):
        with open(os.path.join(PUBLIC, name), encoding="utf-8") as fh:
            if "shared/info/CODE" in fh.read():
                left.append(f"release/public/{name} (CODE)")
    if left:
        sys.exit("build: the AnkiWeb code is still a placeholder in " + ", ".join(left))
    print("  AnkiWeb code: filled in")


def main(argv):
    what = argv[1] if len(argv) > 1 else "all"
    if what not in ("all", "export", "bundle", "installer", "check", "ci"):
        sys.exit(__doc__)
    if what == "ci":
        ci()
        return
    if what == "check":
        check_published(REPO)
        check_reibun_code()
        return
    if what in ("all", "export"):
        export()
    if what in ("all", "installer"):
        check_release_notes()
        check_changelog()
        check_reibun_code()
    if what in ("all", "bundle", "installer"):
        ico = bundle()
        if what != "bundle":
            installer(ico)


if __name__ == "__main__":
    main(sys.argv)
