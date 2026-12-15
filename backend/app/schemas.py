"""Shared data shapes. SetEntry is also the JSON schema the LLM must fill."""
from typing import Literal

from pydantic import BaseModel, Field, field_validator


# One parsed log entry. The Field descriptions are part of the JSON schema the LLM sees. Kept as a comment,
# not a docstring: pydantic would put a docstring into that schema too and change the extraction prompt.
class SetEntry(BaseModel):
    exercise: str = Field(description="Exercise as spoken, e.g. 'squat'")
    sets: int = Field(default=1, ge=1, le=20, description="Number of sets; 1 if not said")
    reps: int = Field(ge=1, le=100)
    weight: float | None = Field(default=None, description="Load; null for bodyweight")
    unit: Literal["kg", "lb"] = Field(default="kg", description="'kg', or 'lb' if pounds were said")
    rpe: float | None = Field(default=None, ge=1, le=10, description="Effort 1-10 if stated or implied")
    notes: str | None = Field(default=None, description="e.g. 'last set was a grind'")

    @field_validator("unit", mode="before")
    @classmethod
    def _unit(cls, v):
        """'lbs', 'pounds', 'KG' -> 'lb' / 'kg', so the planner always gets a unit it knows."""
        v = str(v or "kg").strip().lower()
        return "lb" if v.startswith(("lb", "pound")) else "kg" if v.startswith(("kg", "kilo")) else v


class LogResult(BaseModel):
    """What /api/log/audio returns: the parsed card for the user to check before it is saved."""
    transcript: str
    entry: SetEntry
    exercise_id: str | None = None
    exercise_name: str | None = None
    confidence: float | None = None  # exercise match score 0-1 (1.0 = exact name or alias)
    parser: str = "llm"  # llm | rules
    timings: dict[str, float] = {}  # seconds per step: "stt" (Whisper), "extract" (parse + matching)


class UserIn(BaseModel):
    name: str
    unit: str = "kg"


class ExerciseIn(BaseModel):
    """Payload to create or update a custom lift."""
    name: str
    aliases: list[str] = []
    equipment: str = "barbell"
    primary_muscles: list[str] = []
    bodyweight: bool = False


class SessionIn(BaseModel):
    user_id: int
    mode: str = "voice"


class SetIn(BaseModel):
    """What the app sends after the user confirms (or edits) the card. Mirrors db.models.LoggedSet."""
    user_id: int
    session_id: int | None = None
    mode: str = "voice"
    exercise_id: str | None = None
    exercise_spoken: str
    sets: int = Field(ge=1, le=20)
    reps: int = Field(ge=1, le=100)
    weight: float | None = None
    unit: str = "kg"
    rpe: float | None = Field(default=None, ge=1, le=10)
    notes: str | None = None
    transcript: str | None = None
    parser: str | None = None
    edited_by_user: bool = False
    log_seconds: float | None = None
    set_reps: list[int] | None = None  # reps of each set when they differ; `reps` is then the target

    @field_validator("set_reps")
    @classmethod
    def _set_reps(cls, v, info):
        """One entry per set, each 0-100 (0 = a set that failed). All equal to `reps` means nothing extra."""
        if v is None:
            return None
        sets, reps = info.data.get("sets"), info.data.get("reps")
        if sets is not None and len(v) != sets:
            raise ValueError(f"set_reps needs one number per set ({sets}), got {len(v)}")
        if any(r < 0 or r > 100 for r in v):
            raise ValueError("set_reps must be between 0 and 100")
        return None if all(r == reps for r in v) else v


class PlanSuggestion(BaseModel):
    """Next session for one lift, as decided by planner.rules."""
    exercise_id: str
    exercise_name: str | None = None
    next_sets: int
    next_reps: int
    next_weight: float | None
    unit: str = "kg"
    rule: str  # which rule fired, e.g. "hold_after_grind"
    explanation: str = ""  # filled by the LLM explainer (or a template if the LLM is off)
    explained_by: str = "template"  # llm | template
    last: dict | None = None  # the session the plan is based on
    # The lifter's answer to the plan options for this session (see planner.options), if any:
    # {"offer_id", "decision": accepted | declined, "label", "source": qwen | rules, "focus"}.
    # When accepted, next_sets/next_reps/next_weight and explanation are the chosen option's.
    choice: dict | None = None


class PlanOption(BaseModel):
    """One way to do the next session of a lift, offered for the lifter to pick (planner.options)."""
    key: str  # "a", "b", "c" in the order shown
    label: str  # e.g. "Standard step", "Heavy triple"
    sets: int
    reps: int
    weight: float | None
    unit: str = "kg"
    focus: str | None = None  # optional technique cue, e.g. "pause at the bottom"
    why: str = ""
    source: Literal["rules", "qwen"] = "rules"  # who proposed it; the rules always check the numbers
    adjusted: bool = False  # the rules changed a number Qwen proposed (e.g. a jump that was too big)


class PlanOffer(BaseModel):
    """The options shown for one lift's next session, and what the lifter did with them."""
    id: int
    exercise_id: str
    exercise_name: str | None = None
    based_on_set_id: int | None
    generated_by: Literal["rules", "qwen"]  # qwen when at least one option came from the model
    options: list[PlanOption]
    decision: Literal["pending", "accepted", "declined"] = "pending"
    chosen_key: str | None = None


class PlanChoiceIn(BaseModel):
    """The lifter picks an option (chosen_key) or declines all of them (chosen_key None)."""
    chosen_key: str | None = None


class WorkoutEndIn(BaseModel):
    """The app ends a workout: the sessions it logged into (voice and/or manual)."""
    user_id: int
    session_ids: list[int]


class WorkoutLift(BaseModel):
    """Everything logged for one lift in the finished workout, in the order it was logged."""
    exercise_id: str | None
    exercise_name: str
    entries: list[dict]  # {sets, reps, weight, unit, rpe, set_reps} per logged entry
    total_sets: int
    total_reps: int
    volume: float  # sum of weight x reps done (bodyweight counts as 0)
    top_weight: float | None
    max_rpe: float | None


class WorkoutSummary(BaseModel):
    """What the lifter sees after ending a workout: what they did, and the full plan for next time."""
    id: int | None = None  # set once saved to the account
    saved_at: str | None = None
    started_at: str
    ended_at: str
    minutes: int
    unit: str
    lifts: list[WorkoutLift]
    totals: dict[str, float]  # lifts, entries, sets, reps, volume
    next_session: list[PlanSuggestion]  # one per matched lift, in the order they were done
    overview: str = ""  # one-paragraph summary of the whole plan, built from the rules (see planner.workout)
