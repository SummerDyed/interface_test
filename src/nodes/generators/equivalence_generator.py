"""
等价类划分测试用例生成器模块

实现基于等价类划分方法的测试用例生成。
"""

from typing import Any, Dict, List


class EquivalencePartitionGenerator:
    """等价类划分测试用例生成器

    基于等价类划分方法生成测试用例，覆盖有效和无效输入。

    生成用例数量: 5-7 个
    """

    SYSTEM_PROMPT = """你是一个资深的 API 测试专家，擅长等价类划分测试方法。

等价类划分策略：
1. 有效等价类：符合 API 规范的有效参数值
2. 无效等价类：不符合 API 规范的无效参数值
3. 边界等价类：参数值的临界边界
4. 类型等价类：不同数据类型的参数值

每个等价类至少生成 1-2 个测试用例。

输出 JSON 格式：
{
  "test_cases": [
    {
      "case_id": "EQ001",
      "title": "测试用例标题",
      "description": "详细描述测试目的、验证的参数等价类、测试的 API 接口",
      "preconditions": "前置条件描述（认证状态、环境准备、数据准备）",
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
      "tags": ["等价类", "API测试"],
      "status": "ready"
    }
  ]
}

输出要求：
1. 生成 5-7 个测试用例
2. 每个用例必须明确标注验证的参数和等价类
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
        """生成等价类划分测试用例

        Args:
            api_data: API 数据字典

        Returns:
            测试用例列表
        """
        user_prompt = self._format_api_for_prompt(api_data) + "\n请生成等价类划分测试用例："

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
