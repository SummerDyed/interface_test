---
name: 质量门禁与重试机制
status: in-progress
created: 2025-12-25T17:55:38Z
updated: 2025-12-26T03:37:29Z
github: "https://github.com/qianmai-healthy/Interface-test-script/issues/7"
depends_on: ["006"]
parallel: false
deprecated: false
documentation:
  analysis: .claude/epics/api-test-framework/issues/7/analysis.md
  progress: .claude/epics/api-test-framework/issues/7/progress.md
  tests: tests/test_quality_gate.py
commit: 1591ecd
---

# 质量门禁与重试机制

## 功能特性

实现质量门禁节点，评估清洗后数据的质量，触发重试机制确保输出质量。

### 核心功能
- 评估数据质量评分
- 质量评分 < 0.9 时触发重试
- 重试超过 3 次则终止测试
- 生成质量报告

### 用户价值
确保数据清洗结果质量达标，避免低质量数据流入下游节点，影响测试用例生成质量。

## 技术详情

### 实现计划

**Phase 1: 质量评估逻辑**
1. 定义质量评分维度
2. 实现评分计算
3. 生成评分详情

**Phase 2: 重试机制**
1. 实现重试计数器
2. 实现原文件覆盖逻辑
3. 实现终止条件判断

**Phase 3: 质量报告**
1. 生成质量评估报告
2. 记录验证错误
3. 提供改进建议

### 后端实现

#### 质量门禁节点 (quality_gate.py)

```python
from typing import List, Dict, Any, Tuple
from datetime import datetime


class QualityGate:
    """质量门禁节点"""

    QUALITY_THRESHOLD = 0.9  # 质量门禁阈值
    MAX_RETRY = 3  # 最大重试次数

    SYSTEM_PROMPT = """你是一个数据质量评估专家，请对以下API清洗结果进行质量评分。

评分维度（每项0-1分）：
1. 完整性 - 必填字段是否齐全
2. 准确性 - 数据是否符合API规范
3. 一致性 - 格式是否统一
4. 可用性 - 数据是否可以正常使用

请返回JSON格式：
{
  "quality_score": 0.95,
  "dimensions": {
    "completeness": 0.95,
    "accuracy": 0.95,
    "consistency": 0.95,
    "usability": 0.95
  },
  "issues": ["问题1", "问题2"],
  "recommendations": ["建议1", "建议2"]
}
"""

    def __init__(self, config):
        self.config = config
        self.llm_client = LLMClient(config)
        self.threshold = config.get('test.retry.quality_threshold', self.QUALITY_THRESHOLD)
        self.max_retry = config.get('test.retry.max_attempts', self.MAX_RETRY)

    def check(self, cleaned_data: List[Dict[str, Any]], retry_count: int = 0) -> bool:
        """
        检查数据质量

        Args:
            cleaned_data: 清洗后的数据
            retry_count: 当前重试次数

        Returns:
            True: 质量通过
            False: 质量不通过
        """
        print(f"执行质量门禁检查 (第{retry_count + 1}次)...")

        if not cleaned_data:
            print("错误: 清洗数据为空")
            return retry_count < self.max_retry

        # 评估质量
        quality_result = self._evaluate_quality(cleaned_data)
        quality_score = quality_result['quality_score']

        print(f"质量评分: {quality_score:.2f} (阈值: {self.threshold})")

        if quality_score >= self.threshold:
            print("✅ 质量门禁通过")
            self._log_quality_result(quality_result, True)
            return True
        else:
            print("❌ 质量门禁未通过")

            if retry_count >= self.max_retry - 1:
                print(f"已达到最大重试次数 ({self.max_retry})，终止测试")
                self._log_quality_result(quality_result, False)
                return False

            # 生成改进建议
            print("正在生成改进建议...")
            return self._retry_with_improvements(cleaned_data, quality_result, retry_count)

    def _evaluate_quality(self, cleaned_data: List[Dict[str, Any]]) -> Dict[str, Any]:
        """评估数据质量"""
        # 转换为简化的文本描述用于评估
        data_summary = self._summarize_data(cleaned_data)

        user_prompt = f"请评估以下API清洗结果的质量：\n\n{data_summary}"

        result = self.llm_client.structured_output(
            self.SYSTEM_PROMPT,
            user_prompt,
            "包含质量评分和详细维度评分的JSON"
        )

        return result

    def _summarize_data(self, cleaned_data: List[Dict[str, Any]]) -> str:
        """汇总数据用于评估"""
        summary_parts = [
            f"接口数量: {len(cleaned_data)}",
        ]

        for i, api in enumerate(cleaned_data[:5]):  # 只取前5个
            summary_parts.append(f"""
接口 {i+1}:
- 路径: {api.get('endpoint_path', 'N/A')}
- 方法: {api.get('http_method', 'N/A')}
- 概要: {api.get('endpoint_summary', 'N/A')[:50]}
- 参数数: {len(api.get('request_parameters', []))}
- 响应码: {api.get('response_status_codes', [])}
""")

        if len(cleaned_data) > 5:
            summary_parts.append(f"... 还有 {len(cleaned_data) - 5} 个接口")

        return "\n".join(summary_parts)

    def _retry_with_improvements(self, cleaned_data: List[Dict[str, Any]],
                                  quality_result: Dict[str, Any],
                                  retry_count: int) -> bool:
        """根据改进建议重试"""
        issues = quality_result.get('issues', [])
        recommendations = quality_result.get('recommendations', [])

        print(f"发现问题: {', '.join(issues)}")
        print(f"改进建议: {', '.join(recommendations)}")

        # 调用数据清洗节点进行重试
        from data_cleaner import DataCleaner

        print(f"触发重试 ({retry_count + 2}/{self.max_retry})...")

        # 重试会重新调用数据清洗
        # 注意：实际实现中应该将改进建议传递给数据清洗节点
        cleaner = DataCleaner(self.config)
        new_data = cleaner.run()

        # 递归检查
        return self.check(new_data, retry_count + 1)

    def _log_quality_result(self, quality_result: Dict[str, Any], passed: bool):
        """记录质量评估结果"""
        from pathlib import Path
        from datetime import datetime

        log_dir = Path("logs")
        log_dir.mkdir(exist_ok=True)

        log_file = log_dir / f"quality_gate_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"

        log_data = {
            'timestamp': datetime.utcnow().isoformat(),
            'passed': passed,
            'quality_score': quality_result.get('quality_score'),
            'dimensions': quality_result.get('dimensions'),
            'issues': quality_result.get('issues', []),
            'recommendations': quality_result.get('recommendations', []),
        }

        with open(log_file, 'w', encoding='utf-8') as f:
            json.dump(log_data, f, ensure_ascii=False, indent=2)

        print(f"质量评估日志: {log_file}")

    def get_quality_report(self, cleaned_data: List[Dict[str, Any]]) -> Dict[str, Any]:
        """获取详细质量报告"""
        quality_result = self._evaluate_quality(cleaned_data)

        return {
            'total_interfaces': len(cleaned_data),
            'quality_score': quality_result['quality_score'],
            'dimensions': quality_result['dimensions'],
            'issues': quality_result.get('issues', []),
            'recommendations': quality_result.get('recommendations', []),
            'timestamp': datetime.utcnow().isoformat(),
        }
```

