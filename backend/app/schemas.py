"""Shared data shapes. SetEntry is also the JSON schema the LLM must fill."""
from pydantic import BaseModel, Field


class SetEntry(BaseModel):
    exercise: str = Field(description="Exercise as spoken, e.g. 'squat'")
    sets: int = Field(ge=1, le=20)
    reps: int = Field(ge=1, le=100)
    weight: float | None = Field(default=None, description="Load; None for bodyweight")
    unit: str = "kg"
    rpe: float | None = Field(default=None, ge=1, le=10, description="Effort 1-10 if stated or implied")
    notes: str | None = Field(default=None, description="e.g. 'last set was a grind'")


class LogResult(BaseModel):
    transcript: str
    entry: SetEntry
    exercise_id: str | None = None
    confidence: float | None = None


class PlanSuggestion(BaseModel):
    exercise_id: str
    next_sets: int
    next_reps: int
    next_weight: float | None
    rule: str  # which rule fired, e.g. "hold_after_grind"
    explanation: str = ""  # filled by the LLM explainer
