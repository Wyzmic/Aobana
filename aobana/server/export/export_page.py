import base64
import html
import hashlib
import json
import os
import re

from aobana import paths


def _cut(value, limit):
    if not isinstance(value, str):
        return ''
    return value[:limit] + '…' if len(value) > limit else value


def _text(value, limit=20000):
    return html.escape(_cut(value, limit))


def _in_script(value):
    said = json.dumps(value, ensure_ascii=False)
    for char in '<&\u2028\u2029':
        said = said.replace(char, f'\\u{ord(char):04x}')
    return said


def _lines(value):
    return _text(value).replace('\n', '<br>')


def _context_lines(card):
    context = card.get('context')
    lines = context.get('lines') if isinstance(context, dict) else None
    at = context.get('at') if isinstance(context, dict) else None
    if not isinstance(lines, list) or len(lines) > 4 * export_lines.CONTEXT_LINES + export_lines.NOTE_ROWS or not isinstance(at, list) \
            or len(at) != 2 or not all(isinstance(i, int) and not isinstance(i, bool) for i in at) \
            or not 0 <= at[0] <= at[1] < len(lines):
        return [], []
    lines = [line if isinstance(line, str) else '' for line in lines]
    return lines[:at[0]], lines[at[1] + 1:]


# What a page's buttons say, from the page that asks for it (exports.js, in the language of the app)
PAGE_LABELS = ('play_all', 'note_label', 'line_label', 'voice_label', 'pause_label', 'with_context', 'play_card',
               'speed_label', 'volume_label', 'slower_label', 'faster_label', 'theme_label', 'theme_paper',
               'theme_haze', 'theme_night', 'theme_midnight')
# The page's words in each language, for its language button: its labels, its title and its count line
WORD_KEYS = PAGE_LABELS + ('title', 'meta')
# Aobana's four themes as the page's colours (app.css): the scheme, the page, a card, the text, muted
# text, a rule, the accent and its tint; the light two, then the dark two
PAGE_THEMES = {
    'paper': ('light', '#f7f7f5', '#ffffff', '#1d2330', '#5b6576', '#e2e5ea', '#1f5fc4', 'rgba(43,114,231,.10)'),
    'haze': ('light', '#e4eaf1', '#f4f7fa', '#1b2433', '#4f5d70', '#cfd8e3', '#1c56b5', 'rgba(37,103,212,.12)'),
    'night': ('dark', '#181a1b', '#202225', '#f1f1f1', '#a0b0c0', '#2f3136', '#6aa6ff', 'rgba(61,139,253,.15)'),
    'midnight': ('dark', '#000000', '#080808', '#e0e0e0', '#888888', '#1a1a1a', '#6aa6ff', 'rgba(61,139,253,.15)'),
}
LIGHT_THEMES, DARK_THEMES = ('paper', 'haze'), ('night', 'midnight')
# The button for the lines around: a line with a fainter one above and below it
CONTEXT_ICON = ('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true">'
                '<path d="M5 6h14M5 18h14" opacity=".5"/><path d="M4 12h16" stroke-width="2.6"/></svg>')
PALETTE_ICON = ('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" '
                'stroke-linejoin="round" aria-hidden="true"><path d="M12 22a10 10 0 1 1 10-10c0 2.8-2.2 4-4 4h-2a2 2 0 0 0-1.6 3.2'
                'c.5.7.1 2.8-2.4 2.8z"/><circle cx="7.5" cy="10.5" r="1.2" fill="currentColor" stroke="none"/><circle cx="11" '
                'cy="6.8" r="1.2" fill="currentColor" stroke="none"/><circle cx="16" cy="7.8" r="1.2" fill="currentColor" stroke="none"/></svg>')
# The format of the page with audio: 2 since Aobana 3.4, written in the page (aobana-page), so a later
# format knows what it reads. The pages of 3.2 and 3.3, the releases with exports before it, have no
# mark; the first line of each one's script tells them apart (OLD_PAGE_MARKS: 3.3's, then 3.2's)
PAGE_FORMAT = 2
OLD_PAGE_MARKS = ("const every=[...document.querySelectorAll('audio')];const players=every.filter(p=>!p.classList.contains('cx'))",
                  "const players=[...document.querySelectorAll('audio')];let at=-1;")
PLAY_ICON = ('<svg class="ip" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" '
             'stroke-linejoin="round" aria-hidden="true"><path d="m9 5 11 7-11 7z"/></svg>'
             '<svg class="iz" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" '
             'stroke-linejoin="round" aria-hidden="true"><path d="M8 5v14M16 5v14"/></svg>')


