"""User evaluation: how often do lifters pick the generated next-session plan, and how often do they decline it?

Every time the app shows plan options after a logged set (a rules option plus Qwen's alternatives, see
backend/app/planner/options.py) it stores the offer, and then the lifter's answer: an option picked, or
"none of these". This script counts those answers from the app's database.

Run from the repo root:
  python -m eval.plan_acceptance                         # the app's database (data/spotter.db)
  python -m eval.plan_acceptance --db path/to/copy.db    # e.g. a copy from the machine that ran the study
  python -m eval.plan_acceptance --exclude Test Demo     # leave out test lifters by name

Prints the totals and one row per lifter, and writes eval/outputs/plan_acceptance.json.
Counting is shared with GET /api/users/{id}/stats (backend/app/planner/acceptance.py):
- acceptance rate = accepted / (accepted + declined); offers never answered are reported apart, not counted.
- accepted_qwen / accepted_rules = who wrote the option that was picked.
- qwen_pick_rate = of answered offers that included a Qwen option, the share where a Qwen option was picked.
- follow rate = of accepted offers whose lift was logged again, the share where that next set matched the pick
  (same sets, reps and weight): the lifter really used the plan, not only tapped it.
"""
import argparse
import json
from pathlib import Path

from sqlmodel import Session, create_engine, select

from backend.app.config import DB_PATH, EVAL_OUTPUTS_DIR
from backend.app.db.models import LoggedSet, PlanOfferRow, User
from backend.app.planner.acceptance import summarise

COLUMNS = [("offers", "Offers"), ("accepted", "Accepted"), ("accepted_qwen", "Qwen pick"),
           ("accepted_rules", "Rules pick"), ("declined", "Declined"), ("no_answer", "No answer"),
           ("acceptance_rate", "Accept rate"), ("follow_rate", "Followed")]


def _cell(v) -> str:
    if v is None:
        return "-"
    return f"{v:.0%}" if isinstance(v, float) else str(v)


def run(db_path: Path, exclude: set[str]) -> dict:
    engine = create_engine(f"sqlite:///{db_path.as_posix()}")
    with Session(engine) as db:
        users = [u for u in db.exec(select(User)).all() if u.name.lower() not in exclude]
        ids = {u.id for u in users}
        offers = [o for o in db.exec(select(PlanOfferRow)).all() if o.user_id in ids]
        sets = [s for s in db.exec(select(LoggedSet)).all() if s.user_id in ids]
    per_user = {}
    for u in users:
        mine = [o for o in offers if o.user_id == u.id]
        if mine:
            per_user[u.name] = summarise(mine, [s for s in sets if s.user_id == u.id])
    overall = summarise(offers, sets)
    overall["lifters"] = len(per_user)
    return {"db": str(db_path), "overall": overall, "per_lifter": per_user}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--db", type=Path, default=DB_PATH)
    ap.add_argument("--exclude", nargs="*", default=[], help="lifter names to leave out (case ignored)")
    args = ap.parse_args()
    result = run(args.db, {n.lower() for n in args.exclude})

    rows = [("All", result["overall"])] + list(result["per_lifter"].items())
    width = max(len(name) for name, _ in rows) + 2
    print("Lifter".ljust(width) + "".join(h.rjust(12) for _, h in COLUMNS))
    for name, r in rows:
        print(name.ljust(width) + "".join(_cell(r[k]).rjust(12) for k, _ in COLUMNS))
    o = result["overall"]
    print(f"\n{o['lifters']} lifters. Qwen option picked in {_cell(o['qwen_pick_rate'])} of {o['qwen_offered']} answered "
          f"offers that included one. Follow-through checked on {o['follow_checked']} accepted offers.")

    EVAL_OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)
    out = EVAL_OUTPUTS_DIR / "plan_acceptance.json"
    out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"Wrote {out}")


if __name__ == "__main__":
    main()
