import re
import sqlite3
import html as _html_mod
import os
import posixpath
import threading
import unicodedata
import urllib.parse
import xml.etree.ElementTree as _ET
import zipfile
import zlib
from aobana.server import app as server
from collections import OrderedDict
from bs4 import BeautifulSoup, CData, Comment, Declaration, Doctype, NavigableString, ProcessingInstruction, Tag
from aobana import media, paths
from aobana.server.reader import reader_state
from aobana.server.reader import reader_parts


_EPUB_META_LOCK = threading.Lock()
_EPUB_META_CACHE = OrderedDict()
_EPUB_META_MAX = 12


_EPUB_HTML_EXTS = (".xhtml", ".html", ".htm")
_EPUB_HTML_MIMES = {"application/xhtml+xml", "text/html"}
_EPUB_ASSET_MIMES = {
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
    ".gif": "image/gif", ".webp": "image/webp", ".avif": "image/avif",
    ".bmp": "image/bmp", ".svg": "image/svg+xml",
}
# An SVG opened alone in a tab runs no script (sandbox) and fetches nothing from any address but
# its own data: images and inline styles. Shown in the reader through <img>, an SVG fetches nothing.
_SVG_ALONE_CSP = "default-src 'none'; img-src data:; style-src 'unsafe-inline'; font-src data:; sandbox"
_EPUB_DROP_TAGS = {
    "script", "style", "iframe", "frame", "frameset", "object", "embed",
    "applet", "form", "input", "button", "textarea", "select", "option",
    "meta", "link", "base", "title", "head", "noscript", "audio", "video",
    "source", "track", "canvas", "template", "foreignobject", "animate",
    "animatetransform", "animatemotion", "set", "handler",
}
_EPUB_ALLOW_TAGS = {
    "div", "section", "article", "header", "footer", "main", "aside", "nav",
    "p", "span", "br", "hr", "h1", "h2", "h3", "h4", "h5", "h6",
    "blockquote", "pre", "code", "kbd", "samp", "var",
    "em", "strong", "b", "i", "u", "s", "del", "ins", "mark", "small", "sub", "sup", "abbr", "cite", "q", "dfn", "time",
    "ruby", "rb", "rt", "rp", "rtc", "bdi", "bdo", "wbr",
    "ul", "ol", "li", "dl", "dt", "dd",
    "table", "caption", "thead", "tbody", "tfoot", "tr", "th", "td", "colgroup", "col",
    "figure", "figcaption", "img", "a",
    "svg", "g", "image", "path", "rect", "circle", "ellipse", "line", "polyline", "polygon", "text", "tspan", "defs", "clippath",
}
# Any character that shows: a paragraph without one is blank (a scene break)
_EPUB_INK_RE = re.compile(r"[^\s\u3000\xa0\u200b\ufeff]")


_EPUB_ALLOW_ATTRS = {
    "class", "id", "lang", "xml:lang", "dir", "title", "alt",
    "colspan", "rowspan", "scope", "headers", "start", "reversed",
    "viewbox", "width", "height", "x", "y", "x1", "y1", "x2", "y2",
    "cx", "cy", "r", "rx", "ry", "d", "points", "transform",
    "fill", "stroke", "stroke-width", "preserveaspectratio", "opacity",
}
_SAFE_INLINE_PROPS = {
    "text-align", "text-indent", "font-weight", "font-style", "text-decoration",
    "text-emphasis", "text-emphasis-style", "text-emphasis-position",
    "-webkit-text-emphasis", "-webkit-text-emphasis-style", "-webkit-text-emphasis-position",
    "-epub-text-emphasis", "-epub-text-emphasis-style", "-epub-text-emphasis-position",
    "text-combine-upright", "-webkit-text-combine", "-epub-text-combine",
    "margin", "margin-top", "margin-bottom", "margin-left", "margin-right",
    "margin-block-start", "margin-block-end", "margin-inline-start", "margin-inline-end",
    "padding", "padding-top", "padding-bottom", "padding-left", "padding-right",
    "border", "border-top", "border-bottom", "border-left", "border-right",
    "white-space", "vertical-align", "display", "list-style-type",
    "letter-spacing", "word-break", "overflow-wrap",
}
_CSS_COMMENT_RE = re.compile(r"/\*.*?\*/", re.S)
_CSS_DANGEROUS_VAL_RE = re.compile(
    r"(?:url\s*\(|image-set\s*\(|image\s*\(|src\s*\(|element\s*\(|cross-fade\s*\(|expression\s*\("
    r"|javascript:|behavior\s*:|-moz-binding|@import)", re.I)
_CSS_ESCAPE_RE = re.compile(r"\\([0-9a-fA-F]{1,6})\s?|\\(.)", re.S)


def _css_unescape(text):
    def one(m):
        if m.group(1):
            cp = int(m.group(1), 16)
            return chr(cp) if 0 < cp <= 0x10FFFF else "\ufffd"
        return m.group(2)
    return _CSS_ESCAPE_RE.sub(one, text or "")


def _css_value_dangerous(val):
    plain = re.sub(r"[\x00-\x20]+", "", _css_unescape(val))
    return bool(_CSS_DANGEROUS_VAL_RE.search(val) or _CSS_DANGEROUS_VAL_RE.search(plain))
_CSS_STRIP_PROPS = {
    "writing-mode", "-webkit-writing-mode", "-epub-writing-mode", "-ms-writing-mode",
    "position", "z-index", "overflow", "overflow-x", "overflow-y",
    "page-break-before", "page-break-after", "break-before", "break-after",
    "column-count", "column-width", "columns", "cursor",
}
_CSS_ROOT_STRIP_PROPS = {
    "font-size", "line-height", "font-family", "font-weight", "color", "background", "background-color",
    "width", "height", "min-width", "min-height", "max-width", "max-height", "margin", "padding",
}
_WM_DECL_RE = re.compile(r"(?:^|[;\s])(?:-webkit-|-epub-|-ms-)?writing-mode\s*:\s*([a-z-]+)", re.I)
_RT_STRIP_RE = re.compile(r"<(?:rt|rp)\b[^>]*>.*?</(?:rt|rp)>", re.I | re.S)
_TAG_STRIP_RE = re.compile(r"<[^>]+>")
_HEAD_STRIP_RE = re.compile(r"<head\b.*?</head\s*>", re.I | re.S)
_IMG_ALT_RE = re.compile(r"""<img\b[^>]*?\balt\s*=\s*(?:"([^"]*)"|'([^']*)')[^>]*>""", re.I)
_PLAIN_NOISE_RE = re.compile(r"[^\w\u3040-\u30ff\u3400-\u9fff]+")


def _plain_for_match(text):
    if not text:
        return ""
    s = server.BOOK_RUBY_RE.sub(r"\1\2", text)
    s = unicodedata.normalize("NFKC", s)
    s = s.replace("｜", "").replace("|", "")
    return _PLAIN_NOISE_RE.sub("", s)


def _xhtml_plain(raw_bytes):
    from aobana.indexing import epub_indexer
    # The page's own encoding (BOM, XML declaration, charset), as the index read it
    txt = epub_indexer._page_markup(raw_bytes)[0]
    txt = _HEAD_STRIP_RE.sub("", txt)
    txt = _IMG_ALT_RE.sub(lambda m: m.group(1) or m.group(2) or "", txt)
    txt = _RT_STRIP_RE.sub("", txt)
    txt = _TAG_STRIP_RE.sub("", txt)
    txt = _html_mod.unescape(txt)
    txt = unicodedata.normalize("NFKC", txt)
    return _PLAIN_NOISE_RE.sub("", txt)


def _norm_zip_member(base_dir, href, decoded=False):
    if not href:
        return None
    # A name already decoded (the asset route's path) keeps its #, ? and %XX: they are the member's own
    if not decoded:
        href = href.split("#", 1)[0].split("?", 1)[0].strip()
        if not href:
            return None
    lower = href.lower()
    if lower.startswith(("http:", "https:", "//", "javascript:", "vbscript:", "data:", "mailto:", "file:")):
        return None
    if not decoded:
        href = urllib.parse.unquote(href)
    href = href.replace("\\", "/")
    joined = posixpath.join(base_dir, href) if base_dir else href
    norm = posixpath.normpath(joined).lstrip("/")
    if norm in ("", ".", "..") or norm.startswith("../") or "/../" in norm:
        return None
    return norm


