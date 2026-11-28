"""Effort words and stated RPE -> number, decided by rules (no model needed)."""
import pytest

from backend.app.llm.effort import resolve_rpe, rpe_from_text


@pytest.mark.parametrize("text,rpe", [
    ("Rows, four sets of eight at sixty five, pretty tough.", 8.5),
    ("the last one was a struggle", 8.5),
    ("RDL, three sets of eight at ninety, RPE seven and a half.", 7.5),
    ("RDL, 3 sets of 8 and 90, RP, 7 and a half.", 7.5),  # Whisper dropped the E
    ("Front squats, 3 sets of 5, 70 kilos, RPE 8.", 8),
    ("last set was a grind", 9.5),
    ("pretty easy", 6.5),
    ("Okay so, um, bench press, three sets of eight at sixty two point five.", None),  # filler, not effort
    ("Squats, five sets of five at two hundred and twenty five pounds.", None),
])
def test_rpe_from_text(text, rpe):
    assert rpe_from_text(text) == rpe


def test_rules_beat_the_model_and_the_model_fills_gaps():
    assert resolve_rpe("pretty tough", 9.5) == 8.5
    assert resolve_rpe("felt like nothing", 7.0) == 7.0
    assert resolve_rpe("bench 3x8 at 60", None) is None
