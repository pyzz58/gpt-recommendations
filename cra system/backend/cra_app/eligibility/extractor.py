"""Deterministic extraction for explicitly headed/numbered eligibility criteria.

This provider understands source-marked inclusion/exclusion sections and a
documented subset of common atomic criteria. It never claims to understand
free-form clinical prose: unsupported criteria are preserved verbatim for
manual review.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Iterable

from cra_app.eligibility.contracts import (
    CriterionDefinition,
    CriterionKind,
)
from cra_app.providers.ports import ParsedAnchor

PROVIDER_NAME = "anchored-eligibility-subset"
PROVIDER_VERSION = "1"

_INCLUSION_HEADING = re.compile(
    r"(?:入选|纳入|受试者入选|inclusion)\s*(?:标准|criteria)",
    re.IGNORECASE,
)
_EXCLUSION_HEADING = re.compile(
    r"(?:排除|exclusion)\s*(?:标准|条件|criteria)",
    re.IGNORECASE,
)
_KEYED_CRITERION = re.compile(
    r"^\s*(?P<prefix>(?:IN|I|EX|E|入选|纳入|排除)\s*[-_.]?\s*\d+)"
    r"\s*[:：.、-]?\s*(?P<body>.+?)\s*$",
    re.IGNORECASE,
)
_NUMBERED_CRITERION = re.compile(
    r"^\s*(?P<number>\d+)\s*[\.、\)）:：]\s*(?P<body>.+?)\s*$"
)
_BULLETED_CRITERION = re.compile(
    r"^\s*(?:[-*•·]|\(\d+\)|（\d+）)\s*(?P<body>.+?)\s*$"
)
_OP = r"(?:≥|>=|大于等于|不低于|至少|>|大于|≤|<=|小于等于|不超过|不高于|<|小于|=|等于)"
_NUM = r"[-+]?\d+(?:\.\d+)?"
_UNIT = r"(?:%|％|岁|周岁|mmHg|kPa|mg/dL|mg/dl|g/L|g/l|U/L|U/l|μmol/L|umol/L|mL/min/1\.73m2|mL/min|kg/m2|kg/m²|次/分|mm|cm|分)?"
_NUMERIC = re.compile(
    rf"(?P<label>[^，。；;,:：]{{1,48}}?)\s*(?P<op>{_OP})"
    rf"\s*(?P<number>{_NUM})\s*(?P<unit>{_UNIT})",
    re.IGNORECASE,
)
_CONSENT_TIMING = re.compile(
    r"(?:知情同意|知情同意书|consent).*(?:首次(?:研究操作|研究用药|给药|研究访视|剂量)|"
    r"first\s+(?:study\s+)?(?:activity|procedure|dose))|"
    r"(?:首次(?:研究操作|研究用药|给药|研究访视|剂量)|first\s+(?:study\s+)?(?:activity|procedure|dose)).*"
    r"(?:知情同意|知情同意书|consent)",
    re.IGNORECASE,
)
_CONSENT_SIGNED = re.compile(
    r"(?:签署|获得|已签署|已取得).*(?:知情同意书?)", re.IGNORECASE
)
_DIAGNOSIS = re.compile(
    r"(?:病理(?:学)?(?:确诊|诊断)|组织学(?:确诊|诊断)|确诊为|明确诊断为|诊断为)"
    r"\s*(?:为|是)?\s*[“\"']?(?P<expected>[^，。；;“\"']+)",
    re.IGNORECASE,
)
_PRIOR_THERAPY = re.compile(
    r"既往(?:接受过|使用过|曾接受过|用过)\s*"
    r"(?P<expected>[^，。；;]+?)(?:治疗|用药|药物)?(?=[，。；;]|$)",
    re.IGNORECASE,
)
_ECOG = re.compile(
    r"(?:ECOG(?:\s*体能状态)?(?:评分)?|体能状态评分)[^0-9]{0,12}"
    r"(?P<values>\d(?:\s*(?:或|、|-|–|至)\s*\d)*)",
    re.IGNORECASE,
)

ALIASES_BY_LABEL = {
    "年龄": ["年龄", "age", "岁"],
    "左心室射血分数": ["左心室射血分数", "左室射血分数", "lvef"],
    "bmi": ["bmi", "体重指数"],
    "体重指数": ["bmi", "体重指数"],
    "egfr": ["egfr", "估算肾小球滤过率", "肾小球滤过率"],
    "肾小球滤过率": ["egfr", "估算肾小球滤过率", "肾小球滤过率"],
    "alt": ["alt", "谷丙转氨酶", "丙氨酸氨基转移酶"],
    "谷丙转氨酶": ["alt", "谷丙转氨酶", "丙氨酸氨基转移酶"],
    "hba1c": ["hba1c", "糖化血红蛋白"],
    "糖化血红蛋白": ["hba1c", "糖化血红蛋白"],
    "血小板": ["血小板", "platelet", "plt"],
}


@dataclass(frozen=True)
class ExtractedEligibility:
    criteria: tuple[CriterionDefinition, ...]
    warnings: tuple[dict[str, object], ...]


def _normalise(value: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", value)).strip()


def _compact(value: str) -> str:
    return re.sub(r"\s+", "", _normalise(value)).casefold()


def _locator(anchor: ParsedAnchor) -> str:
    if anchor.page_number is not None:
        return f"第 {anchor.page_number} 页 · {anchor.logical_node_id}"
    return anchor.logical_node_id


def _heading_kind(text: str) -> CriterionKind | None:
    normal = _normalise(text)
    if _EXCLUSION_HEADING.search(normal) and not _INCLUSION_HEADING.search(normal):
        return "exclusion"
    if _INCLUSION_HEADING.search(normal) and not _EXCLUSION_HEADING.search(normal):
        return "inclusion"
    return None


def _canonical_key(prefix: str, kind: CriterionKind, sequence: int) -> str:
    raw = _compact(prefix)
    digits = "".join(character for character in raw if character.isdigit())
    if digits:
        number = int(digits)
        letter = "E" if kind == "exclusion" else "I"
        if raw.startswith("ex") or raw.startswith("排除"):
            letter = "E"
        elif raw.startswith("in") or raw.startswith(("i", "入")):
            letter = "I"
        return f"{letter}{number:02d}"
    return f"{'E' if kind == 'exclusion' else 'I'}{sequence:02d}"


def _aliases_for(label: str, *, include_label: bool = True) -> list[str]:
    compact = _compact(label)
    result: list[str] = []
    for key, values in ALIASES_BY_LABEL.items():
        if key in compact:
            result.extend(values)
    if include_label and compact:
        result.append(label)
    # Preserve order while dropping duplicates after normalisation.
    seen: set[str] = set()
    unique = []
    for alias in result:
        marker = _compact(alias)
        if marker and marker not in seen:
            seen.add(marker)
            unique.append(alias)
    return unique


def _clean_numeric_label(value: str) -> str:
    label = _normalise(value)
    label = re.sub(
        r"^(?:入选标准|排除标准|筛选期|筛选时|首次|当前|经检查|检查|受试者|患者|需|应|必须)+",
        "",
        label,
    )
    label = re.sub(r"(?:的|评分|结果)$", "", label).strip(" ：:，,")
    return label


def _manual(
    *,
    statement: str,
    anchor: ParsedAnchor,
    note: str,
) -> dict[str, object]:
    return {
        "statement": statement,
        "source_anchor_key": anchor.logical_node_id,
        "source_locator": _locator(anchor),
        "source_quote": anchor.text,
        "parser_status": "manual_review",
        "strategy": "manual",
        "field_label": None,
        "aliases": [],
        "operator": None,
        "expected_value": None,
        "expected_values": [],
        "unit": None,
        "parser_note": note,
    }


def compile_criterion(statement: str, anchor: ParsedAnchor) -> dict[str, object]:
    """Compile a documented atomic subset or preserve the criterion for review."""
    text = _normalise(statement)
    compact = _compact(text)

    if _CONSENT_TIMING.search(text):
        return {
            "statement": text,
            "source_anchor_key": anchor.logical_node_id,
            "source_locator": _locator(anchor),
            "source_quote": anchor.text,
            "parser_status": "ready",
            "strategy": "consent_timing",
            "field_label": "知情同意与首次研究操作日期",
            "aliases": ["知情同意", "首次研究操作", "首次用药", "consent", "first study activity"],
            "operator": "lte",
            "expected_value": None,
            "expected_values": [],
            "unit": None,
            "parser_note": "比较知情同意签署日期与首次研究操作日期；两者均须有可解析日期。",
        }

    ecog = _ECOG.search(text)
    if ecog:
        values = [item for item in re.findall(r"\d", ecog.group("values"))]
        return {
            "statement": text,
            "source_anchor_key": anchor.logical_node_id,
            "source_locator": _locator(anchor),
            "source_quote": anchor.text,
            "parser_status": "ready",
            "strategy": "list",
            "field_label": "ECOG 体能状态评分",
            "aliases": ["ECOG", "ECOG 体能状态评分", "体能状态评分"],
            "operator": "in",
            "expected_value": None,
            "expected_values": list(dict.fromkeys(values)),
            "unit": None,
            "parser_note": "仅在病历明确记载 ECOG 评分时比较。",
        }

    prior = _PRIOR_THERAPY.search(text)
    if prior:
        expected = _normalise(prior.group("expected")).strip("：: ")
        return {
            "statement": text,
            "source_anchor_key": anchor.logical_node_id,
            "source_locator": _locator(anchor),
            "source_quote": anchor.text,
            "parser_status": "ready",
            "strategy": "prior_therapy",
            "field_label": "既往治疗",
            "aliases": ["既往治疗", "既往用药", "既往抗肿瘤治疗", "prior therapy", "既往"],
            "operator": "contains",
            "expected_value": expected,
            "expected_values": [],
            "unit": None,
            "parser_note": "仅在病历明确提到既往治疗内容或明确写无/未接受时判断。",
        }

    if any(token in compact for token in ("妊娠", "怀孕", "哺乳")):
        return {
            "statement": text,
            "source_anchor_key": anchor.logical_node_id,
            "source_locator": _locator(anchor),
            "source_quote": anchor.text,
            "parser_status": "ready",
            "strategy": "pregnancy_or_lactation",
            "field_label": "妊娠或哺乳状态",
            "aliases": ["妊娠", "怀孕", "哺乳", "pregnant", "lactation"],
            "operator": "is_true",
            "expected_value": True,
            "expected_values": [],
            "unit": None,
            "parser_note": "明确阴性/未怀孕/未哺乳记为不满足；阳性记为满足；含糊记录需人工核实。",
        }

    diagnosis = _DIAGNOSIS.search(text)
    if diagnosis:
        expected = _normalise(diagnosis.group("expected"))
        return {
            "statement": text,
            "source_anchor_key": anchor.logical_node_id,
            "source_locator": _locator(anchor),
            "source_quote": anchor.text,
            "parser_status": "ready",
            "strategy": "diagnosis",
            "field_label": "诊断",
            "aliases": ["诊断", "病理诊断", "组织学诊断", "diagnosis", "pathology"],
            "operator": "contains",
            "expected_value": expected,
            "expected_values": [],
            "unit": None,
            "parser_note": "只做病历原文的直接文字匹配，不推断诊断同义词或上下位关系。",
        }

    if _CONSENT_SIGNED.search(text):
        return {
            "statement": text,
            "source_anchor_key": anchor.logical_node_id,
            "source_locator": _locator(anchor),
            "source_quote": anchor.text,
            "parser_status": "ready",
            "strategy": "consent_signed",
            "field_label": "知情同意签署状态",
            "aliases": ["知情同意", "知情同意书", "consent"],
            "operator": "is_true",
            "expected_value": True,
            "expected_values": [],
            "unit": None,
            "parser_note": "区分已签署、明确未签署和仅提及但无法判断。",
        }

    numeric = _NUMERIC.search(text)
    if numeric:
        label = _clean_numeric_label(numeric.group("label"))
        operator_raw = numeric.group("op")
        operator = {
            "≥": "gte",
            ">=": "gte",
            "大于等于": "gte",
            "不低于": "gte",
            "至少": "gte",
            ">": "gt",
            "大于": "gt",
            "≤": "lte",
            "<=": "lte",
            "小于等于": "lte",
            "不超过": "lte",
            "不高于": "lte",
            "<": "lt",
            "小于": "lt",
            "=": "eq",
            "等于": "eq",
        }[operator_raw]
        number_raw = numeric.group("number")
        unit = _normalise(numeric.group("unit")) or None
        number: int | float
        if "." in number_raw:
            number = float(number_raw)
        else:
            number = int(number_raw)
        if not label or any(character.isdigit() for character in label[-2:]):
            return _manual(
                statement=text,
                anchor=anchor,
                note="识别到数值，但无法可靠确定对应的检查或指标名称。",
            )
        aliases = _aliases_for(label)
        if _compact(label) in {"周岁", "年龄"}:
            label = "年龄"
            aliases = _aliases_for("年龄")
        return {
            "statement": text,
            "source_anchor_key": anchor.logical_node_id,
            "source_locator": _locator(anchor),
            "source_quote": anchor.text,
            "parser_status": "ready",
            "strategy": "numeric",
            "field_label": label,
            "aliases": aliases or [label],
            "operator": operator,
            "expected_value": number,
            "expected_values": [],
            "unit": unit,
            "parser_note": "只比较病历明确记载的数值与单位；单位不一致或缺失时不自动换算。",
        }

    return _manual(
        statement=text,
        anchor=anchor,
        note=(
            "当前已启用的是有锚点确定性入排子集；该自由文本标准尚未结构化。"
            "通用语义模型未配置，因此保留原文并交人工核查。"
        ),
    )


def extract_eligibility(anchors: Iterable[ParsedAnchor]) -> ExtractedEligibility:
    ordered = sorted(anchors, key=lambda item: item.ordinal)
    section_kind: CriterionKind | None = None
    counters = {"inclusion": 0, "exclusion": 0}
    criteria: list[CriterionDefinition] = []
    warnings: list[dict[str, object]] = []
    seen_keys: set[str] = set()

    for anchor in ordered:
        text = _normalise(anchor.text)
        if not text:
            continue
        heading_kind = _heading_kind(text)
        if heading_kind and len(text) <= 80:
            section_kind = heading_kind
            continue

        keyed = _KEYED_CRITERION.match(text)
        numbered = _NUMBERED_CRITERION.match(text)
        bulleted = _BULLETED_CRITERION.match(text)
        kind: CriterionKind | None = None
        key: str | None = None
        body: str | None = None
        if keyed:
            prefix = keyed.group("prefix")
            compact_prefix = _compact(prefix)
            if compact_prefix.startswith(("ex", "e", "排除")):
                kind = "exclusion"
            elif compact_prefix.startswith(("in", "i", "入")):
                kind = "inclusion"
            elif section_kind:
                kind = section_kind
            body = keyed.group("body")
            if kind:
                counters[kind] += 1
                digest = "".join(character for character in compact_prefix if character.isdigit())
                number = int(digest) if digest else counters[kind]
                letter = "E" if kind == "exclusion" else "I"
                key = f"{letter}{number:02d}"
        elif section_kind and (numbered or bulleted):
            kind = section_kind
            body = (numbered or bulleted).group("body")  # type: ignore[union-attr]
            counters[kind] += 1
            key = f"{'E' if kind == 'exclusion' else 'I'}{counters[kind]:02d}"

        if kind is None or body is None or key is None:
            continue
        if key in seen_keys:
            suffix = 2
            base = key
            while f"{base}-{suffix}" in seen_keys:
                suffix += 1
            key = f"{base}-{suffix}"
            warnings.append(
                {
                    "code": "duplicate_criterion_key",
                    "message": f"发现重复标准编号 {base}，已保留为新项 {key}。",
                    "source_locator": _locator(anchor),
                }
            )
        seen_keys.add(key)
        compiled = compile_criterion(body, anchor)
        compiled["criterion_key"] = key
        compiled["kind"] = kind
        criteria.append(CriterionDefinition.model_validate(compiled))

    inclusion_count = sum(item.kind == "inclusion" for item in criteria)
    exclusion_count = sum(item.kind == "exclusion" for item in criteria)
    if inclusion_count == 0:
        warnings.append(
            {
                "code": "no_inclusion_criteria",
                "message": "未从明确编号的“入选/纳入标准”章节中提取到入排条目。",
            }
        )
    if exclusion_count == 0:
        warnings.append(
            {
                "code": "no_exclusion_criteria",
                "message": "未从明确编号的“排除标准”章节中提取到入排条目。",
            }
        )
    unsupported = sum(item.parser_status == "manual_review" for item in criteria)
    if unsupported:
        warnings.append(
            {
                "code": "manual_review_criteria",
                "message": (
                    f"{unsupported} 条入排标准属于当前确定性规则子集之外的自由文本，"
                    "已保留原文，但不会自动生成符合/不符合结论。"
                ),
            }
        )
    if not criteria:
        warnings.append(
            {
                "code": "no_eligibility_criteria",
                "message": "未找到带明确章节和编号的入排标准，请使用普通DOCX/文字PDF/TXT并提供清晰标题与编号。",
            }
        )
    return ExtractedEligibility(
        criteria=tuple(criteria),
        warnings=tuple(warnings),
    )
