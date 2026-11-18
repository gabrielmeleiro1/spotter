"""Regex fallback parser: no model needed, runs in CI."""
import pytest

from backend.app.exercises.matcher import match
from backend.app.llm.rules_parser import parse, words_to_numbers


@pytest.mark.parametrize("text,expected", [
    ("four sets of five at eighty", "4 sets of 5 at 80"),
    ("eighty two point five", "82.5"),
    ("a hundred and twenty", "120"),
    ("one hundred forty five", "145"),
    ("twenty five", "25"),
])
def test_words_to_numbers(text, expected):
    assert words_to_numbers(text) == expected


def test_proposal_example():
    e = parse("squats, four sets of five at 80, and the last one was a grind")
    assert (e.sets, e.reps, e.weight, e.unit, e.rpe) == (4, 5, 80, "kg", 9.5)
    assert match(e.exercise)[0] == "Barbell_Squat"
    assert "grind" in e.notes


@pytest.mark.parametrize("text,sets,reps,weight,unit", [
    ("bench 3x8 at 60 kilos", 3, 8, 60, "kg"),
    ("bench press 60 for 8", 1, 8, 60, "kg"),
    ("deadlift three by five 140", 3, 5, 140, "kg"),
    ("OHP 5 sets of 5 at 95 pounds", 5, 5, 95, "lb"),
    ("pull ups three sets of ten bodyweight", 3, 10, None, "kg"),
    ("RDL four sets of eight at sixty two point five", 4, 8, 62.5, "kg"),
])
def test_parse_variants(text, sets, reps, weight, unit):
    e = parse(text)
    assert (e.sets, e.reps, e.weight, e.unit) == (sets, reps, weight, unit)


def test_rpe_number_and_easy():
    assert parse("squat 3x5 at 100 rpe 8").rpe == 8
    assert parse("bench 3 sets of 8 at 60, felt easy").rpe == 6.5


def test_no_reps_raises():
    with pytest.raises(ValueError):
        parse("just did some squats")
