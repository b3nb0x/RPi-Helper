"""Print queued statements: python -m printer.run. Always exits 0 except missing config."""

import fcntl
import sys

from common import config, paths
from common.logsafe import setup_logging
from printer.queue import process_queue


def main():
    log = setup_logging("printer")
    try:
        cfg = config.load()
        queue = cfg["printer"]["queue"]
    except (OSError, ValueError, KeyError) as e:
        log.error("config unusable: %s", e)
        return 1
    paths.STATE_DIR.mkdir(parents=True, exist_ok=True)
    with open(paths.STATE_DIR / "printer.lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            log.info("another printer run is active")
            return 0
        printed, remaining = process_queue(queue)
    log.info("printed %d, remaining %d", printed, remaining)
    return 0


if __name__ == "__main__":
    sys.exit(main())
