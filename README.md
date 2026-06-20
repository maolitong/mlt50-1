# 法律文书要素抽取与结构化流水线

一个插件化、可扩展的法律文书智能处理系统。

## 架构特点

- **插件化模板系统**：新增文书类型只需添加模板插件，无需修改核心引擎
- **模块化设计**：模板管理、抽取服务、校对UI、导出适配、批处理队列完全解耦
- **LLM抽象层**：可插拔的LLM调用Stub，支持多种大模型接入
- **双栏校对台**：PDF原文与抽取字段并排展示，支持人工复核
- **多格式导出**：支持XML/JSON/Excel三种导出格式
- **质量保障**：内置抽检机制与一致性KPI指标

## 目录结构

```
src/
├── core/                    # 核心引擎（不随文书类型修改）
│   ├── template_manager.py   # 模板管理与插件加载
│   ├── paragraph_classifier.py  # 段落分类
│   ├── extraction_engine.py  # 抽取引擎编排
│   ├── field_validator.py    # 字段校验规则
│   ├── batch_queue.py        # 批处理队列与重试
│   ├── quality_inspector.py  # 质量抽检与KPI
│   └── export_adapter.py     # 多格式导出适配
├── templates/               # 模板插件库（可扩展）
│   ├── base.py              # 模板基类
│   ├── indictment.py        # 起诉状模板
│   ├── contract.py          # 合同模板
│   ├── judgment.py          # 判决书模板
│   └── arbitration.py       # 仲裁文书模板
├── llm/                     # LLM抽象层
│   └── llm_stub.py          # LLM调用Stub
├── ui/                      # 人工校对UI
│   ├── app.py               # FastAPI服务
│   ├── static/              # 前端资源
│   └── templates/           # HTML模板
└── utils/                   # 工具类
    ├── pdf_processor.py     # PDF解析
    └── common.py            # 通用工具
```

## 快速开始

```bash
pip install -r requirements.txt
cd src/ui
uvicorn app:app --reload
```

访问 http://localhost:8000 进入校对台