def _label(text, cls='lbl', tag='span', key=None):
    k = f' data-k="{key}"' if key else ''
    return f'<{tag} class="{cls}" data-label="{text}"{k}></{tag}>'


def _page_theme(theme):
    theme = theme if isinstance(theme, dict) else {}
    mode = theme.get('mode') if theme.get('mode') in ('device', 'light', 'dark') else 'device'
    light = theme.get('light') if theme.get('light') in LIGHT_THEMES else 'paper'
    dark = theme.get('dark') if theme.get('dark') in DARK_THEMES else 'night'
    return mode, light, dark


def _theme_vars(name):
    scheme, page, card, ink, mute, rule, accent, soft = PAGE_THEMES[name]
    return (f'--paper:{page};--sheet:{card};--ink:{ink};--mute:{mute};--rule:{rule};--tsuyu:{accent};--soft:{soft};'
            f'--tint:color-mix(in srgb,{accent} 13%,{card});color-scheme:{scheme}')


def _theme_css(light, dark):
    return (f':root{{{_theme_vars(light)}}}\n@media (prefers-color-scheme:dark){{:root{{{_theme_vars(dark)}}}}}\n'
            + '\n'.join(f'html[data-theme="{name}"]{{{_theme_vars(name)}}}' for name in PAGE_THEMES))


def _say(template, n, date):
    text = re.sub(r'\{n\|([^|}]*)\|([^}]*)\}', lambda m: m.group(1) if n == 1 else m.group(2), template)
    return text.replace('{n}', f'{n:,}').replace('{date}', date)


def _page_words(words):
    if not isinstance(words, dict):
        return None
    out = {}
    for lang in ('ja', 'en'):
        said = words.get(lang)
        if not isinstance(said, dict) or not all(isinstance(said.get(k), str) for k in WORD_KEYS):
            return None
        out[lang] = {k: said[k][:400 if k == 'meta' else 200 if k == 'title' else 40] for k in WORD_KEYS}
    return out


