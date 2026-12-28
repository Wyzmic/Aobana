import base64
import codecs
import concurrent.futures
import datetime
import os
import sqlite3
import subprocess
import threading
import uuid

from flask import abort, jsonify, request, send_file

from aobana import paths
from aobana.server import app as server
from aobana.server.export import export_lines
from aobana.server.export.export_page import page_html
from aobana.server.export.export_upgrade import _UPGRADE, _UPGRADE_LOCK, _upgrade_in_app

app = server.app


@app.route('/api/export/plan', methods=['POST'])
def api_export_plan():
    server._require_page()
    body = request.get_json(silent=True)
    items = export_lines._items(body)
    client = body.get('client')
    look = export_lines._look_start(client)
    with_context = body.get('context') is True
    with_sound = with_context and body.get('context_audio') is True
    seconds, matched, contexts, extra, found, names = [], 0, [], 0.0, [], []
    for item in items:
        if export_lines._look_stale(client, look):
            return jsonify({'error': 'stopped'}), 409
        ref, came, name, clip = export_lines._item_found(item)
        matched += came
        seconds.append(export_lines._seconds(clip))
        found.append(ref)
        names.append(name or None)
        if with_context:
            context = export_lines._context(item.get('context')) if isinstance(item, dict) else None
            if context is not None:
                if not with_sound:
                    context['audio'] = None
                elif context.get('audio') is None:
                    context['audio'] = export_lines._context_match(context, item.get('match'))
                # One line at a time, in its lines' order (_context_line_refs): the page sends them back
                refs = export_lines._context_line_refs(context)
                context['audio'] = {'lines': refs} if any(refs) else None
                heard = [s for s in (export_lines._seconds(export_lines._line_clip(ref)) for ref in refs if ref) if s]
                context['seconds'] = round(sum(heard), 2) if heard else None
                extra += context['seconds'] or 0
            contexts.append(context)
    heard = [s for s in seconds if s is not None]
    answer = {'ffmpeg': bool(paths.ffmpeg_path()), 'audio': len(heard), 'matched': matched,
              'bytes': int((sum(heard) + extra) * export_lines.PAGE_BYTES_PER_SECOND), 'seconds': seconds,
              'found': found, 'names': names, 'blocked': export_lines.overlapping_media_folder()}
    if with_context:
        answer['contexts'] = contexts
    return jsonify(answer)


@app.route('/api/export/voices', methods=['POST'])
def api_export_voices():
    server._require_page()
    from aobana.search import audiobook, pairing
    matches = export_lines._items(request.get_json(silent=True), 'matches')
    conn, db_epub = export_lines._audiobook_conn(), server.get_db()[1]
    paired, out = {}, []
    for match in matches:
        voice = None
        try:
            if conn is not None and isinstance(match, dict) and match.get('media') == 'audio' and isinstance(match.get('note'), dict):
                found = export_lines._audiobook_note_rows(match)
                if found is not None and audiobook.heard(conn, [found[1]]):
                    _, _, rows, first, last = found
                    said = audiobook.row_source(conn, rows[first][0])
                    voice = {'file': said[1], 'rows': [row[0] for row in rows[first:last + 1]
                                                         if row[5] != audiobook.TEXT_ONLY]} if said else None
            elif conn is not None and db_epub is not None and isinstance(match, dict) and match.get('media') == 'epub' \
                    and isinstance(match.get('text'), str) and 0 < len(match['text']) <= export_lines.MATCH_CHARS \
                    and isinstance(match.get('work'), str):
                work = match['work']
                if work not in paired:
                    paired[work] = pairing.book_audiobooks(conn, db_epub, work)
                if paired[work]:
                    around, share = export_lines._match_place(match.get('place'))
                    found = audiobook.same_sentence(conn, match['text'], work, 'epub', around, share, paired[work])
                    if found and audiobook.heard(conn, [found[0]]):
                        said = audiobook.row_source(conn, found[1])
                        voice = {'file': said[1], 'rows': list(range(found[1], found[2] + 1))} if said else None
        except (ValueError, OSError, IndexError, TypeError, KeyError, sqlite3.Error):
            voice = None
        out.append(voice)
    return jsonify({'voices': out})


