"""
测试用例生成器基类模块

提供测试用例生成器的抽象基类，定义通用接口和工具方法。
"""

import json
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Any, Dict, List


class BaseTestGenerator(ABC):
    """测试用例生成器基类

    定义测试用例生成器的通用接口和工具方法。

    Attributes:
        config: 配置字典
        llm_client: LLM 客户端实例
    """

    # 子类必须覆盖
    SYSTEM_PROMPT: str = ""

    def __init__(self, config: Dict[str, Any], llm_client: Any) -> None:
        """初始化生成器

        Args:
            config: 配置字典
            llm_client: LLM 客户端实例
        """
        self.config = config
        self.llm_client = llm_client

    @abstractmethod
    def generate(self, api_data: Dict[str, Any]) -> List[Dict[str, Any]]:
        """生成测试用例

        Args:
            api_data: API 数据字典

        Returns:
            测试用例列表
        """
        pass

    def _format_api_for_prompt(self, api_data: Dict[str, Any]) -> str:
        """格式化 API 信息用于提示词

        Args:
            api_data: API 数据字典

        Returns:
            格式化的 API 描述文本
        """
        return f"""
接口信息:
- 路径: {api_data.get('endpoint_path', '')}
- 方法: {api_data.get('http_method', '')}
- 概要: {api_data.get('endpoint_summary', '')}
- 描述: {api_data.get('endpoint_description', '')}
- 参数: {json.dumps(api_data.get('request_parameters', []), ensure_ascii=False)}
- 请求体: {json.dumps(api_data.get('request_body_example', {}), ensure_ascii=False, default=str)}
- 响应码: {api_data.get('response_status_codes', [])}
"""

    def _extract_test_cases(self, result: Dict[str, Any]) -> List[Dict[str, Any]]:
        """从 LLM 返回结果中提取测试用例

        Args:
            result: LLM 返回的结果字典

        Returns:
            测试用例列表
        """
        return result.get('test_cases', [])

    def _get_timestamp(self) -> str:
        """获取当前时间戳

        Returns:
            ISO 格式时间戳
        """
        return datetime.now(timezone.utc).isoformat()

    def _generate_case_id(self, prefix: str, index: int) -> str:
        """生成用例 ID

        Args:
            prefix: 前缀（如 TC, BV, NF, AF）
            index: 序号

        Returns:
            格式化的用例 ID
        """
        return f"{prefix}{index:03d}"
