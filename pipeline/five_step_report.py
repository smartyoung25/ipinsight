"""5단계 사업화 종합 리포트 — Markdown / PDF.

설계: docs/FIVE_STEP_PIPELINE.md §6 "선택 근거표 중심"
  5개 결정 요약 + 각 단계 표 + 근거 링크 + 다음 90일 과제를 1~2p로 낸다.
  원문에 없는 수치 생성 금지, 계산 불가는 N/A, 추정치는 (추정, conf.0.XX) 표기.
"""
from __future__ import annotations

import io
from datetime import datetime

from pipeline.tech_record import STEP_LABELS, TechRecord

_TABLE_COLUMNS: dict[int, list[str]] = {
    1: ["청구항", "유형", "핵심 구성요소", "구성요소 분류"],
    2: ["지표", "값", "단위", "시험조건", "표준", "재현성", "출처"],
    3: ["후보 시장", "TAM(USD)", "성장률(%)", "경쟁자 수", "규제", "출처", "점수", "추정 conf."],
    4: ["단계", "우리 보유", "경쟁 강도", "필요 역량", "빈 조각 내용", "후보 파트너"],
    5: ["옵션", "초기투자", "회수기간", "통제권", "상방", "실행 난이도", "필요 파트너"],
}

_MAX_COL_WIDTH = 42


def _cell(value) -> str:
    s = "" if value is None else str(value)
    return s.replace("|", "\\|").replace("\n", " ").strip()


def _short(value, limit: int = _MAX_COL_WIDTH) -> str:
    s = _cell(value)
    return s if len(s) <= limit else s[: limit - 1] + "…"


def md_table(rows: list[dict], columns: list[str]) -> str:
    if not rows:
        return "_표 없음 (N/A)_\n"
    head = "| " + " | ".join(columns) + " |"
    sep = "|" + "|".join(["---"] * len(columns)) + "|"
    lines = [head, sep]
    for row in rows:
        lines.append("| " + " | ".join(_short(row.get(c, "")) for c in columns) + " |")
    return "\n".join(lines) + "\n"


