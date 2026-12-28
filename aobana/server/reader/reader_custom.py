import re
import html as _html_mod
import os
import posixpath
from aobana import paths
from aobana.server.reader import reader_parts
from aobana.server.reader import reader_state


# Custom in Reading mode: its .txt and .md files, read from custom.db, where the .md parse and
# the author's readings are. A folder is the work, each file under it a part, in the folder
# page's order (a page that stands for its folder first).
_CUSTOM_READER_KINDS = ("txt", "md")
# A long file is laid out a section at a time, as a book's chapter is: a section ends at the
# first paragraph past this many lines, or here at the latest.
_CUSTOM_SECTION_LINES = 1500
_CUSTOM_SECTION_MAX = 3000


def _custom_reader_files(conn, folder):
    from aobana.search.custom import shelf_of
    from aobana.search.titles import format_custom_title
    from aobana.utils import name_key
    folder = name_key(folder).strip("/")
    if not folder:
        return []
    shelf = shelf_of(conn)
    if shelf.kinds.get(folder, set()).isdisjoint(_CUSTOM_READER_KINDS):
        return []
    files = []
    for n in shelf.shown_below(folder):
        _, relpath, _, kind, _, _, path = shelf.rows[n]
        if kind not in _CUSTOM_READER_KINDS:
            continue
        rel = path[len(folder) + 1:] if path.startswith(folder + "/") else path
        parts = rel.split("/")
        item = {"file": relpath, "title": format_custom_title(parts[-1])}
        if len(parts) > 1:
            item["book_folder"] = "｜".join(parts[:-1])
        files.append(item)
    return files


def _custom_file_rows(conn, page):
    path = paths.resolve_media_path("custom", page["file"])
    if not path:
        return None, "file_missing"
    from aobana import utils
    from aobana.indexing import subtitle_input
    try:
        with open(path, "rb") as fh:
            text = subtitle_input.decode_bytes(fh.read())[0]
    except (OSError, UnicodeError, ValueError) as exc:
        return None, f"file_unreadable:{type(exc).__name__}"
    trim, ruby = paths.custom_trim(), paths.custom_ruby()

    def reading(line):
        if not ruby:
            return line, []
        plain, marks, _ = utils.custom_ruby(line)
        return plain, marks

    rows, headings = [], {}
    if page["kind"] == "txt":
        gap = 0
        for line in text.splitlines():
            if trim:
                line = line.strip(" \t\u3000")
            for old, new in utils.CUSTOM_STR_REPLACEMENTS:
                line = line.replace(old, new)
            if not line:
                gap = 1
                continue
            line, marks = reading(line)
            rows.append({"line": line, "marks": marks, "gap_before": gap, "section_no": None, "block": ""})
            gap = 0
        return (rows, headings), None
    from aobana.custom_source import clean_path, link_target
    from aobana.indexing.custom_markdown import inline_links, inline_styles, links, parse
    pages = {"path": {}, "name": {}}

    def resolve(target, wiki=False):
        if re.match(r"^(?:https?://|mailto:)", target, re.I):
            return "url:" + target
        if not pages["path"]:
            for (rel,) in conn.execute("SELECT relpath FROM sources WHERE kind = 'md'"):
                key = clean_path(utils.name_key(rel))
                pages["path"].setdefault(key.casefold(), rel)
                pages["name"].setdefault(posixpath.splitext(key.rsplit("/", 1)[-1])[0].casefold(), rel)
        if wiki:
            rel = pages["name"].get(clean_path(utils.name_key(target.rsplit("/", 1)[-1])).casefold())
            return "file:" + rel if rel else None
        # A Notion export names a page with an id that its file name may have lost: both sides are
        # compared without it, as the indexer places subpages
        path = link_target(utils.name_key(page["file"]), target)
        if not path or not path.lower().endswith(".md"):
            return None
        rel = pages["path"].get(path.casefold())
        return "file:" + rel if rel else None

    clean = clean_path(utils.name_key(page["file"]))
    stem = os.path.splitext(clean)[0] + "/"
    navigation = {target for _, target, _ in links(text) if (link_target(clean, target) or "").startswith(stem)}
    got = conn.execute("SELECT title FROM sources WHERE relpath = ?", (page["file"],)).fetchone()
    title = got[0] if got else os.path.splitext(clean.split("/")[-1])[0]
    body, sections = parse(text, title, navigation, blocks=True)
    headings = {n: h for n, h, _ in sections if h}
    for line, gap, number, _heading, (kind, num, raw) in body:
        if kind == "link":
            link_kind, label, target = raw
            rows.append({"line": "", "marks": [], "gap_before": gap, "section_no": number, "block": "link",
                         "label": label, "link": resolve(target, link_kind == "wiki")})
            continue
        if trim:
            line = line.strip(" \t\u3000")
        line, marks = reading(line)
        if kind != "code":
            marks = marks + inline_styles(raw, line, lambda part: reading(part)[0])
            for mark in inline_links(raw, line, lambda part: reading(part)[0]):
                mark[3] = resolve(mark[3])
                if mark[3]:
                    marks.append(mark)
        # A code line keeps its indent on screen, which the trim setting takes off the stored line
        code = raw.rstrip() if kind == "code" else None
        rows.append({"line": line, "marks": marks, "gap_before": gap, "section_no": number, "block": kind, "number": num, "code": code})
    return (rows, headings), None


