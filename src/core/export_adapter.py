from __future__ import annotations

import json
import io
import os
from abc import ABC, abstractmethod
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

try:
    from lxml import etree
except ImportError:
    etree = None

try:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter
except ImportError:
    Workbook = None

from src.core.models import ExtractionResult
from src.core.template_manager import get_template_manager


class BaseExporter(ABC):
    @abstractmethod
    def export_single(self, result: ExtractionResult) -> bytes:
        pass

    @abstractmethod
    def export_batch(self, results: List[ExtractionResult]) -> bytes:
        pass

    @abstractmethod
    def export_to_file(self, results: List[ExtractionResult], file_path: str) -> str:
        pass


class JSONExporter(BaseExporter):
    def export_single(self, result: ExtractionResult) -> bytes:
        return json.dumps(
            result.to_dict(),
            ensure_ascii=False,
            indent=2,
            default=str,
        ).encode("utf-8")

    def export_batch(self, results: List[ExtractionResult]) -> bytes:
        data = [r.to_dict() for r in results]
        return json.dumps(
            {"total": len(results), "results": data},
            ensure_ascii=False,
            indent=2,
            default=str,
        ).encode("utf-8")

    def export_to_file(self, results: List[ExtractionResult], file_path: str) -> str:
        content = self.export_batch(results)
        Path(file_path).parent.mkdir(parents=True, exist_ok=True)
        with open(file_path, "wb") as f:
            f.write(content)
        return file_path


class XMLExporter(BaseExporter):
    def __init__(self, pretty_print: bool = True):
        self.pretty_print = pretty_print
        if etree is None:
            raise ImportError("lxml is required for XML export")

    def export_single(self, result: ExtractionResult) -> bytes:
        root = self._build_document_element(result)
        return etree.tostring(
            root,
            encoding="utf-8",
            pretty_print=self.pretty_print,
            xml_declaration=True,
        )

    def export_batch(self, results: List[ExtractionResult]) -> bytes:
        root = etree.Element("extraction_results")
        root.set("total", str(len(results)))
        root.set("export_time", datetime.now().isoformat())

        for result in results:
            doc_elem = self._build_document_element(result)
            root.append(doc_elem)

        return etree.tostring(
            root,
            encoding="utf-8",
            pretty_print=self.pretty_print,
            xml_declaration=True,
        )

    def export_to_file(self, results: List[ExtractionResult], file_path: str) -> str:
        content = self.export_batch(results)
        Path(file_path).parent.mkdir(parents=True, exist_ok=True)
        with open(file_path, "wb") as f:
            f.write(content)
        return file_path

    def _build_document_element(self, result: ExtractionResult) -> etree._Element:
        doc = etree.Element("document")
        doc.set("task_id", result.task_id)
        doc.set("document_id", result.document_id)
        doc.set("document_type", result.document_type.value)
        doc.set("template_name", result.template_name)
        doc.set("confidence", str(result.overall_confidence))
        doc.set("status", result.status)
        doc.set("created_at", result.created_at.isoformat())
        doc.set("updated_at", result.updated_at.isoformat())

        fields_elem = etree.SubElement(doc, "fields")

        tmpl_mgr = get_template_manager()
        template = tmpl_mgr.get_template(result.template_name)

        field_groups = {}
        if template:
            field_groups = template.get_field_groups()

        for group_name, field_mappings in field_groups.items():
            group_elem = etree.SubElement(fields_elem, "group")
            group_elem.set("name", group_name)

            for fm in field_mappings:
                field = result.fields.get(fm.field_name)
                if field:
                    field_elem = self._build_field_element(field, fm)
                    group_elem.append(field_elem)

        paragraphs_elem = etree.SubElement(doc, "paragraphs")
        for para in result.paragraphs:
            para_elem = etree.SubElement(paragraphs_elem, "paragraph")
            para_elem.set("id", para.id)
            para_elem.set("type", para.paragraph_type.value)
            para_elem.set("page", str(para.page_num))
            para_elem.set("confidence", str(para.confidence))
            para_elem.text = para.content

        return doc

    def _build_field_element(
        self, field, field_mapping
    ) -> etree._Element:
        elem = etree.Element("field")
        elem.set("name", field.field_name)
        elem.set("display_name", field_mapping.display_name)
        elem.set("type", field.field_type.value)
        elem.set("required", str(field_mapping.required).lower())
        elem.set("confidence", str(field.confidence))
        elem.set("is_valid", str(field.is_valid).lower())
        elem.set("is_manual_edited", str(field.is_manual_edited).lower())

        if field.value is not None:
            value_elem = etree.SubElement(elem, "value")
            value_elem.text = str(field.value)

        if field.raw_value:
            raw_elem = etree.SubElement(elem, "raw_value")
            raw_elem.text = field.raw_value

        if field.source_text:
            source_elem = etree.SubElement(elem, "source_text")
            source_elem.text = field.source_text

        if field.validation_errors:
            errors_elem = etree.SubElement(elem, "validation_errors")
            for err in field.validation_errors:
                err_elem = etree.SubElement(errors_elem, "error")
                err_elem.text = err

        return elem