### 测试策略

#### 单元测试
- 测试质量评分计算
- 测试阈值判断
- 测试重试次数控制
- 测试日志记录

#### 集成测试
- 测试完整质量门禁流程
- 测试低质量数据重试
- 测试终止条件

## Task Metadata

- **File**: `nodes/quality_gate.py`
- **Purpose**: 实现质量门禁节点，评估清洗后数据的质量并触发重试机制
- **Leverage**: llm_client.py LLM 客户端
- **Requirements**: PRD 4.5 质量门禁、验收标准 6.1

**Prompt**:
```
Role: Python 后端开发工程师
Task: 实现 quality_gate.py 质量门禁节点，支持质量评分计算、阈值判断和重试机制
Restrictions:
  - 质量门禁阈值为 0.9，可通过 config.test.retry.quality_threshold 配置
  - 最大重试次数为 3 次，可通过 config.test.retry.max_attempts 配置
  - 评分维度包括：完整性、准确性、一致性、可用性
  - 质量日志记录到 logs/quality_gate_xxx.json
Success:
  - QualityGate.check() 返回 True（质量通过）或 False（质量不通过）
  - 质量评分 < 0.9 时自动触发重试
  - 重试超过 3 次则终止测试并返回 False
  - 质量评估日志正确记录到 logs 目录
```

## 依赖关系

### 外部依赖
- openai: LLM 调用

### 任务依赖
- 依赖 #006 数据清洗节点实现完成

## 工作量估算

- **Size**: M
- **Hours**: 6-8 小时
- **Risk**: Medium

## 验收标准

### 功能验收
- [ ] 能评估数据质量评分
- [ ] 质量评分 < 0.9 时触发重试
- [ ] 重试超过 3 次终止测试
- [ ] 质量通过时返回 True
- [ ] 质量报告包含评分维度详情
- [ ] 质量评估日志正确记录

### 质量验收
- [ ] 评分维度覆盖完整性、准确性、一致性、可用性
- [ ] 改进建议有助于提升质量
- [ ] 错误处理友好

### 完成定义
- [ ] 代码已提交
- [ ] 单元测试通过
- [ ] 集成测试通过
- [ ] 质量门禁逻辑正确
