"""Hand-written regex parser: transcript -> SetEntry, no model.

Two jobs:
1. Fallback when the local LLM is not running, so the app still works.
2. Baseline for the extraction evaluation (how much does the LLM add over regexes?).
"""
import re

from ..exercises.matcher import find_in_text
from ..schemas import SetEntry

_UNITS = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
          "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13,
          "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
          "nineteen": 19, "a": None}
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
         "eighty": 80, "ninety": 90}

# Effort words -> RPE, matching the scale in the LLM prompt (EXTRACT_SYSTEM). Unlike effort.py this list keeps
# "okay"/"ok"; it is left as is so the rules baseline in the extraction evaluation stays unchanged.
_EFFORT = [
    (r"\b(grind|grinder|ground out|barely|failed|failure|to failure|all i had|max effort|nearly died)\b", 9.5),
    (r"\b(hard|tough|heavy|difficult|struggled)\b", 8.5),
    (r"\b(solid|moderate|okay|ok)\b", 7.5),
    (r"\b(easy|light|smooth|comfortable|flew)\b", 6.5),
]


def words_to_numbers(text: str) -> str:
    """'four sets of five at eighty two point five' -> '4 sets of 5 at 82.5'.

    A number group may be: units | tens [units] | [a/one/units] hundred [and] [tens] [units],
    optionally followed by 'point <digit>'.
    """
    toks = re.findall(r"[a-z]+|\d+(?:\.\d+)?|[^\sa-z\d]", text.lower().replace("-", " "))
    out: list[str] = []
    val: float | None = None
    last = ""  # kind of the previous token in the group: unit | ten | hundred | and | point

    def flush():
        nonlocal val, last
        if val is not None:
            out.append(str(int(val)) if float(val).is_integer() else str(val))
        val, last = None, ""

    for i, t in enumerate(toks):
        nxt = toks[i + 1] if i + 1 < len(toks) else ""
        if last == "point" and _UNITS.get(t) is not None:
            val = float(f"{int(val)}.{_UNITS[t]}")
            last = "unit"
            flush()
        elif t == "hundred":
            val = (val or 1) * 100
            last = "hundred"
        elif t in ("a", "one") and nxt == "hundred":
            flush()
            val, last = 1, "unit"
        elif t == "and" and last == "hundred":
            last = "and"
        elif t in _TENS:
            if last not in ("hundred", "and"):
                flush()
            val = (val or 0) + _TENS[t]
            last = "ten"
        elif _UNITS.get(t) is not None:
            if last not in ("ten", "hundred", "and") or (last == "ten" and _UNITS[t] >= 10):
                flush()
            val = (val or 0) + _UNITS[t]
            last = "unit"
        elif t == "point" and val is not None and _UNITS.get(nxt) is not None:
            last = "point"
        else:
            if last == "and":  # "hundred and" with nothing after: put the word back
                flush()
                out.append("and")
            flush()
            out.append(t)
    flush()
    s = " ".join(out)
    return re.sub(r"(\d) \. (\d)", r"\1.\2", s)


_W = r"(\d+(?:\.\d+)?)"  # a number, e.g. 5 or 82.5 (spoken numbers are turned into digits first)
_UNIT = r"(kg|kgs|kilo|kilos|kilogram|kilograms|lb|lbs|pound|pounds)"  # every unit spelling we accept


def parse(transcript: str, default_unit: str = "kg") -> SetEntry:
    """Pull sets, reps, weight, unit, RPE and exercise out of a transcript with regexes.

    Each match is cut out of the text so later patterns do not reuse the same number.
    Raises ValueError when no rep count is found.
    """
    raw = transcript.strip()
    t = " " + words_to_numbers(raw) + " "
    t = re.sub(r"(\d)\s*x\s*(\d)", r"\1 x \2", t)

    sets = reps = weight = rpe = None
    unit = default_unit

    m = re.search(rf"{_W}\s*(?:sets?\s*(?:of|x|by)|x|by|times)\s*{_W}", t)
    if m:
        sets, reps = int(float(m.group(1))), int(float(m.group(2)))
        t = t[:m.start()] + " " + t[m.end():]

    m = re.search(rf"(?:at|with|@|using)\s*{_W}\s*{_UNIT}?", t) or re.search(rf"{_W}\s*{_UNIT}", t)
    if m:
        weight = float(m.group(1))
        if m.group(2) and m.group(2).startswith(("lb", "pound")):
            unit = "lb"
        elif m.group(2):
            unit = "kg"
        t = t[:m.start()] + " " + t[m.end():]

    if reps is None:  # "bench 60 for 8", "8 reps"
        m = re.search(rf"for\s*{_W}\s*(?:reps?)?", t) or re.search(rf"{_W}\s*reps?", t)
        if m:
            reps = int(float(m.group(1)))
            t = t[:m.start()] + " " + t[m.end():]
    if sets is None:
        m = re.search(rf"{_W}\s*sets?", t)
        if m:
            sets = int(float(m.group(1)))
    if weight is None and reps is not None:  # "squat 100 for 5": a weight with no "at" or unit
        m = re.search(rf"\s{_W}\s", t)
        if m and float(m.group(1)) > 20:  # a leftover number this big is a load, not a set or rep count
            weight = float(m.group(1))

    if re.search(r"\bbody ?weight\b", t):
        weight = None

    m = re.search(rf"\brpe\s*{_W}", t)
    note = None
    if m:
        rpe = float(m.group(1))
    else:
        for pat, value in _EFFORT:
            em = re.search(pat, raw.lower())
            if em:
                rpe = value
                # keep the clause the effort word was in as a note, e.g. "last one was a grind"
                clauses = re.split(r"[,.;]| and | but ", raw.lower())
                clause = next((c for c in clauses if em.group(0) in c), "").split()
                end = next((i for i, w in enumerate(clause) if em.group(0).split()[0] in w), len(clause) - 1)
                note = " ".join(clause[max(0, end - 4):end + 1]) or None
                break

    if reps is None:
        raise ValueError(f"could not find reps in: {raw!r}")

    exercise = find_in_text(words_to_numbers(raw)) or re.split(r"[\d,]", raw.lower())[0].strip() or "unknown"
    return SetEntry(exercise=exercise, sets=max(1, sets or 1), reps=max(1, reps), weight=weight,
                    unit=unit, rpe=min(10, rpe) if rpe else None, notes=note)
