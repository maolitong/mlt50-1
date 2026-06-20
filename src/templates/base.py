from __future__ import annotations

import re
from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional, Type

from src.core.models import (
    DocumentType,
    ExtractedField,
    FieldMapping,
    FieldType,
    Paragraph,
    ParagraphType,
    ValidationRule,
)
from src.utils.common import clean_text, normalize_date, parse_amount


class BaseTemplate(ABC):
    template_name: str = ""
    template_version: str = "1.0.0"
    document_type: DocumentType
    description: str = ""
    field_mappings: List[FieldMapping] = []

    @classmethod
    def get_field_mappings(cls) -> List[FieldMapping]:
        return cls.field_mappings

    @classmethod
    def get_field_mapping(cls, field_name: str) -> Optional[FieldMapping]:
        for fm in cls.field_mappings:
            if fm.field_name == field_name:
                return fm
        return None

    @classmethod
    def get_field_groups(cls) -> Dict[str, List[FieldMapping]]:
        groups: Dict[str, List[FieldMapping]] = {}
        for fm in sorted(cls.field_mappings, key=lambda x: x.order):
            groups.setdefault(fm.group, []).append(fm)
        return groups

    @classmethod
    def get_required_fields(cls) -> List[FieldMapping]:
        return [fm for fm in cls.field_mappings if fm.required]

    @classmethod
    def classify_paragraph(cls, content: str, position: int = 0) -> ParagraphType:
        text = clean_text(content)
        if not text:
            return ParagraphType.OTHER

        for fm in cls.field_mappings:
            for keyword in fm.keywords:
                if keyword in text:
                    if fm.paragraph_types:
                        return fm.paragraph_types[0]

        return cls._custom_classify(text, position)

    @classmethod
    def _custom_classify(cls, text: str, position: int) -> ParagraphType:
        if position == 0 and len(text) < 50:
            return ParagraphType.TITLE

        patterns = {
            r"^第[一二三四五六七八九十]+[条款项]": ParagraphType.CLAUSE,
            r"^[原被]告[人]?[:：]": ParagraphType.PARTY_INFO,
            r"^案\s*由[:：]": ParagraphType.CASE_INFO,
            r"^诉讼请求[:：]": ParagraphType.CLAIM,
            r"^事实与理由[:：]": ParagraphType.FACT,
            r"^证据[:：]": ParagraphType.EVIDENCE,
            r"^本院认为[:：]": ParagraphType.REASON,
            r"^判决如下[:：]": ParagraphType.DECISION,
            r"^仲裁请求[:：]": ParagraphType.CLAIM,
            r"^定义[:：]": ParagraphType.DEFINITION,
            r"^违约责任[:：]": ParagraphType.LIABILITY,
            r"^合同解除[:：]": ParagraphType.TERMINATION,
            r"^争议解决[:：]": ParagraphType.DISPUTE,
        }

        for pattern, ptype in patterns.items():
            if re.search(pattern, text):
                return ptype

        return ParagraphType.OTHER

    @classmethod
    def extract_field(
        cls,
        field_name: str,
        paragraphs: List[Paragraph],
        llm_result: Optional[Dict[str, Any]] = None,
    ) -> ExtractedField:
        fm = cls.get_field_mapping(field_name)
        if not fm:
            return ExtractedField(
                field_name=field_name,
                is_valid=False,
                validation_errors=[f"字段定义不存在: {field_name}"],
            )

        if llm_result and field_name in llm_result:
            llm_value = llm_result[field_name]
            if isinstance(llm_value, dict):
                return ExtractedField(
                    field_name=field_name,
                    field_type=fm.field_type,
                    value=llm_value.get("value"),
                    raw_value=llm_value.get("raw_value", ""),
                    confidence=llm_value.get("confidence", 0.0),
                    source_text=llm_value.get("source_text", ""),
                )
            return ExtractedField(
                field_name=field_name,
                field_type=fm.field_type,
                value=llm_value,
                raw_value=str(llm_value),
                confidence=0.8,
            )

        return cls._rule_based_extract(fm, paragraphs)

    @classmethod
    def _rule_based_extract(
        cls, fm: FieldMapping, paragraphs: List[Paragraph]
    ) -> ExtractedField:
        target_paragraphs = [
            p for p in paragraphs
            if not fm.paragraph_types or p.paragraph_type in fm.paragraph_types
        ]

        for para in target_paragraphs:
            text = para.content

            for pattern in fm.regex_patterns:
                match = re.search(pattern, text, re.MULTILINE)
                if match:
                    raw_value = match.group(1) if match.groups() else match.group(0)
                    value = cls._convert_type(raw_value, fm.field_type)
                    return ExtractedField(
                        field_name=fm.field_name,
                        field_type=fm.field_type,
                        value=value,
                        raw_value=clean_text(raw_value),
                        confidence=0.7,
                        source_paragraphs=[para.id],
                        source_text=clean_text(text),
                    )

            for keyword in fm.keywords:
                if keyword in text:
                    idx = text.find(keyword)
                    after_keyword = text[idx + len(keyword):].strip(" :：,，。")
                    if after_keyword and len(after_keyword) < 500:
                        value = cls._convert_type(after_keyword, fm.field_type)
                        return ExtractedField(
                            field_name=fm.field_name,
                            field_type=fm.field_type,
                            value=value,
                            raw_value=clean_text(after_keyword),
                            confidence=0.5,
                            source_paragraphs=[para.id],
                            source_text=clean_text(text),
                        )

        if fm.default_value is not None:
            return ExtractedField(
                field_name=fm.field_name,
                field_type=fm.field_type,
                value=fm.default_value,
                raw_value=str(fm.default_value),
                confidence=0.3,
            )

        return ExtractedField(
            field_name=fm.field_name,
            field_type=fm.field_type,
            value=None,
            confidence=0.0,
        )

    @staticmethod
    def _convert_type(value: str, field_type: FieldType) -> Any:
        cleaned = clean_text(value)
        if not cleaned:
            return None

        try:
            if field_type == FieldType.INTEGER:
                return int(re.sub(r"[^\d]", "", cleaned))
            if field_type == FieldType.FLOAT:
                return float(re.sub(r"[^\d.]", "", cleaned))
            if field_type == FieldType.BOOLEAN:
                return cleaned in ["是", "有", "true", "True", "1", "yes"]
            if field_type == FieldType.DATE or field_type == FieldType.DATETIME:
                return normalize_date(cleaned)
            if field_type == FieldType.MONEY:
                return parse_amount(cleaned)
            if field_type == FieldType.LIST:
                return [item.strip() for item in re.split(r"[，,、;；]", cleaned) if item.strip()]
        except (ValueError, TypeError):
            return cleaned

        return cleaned

    @classmethod
    def validate_field(cls, field: ExtractedField) -> ExtractedField:
        fm = cls.get_field_mapping(field.field_name)
        if not fm:
            field.is_valid = False
            field.validation_errors.append("字段定义不存在")
            return field

        field.is_valid = True
        field.validation_errors = []

        if fm.required and (field.value is None or str(field.value).strip() == ""):
            field.is_valid = False
            field.validation_errors.append("必填字段不能为空")
            return field

        for rule in fm.validation_rules:
            cls._apply_validation_rule(field, rule)

        return field

    @classmethod
    def _apply_validation_rule(cls, field: ExtractedField, rule: ValidationRule) -> None:
        value = field.value
        params = rule.params

        if rule.rule_type == "regex" and value:
            pattern = params.get("pattern", "")
            if not re.match(pattern, str(value)):
                field.is_valid = False
                field.validation_errors.append(rule.error_message)

        elif rule.rule_type == "length" and value:
            min_len = params.get("min", 0)
            max_len = params.get("max", 10000)
            str_val = str(value)
            if len(str_val) < min_len or len(str_val) > max_len:
                field.is_valid = False
                field.validation_errors.append(rule.error_message)

        elif rule.rule_type == "range" and value is not None:
            min_val = params.get("min")
            max_val = params.get("max")
            try:
                num_val = float(value)
                if min_val is not None and num_val < min_val:
                    field.is_valid = False
                    field.validation_errors.append(rule.error_message)
                if max_val is not None and num_val > max_val:
                    field.is_valid = False
                    field.validation_errors.append(rule.error_message)
            except (ValueError, TypeError):
                pass

        elif rule.rule_type == "enum" and value:
            allowed = params.get("values", [])
            if value not in allowed:
                field.is_valid = False
                field.validation_errors.append(rule.error_message)

        elif rule.rule_type == "custom":
            cls._custom_validation(field, rule)

    @classmethod
    def _custom_validation(cls, field: ExtractedField, rule: ValidationRule) -> None:
        pass

    @classmethod
    def build_llm_prompt(cls, text: str) -> str:
        field_descriptions = []
        for fm in cls.field_mappings:
            desc = f"- {fm.field_name} ({fm.display_name}): {fm.description}"
            if fm.required:
                desc += " [必填]"
            field_descriptions.append(desc)

        fields_str = "\n".join(field_descriptions)

        return f"""请从以下法律文书中抽取结构化字段。

文书类型：{cls.document_type.value}
模板名称：{cls.template_name}

需要抽取的字段：
{fields_str}

文书内容：
{text[:8000]}

请以JSON格式返回，格式如下：
{{
  "field_name": {{
    "value": "抽取的值",
    "raw_value": "原文片段",
    "confidence": 0.9,
    "source_text": "来源段落"
  }}
}}
"""

    @classmethod
    def get_template_info(cls) -> Dict[str, Any]:
        return {
            "template_name": cls.template_name,
            "template_version": cls.template_version,
            "document_type": cls.document_type.value,
            "description": cls.description,
            "field_count": len(cls.field_mappings),
            "required_field_count": len(cls.get_required_fields()),
            "field_groups": list(cls.get_field_groups().keys()),
        }
