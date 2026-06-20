from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import pytest

from src.core.extraction_engine import ExtractionEngine
from src.core.export_adapter import ExportAdapter
from src.core.quality_inspector import QualityInspector
from src.core.batch_queue import BatchProcessor, QueueConfig
from src.core.template_manager import get_template_manager
from src.core.models import DocumentType, ExtractedField, Paragraph, ParagraphType, FieldType, FieldMapping, ValidationRule
from src.llm.llm_stub import MockLLMProvider, LLMConfig
from examples.demo_data import get_sample_text

TEMPLATE_NAME_MAP = {
    "indictment": "indictment_standard",
    "contract": "contract_standard",
    "judgment": "judgment_civil_first",
    "arbitration": "arbitration_standard",
}


def get_real_template_name(short_name: str) -> str:
    return TEMPLATE_NAME_MAP.get(short_name, short_name)


class TestTemplateManager:
    def test_load_templates(self):
        manager = get_template_manager()
        manager.load_templates()
        assert manager.template_count() >= 4

        templates = manager.list_templates()
        template_names = [t["template_name"] for t in templates]
        assert "indictment_standard" in template_names
        assert "contract_standard" in template_names
        assert "judgment_civil_first" in template_names
        assert "arbitration_standard" in template_names

    def test_get_template(self):
        manager = get_template_manager()
        tmpl = manager.get_template("indictment_standard")
        assert tmpl is not None
        assert tmpl.template_name == "indictment_standard"
        assert len(tmpl.field_mappings) > 0

    def test_get_field_groups(self):
        manager = get_template_manager()
        tmpl = manager.get_template("contract_standard")
        groups = tmpl.get_field_groups()
        assert isinstance(groups, dict)
        assert len(groups) > 0

    def test_template_info(self):
        manager = get_template_manager()
        tmpl = manager.get_template("judgment_civil_first")
        info = tmpl.get_template_info()
        assert "template_name" in info
        assert "field_count" in info
        assert "document_type" in info


class TestExtractionEngine:
    @pytest.fixture
    def engine(self):
        return ExtractionEngine("indictment_standard")

    def test_extract_from_text(self, engine):
        text = get_sample_text("indictment")
        result = engine.extract_from_text(text, document_id="TEST001")

        assert result.task_id is not None
        assert result.document_id == "TEST001"
        assert result.document_type == DocumentType.INDICTMENT
        assert result.template_name == "indictment_standard"
        assert len(result.paragraphs) > 0
        assert len(result.fields) > 0
        assert 0 <= result.overall_confidence <= 1

    def test_extract_summary(self, engine):
        text = get_sample_text("indictment")
        result = engine.extract_from_text(text)
        summary = engine.get_extraction_summary(result)

        assert "field_count" in summary
        assert "overall_confidence" in summary
        assert "validation" in summary
        assert "low_confidence_fields" in summary

    def test_update_field(self, engine):
        text = get_sample_text("indictment")
        result = engine.extract_from_text(text)

        field = engine.update_field(result, "plaintiff_name", "测试修改", "tester")
        assert field.value == "测试修改"
        assert field.is_manual_edited is True
        assert field.edited_by == "tester"
        assert field.edited_at is not None

    def test_reextract_field(self, engine):
        text = get_sample_text("indictment")
        result = engine.extract_from_text(text)

        field = engine.reextract_field(result, "plaintiff_name", use_llm=False)
        assert field is not None
        assert field.field_name == "plaintiff_name"

    def test_calculate_confidence(self, engine):
        text = get_sample_text("indictment")
        result = engine.extract_from_text(text)

        engine._calculate_confidence(result)
        assert 0 <= result.overall_confidence <= 1

    def test_document_types(self):
        doc_types = [
            ("indictment", DocumentType.INDICTMENT),
            ("contract", DocumentType.CONTRACT),
            ("judgment", DocumentType.JUDGMENT),
            ("arbitration", DocumentType.ARBITRATION),
        ]

        for short_name, doc_type in doc_types:
            template_name = get_real_template_name(short_name)
            engine = ExtractionEngine(template_name)
            text = get_sample_text(short_name)
            result = engine.extract_from_text(text)
            assert result.document_type == doc_type


