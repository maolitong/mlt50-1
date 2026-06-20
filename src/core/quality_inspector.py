from __future__ import annotations

import random
import statistics
from datetime import datetime, timedelta
from typing import Any, Callable, Dict, List, Optional, Tuple

from src.core.models import (
    ExtractionResult,
    KPIData,
    QualitySample,
)
from src.core.template_manager import get_template_manager
from src.utils.common import generate_id


class QualityInspector:
    def __init__(self, sample_rate: float = 0.1, min_samples: int = 3):
        self.sample_rate = sample_rate
        self.min_samples = min_samples
        self._samples: Dict[str, QualitySample] = {}
        self._consistency_checks: List[Dict[str, Any]] = []
        self._historical_data: List[Dict[str, Any]] = []

    def sample_for_review(
        self,
        results: List[ExtractionResult],
        criteria: Optional[Callable[[ExtractionResult], bool]] = None,
    ) -> List[QualitySample]:
        samples: List[QualitySample] = []

        candidates = results
        if criteria:
            candidates = [r for r in results if criteria(r)]

        if not candidates:
            return samples

        sample_count = max(
            self.min_samples,
            int(len(candidates) * self.sample_rate)
        )
        sample_count = min(sample_count, len(candidates))

        selected = self._select_samples(candidates, sample_count)

        for result in selected:
            sample = QualitySample(
                sample_id=generate_id("sample_"),
                task_id=result.task_id,
                document_id=result.document_id,
            )
            self._samples[sample.sample_id] = sample
            samples.append(sample)

        return samples

    def _select_samples(
        self, candidates: List[ExtractionResult], sample_count: int
    ) -> List[ExtractionResult]:
        prioritized = sorted(
            candidates,
            key=lambda r: (
                r.overall_confidence,
                -len([f for f in r.fields.values() if not f.is_valid]),
            )
        )

        low_conf = [r for r in prioritized if r.overall_confidence < 0.6]
        has_errors = [r for r in prioritized if any(not f.is_valid for f in r.fields.values())]
        normal = [r for r in prioritized if r not in low_conf and r not in has_errors]

        selected: List[ExtractionResult] = []

        if low_conf:
            n = min(sample_count // 2, len(low_conf))
            selected.extend(random.sample(low_conf, n))

        if has_errors:
            n = min(sample_count // 3, len(has_errors))
            selected.extend(random.sample(has_errors, n))

        remaining = sample_count - len(selected)
        if remaining > 0 and normal:
            selected.extend(random.sample(normal, min(remaining, len(normal))))

        if len(selected) < sample_count:
            remaining = sample_count - len(selected)
            pool = [r for r in candidates if r not in selected]
            if pool:
                selected.extend(random.sample(pool, min(remaining, len(pool))))

        return selected

    def review_sample(
        self,
        sample_id: str,
        reviewer: str,
        review_result: str,
        comments: str = "",
        issues: Optional[List[str]] = None,
    ) -> QualitySample:
        sample = self._samples.get(sample_id)
        if sample is None:
            raise ValueError(f"Sample not found: {sample_id}")

        sample.reviewer = reviewer
        sample.reviewed = True
        sample.reviewed_at = datetime.now()
        sample.review_result = review_result
        sample.review_comments = comments
        sample.issues = issues or []

        return sample

    def get_samples(
        self,
        task_id: Optional[str] = None,
        reviewed: Optional[bool] = None,
    ) -> List[QualitySample]:
        samples = list(self._samples.values())

        if task_id:
            samples = [s for s in samples if s.task_id == task_id]

        if reviewed is not None:
            samples = [s for s in samples if s.reviewed == reviewed]

        return sorted(samples, key=lambda s: s.sampled_at, reverse=True)

    def check_consistency(
        self,
        result: ExtractionResult,
        reference_result: Optional[ExtractionResult] = None,
    ) -> Dict[str, Any]:
        issues: List[str] = []
        field_issues: Dict[str, List[str]] = {}

        tmpl_mgr = get_template_manager()
        template = tmpl_mgr.get_template(result.template_name)

        if template:
            field_mappings = template.get_field_mappings()

            for fm in field_mappings:
                field = result.fields.get(fm.field_name)
                if not field:
                    continue

                field_issues[fm.field_name] = []

                if fm.required and field.value is None:
                    msg = f"必填字段 {fm.display_name} 为空"
                    issues.append(msg)
                    field_issues[fm.field_name].append(msg)

                if field.confidence < 0.5 and not field.is_manual_edited:
                    msg = f"字段 {fm.display_name} 置信度较低 ({field.confidence:.2f})"
                    issues.append(msg)
                    field_issues[fm.field_name].append(msg)

                if field.validation_errors:
                    for err in field.validation_errors:
                        msg = f"字段 {fm.display_name}: {err}"
                        issues.append(msg)
                        field_issues[fm.field_name].append(msg)

        amount_fields = [
            (name, f) for name, f in result.fields.items()
            if f.field_type.value == "money" and f.value is not None
        ]
        if len(amount_fields) >= 2:
            try:
                total_fields = [
                    f for name, f in amount_fields
                    if "total" in name.lower() or "amount" in name.lower()
                ]
                detail_fields = [
                    f for name, f in amount_fields
                    if name not in [n for n, _ in total_fields]
                ]

                if total_fields and detail_fields:
                    total_value = sum(
                        f.value for f in total_fields
                        if isinstance(f.value, (int, float))
                    )
                    detail_total = sum(
                        f.value for f in detail_fields
                        if isinstance(f.value, (int, float))
                    )

                    if abs(total_value - detail_total) > 0.01:
                        msg = f"金额不一致: 总金额 {total_value} != 明细合计 {detail_total}"
                        issues.append(msg)
            except (TypeError, ValueError):
                pass

        date_fields = {
            name: f for name, f in result.fields.items()
            if f.field_type.value == "date" and f.value is not None
        }

        date_pairs = [
            ("filing_date", "trial_date"),
            ("signing_date", "effective_date"),
            ("effective_date", "expiration_date"),
        ]

        for start_name, end_name in date_pairs:
            start_field = date_fields.get(start_name)
            end_field = date_fields.get(end_name)
            if start_field and end_field:
                try:
                    start_dt = datetime.fromisoformat(str(start_field.value))
                    end_dt = datetime.fromisoformat(str(end_field.value))
                    if start_dt > end_dt:
                        msg = f"日期逻辑错误: {start_name} ({start_field.value}) 晚于 {end_name} ({end_field.value})"
                        issues.append(msg)
                        field_issues.setdefault(start_name, []).append(msg)
                except (ValueError, TypeError):
                    pass

        if reference_result and result.document_id == reference_result.document_id:
            for name, field in result.fields.items():
                ref_field = reference_result.fields.get(name)
                if ref_field and field.value != ref_field.value:
                    msg = (
                        f"字段 {name} 不一致: 当前值 {field.value} != 参考值 {ref_field.value}"
                    )
                    issues.append(msg)
                    field_issues.setdefault(name, []).append(msg)

        consistency_score = max(0, 100 - len(issues) * 5) / 100

        return {
            "document_id": result.document_id,
            "is_consistent": len(issues) == 0,
            "consistency_score": round(consistency_score, 3),
            "issues_count": len(issues),
            "issues": issues,
            "field_issues": field_issues,
        }

    def batch_check_consistency(
        self, results: List[ExtractionResult]
    ) -> List[Dict[str, Any]]:
        return [self.check_consistency(r) for r in results]

    def calculate_kpi(
        self,
        results: List[ExtractionResult],
        period_start: Optional[datetime] = None,
        period_end: Optional[datetime] = None,
    ) -> KPIData:
        if not results:
            return KPIData(
                period_start=period_start or datetime.now(),
                period_end=period_end or datetime.now(),
            )

        if period_start is None:
            period_start = min(r.created_at for r in results)
        if period_end is None:
            period_end = max(r.created_at for r in results)

        period_results = [
            r for r in results
            if period_start <= r.created_at <= period_end
        ]

        if not period_results:
            return KPIData(period_start=period_start, period_end=period_end)

        confidences = [r.overall_confidence for r in period_results]
        avg_confidence = statistics.mean(confidences) if confidences else 0

        total_fields = sum(len(r.fields) for r in period_results)
        manual_edited_fields = sum(
            sum(1 for f in r.fields.values() if f.is_manual_edited)
            for r in period_results
        )
        manual_edit_rate = (
            manual_edited_fields / total_fields * 100 if total_fields > 0 else 0
        )

        valid_fields = sum(
            sum(1 for f in r.fields.values() if f.is_valid)
            for r in period_results
        )
        validation_pass_rate = (
            valid_fields / total_fields * 100 if total_fields > 0 else 0
        )

        consistency_scores = []
        for r in period_results:
            result = self.check_consistency(r)
            consistency_scores.append(result["consistency_score"])
        consistency_rate = (
            statistics.mean(consistency_scores) * 100 if consistency_scores else 0
        )

        processing_times = [
            r.metadata.get("processing_time", 0) for r in period_results
        ]
        processing_speed = (
            statistics.mean(processing_times) if processing_times else 0
        )

        return KPIData(
            total_documents=len(period_results),
            avg_confidence=round(avg_confidence, 3),
            manual_edit_rate=round(manual_edit_rate, 2),
            validation_pass_rate=round(validation_pass_rate, 2),
            consistency_rate=round(consistency_rate, 2),
            processing_speed=round(processing_speed, 3),
            period_start=period_start,
            period_end=period_end,
        )

    def get_kpi_trend(
        self,
        results: List[ExtractionResult],
        interval_days: int = 7,
    ) -> List[Dict[str, Any]]:
        if not results:
            return []

        sorted_results = sorted(results, key=lambda r: r.created_at)
        start_date = sorted_results[0].created_at.date()
        end_date = sorted_results[-1].created_at.date()

        trend_data: List[Dict[str, Any]] = []
        current_start = datetime.combine(start_date, datetime.min.time())

        while current_start.date() <= end_date:
            current_end = current_start + timedelta(days=interval_days)

            period_results = [
                r for r in results
                if current_start <= r.created_at < current_end
            ]

            if period_results:
                kpi = self.calculate_kpi(
                    period_results,
                    period_start=current_start,
                    period_end=current_end,
                )
                trend_data.append({
                    "period_start": current_start.isoformat(),
                    "period_end": current_end.isoformat(),
                    "document_count": len(period_results),
                    **kpi.model_dump(exclude={"period_start", "period_end"}),
                })

            current_start = current_end

        return trend_data

    def get_sample_summary(self) -> Dict[str, Any]:
        total = len(self._samples)
        reviewed = sum(1 for s in self._samples.values() if s.reviewed)
        passed = sum(
            1 for s in self._samples.values()
            if s.reviewed and s.review_result.lower() in ["pass", "通过", "合格"]
        )

        return {
            "total_samples": total,
            "reviewed": reviewed,
            "pending": total - reviewed,
            "passed": passed,
            "failed": reviewed - passed,
            "pass_rate": round(passed / reviewed * 100, 2) if reviewed > 0 else 0,
        }

    def get_quality_report(self, results: List[ExtractionResult]) -> Dict[str, Any]:
        kpi = self.calculate_kpi(results)
        samples = self.sample_for_review(results)
        consistency_results = self.batch_check_consistency(results)

        avg_consistency = statistics.mean(
            [c["consistency_score"] for c in consistency_results]
        ) if consistency_results else 0

        inconsistent_docs = [
            c["document_id"]
            for c in consistency_results
            if not c["is_consistent"]
        ]

        return {
            "kpi": kpi.model_dump(),
            "samples": [s.model_dump() for s in samples],
            "consistency": {
                "total_documents": len(results),
                "inconsistent_count": len(inconsistent_docs),
                "avg_consistency_score": round(avg_consistency, 3),
                "inconsistent_documents": inconsistent_docs,
            },
            "field_quality": self._get_field_quality(results),
            "recommendations": self._generate_recommendations(results, consistency_results),
        }

    def _get_field_quality(self, results: List[ExtractionResult]) -> Dict[str, Any]:
        field_stats: Dict[str, Dict[str, Any]] = {}

        for result in results:
            for name, field in result.fields.items():
                if name not in field_stats:
                    field_stats[name] = {
                        "total": 0,
                        "empty": 0,
                        "invalid": 0,
                        "low_confidence": 0,
                        "manual_edited": 0,
                        "avg_confidence": [],
                    }

                stats = field_stats[name]
                stats["total"] += 1

                if field.value is None or str(field.value).strip() == "":
                    stats["empty"] += 1
                if not field.is_valid:
                    stats["invalid"] += 1
                if field.confidence < 0.6:
                    stats["low_confidence"] += 1
                if field.is_manual_edited:
                    stats["manual_edited"] += 1
                stats["avg_confidence"].append(field.confidence)

        for name, stats in field_stats.items():
            total = stats["total"]
            confidences = stats.pop("avg_confidence")
            stats["empty_rate"] = round(stats["empty"] / total * 100, 2) if total > 0 else 0
            stats["invalid_rate"] = round(stats["invalid"] / total * 100, 2) if total > 0 else 0
            stats["low_confidence_rate"] = round(stats["low_confidence"] / total * 100, 2) if total > 0 else 0
            stats["manual_edit_rate"] = round(stats["manual_edited"] / total * 100, 2) if total > 0 else 0
            stats["avg_confidence"] = round(statistics.mean(confidences), 3) if confidences else 0

        return field_stats

    def _generate_recommendations(
        self,
        results: List[ExtractionResult],
        consistency_results: List[Dict[str, Any]],
    ) -> List[str]:
        recommendations: List[str] = []

        kpi = self.calculate_kpi(results)

        if kpi.avg_confidence < 0.7:
            recommendations.append(
                f"整体置信度较低 ({kpi.avg_confidence:.1%})，建议优化模板的关键词和正则表达式"
            )

        if kpi.validation_pass_rate < 90:
            recommendations.append(
                f"字段校验通过率较低 ({kpi.validation_pass_rate:.1f}%)，建议加强字段抽取规则"
            )

        if kpi.manual_edit_rate > 20:
            recommendations.append(
                f"人工编辑率较高 ({kpi.manual_edit_rate:.1f}%)，建议优化抽取规则或引入LLM辅助抽取"
            )

        field_quality = self._get_field_quality(results)
        problem_fields = [
            name for name, stats in field_quality.items()
            if stats["avg_confidence"] < 0.5 and stats["total"] >= 3
        ]

        if problem_fields:
            recommendations.append(
                f"以下字段抽取质量较差，建议优化: {', '.join(problem_fields[:5])}"
            )

        all_issues = []
        for cr in consistency_results:
            all_issues.extend(cr["issues"])

        if all_issues:
            from collections import Counter
            common_issues = Counter(all_issues).most_common(3)
            recommendations.append(
                f"最常见的问题: {', '.join([f'{issue} ({count}次)' for issue, count in common_issues])}"
            )

        if not recommendations:
            recommendations.append("当前抽取质量良好，继续保持")

        return recommendations