@app.route('/api/export/marked', methods=['POST'])
def api_export_marked():
    server._require_page()
    from aobana.server.reader import reader_state as reader
    wanted = {}
    for ref in export_lines._items(request.get_json(silent=True), 'notes'):
        if not isinstance(ref, dict) or not all(isinstance(ref.get(k), str) and ref.get(k) for k in ('media', 'folder', 'id')):
            continue
        media = ref['media'].strip().lower()
        if media in reader._READER_ALLOWED_MEDIA:
            wanted.setdefault(f"{media}:{reader._work_folder(media, ref['folder'])}", set()).add(ref['id'])
    now = int(datetime.datetime.now().timestamp())
    works = {}
    with reader._READER_NOTES_LOCK:
        doc = reader._read_reader_notes()
        for wkey, ids in wanted.items():
            notes = doc['works'].get(wkey)
            if not isinstance(notes, list):
                continue
            hit = False
            for note in notes:
                if isinstance(note, dict) and note.get('id') in ids:
                    note['exported_at'] = now
                    hit = True
            if hit:
                works[wkey] = reader._sorted_work_notes(notes, wkey)
        if works:
            reader._write_reader_notes(doc)
    return jsonify({'ok': True, 'at': now, 'works': works})


def _written(folder, stem, ext, data):
    try:
        path, same = export_lines._write(folder, stem, ext, data)
    except OSError as error:
        return jsonify({'error': 'write', 'detail': str(error)}), 500
    return jsonify(dict(export_lines._answer(path), same=same))


@app.route('/api/title-keys', methods=['POST'])
def api_title_keys():
    server._require_page()
    from aobana.search import titles
    names = export_lines._items(request.get_json(silent=True), 'titles')
    return jsonify({'keys': [titles.get_sort_key(name).hex() if isinstance(name, str) else '' for name in names]})


@app.route('/api/export', methods=['POST'])
def api_export():
    server._require_page()
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        abort(400)
    kind, fmt = body.get('kind'), body.get('format')
    if kind not in export_lines.KINDS or fmt not in export_lines.FORMATS:
        return jsonify({'error': 'Unknown kind or format'}), 400
    blocked = export_lines.overlapping_media_folder()
    if blocked:
        return jsonify({'error': 'inside_media', 'folder': blocked}), 409
    folder, stem = export_lines._target(kind, fmt, body.get('name'), body.get('stamp') is True)
    if fmt != 'html':
        text = body.get('text')
        if not isinstance(text, str) or not text.strip() or len(text) > export_lines.MAX_TEXT:
            return jsonify({'error': 'Nothing to write'}), 400
        data = (codecs.BOM_UTF8 if fmt == 'txt' else b'') + (text.rstrip() + '\n').encode('utf-8')
        return _written(folder, stem, fmt, data)
    page = body.get('page')
    if not isinstance(page, dict):
        abort(400)
    cards = export_lines._items(page, 'cards')
    if not cards:
        return jsonify({'error': 'Nothing to write'}), 400
    if body.get('audio') is False:
        return _written(folder, stem, 'html', page_html(page, cards, [None] * len(cards)).encode('utf-8'))
    if not paths.ffmpeg_path():
        return jsonify({'error': 'ffmpeg'}), 503
    # Each card's own line's audio, as the plan found it, then each line of its context with audio, cut together
    planned_missing = set()
    clips = []
    for n, card in enumerate(cards):
        clip = export_lines._card_clip(card)
        clips.append(clip)
        if clip is None and isinstance(card, dict) and (card.get('found') or card.get('audio')):
            planned_missing.add(n)
    places = []
    for n, card in enumerate(cards):
        refs = export_lines._context_line_refs(card.get('context')) if isinstance(card, dict) else []
        for i, ref in enumerate(refs):
            clip = export_lines._line_clip(ref) if ref else None
            if clip:
                places.append((n, i))
                clips.append(clip)
            elif ref:
                planned_missing.add(n)
    if not any(clips):
        return jsonify({'error': 'no_audio'}), 400
    job = uuid.uuid4().hex
    with export_lines._JOBS_LOCK:
        for old in [k for k, v in export_lines._JOBS.items() if v.get('finished')][:-8]:
            export_lines._JOBS.pop(old, None)
        export_lines._JOBS[job] = {'done': 0, 'total': sum(1 for c in clips if c), 'finished': False}
    threading.Thread(target=_page_job, args=(job, page, cards, clips, places, folder, stem, planned_missing), daemon=True).start()
    return jsonify({'job': job})


@app.route('/api/export/job/<job>')
def api_export_job(job):
    with export_lines._JOBS_LOCK:
        state = dict(export_lines._JOBS.get(job) or {})
    if not state:
        return jsonify({'error': 'Unknown job'}), 404
    return jsonify(state)


