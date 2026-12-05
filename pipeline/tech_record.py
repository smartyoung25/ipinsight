"""5단계 사업화 파이프라인 누적 레코드(TechRecord) + SQLite 저장소.

설계: docs/FIVE_STEP_PIPELINE.md §2
  - 단계별 입력 dict가 제각각이던 것을 TechRecord 하나로 관통시킨다.
  - 각 단계 산출물은 `{summary, table, evidence[], confidence, gaps[]}` 고정 스키마(StepResult).
  - 저장은 보고서 DB(api/data/reports.db)와 수명이 달라 별도 `data/pipeline.db`를 쓴다.
    경로는 `PIPELINE_DB_PATH` 환경변수 또는 TechRecordStore(db_path=...)로 바꿀 수 있다.
"""
from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass, field, asdict, fields
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

# 5단계 정의 — 번호는 사용자 여정 순서(설계안 §1)
STEP_NAMES: dict[int, str] = {
    1: "patent_dissect",
    2: "performance_proof",
    3: "market_select",
    4: "value_chain",
    5: "positioning",
}

STEP_LABELS: dict[int, str] = {
    1: "① 특허 해부",
    2: "② 성능·신뢰성 검증",
    3: "③ 타깃 시장 선택",
    4: "④ 밸류체인·협력사 설계",
    5: "⑤ 포지셔닝·라이선싱",
}

# 5단계 게이트는 3종만 쓴다 — Kill 대신 다른 시장/다른 조각으로 되돌린다(설계안 §3-1)
DECISIONS: tuple[str, ...] = ("Go", "Hold", "Revise")

DEFAULT_DB_PATH = Path(__file__).parent.parent / "data" / "pipeline.db"


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


@dataclass
class StepResult:
    """단일 단계 실행 결과 — 표와 결정을 1급 시민으로 둔다."""

    step: int
    step_name: str
    decision: str
    summary: str
    table: list[dict] = field(default_factory=list)
    evidence: list[dict] = field(default_factory=list)
    confidence: float = 0.0
    gaps: list[str] = field(default_factory=list)
    next_actions: list[str] = field(default_factory=list)
    score: float = 0.0
    warnings: list[str] = field(default_factory=list)
    details: dict = field(default_factory=dict)
    raw: dict = field(default_factory=dict)
    step_label: str = ""
    created_at: str = field(default_factory=_now)

    def to_dict(self) -> dict:
        d = asdict(self)
        if not d.get("step_label"):
            d["step_label"] = STEP_LABELS.get(self.step, "")
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "StepResult":
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in d.items() if k in known})


@dataclass
class TechRecord:
    """특허 1건이 5단계를 지나며 쌓는 누적 레코드 (설계안 §2)."""

    tech_id: str
    tech_name: str = ""
    industry_sector: str = ""
    # ① 해부
    patent_id: str = ""
    patent_text: str = ""
    pcml: dict = field(default_factory=dict)
    scr: dict = field(default_factory=dict)
    pbe: dict = field(default_factory=dict)
    # ② 검증
    evidence: list[dict] = field(default_factory=list)
    performance: dict = field(default_factory=dict)
    trl: dict = field(default_factory=dict)
    # ③ 시장
    market_candidates: list[dict] = field(default_factory=list)
    market_choice: str = ""
    market_analysis: dict = field(default_factory=dict)
    # ④ 밸류체인
    value_chain: dict = field(default_factory=dict)
    partners: list[dict] = field(default_factory=list)
    # ⑤ 포지셔닝
    capabilities: dict = field(default_factory=dict)
    positioning: dict = field(default_factory=dict)
    # 메타
    steps_done: list[int] = field(default_factory=list)
    decisions: list[dict] = field(default_factory=list)
    step_results: dict = field(default_factory=dict)  # {"1": StepResult dict, ...}
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)

    # ── 직렬화 ────────────────────────────────────────────────
    def to_dict(self) -> dict:
        d = asdict(self)
        d["steps_done"] = sorted(int(s) for s in self.steps_done)
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "TechRecord":
        known = {f.name for f in fields(cls)}
        rec = cls(**{k: v for k, v in d.items() if k in known})
        rec.steps_done = sorted(int(s) for s in rec.steps_done or [])
        return rec

    # ── 편의 ──────────────────────────────────────────────────
    def mark_step(self, step: int, result: StepResult) -> None:
        self.step_results[str(step)] = result.to_dict()
        if step not in self.steps_done:
            self.steps_done = sorted({*self.steps_done, step})
        self.updated_at = _now()

    def last_result(self, step: int) -> dict:
        return self.step_results.get(str(step), {})

    def step_decision(self, step: int) -> str:
        return self.step_results.get(str(step), {}).get("decision", "")

    def next_pending_step(self) -> int:
        for s in range(1, 6):
            if s not in self.steps_done:
                return s
        return 5


# ── SQLite 저장소 ─────────────────────────────────────────────

_SCHEMA = """
CREATE TABLE IF NOT EXISTS techs (
    tech_id      TEXT PRIMARY KEY,
    payload_json TEXT NOT NULL,
    updated_at   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS step_results (
    tech_id      TEXT NOT NULL,
    step         INTEGER NOT NULL,
    payload_json TEXT NOT NULL,
    created_at   TEXT NOT NULL,
    PRIMARY KEY (tech_id, step)
);
CREATE TABLE IF NOT EXISTS decisions (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    tech_id    TEXT NOT NULL,
    step       INTEGER NOT NULL,
    choice     TEXT NOT NULL,
    basis      TEXT,
    by_user    TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_step_results_tech ON step_results(tech_id);
CREATE INDEX IF NOT EXISTS idx_decisions_tech ON decisions(tech_id, step);
"""


