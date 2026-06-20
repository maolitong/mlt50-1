from __future__ import annotations

import importlib
import inspect
import pkgutil
from pathlib import Path
from typing import Any, Dict, List, Optional, Type

from src.core.models import DocumentType
from src.templates.base import BaseTemplate


class TemplateManager:
    _instance: Optional["TemplateManager"] = None
    _templates: Dict[str, Type[BaseTemplate]] = {}
    _initialized: bool = False

    def __new__(cls) -> "TemplateManager":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(self) -> None:
        if not self._initialized:
            self._initialized = True
            self._templates = {}
            self._template_paths: List[str] = []

    def register_template(self, template_class: Type[BaseTemplate]) -> None:
        if not issubclass(template_class, BaseTemplate):
            raise ValueError(f"Template must inherit from BaseTemplate: {template_class}")
        if not template_class.template_name:
            raise ValueError(f"Template must have a name: {template_class}")

        key = template_class.template_name
        self._templates[key] = template_class

    def register_template_path(self, path: str) -> None:
        if path not in self._template_paths:
            self._template_paths.append(path)

    def load_templates(self, package_path: Optional[str] = None) -> None:
        if package_path is None:
            package_path = "src.templates"

        try:
            package = importlib.import_module(package_path)
            for module_info in pkgutil.iter_modules(package.__path__):
                if module_info.name.startswith("_"):
                    continue
                try:
                    module = importlib.import_module(f"{package_path}.{module_info.name}")
                    for _, obj in inspect.getmembers(module, inspect.isclass):
                        if (
                            issubclass(obj, BaseTemplate)
                            and obj != BaseTemplate
                            and obj.template_name
                        ):
                            self.register_template(obj)
                except Exception as e:
                    print(f"Warning: Failed to load template module {module_info.name}: {e}")
        except Exception as e:
            print(f"Warning: Failed to load templates from {package_path}: {e}")

        for path in self._template_paths:
            self._load_templates_from_path(path)

    def _load_templates_from_path(self, path: str) -> None:
        p = Path(path)
        if not p.exists():
            return

        for py_file in p.glob("*.py"):
            if py_file.name.startswith("_"):
                continue
            try:
                spec = importlib.util.spec_from_file_location(
                    f"dynamic_template_{py_file.stem}", str(py_file)
                )
                if spec and spec.loader:
                    module = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(module)
                    for _, obj in inspect.getmembers(module, inspect.isclass):
                        if (
                            issubclass(obj, BaseTemplate)
                            and obj != BaseTemplate
                            and obj.template_name
                        ):
                            self.register_template(obj)
            except Exception as e:
                print(f"Warning: Failed to load template {py_file}: {e}")

    def get_template(self, template_name: str) -> Optional[Type[BaseTemplate]]:
        return self._templates.get(template_name)

    def get_template_or_raise(self, template_name: str) -> Type[BaseTemplate]:
        template = self.get_template(template_name)
        if template is None:
            raise ValueError(f"Template not found: {template_name}")
        return template

    def list_templates(self, document_type: Optional[DocumentType] = None) -> List[Dict[str, Any]]:
        templates = []
        for name, cls in self._templates.items():
            if document_type and cls.document_type != document_type:
                continue
            templates.append(cls.get_template_info())
        return sorted(templates, key=lambda x: x["template_name"])

    def get_templates_by_type(self, document_type: DocumentType) -> List[Type[BaseTemplate]]:
        return [
            cls for cls in self._templates.values()
            if cls.document_type == document_type
        ]

    def unregister_template(self, template_name: str) -> None:
        if template_name in self._templates:
            del self._templates[template_name]

    def reload_template(self, template_name: str, package_path: Optional[str] = None) -> None:
        self.unregister_template(template_name)
        self.load_templates(package_path)

    def has_template(self, template_name: str) -> bool:
        return template_name in self._templates

    def template_count(self) -> int:
        return len(self._templates)

    def get_all_template_classes(self) -> List[Type[BaseTemplate]]:
        return list(self._templates.values())


def get_template_manager() -> TemplateManager:
    return TemplateManager()
