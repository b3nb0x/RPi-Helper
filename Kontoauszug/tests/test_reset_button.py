import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "reset_button", Path(__file__).resolve().parent.parent / "scripts" / "reset-button.py")
reset_button = importlib.util.module_from_spec(spec)
spec.loader.exec_module(reset_button)


class Info:
    def __init__(self, label):
        self.label = label


class Chip:
    def __init__(self, label, names):
        self.label, self.names = label, names

    def line_offset_from_id(self, name):
        if name not in self.names:
            raise ValueError(name)
        return self.names[name]

    def get_info(self):
        return Info(self.label)


def test_named_line_wins():
    assert reset_button.line_offset(Chip("pinctrl-rp1", {"GPIO17": 17}), 17) == 17


@pytest.mark.parametrize("label", ["pinctrl-bcm2835", "pinctrl-bcm2711"])
def test_pi3_pi4_chip_without_line_name_uses_bcm_number(label):
    assert reset_button.line_offset(Chip(label, {"GPIO_GCLK": 4}), 4) == 4


def test_other_chips_do_not_guess():
    with pytest.raises(ValueError):
        reset_button.line_offset(Chip("pinctrl-bcm2712", {}), 17)
