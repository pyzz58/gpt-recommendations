"""Source-grounded comparison of confirmed eligibility criteria to record text.

The evaluator is deliberately conservative. It can prove an exact numeric,
boolean or text match from an identified source anchor, and it distinguishes
missing evidence from contradictory/ambiguous evidence. Unsupported prose is
never promoted to a negative or positive clinical conclusion.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Iterable, Sequence

from cra_app.eligibility.contracts import (
    CriterionDefinition,
    CriterionEvaluation,
    EligibilityEvaluation,
    EvidenceReference,
)
from cra_app.providers.ports import ParsedAnchor

PROVIDER_NAME = "deterministic-eligibility-evaluator"
PROVIDER_VERSION = "1"

_DATE = re.compile(
    r"(?<!\d)(?P<year>(?:19|20)\d{2})[-/.年](?P<month>\d{1,2})[-/.月](?P<day>\d{1,2})日?"
)
_NUMBER_WITH_UNIT = re.compile(
    r"(?P<number>[-+]?\d+(?:\.\d+)?)\s*"
    r"(?P<unit>%|％|岁|周岁|mmHg|kPa|mg/dL|mg/dl|g/L|g/l|U/L|U/l|"
    r"μmol/L|umol/L|mL/min/1\.73m2|mL/min|kg/m2|kg/m²|次/分|mm|cm|分)?",
    re.IGNORECASE,
)
_ECOG_VALUE = re.compile(r"(?P<value>[0-5])(?:\s*(?:分|级))?")
_CONSENT_TOKENS = ("知情同意", "签署日期", "consent")
_FIRST_ACTIVITY_TOKENS = (
    "首次研究操作",
    "首次研究用药",
    "首次给药",
    "首次研究访视",
    "首次剂量",
    "first study activity",
    "first study procedure",
    "first dose",
)
_PREGNANCY_POSITIVE = (
    "妊娠试验阳性",
    "妊娠阳性",
    "已怀孕",
    "确认怀孕",
    "处于妊娠期",
    "正在哺乳",
    "哺乳期",
    "pregnant: yes",
    "pregnant",
    "lactating",
)
_PREGNANCY_NEGATIVE = (
    "妊娠试验阴性",
    "妊娠阴性",
    "未妊娠",
    "非妊娠",
    "未怀孕",
    "无怀孕",
    "未哺乳",
    "非哺乳",
    "不哺乳",
    "not pregnant",
    "not lactating",
    "pregnant: no",
    "negative",
    "阴性",
)
_PRIOR_NEGATIVE = (
    "未接受过",
    "未使用过",
    "未用过",
    "既往治疗：无",
    "既往治疗:无",
    "既往用药：无",
    "既往用药:无",
    "无既往",
    "否认",
    "none",
    "no prior",
)
_CONSENT_NEGATIVE = ("未签署", "未取得", "拒绝签署", "not signed", "unsigned")
_CONSENT_POSITIVE = ("已签署", "签署了", "签署知情同意", "signed")


@dataclass(frozen=True)
class _ParsedValue:
    value: Decimal
    unit: str | None
    evidence: EvidenceReference


def _normalise(value: str) -> str:
    return re.sub(
        r"\s+", " ", unicodedata.normalize("NFKC", value)
    ).strip()


def _compact(value: str) -> str:
    return re.sub(r"[\s，,：:；;（）()]+", "", _normalise(value)).casefold()


def _normalise_unit(value: str | None) -> str | None:
    if not value:
        return None
    normal = _normalise(value).casefold().replace(" ", "")
    normal = normal.replace("％", "%").replace("周岁", "岁")
    return normal


def _locator(anchor: ParsedAnchor) -> str:
    if anchor.page_number is not None:
        return f"第 {anchor.page_number} 页 · {anchor.logical_node_id}"
    return anchor.logical_node_id


def _evidence(
    anchor: ParsedAnchor,
    *,
    extracted_value: str | None = None,
    extraction_note: str | None = None,
) -> EvidenceReference:
    return EvidenceReference(
        anchor_key=anchor.logical_node_id,
        quote=anchor.text,
        locator=_locator(anchor),
        page_number=anchor.page_number,
        bbox=anchor.bbox,
        section_path=list(anchor.section_path),
        extracted_value=extracted_value,
        extraction_note=extraction_note,
    )


def _dedupe_evidence(items: Iterable[EvidenceReference]) -> list[EvidenceReference]:
    result: list[EvidenceReference] = []
    seen: set[tuple[str, str | None]] = set()
    for item in items:
        key = (item.anchor_key, item.extracted_value)
        if key not in seen:
            seen.add(key)
            result.append(item)
    return result


def _related(
    anchors: Sequence[ParsedAnchor], aliases: Sequence[str]
) -> list[ParsedAnchor]:
    needles = [_compact(alias) for alias in aliases if _compact(alias)]
    return [
        anchor
        for anchor in anchors
        if any(needle in _compact(anchor.text) for needle in needles)
    ]


def _parse_date(anchor: ParsedAnchor) -> date | None:
    match = _DATE.search(_normalise(anchor.text))
    if not match:
        return None
    try:
        return date(
            int(match.group("year")),
            int(match.group("month")),
            int(match.group("day")),
        )
    except ValueError:
        return None


def _value_after_alias(
    anchor: ParsedAnchor, aliases: Sequence[str]
) -> tuple[Decimal | None, str | None, str]:
    text = _normalise(anchor.text)
    lowered = text.casefold()
    for alias in sorted(aliases, key=len, reverse=True):
        needle = _normalise(alias).casefold()
        if not needle:
            continue
        position = lowered.find(needle)
        if position < 0:
            continue
        tail = text[position + len(needle) :]
        match = _NUMBER_WITH_UNIT.search(tail)
        if match:
            raw_value = match.group("number")
            unit = _normalise_unit(match.group("unit"))
            return Decimal(raw_value), unit, raw_value
    return None, None, ""


def _compare(value: Decimal, operator: str, expected: Decimal) -> bool:
    if operator == "gte":
        return value >= expected
    if operator == "gt":
        return value > expected
    if operator == "lte":
        return value <= expected
    if operator == "lt":
        return value < expected
    if operator == "eq":
        return value == expected
    raise ValueError(f"unsupported numeric operator: {operator}")


def _result(
    criterion: CriterionDefinition,
    outcome: str,
    reason_code: str,
    reason_text: str,
    evidence: Iterable[EvidenceReference] = (),
) -> CriterionEvaluation:
    return CriterionEvaluation(
        criterion=criterion,
        outcome=outcome,  # type: ignore[arg-type]
        reason_code=reason_code,
        reason_text=reason_text,
        evidence=_dedupe_evidence(evidence),
    )


def _not_found(
    criterion: CriterionDefinition, label: str
) -> CriterionEvaluation:
    return _result(
        criterion,
        "not_found",
        "evidence_not_found",
        (
            f"在本次已成功解析的病历内容中未找到“{label}”相关记录。"
            "未找到不等于病历中不存在，可能是未记载、未上传或当前解析范围不含该信息。"
        ),
    )


def _evaluate_numeric(
    criterion: CriterionDefinition, anchors: Sequence[ParsedAnchor]
) -> CriterionEvaluation:
    if criterion.expected_value is None or criterion.operator is None:
        return _result(
            criterion,
            "needs_review",
            "incomplete_numeric_rule",
            "数值标准缺少阈值或比较运算符，不能自动比较。",
        )
    label = criterion.field_label or (criterion.aliases[0] if criterion.aliases else "指标")
    related = _related(anchors, criterion.aliases or [label])
    if not related:
        return _not_found(criterion, label)
    expected_unit = _normalise_unit(criterion.unit)
    parsed: list[_ParsedValue] = []
    unparsed: list[EvidenceReference] = []
    unit_problems: list[EvidenceReference] = []
    for anchor in related:
        value, unit, raw = _value_after_alias(anchor, criterion.aliases or [label])
        if value is None:
            unparsed.append(
                _evidence(
                    anchor,
                    extraction_note="找到相关字段，但未能可靠提取数值。",
                )
            )
            continue
        if expected_unit:
            if unit is None:
                unit_problems.append(
                    _evidence(
                        anchor,
                        extracted_value=raw,
                        extraction_note=f"病历未写单位；标准单位为“{criterion.unit}”。",
                    )
                )
                continue
            if unit != expected_unit:
                unit_problems.append(
                    _evidence(
                        anchor,
                        extracted_value=f"{raw} {unit}",
                        extraction_note=(
                            f"病历单位“{unit}”与标准单位“{expected_unit}”不一致；"
                            "当前不自动换算。"
                        ),
                    )
                )
                continue
        parsed.append(
            _ParsedValue(
                value=value,
                unit=unit,
                evidence=_evidence(
                    anchor,
                    extracted_value=f"{raw}{(' ' + unit) if unit else ''}",
                ),
            )
        )
    if unit_problems:
        return _result(
            criterion,
            "needs_review",
            "unit_missing_or_mismatch",
            (
                f"找到“{label}”相关记录，但单位缺失或与标准单位"
                f"“{criterion.unit}”不一致。系统不会在未确认换算规则时自动比较。"
            ),
            unit_problems,
        )
    if not parsed:
        return _result(
            criterion,
            "needs_review",
            "value_not_parseable",
            f"找到“{label}”相关记录，但无法可靠解析数值，需人工查看原文。",
            unparsed,
        )
    distinct = {item.value for item in parsed}
    if len(distinct) > 1:
        return _result(
            criterion,
            "needs_review",
            "conflicting_values",
            (
                f"病历中“{label}”出现多个不同数值："
                + "、".join(str(item.value) for item in parsed)
                + "。需人工确认采用哪一条来源。"
            ),
            [item.evidence for item in parsed],
        )
    value = parsed[0].value
    try:
        expected = Decimal(str(criterion.expected_value))
        passed = _compare(value, criterion.operator, expected)
    except (InvalidOperation, ValueError):
        return _result(
            criterion,
            "needs_review",
            "invalid_numeric_rule",
            "数值标准或病历值无法可靠比较，需人工核查。",
            [item.evidence for item in parsed],
        )
    symbol = {
        "gte": "≥",
        "gt": ">",
        "lte": "≤",
        "lt": "<",
        "eq": "=",
    }.get(criterion.operator, criterion.operator)
    threshold = str(criterion.expected_value)
    unit_text = f" {criterion.unit}" if criterion.unit else ""
    if passed:
        return _result(
            criterion,
            "met",
            "numeric_threshold_met",
            (
                f"病历原文显示“{label}”为 {value}{(' ' + parsed[0].unit) if parsed[0].unit else ''}，"
                f"满足“{symbol}{threshold}{unit_text}”的来源可读标准。"
            ),
            [item.evidence for item in parsed],
        )
    return _result(
        criterion,
        "not_met",
        "numeric_threshold_not_met",
        (
            f"病历原文显示“{label}”为 {value}{(' ' + parsed[0].unit) if parsed[0].unit else ''}，"
            f"不满足“{symbol}{threshold}{unit_text}”的来源可读标准。"
        ),
        [item.evidence for item in parsed],
    )


def _evaluate_list(
    criterion: CriterionDefinition, anchors: Sequence[ParsedAnchor]
) -> CriterionEvaluation:
    label = criterion.field_label or "列表指标"
    related = _related(anchors, criterion.aliases or [label])
    if not related:
        return _not_found(criterion, label)
    values: list[tuple[str, EvidenceReference]] = []
    for anchor in related:
        text = _normalise(anchor.text)
        lowered = text.casefold()
        position = -1
        for alias in sorted(criterion.aliases or [label], key=len, reverse=True):
            position = lowered.find(_normalise(alias).casefold())
            if position >= 0:
                break
        tail = text[position + len(_normalise(alias)) :] if position >= 0 else text
        match = _ECOG_VALUE.search(tail)
        if match:
            value = match.group("value")
            values.append(
                (
                    value,
                    _evidence(anchor, extracted_value=value, extraction_note="明确记载的评分值。"),
                )
            )
    if not values:
        return _result(
            criterion,
            "needs_review",
            "value_not_parseable",
            f"找到“{label}”相关记录，但无法可靠提取评分值。",
            [_evidence(anchor, extraction_note="字段相关，但未解析出明确评分。") for anchor in related],
        )
    unique = list(dict.fromkeys(item[0] for item in values))
    if len(unique) > 1:
        return _result(
            criterion,
            "needs_review",
            "conflicting_values",
            f"病历中“{label}”出现多个评分：{'、'.join(unique)}，需人工确认。",
            [item[1] for item in values],
        )
    actual = unique[0]
    accepted = criterion.expected_values
    if actual in accepted:
        return _result(
            criterion,
            "met",
            "list_value_met",
            f"病历明确记载“{label}”为 {actual}，属于标准列出的 {('、'.join(accepted))}。",
            [item[1] for item in values],
        )
    return _result(
        criterion,
        "not_met",
        "list_value_not_met",
        f"病历明确记载“{label}”为 {actual}，不在标准列出的 {('、'.join(accepted))} 中。",
        [item[1] for item in values],
    )


def _evaluate_diagnosis(
    criterion: CriterionDefinition, anchors: Sequence[ParsedAnchor]
) -> CriterionEvaluation:
    label = criterion.field_label or "诊断"
    related = _related(anchors, criterion.aliases or [label])
    if not related:
        return _not_found(criterion, label)
    expected = _compact(str(criterion.expected_value or ""))
    if not expected:
        return _result(
            criterion,
            "needs_review",
            "incomplete_text_rule",
            "诊断标准缺少可比较的目标文字，需人工核查。",
        )
    matches = [anchor for anchor in related if expected in _compact(anchor.text)]
    if matches:
        return _result(
            criterion,
            "met",
            "diagnosis_text_matched",
            f"病历原文直接出现标准目标文字“{criterion.expected_value}”，与该条诊断要求相符。",
            [_evidence(anchor, extracted_value=str(criterion.expected_value)) for anchor in matches],
        )
    explicit_negative = [
        anchor
        for anchor in related
        if any(token in _compact(anchor.text) for token in ("无", "未见", "未诊断", "排除"))
        and any(token in _compact(anchor.text) for token in (_compact(str(criterion.expected_value)), "该诊断"))
    ]
    if explicit_negative:
        return _result(
            criterion,
            "not_met",
            "diagnosis_explicitly_negated",
            f"病历明确否定或排除“{criterion.expected_value}”。",
            [_evidence(anchor) for anchor in explicit_negative],
        )
    return _result(
        criterion,
        "needs_review",
        "diagnosis_requires_semantic_review",
        (
            "找到病历诊断相关记录，但未直接出现标准文字"
            f"“{criterion.expected_value}”。当前未启用医学语义模型，"
            "不能据此自动判断同义词或上下位诊断，请人工查看原文。"
        ),
        [_evidence(anchor) for anchor in related],
    )


def _evaluate_prior_therapy(
    criterion: CriterionDefinition, anchors: Sequence[ParsedAnchor]
) -> CriterionEvaluation:
    label = criterion.field_label or "既往治疗"
    related = _related(anchors, criterion.aliases or [label])
    if not related:
        return _not_found(criterion, label)
    expected = _compact(str(criterion.expected_value or ""))
    if not expected:
        return _result(
            criterion,
            "needs_review",
            "incomplete_text_rule",
            "既往治疗标准缺少可比较的目标治疗文字，需人工核查。",
        )
    matches: list[ParsedAnchor] = []
    negated: list[ParsedAnchor] = []
    for anchor in related:
        compact = _compact(anchor.text)
        has_expected = expected in compact
        has_negative = any(_compact(token) in compact for token in _PRIOR_NEGATIVE)
        if has_expected and not has_negative:
            matches.append(anchor)
        elif has_negative:
            negated.append(anchor)
    if matches:
        return _result(
            criterion,
            "met",
            "prior_therapy_matched",
            f"病历原文明确提到既往治疗“{criterion.expected_value}”。",
            [_evidence(anchor, extracted_value=str(criterion.expected_value)) for anchor in matches],
        )
    if negated:
        return _result(
            criterion,
            "not_met",
            "prior_therapy_explicitly_absent",
            f"病历明确记载无或未接受“{criterion.expected_value}”相关既往治疗。",
            [_evidence(anchor, extracted_value="无/未接受") for anchor in negated],
        )
    return _result(
        criterion,
        "needs_review",
        "prior_therapy_ambiguous",
        (
            "找到既往治疗相关记录，但既未直接出现"
            f"“{criterion.expected_value}”，也没有明确的“无/未接受”记录，需人工核实。"
        ),
        [_evidence(anchor) for anchor in related],
    )


def _evaluate_pregnancy(
    criterion: CriterionDefinition, anchors: Sequence[ParsedAnchor]
) -> CriterionEvaluation:
    label = criterion.field_label or "妊娠或哺乳状态"
    related = _related(anchors, criterion.aliases or [label])
    if not related:
        return _not_found(criterion, label)
    positive: list[ParsedAnchor] = []
    negative: list[ParsedAnchor] = []
    for anchor in related:
        compact = _compact(anchor.text)
        if any(_compact(token) in compact for token in _PREGNANCY_NEGATIVE):
            negative.append(anchor)
        elif any(_compact(token) in compact for token in _PREGNANCY_POSITIVE):
            positive.append(anchor)
    if positive and negative:
        return _result(
            criterion,
            "needs_review",
            "conflicting_values",
            "病历同时出现妊娠/哺乳的肯定与否定记录，需人工确认。",
            [_evidence(anchor) for anchor in [*positive, *negative]],
        )
    if positive:
        return _result(
            criterion,
            "met",
            "pregnancy_or_lactation_present",
            "病历原文明确记载妊娠或哺乳状态为阳性/存在。",
            [_evidence(anchor, extracted_value="阳性/存在") for anchor in positive],
        )
    if negative:
        return _result(
            criterion,
            "not_met",
            "pregnancy_or_lactation_absent",
            "病历原文明确记载未妊娠且未见哺乳状态为阳性。",
            [_evidence(anchor, extracted_value="阴性/不存在") for anchor in negative],
        )
    return _result(
        criterion,
        "needs_review",
        "status_not_parseable",
        "找到妊娠或哺乳相关记录，但无法判断是肯定还是否定。",
        [_evidence(anchor) for anchor in related],
    )


def _date_anchors(
    anchors: Sequence[ParsedAnchor], tokens: Sequence[str]
) -> tuple[list[tuple[date, ParsedAnchor]], list[ParsedAnchor]]:
    parsed: list[tuple[date, ParsedAnchor]] = []
    related_without_date: list[ParsedAnchor] = []
    compact_tokens = [_compact(token) for token in tokens]
    for anchor in anchors:
        compact = _compact(anchor.text)
        if not any(token in compact for token in compact_tokens):
            continue
        value = _parse_date(anchor)
        if value is None:
            related_without_date.append(anchor)
        else:
            parsed.append((value, anchor))
    return parsed, related_without_date


def _evaluate_consent_timing(
    criterion: CriterionDefinition, anchors: Sequence[ParsedAnchor]
) -> CriterionEvaluation:
    consent_dates, consent_text = _date_anchors(anchors, _CONSENT_TOKENS)
    activity_dates, activity_text = _date_anchors(anchors, _FIRST_ACTIVITY_TOKENS)
    if not consent_dates:
        if consent_text:
            return _result(
                criterion,
                "needs_review",
                "consent_date_not_parseable",
                "找到知情同意相关记录，但无法解析明确签署日期。",
                [_evidence(anchor, extraction_note="未解析出日期。") for anchor in consent_text],
            )
        return _not_found(criterion, "知情同意签署日期")
    if not activity_dates:
        if activity_text:
            return _result(
                criterion,
                "needs_review",
                "first_activity_date_not_parseable",
                "找到首次研究操作相关记录，但无法解析明确日期。",
                [_evidence(anchor, extraction_note="未解析出日期。") for anchor in activity_text],
            )
        return _not_found(criterion, "首次研究操作日期")
    consent_values = {value for value, _ in consent_dates}
    activity_values = {value for value, _ in activity_dates}
    if len(consent_values) > 1 or len(activity_values) > 1:
        return _result(
            criterion,
            "needs_review",
            "conflicting_dates",
            "病历中出现多个不同的知情同意日期或首次研究操作日期，需人工确认采用哪条来源。",
            [
                _evidence(anchor, extracted_value=value.isoformat())
                for value, anchor in [*consent_dates, *activity_dates]
            ],
        )
    consent_on = next(iter(consent_values))
    first_activity_on = next(iter(activity_values))
    evidence = [
        *[
            _evidence(anchor, extracted_value=value.isoformat())
            for value, anchor in consent_dates
        ],
        *[
            _evidence(anchor, extracted_value=value.isoformat())
            for value, anchor in activity_dates
        ],
    ]
    if consent_on <= first_activity_on:
        return _result(
            criterion,
            "met",
            "consent_before_first_activity",
            (
                f"病历记载知情同意签署日期 {consent_on.isoformat()}，"
                f"首次研究操作日期 {first_activity_on.isoformat()}，签署不晚于首次操作。"
            ),
            evidence,
        )
    return _result(
        criterion,
        "not_met",
        "consent_after_first_activity",
        (
            f"病历记载知情同意签署日期 {consent_on.isoformat()}，"
            f"晚于首次研究操作日期 {first_activity_on.isoformat()}，不满足该条。"
        ),
        evidence,
    )


def _evaluate_consent_signed(
    criterion: CriterionDefinition, anchors: Sequence[ParsedAnchor]
) -> CriterionEvaluation:
    related = _related(anchors, criterion.aliases or ["知情同意"])
    if not related:
        return _not_found(criterion, "知情同意签署状态")
    negative = [
        anchor
        for anchor in related
        if any(_compact(token) in _compact(anchor.text) for token in _CONSENT_NEGATIVE)
    ]
    if negative:
        return _result(
            criterion,
            "not_met",
            "consent_explicitly_not_signed",
            "病历明确记载未签署或拒绝签署知情同意书。",
            [_evidence(anchor, extracted_value="未签署") for anchor in negative],
        )
    positive = [
        anchor
        for anchor in related
        if any(_compact(token) in _compact(anchor.text) for token in _CONSENT_POSITIVE)
    ]
    if positive:
        return _result(
            criterion,
            "met",
            "consent_signed",
            "病历原文明确记载已签署或已取得知情同意。",
            [_evidence(anchor, extracted_value="已签署") for anchor in positive],
        )
    return _result(
        criterion,
        "needs_review",
        "consent_status_not_parseable",
        "找到知情同意相关记录，但无法判断是否已签署。",
        [_evidence(anchor) for anchor in related],
    )


def evaluate_criterion(
    criterion: CriterionDefinition, anchors: Sequence[ParsedAnchor]
) -> CriterionEvaluation:
    if criterion.strategy == "manual" or criterion.parser_status != "ready":
        return _result(
            criterion,
            "manual_review",
            "model_unavailable_or_unsupported",
            criterion.parser_note
            or (
                "该条自由文本入排标准未结构化；当前模型未启用，"
                "不能自动生成符合或不符合结论，请人工核查原始病历。"
            ),
        )
    if criterion.strategy == "numeric":
        return _evaluate_numeric(criterion, anchors)
    if criterion.strategy == "list":
        return _evaluate_list(criterion, anchors)
    if criterion.strategy == "diagnosis":
        return _evaluate_diagnosis(criterion, anchors)
    if criterion.strategy == "prior_therapy":
        return _evaluate_prior_therapy(criterion, anchors)
    if criterion.strategy == "pregnancy_or_lactation":
        return _evaluate_pregnancy(criterion, anchors)
    if criterion.strategy == "consent_timing":
        return _evaluate_consent_timing(criterion, anchors)
    if criterion.strategy == "consent_signed":
        return _evaluate_consent_signed(criterion, anchors)
    return _result(
        criterion,
        "manual_review",
        "unsupported_strategy",
        "当前没有可用的确定性匹配策略，需人工核查。",
    )


def _summary(
    results: Sequence[CriterionEvaluation],
) -> tuple[str, str, dict[str, int]]:
    counts: dict[str, int] = {}
    for result in results:
        counts[result.outcome] = counts.get(result.outcome, 0) + 1
    inclusion_failed = any(
        result.criterion.kind == "inclusion" and result.outcome == "not_met"
        for result in results
    )
    exclusion_triggered = any(
        result.criterion.kind == "exclusion" and result.outcome == "met"
        for result in results
    )
    unresolved = [
        result
        for result in results
        if result.outcome in {"not_found", "needs_review", "manual_review"}
    ]
    if inclusion_failed or exclusion_triggered:
        reasons = []
        if inclusion_failed:
            reasons.append("病历明确不满足至少一条入选标准")
        if exclusion_triggered:
            reasons.append("至少一条排除标准被病历明确触发")
        return (
            "not_met_candidate",
            "自动核对发现不符合入排的候选证据："
            + "；".join(reasons)
            + "。这是逐条证据结果，不是最终入组决定，需 CRA 核实。",
            counts,
        )
    if unresolved:
        return (
            "evidence_gap",
            (
                f"已自动核对 {len(results) - len(unresolved)} 条；"
                f"仍有 {len(unresolved)} 条为未找到、需核实或当前无法自动核查。"
                "现有病历证据不足以汇总判断。"
            ),
            counts,
        )
    return (
        "supported_criteria_met",
        (
            "本次已结构化的全部入排条目均有来源依据并得到支持："
            "入选标准均满足，排除标准均未触发。仍需 CRA 结合完整病历确认。"
        ),
        counts,
    )


def evaluate_eligibility(
    criteria: Sequence[CriterionDefinition],
    anchors: Sequence[ParsedAnchor],
) -> EligibilityEvaluation:
    results = [evaluate_criterion(item, anchors) for item in criteria]
    status, text, counts = _summary(results)
    return EligibilityEvaluation(
        provider_name=PROVIDER_NAME,
        provider_version=PROVIDER_VERSION,
        summary_status=status,
        summary_text=text,
        counts=counts,
        results=results,
    )
