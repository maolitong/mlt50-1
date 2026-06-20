from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.core.extraction_engine import ExtractionEngine
from src.core.export_adapter import ExportAdapter
from src.core.quality_inspector import QualityInspector
from src.core.batch_queue import BatchProcessor, QueueConfig
from examples.demo_data import get_sample_text


def example_1_single_extraction():
    print("=" * 60)
    print("示例 1: 单文档抽取")
    print("=" * 60)

    template_name = "indictment_standard"
    text = get_sample_text("indictment")

    engine = ExtractionEngine(template_name)
    result = engine.extract_from_text(text, document_id="DOC001")

    print(f"\n任务ID: {result.task_id}")
    print(f"文书类型: {result.document_type.value}")
    print(f"总体置信度: {result.overall_confidence:.2%}")
    print(f"抽取字段数: {len(result.fields)}")
    print(f"段落数: {len(result.paragraphs)}")

    print("\n抽取的关键字段:")
    for field_name, field in result.fields.items():
        if field.value:
            print(f"  {field_name}: {field.value} (置信度: {field.confidence:.0%})")

    print("\n段落分类结果（前5个）:")
    for para in result.paragraphs[:5]:
        print(f"  [{para.paragraph_type.value}] P{para.page_num} ({para.confidence:.0%}): {para.content[:50]}...")

    return result


def example_2_field_update_and_reextract():
    print("\n" + "=" * 60)
    print("示例 2: 字段更新与重新抽取")
    print("=" * 60)

    result = example_1_single_extraction()
    engine = ExtractionEngine("indictment_standard")

    print("\n更新字段 'plaintiff_name'...")
    field = engine.update_field(result, "plaintiff_name", "张三（修改）", "tester")
    print(f"更新后的值: {field.value}")
    print(f"是否已编辑: {field.is_manual_edited}")
    print(f"更新后置信度: {result.overall_confidence:.2%}")

    print("\n使用LLM重新抽取 'claim_amount'...")
    try:
        field = engine.reextract_field(result, "claim_amount", use_llm=True)
        print(f"重新抽取的值: {field.value}")
        print(f"置信度: {field.confidence:.0%}")
    except Exception as e:
        print(f"重新抽取提示: {e}")

    return result


def example_3_export():
    print("\n" + "=" * 60)
    print("示例 3: 多格式导出")
    print("=" * 60)

    result = example_1_single_extraction()
    exporter = ExportAdapter.create_default()
    output_dir = Path(__file__).parent / "output"
    output_dir.mkdir(exist_ok=True)

    formats = ["json", "xml", "excel"]
    for fmt in formats:
        ext = "xlsx" if fmt == "excel" else fmt
        file_path = str(output_dir / f"result.{ext}")
        try:
            saved_path = exporter.export_batch([result], fmt, file_path)
            print(f"✓ {fmt.upper()} 导出成功: {saved_path}")
        except ImportError as e:
            print(f"✗ {fmt.upper()} 导出需要额外依赖: {e}")

    return result


def example_4_quality_inspection():
    print("\n" + "=" * 60)
    print("示例 4: 质量检查与KPI计算")
    print("=" * 60)

    TEMPLATE_MAP = {
        "indictment": "indictment_standard",
        "contract": "contract_standard",
        "judgment": "judgment_civil_first",
        "arbitration": "arbitration_standard",
    }
    results = []
    for doc_type in ["indictment", "contract", "judgment", "arbitration"]:
        text = get_sample_text(doc_type)
        template_name = TEMPLATE_MAP[doc_type]
        engine = ExtractionEngine(template_name)
        result = engine.extract_from_text(text, document_id=f"DOC_{doc_type}")
        results.append(result)
        print(f"✓ {doc_type}: 置信度 {result.overall_confidence:.2%}, 字段 {len(result.fields)}")

    inspector = QualityInspector()

    print("\nKPI 统计:")
    kpi = inspector.calculate_kpi(results)
    avg_fields = sum(len(r.fields) for r in results) / len(results) if results else 0
    low_conf_docs = sum(1 for r in results if r.overall_confidence < 0.5)
    print(f"  总文档数: {kpi.total_documents}")
    print(f"  平均置信度: {kpi.avg_confidence:.2%}")
    print(f"  平均字段数: {avg_fields:.1f}")
    print(f"  校验通过率: {kpi.validation_pass_rate:.1f}%")
    print(f"  人工编辑率: {kpi.manual_edit_rate:.1f}%")
    print(f"  一致性率: {kpi.consistency_rate:.1f}%")
    print(f"  低置信度文档数: {low_conf_docs}")

    print("\n质量报告摘要:")
    report = inspector.get_quality_report(results)
    print(f"  平均一致性得分: {report['consistency']['avg_consistency_score']:.2%}")
    print(f"  不一致文档数: {report['consistency']['inconsistent_count']}")
    field_quality = report["field_quality"]
    low_conf_fields = sorted(
        [(k, v) for k, v in field_quality.items() if v["avg_confidence"] < 0.5],
        key=lambda x: x[1]["avg_confidence"]
    )[:5]
    if low_conf_fields:
        print(f"  低置信度字段 TOP5: {', '.join([f[0] for f in low_conf_fields])}")
    print(f"  建议数: {len(report['recommendations'])}")
    if report["recommendations"]:
        print(f"  首要建议: {report['recommendations'][0]}")

    print("\n抽检建议:")
    samples = inspector.sample_for_review(results)
    if samples:
        print(f"  建议抽检 {len(samples)} 个文档:")
        for s in samples[:3]:
            print(f"    - {s.document_id}")
    else:
        print("  暂无需抽检")

    return results


