---
name: 用例去重、合并与清理
status: completed
created: 2025-12-25T17:55:38Z
updated: 2025-12-26T07:15:49Z
github: "https://github.com/qianmai-healthy/Interface-test-script/issues/9"
depends_on: ["008"]
parallel: false
deprecated: false
documentation:
  analysis: .claude/epics/api-test-framework/issues/9/analysis.md
  progress: .claude/epics/api-test-framework/issues/9/progress.md
  tests: tests/nodes/test_deduplicator.py
---

# 用例去重、合并与清理

## 功能特性

实现测试用例去重、合并为 combined.json，并清理原始用例文件。

### 核心功能
- 去除用例标题中的序号前缀
- 根据 case_id 去重
- 合并四个用例文件为 combined.json
- 质量门禁通过后删除原始文件

### 用户价值
确保测试用例唯一性，避免重复执行；合并后便于测试执行节点处理。

## 技术详情

### 实现计划

**Phase 1: 用例去重**
1. 实现标题序号去除
2. 实现 case_id 去重
3. 生成去重报告

**Phase 2: 文件合并**
1. 合并四个用例文件
2. 生成 combined.json
3. 验证合并结果

**Phase 3: 文件清理**
1. 检查质量门禁结果
2. 删除四个原始文件
3. 仅保留 combined.json

### 后端实现

#### 用例去重器 (case_deduplicator.py)

```python
import re
import json
from typing import List, Dict, Any, Set
from datetime import datetime
from pathlib import Path


class CaseDeduplicator:
    """用例去重器"""

    def __init__(self, config):
        self.config = config
        self.output_dir = Path("test_cases")

    def process(self, results: Dict[str, List[Dict[str, Any]]]) -> Dict[str, Any]:
        """
        处理用例去重和合并

        Args:
            results: 四个生成器的结果

        Returns:
            合并后的用例数据
        """
        print("开始用例去重处理...")

        # 合并所有用例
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
            }
        }

        # 保存合并结果
        self._save_combined(combined_data)

        # 生成去重报告
        self._generate_report(results, unique_cases)

        return combined_data

    def _remove_title_prefix(self, cases: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """去除用例标题中的序号前缀"""
        pattern = r'^[\d]+\.\s*'  # 匹配 "1. " 或 "10. " 等

        for case in cases:
            if 'title' in case:
                case['title'] = re.sub(pattern, '', case['title']).strip()

        return cases

    def _deduplicate_by_id(self, cases: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """根据 case_id 去重，保留第一个"""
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
        """重新生成连续的 case_id"""
        for i, case in enumerate(cases, 1):
            case['case_id'] = f"TC{i:03d}"

        return cases

    def _save_combined(self, combined_data: Dict[str, Any]):
        """保存 combined.json"""
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        output_file = self.output_dir / f"combined_{timestamp}.json"

        with open(output_file, 'w', encoding='utf-8') as f:
            json.dump(combined_data, f, ensure_ascii=False, indent=2)

        # 同时保存为 latest.json（总是最新）
        latest_file = self.output_dir / "combined.json"
        with open(latest_file, 'w', encoding='utf-8') as f:
            json.dump(combined_data, f, ensure_ascii=False, indent=2)

        print(f"已保存 combined.json: {output_file}")
        print(f"已更新 latest: {latest_file}")

    def _generate_report(self, original_results: Dict[str, List[Dict[str, Any]]],
                         unique_cases: List[Dict[str, Any]]):
        """生成去重报告"""
        report = {
            'timestamp': datetime.utcnow().isoformat(),
            'original_counts': {k: len(v) for k, v in original_results.items()},
            'total_original': sum(len(v) for v in original_results.values()),
            'total_unique': len(unique_cases),
            'deduplicated': sum(len(v) for v in original_results.values()) - len(unique_cases),
            'type_distribution': self._count_by_type(unique_cases),
        }

        report_file = self.output_dir / f"deduplication_report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"

        with open(report_file, 'w', encoding='utf-8') as f:
            json.dump(report, f, ensure_ascii=False, indent=2)

        print(f"去重报告: {report_file}")

    def _count_by_type(self, cases: List[Dict[str, Any]]) -> Dict[str, int]:
        """按类型统计用例数量"""
        counts = {}
        for case in cases:
            source_type = case.get('source_type', 'unknown')
            counts[source_type] = counts.get(source_type, 0) + 1
        return counts

    def cleanup_original_files(self, timestamp: str):
        """
        清理原始用例文件

        Args:
            timestamp: 时间戳，用于匹配文件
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
                    print(f"已删除: {file_path.name}")
                except Exception as e:
                    print(f"删除失败: {file_path.name} - {e}")

        print(f"清理完成，共删除 {deleted_count} 个原始用例文件")

    def cleanup_if_quality_passed(self, timestamp: str, quality_score: float) -> bool:
        """
        如果质量门禁通过，清理原始文件

        Args:
            timestamp: 时间戳
            quality_score: 质量评分

        Returns:
            是否执行了清理
        """
        threshold = self.config.get('test.retry.case_quality_threshold', 0.8)

        if quality_score >= threshold:
            print(f"质量评分 ({quality_score:.2f}) >= 阈值 ({threshold})，执行清理")
            self.cleanup_original_files(timestamp)
            return True
        else:
            print(f"质量评分 ({quality_score:.2f}) < 阈值 ({threshold})，保留原始文件")
            return False
```

### 测试策略

#### 单元测试
- 测试标题序号去除
- 测试 case_id 去重
- 测试 case_id 重新生成
- 测试文件合并

#### 集成测试
- 测试完整去重流程
- 测试清理逻辑
- 测试去重报告生成

## Task Metadata

- **File**: `nodes/case_deduplicator.py`
- **Purpose**: 实现用例去重、合并为 combined.json，并在质量门禁通过后清理原始文件
- **Leverage**: 无（新建模块）
- **Requirements**: PRD 4.7 用例去重、验收标准 6.1

**Prompt**:
```
Role: Python 后端开发工程师
Task: 实现 case_deduplicator.py 用例去重器，支持用例合并、去重和文件清理
Restrictions:
  - 根据 case_id 去重，保留第一个出现的用例
  - 重新生成连续的 case_id (TC001, TC002, ...)
  - 去除用例标题中的序号前缀 (如 "1. "、"10. ")
  - 合并后保存为 test_cases/combined.json 和 test_cases/combined_{timestamp}.json
  - 质量门禁通过后删除四个原始用例文件
Success:
  - 去重后 case_id 连续无重复
  - combined.json 包含所有唯一用例
  - 四个原始文件在质量通过后被删除
  - 去重报告正确统计删除数量
```

## 依赖关系

### 外部依赖
- re: 正则表达式

### 任务依赖
- 依赖 #008 四类用例生成器完成

## 工作量估算

- **Size**: M
- **Hours**: 6-8 小时
- **Risk**: Medium

## 验收标准

### 功能验收
- [ ] 能去除用例标题中的序号前缀
- [ ] 能根据 case_id 去重
- [ ] 能合并为 combined.json
- [ ] combined.json 包含正确用例
- [ ] 质量门禁通过后删除四个原始文件
- [ ] 保留 combined.json 作为后续输入

### 质量验收
- [ ] 去重逻辑正确
- [ ] case_id 连续无重复
- [ ] 文件清理不影响 combined.json

### 完成定义
- [ ] 代码已提交
- [ ] 单元测试通过
- [ ] 集成测试通过
- [ ] 能正确处理示例用例
