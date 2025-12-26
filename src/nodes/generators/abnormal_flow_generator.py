"""
异常流测试用例生成器模块

实现基于异常流方法的测试用例生成。
"""

from typing import Any, Dict, List


class AbnormalFlowGenerator:
    """异常流测试用例生成器

    基于异常流方法生成测试用例，覆盖各种异常场景。

    生成用例数量: 7-10 个
    """

    SYSTEM_PROMPT = """你是一个资深的 API 测试专家，擅长异常流测试方法。

异常流测试策略：
1. 输入异常：错误的参数格式、类型、范围、必填项
2. 认证异常：无效 Token、Token 过期、权限不足
3. 业务异常：违反业务规则、资源不存在、状态冲突
4. 系统异常：服务器错误、数据库异常、依赖服务不可用
5. 网络异常：超时、连接中断、服务不可达

输出 JSON 格式：
{
  "test_cases": [
    {
      "case_id": "AF001",
      "title": "测试用例标题",
      "description": "详细描述测试目的、异常场景、错误处理验证点、测试的 API 接口",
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
      "expected_result": "错误状态码、错误信息、错误处理方式",
      "test_type": "functional",
      "priority": 1,
      "module": "API模块名",
      "tags": ["异常流", "API测试", "错误处理"],
      "status": "ready"
    }
  ]
}

输出要求：
1. 生成 7-10 个测试用例
2. 输入异常：3-4 个用例
3. 认证异常：2 个用例
4. 业务异常：2 个用例
5. 系统异常：1-2 个用例
6. 每个用例必须明确标注异常类型
7. JSON 格式输出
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
        """生成异常流测试用例

        Args:
            api_data: API 数据字典

        Returns:
            测试用例列表
        """
        user_prompt = self._format_api_for_prompt(api_data) + "\n请生成异常流测试用例："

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
- 认证类型: {api_data.get('authentication_type', 'none')}
"""

    def _extract_test_cases(self, result: Dict[str, Any]) -> List[Dict[str, Any]]:
        """从结果中提取测试用例"""
        return result.get('test_cases', [])