def example_5_consistency_check():
    print("\n" + "=" * 60)
    print("示例 5: 跨字段一致性检查")
    print("=" * 60)

    result = example_1_single_extraction()
    inspector = QualityInspector()

    consistency = inspector.check_consistency(result)
    print(f"\n一致性得分: {consistency['consistency_score']:.2%}")
    print(f"发现问题数: {consistency['issues_count']}")
    if consistency["issues"]:
        print("\n问题列表:")
        for i, issue in enumerate(consistency["issues"][:5], 1):
            print(f"  {i}. {issue}")

    return result


def example_6_batch_processing():
    print("\n" + "=" * 60)
    print("示例 6: 批处理与失败重试")
    print("=" * 60)

    template_name = "indictment_standard"
    config = QueueConfig(storage_path=str(Path(__file__).parent / "batch_storage"))
    processor = BatchProcessor(template_name, config)

    documents = [
        {"source": get_sample_text("indictment"), "document_id": "BATCH_001", "filename": "doc1.txt"},
        {"source": get_sample_text("indictment"), "document_id": "BATCH_002", "filename": "doc2.txt"},
        {"source": get_sample_text("indictment"), "document_id": "BATCH_003", "filename": "doc3.txt"},
    ]

    from src.core.models import DocumentType

    task = processor.create_batch_task(
        name="批量测试任务",
        documents=documents,
        document_type=DocumentType.INDICTMENT,
        template_name=template_name,
    )

    print(f"\n创建批处理任务: {task.task_id}")
    print(f"任务名称: {task.name}")
    print(f"文档总数: {task.total_count}")

    import asyncio

    status = processor.get_task_status(task.task_id)
    print(f"\n处理前状态: {status['status']}")
    print(f"进度: {status['progress']}%")

    print("\n开始处理...")
    processed_task = asyncio.run(processor.process_batch(task.task_id, use_llm=False))

    print(f"\n处理完成:")
    print(f"  状态: {processed_task.status.value}")
    print(f"  成功: {processed_task.success_count}")
    print(f"  失败: {processed_task.failed_count}")
    print(f"  重试: {processed_task.retry_count}")

    if processed_task.results:
        print(f"\n第一个结果置信度: {processed_task.results[0].overall_confidence:.2%}")

    status = processor.get_task_status(task.task_id)
    print(f"\n处理后状态: {status['status']}")
    print(f"成功: {status['success_count']}, 失败: {status['failed_count']}")

    return processor


def example_7_template_plugin_development():
    print("\n" + "=" * 60)
    print("示例 7: 模板插件开发（新增文书类型）")
    print("=" * 60)

    from src.core.template_manager import get_template_manager
    from src.templates.base import BaseTemplate
    from src.core.models import FieldMapping, FieldType, ParagraphType, DocumentType

    print("\n已有模板:")
    manager = get_template_manager()
    for tmpl in manager.list_templates():
        print(f"  - {tmpl['template_name']}: {tmpl['description']} ({tmpl['field_count']}个字段)")

    print("\n新增自定义模板示例:")
    print("""
    # 在 src/templates/ 目录下创建 my_document.py:
    from src.templates.base import BaseTemplate
    from src.core.models import FieldMapping, FieldType, ParagraphType, DocumentType

    class MyDocumentTemplate(BaseTemplate):
        template_name = "my_document"
        document_type = DocumentType.OTHER
        description = "我的自定义文书"
        template_version = "1.0.0"

        field_mappings = [
            FieldMapping(
                field_name="doc_title",
                display_name="文书标题",
                field_type=FieldType.TEXT,
                required=True,
                description="文书的主标题",
                patterns=[r"^(.{1,50})$"],
                paragraph_types=[ParagraphType.TITLE],
                order=1,
            ),
            # 更多字段...
        ]

        @classmethod
        def _rule_based_extract(cls, field_mapping, paragraphs):
            # 自定义抽取逻辑
            pass

    然后自动被 TemplateManager 扫描加载，无需修改核心代码！
    """)


def run_all_examples():
    print("📚 法律文书要素抽取系统 - 使用示例")
    print("=" * 60)

    try:
        example_1_single_extraction()
        example_2_field_update_and_reextract()
        example_3_export()
        example_4_quality_inspection()
        example_5_consistency_check()
        example_6_batch_processing()
        example_7_template_plugin_development()

        print("\n" + "=" * 60)
        print("✅ 所有示例运行完成！")
        print("=" * 60)
        print("\n启动Web服务:")
        print("  cd src/ui && uvicorn app:app --reload")
        print("  访问 http://localhost:8000")

    except Exception as e:
        import traceback

        traceback.print_exc()
        print(f"\n❌ 示例运行出错: {e}")


if __name__ == "__main__":
    run_all_examples()
