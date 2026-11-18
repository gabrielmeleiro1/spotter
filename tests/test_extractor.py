"""Needs Ollama running with the model pulled. Skip with: pytest -m 'not llm'."""
import pytest

from backend.app.llm.client import available
from backend.app.llm.extractor import extract

pytestmark = [pytest.mark.llm, pytest.mark.skipif(not available(), reason="Ollama / model not running")]


def test_example_sentence():
    e = extract("squats, four sets of five at 80, and the last one was a grind")
    assert (e.sets, e.reps, e.weight) == (4, 5, 80)
    assert e.rpe is not None and e.rpe >= 9
