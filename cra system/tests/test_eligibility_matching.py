"""Source-grounded eligibility extraction and matching regressions."""
from __future__ import annotations

from cra_app.eligibility.evaluator import evaluate_eligibility
from cra_app.eligibility.extractor import extract_eligibility
from cra_app.providers.ports import ParsedAnchor


def _protocol() -> list[ParsedAnchor]:
    return [
        ParsedAnchor(
            "paragraph",
            "paragraph[1]",
            "入选标准",
            0,
            style={"heading_level": 1},
        ),
        ParsedAnchor("paragraph", "paragraph[2]", "I01：年龄≥18岁。", 1),
        ParsedAnchor(
            "paragraph",
            "paragraph[3]",
            "I02：病理诊断为非小细胞肺癌。",
            2,
        ),
        ParsedAnchor(
            "paragraph",
            "paragraph[4]",
            "I03：已签署知情同意书，且签署日期不晚于首次研究操作日期。",
            3,
        ),
        ParsedAnchor(
            "paragraph",
            "paragraph[5]",
            "I04：ECOG体能状态评分为0或1。",
            4,
        ),
        ParsedAnchor(
            "paragraph",
            "paragraph[6]",
            "排除标准",
            5,
            style={"heading_level": 1},
        ),
        ParsedAnchor(
            "paragraph",
            "paragraph[7]",
            "E01：既往接受过EGFR抑制剂治疗。",
            6,
        ),
        ParsedAnchor(
            "paragraph",
            "paragraph[8]",
            "E02：当前处于妊娠期或哺乳期。",
            7,
        ),
        ParsedAnchor(
            "paragraph",
            "paragraph[9]",
            "E03：筛选期左心室射血分数<50%。",
            8,
        ),
        ParsedAnchor(
            "paragraph",
            "paragraph[10]",
            "E04：研究者认为存在其他不适合参加研究的情况。",
            9,
        ),
    ]


def _record() -> list[ParsedAnchor]:
    lines = [
        "SYNTHETIC CLINICAL RECORD — NOT A REAL PATIENT",
        "年龄：64岁",
        "病理诊断：非小细胞肺癌",
        "知情同意签署日期：2026-01-02",
        "首次研究操作日期：2026-01-03",
        "ECOG体能状态评分：2",
        "既往治疗：EGFR抑制剂（吉非替尼）",
        "未妊娠，未哺乳",
        "左心室射血分数：56%",
    ]
    return [
        ParsedAnchor("plain_text", f"line[{index}]", text, index - 1)
        for index, text in enumerate(lines, start=1)
    ]


def test_protocol_extracts_explicit_inclusion_and_exclusion_with_sources():
    extracted = extract_eligibility(_protocol())
    assert [(item.criterion_key, item.kind) for item in extracted.criteria] == [
        ("I01", "inclusion"),
        ("I02", "inclusion"),
        ("I03", "inclusion"),
        ("I04", "inclusion"),
        ("E01", "exclusion"),
        ("E02", "exclusion"),
        ("E03", "exclusion"),
        ("E04", "exclusion"),
    ]
    assert extracted.criteria[0].strategy == "numeric"
    assert extracted.criteria[0].operator == "gte"
    assert extracted.criteria[0].expected_value == 18
    assert extracted.criteria[0].unit == "岁"
    assert extracted.criteria[2].strategy == "consent_timing"
    assert extracted.criteria[3].expected_values == ["0", "1"]
    assert extracted.criteria[4].expected_value == "EGFR抑制剂"
    assert extracted.criteria[6].unit == "%"
    assert extracted.criteria[7].parser_status == "manual_review"
    assert extracted.criteria[7].source_locator == "paragraph[10]"
    assert any(
        warning["code"] == "manual_review_criteria"
        for warning in extracted.warnings
    )