def render_markdown(record: TechRecord) -> str:
    now = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M")
    name = record.tech_name or record.tech_id
    out: list[str] = []
    out.append(f"# 5단계 사업화 종합 리포트 — {name}")
    out.append("")
    out.append(f"- 기술 ID: `{record.tech_id}`" + (f" · 특허번호: `{record.patent_id}`" if record.patent_id else ""))
    out.append(f"- 생성일: {now} · 엔진: IPInsight v2.0 (5단계 파이프라인)")
    out.append("- 근거 원칙: 원문에 없는 수치 생성 금지 · 계산 불가 `N/A` · 추정치는 `(추정, conf.0.XX)`")
    out.append("")

    # ── 결정 요약 ─────────────────────────────────────────────
    out.append("## 결정 요약")
    summary_rows = []
    for step in range(1, 6):
        r = record.step_results.get(str(step))
        if not r:
            summary_rows.append({"단계": STEP_LABELS[step], "결정": "미실행", "점수": "N/A",
                                 "신뢰도": "N/A", "핵심 결론": "-"})
            continue
        summary_rows.append({
            "단계": STEP_LABELS[step],
            "결정": r.get("decision", ""),
            "점수": r.get("score", "N/A"),
            "신뢰도": r.get("confidence", "N/A"),
            "핵심 결론": r.get("summary", ""),
        })
    out.append(md_table(summary_rows, ["단계", "결정", "점수", "신뢰도", "핵심 결론"]))

    # ── ① ─────────────────────────────────────────────────────
    r1 = record.step_results.get("1", {})
    out.append("## ① 특허 해부")
    out.append(r1.get("summary", "미실행") + "\n")
    if record.pbe:
        out.append("### 문제–해결–효과 (PBE)")
        out.append(md_table(record.pbe.get("table", []), ["구분", "내용", "근거"]))
    out.append(md_table(r1.get("table", []), _TABLE_COLUMNS[1]))
    if r1.get("gaps"):
        out.append("**Gap**: " + "; ".join(r1["gaps"][:6]))
        out.append("")

    # ── ② ─────────────────────────────────────────────────────
    r2 = record.step_results.get("2", {})
    out.append("## ② 성능·신뢰성 검증")
    out.append(r2.get("summary", "미실행") + "\n")
    out.append(md_table(r2.get("table", []), _TABLE_COLUMNS[2]))
    trl = record.trl or {}
    if trl:
        out.append(
            f"- TRL: {trl.get('current', 'N/A')} → {trl.get('target', 'N/A')}"
            f" (Gap {trl.get('gap', 'N/A')}) · {trl.get('name', '')}"
        )
        rel = (record.performance or {}).get("reliability", {})
        if rel:
            out.append("- 신뢰성: " + ", ".join(
                f"{k}={'있음' if v.get('present') else '없음'}" for k, v in rel.items()
            ))
    if r2.get("gaps"):
        out.append("**Gap**: " + "; ".join(r2["gaps"][:8]))
        out.append("")

    # ── ③ ─────────────────────────────────────────────────────
    r3 = record.step_results.get("3", {})
    out.append("## ③ 타깃 시장 선택")
    out.append(r3.get("summary", "미실행") + "\n")
    out.append(md_table(r3.get("table", []), _TABLE_COLUMNS[3]))
    if record.market_choice:
        out.append(f"- **선택 시장**: {record.market_choice}")
    if r3.get("gaps"):
        out.append("**Gap**: " + "; ".join(r3["gaps"][:8]))
        out.append("")

    # ── ④ ─────────────────────────────────────────────────────
    r4 = record.step_results.get("4", {})
    out.append("## ④ 밸류체인·협력사 설계")
    out.append(r4.get("summary", "미실행") + "\n")
    out.append(md_table(r4.get("table", []), _TABLE_COLUMNS[4]))
    if r4.get("gaps"):
        out.append("**빈 조각**: " + "; ".join(r4["gaps"]))
        out.append("")
    tier_a = [p["name"] for p in record.partners if p.get("tier") == "A"]
    if tier_a:
        out.append(f"- **Tier A 후보**: {', '.join(dict.fromkeys(tier_a))[:400]}")

    # ── ⑤ ─────────────────────────────────────────────────────
    r5 = record.step_results.get("5", {})
    out.append("## ⑤ 포지셔닝·라이선싱")
    out.append(r5.get("summary", "미실행") + "\n")
    out.append(md_table(r5.get("table", []), _TABLE_COLUMNS[5]))
    details5 = r5.get("details") or {}
    rec = (details5.get("recommendation") or {}).get("primary") or {}
    alt = (details5.get("recommendation") or {}).get("alternative") or {}
    if rec:
        out.append(f"**권고**: {rec.get('label', '')}" + (f" (대안: {alt.get('label', '')})" if alt else ""))
        for line in rec.get("rationale", []):
            out.append(f"- {line}")
        out.append("")
    term = details5.get("term_sheet") or {}
    if term:
        out.append("### Term Sheet 초안")
        for key in ("적용 거래유형", "실시료 벤치마크(%)", "선급금 벤치마크(USD)", "독점 여부 제안", "출처", "주의"):
            if key in term:
                out.append(f"- {key}: {term[key]}")
        for cond in term.get("핵심 조건", []):
            out.append(f"- 조건: {cond}")
        out.append("")

    # ── 사용자 결정 기록 ──────────────────────────────────────
    out.append("## 사용자 결정 기록")
    if record.decisions:
        out.append(md_table(
            [{"단계": STEP_LABELS.get(int(d.get("step", 0)), d.get("step")),
              "선택": d.get("choice", ""), "근거": d.get("basis", ""),
              "일시": d.get("decided_at", ""), "주체": d.get("by", "")}
             for d in record.decisions],
            ["단계", "선택", "근거", "일시", "주체"],
        ))
    else:
        out.append("_아직 기록된 사용자 결정이 없습니다._\n")

    # ── 다음 90일 과제 ────────────────────────────────────────
    out.append("## 다음 90일 과제")
    tasks: list[str] = []
    for step in range(1, 6):
        r = record.step_results.get(str(step), {})
        tasks.extend(r.get("next_actions", [])[:2])
    tasks = list(dict.fromkeys(tasks))[:8]
    if tasks:
        for t in tasks:
            out.append(f"- {t}")
    else:
        out.append("- ① 단계부터 실행해 과제를 도출하세요.")
    out.append("")

    # ── 한계·출처 ─────────────────────────────────────────────
    out.append("## 한계·출처")
    out.append("- 시장 데이터: 유료 DB(PitchBook·IBISWorld) 미사용 · 공개 출처(WorldBank·KOSIS·NTIS·EPO·KIPRIS 등)와 입력값 기반")
    out.append("- 성능·신뢰성: 입력된 증빙 원문 범위 내에서만 작성(증빙 없는 지표는 N/A)")
    out.append("- 밸류체인 파트너: knowledge/partner_network.json(실제 발주처·협력처 시드) + 템플릿 풀, 접촉 전 현행 관계 확인 필요")
    if not record.pcml:
        out.append("- ① 미실행: 특허 해부 결과 없음")
    return "\n".join(out) + "\n"


