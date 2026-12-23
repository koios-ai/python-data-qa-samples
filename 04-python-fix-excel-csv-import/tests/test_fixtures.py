"""The committed fixture files are exactly what make_fixtures.py produces."""

from __future__ import annotations

from pathlib import Path

import pytest
from helpers import FIXTURES

import make_fixtures


def test_committed_fixtures_match_generator(tmp_path: Path) -> None:
    written = make_fixtures.write_all(tmp_path)
    assert sorted(p.name for p in FIXTURES.glob("*.csv")) == sorted(p.name for p in written)
    for path in written:
        assert (FIXTURES / path.name).read_bytes() == path.read_bytes(), path.name


@pytest.mark.parametrize("fixture", make_fixtures.FIXTURES, ids=lambda f: f.name)
def test_excel_style_crlf_line_endings(fixture: make_fixtures.Fixture) -> None:
    data = (FIXTURES / fixture.name).read_bytes()
    assert data.endswith(b"\r\n")
    assert data.count(b"\n") == data.count(b"\r\n")


def test_bom_fixture_starts_with_utf8_bom() -> None:
    assert (FIXTURES / "01_excel_csv_utf8_bom.csv").read_bytes().startswith(b"\xef\xbb\xbfdate,")


def test_cp1252_fixture_has_single_byte_umlaut() -> None:
    data = (FIXTURES / "02_excel_de_cp1252.csv").read_bytes()
    assert b"B\xfcrobedarf" in data  # 0xFC is 'ü' in Windows-1252, invalid as UTF-8
    assert "Bürobedarf".encode() not in data


def test_no_other_fixture_has_a_bom() -> None:
    for path in FIXTURES.glob("*.csv"):
        if path.name != "01_excel_csv_utf8_bom.csv":
            assert not path.read_bytes().startswith(b"\xef\xbb\xbf"), path.name
