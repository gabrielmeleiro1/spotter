from backend.app.planner.rules import next_session
from backend.app.schemas import SetEntry


def e(**kw):
    return SetEntry(**{"exercise": "squat", "sets": 4, "reps": 5, "weight": 80, **kw})


def test_grind_holds_weight():
    p = next_session("Barbell_Squat", [e(rpe=9.5)])
    assert (p.rule, p.next_weight, p.next_reps) == ("hold_after_grind", 80, 5)


def test_two_grinds_deload():
    p = next_session("Barbell_Squat", [e(rpe=10), e(rpe=9.5)])
    assert p.rule == "deload" and p.next_weight == 72.5


def test_top_of_range_adds_weight():
    p = next_session("Barbell_Squat", [e(reps=8, rpe=8)])
    assert (p.rule, p.next_weight, p.next_reps) == ("add_weight", 82.5, 5)


def test_pounds_jump_is_five():
    p = next_session("Barbell_Squat", [e(reps=8, weight=135, unit="lb")])
    assert p.next_weight == 140


def test_inside_range_adds_rep():
    p = next_session("Barbell_Squat", [e(reps=6)])
    assert (p.rule, p.next_reps, p.next_weight) == ("add_rep", 7, 80)


def test_bodyweight_adds_rep():
    p = next_session("Pullups", [e(exercise="pull ups", reps=10, weight=None)])
    assert (p.rule, p.next_reps, p.next_weight) == ("bodyweight_add_rep", 11, None)


def test_high_rep_rpe_9_holds_weight_and_reps():
    p = next_session("Barbell_Squat", [e(reps=12, rpe=9)])
    assert (p.rule, p.next_weight, p.next_reps) == ("hold_after_grind", 80, 12)


def test_top_of_range_rpe_9_holds_weight_and_reps():
    p = next_session("Barbell_Squat", [e(reps=8, rpe=9)])
    assert (p.rule, p.next_weight, p.next_reps) == ("hold_after_grind", 80, 8)