def _custom_link_html(label, link, style=""):
    kind, _, target = (link or "").partition(":")
    text, attr = _html_mod.escape(label), _html_mod.escape(target, quote=True)
    styled = f' style="{style}"' if style else ""
    if kind == "url":
        return f'<a class="rm-md-url" href="{attr}" data-rm-url="{attr}" target="_blank" rel="noopener noreferrer"{styled}>{text}</a>'
    if kind == "file":
        return f'<a class="rm-md-page" data-rm-custom-file="{attr}"{styled}>{text}</a>'
    return f'<span class="rm-md-gone">{text}</span>'


def _load_custom_file(conn, folder, file_key):
    from aobana.search.custom import draw_line, source_row
    from aobana.search.custom_pages import file_page
    # Asked first: an added medium's file has a reader of its own, which read all its lines a second time
    found = source_row(conn, file_key, "kind")
    if found is not None and found["kind"] not in _CUSTOM_READER_KINDS:
        return None
    # Drawn only when the index's own lines are shown, below
    page = file_page(conn, file_key, draw=False)
    if page is None:
        return "not_found"
    if page["kind"] not in _CUSTOM_READER_KINDS:
        return None
    # The file is read when it is there, as a subtitle, book or volume is; the index's lines are
    # drawn when it is gone or cannot be read, and the notice says so.
    got, reason = _custom_file_rows(conn, page)
    if got is not None:
        rows, headings = got
        for row in rows:
            if row["block"] == "link":
                row["display_line"] = _custom_link_html(row["label"], row["link"])
            else:
                row["display_line"] = (_html_mod.escape(row["code"]) if row["block"] == "code"
                                       else draw_line(row["line"], row["marks"], page["file"]))
                # A line that is one page link alone, which the index keeps as text, looks like a
                # subpage link
                row["page_link"] = row["block"] == "" and any(
                    m[0] == "md_link" and m[1] == 0 and m[2] == len(row["line"]) and str(m[3]).startswith("file:")
                    for m in row["marks"])
        source = "file"
    else:
        reader_state._log_reader_fallback("custom", page["file"], reason.split(":")[0], reason)
        page = file_page(conn, file_key) or page
        rows = page["lines"]
        headings = {s["section_no"]: s["heading"] for s in page["sections"] if s.get("heading")} if page["kind"] == "md" else {}
        source = "db"
    blocks, cur, para, count, chars = [], [], [], 0, 0
    state = {"kind": "", "list": ""}
    last_sec = None

    def close_list():
        if state["list"]:
            cur.append(f"</{state['list']}>")
            state["list"] = ""

    def close_para():
        if para:
            kind = state["kind"]
            if kind == "code":
                cur.append('<pre><code>' + "\n".join(para) + "</code></pre>")
            elif kind == "quote":
                cur.append('<blockquote><p class="rm-custom-p">' + "<br>".join(para) + "</p></blockquote>")
            elif kind in ("li", "ol"):
                cur.append("<li>" + "<br>".join(para) + "</li>")
            else:
                cur.append('<p class="rm-custom-p">' + "<br>".join(para) + "</p>")
            para.clear()

    def close_section():
        close_para()
        close_list()
        if cur:
            blocks.append(f'<section class="rm-epub-spine" data-member="sec-{len(blocks)}">' + "".join(cur) + "</section>")
            cur.clear()

    for row in rows:
        reader_parts._part_check()
        sec = row.get("section_no")
        kind = row.get("block") or ""
        new_heading = sec != last_sec and sec in headings
        if new_heading or (count >= _CUSTOM_SECTION_LINES and row.get("gap_before") and kind != "code") or count >= _CUSTOM_SECTION_MAX:
            close_section()
            count = 0
        if new_heading:
            cur.append(f"<h2>{_html_mod.escape(headings[sec])}</h2>")
        if kind == "link":
            close_para()
            close_list()
            state["kind"] = "link"
            cur.append(f'<p class="rm-md-link" data-rm-ui>{row["display_line"]}</p>')
            last_sec = sec
            continue
        if row.get("page_link"):
            close_para()
            close_list()
            state["kind"] = "link"
            cur.append(f'<p class="rm-custom-p rm-md-link">{row["display_line"]}</p>')
            count += 1
            last_sec = sec
            continue
        # A list item, a new block kind or a blank line starts a block; code keeps its blank lines
        if kind != state["kind"] or kind in ("li", "ol") or (row.get("gap_before") and kind != "code"):
            close_para()
            if kind in ("li", "ol"):
                tag = "ol" if kind == "ol" else "ul"
                if state["list"] != tag:
                    close_list()
                    start = f' start="{int(row["number"])}"' if tag == "ol" and row.get("number") not in (None, 1) else ""
                    cur.append(f"<{tag}{start}>")
                    state["list"] = tag
            else:
                close_list()
            state["kind"] = kind
        elif kind == "code" and row.get("gap_before"):
            para.append("")
        last_sec = sec
        para.append(row["display_line"])
        count += 1
        chars += len(row.get("line") or "")
    close_section()
    return {"media": "custom", "folder": folder, "file": page["file"], "source": source,
            "fallback_reason": reason if source == "db" else None, "writing_mode": "horizontal", "css": "",
            "html": "\n".join(blocks), "lines": [], "char_count": chars}