def page_html(page, cards, audio, around=None):
    lang = 'ja' if page.get('lang') == 'ja' else 'en'
    label = {key: _text(page.get(key), 40) for key in PAGE_LABELS}
    mode, light, dark = _page_theme(page.get('theme'))
    words = _page_words(page.get('words'))
    around = around if around is not None else [None] * len(cards)
    out, voiced, with_context = [], 0, False
    for n, (card, clip, more) in enumerate(zip(cards, audio, around), 1):
        card = card if isinstance(card, dict) else {}
        sentence, source, note = card.get('sentence'), card.get('source'), card.get('note')
        before, after = _context_lines(card)
        more = more if isinstance(more, dict) else {}
        skip = len(before) + 1
        heard = 0

        def line(kind, text, cut, preload='none'):
            nonlocal heard
            if not cut:
                return f'<p class="{kind}" lang="ja">{text}</p>'
            heard += 1
            return (f'<p class="{kind} ln" lang="ja"><button type="button" class="lp" aria-label="{label["line_label"]}" data-ka="line_label">'
                    f'{PLAY_ICON}</button><span class="t">{text}</span>'
                    f'<audio preload="{preload}" src="data:audio/mpeg;base64,{cut}"></audio></p>')
        body = [line('cx', _lines(text), more.get(i)) for i, text in enumerate(before)]
        if isinstance(sentence, str) and sentence.strip():
            parts = card.get('parts')
            if isinstance(parts, list) and len(parts) == 3 and all(isinstance(p, str) for p in parts) \
                    and ''.join(parts) == sentence:
                text, kind = f'{_lines(parts[0])}<mark>{_lines(parts[1])}</mark>{_lines(parts[2])}', 'ja quoted'
            else:
                text, kind = _lines(sentence), 'ja'
            body.append(line(kind, text, clip, 'metadata'))
        elif clip:
            # A note with no quote has the audio of its place and no sentence: its ▶ on a row of its own
            body.append(line('ja', '', clip, 'metadata'))
        body += [line('cx', _lines(text), more.get(skip + i)) for i, text in enumerate(after)]
        if isinstance(source, str) and source.strip():
            body.append(f'<p class="src">{_text(source, 600)}</p>')
        if isinstance(note, str) and note.strip():
            body.append(f'<div class="note">{_label(label["note_label"], tag="b", key="note_label")}{_lines(note)}</div>')
        # The audiobook it came from, where another reads the same part (_second_reading)
        voice = card.get('voice')
        if clip and isinstance(voice, str) and voice.strip():
            body.append(f'<p class="voice">{_label(label["voice_label"], key="voice_label")}<span lang="ja">{_text(voice, 200)}</span></p>')
        voiced += heard > 0
        with_context = with_context or heard > (1 if clip else 0)
        # The number above the card's lines, in the ▶ column on a page with audio; beside it, where the
        # card has more than one line to hear, its button for them all, where the lines' text starts
        play = (f'<button type="button" class="cp" aria-label="{label["play_card"]}" data-ka="play_card">{PLAY_ICON}'
                f'{_label(label["play_card"], key="play_card")}</button>' if heard > 1 else '')
        out.append(f'<article class="card"><div class="head">{_label(n, "n lbl", "div")}{play}</div>{"".join(body)}</article>')
    # The theme button, with the app's four themes, and the language button where the page has both
    # languages' words; on every page, with audio or not
    pick = ''.join(f'<button type="button" class="look-opt" data-theme="{name}" role="menuitemradio" aria-checked="false" '
                   f'aria-label="{label["theme_" + name]}" data-ka="theme_{name}">'
                   f'<span class="sw {name}"></span>{_label(label["theme_" + name], key="theme_" + name)}</button>'
                   for name in PAGE_THEMES)
    tools = (f'<div class="look"><button type="button" class="look-btn" aria-label="{label["theme_label"]}" data-ka="theme_label" '
             f'title="{label["theme_label"]}" data-kt="theme_label" aria-haspopup="menu" aria-expanded="false">{PALETTE_ICON}</button>'
             f'<div class="look-panel" role="menu">{pick}</div></div>')
    if words:
        tools += (f'<button type="button" class="lang-btn" aria-label="{"English" if lang == "ja" else "日本語"}" '
                  f'title="{"English" if lang == "ja" else "日本語"}">{_label("A" if lang == "ja" else "あ")}</button>')
    tools = f'<div class="tools">{tools}</div>'
    bar = f'<div class="bar" role="toolbar"><span class="grow"></span>{tools}</div>'
    if voiced:
        every = ''
        if voiced > 1:
            every = f'<button type="button" id="all" class="all">{PLAY_ICON}{_label(label["play_all"], key="play_all")}</button>'
            if with_context:
                every += (f'<button type="button" id="ctx" class="all ctx" aria-pressed="false">{CONTEXT_ICON}'
                          f'{_label(label["with_context"], key="with_context")}</button>')
        # The speed as the app's player has it: a button with the speed that opens a slider with − and +,
        # on a phone the slider itself in the bar (player-ui.js .audio-speed)
        # On a phone the theme and language buttons go up on the first row, at the right of すべて再生 and
        # 前後の文を含める, the speed and volume on the row below (CSS order)
        bar = (f'<div class="bar" role="toolbar">{every}<span class="grow"></span>'
               f'<div class="speed"><button type="button" class="speed-btn" aria-label="{label["speed_label"]}" data-ka="speed_label" '
               f'aria-expanded="false" title="{label["speed_label"]}" data-kt="speed_label">{_label("1×")}</button>'
               f'<div class="speed-panel">{_label(label["speed_label"], "speed-name lbl", key="speed_label")}'
               f'<output class="speed-value lbl" data-label="1.00×"></output><div class="speed-row">'
               f'<button type="button" class="step" data-step="-1" aria-label="{label["slower_label"]}" data-ka="slower_label">{_label("−")}</button>'
               f'<input type="range" id="rate" min=".25" max="3" step=".05" value="1" aria-label="{label["speed_label"]}" data-ka="speed_label">'
               f'<button type="button" class="step" data-step="1" aria-label="{label["faster_label"]}" data-ka="faster_label">{_label("+")}</button>'
               f'</div></div></div>'
               f'<label class="vol">{_label(label["volume_label"], key="volume_label")}'
               f'<input type="range" id="vol" min="0" max="1" step=".01" value="1" aria-label="{label["volume_label"]}" data-ka="volume_label"></label>'
               f'{tools}<span class="brk"></span></div>')
    icon = _icon()
    icon = f'<link rel="icon" type="image/svg+xml" href="{icon}">\n' if icon else ''
    # The page's words as data, never as code
    said = f'<script type="application/json" id="words">{_in_script(words)}</script>\n' if words else ''
    fixed = {'light': light, 'dark': dark}.get(mode)
    fill = {'lang': lang, 'title': _text(page.get('title'), 200), 'meta': _text(page.get('meta'), 400),
            'bar': bar, 'cards': '\n'.join(out), 'icon': icon, 'format': str(PAGE_FORMAT), 'look': PAGE_LOOK,
            'wrap': 'wrap voiced' if voiced else 'wrap',
            'pause': _in_script(_cut(page.get('pause_label'), 40)), 'play': _in_script(_cut(page.get('line_label'), 40)),
            'themes': _theme_css(light, dark), 'words': said,
            'theme': (f' data-theme="{fixed}"' if fixed else '') + f' data-light="{light}" data-dark="{dark}"'}
    # One pass, so nothing a card says is read as a slot
    return re.sub(r'\{\{(\w+)\}\}', lambda m: fill[m.group(1)], PAGE)


