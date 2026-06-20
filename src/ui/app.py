from __future__ import annotations

import io
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Optional

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from fastapi import FastAPI, File, Form, UploadFile, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel
from starlette.requests import Request

from src.core.batch_queue import BatchProcessor, QueueConfig
from src.core.export_adapter import ExportAdapter
from src.core.extraction_engine import ExtractionEngine
from src.core.models import DocumentType
from src.core.quality_inspector import QualityInspector
from src.core.template_manager import get_template_manager

app = FastAPI(title="法律文书要素抽取与校对系统", version="1.0.0")

BASE_DIR = Path(__file__).parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

static_dir = BASE_DIR / "static"
static_dir.mkdir(exist_ok=True)
app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

upload_dir = BASE_DIR / "uploads"
upload_dir.mkdir(exist_ok=True)

extraction_engines: dict[str, ExtractionEngine] = {}
batch_processors: dict[str, BatchProcessor] = {}
quality_inspector = QualityInspector()
export_adapter = ExportAdapter.create_default()

template_manager = get_template_manager()
template_manager.load_templates()

_extraction_cache: dict[str, dict] = {}


class FieldUpdateRequest(BaseModel):
    task_id: str
    field_name: str
    new_value: str
    edited_by: str = "ui_user"


class ExportRequest(BaseModel):
    task_ids: list[str]
    format: str = "json"
    file_path: Optional[str] = None


def get_extraction_engine(template_name: str) -> ExtractionEngine:
    if template_name not in extraction_engines:
        extraction_engines[template_name] = ExtractionEngine(template_name)
    return extraction_engines[template_name]


def get_batch_processor(template_name: str) -> BatchProcessor:
    if template_name not in batch_processors:
        config = QueueConfig(storage_path=str(BASE_DIR / "batch_storage"))
        batch_processors[template_name] = BatchProcessor(template_name, config)
    return batch_processors[template_name]


@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    templates_list = template_manager.list_templates()
    document_types = [dt.value for dt in DocumentType]
    return templates.TemplateResponse(
        "index.html",
        {
            "request": request,
            "templates": templates_list,
            "document_types": document_types,
        },
    )


@app.get("/review/{task_id}", response_class=HTMLResponse)
async def review_page(request: Request, task_id: str):
    cached = _extraction_cache.get(task_id)
    if not cached:
        raise HTTPException(status_code=404, detail="Task not found")

    result = cached.get("result")
    pdf_content = cached.get("pdf_content")
    template = template_manager.get_template(result.template_name)

    field_groups = {}
    if template:
        field_groups = template.get_field_groups()

    field_groups_data = []
    for group_name, field_mappings in field_groups.items():
        group_fields = []
        for fm in field_mappings:
            field = result.fields.get(fm.field_name)
            group_fields.append(
                {
                    "field_name": fm.field_name,
                    "display_name": fm.display_name,
                    "field_type": fm.field_type.value,
                    "value": field.value if field else None,
                    "raw_value": field.raw_value if field else "",
                    "confidence": field.confidence if field else 0,
                    "is_valid": field.is_valid if field else True,
                    "is_manual_edited": field.is_manual_edited if field else False,
                    "validation_errors": field.validation_errors if field else [],
                    "source_text": field.source_text if field else "",
                    "required": fm.required,
                    "description": fm.description,
                }
            )
        field_groups_data.append({"name": group_name, "fields": group_fields})

    paragraphs = [
        {
            "id": p.id,
            "content": p.content,
            "type": p.paragraph_type.value,
            "confidence": p.confidence,
            "page_num": p.page_num,
        }
        for p in result.paragraphs
    ]

    summary = {
        "task_id": result.task_id,
        "document_id": result.document_id,
        "document_type": result.document_type.value,
        "template_name": result.template_name,
        "overall_confidence": result.overall_confidence,
        "status": result.status,
        "field_count": len(result.fields),
        "valid_fields": sum(1 for f in result.fields.values() if f.is_valid),
        "invalid_fields": sum(1 for f in result.fields.values() if not f.is_valid),
        "manual_edited": sum(1 for f in result.fields.values() if f.is_manual_edited),
        "low_confidence": sum(1 for f in result.fields.values() if f.confidence < 0.5),
        "processing_time": result.metadata.get("processing_time", 0),
    }

    return templates.TemplateResponse(
        "review.html",
        {
            "request": request,
            "task_id": task_id,
            "summary": summary,
            "field_groups": field_groups_data,
            "paragraphs": paragraphs,
            "has_pdf": pdf_content is not None,
        },
    )