def _epub_parse_meta(epub_path):
    st = os.stat(epub_path)
    cache_key = (epub_path, st.st_mtime_ns, st.st_size)
    with _EPUB_META_LOCK:
        hit = _EPUB_META_CACHE.get(cache_key)
        if hit is not None:
            _EPUB_META_CACHE.move_to_end(cache_key)
            return hit
    with zipfile.ZipFile(epub_path, "r") as zf:
        zip_names = set(zf.namelist())
        opf = None
        content_dir = ""
        try:
            cxml = _ET.fromstring(zf.read("META-INF/container.xml"))
            rf = cxml.find(".//{*}rootfile").attrib["full-path"]
            opf = _ET.fromstring(zf.read(rf))
            content_dir = posixpath.dirname(rf)
        except Exception:
            opfs = [n for n in zf.namelist() if n.lower().endswith(".opf")]
            if opfs:
                try:
                    opf = _ET.fromstring(zf.read(opfs[0]))
                    content_dir = posixpath.dirname(opfs[0])
                except Exception:
                    opf = None

        ppd = ""
        spine_members = []
        if opf is not None:
            spine_el = opf.find(".//{*}spine")
            if spine_el is not None:
                ppd = (spine_el.attrib.get("page-progression-direction") or "").strip().lower()
            manifest = {}
            media_types = {}
            for item in opf.findall(".//{*}manifest/{*}item"):
                iid = item.attrib.get("id")
                href = item.attrib.get("href")
                if iid and href:
                    manifest[iid] = href
                    media_types[href] = item.attrib.get("media-type", "")
            for ref in opf.findall(".//{*}spine/{*}itemref"):
                href = manifest.get(ref.attrib.get("idref", ""))
                if not href:
                    continue
                mt = media_types.get(href, "")
                if mt and mt not in _EPUB_HTML_MIMES and not href.lower().endswith(_EPUB_HTML_EXTS):
                    continue
                cand = None
                for h in dict.fromkeys((href, urllib.parse.unquote(href))):
                    for c in (h, posixpath.normpath(posixpath.join(content_dir, h)) if content_dir else h):
                        if c in zip_names:
                            cand = c
                            break
                    if cand:
                        break
                if cand:
                    spine_members.append(cand)
        else:
            cand_list = [n for n in zf.namelist()
                         if n.lower().endswith(_EPUB_HTML_EXTS)
                         and not n.lower().endswith(("navigation-documents.xhtml", "nav.xhtml", "toc.xhtml"))]
            def _sp_key(p):
                b = posixpath.basename(p).lower()
                if "cover" in b: return (0, 0)
                if "title" in b: return (0, 1)
                if "caution" in b: return (0, 2)
                m = re.search(r"(\d+)", b)
                if m: return (1, int(m.group(1)))
                if "atogaki" in b or "afterword" in b: return (2, 0)
                if "author" in b: return (2, 1)
                if "colophon" in b: return (2, 2)
                return (1, 999)
            cand_list.sort(key=_sp_key)
            spine_members = cand_list

        toc_entries = []
        toc_map = {}
        try:
            from aobana.indexing import epub_indexer
            toc_map = epub_indexer.extract_toc_map(zf, opf, content_dir)
        except Exception:
            toc_map = {}
        spine_idx_of = {m: i for i, m in enumerate(spine_members)}
        for raw_path, label in toc_map.items():
            norm_p = posixpath.normpath(raw_path)
            if norm_p not in spine_idx_of and content_dir:
                alt = posixpath.normpath(posixpath.join(content_dir, raw_path))
                if alt in spine_idx_of:
                    norm_p = alt
            if norm_p in spine_idx_of:
                clean_lab = re.sub(r"[\s\u3000]+", "", label or "")
                toc_entries.append((spine_idx_of[norm_p], clean_lab, label or ""))

        meta = {
            "spine": spine_members,
            "spine_idx": spine_idx_of,
            "ppd": ppd,
            "toc": toc_entries,
            "zip_names": zip_names,
            "content_dir": content_dir,
        }
    with _EPUB_META_LOCK:
        _EPUB_META_CACHE[cache_key] = meta
        while len(_EPUB_META_CACHE) > _EPUB_META_MAX:
            _EPUB_META_CACHE.popitem(last=False)
    return meta


def _detect_epub_writing_mode(soup, raw_css_list, ppd):
    html_el = soup.find("html")
    body_el = soup.find("body")
    classes = set()
    for el in (html_el, body_el):
        if el is None:
            continue
        cls = el.get("class") or []
        if isinstance(cls, str):
            cls = cls.split()
        for c in cls:
            classes.add(c.lower())
        style = el.get("style") or ""
        m = _WM_DECL_RE.search(style)
        if m:
            val = m.group(1).lower()
            if val.startswith("vertical"):
                return "vertical"
            if val.startswith("horizontal"):
                return "horizontal"
    if classes & {"vrtl", "vertical", "vertical-rl", "tategaki"}:
        return "vertical"
    if classes & {"hltr", "horizontal", "horizontal-tb", "yokogaki"}:
        return "horizontal"

    matched_wm = None
    for css in raw_css_list:
        clean = _CSS_COMMENT_RE.sub("", css)
        for sel_part, body_part in re.findall(r"([^{}@]+)\{([^{}]+)\}", clean):
            m = _WM_DECL_RE.search(body_part)
            if not m:
                continue
            val = m.group(1).lower()
            sels = [s.strip().lower() for s in sel_part.split(",")]
            applies = False
            for s in sels:
                if s in ("html", "body", ":root", "html body", "html, body"):
                    applies = True
                else:
                    for c in classes:
                        if s == "." + c or s.endswith("." + c) or s.startswith("html." + c) or s.startswith("body." + c):
                            applies = True
                            break
                if applies:
                    break
            if applies:
                if val.startswith("vertical"):
                    matched_wm = "vertical"
                elif val.startswith("horizontal"):
                    matched_wm = "horizontal"
    if matched_wm:
        return matched_wm
    if ppd == "rtl":
        return "vertical"
    if ppd == "ltr":
        return "horizontal"
    return "horizontal"


def _iter_css_rules(css):
    n = len(css)
    i = 0
    while i < n:
        while i < n and css[i] in " \t\r\n;":
            i += 1
        if i >= n:
            break
        if css[i] == "@":
            in_str = None
            depth = 0
            while i < n:
                ch = css[i]
                if in_str:
                    if ch == "\\" and i + 1 < n:
                        i += 2
                        continue
                    if ch == in_str:
                        in_str = None
                else:
                    if ch in ("'", '"'):
                        in_str = ch
                    elif ch == "{":
                        depth += 1
                    elif ch == "}":
                        if depth > 0:
                            depth -= 1
                            if depth == 0:
                                i += 1
                                break
                    elif ch == ";" and depth == 0:
                        i += 1
                        break
                i += 1
            continue
        sel_start = i
        in_str = None
        while i < n:
            ch = css[i]
            if in_str:
                if ch == "\\" and i + 1 < n:
                    i += 2
                    continue
                if ch == in_str:
                    in_str = None
            else:
                if ch in ("'", '"'):
                    in_str = ch
                elif ch in ("{", "}"):
                    break
            i += 1
        if i >= n or css[i] != "{":
            i += 1
            continue
        sel_raw = css[sel_start:i]
        i += 1
        body_start = i
        depth = 1
        in_str = None
        nested = False
        while i < n and depth > 0:
            ch = css[i]
            if in_str:
                if ch == "\\" and i + 1 < n:
                    i += 2
                    continue
                if ch == in_str:
                    in_str = None
            else:
                if ch in ("'", '"'):
                    in_str = ch
                elif ch == "{":
                    depth += 1
                    nested = True
                elif ch == "}":
                    depth -= 1
            i += 1
        if depth == 0 and not nested:
            yield sel_raw, css[body_start:i - 1]


_CSS_PROP_RE = re.compile(r"^-?[a-z][a-z0-9-]*$")
# A book's ids reach the page as rm-ep-<id> (_sanitize_epub_fragment), so its #id selectors follow;
# an attribute selector is left as written.
_CSS_ID_SEL_RE = re.compile(r"\[[^\]]*\]|#(-?[^\W\d][\w-]*)")


