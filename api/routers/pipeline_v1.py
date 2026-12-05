"""5단계 사업화 파이프라인 API — /v1/pipeline

설계: docs/FIVE_STEP_PIPELINE.md §4
  POST /v1/pipeline/techs                       특허 원문/번호 등록 → tech_id 발급
  POST /v1/pipeline/{tech_id}/step/{1..5}       단계 실행(입력 override)
  GET  /v1/pipeline/{tech_id}                   TechRecord 전체(화면 복원)
  POST /v1/pipeline/{tech_id}/step/{n}/decision 사용자 결정(Go/Hold/Revise) 기록
  GET  /v1/pipeline/{tech_id}/report            종합 리포트(md|pdf|json)
  POST /v1/pipeline/{tech_id}/evidence          증빙 파일 업로드(PDF/HWP/HWPX/DOCX/TXT)

인증: 기존 require_auth 재사용. D12 보강으로 키 미설정 시 자동 통과하지 않는다.
"""
from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field

from api.auth import require_auth
from pipeline.commercialization_pipeline import CommercializationPipeline
from pipeline.tech_record import STEP_LABELS, STEP_NAMES, TechRecord, TechRecordStore

router = APIRouter(prefix="/v1/pipeline", tags=["5단계 사업화 파이프라인"])


def _store() -> TechRecordStore:
    return TechRecordStore()


def _get_record_or_404(tech_id: str) -> TechRecord:
    record = _store().get(tech_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"기술 레코드를 찾을 수 없습니다: {tech_id}")
    return record


def _mirror(record: TechRecord) -> None:
    """Firestore는 화면 캐시 — 실패해도 API 응답에 영향 없음(SQLite 정본)."""
    try:
        from api.services.firestore_cache import get_cache
        get_cache().mirror_tech_record(record.to_dict())
    except Exception:
        pass


# ── 스키마 ────────────────────────────────────────────────────
class TechCreateRequest(BaseModel):
    tech_id: str | None = None
    tech_name: str = ""
    patent_id: str = ""
    patent_text: str = ""
    industry_sector: str = ""
    target_market: str = ""
    evidence: list[dict] = Field(default_factory=list)


class StepRunRequest(BaseModel):
    inputs: dict[str, Any] = Field(default_factory=dict)


class DecisionRequest(BaseModel):
    choice: Literal["Go", "Hold", "Revise"]
    basis: str = ""
    by: str = "user"


def _validate_step(step: int) -> None:
    if step not in STEP_NAMES:
        raise HTTPException(
            status_code=422,
            detail=f"단계는 1~5 사이여야 합니다: {step} ({', '.join(STEP_LABELS.values())})",
        )


def _step_payload(result, record: TechRecord) -> dict:
    return {
        **result.to_dict(),
        "record": {
            "tech_id": record.tech_id,
            "tech_name": record.tech_name,
            "steps_done": record.steps_done,
            "market_choice": record.market_choice,
            "trl": record.trl,
            "updated_at": record.updated_at,
        },
    }


# ── 등록·조회 ─────────────────────────────────────────────────
@router.post("/techs", summary="특허/기술 등록 → tech_id 발급")
def create_tech(req: TechCreateRequest, _: dict = Depends(require_auth)):
    store = _store()
    tech_id = (req.tech_id or f"tech_{uuid.uuid4().hex[:10]}").strip()
    if store.exists(tech_id):
        raise HTTPException(status_code=409, detail=f"이미 존재하는 tech_id입니다: {tech_id}")
    if not (req.patent_text or req.patent_id or req.tech_name):
        raise HTTPException(status_code=422, detail="patent_text·patent_id·tech_name 중 하나는 필요합니다.")

    record = TechRecord(
        tech_id=tech_id,
        tech_name=req.tech_name,
        patent_id=req.patent_id,
        patent_text=req.patent_text,
        industry_sector=req.industry_sector,
    )
    record.evidence = [e for e in req.evidence if isinstance(e, dict)]
    store.save(record)
    return {
        "tech_id": tech_id,
        "tech_name": record.tech_name,
        "patent_id": record.patent_id,
        "steps": [{"step": s, "name": STEP_NAMES[s], "label": STEP_LABELS[s]} for s in range(1, 6)],
        "next": f"POST /v1/pipeline/{tech_id}/step/1",
    }


@router.get("/techs", summary="등록된 기술 목록")
def list_techs(limit: int = Query(50, ge=1, le=200), _: dict = Depends(require_auth)):
    return {"techs": _store().list_techs(limit=limit)}


