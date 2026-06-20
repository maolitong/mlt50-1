from __future__ import annotations

import io
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Union

try:
    import pdfplumber
    from pypdf import PdfReader
except ImportError:
    pdfplumber = None
    PdfReader = None


@dataclass
class PDFPage:
    page_num: int
    text: str
    height: float = 0
    width: float = 0


@dataclass
class PDFDocument:
    file_path: Optional[str] = None
    pages: List[PDFPage] = field(default_factory=list)
    total_pages: int = 0

    @property
    def full_text(self) -> str:
        return "\n\n".join(page.text for page in self.pages)

    def get_page_text(self, page_num: int) -> str:
        if 1 <= page_num <= self.total_pages:
            return self.pages[page_num - 1].text
        return ""


class PDFProcessor:
    @staticmethod
    def load(file_path: Union[str, Path, bytes]) -> PDFDocument:
        if isinstance(file_path, bytes):
            return PDFProcessor._load_from_bytes(file_path)
        return PDFProcessor._load_from_path(str(file_path))

    @staticmethod
    def _load_from_path(file_path: str) -> PDFDocument:
        if pdfplumber is None:
            raise ImportError("pdfplumber is required for PDF processing")

        pages: List[PDFPage] = []
        with pdfplumber.open(file_path) as pdf:
            for i, page in enumerate(pdf.pages, 1):
                text = page.extract_text() or ""
                pages.append(PDFPage(
                    page_num=i,
                    text=text,
                    height=page.height or 0,
                    width=page.width or 0
                ))

        return PDFDocument(
            file_path=file_path,
            pages=pages,
            total_pages=len(pages)
        )

    @staticmethod
    def _load_from_bytes(content: bytes) -> PDFDocument:
        if pdfplumber is None:
            raise ImportError("pdfplumber is required for PDF processing")

        pages: List[PDFPage] = []
        with pdfplumber.open(io.BytesIO(content)) as pdf:
            for i, page in enumerate(pdf.pages, 1):
                text = page.extract_text() or ""
                pages.append(PDFPage(
                    page_num=i,
                    text=text,
                    height=page.height or 0,
                    width=page.width or 0
                ))

        return PDFDocument(
            pages=pages,
            total_pages=len(pages)
        )

    @staticmethod
    def get_metadata(file_path: Union[str, Path]) -> dict:
        if PdfReader is None:
            raise ImportError("pypdf is required for reading PDF metadata")

        reader = PdfReader(str(file_path))
        metadata = reader.metadata or {}
        return {
            "title": metadata.get("/Title", ""),
            "author": metadata.get("/Author", ""),
            "subject": metadata.get("/Subject", ""),
            "creator": metadata.get("/Creator", ""),
            "producer": metadata.get("/Producer", ""),
            "total_pages": len(reader.pages)
        }

    @staticmethod
    def extract_text(file_path: Union[str, Path]) -> str:
        doc = PDFProcessor.load(file_path)
        return doc.full_text