class TechRecordStore:
    """TechRecord·단계 결과·사용자 결정의 SQLite 저장소."""

    def __init__(self, db_path: str | Path | None = None):
        if db_path is None:
            db_path = os.environ.get("PIPELINE_DB_PATH") or DEFAULT_DB_PATH
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init()

    # ── 연결 ──────────────────────────────────────────────────
    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init(self) -> None:
        with self._db() as conn:
            conn.executescript(_SCHEMA)

    # ── techs ─────────────────────────────────────────────────
    def save(self, record: TechRecord) -> None:
        record.updated_at = _now()
        payload = json.dumps(record.to_dict(), ensure_ascii=False)
        with self._db() as conn:
            conn.execute(
                """INSERT INTO techs (tech_id, payload_json, updated_at) VALUES (?,?,?)
                   ON CONFLICT(tech_id) DO UPDATE SET
                     payload_json = excluded.payload_json,
                     updated_at   = excluded.updated_at""",
                (record.tech_id, payload, record.updated_at),
            )

    def get(self, tech_id: str) -> TechRecord | None:
        with self._db() as conn:
            row = conn.execute(
                "SELECT payload_json FROM techs WHERE tech_id = ?", (tech_id,)
            ).fetchone()
        if row is None:
            return None
        return TechRecord.from_dict(json.loads(row["payload_json"]))

    def exists(self, tech_id: str) -> bool:
        with self._db() as conn:
            row = conn.execute(
                "SELECT 1 FROM techs WHERE tech_id = ?", (tech_id,)
            ).fetchone()
        return row is not None

    def delete(self, tech_id: str) -> bool:
        with self._db() as conn:
            cur = conn.execute("DELETE FROM techs WHERE tech_id = ?", (tech_id,))
            conn.execute("DELETE FROM step_results WHERE tech_id = ?", (tech_id,))
            conn.execute("DELETE FROM decisions WHERE tech_id = ?", (tech_id,))
        return cur.rowcount > 0

    def list_techs(self, limit: int = 50) -> list[dict]:
        with self._db() as conn:
            rows = conn.execute(
                "SELECT tech_id, payload_json, updated_at FROM techs ORDER BY updated_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        out = []
        for r in rows:
            payload = json.loads(r["payload_json"])
            out.append({
                "tech_id": r["tech_id"],
                "tech_name": payload.get("tech_name", ""),
                "updated_at": r["updated_at"],
                "steps_done": payload.get("steps_done", []),
            })
        return out

    # ── step_results ──────────────────────────────────────────
    def save_step_result(self, tech_id: str, result: StepResult | dict) -> None:
        payload = result.to_dict() if isinstance(result, StepResult) else dict(result)
        created = payload.get("created_at") or _now()
        with self._db() as conn:
            conn.execute(
                """INSERT INTO step_results (tech_id, step, payload_json, created_at)
                   VALUES (?,?,?,?)
                   ON CONFLICT(tech_id, step) DO UPDATE SET
                     payload_json = excluded.payload_json,
                     created_at   = excluded.created_at""",
                (tech_id, int(payload["step"]), json.dumps(payload, ensure_ascii=False), created),
            )

    def get_step_results(self, tech_id: str) -> dict[int, dict]:
        with self._db() as conn:
            rows = conn.execute(
                "SELECT step, payload_json FROM step_results WHERE tech_id = ? ORDER BY step",
                (tech_id,),
            ).fetchall()
        return {int(r["step"]): json.loads(r["payload_json"]) for r in rows}

    # ── decisions ─────────────────────────────────────────────
    def add_decision(
        self,
        tech_id: str,
        step: int,
        choice: str,
        basis: str = "",
        by: str = "user",
    ) -> dict:
        if choice not in DECISIONS:
            raise ValueError(f"결정은 {', '.join(DECISIONS)} 중 하나여야 합니다: {choice}")
        created = _now()
        with self._db() as conn:
            cur = conn.execute(
                """INSERT INTO decisions (tech_id, step, choice, basis, by_user, created_at)
                   VALUES (?,?,?,?,?,?)""",
                (tech_id, int(step), choice, basis, by, created),
            )
            decision_id = cur.lastrowid
        return {
            "id": decision_id,
            "step": int(step),
            "choice": choice,
            "basis": basis,
            "by": by,
            "decided_at": created,
        }

    def list_decisions(self, tech_id: str) -> list[dict]:
        with self._db() as conn:
            rows = conn.execute(
                """SELECT id, step, choice, basis, by_user, created_at
                   FROM decisions WHERE tech_id = ? ORDER BY id""",
                (tech_id,),
            ).fetchall()
        return [
            {
                "id": r["id"],
                "step": r["step"],
                "choice": r["choice"],
                "basis": r["basis"],
                "by": r["by_user"],
                "decided_at": r["created_at"],
            }
            for r in rows
        ]


def gate_next_step(step: int, decision: str) -> int:
    """게이트 결정에 따라 다음에 실행할 단계(설계안 §3-1)."""
    if decision == "Go":
        return min(5, step + 1)
    if decision == "Hold":
        return step
    return max(1, step - 1)
