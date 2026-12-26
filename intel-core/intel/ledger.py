"""The evidence ledger.

Every claim written into an assessment must exist here first, with a source, a
language, a retrieval timestamp and an Admiralty grade. Nothing is asserted that
cannot be traced back to a row.

Admiralty grading (the NATO convention):
  reliability  A completely reliable .. F cannot be judged
  credibility  1 confirmed .. 6 cannot be judged

The pairing is written as "B2" and is what makes an assessment checkable by
someone who was not there when it was produced.
"""
from __future__ import annotations

import csv
import json
import sqlite3
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from pathlib import Path

RELIABILITY = "ABCDEF"
CREDIBILITY = (1, 2, 3, 4, 5, 6)

SCHEMA = """
CREATE TABLE IF NOT EXISTS facts (
    id          INTEGER PRIMARY KEY,
    subject     TEXT NOT NULL,
    claim       TEXT NOT NULL,
    source_name TEXT NOT NULL,
    source_url  TEXT NOT NULL DEFAULT '',
    retrieved_at TEXT NOT NULL,
    language    TEXT NOT NULL DEFAULT 'en',
    reliability TEXT NOT NULL CHECK (reliability IN ('A','B','C','D','E','F')),
    credibility INTEGER NOT NULL CHECK (credibility BETWEEN 1 AND 6),
    quote       TEXT NOT NULL DEFAULT '',
    kind        TEXT NOT NULL DEFAULT 'notice'
);
CREATE UNIQUE INDEX IF NOT EXISTS fact_identity
    ON facts (subject, claim, source_name, source_url);
CREATE INDEX IF NOT EXISTS fact_subject ON facts (subject);
-- Facts are deduplicated, so a re-collection cannot show what changed. Snapshots
-- keep each run intact. This is what makes a monitoring subscription possible.
CREATE TABLE IF NOT EXISTS snapshots (
    id        INTEGER PRIMARY KEY,
    subject   TEXT NOT NULL,
    taken_at  TEXT NOT NULL,
    payload   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS snapshot_subject ON snapshots (subject, taken_at, id);
"""


@dataclass(frozen=True)
class Fact:
    subject: str
    claim: str
    source_name: str
    source_url: str = ""
    retrieved_at: str = ""
    language: str = "en"
    reliability: str = "C"
    credibility: int = 3
    quote: str = ""
    kind: str = "notice"

    def __post_init__(self) -> None:
        if self.reliability not in RELIABILITY:
            raise ValueError(f"reliability must be one of {RELIABILITY}: {self.reliability!r}")
        if self.credibility not in CREDIBILITY:
            raise ValueError(f"credibility must be 1-6: {self.credibility!r}")

    @property
    def grade(self) -> str:
        return f"{self.reliability}{self.credibility}"

    @property
    def rank(self) -> tuple[int, int]:
        """Lower is better. Sorting facts by this puts the strongest first."""
        return RELIABILITY.index(self.reliability), self.credibility


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


class Ledger:
    def __init__(self, path: str | Path = "data/ledger.db") -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.con = sqlite3.connect(self.path)
        self.con.row_factory = sqlite3.Row
        self.con.executescript(SCHEMA)
        self.con.commit()

    def close(self) -> None:
        self.con.close()

    def __enter__(self) -> "Ledger":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # ---------------------------------------------------------------- write

    def add(self, fact: Fact) -> bool:
        """Returns True if new, False if an identical row already existed."""
        if not fact.retrieved_at:
            fact = Fact(**{**asdict(fact), "retrieved_at": now_iso()})
        cur = self.con.execute(
            """INSERT OR IGNORE INTO facts
               (subject, claim, source_name, source_url, retrieved_at, language,
                reliability, credibility, quote, kind)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (fact.subject, fact.claim, fact.source_name, fact.source_url,
             fact.retrieved_at, fact.language, fact.reliability,
             fact.credibility, fact.quote, fact.kind),
        )
        self.con.commit()
        return bool(cur.rowcount)

    def add_many(self, facts: list[Fact]) -> int:
        return sum(1 for f in facts if self.add(f))

    def import_csv(self, path: str | Path) -> int:
        """CSV columns: subject,claim,source_name,source_url,retrieved_at,language,
        reliability,credibility,quote,kind. Missing columns fall back to defaults."""
        rows = []
        with open(path, newline="", encoding="utf-8-sig") as fh:
            for raw in csv.DictReader(fh):
                rows.append(Fact(
                    subject=raw["subject"].strip(),
                    claim=raw["claim"].strip(),
                    source_name=raw["source_name"].strip(),
                    source_url=raw.get("source_url", "").strip(),
                    retrieved_at=raw.get("retrieved_at", "").strip(),
                    language=raw.get("language", "en").strip() or "en",
                    reliability=raw.get("reliability", "C").strip() or "C",
                    credibility=int(raw.get("credibility", 3) or 3),
                    quote=raw.get("quote", "").strip(),
                    kind=raw.get("kind", "notice").strip() or "notice",
                ))
        return self.add_many(rows)

    # ----------------------------------------------------------------- read

    def facts(self, subject: str) -> list[Fact]:
        cur = self.con.execute("SELECT * FROM facts WHERE subject = ?", (subject,))
        return [Fact(**{k: r[k] for k in r.keys() if k != "id"}) for r in cur]

    def subjects(self) -> list[tuple[str, int]]:
        cur = self.con.execute(
            "SELECT subject, COUNT(*) n FROM facts GROUP BY subject ORDER BY n DESC")
        return [(r["subject"], r["n"]) for r in cur]

    def save_snapshot(self, subject: str, facts: list[Fact], taken_at: str = "") -> str:
        """Keep one complete collection. Returns the date it was filed under."""
        stamp = taken_at or now_iso()
        payload = json.dumps([{
            "claim": f.claim, "source_name": f.source_name,
            "source_url": f.source_url, "quote": f.quote, "kind": f.kind,
            "grade": f.grade, "language": f.language,
        } for f in facts], ensure_ascii=False, sort_keys=True)
        self.con.execute(
            "INSERT INTO snapshots (subject, taken_at, payload) VALUES (?,?,?)",
            (subject, stamp, payload))
        self.con.commit()
        return stamp

    def snapshots(self, subject: str, limit: int | None = None) -> list[dict]:
        """Newest first: [(taken_at, facts)] for one subject."""
        sql = ("SELECT taken_at, payload FROM snapshots WHERE subject = ? "
               "ORDER BY taken_at DESC, id DESC")
        params: tuple = (subject,)
        if limit:
            sql += " LIMIT ?"
            params = (subject, limit)
        return [{"taken_at": row["taken_at"],
                 "facts": json.loads(row["payload"])}
                for row in self.con.execute(sql, params)]

    def stats(self, subject: str) -> dict:
        fs = self.facts(subject)
        if not fs:
            return {"facts": 0, "sources": 0, "languages": 0, "best": None}
        return {
            "facts": len(fs),
            "sources": len({f.source_name for f in fs}),
            "languages": len({f.language for f in fs}),
            "best": min(fs, key=lambda f: f.rank).grade,
            "single_source_claims": sum(
                1 for c in {f.claim for f in fs}
                if len({f.source_name for f in fs if f.claim == c}) == 1
            ),
        }