def _progress(job, **change):
    with export_lines._JOBS_LOCK:
        if job in export_lines._JOBS:
            export_lines._JOBS[job].update(change)


def _cut(clip):
    from aobana.server.audio_cut import cut_mp3, level_mp3
    if clip.start is None:
        return level_mp3(clip.path, clip.gain, timeout=120)
    return cut_mp3(clip.path, clip.start, clip.end, timeout=60, gain_db=clip.gain)


def _page_job(job, page, cards, clips, places, folder, stem, planned_missing=()):
    from aobana.server.audio_cut import FfmpegMissing
    audio = [None] * len(clips)
    # The cards with a clip that vanished between plan and export, or could not be cut
    owners = list(range(len(cards))) + [n for n, _ in places]
    missing = set(planned_missing)
    try:
        wanted = [i for i, clip in enumerate(clips) if clip]
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            futures = {pool.submit(_cut, clips[i]): i for i in wanted}
            done = 0
            for future in concurrent.futures.as_completed(futures):
                i = futures[future]
                try:
                    audio[i] = base64.b64encode(future.result()).decode('ascii')
                except FfmpegMissing:
                    raise
                except (ValueError, OSError, subprocess.SubprocessError):
                    missing.add(owners[i])
                done += 1
                _progress(job, done=done)
        if not any(audio):
            _progress(job, finished=True, error='no_audio')
            return
        own, around = audio[:len(cards)], [{} for _ in cards]
        for (n, i), cut in zip(places, audio[len(cards):]):
            if cut:
                around[n][i] = cut
        path, same = export_lines._write(folder, stem, 'html', page_html(page, cards, own, around).encode('utf-8'))
        _progress(job, finished=True, result=dict(export_lines._answer(path), missing=len(missing), same=same))
    except FfmpegMissing:
        _progress(job, finished=True, error='ffmpeg')
    except Exception as error:
        _progress(job, finished=True, error='write', detail=str(error))


@app.route('/api/export/upgrade-pages', methods=['GET', 'POST'])
def api_export_upgrade_pages():
    if request.method == 'POST':
        server._require_page()
        body = request.get_json(silent=True) or {}
        body = body if isinstance(body, dict) else {}
        with _UPGRADE_LOCK:
            if body.get('dismiss'):
                _UPGRADE['dismissed'] = True
            elif not _UPGRADE['started']:
                _UPGRADE['started'] = True
                labels = body.get('labels')
                labels = dict(labels) if isinstance(labels, dict) else {}
                labels['theme'] = body.get('theme')
                threading.Thread(target=_upgrade_in_app, args=(labels,), daemon=True).start()
    return jsonify(dict(_UPGRADE))


@app.route('/exports/<path:rel>')
def exports_file(rel):
    path = export_lines._exports_file(rel)
    kind = export_lines.SERVED.get(os.path.splitext(path or '')[1].lower())
    if path is None or kind is None:
        abort(404)
    response = send_file(path, mimetype=kind, conditional=True, max_age=0)
    response.headers['Cache-Control'] = 'private, no-cache'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    if kind.startswith('text/html'):
        response.headers['Content-Security-Policy'] = export_lines.PAGE_POLICY
    return response


@app.route('/api/export/open-folder', methods=['POST'])
def api_export_open_folder():
    server._require_page()
    if server.ON_PHONE:
        return jsonify({'error': 'phone'}), 400
    body = request.get_json(silent=True) or {}
    body = body if isinstance(body, dict) else {}
    from aobana.server.library import open_folder
    if body.get('kind') in export_lines.KINDS and not body.get('file'):
        folder = os.path.join(paths.exports_dir(), export_lines.KINDS[body['kind']])
        # An Exports folder inside a media folder, or holding one, gets no new folder, as it gets no export
        blocked = None if os.path.isdir(folder) else export_lines.overlapping_media_folder()
        if blocked:
            return jsonify({'error': 'inside_media', 'folder': blocked}), 409
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError as e:
            return jsonify({'error': str(e)}), 500
        error = open_folder._os_open(folder)
        return (jsonify({'error': error}), 500) if error else jsonify({'ok': True})
    path = export_lines._exports_file(body.get('file'))
    if path is None:
        return jsonify({'error': 'missing'}), 404
    error = open_folder._os_open(os.path.dirname(path))
    return (jsonify({'error': error}), 500) if error else jsonify({'ok': True})
