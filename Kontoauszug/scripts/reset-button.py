"""Exit 0 if the reset button is held for 5 s within 10 s of being called (firstboot).

Button on reset_button.gpio (BCM, default 17) against GND: pull-up, active low.
No python3-libgpiod or no such line → exit 1 (not held).
SPDX-License-Identifier: Apache-2.0
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from common import config  # noqa: E402


def wait_held(pressed, hold=5.0, window=10.0, clock=time.monotonic, sleep=time.sleep):
    start = clock()
    since = None
    while clock() - start < window:
        now = clock()
        if not pressed():
            since = None
        elif since is None:
            since = now
        elif now - since >= hold:
            return True
        sleep(0.1)
    return False


def line_offset(chip, gpio):
    """Offset of the header pin BCM `gpio`. Pi 4/5 name the lines "GPIOn"; a pin with an
    alternate function (e.g. GPIO4 = "GPIO_GCLK") or a Pi 3 kernel without names has none:
    then the SoC's own chip (bcm2835/bcm2711) has offset == BCM number."""
    try:
        return chip.line_offset_from_id(f"GPIO{gpio}")
    except (OSError, ValueError):
        if chip.get_info().label in ("pinctrl-bcm2835", "pinctrl-bcm2711"):
            return gpio
        raise


def main():
    try:
        gpio = config.load()["reset_button"]["gpio"]
    except Exception:  # a broken config must not disable the emergency reset
        gpio = config.DEFAULTS["reset_button"]["gpio"]
    try:
        import gpiod
        from gpiod.line import Bias, Direction, Value
    except ImportError:
        return 1
    settings = gpiod.LineSettings(direction=Direction.INPUT, bias=Bias.PULL_UP, active_low=True)
    # Pi 5 header is gpiochip0 or gpiochip4 depending on kernel: look at every chip
    for chip_path in sorted(Path("/dev").glob("gpiochip*")):
        try:
            with gpiod.Chip(str(chip_path)) as chip:
                offset = line_offset(chip, gpio)
        except (OSError, ValueError):
            continue
        with gpiod.request_lines(str(chip_path), consumer="auszugsdruck-reset",
                                 config={offset: settings}) as req:
            return 0 if wait_held(lambda o=offset: req.get_value(o) == Value.ACTIVE) else 1
    return 1


if __name__ == "__main__":
    sys.exit(main())
