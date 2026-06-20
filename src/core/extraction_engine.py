from __future__ import annotations

import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Type, Union

from src.core.field_validator import FieldValidator
from src.core.models import (
    DocumentType,
    ExtractedField,
    ExtractionResult,
    Paragraph,
)
from src.core.paragraph_classifier import ParagraphClassifier
from src.core.template_manager import get_template_manager
from src.llm.llm_stub import LLMConfig, get_llm_client
from src.templates.base import BaseTemplate
from src.utils.common import generate_id
from src.utils.pdf_processor import PDFDocument, PDFProcessor


class ExtractionEngine:
    def __init__(
        self,
        template_name: Optional[str] = None,
        llm_config: Optional[LLMConfig] = None,
    ):
        self.template_manager = get_template_manager()
        self.template_manager.load_templates()

        self.template: Optional[Type[BaseTemplate]] = None
        if template_name:
            self.template = self.template_manager.get_template_or_raise(template_name)

        self.classifier = ParagraphClassifier(self.template)
        self.validator = FieldValidator(self.template)
        self.llm_client = get_llm_client()
        if llm_config:
            self.llm_client.initialize(llm_config)

        self.use_llm: bool = False
        self.llm_threshold: float = 0.5

    def set_template(self, template_name: str) -> None:
        self.template = self.template_manager.get_template_or_raise(template_name)
        self.classifier.set_template(self.template)
        self.validator.set_template(self.template)

    def enable_llm(self, enabled: bool = True) -> None:
        self.use_llm = enabled

    def extract_from_pdf(
        self,
        pdf_path: Union[str, bytes],
        document_id: Optional[str] = None,
        task_id: Optional[str] = None,
    ) -> ExtractionResult:
        pdf_doc = PDFProcessor.load(pdf_path)
        return self.extract_from_pdf_document(pdf_doc, document_id, task_id)

    def extract_from_pdf_document(
        self,
        pdf_doc: PDFDocument,
        document_id: Optional[str] = None,
        task_id: Optional[str] = None,
    ) -> ExtractionResult:
        return self.extract_from_text(
            full_text=pdf_doc.full_text,
            pages_text=[p.text for p in pdf_doc.pages],
            document_id=document_id,
            task_id=task_id,
            metadata={
                "source_file": pdf_doc.file_path,
                "total_pages": pdf_doc.total_pages,
            },
        )

    def extract_from_text(
        self,
        full_text: str,
        pages_text: Optional[List[str]] = None,
        document_id: Optional[str] = None,
        task_id: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> ExtractionResult:
        start_time = time.time()

        if self.template is None:
            raise ValueError("Template not set. Call set_template() first.")

        task_id = task_id or generate_id("task_")
        document_id = document_id or generate_id("doc_")

        result = ExtractionResult(
            task_id=task_id,
            document_id=document_id,
            document_type=self.template.document_type,
            template_name=self.template.template_name,
            status="processing",
            metadata=metadata or {},
        )

        try:
            paragraphs = self._classify_paragraphs(full_text, pages_text)
            result.paragraphs = paragraphs

            llm_result = None
            if self.use_llm:
                llm_result = self._call_llm_for_extraction(full_text)

            fields = self._extract_fields(paragraphs, llm_result)
            result.fields = fields

            self._validate_fields(result)
            self._calculate_confidence(result)

            result.status = "completed"
            result.metadata["processing_time"] = round(time.time() - start_time, 3)

        except Exception as e:
            result.status = "failed"
            result.error_message = str(e)

        result.updated_at = datetime.now()
        return result

    def _classify_paragraphs(
        self, full_text: str, pages_text: Optional[List[str]] = None
    ) -> List[Paragraph]:
        if pages_text:
            all_paragraphs: List[Paragraph] = []
            for page_num, page_text in enumerate(pages_text, 1):
                paras = self.classifier.split_and_classify(page_text, page_num)
                offset = len(all_paragraphs)
                for para in paras:
                    para.position += offset
                all_paragraphs.extend(paras)
            return all_paragraphs
        else:
            return self.classifier.split_and_classify(full_text)

    def _call_llm_for_extraction(self, full_text: str) -> Optional[Dict[str, Any]]:
        if self.template is None:
            return None

        prompt = self.template.build_llm_prompt(full_text)
        try:
            result = self.llm_client.extract_fields(prompt)
            return result
        except Exception as e:
            print(f"LLM extraction failed: {e}")
            return None

    def _extract_fields(
        self,
        paragraphs: List[Paragraph],
        llm_result: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, ExtractedField]:
        if self.template is None:
            return {}

        fields: Dict[str, ExtractedField] = {}
        field_mappings = self.template.get_field_mappings()

        sorted_mappings = sorted(field_mappings, key=lambda x: x.order)

        for fm in sorted_mappings:
            if fm.depends_on:
                all_deps_met = all(
                    fields.get(dep) and fields[dep].value is not None
                    for dep in fm.depends_on
                )
                if not all_deps_met:
                    fields[fm.field_name] = ExtractedField(
                        field_name=fm.field_name,
                        field_type=fm.field_type,
                        value=None,
                        confidence=0.0,
                        is_valid=False,
                        validation_errors=[f"依赖字段未满足: {fm.depends_on}"],
                    )
                    continue

            field = self.template.extract_field(
                fm.field_name, paragraphs, llm_result
            )
            fields[fm.field_name] = field

        return fields

    def _validate_fields(self, result: ExtractionResult) -> None:
        for name, field in result.fields.items():
            self.validator.validate_field(field)

        cross_errors = self.validator.check_cross_field_consistency(result.fields)
        if cross_errors:
            result.metadata["cross_field_errors"] = cross_errors

    def _calculate_confidence(self, result: ExtractionResult) -> None:
        fields = result.fields
        if not fields:
            result.overall_confidence = 0.0
            return

        total_confidence = sum(f.confidence for f in fields.values())
        avg_confidence = total_confidence / len(fields)

        field_count = len(fields)
        valid_count = sum(1 for f in fields.values() if f.is_valid)
        valid_rate = valid_count / field_count if field_count > 0 else 0

        result.overall_confidence = round(
            avg_confidence * 0.6 + valid_rate * 0.4, 3
        )

    def extract_field(
        self,
        field_name: str,
        paragraphs: List[Paragraph],
        llm_result: Optional[Dict[str, Any]] = None,
    ) -> ExtractedField:
        if self.template is None:
            raise ValueError("Template not set")
        return self.template.extract_field(field_name, paragraphs, llm_result)

    def update_field(
        self,
        result: ExtractionResult,
        field_name: str,
        new_value: Any,
        edited_by: str = "manual",
    ) -> ExtractedField:
        field = result.fields.get(field_name)
        if field is None:
            fm = self.template.get_field_mapping(field_name) if self.template else None
            field = ExtractedField(
                field_name=field_name,
                field_type=fm.field_type if fm else "string",
                value=new_value,
                raw_value=str(new_value),
                confidence=1.0,
                is_manual_edited=True,
                edited_at=datetime.now(),
                edited_by=edited_by,
            )
        else:
            field.value = new_value
            field.raw_value = str(new_value)
            field.confidence = 1.0
            field.is_manual_edited = True
            field.edited_at = datetime.now()
            field.edited_by = edited_by
            field.source_text = ""

        self.validator.validate_field(field)
        result.set_field(field_name, field)
        self._calculate_confidence(result)

        return field

    def reextract_field(
        self,
        result: ExtractionResult,
        field_name: str,
        use_llm: bool = False,
    ) -> ExtractedField:
        old_use_llm = self.use_llm
        try:
            self.use_llm = use_llm
            llm_result = None
            if use_llm:
                full_text = "\n\n".join(p.content for p in result.paragraphs)
                llm_result = self._call_llm_for_extraction(full_text)

            field = self._extract_fields(result.paragraphs, llm_result).get(field_name)
            if field:
                result.set_field(field_name, field)
                self.validator.validate_field(field)
                self._calculate_confidence(result)
                return field

            raise ValueError(f"Field {field_name} not found")
        finally:
            self.use_llm = old_use_llm

    def get_extraction_summary(self, result: ExtractionResult) -> Dict[str, Any]:
        validation_summary = self.validator.get_validation_summary(result.fields)

        para_type_counts: Dict[str, int] = {}
        for para in result.paragraphs:
            ptype = para.paragraph_type.value
            para_type_counts[ptype] = para_type_counts.get(ptype, 0) + 1

        low_confidence_fields = [
            {"field_name": name, "confidence": f.confidence}
            for name, f in result.fields.items()
            if f.confidence < self.llm_threshold
        ]

        manual_edited_count = sum(
            1 for f in result.fields.values() if f.is_manual_edited
        )

        return {
            "task_id": result.task_id,
            "document_id": result.document_id,
            "template_name": result.template_name,
            "document_type": result.document_type.value,
            "status": result.status,
            "overall_confidence": result.overall_confidence,
            "paragraph_count": len(result.paragraphs),
            "paragraph_types": para_type_counts,
            "field_count": len(result.fields),
            "validation": validation_summary,
            "low_confidence_fields": low_confidence_fields,
            "manual_edited_count": manual_edited_count,
            "processing_time": result.metadata.get("processing_time", 0),
        }
