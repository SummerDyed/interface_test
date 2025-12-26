"""
边界值分析测试用例生成器模块

实现基于边界值分析方法的测试用例生成。
"""

from typing import Any, Dict, List


class BoundaryValueGenerator:
    """边界值分析测试用例生成器

    基于边界值分析方法生成测试用例，覆盖参数边界条件。

    生成用例数量: 5-8 个
    """

    SYSTEM_PROMPT = """你是一个资深的 API 测试专家，擅长边界值分析方法。

边界值分析策略：
1. 数值边界：参数的最小值、最大值
2. 长度边界：字符串、数组的最小长度、最大长度
3. 数量边界：分页参数、限制数量的边界
4. 时间边界：时间戳、日期的边界
5. 精确度边界：小数位、浮点数的精度边界

输出 JSON 格式：
{
  "test_cases": [
    {
      "case_id": "BV001",
      "title": "测试用例标题",
      "description": "详细描述测试目的、验证的边界值、测试的 API 接口",
      "preconditions": "前置条件描述",
      "test_steps": [
        {
          "step": 1,
          "action": "发送 HTTP 请求",
          "request": {
            "method": "GET",
            "url": "/api/v1/users",
            "headers": {},
            "params": {},
            "body": {}
          }
        }
      ],
      "expected_result": "预期响应（状态码、响应体关键字段）",
      "test_type": "functional",
      "priority": 1,
      "module": "API模块名",
      "tags": ["边界值", "API测试"],
      "status": "ready"
    }
  ]
}

输出要求：
1. 生成 5-8 个测试用例
2. 每个用例必须明确标注验证的边界值
3. 测试步骤要包含完整的 HTTP 请求信息
4. JSON 格式输出
"""

    def __init__(self, config: Dict[str, Any], llm_client: Any) -> None:
        """初始化生成器

        Args:
            config: 配置字典
            llm_client: LLM 客户端实例
        """
        self.config = config
        self.llm_client = llm_client

    def generate(self, api_data: Dict[str, Any]) -> List[Dict[str, Any]]:
        """生成边界值分析测试用例

        Args:
            api_data: API 数据字典

        Returns:
            测试用例列表
        """
        user_prompt = self._format_api_for_prompt(api_data) + "\n请生成边界值分析测试用例："

        result = self.llm_client.structured_output(
            self.SYSTEM_PROMPT,
            user_prompt,
            "包含所有测试用例的JSON"
        )

        return self._extract_test_cases(result)

    def _format_api_for_prompt(self, api_data: Dict[str, Any]) -> str:
        """格式化 API 信息用于提示词"""
        import json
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
        """从结果中提取测试用例"""
        return result.get('test_cases', [])
