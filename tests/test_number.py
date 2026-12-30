import json
from pathlib import Path

import pytest

from custom_components.hon.number import NUMBERS

TRANSLATIONS = Path(__file__).parent.parent / "custom_components/hon/translations"


@pytest.mark.parametrize("appliance_type", ["WM", "WD"])
def test_washer_delay_is_named_after_the_end(appliance_type: str) -> None:
    """Washers count startProgram.delayTime down to the end of the program."""
    (delay,) = [
        description
        for description in NUMBERS[appliance_type]
        if description.key == "startProgram.delayTime"
    ]
    assert delay.translation_key == "delay_end"
    english = json.loads((TRANSLATIONS / "en.json").read_text(encoding="utf-8"))
    name = english["entity"]["number"]["delay_end"]["name"]
    assert name == "Program will finish in"
