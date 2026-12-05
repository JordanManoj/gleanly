"""The agent skill must match the real command line."""

from __future__ import annotations

import re
import shlex
from pathlib import Path

from gleanly.cli import _build_parser

SKILL = Path(__file__).resolve().parents[1] / "skills" / "gleanly" / "SKILL.md"


def test_skill_front_matter() -> None:
    text = SKILL.read_text("utf-8")
    head = text.split("---")[1]
    assert re.search(r"^name: gleanly$", head, re.M)
    description = re.search(r"^description: (.+)$", head, re.M)
    assert description is not None
    assert 50 < len(description.group(1)) <= 1024


def test_every_command_in_the_skill_parses() -> None:
    parser = _build_parser()
    commands = []
    for block in re.findall(r"```bash\n(.*?)```", SKILL.read_text("utf-8"), re.S):
        for line in block.splitlines():
            line = line.split(" #")[0].strip()
            if line.startswith("gleanly ") and "||" not in line:
                commands.append(line)
    assert len(commands) >= 10
    for line in commands:
        args = shlex.split(line)[1:]
        parser.parse_args(args)  # exits (SystemExit) on an unknown flag


def test_packaged_skill_matches_and_installs(tmp_path: Path) -> None:
    from gleanly.cli import main

    packaged = Path(__file__).resolve().parents[1] / "src" / "gleanly" / "skill" / "SKILL.md"
    assert packaged.read_text("utf-8") == SKILL.read_text("utf-8")
    assert main(["skill", str(tmp_path)]) == 0
    assert (tmp_path / "gleanly" / "SKILL.md").read_text("utf-8") == SKILL.read_text("utf-8")