def _css_id_sel(m):
    name = m.group(1)
    if name is None or name.startswith("rm-ep-"):
        return m.group(0)
    return "#rm-ep-" + name


def _sanitize_epub_css(raw_css_list, scope="#rm-epub-root"):
    out_rules = []
    for raw in raw_css_list:
        css = _CSS_COMMENT_RE.sub("", raw or "")
        for sel_raw, decls_raw in _iter_css_rules(css):
            if "@" in sel_raw or ";" in sel_raw or _css_value_dangerous(sel_raw):
                continue
            root_sels, other_sels = [], []
            for s in sel_raw.split(","):
                s = s.strip()
                if not s or "@" in s or ";" in s or _css_value_dangerous(s):
                    continue
                low = s.lower()
                if low in ("html", "body", ":root", "html body"):
                    if scope not in root_sels:
                        root_sels.append(scope)
                else:
                    s_fixed = re.sub(r"^(?:html|body)\b", "", s, flags=re.I).strip()
                    if s_fixed[:1] in ("~", "+") or re.match(r"^(?:html|body)\b", s_fixed, re.I):
                        continue
                    s_fixed = _CSS_ID_SEL_RE.sub(_css_id_sel, s_fixed)
                    other_sels.append(f"{scope} {s_fixed}" if s_fixed else scope)
            # A root selector listed with others strips the root's spacing and size from itself only
            for sels, is_root_sel in ((root_sels, True), (other_sels, False)):
                if not sels:
                    continue
                kept = []
                for decl in decls_raw.split(";"):
                    if ":" not in decl:
                        continue
                    prop, val = decl.split(":", 1)
                    prop = _css_unescape(prop.strip()).lower()
                    val = val.strip()
                    if not prop or not val or not _CSS_PROP_RE.fullmatch(prop):
                        continue
                    if prop in _CSS_STRIP_PROPS:
                        continue
                    if is_root_sel and (prop in _CSS_ROOT_STRIP_PROPS or prop.startswith(("margin-", "padding-"))
                                        or prop.endswith(("inline-size", "block-size"))):
                        continue
                    if prop == "line-height":
                        continue
                    if prop in ("font-family", "font") and "monospace" not in val.lower():
                        continue
                    if _css_value_dangerous(val) or _css_value_dangerous(prop):
                        continue
                    if prop in ("font-size", "line-height") and re.search(r"(?:vh|vw|dvh|dvw|svh|svw)", val, re.I):
                        continue
                    kept.append(f"{prop}: {val}")
                if kept:
                    out_rules.append(f"{', '.join(sels)} {{ {'; '.join(kept)}; }}")
    return "\n".join(out_rules)


def _sanitize_inline_style(style_val):
    if not style_val or _css_value_dangerous(style_val):
        return ""
    kept = []
    for decl in style_val.split(";"):
        if ":" not in decl:
            continue
        prop, val = decl.split(":", 1)
        prop = prop.strip().lower()
        val = val.strip()
        if prop in _SAFE_INLINE_PROPS and val and not _css_value_dangerous(val):
            kept.append(f"{prop}: {val}")
    return "; ".join(kept)


# Markdown prose a book's converter left in a plain code box: a heading line, list items, sentences
# that end in 。, and nothing that reads as code until the lines of code that may end the box.
_MD_HEAD_RE = re.compile(r"^(#{1,6}[ \t]+)(\S.*?)[ \t]*$")
_MD_ITEM_RE = re.compile(r"^([ \t]*)([-*+]|\d{1,3}[.)])([ \t]+)(\S.*?)[ \t]*$")
_MD_JA_RE = re.compile(r"[ぁ-ヿ㐀-鿿]")
_MD_CODE_RE = re.compile(r"[{};=<>$|\\]|^\s*(?://|/\*|#!)")
_MD_LANG_RE = re.compile(r"^(.*。)([A-Za-z][A-Za-z0-9+#-]{0,15})$")
_MD_INLINE_RE = re.compile(r"\*\*(?=\S)(.+?)(?<=\S)\*\*|`([^`\n]+)`")


def _md_prose_pre(pre):
    if pre.get("class"):
        return None
    kids = [k for k in pre.contents if not (type(k) is NavigableString and not k.strip())]
    host = pre
    if len(kids) == 1 and isinstance(kids[0], Tag) and kids[0].name == "code":
        host = kids[0]
        if host.get("class"):
            return None
    if not host.contents or any(type(k) is not NavigableString for k in host.contents):
        return None
    lines = host.get_text().replace("\r\n", "\n").replace("\r", "\n").split("\n")
    tail = len(lines)
    for i, line in enumerate(lines):
        if not line.strip():
            continue
        if _MD_CODE_RE.search(line) or not (_MD_HEAD_RE.match(line) or _MD_ITEM_RE.match(line) or _MD_JA_RE.search(line)):
            tail = i
            break
    prose, code = lines[:tail], lines[tail:]
    md = [x for x in prose if x.strip()]
    heads = sum(1 for x in md if _MD_HEAD_RE.match(x))
    lang = ""
    last = len(prose) - 1
    while last >= 0 and not prose[last].strip():
        last -= 1
    if code and last >= 0:
        m = _MD_LANG_RE.match(prose[last].rstrip())
        if m:
            prose[last], lang = m.group(1), m.group(2)
    sentences = sum(1 for x in prose if x.strip() and not _MD_HEAD_RE.match(x) and not _MD_ITEM_RE.match(x)
                    and x.rstrip().endswith("。"))
    if heads < 1 or sentences < 2 or len(md) < 5 or len(md) < 2 * sum(1 for x in code if x.strip()):
        return None
    return prose, lang, code


def _md_mark(parent, text):
    # A Markdown mark stays in the page as text, so places after the box keep their count; it is
    # drawn at no size (reader.css .rm-mdbox-mark).
    mark = Tag(name="span")
    mark["class"] = ["rm-mdbox-mark"]
    mark.append(NavigableString(text))
    parent.append(mark)


def _md_inline(parent, text):
    pos = 0
    for m in _MD_INLINE_RE.finditer(text):
        if m.start() > pos:
            parent.append(NavigableString(text[pos:m.start()]))
        if m.group(1) is not None:
            el, mark, inner = Tag(name="strong"), "**", m.group(1)
        else:
            el, mark, inner = Tag(name="code"), "`", m.group(2)
        _md_mark(el, mark)
        el.append(NavigableString(inner))
        _md_mark(el, mark)
        parent.append(el)
        pos = m.end()
    if pos < len(text):
        parent.append(NavigableString(text[pos:]))


def _render_md_pre(pre, prose, lang, code):
    box = Tag(name="div")
    box["class"] = ["rm-mdbox"]
    if pre.get("id"):
        box["id"] = pre["id"]
    indents = []
    for line in prose:
        if not line.strip():
            continue
        head = _MD_HEAD_RE.match(line)
        item = None if head else _MD_ITEM_RE.match(line)
        el = Tag(name="div")
        if head:
            indents = []
            el["class"] = ["rm-mdbox-h", f"rm-mdbox-h{min(4, head.group(1).count('#'))}"]
            _md_mark(el, head.group(1))
            _md_inline(el, head.group(2))
        elif item:
            indent = len(item.group(1).expandtabs(4))
            while indents and indents[-1] >= indent:
                indents.pop()
            depth = min(3, len(indents))
            indents.append(indent)
            ordered = item.group(2)[0].isdigit()
            el["class"] = ["rm-mdbox-li", "rm-mdbox-ol" if ordered else "rm-mdbox-ul", f"rm-mdbox-d{depth}"]
            if ordered:
                num = Tag(name="span")
                num["class"] = ["rm-mdbox-num"]
                num.append(NavigableString(item.group(2)))
                el.append(num)
                el.append(NavigableString(item.group(3)))
            else:
                _md_mark(el, item.group(2) + item.group(3))
            _md_inline(el, item.group(4))
        else:
            indents = []
            el["class"] = ["rm-mdbox-p"]
            _md_inline(el, line.strip())
        box.append(el)
    while code and not code[-1].strip():
        code.pop()
    if code:
        pre_out = Tag(name="pre")
        pre_out["class"] = ["rm-mdbox-code"]
        if lang:
            label = Tag(name="span")
            label["class"] = ["rm-mdbox-lang"]
            label.append(NavigableString(lang))
            pre_out.append(label)
        pre_out.append(NavigableString("\n".join(code)))
        box.append(pre_out)
    pre.replace_with(box)


