from __future__ import annotations

import asyncio
import json
import time
from abc import ABC, abstractmethod
from collections import deque
from datetime import datetime
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Deque, Dict, List, Optional, Union

from src.core.extraction_engine import ExtractionEngine
from src.core.models import (
    BatchTask,
    BatchTaskStatus,
    DocumentType,
    ExtractionResult,
)
from src.utils.common import generate_id
from src.utils.pdf_processor import PDFProcessor


@dataclass
class QueueConfig:
    max_concurrent: int = 3
    retry_delay: float = 5.0
    max_retries: int = 3
    queue_timeout: int = 3600
    storage_path: Optional[str] = None


@dataclass
class QueueItem:
    id: str
    document: Dict[str, Any]
    priority: int = 0
    retry_count: int = 0
    next_retry_at: float = 0.0
    last_error: str = ""
    result: Optional[ExtractionResult] = None
    status: str = "pending"
    created_at: float = field(default_factory=time.time)

    def is_ready(self) -> bool:
        return self.status == "pending" and time.time() >= self.next_retry_at

    def is_failed(self) -> bool:
        return self.status == "failed"

    def is_completed(self) -> bool:
        return self.status == "completed"


class BaseQueueStorage(ABC):
    @abstractmethod
    def save_task(self, task: BatchTask) -> None:
        pass

    @abstractmethod
    def load_task(self, task_id: str) -> Optional[BatchTask]:
        pass

    @abstractmethod
    def list_tasks(self, status: Optional[BatchTaskStatus] = None) -> List[BatchTask]:
        pass


