"""Lifetime edition: the first start copies the empty database built with the installer (creating it takes ~35 s)."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import local_edition as le  # noqa: E402


def _layout(tmp_path, monkeypatch):
    root = tmp_path / "backend"
    (root / "src").mkdir(parents=True)
    monkeypatch.setattr(le, "__file__", str(root / "src" / "local_edition.py"))
    data = tmp_path / "data"
    data.mkdir()
    return root, data


def test_first_start_copies_the_template(tmp_path, monkeypatch):
    root, data = _layout(tmp_path, monkeypatch)
    (root / "template.db").write_bytes(b"EMPTY-SCHEMA")
    le._start_from_template(data)
    assert (data / "ribdigi-local.db").read_bytes() == b"EMPTY-SCHEMA"


def test_an_existing_database_is_never_replaced(tmp_path, monkeypatch):
    root, data = _layout(tmp_path, monkeypatch)
    (root / "template.db").write_bytes(b"EMPTY-SCHEMA")
    (data / "ribdigi-local.db").write_bytes(b"THE CUSTOMERS BOOKS")
    le._start_from_template(data)
    assert (data / "ribdigi-local.db").read_bytes() == b"THE CUSTOMERS BOOKS"


def test_no_template_means_nothing_happens(tmp_path, monkeypatch):
    _root, data = _layout(tmp_path, monkeypatch)
    le._start_from_template(data)
    assert not (data / "ribdigi-local.db").exists()
