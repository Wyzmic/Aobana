import heapq
import random
import statistics
import subprocess
import sys
import sysconfig
import threading
import time

from aobana import paths
from aobana.indexing import audiobook_voice as voice, run_control as control

# Used only until this machine has said its own (no run yet, and no book could be listened to): the Mac,
# 150 books of 1,102 h, loudness 24.4 s on 9 threads; the PC, the silence of four to six books at once. A phone
# takes PHONE_SILENCE_S, one book at a time (audiobook_indexer.pass_threads)
SECONDS_PER_HOUR = {'levels': 0.2, 'silences': 3.5}
PHONE_SILENCE_S = 4.6
# The subtitles' bytes of an hour of audio, where only one of the two is known: 110.7 MB for 1,102 h on
# the Mac, 332.5 MB for 3,422 h on the PC
BYTES_PER_HOUR = 100_000

# Listening: each round so long, from when its books are being read, until enough books were heard;
# never longer than the cap in all, starting ffmpeg included
LISTEN_S, LISTEN_BOOKS, LISTEN_CAP_S = 1.0, 5, 10.0
# Not counted: ffmpeg's first moments with a book, slower than the rest
WARM_UP_S = 0.4
# Less sound than this says nothing: a short file's time is mostly ffmpeg's start
LISTEN_LEAST_S = 20.0


def _signature(name):
    machine = {'machine': sysconfig.get_platform()}
    return {**machine, 'way': voice.SILENCE_WAY} if name == 'silences' else machine


def _holds(name, entry):
    now = _signature(name)
    return all(entry.get(k, 1 if k == 'way' else v) == v for k, v in now.items())


def _entries(db, name):
    out = {}
    run = control.phase_record(db, name) or {}
    kept = control.as_dict(run.get('by_threads')) or {str(run.get('threads')): run}
    heard = (control.phase_record(db, 'listened') or {}).get(name)
    for found in (heard, kept):
        for threads, entry in control.as_dict(found).items():
            try:
                at_once = int(threads)
                spent, sound, busiest, size = (float(entry.get(k) or 0) for k in ('seconds', 'hours', 'busiest', 'bytes'))
            except (TypeError, ValueError, AttributeError):
                continue
            if at_once < 1 or spent <= 0 or not _holds(name, entry):
                continue
            # A record from before the hours: its bytes alone
            each = busiest and sound and sound / busiest or at_once
            if sound > 0 or size > 0:
                out[at_once] = (spent * each / sound if sound > 0 else None, spent * each / size if size > 0 else None)
    return out


def _thread_seconds(entry, hours, size):
    an_hour, a_byte = entry
    if hours is None:
        return size * (a_byte or an_hour / BYTES_PER_HOUR)
    return hours * (an_hour or a_byte * BYTES_PER_HOUR)


def work(name, lengths, threads):
    known_ones = [s for s in lengths if s]
    fill = sum(known_ones) / len(known_ones) if known_ones else 0
    lanes = [0.0] * max(1, threads)
    for length in sorted((s or fill for s in lengths), reverse=True):
        heapq.heapreplace(lanes, lanes[0] + length)
    return {'threads': threads, 'hours': round(sum(lanes) / 3600, 4), 'busiest': round(max(lanes) / 3600, 4),
            **_signature(name)}


def known(db, name, threads):
    return any(at_once >= threads for at_once in _entries(db, name))


def seconds(db, name, threads, hours=None, size=0, longest=0.0):
    threads = max(1, threads)
    entries = _entries(db, name)
    more = [n for n in entries if n >= threads]
    if more:
        entry = entries[min(more)]
        return max(_thread_seconds(entry, hours, size) / threads, _thread_seconds(entry, longest, 0))
    if entries:
        return _thread_seconds(entries[max(entries)], hours, size) / max(entries)
    usual = PHONE_SILENCE_S if name == 'silences' and paths.on_phone() else SECONDS_PER_HOUR[name]
    # The loudness of a machine whose silence alone was measured: as much slower
    slower = 1.0
    others = _entries(db, 'silences') if name == 'levels' else {}
    if others:
        slower = _thread_seconds(others[min(others)], 1.0, 0) / SECONDS_PER_HOUR['silences']
    return usual * slower * max((size / BYTES_PER_HOUR if hours is None else hours) / threads, longest)


def keep(db, name, threads, spent, hours, size=0):
    if not (spent > 0 and hours > 0):
        return

    def change(history):
        heard = control.as_dict(history.get('listened'))
        history['listened'] = {**heard, name: {**control.as_dict(heard.get(name)), str(max(1, threads)): {
            'seconds': round(spent, 3), 'hours': round(hours, 4), 'bytes': size, **_signature(name)}}}
    control.change_history(db, change)


def measure(db, audio, ffmpeg, threads, stop=None):
    threads = max(1, threads)
    if not ffmpeg or not audio or known(db, 'silences', threads):
        return
    pace = listen(audio, ffmpeg, threads, stop)
    if pace:
        keep(db, 'silences', threads, pace / threads, 1.0)


def listen(audio, ffmpeg, threads, stop=None):
    books = random.Random(0).sample(list(audio), len(audio))
    until = time.monotonic() + LISTEN_CAP_S
    found = []
    while books and len(found) < LISTEN_BOOKS and time.monotonic() < until and not (stop and stop()):
        found += _round(books[:threads], ffmpeg, until, stop)
        books = books[threads:]
    return statistics.median(found) if found else None


def _round(audio, ffmpeg, until, stop):
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0) if sys.platform == 'win32' else 0
    marks = [[] for _ in audio]
    running, readers = [], []

    def read(proc, seen):
        for line in proc.stdout:
            key, _, value = line.partition(b'=')
            # out_time_ms is in microseconds too, in every ffmpeg (its own old mistake); out_time_us came later
            if key == b'out_time_ms' and value.strip().isdigit() and int(value):
                seen.append((time.monotonic(), int(value) / 1e6))

    def heard(seen):
        first = next((mark for mark in seen if mark[0] - seen[0][0] >= WARM_UP_S), None)
        return (seen[-1][0] - first[0], seen[-1][1] - first[1]) if first else (0.0, 0.0)

    def enough(seen):
        spent, sound = heard(seen)
        return spent >= LISTEN_S and sound >= LISTEN_LEAST_S
    try:
        for path, seen in zip(audio, marks):
            command = voice.silence_command(path, ffmpeg)
            try:
                proc = subprocess.Popen(command[:-1] + ['-progress', 'pipe:1'] + command[-1:], stdin=subprocess.DEVNULL,
                                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=flags)
            except (OSError, subprocess.SubprocessError):
                continue
            running.append((proc, seen))
            readers.append(threading.Thread(target=read, args=(proc, seen), daemon=True))
            readers[-1].start()
        while time.monotonic() < until and not (stop and stop()):
            if all(enough(seen) or proc.poll() is not None for proc, seen in running):
                break
            time.sleep(0.1)
    finally:
        for proc, _ in running:
            proc.kill()
        for proc, _ in running:
            proc.wait()
        for reader in readers:
            reader.join(2)
        for proc, _ in running:
            proc.stdout.close()
    return [spent / sound * 3600 for spent, sound in map(heard, marks) if spent > 0 and sound >= LISTEN_LEAST_S]
