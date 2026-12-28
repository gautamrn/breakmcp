import runpy
import shutil
from pathlib import Path

FOLDER = Path(__file__).parents[1] / "research" / "validation"


def test_every_grade_matches_what_a_person_expects():
    assert runpy.run_path(str(FOLDER / "check.py"))["find_mismatches"]() == []


def test_a_different_grade_is_reported(tmp_path):
    shutil.copytree(FOLDER, tmp_path, dirs_exist_ok=True)
    path = tmp_path / "expected.yaml"
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace("tool: false", "tool: true", 1), encoding="utf-8")

    found = runpy.run_path(str(FOLDER / "check.py"))["find_mismatches"](tmp_path)

    assert found == ["restore.json: tool should be True, but is False"]


def test_the_runs_hold_no_local_paths():
    for path in (FOLDER / "traces").glob("*.json"):
        text = path.read_text(encoding="utf-8").lower()
        assert "users" not in text and "appdata" not in text, path.name
