import atexit
import os
import shutil
import signal
import subprocess
import sys
import threading

from aobana import paths

TERMUX_PREFIX = "/data/data/com.termux/files/usr"
_LOCK = threading.Lock()
# runs: Index library and Match runs going on; hold: what keeps the machine awake for them
_STATE = {"runs": 0, "hold": None}
_PROBED = {}


def enabled(cfg=None):
    cfg = paths.load_config() if cfg is None else cfg
    return cfg.get("keep_awake") is True


def _on_phone():
    return os.environ.get("AOBANA_TERMUX") == "1" or bool(os.environ.get("TERMUX_VERSION"))


def _termux_tool(name):
    # The phone's server runs in proot's Ubuntu, where Termux's own commands are not on PATH
    found = shutil.which(name)
    if found:
        return found
    path = os.path.join(TERMUX_PREFIX, "bin", name)
    return path if os.access(path, os.X_OK) else None


def method():
    if _on_phone():
        return "termux" if _termux_tool("termux-wake-lock") and _termux_tool("termux-wake-unlock") else None
    if sys.platform == "win32":
        return "windows"
    if sys.platform == "darwin":
        return "caffeinate" if shutil.which("caffeinate") else None
    if sys.platform.startswith("linux"):
        return "systemd" if shutil.which("systemd-inhibit") and shutil.which("tail") and _systemd_answers() else None
    return None


def _systemd_answers():
    # systemd-inhibit needs logind on the system bus, which a container, WSL without systemd or a chroot
    # lacks: there it fails at once, and the switch would be offered and hold nothing. Asked once a run.
    if "systemd" not in _PROBED:
        try:
            _PROBED["systemd"] = subprocess.run(["systemd-inhibit", "--list", "--no-pager"],
                                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                                stderr=subprocess.DEVNULL, timeout=5).returncode == 0
        except (OSError, subprocess.SubprocessError):
            _PROBED["systemd"] = False
    return _PROBED["systemd"]


def facts():
    with _LOCK:
        held = _STATE["hold"] is not None
    return {"on": enabled(), "available": method() is not None, "held": held}


class _WindowsHold:
    ES_CONTINUOUS = 0x80000000
    ES_SYSTEM_REQUIRED = 0x00000001

    def __init__(self):
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._got = False
        threading.Thread(target=self._hold, name="keep-awake", daemon=True).start()
        # A hold the thread takes after this gives up is let go of at once: nobody keeps this object to release it
        self.ok = self._ready.wait(5) and self._got
        if not self.ok:
            self._stop.set()

    def _hold(self):
        try:
            import ctypes
            set_state = ctypes.windll.kernel32.SetThreadExecutionState
            set_state.argtypes = [ctypes.c_uint]
            set_state.restype = ctypes.c_uint
            self._got = bool(set_state(self.ES_CONTINUOUS | self.ES_SYSTEM_REQUIRED))
        except Exception:
            self._got = False
        self._ready.set()
        if not self._got:
            return
        self._stop.wait()
        set_state(self.ES_CONTINUOUS)

    def release(self):
        self._stop.set()


class _ProcessHold:

    def __init__(self, cmd):
        self.proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL, start_new_session=True)
        # A tool that ends at once was refused (no system bus, no right to block sleep): nothing is held
        try:
            self.proc.wait(0.3)
        except subprocess.TimeoutExpired:
            self.ok = True
        else:
            self.ok = False

    def release(self):
        try:
            os.killpg(self.proc.pid, signal.SIGTERM)
        except OSError:
            pass
        try:
            self.proc.wait(5)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(self.proc.pid, signal.SIGKILL)
            except OSError:
                pass


def _termux_env():
    env = dict(os.environ)
    env["PREFIX"] = env.get("PREFIX") or TERMUX_PREFIX
    env["PATH"] = os.path.join(env["PREFIX"], "bin") + os.pathsep + env.get("PATH", "")
    return env


def _run_termux(name):
    tool = _termux_tool(name)
    if not tool:
        return False
    try:
        return subprocess.run([tool], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, env=_termux_env(), timeout=20).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _left_mark():
    return os.path.join(paths.STORE_DIR, "keep-awake-held")


class _TermuxHold:

    def __init__(self):
        self.ok = _run_termux("termux-wake-lock")
        if self.ok:
            try:
                with open(_left_mark(), "w", encoding="utf-8") as f:
                    f.write(str(os.getpid()))
            except OSError:
                pass

    def release(self):
        _run_termux("termux-wake-unlock")
        try:
            os.remove(_left_mark())
        except OSError:
            pass


def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def clear_left():
    try:
        with open(_left_mark(), encoding="utf-8") as f:
            pid = int(f.read().split()[0])
    except (OSError, ValueError, IndexError):
        return False
    if pid != os.getpid() and _alive(pid):
        return False
    with _LOCK:
        if _STATE["hold"] is not None:
            return False
        if method() == "termux":
            _run_termux("termux-wake-unlock")
        try:
            os.remove(_left_mark())
        except OSError:
            pass
    return True


def _start():
    kind = method()
    pid = str(os.getpid())
    try:
        if kind == "termux":
            hold = _TermuxHold()
        elif kind == "windows":
            hold = _WindowsHold()
        elif kind == "caffeinate":
            hold = _ProcessHold(["caffeinate", "-i", "-w", pid])
        elif kind == "systemd":
            hold = _ProcessHold(["systemd-inhibit", "--what=sleep", "--who=Aobana", "--why=Index library",
                                 "--mode=block", "tail", f"--pid={pid}", "-f", "/dev/null"])
        else:
            return None
    except (OSError, subprocess.SubprocessError):
        return None
    return hold if hold.ok else None


def _stop(hold):
    try:
        hold.release()
    except Exception:
        pass


class held:

    def __enter__(self):
        with _LOCK:
            _STATE["runs"] += 1
            if _STATE["runs"] == 1 and _STATE["hold"] is None and enabled():
                _STATE["hold"] = _start()
        return self

    def __exit__(self, *exc):
        with _LOCK:
            _STATE["runs"] = max(0, _STATE["runs"] - 1)
            if _STATE["runs"] == 0 and _STATE["hold"] is not None:
                hold, _STATE["hold"] = _STATE["hold"], None
                _stop(hold)
        return False


def refresh():
    with _LOCK:
        if not _STATE["runs"]:
            return
        on = enabled()
        if on and _STATE["hold"] is None:
            _STATE["hold"] = _start()
        elif not on and _STATE["hold"] is not None:
            hold, _STATE["hold"] = _STATE["hold"], None
            _stop(hold)


def release_all():
    with _LOCK:
        hold, _STATE["hold"] = _STATE["hold"], None
    if hold is not None:
        _stop(hold)


atexit.register(release_all)
