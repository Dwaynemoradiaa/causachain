"""Prepare the replay dashboard for Render's static site service."""
import json
import shutil
from pathlib import Path

root = Path(__file__).resolve().parents[1]
source = root / "dashboard"
target = root / "render-static"
target.mkdir(exist_ok=True)
for name in ("index.html",):
    shutil.copy2(source / name, target / name)
for directory in ("assets", "studio"):
    shutil.copytree(source / directory, target / directory, dirs_exist_ok=True)
(target / "replays").mkdir(exist_ok=True)
for fixture in (source / "replays").glob("*.json"):
    shutil.copy2(fixture, target / "replays" / fixture.name)
(target / "runtime.json").write_text(json.dumps({"live": False}), encoding="utf-8")
print("Render static dashboard prepared in", target)
