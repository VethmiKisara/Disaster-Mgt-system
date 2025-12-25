from __future__ import annotations

import sqlite3
from pathlib import Path


def inspect_db(db_path: Path) -> None:
    print(f"\n=== {db_path} ===")
    print("exists:", db_path.exists())
    if not db_path.exists():
        return

    con = sqlite3.connect(str(db_path))
    try:
        cur = con.cursor()
        tables = [
            r[0]
            for r in cur.execute(
                "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
            ).fetchall()
        ]
        print("tables:", tables)
        for t in tables:
            if t.startswith("sqlite_"):
                continue
            try:
                n = cur.execute(f"SELECT COUNT(1) FROM {t}").fetchone()[0]
            except Exception as e:
                print(f"{t}: <error> {type(e).__name__}: {e}")
                continue
            print(f"{t}: {n}")
    finally:
        con.close()


def main() -> None:
    backend_dir = Path(__file__).resolve().parents[1]
    repo_root = backend_dir.parent

    inspect_db(backend_dir / "disaster.db")
    inspect_db(repo_root / "disaster.db")


if __name__ == "__main__":
    main()