def _icon():
    try:
        with open(os.path.join(paths.BASE_DIR, 'static', 'aobana.svg'), 'rb') as fh:
            return 'data:image/svg+xml;base64,' + base64.b64encode(fh.read()).decode('ascii')
    except OSError:
        return ''


# The page's look and keys follow the app's: a control's words drawn from data-label and never selected;
# a line's ▶ plain in a column as tall as its first line (player.css .audiobook-line); the line playing
# lit as the app lights it, and the last one heard kept lit, where Space plays it again and ← and → go
# on from; with nothing played yet, Space and → start the first card on the screen; the speed's slider and its − and + (player-ui.js); Space, ← and → left to a field, to IME
# input and to a button the keyboard reached, a clicked button letting them go
# Its //: lines are for whoever reads this file: they are left out of the page a user keeps
PAGE = re.sub(r'(?m)^//:.*\n', '', '''<!doctype html><html lang="{{lang}}"{{theme}}><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="generator" content="Aobana">
<meta name="aobana-page" content="{{format}}">
<meta name="aobana-look" content="{{look}}">
<meta name="darkreader-lock">
{{icon}}<title>{{title}}</title>
<style>
{{themes}}
:root{--gut:22px}
*{box-sizing:border-box}
body{margin:0;background:var(--paper);color:var(--ink);font:16px/1.6 "Hiragino Sans","Noto Sans JP","Yu Gothic UI","Meiryo",system-ui,sans-serif}
.wrap{max-width:760px;margin:0 auto;padding:28px max(16px,env(safe-area-inset-right)) 40px max(16px,env(safe-area-inset-left))}
h1{font-size:26px;line-height:1.35;margin:0 0 4px;overflow-wrap:anywhere}
.meta{color:var(--mute);font-size:14px;margin:0 0 14px}
.lbl::before{content:attr(data-label)}
button,label,.n,.bar{-webkit-user-select:none;user-select:none}
button{font:inherit;font-size:14px;color:inherit;background:none;border:0;padding:0;margin:0;cursor:pointer;display:inline-flex;align-items:center;justify-content:center;gap:6px;-webkit-tap-highlight-color:transparent}
button *{pointer-events:none}
:focus-visible{outline:2px solid var(--tsuyu);outline-offset:2px}
svg{width:14px;height:14px;flex:none}
.iz{display:none}
.is-on>.ip{display:none}
.is-on>.iz{display:block}
.bar{position:sticky;top:0;z-index:2;display:flex;flex-wrap:wrap;align-items:center;gap:8px 12px;margin:0 -8px 14px;padding:8px;
  background:color-mix(in srgb,var(--paper) 88%,transparent);-webkit-backdrop-filter:blur(8px);backdrop-filter:blur(8px);border-radius:0 0 12px 12px}
.grow{flex:1}
.all{height:34px;padding:0 14px 0 12px;border-radius:8px;border:1.5px solid var(--rule);background:var(--sheet);font-weight:600;color:var(--ink)}
.all svg{color:var(--tsuyu)}
.all.is-on{color:var(--tsuyu);background:var(--soft);border-color:var(--tsuyu)}
.speed{position:relative}
.speed-btn{width:56px;height:32px;border-radius:999px;border:1px solid var(--rule);background:var(--sheet);color:var(--tsuyu);font-size:13px;font-weight:600;font-variant-numeric:tabular-nums}
.speed.open .speed-btn{background:var(--soft);box-shadow:inset 0 0 0 1.5px var(--tsuyu);border-color:transparent}
.speed-panel{display:none;position:absolute;top:calc(100% + 8px);left:50%;translate:-50% 0;z-index:3;width:220px;padding:12px;text-align:center;
  background:var(--sheet);border:1px solid var(--rule);border-radius:12px;box-shadow:0 6px 24px rgba(0,0,0,.18)}
.speed.open .speed-panel{display:block}
.speed-name{display:none}
.speed-value{display:block;margin-bottom:8px;font-weight:600;font-variant-numeric:tabular-nums}
.speed-row{display:flex;align-items:center;gap:8px}
.speed-row input{flex:1;min-width:0}
.step{width:26px;height:26px;border-radius:50%;border:1px solid var(--rule);color:var(--tsuyu);font-size:16px}
.vol{display:inline-flex;align-items:center;gap:8px;font-size:14px;color:var(--mute)}
.vol input{width:90px}
.tools{display:flex;align-items:center;gap:8px;margin-left:auto}
.brk{display:none}
.look{position:relative}
.look-btn,.lang-btn{width:32px;height:32px;border-radius:8px;border:1px solid var(--rule);background:var(--sheet);color:var(--mute)}
.look-btn svg{width:16px;height:16px}
.lang-btn{font-size:13px;font-weight:600}
.look.open .look-btn{color:var(--tsuyu);background:var(--soft);box-shadow:inset 0 0 0 1.5px var(--tsuyu);border-color:transparent}
.look-panel{display:none;position:absolute;top:calc(100% + 8px);right:0;z-index:3;min-width:150px;padding:6px;
  background:var(--sheet);border:1px solid var(--rule);border-radius:12px;box-shadow:0 6px 24px rgba(0,0,0,.18)}
.look.open .look-panel{display:grid;gap:2px}
.look-opt{justify-content:flex-start;gap:10px;height:34px;padding:0 10px;border-radius:8px;color:var(--ink)}
.look-opt[aria-checked="true"]{background:var(--soft);color:var(--tsuyu);font-weight:600}
.sw{width:16px;height:16px;border-radius:5px;border:1px solid var(--rule);position:relative;overflow:hidden;flex:none}
.sw::after{content:"";position:absolute;right:2px;bottom:2px;width:6px;height:6px;border-radius:50%}
.sw.paper{background:#f7f7f5}.sw.paper::after{background:#2b72e7}.sw.haze{background:#e4eaf1}.sw.haze::after{background:#2567d4}
.sw.night{background:#202225}.sw.night::after{background:#3d8bfd}.sw.midnight{background:#000}.sw.midnight::after{background:#3d8bfd}
input[type=range]{-webkit-appearance:none;appearance:none;background:transparent;cursor:pointer;height:14px;margin:0;padding:0;touch-action:none;
  --rest:rgba(128,128,128,.45);--fill:100%;--track:linear-gradient(to right,var(--tsuyu) var(--fill),var(--rest) var(--fill))}
input[type=range]::-webkit-slider-runnable-track{height:3px;border-radius:3px;background:var(--track)}
input[type=range]::-webkit-slider-thumb{-webkit-appearance:none;appearance:none;width:12px;height:12px;border:0;border-radius:50%;background:var(--tsuyu);margin-top:-4.5px}
input[type=range]::-moz-range-track{height:3px;border-radius:3px;background:var(--track)}
input[type=range]::-moz-range-thumb{width:12px;height:12px;border:0;border-radius:50%;background:var(--tsuyu)}
.card{background:var(--sheet);border:1px solid var(--rule);border-radius:12px;padding:12px 16px 14px;margin-bottom:12px;scroll-margin:72px}
.card.playing{border-color:color-mix(in srgb,var(--tsuyu) 75%,var(--rule))}
.head{display:flex;align-items:center;gap:10px;min-height:26px;margin:0 0 4px}
.n{color:var(--mute);font-size:13px;line-height:1.3;font-variant-numeric:tabular-nums}
.voiced .head{display:grid;grid-template-columns:var(--gut) auto;justify-content:start;gap:0}
.cp{font-size:12px;height:24px;padding:0 10px 0 8px;border-radius:999px;background:var(--tint);color:var(--tsuyu);gap:4px}
.cp svg{width:12px;height:12px}
.cp.is-on{background:var(--tsuyu);color:var(--sheet)}
.ja{font-size:18px;line-height:1.6;font-weight:600;margin:0 0 4px;overflow-wrap:anywhere}
.src{color:var(--mute);font-size:13px;margin:0 0 8px;overflow-wrap:anywhere}
.voice{color:var(--mute);font-size:13px;margin:6px 0 0;overflow-wrap:anywhere}
.voice>.lbl::after{content:":";margin-right:.35em}
.note{background:var(--tint);border-radius:8px;padding:8px 10px;margin:0 0 10px;font-size:15px;overflow-wrap:anywhere}
.note b{display:block;font-size:12px;color:var(--mute);font-weight:500}
.cx{color:var(--mute);font-size:16px;line-height:1.6;margin:0 0 4px;overflow-wrap:anywhere}
.ja+.cx{margin-top:2px}
.voiced .card>:not(.head,.ln){margin-left:var(--gut)}
.ln{display:grid;grid-template-columns:var(--gut) minmax(0,1fr);margin-left:-6px;padding-left:6px;border-radius:0 5px 5px 0}
.ln .t{min-width:0}
.lp{position:relative;width:var(--gut);height:1.6em;height:1lh;font-size:inherit;line-height:inherit;justify-content:flex-start;color:var(--mute)}
.quoted{color:var(--mute)}
mark{background:none;color:var(--ink)}
.ln.on{color:var(--ink);background:var(--soft);box-shadow:inset 3px 0 var(--tsuyu)}
.ln.on .lp{color:var(--tsuyu)}
audio{display:none}
.card>:last-child{margin-bottom:0}
@media (hover:hover){.lp:hover,.step:hover,.speed-btn:hover,.look-btn:hover,.lang-btn:hover{color:var(--tsuyu)}.look-opt:hover{background:var(--soft)}.all:hover{border-color:var(--tsuyu)}.cp:hover{filter:brightness(1.05)}}
@media (pointer:coarse){.lp::after{content:"";position:absolute;inset:-8px -6px -8px -10px}.all{height:40px}.speed-btn{height:40px}.look-btn,.lang-btn{width:40px;height:40px}.look-opt{height:42px}
  input[type=range]{height:28px}input[type=range]::-webkit-slider-thumb{width:18px;height:18px;margin-top:-7.5px}input[type=range]::-moz-range-thumb{width:18px;height:18px}}
@media (max-width:720px){.speed-btn{display:none}.speed-panel,.speed.open .speed-panel{display:flex;align-items:center;gap:6px;position:static;translate:none;width:auto;padding:0;border:0;background:none;box-shadow:none;font-size:14px;color:var(--mute)}
  .speed-name{display:inline}.speed-value{display:inline;margin:0;font-weight:normal;min-width:3.2em}.speed-row{width:110px}.speed-row .step{display:none}.vol input{width:110px}.grow{display:none}
  .tools{order:1}.brk{order:2;display:block;flex-basis:100%;height:0}.speed,.vol{order:3}}
@media (max-width:520px){.wrap{padding-top:20px}.bar{gap:6px 10px}.all{padding:0 11px 0 10px}.tools{gap:6px}}
</style></head><body><main class="{{wrap}}">
<h1>{{title}}</h1>
<p class="meta">{{meta}}</p>
{{bar}}
{{cards}}
</main>
{{words}}<script>
(()=>{const $=(s,r=document)=>[...r.querySelectorAll(s)];const LINES=$('p.ln'),CARDS=$('.card'),ALL=document.getElementById('all'),CTX=document.getElementById('ctx'),RATE=document.getElementById('rate'),VOL=document.getElementById('vol'),SPEED=document.querySelector('.speed');
const H=document.documentElement,LOOK=document.querySelector('.look'),LANGB=document.querySelector('.lang-btn'),DARK=matchMedia('(prefers-color-scheme: dark)');
const W=(()=>{const e=document.getElementById('words');try{return e?JSON.parse(e.textContent):null}catch(x){return null}})();
function say(k,d){return W&&W[H.lang]&&W[H.lang][k]||d}
const P={rate:1,volume:1};const audioOf=p=>p.querySelector('audio'),HEARD=LINES.map(audioOf);let run=[],at=-1,from=null,cur=null,clicked=null;
function linesOf(c){return $('p.ln',c).map(audioOf)}
function paint(){const on=!!cur&&!cur.paused;LINES.forEach(p=>{const a=audioOf(p),me=a===cur;p.classList.toggle('on',me);const b=p.querySelector('.lp');b.classList.toggle('is-on',me&&on);b.setAttribute('aria-label',me&&on?say('pause_label',{{pause}}):say('line_label',{{play}}))});
CARDS.forEach(c=>{c.classList.toggle('playing',on&&c.contains(cur));const b=c.querySelector('.cp');if(b)b.classList.toggle('is-on',from===c&&on)});if(ALL)ALL.classList.toggle('is-on',from==='all'&&on)}
function play(a){if(cur&&cur!==a)cur.pause();cur=a;a.playbackRate=P.rate;a.volume=P.volume;a.currentTime=0;a.play().catch(()=>{});const c=a.closest('.card'),r=c.getBoundingClientRect();if(r.top<70||r.bottom>innerHeight)c.scrollIntoView({block:'nearest'});paint()}
function start(list,who){if(cur)cur.pause();run=list;at=0;from=who;cur=null;if(list.length)play(list[0]);else paint()}
function toggle(){if(!cur)return;if(cur.paused)cur.play().catch(()=>{});else cur.pause()}
//: ← and → go a line back or on: within what is playing, then on to the page's lines before or after it, as the
//: app's player steps through a file's lines
function step(d){if(!cur)return;const i=at+d;if(run.length>1&&i>=0&&i<run.length){at=i;play(run[at]);return}
const pool=from==='all'&&!ctxOn()?HEARD.filter(a=>a.closest('.ja')):HEARD,j=pool.indexOf(cur)+d;if(j<0||j>=pool.length)return;start([pool[j]],null)}
//: The first card on the screen with a line to hear, below the bar: its sentence, or its first line with audio
function onScreen(){const bar=document.querySelector('.bar'),top=bar?bar.getBoundingClientRect().bottom:0;
for(const c of CARDS){const l=$('p.ln',c),m=l.find(p=>p.classList.contains('ja'))||l[0];if(!m)continue;const r=m.getBoundingClientRect();if(r.bottom>top&&r.top<innerHeight)return audioOf(m)}return null}
$('audio').forEach(a=>{a.addEventListener('play',()=>{$('audio').forEach(q=>{if(q!==a)q.pause()});paint()});a.addEventListener('pause',paint);
a.addEventListener('ended',()=>{if(a!==cur)return;if(at+1<run.length){at++;play(run[at])}else{run=[a];at=0;from=null;paint()}})});
LINES.forEach(p=>{const a=audioOf(p);p.querySelector('.lp').onclick=()=>{if(a===cur&&from===null)toggle();else start([a],null)}});
CARDS.forEach(c=>{const b=c.querySelector('.cp');if(b)b.onclick=()=>{if(from===c)toggle();else start(linesOf(c),c)}});
function startAll(first){const cs=CARDS.slice(Math.max(0,CARDS.indexOf(first)));start(ctxOn()?cs.flatMap(linesOf):cs.flatMap(c=>linesOf(c).filter(a=>a.closest('.ja'))),'all')}
if(ALL)ALL.onclick=()=>{if(from==='all')toggle();else startAll(CARDS[0])};
function ctxOn(){return !!CTX&&CTX.getAttribute('aria-pressed')==='true'}
if(CTX)CTX.onclick=()=>{const on=!ctxOn();CTX.setAttribute('aria-pressed',String(on));CTX.classList.toggle('is-on',on);if(from!=='all')return;const c=cur&&cur.closest('.card'),was=!!cur&&!cur.paused;
if(was)startAll(c);else{if(cur)cur.pause();run=[];at=-1;from=null;cur=null;paint()}};
function fill(input,share){input.style.setProperty('--fill',share*100+'%')}
function rate(r){P.rate=Math.round(Math.min(3,Math.max(.25,r))*100)/100;if(!SPEED)return;SPEED.querySelector('.speed-btn .lbl').dataset.label=+P.rate.toFixed(2)+'×';
SPEED.querySelector('.speed-value').dataset.label=P.rate.toFixed(2)+'×';if(!RATE.matches(':active'))RATE.value=String(P.rate);fill(RATE,(P.rate-.25)/2.75);if(cur)cur.playbackRate=P.rate}
function closeSpeed(){if(!SPEED)return;SPEED.classList.remove('open');SPEED.querySelector('.speed-btn').setAttribute('aria-expanded','false')}
if(SPEED){const btn=SPEED.querySelector('.speed-btn');btn.onclick=()=>{const open=!SPEED.classList.contains('open');closeLook();SPEED.classList.toggle('open',open);btn.setAttribute('aria-expanded',String(open));if(open)RATE.focus()};
RATE.oninput=()=>rate(Number(RATE.value));$('.step',SPEED).forEach(b=>b.onclick=()=>rate(P.rate+Number(b.dataset.step)*.05));rate(1)}
//: The theme: the app's when the page was written (the device's light or dark, or always one) until one is
//: picked here, for as long as the page is open
function shown(){return H.dataset.theme||(DARK.matches?H.dataset.dark:H.dataset.light)}
function markLook(){if(LOOK)$('.look-opt',LOOK).forEach(b=>b.setAttribute('aria-checked',String(b.dataset.theme===shown())))}
function closeLook(){if(!LOOK)return;LOOK.classList.remove('open');LOOK.querySelector('.look-btn').setAttribute('aria-expanded','false')}
if(LOOK){const btn=LOOK.querySelector('.look-btn');btn.onclick=()=>{const open=!LOOK.classList.contains('open');closeSpeed();LOOK.classList.toggle('open',open);
btn.setAttribute('aria-expanded',String(open));markLook()};$('.look-opt',LOOK).forEach(b=>b.onclick=()=>{H.dataset.theme=b.dataset.theme;markLook();closeLook()});
if(DARK.addEventListener)DARK.addEventListener('change',markLook);markLook()}
//: The language: the page's own words in the other one, the title and the count line too; the cards'
//: sentences, sources and notes as they were written
if(LANGB&&W)LANGB.onclick=()=>{H.lang=H.lang==='ja'?'en':'ja';$('[data-k]').forEach(e=>e.dataset.label=say(e.dataset.k,e.dataset.label));
$('[data-ka]').forEach(e=>e.setAttribute('aria-label',say(e.dataset.ka,e.getAttribute('aria-label'))));$('[data-kt]').forEach(e=>e.title=say(e.dataset.kt,e.title));
document.title=say('title',document.title);const h=document.querySelector('h1'),m=document.querySelector('.meta');if(h)h.textContent=say('title',h.textContent);if(m)m.textContent=say('meta',m.textContent);
const other=H.lang==='ja'?'English':'日本語';LANGB.setAttribute('aria-label',other);LANGB.title=other;LANGB.querySelector('.lbl').dataset.label=H.lang==='ja'?'A':'あ';paint()};
if(VOL){fill(VOL,1);VOL.oninput=()=>{P.volume=Number(VOL.value);fill(VOL,P.volume);if(cur)cur.volume=P.volume}}
document.addEventListener('pointerdown',e=>{clicked=e.target.closest?e.target.closest('button'):null;if(SPEED&&!SPEED.contains(e.target))closeSpeed();if(LOOK&&!LOOK.contains(e.target))closeLook()},true);
document.addEventListener('keydown',e=>{if(e.isComposing||e.keyCode===229)return;
if(e.key==='Escape'&&SPEED&&SPEED.classList.contains('open')){e.preventDefault();closeSpeed();SPEED.querySelector('.speed-btn').focus();return}
if(e.key==='Escape'&&LOOK&&LOOK.classList.contains('open')){e.preventDefault();closeLook();LOOK.querySelector('.look-btn').focus();return}
if(e.key==='Tab'){clicked=null;return}
const space=e.key===' ';if(!space&&e.key!=='ArrowLeft'&&e.key!=='ArrowRight')return;
if(e.altKey||e.ctrlKey||e.metaKey||e.shiftKey)return;const t=e.target;
if(t.closest&&t.closest('input,textarea,select,[contenteditable="true"],[role="textbox"]'))return;
const button=t.closest&&t.closest('button');if(button&&button!==clicked)return;
//: Nothing played yet: Space and → start the first card on the screen, as the app's Space starts the first
//: sentence there; with none there, Space scrolls as on any page
const first=cur||e.key==='ArrowLeft'?null:onScreen();if(!cur&&!first)return;
e.preventDefault();if(button)button.blur();clicked=null;if(e.repeat)return;
if(first)start([first],null);else if(space)toggle();else step(e.key==='ArrowRight'?1:-1)});
paint()})();
</script></body></html>
''')
# Today's look of the page in its format, written in it (aobana-look): a page of this format with
# another look, or none, is written again in today's (_upgrade_pages), its cards read back as they are
PAGE_LOOK = hashlib.sha1((PAGE + repr(PAGE_THEMES)).encode('utf-8')).hexdigest()[:12]
PAGE_MARK = f'<meta name="aobana-page" content="{PAGE_FORMAT}">'
LOOK_MARK = f'<meta name="aobana-look" content="{PAGE_LOOK}">'


def _stale_look(head):
    return PAGE_MARK in head and LOOK_MARK not in head


# Last: these modules import this one; their names are read when a function runs.
from aobana.server.export import export_lines
