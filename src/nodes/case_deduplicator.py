"""
用例去重、合并与清理模块

实现测试用例去重、合并为 combined.json，并在质量门禁通过后清理原始用例文件。

核心功能：
1. 去除用例标题中的序号前缀
2. 根据 case_id 去重
3. 合并四个用例文件为 combined.json
4. 质量门禁通过后删除原始文件
"""

import re
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Set


class CaseDeduplicator:
    """用例去重器

    负责测试用例的去重、合并和文件清理。

    Attributes:
        config: 配置字典
        output_dir: 输出目录
    """

    # 标题序号前缀正则 (匹配 "1. " 或 "10. " 等)
    TITLE_PREFIX_PATTERN = r'^[\d]+\.\s*'

    def __init__(self, config: Dict[str, Any]) -> None:
        """初始化用例去重器

        Args:
            config: 配置字典
        """
        self.config = config
        self.output_dir = Path("test_cases")

    def process(
        self,
        results: Dict[str, List[Dict[str, Any]]],
        timestamp: str = None,
    ) -> Dict[str, Any]:
        """处理用例去重和合并

        Args:
            results: 四个生成器的结果
            timestamp: 时间戳（可选，默认自动生成）

        Returns:
            合并后的用例数据
        """
        print("开始用例去重处理...")

        if timestamp is None:
            timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")

        # 合并所有用例并标记来源类型
        all_cases = []
        for case_type, cases in results.items():
            for case in cases:
                case['source_type'] = case_type
            all_cases.extend(cases)

        print(f"合并前用例总数: {len(all_cases)}")

        # 去重处理
        all_cases = self._remove_title_prefix(all_cases)
        unique_cases = self._deduplicate_by_id(all_cases)

        print(f"去重后用例总数: {len(unique_cases)}")
        print(f"删除重复用例: {len(all_cases) - len(unique_cases)}")

        # 重新生成 case_id
        unique_cases = self._regenerate_case_id(unique_cases)

        # 生成 combined.json
        combined_data = {
            'test_cases': unique_cases,
            'generated_at': datetime.utcnow().isoformat(),
            'total_count': len(unique_cases),
            'deduplication': {
                'before_count': len(all_cases),
                'after_count': len(unique_cases),
                'removed_count': len(all_cases) - len(unique_cases),
            },
            'timestamp': timestamp,
        }

        # 保存合并结果
        self._save_combined(combined_data)

        # 生成去重报告
        self._generate_report(results, unique_cases, timestamp)

        return combined_data

    def _remove_title_prefix(self, cases: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """去除用例标题中的序号前缀

        Args:
            cases: 用例列表

        Returns:
            处理后的用例列表
        """
        for case in cases:
            if 'title' in case and case['title']:
                case['title'] = re.sub(
                    self.TITLE_PREFIX_PATTERN, '', case['title']
                ).strip()

        return cases

    def _deduplicate_by_id(self, cases: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """根据 case_id 去重，保留第一个出现的用例

        Args:
            cases: 用例列表

        Returns:
            去重后的用例列表
        """
        seen_ids: Set[str] = set()
        unique_cases = []

        for case in cases:
            case_id = case.get('case_id', '')
            if case_id and case_id not in seen_ids:
                seen_ids.add(case_id)
                unique_cases.append(case)
            elif case_id:
                # 记录被删除的用例
                print(f"删除重复用例: {case_id} - {case.get('title', 'Unknown')}")

        return unique_cases

    def _regenerate_case_id(self, cases: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """重新生成连续的 case_id (TC001, TC002, ...)

        Args:
            cases: 用例列表

        Returns:
            重新编号后的用例列表
        """
        for i, case in enumerate(cases, 1):
            case['case_id'] = f"TC{i:03d}"

        return cases

    def _save_combined(self, combined_data: Dict[str, Any]) -> None:
        """保存 combined.json

        Args:
            combined_data: 合并后的数据
        """
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")

        # 确保输出目录存在
        self.output_dir.mkdir(parents=True, exist_ok=True)

        # 保存带时间戳的版本
        output_file = self.output_dir / f"combined_{timestamp}.json"
        with open(output_file, 'w', encoding='utf-8') as f:
            json.dump(combined_data, f, ensure_ascii=False, indent=2)
        print(f"已保存: {output_file.name}")

        # 保存 latest.json（总是最新）
        latest_file = self.output_dir / "combined.json"
        with open(latest_file, 'w', encoding='utf-8') as f:
            json.dump(combined_data, f, ensure_ascii=False, indent=2)
        print(f"已更新: {latest_file.name}")

    def _generate_report(
        self,
        original_results: Dict[str, List[Dict[str, Any]]],
        unique_cases: List[Dict[str, Any]],
        timestamp: str,
    ) -> None:
        """生成去重报告

        Args:
            original_results: 原始四个生成器的结果
            unique_cases: 去重后的用例列表
            timestamp: 时间戳
        """
        report = {
            'report_generated_at': datetime.utcnow().isoformat(),
            'original_counts': {k: len(v) for k, v in original_results.items()},
            'total_original': sum(len(v) for v in original_results.values()),
            'total_unique': len(unique_cases),
            'deduplicated': sum(len(v) for v in original_results.values())
            - len(unique_cases),
            'type_distribution': self._count_by_type(unique_cases),
            'file_timestamp': timestamp,
        }

        report_file = self.output_dir / f"deduplication_report_{timestamp}.json"

        with open(report_file, 'w', encoding='utf-8') as f:
            json.dump(report, f, ensure_ascii=False, indent=2)

        print(f"去重报告: {report_file.name}")
        print(f"  - 原始总数: {report['total_original']}")
        print(f"  - 去重后: {report['total_unique']}")
        print(f"  - 删除: {report['deduplicated']}")

    def _count_by_type(self, cases: List[Dict[str, Any]]) -> Dict[str, int]:
        """按来源类型统计用例数量

        Args:
            cases: 用例列表

        Returns:
            类型统计字典
        """
        counts = {}
        for case in cases:
            source_type = case.get('source_type', 'unknown')
            counts[source_type] = counts.get(source_type, 0) + 1
        return counts

    def cleanup_original_files(self, timestamp: str) -> int:
        """清理原始用例文件

        Args:
            timestamp: 时间戳，用于匹配文件

        Returns:
            删除的文件数量
        """
        print("开始清理原始用例文件...")

        files_to_delete = [
            self.output_dir / f"equivalence_{timestamp}.json",
            self.output_dir / f"boundary_{timestamp}.json",
            self.output_dir / f"normal_{timestamp}.json",
            self.output_dir / f"abnormal_{timestamp}.json",
        ]

        deleted_count = 0
        for file_path in files_to_delete:
            if file_path.exists():
                try:
                    file_path.unlink()
                    deleted_count += 1
                    print(f"  已删除: {file_path.name}")
                except (OSError, PermissionError) as e:
                    print(f"  删除失败: {file_path.name} - {e}")

        print(f"清理完成，共删除 {deleted_count} 个原始用例文件")
        return deleted_count

    def cleanup_if_quality_passed(
        self, timestamp: str, quality_score: float
    ) -> bool:
        """如果质量门禁通过，清理原始文件

        Args:
            timestamp: 时间戳
            quality_score: 质量评分

        Returns:
            是否执行了清理
        """
        threshold = self.config.get('test', {}).get('retry', {}).get(
            'case_quality_threshold', 0.8
        )

        if quality_score >= threshold:
            print(f"质量评分 ({quality_score:.2f}) >= 阈值 ({threshold})，执行清理")
            self.cleanup_original_files(timestamp)
            return True

        print(f"质量评分 ({quality_score:.2f}) < 阈值 ({threshold})，保留原始文件")
        return False
