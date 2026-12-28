import threading
import time

# A page asks several things one after another: the work goes on after so long without a request
QUIET_S = 0.3
# and after so long whatever is being answered: a search of minutes holds nothing up for good
PATIENCE_S = 30.0

_CHANGED = threading.Condition()
_ANSWERING = 0
_QUIET_SINCE = 0.0


def begin():
    global _ANSWERING
    with _CHANGED:
        _ANSWERING += 1


def end():
    global _ANSWERING, _QUIET_SINCE
    with _CHANGED:
        _ANSWERING -= 1
        if not _ANSWERING:
            _QUIET_SINCE = time.monotonic()
            _CHANGED.notify_all()


def patient(seconds=None):
    left = [PATIENCE_S if seconds is None else seconds]

    def give_way():
        start = time.monotonic()
        with _CHANGED:
            while True:
                now = time.monotonic()
                ready = start + left[0]
                if not _ANSWERING:
                    ready = min(ready, _QUIET_SINCE + QUIET_S)
                if now >= ready:
                    break
                _CHANGED.wait(ready - now)
        left[0] = max(left[0] - (time.monotonic() - start), 0.0)
    return give_way
