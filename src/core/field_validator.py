from __future__ import annotations

import re
from typing import List, Optional, Type

from src.core.models import ExtractedField, ValidationRule
from src.templates.base import BaseTemplate
from src.utils.common import normalize_date, parse_amount


class FieldValidator:
    def __init__(self, template: Optional[Type[BaseTemplate]] = None):
        self.template = template

    def set_template(self, template: Type[BaseTemplate]) -> None:
        self.template = template

    def validate_field(self, field: ExtractedField) -> ExtractedField:
        if self.template:
            return self.template.validate_field(field)
        return self._generic_validate(field)

    def validate_all_fields(
        self, fields: dict[str, ExtractedField]
    ) -> dict[str, ExtractedField]:
        validated: dict[str, ExtractedField] = {}
        for name, field in fields.items():
            validated[name] = self.validate_field(field)
        return validated

    def _generic_validate(self, field: ExtractedField) -> ExtractedField:
        field.is_valid = True
        field.validation_errors = []

        if field.value is None or str(field.value).strip() == "":
            return field

        self._validate_type_format(field)
        return field

    def _validate_type_format(self, field: ExtractedField) -> None:
        from src.core.models import FieldType

        value = field.value
        if value is None:
            return

        if field.field_type == FieldType.DATE:
            normalized = normalize_date(str(value))
            if not normalized:
                field.is_valid = False
                field.validation_errors.append("日期格式不正确")
            else:
                field.value = normalized

        elif field.field_type == FieldType.MONEY:
            try:
                amount = parse_amount(str(value))
                if amount is None:
                    field.is_valid = False
                    field.validation_errors.append("金额格式不正确")
                else:
                    field.value = amount
            except (ValueError, TypeError):
                field.is_valid = False
                field.validation_errors.append("金额格式不正确")

        elif field.field_type == FieldType.INTEGER:
            try:
                field.value = int(str(value).replace(",", ""))
            except (ValueError, TypeError):
                field.is_valid = False
                field.validation_errors.append("整数格式不正确")

        elif field.field_type == FieldType.FLOAT:
            try:
                field.value = float(str(value).replace(",", ""))
            except (ValueError, TypeError):
                field.is_valid = False
                field.validation_errors.append("浮点数格式不正确")

        elif field.field_type == FieldType.LIST:
            if not isinstance(value, list):
                if isinstance(value, str):
                    field.value = [item.strip() for item in re.split(r"[，,、;；]", value) if item.strip()]
                else:
                    field.is_valid = False
                    field.validation_errors.append("列表格式不正确")

    def apply_validation_rule(
        self, field: ExtractedField, rule: ValidationRule
    ) -> ExtractedField:
        if self.template:
            self.template._apply_validation_rule(field, rule)
        else:
            self._apply_generic_rule(field, rule)
        return field

    def _apply_generic_rule(
        self, field: ExtractedField, rule: ValidationRule
    ) -> None:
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

    def check_cross_field_consistency(
        self, fields: dict[str, ExtractedField]
    ) -> List[str]:
        errors: List[str] = []

        if self.template is None:
            return errors

        field_mappings = self.template.get_field_mappings()
        for fm in field_mappings:
            if fm.depends_on:
                field = fields.get(fm.field_name)
                if field and field.value is not None:
                    for dep in fm.depends_on:
                        dep_field = fields.get(dep)
                        if dep_field and dep_field.value is None:
                            field.is_valid = False
                            field.validation_errors.append(
                                f"依赖字段 {dep} 不能为空"
                            )
                            errors.append(f"字段 {fm.field_name} 依赖字段 {dep}，但 {dep} 为空")

        self._check_amount_consistency(fields, errors)
        self._check_date_consistency(fields, errors)

        return errors

    def _check_amount_consistency(
        self, fields: dict[str, ExtractedField], errors: List[str]
    ) -> None:
        amount_fields = [
            f for f in fields.values()
            if f.field_type.value == "money" and f.value is not None
        ]
        if len(amount_fields) >= 2:
            total = sum(f.value for f in amount_fields if isinstance(f.value, (int, float)))
            main_amount = next(
                (f for f in amount_fields if "total" in f.field_name.lower() or "amount" in f.field_name.lower()),
                None
            )
            if main_amount and isinstance(main_amount.value, (int, float)):
                if abs(main_amount.value - total) > 0.01:
                    errors.append(
                        f"金额一致性警告: 总金额 {main_amount.value} 与分项合计 {total} 不匹配"
                    )

    def _check_date_consistency(
        self, fields: dict[str, ExtractedField], errors: List[str]
    ) -> None:
        from src.core.models import FieldType

        date_fields = [
            (name, f) for name, f in fields.items()
            if f.field_type == FieldType.DATE and f.value is not None
        ]

        date_pairs = [
            ("filing_date", "trial_date"),
            ("effective_date", "expiration_date"),
            ("signing_date", "effective_date"),
        ]

        for start_name, end_name in date_pairs:
            start_field = fields.get(start_name)
            end_field = fields.get(end_name)
            if (
                start_field
                and end_field
                and start_field.value
                and end_field.value
            ):
                try:
                    from datetime import datetime

                    start_dt = datetime.fromisoformat(str(start_field.value))
                    end_dt = datetime.fromisoformat(str(end_field.value))
                    if start_dt > end_dt:
                        errors.append(
                            f"日期一致性错误: {start_name} ({start_field.value}) 不应晚于 {end_name} ({end_field.value})"
                        )
                        start_field.is_valid = False
                        start_field.validation_errors.append(
                            f"日期不应晚于 {end_name}"
                        )
                except (ValueError, TypeError):
                    pass

    def get_validation_summary(
        self, fields: dict[str, ExtractedField]
    ) -> dict:
        total = len(fields)
        valid = sum(1 for f in fields.values() if f.is_valid)
        invalid = total - valid
        required = sum(
            1 for f in fields.values()
            if self.template
            and self.template.get_field_mapping(f.field_name)
            and self.template.get_field_mapping(f.field_name).required
        )
        required_filled = sum(
            1 for f in fields.values()
            if self.template
            and self.template.get_field_mapping(f.field_name)
            and self.template.get_field_mapping(f.field_name).required
            and f.value is not None
            and str(f.value).strip() != ""
        )

        all_errors: List[str] = []
        for f in fields.values():
            all_errors.extend(f.validation_errors)

        return {
            "total_fields": total,
            "valid_fields": valid,
            "invalid_fields": invalid,
            "pass_rate": round(valid / total * 100, 2) if total > 0 else 0,
            "required_fields": required,
            "required_filled": required_filled,
            "required_fill_rate": round(required_filled / required * 100, 2) if required > 0 else 0,
            "total_errors": len(all_errors),
            "errors": all_errors,
        }