def _sanitize_epub_fragment(root_tag, source_id, page_dir, zip_names, cur_member=None):
    for c in list(root_tag.find_all(string=lambda s: isinstance(s, (Comment, CData, Declaration, Doctype, ProcessingInstruction)))):
        c.extract()
    for el in list(root_tag.find_all(True)):
        if el.parent is None:
            continue
        name = (el.name or "").lower()
        if name in _EPUB_DROP_TAGS:
            el.decompose()
            continue
        if name not in _EPUB_ALLOW_TAGS:
            el.unwrap()
            continue
        new_attrs = {}
        for k, v in list(el.attrs.items()):
            kl = k.lower()
            if kl.startswith("on") or kl in ("srcdoc", "formaction"):
                continue
            if kl == "style":
                cleaned = _sanitize_inline_style(v if isinstance(v, str) else " ".join(v))
                if cleaned:
                    new_attrs["style"] = cleaned
                continue
            if name == "img" and kl == "src":
                src = v if isinstance(v, str) else ""
                member = _norm_zip_member(page_dir, src)
                ext = os.path.splitext(member or "")[1].lower()
                if member and member in zip_names and ext in _EPUB_ASSET_MIMES:
                    new_attrs["src"] = f"/api/reading/epub-asset/{source_id}/{urllib.parse.quote(member, safe='/')}"
                    new_attrs["loading"] = "lazy"
                    new_attrs["decoding"] = "async"
                continue
            if name == "image" and kl in ("href", "xlink:href"):
                src = v if isinstance(v, str) else ""
                member = _norm_zip_member(page_dir, src)
                ext = os.path.splitext(member or "")[1].lower()
                if member and member in zip_names and ext in _EPUB_ASSET_MIMES:
                    new_attrs["href"] = f"/api/reading/epub-asset/{source_id}/{urllib.parse.quote(member, safe='/')}"
                continue
            if name == "a" and kl == "href":
                href = (v if isinstance(v, str) else "").strip()
                if href.startswith("#") and len(href) > 1:
                    new_attrs["href"] = href
                    if cur_member:
                        new_attrs["data-rm-href"] = cur_member + href
                elif re.match(r"^https?://", href, re.I):
                    new_attrs["href"] = href
                    new_attrs["target"] = "_blank"
                    new_attrs["rel"] = "noopener noreferrer"
                elif href and not re.match(r"^[a-z][a-z0-9+.-]*:", href, re.I):
                    path_part, _, frag = href.partition("#")
                    target = _norm_zip_member(page_dir, path_part) if path_part else cur_member
                    if target and target in zip_names:
                        new_attrs["href"] = "#" + frag if frag else "#"
                        new_attrs["data-rm-href"] = target + ("#" + frag if frag else "")
                continue
            if kl == "id":
                val = (v if isinstance(v, str) else "").strip()
                if val:
                    new_attrs["id"] = val if val.startswith("rm-ep-") else f"rm-ep-{val}"
                continue
            if kl == "name" and name == "a" and "id" not in new_attrs:
                val = (v if isinstance(v, str) else "").strip()
                if val:
                    new_attrs["id"] = val if val.startswith("rm-ep-") else f"rm-ep-{val}"
                continue
            # An SVG paint names a colour; url(...) in one would fetch from the address it names, an
            # outside server too, when the page opens.
            if kl in ("fill", "stroke") and _css_value_dangerous(v if isinstance(v, str) else ""):
                continue
            if kl in _EPUB_ALLOW_ATTRS:
                new_attrs[kl] = v
        el.attrs = new_attrs
        if name == "img" and "src" not in el.attrs:
            el.decompose()
    for p in list(root_tag.find_all("p")):
        kids = [k for k in p.contents if not (type(k) is NavigableString and not k.strip())]
        if len(kids) == 1 and isinstance(kids[0], Tag) and kids[0].name == "code":
            for k in list(p.contents):
                if type(k) is NavigableString and not k.strip():
                    k.extract()
            cls = p.get("class") or []
            cls = cls.split() if isinstance(cls, str) else list(cls)
            p["class"] = cls + ["rm-code-block"]
            continue
        # A blank line the book wrote as a paragraph (`<p><br/></p>`, `<p>　</p>`): a scene break,
        # drawn 1em tall so it doesn't add a line and two paragraph gaps; an empty anchor is left alone.
        # The text first: most paragraphs have some, and then no search for images is needed
        text = p.get_text()
        if _EPUB_INK_RE.search(text):
            continue
        if p.find(["img", "svg", "image", "hr", "table", "object", "video"]):
            continue
        brs = len(p.find_all("br"))
        if brs == 1 or (not brs and re.search(r"[　\xa0]", text)):
            cls = p.get("class") or []
            cls = cls.split() if isinstance(cls, str) else list(cls)
            p["class"] = cls + ["rm-blank-p"]
    for br in list(root_tag.find_all("br")):
        nxt = br.next_sibling
        if isinstance(nxt, NavigableString) and type(nxt) is NavigableString and br.find_parent(["pre", "code"]):
            s = str(nxt)
            if s.startswith(("\r\n", "\n", "\r")):
                s = s[2:] if s.startswith("\r\n") else s[1:]
                if s:
                    nxt.replace_with(NavigableString(s))
                else:
                    nxt.extract()
    for pre in list(root_tag.find_all("pre")):
        if pre.parent is None or pre.find_parent("pre"):
            continue
        found = _md_prose_pre(pre)
        if found:
            _render_md_pre(pre, *found)


def _needle_variants(line):
    p = _plain_for_match(line)
    if not p:
        return []
    out = []
    if len(p) >= 24:
        out.append(p[:24])
        out.append(p[-24:])
        mid = len(p) // 2
        out.append(p[max(0, mid - 12):mid + 12])
    elif len(p) >= 12:
        out.append(p[:12])
        out.append(p[-12:])
    out.append(p)
    return list(dict.fromkeys(x for x in out if len(x) >= 2))


def _plain_has(haystack, needles):
    if not haystack or not needles:
        return False
    for nd in needles:
        if nd in haystack:
            return True
    return False


def _pick_anchor_line(rows, from_end=False):
    seq = list(reversed(rows)) if from_end else list(rows)
    best = ""
    best_len = 0
    for r in seq:
        line = r["line"] if isinstance(r, sqlite3.Row) else r[0]
        plen = len(_plain_for_match(line))
        if plen >= 8:
            return line
        if plen > best_len:
            best = line
            best_len = plen
    return best


def _next_after_end(plain, end_needles, next_needles):
    ends = [plain.rfind(n) + len(n) for n in end_needles if n in plain]
    if not ends:
        return False
    cut = max(ends)
    return any(plain.find(n, cut) >= 0 for n in next_needles)


def _ends_before_next(box, elem_plain, end_needles, next_needles):
    inner = [elem_plain(c) for c in box.contents if isinstance(c, Tag) or (isinstance(c, NavigableString) and c.strip())]
    ends = [i for i, pl in enumerate(inner) if _plain_has(pl, end_needles)]
    nexts = [i for i, pl in enumerate(inner) if _plain_has(pl, next_needles)]
    return bool(ends and nexts) and max(ends) < min(nexts)


def _opens_with(el, plain, elem_plain, needles):
    if any(plain.startswith(n) for n in needles):
        return True
    if not isinstance(el, Tag):
        return False
    kids = [c for c in el.contents if isinstance(c, Tag) or (isinstance(c, NavigableString) and c.strip())]
    if len(kids) < 2 or not isinstance(kids[0], Tag) or kids[0].name not in ("h1", "h2", "h3", "h4", "h5", "h6"):
        return False
    rest = plain[len(elem_plain(kids[0])):]
    return any(rest.startswith(n) for n in needles)