def test_each_supported_criterion_has_outcome_reason_and_exact_record_quote():
    extracted = extract_eligibility(_protocol())
    evaluated = evaluate_eligibility(extracted.criteria, _record())
    by_key = {item.criterion.criterion_key: item for item in evaluated.results}

    assert by_key["I01"].outcome == "met"
    assert "64 岁" in by_key["I01"].reason_text
    assert by_key["I01"].evidence[0].quote == "年龄：64岁"

    assert by_key["I02"].outcome == "met"
    assert by_key["I02"].evidence[0].quote == "病理诊断：非小细胞肺癌"

    assert by_key["I03"].outcome == "met"
    assert {item.extracted_value for item in by_key["I03"].evidence} == {
        "2026-01-02",
        "2026-01-03",
    }

    assert by_key["I04"].outcome == "not_met"
    assert by_key["I04"].reason_code == "list_value_not_met"
    assert by_key["I04"].evidence[0].extracted_value == "2"

    assert by_key["E01"].outcome == "met"
    assert by_key["E01"].evidence[0].quote == "既往治疗：EGFR抑制剂（吉非替尼）"

    assert by_key["E02"].outcome == "not_met"
    assert by_key["E02"].reason_code == "pregnancy_or_lactation_absent"

    assert by_key["E03"].outcome == "not_met"
    assert by_key["E03"].evidence[0].extracted_value == "56 %"

    assert by_key["E04"].outcome == "manual_review"
    assert by_key["E04"].evidence == []
    assert evaluated.summary_status == "not_met_candidate"
    assert evaluated.automatic_completion_allowed is False


def test_missing_record_field_is_not_found_not_not_met():
    protocol = [
        ParsedAnchor(
            "paragraph",
            "p1",
            "入选标准",
            0,
            style={"heading_level": 1},
        ),
        ParsedAnchor("paragraph", "p2", "I01：年龄≥18岁。", 1),
    ]
    criteria = extract_eligibility(protocol).criteria
    evaluated = evaluate_eligibility(
        criteria,
        [ParsedAnchor("plain_text", "line[1]", "病理诊断：非小细胞肺癌", 0)],
    )
    result = evaluated.results[0]
    assert result.outcome == "not_found"
    assert result.reason_code == "evidence_not_found"
    assert "未找到不等于病历中不存在" in result.reason_text
    assert evaluated.summary_status == "evidence_gap"


def test_unit_mismatch_and_conflicting_values_remain_review_items():
    protocol = [
        ParsedAnchor(
            "paragraph",
            "p1",
            "入选标准",
            0,
            style={"heading_level": 1},
        ),
        ParsedAnchor(
            "paragraph",
            "p2",
            "I01：左心室射血分数≥50%。",
            1,
        ),
    ]
    criteria = extract_eligibility(protocol).criteria
    unit_mismatch = evaluate_eligibility(
        criteria,
        [ParsedAnchor("plain_text", "line[1]", "左心室射血分数：56", 0)],
    ).results[0]
    assert unit_mismatch.outcome == "needs_review"
    assert unit_mismatch.reason_code == "unit_missing_or_mismatch"

    conflicting = evaluate_eligibility(
        criteria,
        [
            ParsedAnchor("plain_text", "line[1]", "左心室射血分数：56%", 0),
            ParsedAnchor("plain_text", "line[2]", "左心室射血分数：49%", 1),
        ],
    ).results[0]
    assert conflicting.outcome == "needs_review"
    assert conflicting.reason_code == "conflicting_values"
    assert len(conflicting.evidence) == 2


def test_consent_date_after_first_activity_is_explicit_non_match():
    extracted = extract_eligibility(_protocol())
    criterion = next(
        item for item in extracted.criteria if item.criterion_key == "I03"
    )
    evaluated = evaluate_eligibility(
        [criterion],
        [
            ParsedAnchor(
                "plain_text",
                "line[1]",
                "知情同意签署日期：2026-01-04",
                0,
            ),
            ParsedAnchor(
                "plain_text",
                "line[2]",
                "首次研究操作日期：2026-01-03",
                1,
            ),
        ],
    )
    result = evaluated.results[0]
    assert result.outcome == "not_met"
    assert result.reason_code == "consent_after_first_activity"
    assert "晚于首次研究操作日期" in result.reason_text