@app.post("/api/extract")
async def extract_document(
    template_name: str = Form(...),
    file: UploadFile = File(...),
):
    try:
        content = await file.read()
        engine = get_extraction_engine(template_name)

        result = engine.extract_from_pdf(content)

        _extraction_cache[result.task_id] = {
            "result": result,
            "pdf_content": content,
            "filename": file.filename,
            "template_name": template_name,
        }

        summary = engine.get_extraction_summary(result)

        return JSONResponse(
            {
                "success": True,
                "task_id": result.task_id,
                "summary": summary,
            }
        )
    except Exception as e:
        return JSONResponse(
            {"success": False, "error": str(e)}, status_code=500
        )


@app.post("/api/extract/text")
async def extract_from_text(
    template_name: str = Form(...),
    text: str = Form(...),
    document_id: Optional[str] = Form(None),
):
    try:
        engine = get_extraction_engine(template_name)
        result = engine.extract_from_text(text, document_id=document_id)

        _extraction_cache[result.task_id] = {
            "result": result,
            "pdf_content": None,
            "filename": None,
            "template_name": template_name,
        }

        summary = engine.get_extraction_summary(result)

        return JSONResponse(
            {
                "success": True,
                "task_id": result.task_id,
                "summary": summary,
            }
        )
    except Exception as e:
        return JSONResponse(
            {"success": False, "error": str(e)}, status_code=500
        )


@app.get("/api/result/{task_id}")
async def get_extraction_result(task_id: str):
    cached = _extraction_cache.get(task_id)
    if not cached:
        raise HTTPException(status_code=404, detail="Task not found")

    result = cached["result"]
    template = template_manager.get_template(result.template_name)
    engine = get_extraction_engine(result.template_name)
    summary = engine.get_extraction_summary(result)

    return JSONResponse(
        {
            "result": result.model_dump(),
            "summary": summary,
            "template_info": template.get_template_info() if template else None,
        }
    )


@app.get("/api/pdf/{task_id}")
async def get_pdf(task_id: str):
    cached = _extraction_cache.get(task_id)
    if not cached or not cached.get("pdf_content"):
        raise HTTPException(status_code=404, detail="PDF not found")

    return StreamingResponse(
        io.BytesIO(cached["pdf_content"]),
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="{cached.get("filename", "document.pdf")}"'
        },
    )


@app.post("/api/field/update")
async def update_field(request: FieldUpdateRequest):
    try:
        cached = _extraction_cache.get(request.task_id)
        if not cached:
            raise HTTPException(status_code=404, detail="Task not found")

        result = cached["result"]
        engine = get_extraction_engine(result.template_name)

        field = engine.update_field(
            result, request.field_name, request.new_value, request.edited_by
        )

        return JSONResponse(
            {
                "success": True,
                "field": {
                    "field_name": field.field_name,
                    "value": field.value,
                    "is_valid": field.is_valid,
                    "confidence": field.confidence,
                    "is_manual_edited": field.is_manual_edited,
                    "validation_errors": field.validation_errors,
                },
                "overall_confidence": result.overall_confidence,
            }
        )
    except Exception as e:
        return JSONResponse(
            {"success": False, "error": str(e)}, status_code=500
        )


@app.post("/api/field/reextract")
async def reextract_field(
    task_id: str = Form(...),
    field_name: str = Form(...),
    use_llm: bool = Form(False),
):
    try:
        cached = _extraction_cache.get(task_id)
        if not cached:
            raise HTTPException(status_code=404, detail="Task not found")

        result = cached["result"]
        engine = get_extraction_engine(result.template_name)

        field = engine.reextract_field(result, field_name, use_llm)

        return JSONResponse(
            {
                "success": True,
                "field": {
                    "field_name": field.field_name,
                    "value": field.value,
                    "raw_value": field.raw_value,
                    "confidence": field.confidence,
                    "is_valid": field.is_valid,
                    "source_text": field.source_text,
                    "validation_errors": field.validation_errors,
                },
                "overall_confidence": result.overall_confidence,
            }
        )
    except Exception as e:
        return JSONResponse(
            {"success": False, "error": str(e)}, status_code=500
        )


@app.get("/api/templates")
async def list_templates(document_type: Optional[str] = None):
    dt = DocumentType(document_type) if document_type else None
    templates = template_manager.list_templates(dt)
    return JSONResponse({"templates": templates})


@app.get("/api/batch/tasks")
async def list_batch_tasks(status: Optional[str] = None):
    all_tasks = []
    for processor in batch_processors.values():
        tasks = processor.list_tasks(status)
        all_tasks.extend(tasks)
    return JSONResponse({"tasks": all_tasks})