def _cut_lines(block, elem_plain, ch_title, start_needles, next_needles):
    lines, cur = [], []
    for node in list(block.contents):
        if isinstance(node, Tag) and node.name == "br":
            lines.append((cur, node))
            cur = []
        else:
            cur.append(node)
    lines.append((cur, None))
    plains = ["".join(elem_plain(n) for n in nodes) for nodes, _ in lines]
    lo, hi = 0, len(lines) - 1
    if start_needles:
        lo = next((i for i, pl in enumerate(plains) if _plain_has(pl, start_needles)), None)
        if lo is None:
            return False
        title = _plain_for_match(ch_title.split("｜")[-1] if ch_title else "")
        if lo and title and plains[lo - 1] and plains[lo - 1] in title:
            lo -= 1
    if next_needles:
        nxt = next((i for i in range(lo + 1, len(plains)) if _plain_has(plains[i], next_needles)), None)
        if nxt is None:
            return False
        hi = nxt - 1
        while hi > lo and not plains[hi]:
            hi -= 1
    for i, (nodes, br) in enumerate(lines):
        if lo <= i <= hi:
            if i == hi and br is not None:
                br.extract()
            continue
        for n in nodes:
            n.extract()
        if br is not None:
            br.extract()
    return True


def _slice_body_by_needles(body, ch_title, start_needles, end_needles, clip_start, clip_end, head_plain="",
                           next_needles=None, lead=()):
    if not clip_start and not clip_end:
        return body

    def elem_plain(node):
        if isinstance(node, NavigableString):
            return _plain_for_match(str(node))
        parts = []
        stack = [node]
        while stack:
            cur = stack.pop()
            if isinstance(cur, NavigableString):
                if type(cur) is NavigableString:
                    parts.append(str(cur))
                continue
            if not isinstance(cur, Tag):
                continue
            nm = (cur.name or "").lower()
            if nm in ("rt", "rp"):
                continue
            if nm == "img":
                alt = cur.get("alt")
                if alt:
                    parts.append(str(alt))
                continue
            kids = cur.contents
            for k in reversed(kids):
                stack.append(k)
        return _plain_for_match("".join(parts))

    container = body
    for _ in range(6):
        elems = [c for c in container.contents if isinstance(c, Tag) or (isinstance(c, NavigableString) and c.strip())]
        if len(elems) == 1 and isinstance(elems[0], Tag) and elems[0].name in ("div", "section", "article", "main"):
            container = elems[0]
            continue
        if elems and len(elems) > 1:
            plains = [elem_plain(el) for el in elems]
            s_hits = [i for i, pl in enumerate(plains) if _plain_has(pl, start_needles)] if clip_start and start_needles else []
            e_hits = [i for i, pl in enumerate(plains) if _plain_has(pl, end_needles)] if clip_end and end_needles else []
            only_idx = None
            if s_hits and e_hits and s_hits[0] == e_hits[-1]:
                only_idx = s_hits[0]
            elif s_hits and not clip_end and len(s_hits) == 1:
                if not any(plains[s_hits[0] + 1:]):
                    only_idx = s_hits[0]
            elif e_hits and not clip_start and len(e_hits) == 1:
                if not any(plains[:e_hits[0]]):
                    only_idx = e_hits[0]
            if only_idx is not None and isinstance(elems[only_idx], Tag) and elems[only_idx].name in ("div", "section", "article", "main"):
                inner = [c for c in elems[only_idx].contents if isinstance(c, Tag) or (isinstance(c, NavigableString) and c.strip())]
                if len(inner) > 1:
                    container = elems[only_idx]
                    continue
            # The chapter's end inside a box that holds the next chapter too, its heading outside the
            # box: what stands before the box goes into it, and the end is cut inside
            k = e_hits[0] if len(e_hits) == 1 else None
            if (only_idx is None and k is not None and next_needles and (not clip_start or (s_hits and s_hits[0] < k))
                    and isinstance(elems[k], Tag) and elems[k].name in ("div", "section", "article", "main")
                    and _plain_has(plains[k], next_needles)
                    and not any(_plain_has(pl, next_needles) for pl in plains[:k])
                    and _ends_before_next(elems[k], elem_plain, end_needles, next_needles)):
                for el in reversed(elems[:k]):
                    elems[k].insert(0, el.extract())
                container = elems[k]
                continue
        break

    elems = [c for c in container.contents if isinstance(c, Tag) or (isinstance(c, NavigableString) and c.strip())]
    if len(elems) <= 1:
        only = elem_plain(elems[0]) if elems else ""
        if not only or (clip_start and start_needles and not _plain_has(only, start_needles)):
            return None
        if clip_end and next_needles and _plain_has(only, next_needles) and not _plain_has(only, end_needles or []):
            return None
        # One block holding both chapters, a line a <br>: cut at its lines, else shown from the index
        block = elems[0]
        if isinstance(block, Tag) and block.find("br", recursive=False) and (
                (clip_end and next_needles and _next_after_end(only, end_needles or [], next_needles))
                or (clip_start and start_needles and not _plain_has(elem_plain(block.contents[0]), start_needles))):
            return body if _cut_lines(block, elem_plain, ch_title, start_needles if clip_start else None,
                                      next_needles if clip_end else None) else None
        if clip_end and next_needles and _next_after_end(only, end_needles or [], next_needles):
            return None
        return body

    plains = [elem_plain(el) for el in elems]
    lo = 0
    hi = len(elems) - 1
    if clip_start and start_needles:
        found = next((i for i, pl in enumerate(plains) if _plain_has(pl, start_needles)), None)
        if found is None:
            return None
        lo = found
        # A heading, or one of the chapter's lines before its first long line, comes too when it
        # is just before the start, across up to three blank elements.
        ch_norm = _plain_for_match(ch_title.split("｜")[-1] if ch_title else "")
        lead_set = set(lead)
        cur = lo
        for _ in range(6):
            if cur <= 0:
                break
            prev_el = elems[cur - 1]
            prev_p = plains[cur - 1]
            is_head_tag = isinstance(prev_el, Tag) and prev_el.name in ("h1", "h2", "h3", "h4", "h5", "h6")
            if not prev_p and not is_head_tag and lo - cur < 3:
                cur -= 1
                continue
            # A title inside a long element (a list of contents) is not this chapter's heading.
            near_title = ch_norm and ((ch_norm in prev_p and len(prev_p) <= 2 * len(ch_norm) + 20) or prev_p in ch_norm)
            matches_title = bool(prev_p and (near_title or (head_plain and prev_p == head_plain)))
            if is_head_tag or matches_title or prev_p in lead_set:
                cur -= 1
                lo = cur
            else:
                break
    if clip_end and end_needles:
        cap = len(plains)
        if next_needles:
            own = start_needles or []
            # The next chapter's first line anywhere in an element: its heading may lead it in one box
            nxt_cap = next((i for i in range(lo + 1, len(plains))
                            if _opens_with(elems[i], plains[i], elem_plain, next_needles)
                            and not _plain_has(plains[i], own)), None)
            if nxt_cap is not None:
                cap = nxt_cap
        found = None
        for i in range(cap - 1, lo - 1, -1):
            if _plain_has(plains[i], end_needles):
                found = i
                break
        if found is None and cap < len(plains):
            for i in range(len(plains) - 1, cap - 1, -1):
                if _plain_has(plains[i], end_needles):
                    found = i
                    break
        if found is None:
            heads = [n for n in (next_needles or []) if n]
            own = start_needles or []
            first = next((i for i, pl in enumerate(plains) if own and _plain_has(pl, own)), lo)
            nxt = next((i for i in range(max(lo, first) + 1, len(plains))
                        if any(plains[i].startswith(n) for n in heads) and not _plain_has(plains[i], own)), None)
            if nxt is None:
                return None
            found = nxt - 1
        hi = found
    if lo > hi:
        return None
    wrapper = BeautifulSoup("<div></div>", "html.parser").div
    for el in elems[lo:hi + 1]:
        wrapper.append(el.extract())
    return wrapper


def _with_short_lines(whole, edge, rows, starts, back):
    kept, gap = edge, 0
    for x in rows:
        if back:
            k = edge - len(x) if whole.endswith(x, 0, edge) else -1
        else:
            k = edge if whole.startswith(x, edge) else -1
        if k < 0 and gap:
            near = range(max(0, edge - gap - len(x)), edge - len(x) + 1) if back else range(edge, edge + gap + 1)
            k = next((i for i in (reversed(near) if back else near) if i in starts and i + len(x) in starts and whole.startswith(x, i)), -1)
        if k < 0:
            gap += len(x) + 10
            continue
        edge, gap = k if back else k + len(x), 0
        if edge in starts:
            kept = edge
    return kept


