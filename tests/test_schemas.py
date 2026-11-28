"""SetEntry as the LLM sees it: no model needed."""
from backend.app.llm.extractor import llm_schema
from backend.app.schemas import SetEntry


def test_units_are_normalised():
    assert SetEntry(exercise="bench", reps=8, unit="lbs").unit == "lb"
    assert SetEntry(exercise="bench", reps=8, unit="Kilos").unit == "kg"


def test_llm_schema_has_no_defaults():
    s = llm_schema()
    assert set(s["required"]) == set(s["properties"])
    assert not any("default" in p for p in s["properties"].values())
    assert s["properties"]["unit"]["enum"] == ["kg", "lb"]