@app.post("/api/batch/create")
async def create_batch_task(
    name: str = Form(...),
    document_type: str = Form(...),
    template_name: str = Form(...),
    files: list[UploadFile] = File(...),
):
    try:
        processor = get_batch_processor(template_name)

        documents = []
        for file in files:
            content = await file.read()
            documents.append(
                {
                    "source": content,
                    "filename": file.filename,
                    "document_id": file.filename,
                }
            )

        task = processor.create_batch_task(
            name=name,
            documents=documents,
            document_type=DocumentType(document_type),
            template_name=template_name,
        )

        return JSONResponse(
            {
                "success": True,
                "task_id": task.task_id,
                "total_count": task.total_count,
            }
        )
    except Exception as e:
        return JSONResponse(
            {"success": False, "error": str(e)}, status_code=500
        )


@app.post("/api/batch/process/{task_id}")
async def process_batch_task(task_id: str, use_llm: bool = False):
    try:
        processor = None
        template_name = None

        for tmpl_name, proc in batch_processors.items():
            try:
                task_info = proc.get_task_status(task_id)
                processor = proc
                template_name = tmpl_name
                break
            except ValueError:
                continue

        if not processor:
            raise HTTPException(status_code=404, detail="Task not found")

        import asyncio

        task = await processor.process_batch(task_id, use_llm)

        for result in task.results:
            _extraction_cache[result.task_id] = {
                "result": result,
                "pdf_content": None,
                "filename": None,
                "template_name": template_name,
            }

        return JSONResponse(
            {
                "success": True,
                "status": task.status.value,
                "success_count": task.success_count,
                "failed_count": task.failed_count,
            }
        )
    except Exception as e:
        return JSONResponse(
            {"success": False, "error": str(e)}, status_code=500
        )


@app.get("/api/batch/{task_id}/status")
async def get_batch_status(task_id: str):
    for processor in batch_processors.values():
        try:
            status = processor.get_task_status(task_id)
            return JSONResponse(status)
        except ValueError:
            continue
    raise HTTPException(status_code=404, detail="Task not found")


@app.post("/api/export")
async def export_results(request: ExportRequest):
    try:
        results = []
        for task_id in request.task_ids:
            cached = _extraction_cache.get(task_id)
            if cached:
                results.append(cached["result"])

        if not results:
            raise HTTPException(status_code=404, detail="No results found")

        if request.file_path:
            file_path = export_adapter.export_batch(
                results, request.format, request.file_path
            )
            return JSONResponse(
                {"success": True, "file_path": file_path, "format": request.format}
            )
        else:
            content = export_adapter.export_batch(results, request.format)
            media_types = {
                "json": "application/json",
                "xml": "application/xml",
                "excel": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            }
            return StreamingResponse(
                io.BytesIO(content) if isinstance(content, bytes) else io.BytesIO(content.encode()),
                media_type=media_types.get(request.format, "application/octet-stream"),
                headers={
                    "Content-Disposition": f"attachment; filename=extraction_results.{request.format}"
                },
            )
    except Exception as e:
        return JSONResponse(
            {"success": False, "error": str(e)}, status_code=500
        )


@app.get("/api/quality/kpi")
async def get_quality_kpi(task_id: Optional[str] = None):
    results = []
    if task_id:
        cached = _extraction_cache.get(task_id)
        if cached:
            results = [cached["result"]]
    else:
        results = [c["result"] for c in _extraction_cache.values()]

    kpi = quality_inspector.calculate_kpi(results)
    return JSONResponse(kpi.model_dump())


@app.get("/api/quality/report")
async def get_quality_report():
    results = [c["result"] for c in _extraction_cache.values()]
    if not results:
        return JSONResponse({"message": "No results available"})

    report = quality_inspector.get_quality_report(results)
    return JSONResponse(report)


@app.get("/api/consistency/{task_id}")
async def check_consistency(task_id: str):
    cached = _extraction_cache.get(task_id)
    if not cached:
        raise HTTPException(status_code=404, detail="Task not found")

    result = quality_inspector.check_consistency(cached["result"])
    return JSONResponse(result)


@app.get("/api/export/formats")
async def get_export_formats():
    return JSONResponse({"formats": export_adapter.get_supported_formats()})


@app.get("/health")
async def health_check():
    return {
        "status": "healthy",
        "templates_loaded": template_manager.template_count(),
        "cached_results": len(_extraction_cache),
        "supported_export_formats": export_adapter.get_supported_formats(),
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8000, reload=True)