def _cut_to_lines(body, own, title):
    leaves, at, size = [], [], 0
    for node in body.descendants:
        if type(node) is not NavigableString or node.find_parent(("rt", "rp")) is not None:
            continue
        text = _plain_for_match(str(node))
        if text:
            leaves.append(node)
            at.append(size)
            size += len(text)
    if size <= sum(len(x) for x in own) * 3 // 2 + 300:
        return
    whole = "".join(_plain_for_match(str(n)) for n in leaves)
    places = [i for i, x in enumerate(own) if len(x) >= 4 and x in whole]
    lines = [own[i] for i in places]
    single = [i for i, x in enumerate(lines) if whole.count(x) == 1]
    if not single:
        return
    mid = max(single, key=lambda i: len(lines[i]))
    first = last = whole.find(lines[mid])
    last += len(lines[mid])
    top = bottom = places[mid]
    # The lines follow each other: a hit further off than what is not found yet is the same words elsewhere
    slack = 500
    for i in reversed(places[:mid]):
        x = own[i]
        k = whole.rfind(x, max(0, first - len(x) - slack), first)
        slack = 500 if k >= 0 else slack + len(x)
        if k >= 0:
            first, top = k, i
    slack = 500
    for i in places[mid + 1:]:
        x = own[i]
        k = whole.find(x, last, last + len(x) + slack)
        slack = 500 if k >= 0 else slack + len(x)
        if k >= 0:
            last, bottom = k + len(x), i
    starts = set(at) | {size}
    first = _with_short_lines(whole, first, reversed(own[:top]), starts, True)
    last = _with_short_lines(whole, last, own[bottom + 1:], starts, False)
    ends = at[1:] + [size]
    run = whole[first:last]
    before = [n for n, e in zip(leaves, ends) if e <= first] if any(x in run for x in own[:5] if len(x) >= 4) else []
    name = _plain_for_match(title)
    while before and (before[-1].find_parent(("h1", "h2", "h3", "h4", "h5", "h6")) is not None or _plain_for_match(str(before[-1])) in name):
        before.pop()
    after = [n for n, s in zip(leaves, at) if s >= last] if any(x in run for x in own[-5:] if len(x) >= 4) else []
    kept = whole[len("".join(_plain_for_match(str(n)) for n in before)):len(whole) - sum(len(_plain_for_match(str(n))) for n in after)]
    if not (before or after) or any(x not in kept for x in lines):
        return
    order = {id(n): i for i, n in enumerate(body.descendants)}
    head_end = order[id(before[-1])] if before else -1
    tail_start = order[id(after[0])] if after else len(order)
    gone = [n for n in body.descendants if (order[id(n)] < head_end or order[id(n)] > tail_start)
            and (n.name in ("img", "svg", "hr", "br", "rt", "rp") if isinstance(n, Tag) else type(n) is NavigableString and not _plain_for_match(str(n)))]
    blocks = [n.find_parent(("p", "li", "dt", "dd", "td", "th", "div", "h1", "h2", "h3", "h4", "h5", "h6")) for n in before[-1:] + after[:1]]
    boxes = [n.parent for n in before + after + gone]
    for n in before + after + gone:
        n.extract()
    # A mark that stood beside the words cut last (a closing bracket, a note's brackets) goes with them
    for block in blocks:
        if block is not None and block is not body and not _plain_for_match(block.get_text()):
            marks = [n for n in block.descendants if type(n) is NavigableString]
            boxes += [n.parent for n in marks]
            for n in marks:
                n.extract()
    # A box left with nothing in it goes with what it held
    for box in boxes:
        while isinstance(box, Tag) and box is not body and box.parent is not None and not box.get_text(strip=True) and not box.find(("img", "svg", "hr")):
            up = box.parent
            box.extract()
            box = up


def _epub_db_fallback(db_epub, file_key, folder, reason, detail=""):
    reader_state._log_reader_fallback("epub", file_key, reason, detail)
    try:
        rng = db_epub.execute("SELECT first_rowid, last_rowid FROM chapters WHERE file = ? LIMIT 1", (file_key,)).fetchone()
    except sqlite3.OperationalError as error:
        if server.index_busy(error):
            raise
        rng = None
    if rng:
        rows = db_epub.execute(
            "SELECT rowid, line FROM epubs WHERE rowid BETWEEN ? AND ? AND file = ? ORDER BY rowid ASC",
            (rng["first_rowid"], rng["last_rowid"], file_key),
        ).fetchall()
    else:
        rows = db_epub.execute(
            "SELECT rowid, line FROM epubs WHERE file = ? ORDER BY rowid ASC", (file_key,)
        ).fetchall()
    from aobana.search.engine import query_highlight_args
    from aobana.search.furigana import highlight_and_furigana, work_key
    wk = work_key("epub", file_key)
    hl = query_highlight_args("", "epub")
    lines = []
    total_chars = 0
    for r in rows:
        reader_parts._part_check()
        line = r["line"]
        total_chars += len(line)
        lines.append({
            "rowid": r["rowid"],
            "html": highlight_and_furigana(line, mark=False, bold=False, work=wk, **hl),
            "text": line,
        })
    return {
        "media": "epub",
        "folder": folder,
        "file": file_key,
        "source": "db",
        "fallback_reason": reason,
        "writing_mode": "horizontal",
        "css": "",
        "html": "",
        "lines": lines,
        "char_count": total_chars,
    }


# The chapters read last, whole: one written as over a thousand small files takes seconds to put together, and was
# put together again at every opening. The key holds all it is made from, so a changed book or index makes it new.
_KEPT_CHAPTERS = OrderedDict()
_KEPT_LOCK = threading.Lock()
_KEPT_COUNT = 4
_KEPT_CHARS = 12_000_000


def _kept_chapter(key):
    with _KEPT_LOCK:
        hit = _KEPT_CHAPTERS.get(key)
        if hit is not None:
            _KEPT_CHAPTERS.move_to_end(key)
        return hit


def _keep_chapter(key, chapter):
    size = len(chapter["html"]) + len(chapter["css"])
    if size > _KEPT_CHARS:
        return
    with _KEPT_LOCK:
        _KEPT_CHAPTERS[key] = chapter
        _KEPT_CHAPTERS.move_to_end(key)
        while (len(_KEPT_CHAPTERS) > _KEPT_COUNT
               or sum(len(c["html"]) + len(c["css"]) for c in _KEPT_CHAPTERS.values()) > _KEPT_CHARS):
            _KEPT_CHAPTERS.popitem(last=False)


