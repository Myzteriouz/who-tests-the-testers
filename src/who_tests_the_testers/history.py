"""Trend history: remember each scan's score, show the movement.

Opt-in via `wttt scan --history .wttt-history.json`. The file is a
simple JSON list you can commit, so the team can see whether the suite
is getting more trustworthy or quietly sliding backwards.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path


def _entry(result) -> dict:
    return {
        "date": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "score": round(result.score, 1),
        "band": result.band,
        "tests": result.total_tests,
        "weak": sum(f.weak for f in result.files),
        "sleeps": sum(f.hard_sleeps for f in result.files),
        # Latest fixes ride along so the dashboard can show them.
        # Older history files simply lack this key.
        "top_fixes": [fix["title"] for fix in result.top_fixes()],
    }


def record_history(path: str | Path, result) -> dict:
    """Append this scan to the history file; return a plain summary.

    Never raises on a corrupt/missing file: a broken history should not
    break the scan. Write failures are reported in the summary.
    """
    path = Path(path)
    entries: list[dict] = []
    warning = None
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, list) and all(
                    isinstance(e, dict) and "score" in e for e in data):
                entries = data
            else:
                warning = ("history file did not look like scan history, "
                           "so I started a fresh one")
        except (OSError, ValueError):
            warning = ("history file could not be read, "
                       "so I started a fresh one")
    previous = entries[-1] if entries else None
    current = _entry(result)
    entries.append(current)
    try:
        path.write_text(json.dumps(entries, indent=2) + "\n",
                        encoding="utf-8")
    except OSError as exc:
        warning = f"could not write history file {path}: {exc}"

    if previous is None:
        delta, message = None, ("First scan saved to history — next time "
                                "I will show whether you are moving up "
                                "or down.")
    else:
        delta = round(current["score"] - float(previous["score"]), 1)
        if delta > 0.5:
            message = (f"Up {delta:g} points since last scan "
                       f"({previous['score']:g} → {current['score']:g}). "
                       "Keep going.")
        elif delta < -0.5:
            message = (f"Down {abs(delta):g} points since last scan "
                       f"({previous['score']:g} → {current['score']:g}). "
                       "Something got weaker — check the fixes below.")
        else:
            message = (f"Same score as last scan ({current['score']:g}). "
                       "No slide, no climb.")
    summary = {"file": str(path), "runs": len(entries),
               "previous": previous, "current": current,
               "delta": delta, "message": message}
    if warning:
        summary["warning"] = warning
    return summary
