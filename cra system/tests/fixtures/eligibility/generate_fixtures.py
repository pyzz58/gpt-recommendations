"""Generate pure-synthetic eligibility protocol and medical-record fixtures."""
from __future__ import annotations

from pathlib import Path

from docx import Document

OUTPUT = Path(__file__).resolve().parent / "artifacts"


def _protocol() -> None:
    document = Document()
    document.core_properties.title = (
        "Synthetic eligibility screening protocol — not a clinical protocol"
    )
    document.add_heading("合成方案：筛选期入排标准", level=0)
    document.add_paragraph(
        "PURE SYNTHETIC TRAINING DATA. NOT A CLINICAL PROTOCOL OR PATIENT RECORD."
    )
    document.add_heading("入选标准", level=1)
    document.add_paragraph("I01：年龄≥18岁。")
    document.add_paragraph("I02：病理诊断为非小细胞肺癌。")
    document.add_paragraph(
        "I03：已签署知情同意书，且签署日期不晚于首次研究操作日期。"
    )
    document.add_paragraph("I04：ECOG体能状态评分为0或1。")
    document.add_heading("排除标准", level=1)
    document.add_paragraph("E01：既往接受过EGFR抑制剂治疗。")
    document.add_paragraph("E02：当前处于妊娠期或哺乳期。")
    document.add_paragraph("E03：筛选期左心室射血分数<50%。")
    document.add_paragraph(
        "E04：研究者认为存在其他不适合参加研究的情况。"
    )
    document.add_paragraph(
        "This synthetic protocol validates an anchored deterministic subset "
        "and is not evidence of real-protocol semantic coverage."
    )
    document.save(OUTPUT / "synthetic_eligibility_protocol.docx")


def _record(filename: str, lines: list[str]) -> None:
    (OUTPUT / filename).write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    _protocol()
    _record(
        "synthetic_patient_record.txt",
        [
            "PURE SYNTHETIC PATIENT RECORD — NOT A REAL PATIENT",
            "受试者编号：SYN-ELIG-001",
            "年龄：64岁",
            "病理诊断：非小细胞肺癌",
            "知情同意签署日期：2026-01-02",
            "首次研究操作日期：2026-01-03",
            "ECOG体能状态评分：2",
            "既往治疗：EGFR抑制剂（吉非替尼）",
            "未妊娠，未哺乳",
            "左心室射血分数：56%",
        ],
    )
    _record(
        "synthetic_patient_record_missing_evidence.txt",
        [
            "PURE SYNTHETIC PATIENT RECORD — NOT A REAL PATIENT",
            "受试者编号：SYN-ELIG-002",
            "年龄：52岁",
            "病理诊断：非小细胞肺癌",
            "知情同意签署日期：2026-02-01",
            "首次研究操作日期：2026-02-02",
            "既往治疗：无",
            "妊娠试验：阴性",
        ],
    )


if __name__ == "__main__":
    main()