def _load_epub_chapter(db_epub, folder, file_key):
    try:
        ch_row = db_epub.execute(
            "SELECT source_id, first_rowid, last_rowid, lines FROM chapters WHERE file = ? LIMIT 1",
            (file_key,),
        ).fetchone()
    except sqlite3.OperationalError as error:
        # An index run holding epub.db: busy at once, never a chapters_missing fallback that waits on it twice more
        if server.index_busy(error):
            raise
        return _epub_db_fallback(db_epub, file_key, folder, "chapters_missing")
    if ch_row is None:
        r0 = db_epub.execute("SELECT source_id, MIN(rowid) AS a, MAX(rowid) AS b FROM epubs WHERE file = ?", (file_key,)).fetchone()
        if not r0 or r0["source_id"] is None:
            return None
        source_id, first_rid, last_rid = r0["source_id"], r0["a"], r0["b"]
    else:
        source_id, first_rid, last_rid = ch_row["source_id"], ch_row["first_rowid"], ch_row["last_rowid"]

    src = db_epub.execute("SELECT relpath, title, author FROM sources WHERE id = ?", (source_id,)).fetchone()
    if not src:
        return _epub_db_fallback(db_epub, file_key, folder, "source_missing")

    epub_path = paths.resolve_media_path("books", src["relpath"])
    if not epub_path or not os.path.isfile(epub_path):
        return _epub_db_fallback(db_epub, file_key, folder, "file_missing", src["relpath"])

    all_chs = db_epub.execute(
        "SELECT file, first_rowid, last_rowid FROM chapters WHERE source_id = ? ORDER BY first_rowid ASC",
        (source_id,),
    ).fetchall()
    ch_idx = next((i for i, c in enumerate(all_chs) if c["file"] == file_key), 0)
    own_rows = db_epub.execute(
        "SELECT line FROM epubs WHERE rowid BETWEEN ? AND ? AND file = ? ORDER BY rowid ASC",
        (first_rid, last_rid, file_key),
    ).fetchall()
    first_rows = own_rows[:5]
    last_rows = own_rows[-4:]
    first_line = _pick_anchor_line(first_rows, from_end=False)
    head_plain = _plain_for_match(first_rows[0]["line"]) if first_rows else ""
    last_line = _pick_anchor_line(last_rows, from_end=True)
    prev_last = ""
    next_first = ""
    if ch_idx > 0:
        p_lo, p_hi, p_file = all_chs[ch_idx - 1]["first_rowid"], all_chs[ch_idx - 1]["last_rowid"], all_chs[ch_idx - 1]["file"]
        p_rows = db_epub.execute(
            "SELECT line FROM epubs WHERE rowid BETWEEN ? AND ? AND file = ? ORDER BY rowid ASC",
            (max(p_lo, p_hi - 3), p_hi, p_file),
        ).fetchall()
        prev_last = _pick_anchor_line(p_rows, from_end=True)
    if ch_idx + 1 < len(all_chs):
        n_lo, n_hi, n_file = all_chs[ch_idx + 1]["first_rowid"], all_chs[ch_idx + 1]["last_rowid"], all_chs[ch_idx + 1]["file"]
        n_rows = db_epub.execute(
            "SELECT line FROM epubs WHERE rowid BETWEEN ? AND ? AND file = ? ORDER BY rowid ASC LIMIT 5",
            (n_lo, min(n_hi, n_lo + 4), n_file),
        ).fetchall()
        next_first = _pick_anchor_line(n_rows, from_end=False)

    ch_part = file_key.split("\\", 1)[1] if "\\" in file_key else file_key
    ch_title = re.sub(r"^\d+\.", "", ch_part)

    try:
        st = os.stat(epub_path)
        kept_key = (epub_path, st.st_mtime_ns, st.st_size, source_id, folder, file_key, ch_idx, len(all_chs),
                    prev_last, next_first, tuple(r["line"] for r in own_rows))
        kept = _kept_chapter(kept_key)
        if kept is not None:
            return dict(kept)
        meta = _epub_parse_meta(epub_path)
    except (OSError, zipfile.BadZipFile, KeyError, _ET.ParseError) as exc:
        return _epub_db_fallback(db_epub, file_key, folder, "file_unreadable", f"{type(exc).__name__}: {exc}")

    spine = meta["spine"]
    if not spine:
        return _epub_db_fallback(db_epub, file_key, folder, "empty_spine", src["relpath"])

    start_needles = _needle_variants(first_line)
    end_needles = _needle_variants(last_line)
    prev_needles = _needle_variants(prev_last)
    next_needles = _needle_variants(next_first)

    try:
        with zipfile.ZipFile(epub_path, "r") as zf:
            plain_cache = {}
            raw_cache = {}
            index_lines = [r["line"] for r in own_rows] + [x for x in (prev_last, next_first) if x]

            def get_raw(idx):
                if idx not in raw_cache:
                    raw_cache[idx] = media.page_pictures(zf.read(spine[idx]), spine[idx], zf, index_lines)
                return raw_cache[idx]

            def get_plain(idx):
                if idx not in plain_cache:
                    plain_cache[idx] = _xhtml_plain(get_raw(idx))
                return plain_cache[idx]

            ch_norm = re.sub(r"[\s\u3000]+", "", ch_title)
            ch_tail = re.sub(r"[\s\u3000]+", "", ch_title.split("｜")[-1]) if "｜" in ch_title else ch_norm
            toc_cands = []
            for sp_i, norm_lab, raw_lab in meta["toc"]:
                lab_tail = re.sub(r"[\s\u3000]+", "", raw_lab.split("｜")[-1]) if "｜" in raw_lab else norm_lab
                if norm_lab == ch_norm or (ch_tail and (norm_lab == ch_tail or lab_tail == ch_tail)):
                    if sp_i not in toc_cands:
                        toc_cands.append(sp_i)

            # The first file holding the chapter's first line is the start, and the end is the
            # file with its last line, or the one before the next chapter starts, within 40 files.
            # That pick stays when what it spans fits the chapter: at most three times its text
            # (plus 3,000 characters), and at least half of its lines in it. Otherwise each later
            # file holding the first line is tried, with no 40-file cap, and the first that reaches
            # the last line before the next chapter starts and fits is taken. The old pick stays if
            # none fits; the index is shown only when nothing reaches an end.
            own_plains = [x for x in (_plain_for_match(r["line"]) for r in own_rows) if x]
            budget = 3 * sum(len(x) for x in own_plains) + 3000
            probes = [x for x in own_plains if len(x) >= 4]
            if len(probes) > 60:
                step_p = len(probes) / 60
                probes = [probes[int(i * step_p)] for i in range(60)]

            def start_order():
                for cand in toc_cands:
                    yield cand
                    if cand + 1 < len(spine):
                        yield cand + 1
                guess = min(len(spine) - 1, int(ch_idx * len(spine) / max(len(all_chs), 1)))
                yield guess
                for step in range(1, len(spine)):
                    if guess + step < len(spine):
                        yield guess + step
                    if guess - step >= 0:
                        yield guess - step

            def starts():
                seen = set()
                for cand in start_order():
                    if cand in seen:
                        continue
                    seen.add(cand)
                    if _plain_has(get_plain(cand), start_needles):
                        yield cand

            def near_end(lo):
                if not end_needles or _plain_has(get_plain(lo), end_needles):
                    return lo
                for idx in range(lo + 1, min(len(spine) - 1, lo + 40) + 1):
                    if _plain_has(get_plain(idx), end_needles):
                        return idx
                    if next_needles and _plain_has(get_plain(idx), next_needles):
                        return max(lo, idx - 1)
                return None

            def far_end(lo):
                size = 0
                for idx in range(lo, len(spine)):
                    plain = get_plain(idx)
                    if _plain_has(plain, end_needles):
                        return idx
                    if idx > lo:
                        if next_needles and _plain_has(plain, next_needles):
                            return None
                        size += len(plain)
                        if size > budget:
                            return None
                return None

            def fits(lo, hi, other=False):
                a = get_plain(lo)
                # The anchors are the first and last long lines: short lines can come before and after.
                s0 = min([h for h in (a.find(n) for n in start_needles) if h >= 0] or [0])
                s = max(0, s0 - 200)
                z = get_plain(hi)
                e = max([z.rfind(n) + len(n) + 200 for n in end_needles if z.rfind(n) >= 0] or [len(z)])
                # Another start before the previous chapter's last line is a quote inside that chapter.
                if other and prev_needles and _plain_has(a[s0 + 1:] if lo != hi else a[s0 + 1:e - 200], prev_needles):
                    return False
                if lo == hi:
                    text = a[s:e] if e > s else a[s:]
                else:
                    text = a[s:] + "".join(get_plain(i) for i in range(lo + 1, hi)) + z[:e]
                if len(text) > budget:
                    return False
                return not probes or sum(1 for x in probes if x in text) * 2 >= len(probes)

            first_start = next(starts(), None) if start_needles else None

            if first_start is None and len(toc_cands) == 1:
                first_start = toc_cands[0]

            if first_start is None:
                return _epub_db_fallback(db_epub, file_key, folder, "chapter_unmapped", ch_title)

            near_hi = near_end(first_start)
            lo_idx = hi_idx = None
            if near_hi is not None and fits(first_start, near_hi):
                lo_idx, hi_idx = first_start, near_hi
            elif start_needles and end_needles:
                for n_tried, cand in enumerate(starts()):
                    if n_tried >= 8:
                        break
                    hi = far_end(cand)
                    if hi is not None and fits(cand, hi, other=True):
                        lo_idx, hi_idx = cand, hi
                        break
            # The next chapter's first line can be a short title that a title page before this
            # chapter's text says too (a novel's title, alone on its page): taken as the next chapter's start, it ended
            # the chapter on its first file, a notice of 81 characters, with its 2,766 lines unshown.
            # Last, the first file from the start holding the chapter's last line ends it, when the
            # span fits.
            if lo_idx is None and end_needles:
                for idx in range(first_start, len(spine)):
                    if _plain_has(get_plain(idx), end_needles):
                        if fits(first_start, idx):
                            lo_idx, hi_idx = first_start, idx
                        break
            if lo_idx is None:
                if near_hi is None:
                    return _epub_db_fallback(db_epub, file_key, folder, "end_unmatched", ch_title)
                lo_idx, hi_idx = first_start, near_hi

            # What was picked against the chapter's own lines, file by file. A file before the text
            # that is mostly another chapter's, and holds no line the files after it lack, is left out
            # (a line of the chapter quoted there was taken for its start). And while lines are
            # missing, the next file comes too when most of its text is theirs: a line said again and
            # again (「以上」 under each note) had ended the chapter at the first of them.
            own_long = list(dict.fromkeys(x for x in own_plains if len(x) >= 4))

            def mine(text):
                return {x for x in own_long if x in text}

            # The same over several files, their texts joined by a mark no line holds: file by file, every
            # line was looked for in each of a chapter's thousand files
            def mine_in(lo, hi):
                return mine("\n".join(get_plain(i) for i in range(lo, hi + 1)))

            for idx in range(lo_idx, hi_idx):
                plain = get_plain(idx)
                held = mine(plain)
                if held - mine_in(idx + 1, hi_idx):
                    break
                if len(plain) - sum(len(x) for x in held) > max(500, len(plain) // 2):
                    lo_idx = idx + 1
                elif len(plain) > 500:
                    break
            lacking = set(own_long) - mine_in(lo_idx, hi_idx)
            blank = 0
            for idx in range(hi_idx + 1, len(spine)):
                if not lacking or blank > 2:
                    break
                plain = get_plain(idx)
                if not plain:
                    blank += 1
                    continue
                nxt = [h for h in (plain.find(n) for n in next_needles) if h >= 0]
                plain = plain[:min(nxt)] if nxt else plain
                held = mine(plain)
                if not held & lacking or sum(len(x) for x in held) * 2 < len(plain):
                    break
                lacking -= held
                hi_idx, blank = idx, 0

            # The short lines before the first long line can be a page of their own (a heading
            # page): the file before comes too, across up to two empty files, when it holds nothing
            # but the start of those lines and nothing of the previous chapter's last line.
            anchor = _plain_for_match(first_line)
            lead_lines = []
            for r in first_rows:
                x = _plain_for_match(r["line"])
                if x == anchor:
                    break
                if x:
                    lead_lines.append(x)
            lead = "".join(lead_lines)
            if lead and lo_idx > 0 and not (prev_needles and _plain_has(get_plain(lo_idx), prev_needles)):
                a = get_plain(lo_idx)
                s0 = min([h for h in (a.find(n) for n in start_needles) if h >= 0] or [0])
                j = lo_idx - 1
                while j > 0 and lo_idx - j <= 2 and not get_plain(j):
                    j -= 1
                pp = get_plain(j)
                if pp and lead.startswith(pp) and pp not in a[:s0] and not _plain_has(pp, prev_needles):
                    lo_idx = j

            clip_start = bool(prev_needles and _plain_has(get_plain(lo_idx), prev_needles))
            clip_end = bool(next_needles and _plain_has(get_plain(hi_idx), next_needles))

            raw_css_seen = OrderedDict()
            html_parts = []
            detected_wm = None
            total_chars = 0

            for idx in range(lo_idx, hi_idx + 1):
                reader_parts._part_check()
                member = spine[idx]
                page_dir = posixpath.dirname(member)
                raw_xhtml = get_raw(idx)
                soup = BeautifulSoup(raw_xhtml, "html.parser")

                page_css = []
                for link in soup.find_all("link"):
                    rel = " ".join(link.get("rel") or []).lower() if isinstance(link.get("rel"), list) else str(link.get("rel") or "").lower()
                    if "stylesheet" in rel or str(link.get("type") or "").lower() == "text/css":
                        css_member = _norm_zip_member(page_dir, link.get("href"))
                        if css_member and css_member in meta["zip_names"]:
                            if css_member not in raw_css_seen:
                                raw_css_seen[css_member] = zf.read(css_member).decode("utf-8", errors="replace")
                            page_css.append(raw_css_seen[css_member])
                for st_tag in soup.find_all("style"):
                    st_txt = st_tag.string or st_tag.get_text() or ""
                    if st_txt.strip():
                        page_css.append(st_txt)
                        raw_css_seen[f"__inline_{idx}_{len(raw_css_seen)}"] = st_txt

                if detected_wm is None:
                    detected_wm = _detect_epub_writing_mode(soup, page_css, meta["ppd"])

                body = soup.find("body") or soup
                orig_body_id = (body.get("id") or "").strip() if isinstance(body, Tag) else ""
                do_start = clip_start and idx == lo_idx
                do_end = clip_end and idx == hi_idx
                if do_start or do_end:
                    sliced = _slice_body_by_needles(body, ch_title, start_needles, end_needles, do_start, do_end,
                                                    head_plain=head_plain, next_needles=next_needles if do_end else None,
                                                    lead=lead_lines)
                    if sliced is None:
                        return _epub_db_fallback(db_epub, file_key, folder, "slice_unmatched", ch_title)
                    body = sliced
                # Still far more than the chapter's lines at its first or last file: other chapters in the
                # same boxes
                if idx in (lo_idx, hi_idx):
                    _cut_to_lines(body, own_plains, ch_title)

                _sanitize_epub_fragment(body, source_id, page_dir, meta["zip_names"], cur_member=member)
                inner = body.decode_contents()
                total_chars += len(_plain_for_match(body.get_text()))
                sec_id_attr = ""
                if orig_body_id and not do_start:
                    pref_id = orig_body_id if orig_body_id.startswith("rm-ep-") else f"rm-ep-{orig_body_id}"
                    sec_id_attr = f' id="{_html_mod.escape(pref_id, quote=True)}"'
                html_parts.append(f'<section class="rm-epub-spine"{sec_id_attr} data-spine="{idx}" data-member="{_html_mod.escape(member, quote=True)}">{inner}</section>')

            scoped_css = _sanitize_epub_css(list(raw_css_seen.values()))
            chapter = {
                "media": "epub",
                "folder": folder,
                "file": file_key,
                "source_id": source_id,
                "source": "file",
                "fallback_reason": None,
                "writing_mode": detected_wm or "horizontal",
                "css": scoped_css,
                "html": "\n".join(html_parts),
                "lines": [],
                "char_count": total_chars,
            }
            _keep_chapter(kept_key, chapter)
            return dict(chapter)
    except (OSError, zipfile.BadZipFile, KeyError, RuntimeError, ValueError, zlib.error, EOFError) as exc:
        return _epub_db_fallback(db_epub, file_key, folder, "file_unreadable", f"{type(exc).__name__}: {exc}")


def _anchor_plain(raw_xhtml, frag, limit=600):
    soup = BeautifulSoup(raw_xhtml, "html.parser")
    for t in soup.find_all(["rt", "rp"]):
        t.decompose()
    start = None
    if frag:
        start = soup.find(id=frag) or soup.find(attrs={"name": frag})
    if start is None:
        start = soup.find("body") or soup
        pieces = [start.get_text()]
    else:
        pieces = []
        blk = start.find_parent(["p", "li", "dd", "dt", "td", "th", "h1", "h2", "h3", "h4", "h5", "h6"])
        if blk is not None:
            pre = []
            for s in blk.descendants:
                if s is start:
                    break
                if isinstance(s, NavigableString) and not isinstance(s, (Comment, CData, Declaration, Doctype, ProcessingInstruction)):
                    pre.append(str(s))
            pre_txt = "".join(pre).rsplit("。", 1)[-1][-240:]
            if pre_txt:
                pieces.append(pre_txt)
        for s in start.find_all_next(string=True):
            if isinstance(s, (Comment, CData, Declaration, Doctype, ProcessingInstruction)):
                continue
            pieces.append(str(s))
            if sum(len(p) for p in pieces) > limit * 2:
                break
    text = unicodedata.normalize("NFKC", "".join(pieces))
    return _PLAIN_NOISE_RE.sub("", text)[:limit]
