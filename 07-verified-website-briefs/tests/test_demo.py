import json
import sys
from pathlib import Path

import demo

FOLDER = Path(demo.__file__).parent


def test_demo_reproduces_the_committed_output_and_readme(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["demo.py", str(tmp_path)])
    demo.main()
    capsys.readouterr()
    for name in ("run_log.txt", "briefs.json"):
        fresh = (tmp_path / name).read_text(encoding="utf-8")
        assert fresh == (FOLDER / "sample_output" / name).read_text(encoding="utf-8")
    log = (tmp_path / "run_log.txt").read_text(encoding="utf-8")
    assert log in (FOLDER / "README.md").read_text(encoding="utf-8")


def test_every_kept_sentence_is_really_on_its_page():
    briefs = json.loads((FOLDER / "sample_output" / "briefs.json").read_text(encoding="utf-8"))
    facts = [(b["company"], f) for b in briefs for f in b["facts"]]
    assert len(facts) == 10
    for company, fact in facts:
        name = "about.html" if fact["url"].endswith("/about") else "index.html"
        assert fact["sentence"] in (FOLDER / "sites" / company / name).read_text(encoding="utf-8")