class ExcelExporter(BaseExporter):
    def __init__(self, include_validations: bool = True, include_metadata: bool = True):
        if Workbook is None:
            raise ImportError("openpyxl is required for Excel export")
        self.include_validations = include_validations
        self.include_metadata = include_metadata

    def export_single(self, result: ExtractionResult) -> bytes:
        return self.export_batch([result])

    def export_batch(self, results: List[ExtractionResult]) -> bytes:
        output = io.BytesIO()
        wb = Workbook()

        self._create_summary_sheet(wb, results)
        self._create_fields_sheet(wb, results)
        self._create_details_sheet(wb, results)

        wb.save(output)
        output.seek(0)
        return output.read()

    def export_to_file(self, results: List[ExtractionResult], file_path: str) -> str:
        content = self.export_batch(results)
        Path(file_path).parent.mkdir(parents=True, exist_ok=True)
        with open(file_path, "wb") as f:
            f.write(content)
        return file_path

    def _create_summary_sheet(self, wb: Workbook, results: List[ExtractionResult]) -> None:
        ws = wb.active
        ws.title = "汇总"

        header_fill = PatternFill(start_color="4472C4", end_color="4472C4", fill_type="solid")
        header_font = Font(bold=True, color="FFFFFF")
        thin_border = Border(
            left=Side(style="thin"),
            right=Side(style="thin"),
            top=Side(style="thin"),
            bottom=Side(style="thin"),
        )

        headers = [
            "任务ID", "文档ID", "文档类型", "模板名称",
            "置信度", "字段总数", "有效字段", "无效字段",
            "人工编辑数", "处理时间(秒)", "状态", "处理时间"
        ]

        for col, header in enumerate(headers, 1):
            cell = ws.cell(row=1, column=col, value=header)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center", vertical="center")
            cell.border = thin_border

        for row, result in enumerate(results, 2):
            summary = self._get_result_summary(result)
            values = [
                result.task_id,
                result.document_id,
                result.document_type.value,
                result.template_name,
                result.overall_confidence,
                summary["total_fields"],
                summary["valid_fields"],
                summary["invalid_fields"],
                summary["manual_edited"],
                result.metadata.get("processing_time", 0),
                result.status,
                result.created_at.strftime("%Y-%m-%d %H:%M:%S"),
            ]

            for col, value in enumerate(values, 1):
                cell = ws.cell(row=row, column=col, value=value)
                cell.border = thin_border
                if isinstance(value, float):
                    cell.number_format = "0.000"

                if col == 5 and value < 0.6:
                    cell.fill = PatternFill(start_color="FFC7CE", end_color="FFC7CE", fill_type="solid")

        for col in range(1, len(headers) + 1):
            ws.column_dimensions[get_column_letter(col)].width = 20

        ws.freeze_panes = "A2"

    def _create_fields_sheet(self, wb: Workbook, results: List[ExtractionResult]) -> None:
        ws = wb.create_sheet("字段明细")

        tmpl_mgr = get_template_manager()
        all_fields = set()
        for result in results:
            all_fields.update(result.fields.keys())

        field_display_names = {}
        for result in results:
            template = tmpl_mgr.get_template(result.template_name)
            if template:
                for fm in template.get_field_mappings():
                    field_display_names[fm.field_name] = fm.display_name

        header_fill = PatternFill(start_color="4472C4", end_color="4472C4", fill_type="solid")
        header_font = Font(bold=True, color="FFFFFF")
        thin_border = Border(
            left=Side(style="thin"),
            right=Side(style="thin"),
            top=Side(style="thin"),
            bottom=Side(style="thin"),
        )

        headers = ["文档ID", "模板名称"] + [
            field_display_names.get(f, f) for f in sorted(all_fields)
        ]

        for col, header in enumerate(headers, 1):
            cell = ws.cell(row=1, column=col, value=header)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center", vertical="center")
            cell.border = thin_border

        for row, result in enumerate(results, 2):
            ws.cell(row=row, column=1, value=result.document_id).border = thin_border
            ws.cell(row=row, column=2, value=result.template_name).border = thin_border

            for col, field_name in enumerate(sorted(all_fields), 3):
                field = result.fields.get(field_name)
                value = str(field.value) if field and field.value is not None else ""
                cell = ws.cell(row=row, column=col, value=value)
                cell.border = thin_border

                if field and not field.is_valid:
                    cell.fill = PatternFill(start_color="FFC7CE", end_color="FFC7CE", fill_type="solid")
                if field and field.is_manual_edited:
                    cell.fill = PatternFill(start_color="FFEB9C", end_color="FFEB9C", fill_type="solid")

        for col in range(1, len(headers) + 1):
            ws.column_dimensions[get_column_letter(col)].width = 18

        ws.freeze_panes = "C2"

    def _create_details_sheet(self, wb: Workbook, results: List[ExtractionResult]) -> None:
        if not self.include_validations:
            return

        ws = wb.create_sheet("校验详情")

        header_fill = PatternFill(start_color="4472C4", end_color="4472C4", fill_type="solid")
        header_font = Font(bold=True, color="FFFFFF")
        thin_border = Border(
            left=Side(style="thin"),
            right=Side(style="thin"),
            top=Side(style="thin"),
            bottom=Side(style="thin"),
        )

        headers = [
            "文档ID", "字段名", "显示名", "字段类型",
            "抽取值", "置信度", "是否有效", "是否人工编辑",
            "校验错误", "来源文本"
        ]

        for col, header in enumerate(headers, 1):
            cell = ws.cell(row=1, column=col, value=header)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center", vertical="center")
            cell.border = thin_border

        tmpl_mgr = get_template_manager()
        row = 2

        for result in results:
            template = tmpl_mgr.get_template(result.template_name)

            for field_name, field in result.fields.items():
                display_name = field_name
                if template:
                    fm = template.get_field_mapping(field_name)
                    if fm:
                        display_name = fm.display_name

                values = [
                    result.document_id,
                    field_name,
                    display_name,
                    field.field_type.value,
                    str(field.value) if field.value is not None else "",
                    field.confidence,
                    "是" if field.is_valid else "否",
                    "是" if field.is_manual_edited else "否",
                    ";\n".join(field.validation_errors),
                    field.source_text[:200] if field.source_text else "",
                ]

                for col, value in enumerate(values, 1):
                    cell = ws.cell(row=row, column=col, value=value)
                    cell.border = thin_border

                    if col == 7 and value == "否":
                        cell.fill = PatternFill(start_color="FFC7CE", end_color="FFC7CE", fill_type="solid")
                    if col == 8 and value == "是":
                        cell.fill = PatternFill(start_color="FFEB9C", end_color="FFEB9C", fill_type="solid")
                    if col == 6 and isinstance(value, float) and value < 0.5:
                        cell.fill = PatternFill(start_color="FFC7CE", end_color="FFC7CE", fill_type="solid")

                row += 1

        for col in range(1, len(headers) + 1):
            ws.column_dimensions[get_column_letter(col)].width = 18

        ws.freeze_panes = "A2"

    def _get_result_summary(self, result: ExtractionResult) -> Dict[str, Any]:
        fields = result.fields
        total = len(fields)
        valid = sum(1 for f in fields.values() if f.is_valid)
        manual_edited = sum(1 for f in fields.values() if f.is_manual_edited)

        return {
            "total_fields": total,
            "valid_fields": valid,
            "invalid_fields": total - valid,
            "manual_edited": manual_edited,
        }


