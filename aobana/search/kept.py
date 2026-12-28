import json
import os
import threading

from aobana import paths

_WRITING = threading.Lock()


def _file(name, at):
    return paths.companion(name, at[0][0]) if at and at[0] and at[0][0] else None


def _read(path, form):
    try:
        data = json.loads(paths.read_text(path, encoding="utf-8") or "null")
    except (OSError, ValueError):
        data = None
    return data if isinstance(data, dict) and data.get("form") == form else {"form": form}


def entry(name, form, at, m_type):
    try:
        path = _file(name, at)
        got = _read(path, form).get(m_type) if path else None
    except (OSError, ValueError):
        return None
    return got if isinstance(got, dict) and got.get("key") == repr(at) else None


def keep(name, form, at, m_type, values):
    tmp = None
    try:
        path = _file(name, at)
        if path is None:
            return
        with _WRITING:
            data = _read(path, form)
            data[m_type] = {**values, "key": repr(at)}
            paths.make_dirs(os.path.dirname(path))
            tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(data, fh, ensure_ascii=False)
            paths.replace_file(tmp, path)
    except (OSError, ValueError, TypeError):
        if tmp:
            try:
                os.remove(tmp)
            except OSError:
                pass