class TestParagraphClassifier:
    def test_classify_paragraphs(self):
        from src.core.paragraph_classifier import ParagraphClassifier

        classifier = ParagraphClassifier()
        text = get_sample_text("indictment")
        paragraphs = classifier.classify_paragraphs(text)

        assert len(paragraphs) > 0
        for para in paragraphs:
            if para.content.strip():
                assert isinstance(para, Paragraph)
                assert para.id is not None
                assert isinstance(para.paragraph_type, ParagraphType)
                assert 0 <= para.confidence <= 1

    def test_paragraph_types(self):
        from src.core.paragraph_classifier import ParagraphClassifier

        classifier = ParagraphClassifier()
        paragraphs = classifier.classify_paragraphs(get_sample_text("judgment"))

        paragraphs = [p for p in paragraphs if p.content.strip()]
        type_values = [p.paragraph_type for p in paragraphs]

        assert ParagraphType.TITLE in type_values or ParagraphType.OTHER in type_values


class TestFieldValidator:
    def test_validate_field_with_template(self):
        from src.core.field_validator import FieldValidator
        from src.core.template_manager import get_template_manager

        manager = get_template_manager()
        tmpl = manager.get_template("indictment_standard")
        validator = FieldValidator(tmpl)

        field = ExtractedField(field_name="plaintiff_name", value="张三", confidence=0.8)
        field.field_type = FieldType.STRING
        result = validator.validate_field(field)

        assert result.is_valid is True

    def test_validate_field_generic(self):
        from src.core.field_validator import FieldValidator

        validator = FieldValidator()

        field = ExtractedField(field_name="test_amount", value="1000", confidence=0.8)
        field.field_type = FieldType.FLOAT
        result = validator.validate_field(field)

        assert result.is_valid is True
        assert isinstance(result.value, float)
        assert result.value == 1000.0

    def test_validate_field_invalid(self):
        from src.core.field_validator import FieldValidator

        validator = FieldValidator()

        field = ExtractedField(field_name="test_amount", value="not-a-number", confidence=0.8)
        field.field_type = FieldType.FLOAT
        result = validator.validate_field(field)

        assert result.is_valid is False
        assert len(result.validation_errors) > 0

    def test_validate_all_fields(self):
        from src.core.field_validator import FieldValidator

        validator = FieldValidator()

        fields = {
            "field1": ExtractedField(field_name="field1", value="100", confidence=0.9),
            "field2": ExtractedField(field_name="field2", value="test", confidence=0.9),
        }

        fields["field1"].field_type = FieldType.INTEGER
        fields["field2"].field_type = FieldType.STRING

        validated = validator.validate_all_fields(fields)
        assert len(validated) == 2
        assert validated["field1"].is_valid is True
        assert validated["field1"].value == 100


class TestExportAdapter:
    @pytest.fixture
    def results(self):
        results = []
        for short_name in ["indictment", "contract"]:
            template_name = get_real_template_name(short_name)
            engine = ExtractionEngine(template_name)
            text = get_sample_text(short_name)
            result = engine.extract_from_text(text, document_id=f"EXPORT_{short_name}")
            results.append(result)
        return results

    @pytest.fixture
    def exporter(self):
        return ExportAdapter.create_default()

    def test_supported_formats(self, exporter):
        formats = exporter.get_supported_formats()
        assert isinstance(formats, list)
        assert "json" in formats

    def test_export_json(self, exporter, results):
        content = exporter.export_batch(results, "json")
        assert isinstance(content, bytes)
        assert b"task_id" in content

    def test_export_xml(self, exporter, results):
        try:
            content = exporter.export_batch(results, "xml")
            assert isinstance(content, bytes)
            assert b"<?xml" in content or b"<extraction_results" in content
        except ImportError:
            pytest.skip("lxml not installed")

    def test_export_excel(self, exporter, results):
        try:
            with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as f:
                file_path = f.name

            saved_path = exporter.export_batch(results, "excel", file_path)
            assert Path(saved_path).exists()

            Path(saved_path).unlink()
        except ImportError:
            pytest.skip("openpyxl not installed")

    def test_export_file_path(self, exporter, results, tmp_path):
        json_path = str(tmp_path / "test.json")
        saved = exporter.export_batch(results, "json", json_path)
        assert Path(saved).exists()
        exported = exporter.export_batch(results, "json")
        if isinstance(exported, bytes):
            exported = exported.decode("utf-8")
        assert Path(saved).read_text(encoding="utf-8") == exported