class ExportAdapter:
    def __init__(self):
        self._exporters: Dict[str, BaseExporter] = {}

    def register_exporter(self, format_type: str, exporter: BaseExporter) -> None:
        self._exporters[format_type.lower()] = exporter

    def get_exporter(self, format_type: str) -> BaseExporter:
        exporter = self._exporters.get(format_type.lower())
        if exporter is None:
            raise ValueError(f"Unsupported export format: {format_type}")
        return exporter

    def export_single(
        self,
        result: ExtractionResult,
        format_type: str,
        file_path: Optional[str] = None,
    ) -> Union[bytes, str]:
        exporter = self.get_exporter(format_type)
        if file_path:
            return exporter.export_to_file([result], file_path)
        return exporter.export_single(result)

    def export_batch(
        self,
        results: List[ExtractionResult],
        format_type: str,
        file_path: Optional[str] = None,
    ) -> Union[bytes, str]:
        exporter = self.get_exporter(format_type)
        if file_path:
            return exporter.export_to_file(results, file_path)
        return exporter.export_batch(results)

    @staticmethod
    def create_default() -> "ExportAdapter":
        adapter = ExportAdapter()
        adapter.register_exporter("json", JSONExporter())
        adapter.register_exporter("xml", XMLExporter())
        adapter.register_exporter("excel", ExcelExporter())
        adapter.register_exporter("xlsx", ExcelExporter())
        return adapter

    def get_supported_formats(self) -> List[str]:
        return list(self._exporters.keys())