@router.get("/{tech_id}", summary="TechRecord 전체 조회(화면 복원)")
def get_tech(tech_id: str, _: dict = Depends(require_auth)):
    record = _get_record_or_404(tech_id)
    return {
        "record": record.to_dict(),
        "step_map": {str(s): {"name": STEP_NAMES[s], "label": STEP_LABELS[s]} for s in range(1, 6)},
    }


# ── 단계 실행 ─────────────────────────────────────────────────
@router.post("/{tech_id}/step/{step}", summary="5단계 중 한 단계 실행")
def run_step(tech_id: str, step: int, req: StepRunRequest | None = None, _: dict = Depends(require_auth)):
    _validate_step(step)
    _get_record_or_404(tech_id)
    pipeline = CommercializationPipeline(tech_id, store=_store())
    try:
        result = pipeline.run_step(step, (req.inputs if req else {}) or {})
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception as exc:  # 엔진 내부 오류 — 단계·원인 노출
        raise HTTPException(status_code=500, detail=f"{step}단계 실행 실패: {type(exc).__name__}: {exc}")
    _mirror(pipeline.record)
    return _step_payload(result, pipeline.record)


@router.post("/{tech_id}/step/{step}/decision", summary="사용자 결정(Go/Hold/Revise) 기록")
def record_decision(tech_id: str, step: int, req: DecisionRequest, _: dict = Depends(require_auth)):
    _validate_step(step)
    _get_record_or_404(tech_id)
    pipeline = CommercializationPipeline(tech_id, store=_store())
    try:
        decision = pipeline.decide(step, req.choice, req.basis, req.by)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    _mirror(pipeline.record)
    return {
        "decision": decision,
        "gate": pipeline.gate(step),
        "decisions": pipeline.record.decisions,
    }


# ── 리포트 ────────────────────────────────────────────────────
@router.get("/{tech_id}/report", summary="5단계 종합 리포트(md|pdf|json)")
def get_report(
    tech_id: str,
    format: str = Query("md", pattern="^(md|pdf|json)$"),
    _: dict = Depends(require_auth),
):
    record = _get_record_or_404(tech_id)
    if not record.steps_done:
        raise HTTPException(status_code=422, detail="아직 실행된 단계가 없습니다. 먼저 step/1을 실행하세요.")

    from pipeline.five_step_report import render_markdown, render_pdf_bytes

    md = render_markdown(record)
    if format == "json":
        return {"tech_id": tech_id, "record": record.to_dict(), "report_md": md}
    if format == "pdf":
        try:
            pdf = render_pdf_bytes(record)
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc))
        filename = f"five_step_report_{tech_id}.pdf"
        return Response(
            content=pdf,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    return Response(content=md, media_type="text/markdown; charset=utf-8")


# ── 증빙 업로드 ───────────────────────────────────────────────
@router.post("/{tech_id}/evidence", summary="증빙 파일 업로드(PDF/HWP/HWPX/DOCX/TXT)")
async def upload_evidence(
    tech_id: str,
    file: UploadFile = File(...),
    type: str = Form("첨부문서"),
    title: str = Form(""),
    issuer: str = Form(""),
    issued_at: str = Form(""),
    _: dict = Depends(require_auth),
):
    from api.services.file_parser import parse_file, quality_check, SUPPORTED_EXTENSIONS

    record = _get_record_or_404(tech_id)
    ext = Path(file.filename or "").suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise HTTPException(
            status_code=415,
            detail=f"지원하지 않는 형식: '{ext}'. 지원: {', '.join(sorted(SUPPORTED_EXTENSIONS))}",
        )

    MAX_SIZE = 20 * 1024 * 1024
    content = await file.read()
    if len(content) > MAX_SIZE:
        raise HTTPException(status_code=413, detail=f"파일 크기 초과 (최대 20 MB, 업로드: {len(content)//1024} KB)")

    try:
        text = parse_file(file.filename, content)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    quality = quality_check(text)
    entry = {
        "type": type or "첨부문서",
        "title": title or (file.filename or "증빙"),
        "issuer": issuer,
        "issued_at": issued_at,
        "description": text[:1500],
        "file_id": f"upload:{file.filename}",
        "metrics": [],
        "standard": "",
        "reproducibility": "",
        "char_count": len(text),
        "quality": quality,
    }
    record.evidence.append(entry)
    _store().save(record)
    _mirror(record)
    return {
        "tech_id": tech_id,
        "evidence_count": len(record.evidence),
        "item": entry,
        "next": f"POST /v1/pipeline/{tech_id}/step/2 {{'inputs': {{'evidence': [...]}}}} 로 반영",
    }