# ── PDF ───────────────────────────────────────────────────────
def render_pdf_bytes(record: TechRecord) -> bytes:
    """Markdown 리포트를 한글 PDF로 변환한다. reportlab 미설치 시 RuntimeError."""
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.lib import colors
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.cidfonts import UnicodeCIDFont
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("reportlab 미설치 — PDF 대신 format=md 를 사용하세요.") from exc

    font = "HYSMyeongJo-Medium"
    try:
        pdfmetrics.registerFont(UnicodeCIDFont(font))
    except Exception:  # pragma: no cover
        font = "Helvetica"

    styles = {
        "title": ParagraphStyle("title", fontName=font, fontSize=17, leading=24, spaceAfter=10),
        "h2": ParagraphStyle("h2", fontName=font, fontSize=13, leading=20, spaceBefore=12, spaceAfter=6),
        "h3": ParagraphStyle("h3", fontName=font, fontSize=11, leading=16, spaceBefore=8, spaceAfter=4),
        "body": ParagraphStyle("body", fontName=font, fontSize=9, leading=14),
        "cell": ParagraphStyle("cell", fontName=font, fontSize=7.5, leading=10),
    }

    def esc(text: str) -> str:
        return (str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))

    md = render_markdown(record)
    story = []
    lines = md.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("| "):
            block = []
            while i < len(lines) and lines[i].startswith("|"):
                block.append(lines[i])
                i += 1
            rows = []
            for b in block:
                if set(b.replace("|", "").strip()) <= {"-", " "}:
                    continue
                cells = [c.strip().replace("\\|", "|") for c in b.strip().strip("|").split("|")]
                rows.append(cells)
            if rows:
                ncol = max(len(r) for r in rows)
                rows = [r + [""] * (ncol - len(r)) for r in rows]
                data = [[Paragraph(esc(c), styles["cell"]) for c in r] for r in rows]
                table = Table(data, colWidths=[(A4[0] - 90) / ncol] * ncol, repeatRows=1)
                table.setStyle(TableStyle([
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                    ("BACKGROUND", (0, 0), (-1, 0), colors.whitesmoke),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 3),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 3),
                ]))
                story.append(table)
                story.append(Spacer(1, 6))
            continue
        if line.startswith("# "):
            story.append(Paragraph(esc(line[2:]), styles["title"]))
        elif line.startswith("## "):
            story.append(Paragraph(esc(line[3:]), styles["h2"]))
        elif line.startswith("### "):
            story.append(Paragraph(esc(line[4:]), styles["h3"]))
        elif line.startswith("- "):
            text = line[2:]
            if text.startswith("**") and "**" in text[2:]:
                text = text.replace("**", "")
            story.append(Paragraph("• " + esc(text), styles["body"]))
        elif line.strip():
            story.append(Paragraph(esc(line), styles["body"]))
        else:
            story.append(Spacer(1, 3))
        i += 1

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=45, rightMargin=45, topMargin=45, bottomMargin=40,
                            title=f"5단계 사업화 리포트 — {record.tech_name or record.tech_id}")
    doc.build(story)
    return buf.getvalue()
