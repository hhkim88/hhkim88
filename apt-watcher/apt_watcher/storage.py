"""SQLite: 매물 이력 + 알림 발송 이력 (중복 알림 방지, 가격 인하 감지)."""
from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

from .config import BASE_DIR
from .naver import Article

DEFAULT_DB = BASE_DIR / "data" / "apt_watcher.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS listings (
    article_no   TEXT PRIMARY KEY,
    complex_no   TEXT NOT NULL,
    price        INTEGER NOT NULL,
    first_price  INTEGER NOT NULL,
    area_excl    REAL,
    floor_info   TEXT,
    building     TEXT,
    first_seen   TEXT NOT NULL,
    last_seen    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS alerts (
    article_no TEXT NOT NULL,
    price      INTEGER NOT NULL,
    sent_at    TEXT NOT NULL,
    PRIMARY KEY (article_no, price)
);
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);
"""


class Store:
    def __init__(self, path: Path | str = DEFAULT_DB):
        path = Path(path)
        if str(path) != ":memory:":
            path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(path))
        self.conn.executescript(SCHEMA)

    def upsert(self, articles: list[Article]) -> dict[str, int]:
        """매물 저장. 반환: {article_no: 이전가격} (가격이 내려간 매물만)."""
        now = datetime.now().isoformat(timespec="seconds")
        drops: dict[str, int] = {}
        cur = self.conn.cursor()
        for a in articles:
            row = cur.execute("SELECT price FROM listings WHERE article_no=?", (a.article_no,)).fetchone()
            if row is None:
                cur.execute(
                    "INSERT INTO listings VALUES (?,?,?,?,?,?,?,?,?)",
                    (a.article_no, a.complex_no, a.price, a.price, a.area_exclusive,
                     a.floor_info, a.building, now, now),
                )
            else:
                if a.price < row[0]:
                    drops[a.article_no] = row[0]
                cur.execute(
                    "UPDATE listings SET price=?, last_seen=? WHERE article_no=?",
                    (a.price, now, a.article_no),
                )
        self.conn.commit()
        return drops

    def known_ids(self, complex_no: str) -> set[str]:
        rows = self.conn.execute("SELECT article_no FROM listings WHERE complex_no=?", (complex_no,))
        return {r[0] for r in rows}

    def already_alerted(self, article_no: str, price: int) -> bool:
        return self.conn.execute(
            "SELECT 1 FROM alerts WHERE article_no=? AND price=?", (article_no, price)
        ).fetchone() is not None

    def mark_alerted(self, article_no: str, price: int) -> None:
        self.conn.execute(
            "INSERT OR IGNORE INTO alerts VALUES (?,?,?)",
            (article_no, price, datetime.now().isoformat(timespec="seconds")),
        )
        self.conn.commit()

    def get_meta(self, k: str):
        row = self.conn.execute("SELECT v FROM meta WHERE k=?", (k,)).fetchone()
        return row[0] if row else None

    def set_meta(self, k: str, v: str) -> None:
        self.conn.execute("INSERT OR REPLACE INTO meta VALUES (?,?)", (k, v))
        self.conn.commit()
