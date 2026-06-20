from __future__ import annotations

import json
from datetime import datetime
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Union, TypeVar

from pydantic import BaseModel, Field, field_validator


T = TypeVar("T")


class FieldType(str, Enum):
    STRING = "string"
    INTEGER = "integer"
    FLOAT = "float"
    BOOLEAN = "boolean"
    DATE = "date"
    DATETIME = "datetime"
    MONEY = "money"
    LIST = "list"
    OBJECT = "object"
    TEXT = "text"


class ParagraphType(str, Enum):
    TITLE = "title"
    PARTY_INFO = "party_info"
    CASE_INFO = "case_info"
    CLAIM = "claim"
    FACT = "fact"
    EVIDENCE = "evidence"
    REASON = "reason"
    DECISION = "decision"
    SIGNATURE = "signature"
    ATTACHMENT = "attachment"
    CLAUSE = "clause"
    DEFINITION = "definition"
    OBLIGATION = "obligation"
    RIGHT = "right"
    LIABILITY = "liability"
    TERMINATION = "termination"
    DISPUTE = "dispute"
    OTHER = "other"


class DocumentType(str, Enum):
    INDICTMENT = "indictment"
    CONTRACT = "contract"
    JUDGMENT = "judgment"
    ARBITRATION = "arbitration"


class ValidationRule(BaseModel):
    rule_type: str
    params: Dict[str, Any] = Field(default_factory=dict)
    error_message: str = "校验失败"


class FieldMapping(BaseModel):
    field_name: str
    field_type: FieldType = FieldType.STRING
    display_name: str = ""
    description: str = ""
    required: bool = False
    default_value: Optional[Any] = None
    paragraph_types: List[ParagraphType] = Field(default_factory=list)
    keywords: List[str] = Field(default_factory=list)
    regex_patterns: List[str] = Field(default_factory=list)
    validation_rules: List[ValidationRule] = Field(default_factory=list)
    depends_on: List[str] = Field(default_factory=list)
    group: str = "default"
    order: int = 0

    @field_validator("display_name")
    def set_default_display_name(cls, v: str, info: Any) -> str:
        return v or info.data.get("field_name", "")


class Paragraph(BaseModel):
    id: str
    content: str
    paragraph_type: ParagraphType = ParagraphType.OTHER
    confidence: float = 0.0
    page_num: int = 1
    position: int = 0
    metadata: Dict[str, Any] = Field(default_factory=dict)


class ExtractedField(BaseModel):
    field_name: str
    field_type: FieldType = FieldType.STRING
    value: Optional[Any] = None
    raw_value: str = ""
    confidence: float = 0.0
    source_paragraphs: List[str] = Field(default_factory=list)
    source_text: str = ""
    is_valid: bool = True
    validation_errors: List[str] = Field(default_factory=list)
    is_manual_edited: bool = False
    edited_at: Optional[datetime] = None
    edited_by: str = ""
    metadata: Dict[str, Any] = Field(default_factory=dict)


class ExtractionResult(BaseModel):
    task_id: str
    document_id: str
    document_type: DocumentType
    template_name: str
    paragraphs: List[Paragraph] = Field(default_factory=list)
    fields: Dict[str, ExtractedField] = Field(default_factory=dict)
    overall_confidence: float = 0.0
    status: str = "pending"
    error_message: str = ""
    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)
    metadata: Dict[str, Any] = Field(default_factory=dict)

    def get_field(self, field_name: str) -> Optional[ExtractedField]:
        return self.fields.get(field_name)

    def set_field(self, field_name: str, field: ExtractedField) -> None:
        self.fields[field_name] = field
        self.updated_at = datetime.now()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "task_id": self.task_id,
            "document_id": self.document_id,
            "document_type": self.document_type.value,
            "template_name": self.template_name,
            "overall_confidence": self.overall_confidence,
            "status": self.status,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "fields": {
                name: {
                    "field_name": f.field_name,
                    "field_type": f.field_type.value,
                    "value": f.value,
                    "raw_value": f.raw_value,
                    "confidence": f.confidence,
                    "source_text": f.source_text,
                    "is_valid": f.is_valid,
                    "validation_errors": f.validation_errors,
                    "is_manual_edited": f.is_manual_edited,
                }
                for name, f in self.fields.items()
            },
            "metadata": self.metadata,
        }


class BatchTaskStatus(str, Enum):
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"
    RETRYING = "retrying"
    CANCELLED = "cancelled"


class BatchTask(BaseModel):
    task_id: str
    name: str
    document_type: DocumentType
    template_name: str
    documents: List[Dict[str, Any]] = Field(default_factory=list)
    status: BatchTaskStatus = BatchTaskStatus.PENDING
    total_count: int = 0
    success_count: int = 0
    failed_count: int = 0
    retry_count: int = 0
    max_retries: int = 3
    failed_documents: List[Dict[str, Any]] = Field(default_factory=list)
    results: List[ExtractionResult] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)
    completed_at: Optional[datetime] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)


class KPIData(BaseModel):
    total_documents: int = 0
    avg_confidence: float = 0.0
    manual_edit_rate: float = 0.0
    validation_pass_rate: float = 0.0
    consistency_rate: float = 0.0
    processing_speed: float = 0.0
    period_start: datetime
    period_end: datetime


class QualitySample(BaseModel):
    sample_id: str
    task_id: str
    document_id: str
    sampled_at: datetime = Field(default_factory=datetime.now)
    reviewer: str = ""
    reviewed: bool = False
    reviewed_at: Optional[datetime] = None
    review_result: str = ""
    review_comments: str = ""
    issues: List[str] = Field(default_factory=list)
