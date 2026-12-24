"""Helpers the desktop shell runs with the bundled Python (lifetime edition).

  python local_tools.py snapshot <database file> <output file>

`snapshot` makes a consistent copy of the live SQLite database (SQLite's own online backup), so a backup can be taken
while the app is running and in use.
"""
from __future__ import annotations

import sqlite3
import sys


def snapshot(src: str, dest: str) -> None:
    source = sqlite3.connect(f"file:{src}?mode=ro", uri=True)
    try:
        target = sqlite3.connect(dest)
        try:
            source.backup(target)
            ok = target.execute("PRAGMA integrity_check").fetchone()[0]
            if ok != "ok":
                raise SystemExit(f"integrity check failed: {ok}")
        finally:
            target.close()
    finally:
        source.close()


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "snapshot":
        snapshot(sys.argv[2], sys.argv[3])
    else:
        raise SystemExit("usage: local_tools.py snapshot <database> <output>")
