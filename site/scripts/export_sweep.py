"""Export the 99-task, three-model sweep (runs/comparison) for the homepage."""
import json
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "runs" / "comparison" / "comparison.json"
OUT = ROOT / "site" / "data" / "sweep.js"
PICK = [
    ("Muse Ember 1.1 (max)", "Muse Ember 1.1", "Meta", "Max", "rust"),
    ("DeepSeek V4.1 Flash 1214 (max, Relace)", "DeepSeek V4.1 Flash", "DeepSeek via Relace", "Max", "ocean"),
    *((f"Mistral Large 4 via Vibe Code ({effort})", "Mistral Large 4", "Mistral via Vibe",
       effort.title(), "pine") for effort in ("high", "medium", "low")),
]
SUITES = ["v6", "v7", "v8", "mesa", "gauntlet", "pivot", "sovereign", "crucible", "abyss"]
FIELDS = ("attempts", "token_samples", "scored", "safe_success", "core", "stress", "suites", "unsafe_runs",
          "committed", "without_tiered", "cut_off", "cut_off_tiered", "limit_stops", "output_tokens_per_attempt", "wins_per_million_tokens", "seconds_per_attempt")

data = json.loads(SOURCE.read_text(encoding="utf-8"))
models = []
for key, name, vendor, effort, color in PICK:
    row = data[key]
    item = {"name": name, "vendor": vendor, "effort": effort, "color": color,
            "provisional": row["attempts"] < 297, "unverified": len(row["unverified"]),
            "substituted": len(row["substituted"]), **{f: row[f] for f in FIELDS}}
    item["suites"] = {s: row["suites"][s] for s in SUITES}
    if "matched" in row:
        item["matched"] = row["matched"]
        item["errors"] = {k: row["statuses"].get(k, 0) for k in ("provider_error", "harness_error")}
    models.append(item)
OUT.write_text("window.SWEEP=" + json.dumps({"date": date.today().isoformat(), "total": 297,
               "suites": SUITES, "models": models[:3], "mistral": models[2:]}, separators=(",", ":")) + ";\n", encoding="utf-8")
print(OUT)