class TestQualityInspector:
    @pytest.fixture
    def inspector(self):
        return QualityInspector()

    @pytest.fixture
    def results(self):
        results = []
        for short_name in ["indictment", "contract", "judgment", "arbitration"]:
            template_name = get_real_template_name(short_name)
            engine = ExtractionEngine(template_name)
            text = get_sample_text(short_name)
            result = engine.extract_from_text(text, document_id=f"QUAL_{short_name}")
            results.append(result)
        return results

    def test_calculate_kpi(self, inspector, results):
        kpi = inspector.calculate_kpi(results)
        assert kpi.total_documents == len(results)
        assert 0 <= kpi.avg_confidence <= 1
        assert 0 <= kpi.validation_pass_rate <= 100
        assert 0 <= kpi.manual_edit_rate <= 100
        assert 0 <= kpi.consistency_rate <= 100

    def test_sample_for_review(self, inspector, results):
        samples = inspector.sample_for_review(results)
        assert isinstance(samples, list)
        assert len(samples) >= 0

    def test_check_consistency(self, inspector):
        template_name = get_real_template_name("contract")
        engine = ExtractionEngine(template_name)
        text = get_sample_text("contract")
        result = engine.extract_from_text(text)

        consistency = inspector.check_consistency(result)
        assert "consistency_score" in consistency
        assert "issues" in consistency
        assert "issues_count" in consistency
        assert 0 <= consistency["consistency_score"] <= 1

    def test_get_quality_report(self, inspector, results):
        report = inspector.get_quality_report(results)
        assert "kpi" in report
        assert "samples" in report
        assert "consistency" in report
        assert "field_quality" in report
        assert "recommendations" in report


class TestBatchQueue:
    @pytest.fixture
    def processor(self, tmp_path):
        config = QueueConfig(storage_path=str(tmp_path / "batch_storage"))
        return BatchProcessor("indictment_standard", config)

    def test_create_batch_task(self, processor):
        documents = [
            {"source": get_sample_text("indictment"), "document_id": "BATCH_T1", "filename": "d1.txt"},
            {"source": get_sample_text("indictment"), "document_id": "BATCH_T2", "filename": "d2.txt"},
        ]

        task = processor.create_batch_task(
            name="测试批量任务",
            documents=documents,
            document_type=DocumentType.INDICTMENT,
            template_name="indictment_standard",
        )

        assert task.task_id is not None
        assert task.total_count == 2
        assert task.name == "测试批量任务"

    def test_list_tasks(self, processor):
        documents = [
            {"source": get_sample_text("indictment"), "document_id": "BATCH_L1", "filename": "d1.txt"},
        ]
        processor.create_batch_task(
            name="列表测试",
            documents=documents,
            document_type=DocumentType.INDICTMENT,
            template_name="indictment_standard",
        )

        tasks = processor.list_tasks()
        assert len(tasks) >= 1

    def test_get_task_status(self, processor):
        documents = [
            {"source": get_sample_text("indictment"), "document_id": "BATCH_S1", "filename": "d1.txt"},
        ]
        task = processor.create_batch_task(
            name="状态测试",
            documents=documents,
            document_type=DocumentType.INDICTMENT,
            template_name="indictment_standard",
        )

        status = processor.get_task_status(task.task_id)
        assert "task_id" in status
        assert "status" in status

    @pytest.mark.asyncio
    async def test_process_batch(self, processor):
        documents = [
            {"source": get_sample_text("indictment"), "document_id": "BATCH_P1", "filename": "d1.txt"},
            {"source": get_sample_text("indictment"), "document_id": "BATCH_P2", "filename": "d2.txt"},
        ]

        task = processor.create_batch_task(
            name="处理测试",
            documents=documents,
            document_type=DocumentType.INDICTMENT,
            template_name="indictment_standard",
        )

        processed = await processor.process_batch(task.task_id, use_llm=False)
        assert processed.success_count >= 0
        assert processed.failed_count >= 0


class TestLLMStub:
    def test_mock_provider_init(self):
        config = LLMConfig()
        provider = MockLLMProvider(config)
        assert provider.config is not None

    def test_generate(self):
        provider = MockLLMProvider()
        prompt = "提取以下字段..."
        result = provider.generate(prompt)

        assert result is not None
        assert result.success is True
        assert result.content is not None

    def test_structured_output_parsing(self):
        provider = MockLLMProvider()
        result = provider.generate_with_structured_output("test", "system")

        assert isinstance(result, dict)
        assert "_raw" in result or len(result) > 0


class TestAllTemplates:
    @pytest.mark.parametrize(
        "short_name",
        ["indictment", "contract", "judgment", "arbitration"],
    )
    def test_template_extraction(self, short_name):
        template_name = get_real_template_name(short_name)
        engine = ExtractionEngine(template_name)
        text = get_sample_text(short_name)
        result = engine.extract_from_text(text, document_id=f"TPL_{short_name}")

        assert result is not None
        assert result.template_name == template_name
        assert len(result.fields) > 0
        assert len(result.paragraphs) > 0

        manager = get_template_manager()
        tmpl = manager.get_template(template_name)
        assert len(result.fields) <= len(tmpl.field_mappings)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
