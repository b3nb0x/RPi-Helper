"""Beispiel – nicht aktiviert. Status-LED (PLAN.md section 7: only prepared, no unit).

Green LED on BCM GPIO 27 (via resistor to GND): steady = all good, blinking = problem
or setup needed. Run by hand: /opt/auszugsdruck/venv/bin/python scripts/led-status.py
SPDX-License-Identifier: Apache-2.0
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from common import status  # noqa: E402

LED_GPIO = 27


def main():
    import gpiod
    from gpiod.line import Direction, Value

    settings = gpiod.LineSettings(direction=Direction.OUTPUT)
    with gpiod.request_lines("/dev/gpiochip0", consumer="auszugsdruck-led",
                             config={LED_GPIO: settings}) as req:
        on = True
        while True:
            ok = status.overall() == "ok"
            on = True if ok else not on
            req.set_value(LED_GPIO, Value.ACTIVE if on else Value.INACTIVE)
            time.sleep(0.5)


if __name__ == "__main__":
    main()
