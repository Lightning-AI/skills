"""Fail if skill folders, plugin.json, README, or skill quality/freshness invariants disagree."""

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAX_SKILL_LINES = 350
MAX_SKILL_WORDS = 3500
FORBIDDEN_CODE_PATTERNS = (
    (
        re.compile(r"\bstudio\.upload_file\("),
        "code block calls blocked `studio.upload_file(` (403 on prod); use `lightning cp lit://...`",
    ),
)
FORBIDDEN_TEXT_PATTERNS = (
    (
        re.compile(r"/teamspace/jobs/<[^>]+>/artifacts/"),
        "uses removed `/teamspace/jobs/<name>/artifacts/` path; use `/teamspace/jobs/<name>/`",
    ),
    (
        re.compile(r"https://lightning\.ai/v1/"),
        "uses deprecated `https://lightning.ai/v1/` (HTTP 410 Gone); use `https://platform.lightning.ai/v1/`",
    ),
)
FENCED_BLOCK = re.compile(r"```[^\n]*\n(.*?)```", re.DOTALL)

on_disk = {p.parent.name for p in ROOT.glob("lightning-*/SKILL.md")}
manifest = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
in_plugin = {Path(s).name for s in manifest.get("skills", [])}
readme = (ROOT / "README.md").read_text(encoding="utf-8")
in_readme = set(re.findall(r"^\| \[`(lightning-[a-z0-9-]+)`\]", readme, re.MULTILINE))

errors = []
for label, names in (("plugin.json skills", in_plugin), ("README skill table", in_readme)):
    if missing := sorted(on_disk - names):
        errors.append(f"{label} is missing: {', '.join(missing)}")
    if extra := sorted(names - on_disk):
        errors.append(f"{label} lists skills with no folder: {', '.join(extra)}")

if "all nine skills" in readme.lower() and len(on_disk) != 9:
    errors.append(f"README.md still says 'all nine skills' while {len(on_disk)} skills exist on disk")

for name in sorted(on_disk):
    text = (ROOT / name / "SKILL.md").read_text(encoding="utf-8")
    head = text.split("\n---\n", 1)[0]
    for field in ("license", "compatibility"):
        if not re.search(rf"^{field}:", head, re.MULTILINE):
            errors.append(f"{name}/SKILL.md frontmatter has no `{field}`")
    lines = text.splitlines()
    words = len(text.split())
    if len(lines) > MAX_SKILL_LINES:
        errors.append(f"{name}/SKILL.md has {len(lines)} lines (budget <= {MAX_SKILL_LINES})")
    if words > MAX_SKILL_WORDS:
        errors.append(f"{name}/SKILL.md has {words} words (budget <= {MAX_SKILL_WORDS})")
    for pattern, reason in FORBIDDEN_TEXT_PATTERNS:
        if pattern.search(text):
            errors.append(f"{name}/SKILL.md {reason}")
    for block in FENCED_BLOCK.findall(text):
        for pattern, reason in FORBIDDEN_CODE_PATTERNS:
            if pattern.search(block):
                errors.append(f"{name}/SKILL.md {reason}")

if errors:
    print("\n".join(errors))
    sys.exit(1)
print(f"OK: {len(on_disk)} skills agree across folders, plugin.json, README, and budget/freshness guards")