class FileQueueStorage(BaseQueueStorage):
    def __init__(self, storage_path: str):
        self.storage_path = Path(storage_path)
        self.storage_path.mkdir(parents=True, exist_ok=True)

    def save_task(self, task: BatchTask) -> None:
        task_file = self.storage_path / f"{task.task_id}.json"
        with open(task_file, "w", encoding="utf-8") as f:
            json.dump(task.model_dump(), f, ensure_ascii=False, default=str)

    def load_task(self, task_id: str) -> Optional[BatchTask]:
        task_file = self.storage_path / f"{task_id}.json"
        if not task_file.exists():
            return None
        with open(task_file, "r", encoding="utf-8") as f:
            data = json.load(f)
        return BatchTask(**data)

    def list_tasks(self, status: Optional[BatchTaskStatus] = None) -> List[BatchTask]:
        tasks: List[BatchTask] = []
        for task_file in self.storage_path.glob("*.json"):
            with open(task_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            task = BatchTask(**data)
            if status and task.status != status:
                continue
            tasks.append(task)
        return sorted(tasks, key=lambda t: t.created_at, reverse=True)


class BatchProcessor:
    def __init__(
        self,
        template_name: str,
        config: Optional[QueueConfig] = None,
        storage: Optional[BaseQueueStorage] = None,
    ):
        self.config = config or QueueConfig()
        self.template_name = template_name
        self.engine = ExtractionEngine(template_name)

        self.storage = storage
        if self.config.storage_path and not self.storage:
            self.storage = FileQueueStorage(self.config.storage_path)

        self._tasks: Dict[str, BatchTask] = {}
        self._queue: Deque[QueueItem] = deque()
        self._active_tasks: Dict[str, QueueItem] = {}
        self._shutdown = False

        self.on_task_complete: Optional[Callable[[BatchTask], None]] = None
        self.on_task_failed: Optional[Callable[[BatchTask, Exception], None]] = None
        self.on_document_complete: Optional[Callable[[ExtractionResult], None]] = None
        self.on_document_failed: Optional[Callable[[str, Exception], None]] = None

    def create_batch_task(
        self,
        name: str,
        documents: List[Dict[str, Any]],
        document_type: DocumentType,
        template_name: Optional[str] = None,
        max_retries: int = 3,
    ) -> BatchTask:
        task = BatchTask(
            task_id=generate_id("batch_"),
            name=name,
            document_type=document_type,
            template_name=template_name or self.template_name,
            documents=documents,
            total_count=len(documents),
            max_retries=max_retries,
        )

        for i, doc in enumerate(documents):
            item = QueueItem(
                id=generate_id("item_"),
                document=doc,
                priority=len(documents) - i,
            )
            self._queue.append(item)

        self._tasks[task.task_id] = task

        if self.storage:
            self.storage.save_task(task)

        return task

    def add_documents_to_task(
        self,
        task_id: str,
        documents: List[Dict[str, Any]],
    ) -> None:
        task = self._get_task_or_raise(task_id)
        task.documents.extend(documents)
        task.total_count += len(documents)

        for doc in documents:
            item = QueueItem(
                id=generate_id("item_"),
                document=doc,
                priority=0,
            )
            self._queue.append(item)

        if self.storage:
            self.storage.save_task(task)

    async def process_batch(
        self,
        task_id: str,
        use_llm: bool = False,
    ) -> BatchTask:
        task = self._get_task_or_raise(task_id)
        task.status = BatchTaskStatus.PROCESSING
        task.updated_at = datetime.now()

        self.engine.enable_llm(use_llm)

        semaphore = asyncio.Semaphore(self.config.max_concurrent)
        task_items = list(self._queue)

        async def process_item(item: QueueItem) -> None:
            async with semaphore:
                if self._shutdown:
                    return

                while item.retry_count <= task.max_retries and not item.is_completed():
                    try:
                        result = await self._process_document(item.document)
                        item.result = result
                        item.status = "completed"
                        task.success_count += 1
                        task.results.append(result)

                        if self.on_document_complete:
                            self.on_document_complete(result)

                        break

                    except Exception as e:
                        item.retry_count += 1
                        item.last_error = str(e)

                        if item.retry_count <= task.max_retries:
                            item.next_retry_at = time.time() + self.config.retry_delay * (2 ** (item.retry_count - 1))
                            item.status = "pending"
                            task.retry_count += 1
                            await asyncio.sleep(self.config.retry_delay)
                        else:
                            item.status = "failed"
                            task.failed_count += 1
                            task.failed_documents.append({
                                "document": item.document,
                                "error": str(e),
                                "retry_count": item.retry_count,
                            })

                            if self.on_document_failed:
                                self.on_document_failed(item.id, e)

                        if self._shutdown:
                            return

                task.updated_at = datetime.now()

        tasks = [process_item(item) for item in task_items]
        await asyncio.gather(*tasks)

        if task.failed_count == 0:
            task.status = BatchTaskStatus.COMPLETED
        else:
            task.status = BatchTaskStatus.FAILED

        task.completed_at = datetime.now()

        if self.on_task_complete:
            self.on_task_complete(task)

        if self.storage:
            self.storage.save_task(task)

        return task

    async def _process_document(self, document: Dict[str, Any]) -> ExtractionResult:
        source = document.get("source")
        if source and isinstance(source, (str, bytes)):
            return self.engine.extract_from_pdf(
                source,
                document_id=document.get("document_id"),
            )
        elif "text" in document:
            return self.engine.extract_from_text(
                document["text"],
                pages_text=document.get("pages_text"),
                document_id=document.get("document_id"),
            )
        elif "file_path" in document:
            return self.engine.extract_from_pdf(
                document["file_path"],
                document_id=document.get("document_id"),
            )
        else:
            raise ValueError("Document must contain 'source', 'text', or 'file_path'")

    def retry_failed_documents(
        self,
        task_id: str,
        force_retry: bool = False,
    ) -> BatchTask:
        task = self._get_task_or_raise(task_id)

        failed_docs = [
            fd for fd in task.failed_documents
            if force_retry or fd.get("retry_count", 0) < task.max_retries
        ]

        if not failed_docs:
            return task

        task.status = BatchTaskStatus.RETRYING
        task.updated_at = datetime.now()

        for fd in failed_docs:
            item = QueueItem(
                id=generate_id("retry_"),
                document=fd["document"],
                retry_count=fd.get("retry_count", 0),
                priority=100,
            )
            self._queue.appendleft(item)

        task.failed_documents = [
            fd for fd in task.failed_documents
            if fd not in failed_docs
        ]

        if self.storage:
            self.storage.save_task(task)

        return task

    def get_task_status(self, task_id: str) -> Dict[str, Any]:
        task = self._get_task_or_raise(task_id)

        return {
            "task_id": task.task_id,
            "name": task.name,
            "status": task.status.value,
            "total_count": task.total_count,
            "success_count": task.success_count,
            "failed_count": task.failed_count,
            "retry_count": task.retry_count,
            "progress": round(
                (task.success_count + task.failed_count) / task.total_count * 100, 2
            ) if task.total_count > 0 else 0,
            "created_at": task.created_at.isoformat(),
            "updated_at": task.updated_at.isoformat(),
            "completed_at": task.completed_at.isoformat() if task.completed_at else None,
        }

    def list_tasks(self, status: Optional[BatchTaskStatus] = None) -> List[Dict[str, Any]]:
        if self.storage:
            tasks = self.storage.list_tasks(status)
        else:
            tasks = list(self._tasks.values())
            if status:
                tasks = [t for t in tasks if t.status == status]

        return [
            {
                "task_id": t.task_id,
                "name": t.name,
                "status": t.status.value,
                "total_count": t.total_count,
                "success_count": t.success_count,
                "failed_count": t.failed_count,
                "created_at": t.created_at.isoformat(),
            }
            for t in sorted(tasks, key=lambda t: t.created_at, reverse=True)
        ]

    def cancel_task(self, task_id: str) -> None:
        task = self._get_task_or_raise(task_id)
        task.status = BatchTaskStatus.CANCELLED
        task.updated_at = datetime.now()

        self._shutdown = True

        if self.storage:
            self.storage.save_task(task)

    def get_failed_documents(self, task_id: str) -> List[Dict[str, Any]]:
        task = self._get_task_or_raise(task_id)
        return task.failed_documents

    def get_task_results(self, task_id: str) -> List[ExtractionResult]:
        task = self._get_task_or_raise(task_id)
        return task.results

    def get_task_result_summary(self, task_id: str) -> Dict[str, Any]:
        task = self._get_task_or_raise(task_id)
        results = task.results

        if not results:
            return {
                "task_id": task.task_id,
                "total_documents": task.total_count,
                "success_count": task.success_count,
                "failed_count": task.failed_count,
                "avg_confidence": 0,
                "avg_processing_time": 0,
            }

        confidences = [r.overall_confidence for r in results]
        processing_times = [
            r.metadata.get("processing_time", 0) for r in results
        ]

        return {
            "task_id": task.task_id,
            "total_documents": task.total_count,
            "success_count": task.success_count,
            "failed_count": task.failed_count,
            "avg_confidence": round(sum(confidences) / len(confidences), 3),
            "min_confidence": round(min(confidences), 3),
            "max_confidence": round(max(confidences), 3),
            "avg_processing_time": round(sum(processing_times) / len(processing_times), 3),
            "total_processing_time": round(sum(processing_times), 3),
        }

    def _get_task_or_raise(self, task_id: str) -> BatchTask:
        task = self._tasks.get(task_id)
        if task is None and self.storage:
            task = self.storage.load_task(task_id)
            if task:
                self._tasks[task_id] = task

        if task is None:
            raise ValueError(f"Batch task not found: {task_id}")

        return task

    def shutdown(self) -> None:
        self._shutdown = True

    async def process_batch_sync(
        self,
        task_id: str,
        use_llm: bool = False,
    ) -> BatchTask:
        return await self.process_batch(task_id, use_llm)

    def process_batch_direct(
        self,
        task_id: str,
        use_llm: bool = False,
    ) -> BatchTask:
        return asyncio.run(self.process_batch(task_id, use_llm))
