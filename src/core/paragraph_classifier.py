from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List, Optional, Tuple, Type

from src.core.models import Paragraph, ParagraphType
from src.core.template_manager import get_template_manager
from src.templates.base import BaseTemplate
from src.utils.common import clean_text, generate_id


@dataclass
class ClassificationResult:
    paragraph: Paragraph
    matched_keywords: List[str]
    matched_patterns: List[str]


class ParagraphClassifier:
    def __init__(self, template: Optional[Type[BaseTemplate]] = None):
        self.template = template
        self._pattern_cache: List[Tuple[str, ParagraphType]] = []
        self._init_general_patterns()

    def _init_general_patterns(self) -> None:
        self._general_patterns = [
            (r"^民事起诉状$", ParagraphType.TITLE),
            (r"^民事判决书$", ParagraphType.TITLE),
            (r"^仲裁裁决书$", ParagraphType.TITLE),
            (r"^[一二三四五六七八九十]+、", ParagraphType.CLAIM),
            (r"^[（(][一二三四五六七八九十]+[）)]", ParagraphType.CLAIM),
            (r"^\d+\.", ParagraphType.CLAUSE),
            (r"^[原被]告[人]?\s*[：:]", ParagraphType.PARTY_INFO),
            (r"^(?:原告|被告|申请人|被申请人|第三人)\s*\n", ParagraphType.PARTY_INFO),
            (r"案\s*由\s*[：:]", ParagraphType.CASE_INFO),
            (r"诉讼请求\s*[：:]", ParagraphType.CLAIM),
            (r"仲裁请求\s*[：:]", ParagraphType.CLAIM),
            (r"请求事项\s*[：:]", ParagraphType.CLAIM),
            (r"事实与理由\s*[：:]", ParagraphType.FACT),
            (r"(?:本院|本庭)\s*查明\s*[：:]", ParagraphType.FACT),
            (r"经审理查明\s*[：:]", ParagraphType.FACT),
            (r"仲裁庭查明\s*[：:]", ParagraphType.FACT),
            (r"证据(?:清单)?\s*[：:]", ParagraphType.EVIDENCE),
            (r"举证质证\s*[：:]", ParagraphType.EVIDENCE),
            (r"(?:本院|本庭)\s*认为\s*[：:]", ParagraphType.REASON),
            (r"仲裁庭认为\s*[：:]", ParagraphType.REASON),
            (r"判决如下\s*[：:]", ParagraphType.DECISION),
            (r"裁决如下\s*[：:]", ParagraphType.DECISION),
            (r"定如下\s*[：:]", ParagraphType.DECISION),
            (r"如不服本判决", ParagraphType.DECISION),
            (r"本裁决为终局裁决", ParagraphType.DECISION),
            (r"^(?:审判员|审判长|人民陪审员|仲裁员)\s", ParagraphType.SIGNATURE),
            (r"^书记员\s", ParagraphType.SIGNATURE),
            (r"^[一二三四五六七八九十〇〇\d]{4}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日$", ParagraphType.SIGNATURE),
            (r"附\s*[：:]", ParagraphType.ATTACHMENT),
            (r"附件\s*[：:]", ParagraphType.ATTACHMENT),
            (r"第[一二三四五六七八九十百千\d]+[条款项]\s", ParagraphType.CLAUSE),
            (r"^定义\s*[：:]", ParagraphType.DEFINITION),
            (r"^释义\s*[：:]", ParagraphType.DEFINITION),
            (r"^甲方权利义务\s*[：:]", ParagraphType.RIGHT),
            (r"^乙方权利义务\s*[：:]", ParagraphType.RIGHT),
            (r"^双方权利义务\s*[：:]", ParagraphType.RIGHT),
            (r"^违约责任\s*[：:]", ParagraphType.LIABILITY),
            (r"^赔偿责任\s*[：:]", ParagraphType.LIABILITY),
            (r"^合同的解除\s*[：:]", ParagraphType.TERMINATION),
            (r"^终止条款\s*[：:]", ParagraphType.TERMINATION),
            (r"^争议解决\s*[：:]", ParagraphType.DISPUTE),
            (r"^适用法律\s*[：:]", ParagraphType.DISPUTE),
            (r"^管辖\s*[：:]", ParagraphType.DISPUTE),
        ]

    def set_template(self, template: Type[BaseTemplate]) -> None:
        self.template = template

    def classify_text(self, text: str, position: int = 0, page_num: int = 1) -> Paragraph:
        cleaned_text = clean_text(text)
        if not cleaned_text:
            return Paragraph(
                id=generate_id("para_"),
                content="",
                paragraph_type=ParagraphType.OTHER,
                confidence=0.0,
                page_num=page_num,
                position=position,
            )

        para_type = ParagraphType.OTHER
        confidence = 0.0
        matched_keywords: List[str] = []
        matched_patterns: List[str] = []

        for pattern, ptype in self._general_patterns:
            if re.search(pattern, cleaned_text, re.MULTILINE):
                para_type = ptype
                confidence = max(confidence, 0.9)
                matched_patterns.append(pattern)

        if self.template:
            template_type = self.template.classify_paragraph(cleaned_text, position)
            if template_type != ParagraphType.OTHER and confidence < 0.9:
                para_type = template_type
                confidence = max(confidence, 0.7)
                matched_keywords.extend(self._extract_matched_keywords(cleaned_text))

        if confidence < 0.5:
            para_type, feature_confidence = self._feature_based_classify(cleaned_text)
            confidence = max(confidence, feature_confidence)

        return Paragraph(
            id=generate_id("para_"),
            content=cleaned_text,
            paragraph_type=para_type,
            confidence=round(confidence, 3),
            page_num=page_num,
            position=position,
            metadata={
                "matched_keywords": matched_keywords,
                "matched_patterns": matched_patterns,
            },
        )

    def _extract_matched_keywords(self, text: str) -> List[str]:
        matched = []
        if self.template:
            for fm in self.template.field_mappings:
                for kw in fm.keywords:
                    if kw in text:
                        matched.append(kw)
        return matched

    def _feature_based_classify(self, text: str) -> Tuple[ParagraphType, float]:
        text_lower = text.lower()
        features = {
            ParagraphType.TITLE: self._score_title(text),
            ParagraphType.PARTY_INFO: self._score_party_info(text),
            ParagraphType.CASE_INFO: self._score_case_info(text),
            ParagraphType.CLAIM: self._score_claim(text),
            ParagraphType.FACT: self._score_fact(text),
            ParagraphType.EVIDENCE: self._score_evidence(text),
            ParagraphType.REASON: self._score_reason(text),
            ParagraphType.DECISION: self._score_decision(text),
            ParagraphType.CLAUSE: self._score_clause(text),
            ParagraphType.SIGNATURE: self._score_signature(text),
        }

        best_type = ParagraphType.OTHER
        best_score = 0.0
        for ptype, score in features.items():
            if score > best_score:
                best_score = score
                best_type = ptype

        return best_type, best_score

    def _score_title(self, text: str) -> float:
        score = 0.0
        if len(text) < 50 and len(text) > 2:
            score += 0.3
        if any(kw in text for kw in ["判决书", "起诉状", "合同书", "协议", "裁决书"]):
            score += 0.5
        if text.strip().endswith("书") or text.strip().endswith("合同") or text.strip().endswith("协议"):
            score += 0.2
        return score

    def _score_party_info(self, text: str) -> float:
        score = 0.0
        patterns = [
            r"[原被]告[人]?",
            r"申请人|被申请人",
            r"甲方|乙方",
            r"法定代表人|负责人",
            r"性别|年龄|民族",
            r"身份证号|住址|电话",
        ]
        for pattern in patterns:
            if re.search(pattern, text):
                score += 0.15
        return min(score, 0.9)

    def _score_case_info(self, text: str) -> float:
        score = 0.0
        if "案号" in text or "案由" in text:
            score += 0.6
        if re.search(r"[（(]\d{4}[）)]", text):
            score += 0.2
        if "法院" in text or "仲裁委" in text:
            score += 0.1
        return min(score, 0.9)

    def _score_claim(self, text: str) -> float:
        score = 0.0
        if re.search(r"^[一二三四五六七八九十]+、", text):
            score += 0.4
        if any(kw in text for kw in ["请求", "判令", "要求", "申请"]):
            score += 0.2
        if "元" in text and re.search(r"\d+", text):
            score += 0.1
        return min(score, 0.9)

    def _score_fact(self, text: str) -> float:
        score = 0.0
        if any(kw in text for kw in ["事实", "经过", "情况", "查明", "述称", "辩称"]):
            score += 0.3
        if len(text) > 100:
            score += 0.1
        return min(score, 0.9)

    def _score_evidence(self, text: str) -> float:
        score = 0.0
        if any(kw in text for kw in ["证据", "证明", "提交", "质证"]):
            score += 0.4
        return min(score, 0.9)

    def _score_reason(self, text: str) -> float:
        score = 0.0
        if any(kw in text for kw in ["本院认为", "仲裁庭认为", "据此", "因此", "法律规定"]):
            score += 0.5
        if "《" in text and "》" in text and "条" in text:
            score += 0.3
        return min(score, 0.9)

    def _score_decision(self, text: str) -> float:
        score = 0.0
        if any(kw in text for kw in ["判决如下", "裁决如下", "定如下", "驳回", "维持"]):
            score += 0.5
        if "本判决" in text or "本裁决" in text:
            score += 0.2
        return min(score, 0.9)

    def _score_clause(self, text: str) -> float:
        score = 0.0
        if re.match(r"^\d+\.", text) or re.match(r"^第[一二三四五六七八九十]+条", text):
            score += 0.5
        return min(score, 0.9)

    def _score_signature(self, text: str) -> float:
        score = 0.0
        if any(kw in text for kw in ["审判员", "审判长", "仲裁员", "书记员"]):
            score += 0.6
        if re.match(r"^[一二三四五六七八九十〇〇\d]{4}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日$", text.strip()):
            score += 0.5
        return min(score, 0.9)

    def classify_paragraphs(
        self, texts: List[str], page_num: int = 1
    ) -> List[Paragraph]:
        paragraphs: List[Paragraph] = []
        for i, text in enumerate(texts):
            para = self.classify_text(text, position=i, page_num=page_num)
            paragraphs.append(para)
        return paragraphs

    def split_and_classify(
        self, full_text: str, page_num: int = 1
    ) -> List[Paragraph]:
        paragraphs_text = self._split_text(full_text)
        return self.classify_paragraphs(paragraphs_text, page_num)

    @staticmethod
    def _split_text(text: str) -> List[str]:
        if not text:
            return []

        paragraphs = re.split(r"\n\s*\n", text.strip())
        result: List[str] = []

        for para in paragraphs:
            lines = para.strip().split("\n")
            current = ""

            for line in lines:
                cleaned = line.strip()
                if not cleaned:
                    continue

                if re.match(r"^[一二三四五六七八九十]+、", cleaned) or re.match(r"^\d+\.", cleaned):
                    if current:
                        result.append(current.strip())
                    current = cleaned
                else:
                    if current and len(current) > 500:
                        result.append(current.strip())
                        current = cleaned
                    else:
                        current += " " + cleaned if current else cleaned

            if current:
                result.append(current.strip())

        return result
