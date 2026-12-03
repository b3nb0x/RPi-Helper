import fcntl
import time
from contextlib import contextmanager

from common import paths


class Busy(Exception):
    pass


@contextmanager
def locked(timeout=0):
    """Serialize bank dialogs: a scheduled sync must not race the setup assistant."""
    paths.STATE_DIR.mkdir(parents=True, exist_ok=True)
    with open(paths.STATE_DIR / "sync.lock", "a") as f:
        deadline = time.monotonic() + timeout
        while True:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise Busy("another bank dialog is running") from None
                time.sleep(0.2)
        yield
