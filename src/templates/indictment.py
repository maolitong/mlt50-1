from __future__ import annotations

from src.core.models import (
    DocumentType,
    FieldMapping,
    FieldType,
    ParagraphType,
    ValidationRule,
)
from src.templates.base import BaseTemplate


class IndictmentTemplate(BaseTemplate):
    template_name = "indictment_standard"
    template_version = "1.0.0"
    document_type = DocumentType.INDICTMENT
    description = "标准民事起诉状模板"

    field_mappings = [
        FieldMapping(
            field_name="document_title",
            display_name="文书标题",
            description="起诉状的标题",
            field_type=FieldType.STRING,
            required=True,
            group="basic_info",
            order=1,
            paragraph_types=[ParagraphType.TITLE],
            keywords=["起诉状", "起诉书", "民事起诉状", "民事起诉书"],
            validation_rules=[
                ValidationRule(
                    rule_type="length",
                    params={"min": 2, "max": 50},
                    error_message="标题长度应在2-50个字符之间",
                )
            ],
        ),
        FieldMapping(
            field_name="plaintiff_name",
            display_name="原告姓名",
            description="原告的姓名或名称",
            field_type=FieldType.STRING,
            required=True,
            group="party_info",
            order=2,
            paragraph_types=[ParagraphType.PARTY_INFO],
            keywords=["原告", "原告人", "起诉人"],
            regex_patterns=[r"原告[：:]\s*([^\n，,；;]+)"],
            validation_rules=[
                ValidationRule(
                    rule_type="length",
                    params={"min": 2, "max": 100},
                    error_message="原告姓名长度应在2-100个字符之间",
                )
            ],
        ),
        FieldMapping(
            field_name="plaintiff_gender",
            display_name="原告性别",
            description="原告的性别",
            field_type=FieldType.STRING,
            group="party_info",
            order=3,
            paragraph_types=[ParagraphType.PARTY_INFO],
            keywords=["性别", "男", "女"],
            regex_patterns=[r"性别[：:]\s*([男女])"],
            validation_rules=[
                ValidationRule(
                    rule_type="enum",
                    params={"values": ["男", "女"]},
                    error_message="性别只能是男或女",
                )
            ],
        ),
        FieldMapping(
            field_name="plaintiff_id_card",
            display_name="原告身份证号",
            description="原告的身份证号码",
            field_type=FieldType.STRING,
            group="party_info",
            order=4,
            paragraph_types=[ParagraphType.PARTY_INFO],
            keywords=["身份证号", "身份证号码"],
            regex_patterns=[r"身份证[号号码]*[：:]\s*(\d{17}[\dXx])"],
            validation_rules=[
                ValidationRule(
                    rule_type="regex",
                    params={"pattern": r"^\d{17}[\dXx]$"},
                    error_message="身份证号格式不正确",
                )
            ],
        ),
        FieldMapping(
            field_name="plaintiff_address",
            display_name="原告住址",
            description="原告的住址或住所地",
            field_type=FieldType.STRING,
            group="party_info",
            order=5,
            paragraph_types=[ParagraphType.PARTY_INFO],
            keywords=["住址", "住所地", "地址"],
            regex_patterns=[r"(?:住址|住所地|地址)[：:]\s*([^\n]+)"],
        ),
        FieldMapping(
            field_name="plaintiff_phone",
            display_name="原告电话",
            description="原告的联系电话",
            field_type=FieldType.STRING,
            group="party_info",
            order=6,
            paragraph_types=[ParagraphType.PARTY_INFO],
            keywords=["电话", "手机", "联系电话"],
            regex_patterns=[r"(?:电话|手机|联系电话)[：:]\s*(1[3-9]\d{9})"],
            validation_rules=[
                ValidationRule(
                    rule_type="regex",
                    params={"pattern": r"^1[3-9]\d{9}$"},
                    error_message="手机号码格式不正确",
                )
            ],
        ),
        FieldMapping(
            field_name="defendant_name",
            display_name="被告姓名",
            description="被告的姓名或名称",
            field_type=FieldType.STRING,
            required=True,
            group="party_info",
            order=7,
            paragraph_types=[ParagraphType.PARTY_INFO],
            keywords=["被告", "被告人"],
            regex_patterns=[r"被告[：:]\s*([^\n，,；;]+)"],
        ),
        FieldMapping(
            field_name="defendant_address",
            display_name="被告住址",
            description="被告的住址或住所地",
            field_type=FieldType.STRING,
            group="party_info",
            order=8,
            paragraph_types=[ParagraphType.PARTY_INFO],
            keywords=["住址", "住所地", "地址"],
        ),
        FieldMapping(
            field_name="cause_of_action",
            display_name="案由",
            description="案件的案由",
            field_type=FieldType.STRING,
            required=True,
            group="case_info",
            order=9,
            paragraph_types=[ParagraphType.CASE_INFO],
            keywords=["案由"],
            regex_patterns=[r"案由[：:]\s*([^\n]+)"],
        ),
        FieldMapping(
            field_name="court_name",
            display_name="受理法院",
            description="受理案件的法院名称",
            field_type=FieldType.STRING,
            required=True,
            group="case_info",
            order=10,
            paragraph_types=[ParagraphType.TITLE, ParagraphType.OTHER],
            keywords=["人民法院"],
            regex_patterns=[r"([^\n]+人民法院)"],
        ),
        FieldMapping(
            field_name="claim_amount",
            display_name="诉讼请求金额",
            description="诉讼请求的总金额",
            field_type=FieldType.MONEY,
            group="claims",
            order=11,
            paragraph_types=[ParagraphType.CLAIM],
            keywords=["请求判令", "诉讼请求", "金额", "元"],
            regex_patterns=[r"(?:请求判令|判令).*?(\d+(?:[.,]\d+)?)\s*元"],
            validation_rules=[
                ValidationRule(
                    rule_type="range",
                    params={"min": 0},
                    error_message="诉讼请求金额不能为负数",
                )
            ],
        ),
        FieldMapping(
            field_name="claims",
            display_name="诉讼请求",
            description="具体的诉讼请求事项列表",
            field_type=FieldType.LIST,
            required=True,
            group="claims",
            order=12,
            paragraph_types=[ParagraphType.CLAIM],
            keywords=["诉讼请求", "请求", "判令"],
        ),
        FieldMapping(
            field_name="facts",
            display_name="事实与理由",
            description="案件事实和起诉理由",
            field_type=FieldType.TEXT,
            required=True,
            group="facts",
            order=13,
            paragraph_types=[ParagraphType.FACT, ParagraphType.REASON],
            keywords=["事实与理由", "事实", "理由"],
        ),
        FieldMapping(
            field_name="evidence_list",
            display_name="证据清单",
            description="提交的证据清单",
            field_type=FieldType.LIST,
            group="evidence",
            order=14,
            paragraph_types=[ParagraphType.EVIDENCE],
            keywords=["证据", "证据清单"],
        ),
        FieldMapping(
            field_name="lawsuit_date",
            display_name="起诉日期",
            description="签署起诉状的日期",
            field_type=FieldType.DATE,
            required=True,
            group="signature",
            order=15,
            paragraph_types=[ParagraphType.SIGNATURE],
            keywords=["年", "月", "日"],
            regex_patterns=[r"(\d{4}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日)"],
        ),
        FieldMapping(
            field_name="plaintiff_signature",
            display_name="原告签名",
            description="原告的签名",
            field_type=FieldType.STRING,
            group="signature",
            order=16,
            paragraph_types=[ParagraphType.SIGNATURE],
            keywords=["具状人", "起诉人", "签名"],
        ),
    ]
