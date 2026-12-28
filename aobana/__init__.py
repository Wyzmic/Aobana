import os

# Linux, run in Aobana's own window: the system monitor lists each of its programs as aobana, not python3
if os.environ.get("AOBANA_WINDOW_PID"):
    try:
        import ctypes
        ctypes.CDLL(None).prctl(15, b"aobana", 0, 0, 0)
    except Exception:
        pass
