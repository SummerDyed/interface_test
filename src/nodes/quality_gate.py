"""
质量门禁节点模块

评估数据清洗后数据的质量，并在质量不达标时触发重试机制。
"""

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List


class QualityGate:
    """质量门禁节点

    负责评估清洗后数据的质量，并在质量不达标时触发重试。

    Attributes:
        config: 配置字典
        llm_client: LLM 客户端实例
        threshold: 质量门禁阈值
        max_retry: 最大重试次数
    """

    # 默认质量门禁阈值
    QUALITY_THRESHOLD = 0.9

    # 默认最大重试次数
    MAX_RETRY = 3

    # 系统提示词模板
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

    def __init__(
        self,
        config: Dict[str, Any],
        llm_client: Any,
    ) -> None:
        """初始化质量门禁节点

        Args:
            config: 配置字典
            llm_client: LLM 客户端实例
        """
        self.config = config
        self.llm_client = llm_client
        self.threshold = config.get('test', {}).get('retry', {}).get(
            'quality_threshold', self.QUALITY_THRESHOLD
        )
        self.max_retry = config.get('test', {}).get('retry', {}).get(
            'max_attempts', self.MAX_RETRY
        )

    def check(
        self,
        cleaned_data: List[Dict[str, Any]],
        retry_count: int = 0,
    ) -> bool:
        """检查数据质量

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
            print("质量门禁通过")
            self._log_quality_result(quality_result, True)
            return True
        else:
            print("质量门禁未通过")

            if retry_count >= self.max_retry - 1:
                print(f"已达到最大重试次数 ({self.max_retry})，终止测试")
                self._log_quality_result(quality_result, False)
                return False

            # 生成改进建议
            print("正在生成改进建议...")
            return self._retry_with_improvements(cleaned_data, quality_result, retry_count)

    def _evaluate_quality(self, cleaned_data: List[Dict[str, Any]]) -> Dict[str, Any]:
        """评估数据质量

        Args:
            cleaned_data: 清洗后的数据

        Returns:
            质量评估结果
        """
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
        """汇总数据用于评估

        Args:
            cleaned_data: 清洗后的数据

        Returns:
            数据汇总文本
        """
        summary_parts = [
            f"接口数量: {len(cleaned_data)}",
        ]

        for i, api in enumerate(cleaned_data[:5]):  # 只取前5个
            summary_parts.append(
                f"""接口 {i+1}:
- 路径: {api.get('endpoint_path', 'N/A')}
- 方法: {api.get('http_method', 'N/A')}
- 概要: {api.get('endpoint_summary', 'N/A')[:50] if api.get('endpoint_summary') else 'N/A'}
- 参数数: {len(api.get('request_parameters', []))}
- 响应码: {api.get('response_status_codes', [])}"""
            )

        if len(cleaned_data) > 5:
            summary_parts.append(f"... 还有 {len(cleaned_data) - 5} 个接口")

        return "\n".join(summary_parts)

    def _retry_with_improvements(
        self,
        cleaned_data: List[Dict[str, Any]],  # pylint: disable=unused-argument
        quality_result: Dict[str, Any],
        retry_count: int,
    ) -> bool:
        """根据改进建议重试

        Args:
            cleaned_data: 清洗后的数据（当前未使用，预留扩展）
            quality_result: 质量评估结果
            retry_count: 当前重试次数

        Returns:
            重试后的质量检查结果
        """
        issues = quality_result.get('issues', [])
        recommendations = quality_result.get('recommendations', [])

        print(f"发现问题: {', '.join(issues) if issues else '无'}")
        print(f"改进建议: {', '.join(recommendations) if recommendations else '无'}")

        # 调用数据清洗节点进行重试
        from src.nodes.data_cleaner import DataCleaner

        print(f"触发重试 ({retry_count + 2}/{self.max_retry})...")

        # 重试会重新调用数据清洗
        cleaner = DataCleaner(self.config, self.llm_client)
        new_data = cleaner.run()

        # 递归检查
        return self.check(new_data, retry_count + 1)

    def _log_quality_result(
        self,
        quality_result: Dict[str, Any],
        passed: bool,
    ) -> None:
        """记录质量评估结果

        Args:
            quality_result: 质量评估结果
            passed: 是否通过
        """
        log_dir = Path("logs")
        log_dir.mkdir(parents=True, exist_ok=True)

        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        log_file = log_dir / f"quality_gate_{timestamp}.json"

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

    def get_quality_report(
        self,
        cleaned_data: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """获取详细质量报告

        Args:
            cleaned_data: 清洗后的数据

        Returns:
            质量报告
        """
        quality_result = self._evaluate_quality(cleaned_data)

        return {
            'total_interfaces': len(cleaned_data),
            'quality_score': quality_result['quality_score'],
            'dimensions': quality_result['dimensions'],
            'issues': quality_result.get('issues', []),
            'recommendations': quality_result.get('recommendations', []),
            'timestamp': datetime.utcnow().isoformat(),
        }
