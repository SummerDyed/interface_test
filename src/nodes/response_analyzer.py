"""
LLM 响应分析器模块

使用 LLM 分析 HTTP 响应，判断测试是否通过。
"""

from typing import Any, Dict, Optional

from src.llm_client import LLMClient


class ResponseAnalyzer:
    """LLM 响应分析器

    负责调用 LLM 分析测试执行结果，判断测试是否通过。

    Attributes:
        config: 配置字典
        llm_client: LLM 客户端实例
        system_prompt: 系统提示词
    """

    SYSTEM_PROMPT = """你是一个测试结果分析专家，请根据以下测试执行结果，判断测试是否通过。

测试用例信息：
- 用例ID：{case_id}
- 预期结果：{expected_result}
- 预期状态码：{expected_status_code}

实际执行结果：
- 实际状态码：{actual_status_code}
- 实际响应：{actual_response}
- 执行时长：{duration}ms

请判断测试是否通过：
1. 状态码是否匹配（2xx 通常表示成功）
2. 响应体是否包含预期内容或符合预期格式
3. 响应时间是否在合理范围内（< 5s）

请返回JSON格式：
{{
  "passed": true/false,
  "reason": "通过/失败的原因说明",
  "actual_result": "实际响应摘要"
}}
"""

    def __init__(self, config: Dict[str, Any], llm_client: LLMClient) -> None:
        """初始化 LLM 响应分析器

        Args:
            config: 配置字典
            llm_client: LLM 客户端实例
        """
        self.config = config
        self.llm_client = llm_client

    def analyze(
        self, case_info: Dict[str, Any], execution_result: Dict[str, Any]
    ) -> Dict[str, Any]:
        """分析测试执行结果

        Args:
            case_info: 测试用例信息
            execution_result: HTTP 执行结果

        Returns:
            分析结果，包含 passed、reason、actual_result
        """
        # 提取用例信息
        case_id = case_info.get('case_id', 'Unknown')
        expected_result = case_info.get('expected_result', '')
        expected_status_code = case_info.get('expected_status_code', '200')

        # 提取执行结果信息
        actual_status = execution_result.get('status_code')
        actual_response = execution_result.get('body', '')
        duration = execution_result.get('duration_ms', 0)
        success = execution_result.get('success', False)

        # 如果执行失败，直接返回失败
        if not success:
            error = execution_result.get('error', 'Unknown error')
            return {
                'passed': False,
                'reason': f"执行失败: {error}",
                'actual_result': f"状态码: {actual_status}, 响应: N/A"
            }

        # 构建 LLM 提示词
        user_prompt = self._build_prompt(
            case_id=case_id,
            expected_result=expected_result,
            expected_status_code=expected_status_code,
            actual_status_code=actual_status,
            actual_response=actual_response,
            duration=duration,
        )

        # 调用 LLM 分析
        try:
            result = self.llm_client.structured_output(
                self.SYSTEM_PROMPT,
                user_prompt,
                "包含通过/失败判断和原因的JSON"
            )
            return self._validate_result(result)
        except Exception as e:
            # LLM 调用失败时回退到简单判断
            return self._simple_analysis(actual_status, expected_result, duration)

    def _build_prompt(
        self,
        case_id: str,
        expected_result: str,
        expected_status_code: str,
        actual_status_code: Optional[int],
        actual_response: str,
        duration: int,
    ) -> str:
        """构建 LLM 用户提示词

        Args:
            case_id: 用例 ID
            expected_result: 预期结果
            expected_status_code: 预期状态码
            actual_status_code: 实际状态码
            actual_response: 实际响应
            duration: 执行时长

        Returns:
            格式化后的提示词
        """
        # 限制响应长度，避免超出 LLM 上下文
        max_response_length = 2000
        truncated_response = actual_response[:max_response_length]
        if len(actual_response) > max_response_length:
            truncated_response += "...(已截断)"

        return self.SYSTEM_PROMPT.format(
            case_id=case_id,
            expected_result=expected_result,
            expected_status_code=expected_status_code,
            actual_status_code=actual_status_code or 'N/A',
            actual_response=truncated_response,
            duration=duration,
        )

    def _validate_result(self, result: Dict[str, Any]) -> Dict[str, Any]:
        """验证 LLM 返回结果的格式

        Args:
            result: LLM 返回的结果

        Returns:
            验证后的结果
        """
        if not isinstance(result, dict):
            # 非字典结果视为验证失败
            return {
                'passed': False,
                'reason': 'LLM 返回结果格式异常',
                'actual_result': ''
            }

        # 确保必填字段存在
        if 'passed' not in result:
            result['passed'] = False
        if 'reason' not in result:
            result['reason'] = 'LLM 返回结果格式异常'
        if 'actual_result' not in result:
            result['actual_result'] = ''

        return result

    def _simple_analysis(
        self,
        actual_status: Optional[int],
        expected_result: str,
        duration: int,
    ) -> Dict[str, Any]:
        """简单分析（LLM 失败时的回退）

        基于状态码和执行时间进行简单判断。

        Args:
            actual_status: 实际状态码
            expected_result: 预期结果
            duration: 执行时长

        Returns:
            简单分析结果
        """
        # 判断状态码
        if actual_status is None:
            passed = False
            reason = "无法获取状态码"
        elif actual_status < 500:
            if actual_status >= 200 and actual_status < 300:
                passed = True
                reason = "状态码正常（2xx）"
            elif actual_status >= 300 and actual_status < 400:
                passed = False
                reason = f"重定向响应（{actual_status}），需要进一步检查"
            else:
                passed = True
                reason = f"状态码 {actual_status}，业务判断为通过"
        else:
            passed = False
            reason = f"服务器错误（{actual_status}）"

        # 检查执行时间
        if duration > 5000:
            reason += f"，但执行时间较长（{duration}ms）"

        return {
            'passed': passed,
            'reason': reason,
            'actual_result': f"状态码: {actual_status}, 耗时: {duration}ms"
        }
