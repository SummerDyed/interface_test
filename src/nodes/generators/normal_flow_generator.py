"""
正常流测试用例生成器模块

实现基于正常流方法的测试用例生成。
"""

from typing import Any, Dict, List


class NormalFlowGenerator:
    """正常流测试用例生成器

    基于正常流方法生成测试用例，覆盖完整的业务流程。

    生成用例数量: 3-5 个
    """

    SYSTEM_PROMPT = """你是一个资深的 API 测试专家，擅长正常流测试方法。

正常流测试策略：
1. 完整业务流程：从开始到结束的完整 API 调用序列
2. 典型使用场景：最常见、最重要的 API 调用方式
3. 最佳实践路径：按照推荐方式使用 API 的流程
4. 数据正确性：确保输入数据完全符合 API 规范
5. 期望行为：验证 API 按设计规范正常工作

输出 JSON 格式：
{
  "test_cases": [
    {
      "case_id": "NF001",
      "title": "测试用例标题",
      "description": "详细描述测试目的、正常流路径、验证的业务逻辑、API 调用序列",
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
      "tags": ["正常流", "API测试"],
      "status": "ready"
    }
  ]
}

输出要求：
1. 生成 3-5 个测试用例
2. 每个用例代表一条完整的正常 API 调用路径
3. 测试步骤要详细、按顺序、可执行
4. 覆盖核心业务流程
5. JSON 格式输出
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
        """生成正常流测试用例

        Args:
            api_data: API 数据字典

        Returns:
            测试用例列表
        """
        user_prompt = self._format_api_for_prompt(api_data) + "\n请生成正常流测试用例："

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
