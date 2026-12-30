"""Build dist/maly-vlcek-hacker.zip: the skill folder alone, ready to unpack into ~/.claude/skills."""
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NAME = "maly-vlcek-hacker"
FILES = ["SKILL.md", "assets/game.html", "scripts/scanner.py", "scripts/vlcek_hacker.py"]

target = ROOT / "dist" / (NAME + ".zip")
target.parent.mkdir(exist_ok=True)
with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
    for name in FILES:
        z.write(ROOT / "skills" / NAME / name, NAME + "/" + name)
    z.write(ROOT / "LICENSE", NAME + "/LICENSE")
print(target)
