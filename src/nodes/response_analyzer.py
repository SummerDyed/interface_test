"""
LLM 响应分析器模块

使用 LLM 分析 HTTP 响应，判断测试是否通过。
同时支持配置中的通用状态码断言规则。
"""

import json
from typing import Any, Dict, Optional

from src.llm_client import LLMClient


class ResponseAnalyzer:
    """LLM 响应分析器

    负责调用 LLM 分析测试执行结果，判断测试是否通过。

    Attributes:
        config: 配置字典
        llm_client: LLM 客户端实例
        system_prompt: 系统提示词
        implicit_status_codes: 隐式状态码规则
    """

    # 系统提示词模板（已压缩）
    SYSTEM_PROMPT = """根据测试结果判断是否通过，返回JSON：{"passed": true, "reason": "说明", "actual_result": "摘要"}

智能判断规则：
1. 2xx 状态码表示成功（即使返回空内容或空数组也是正常的业务响应）
2. 4xx 可能是参数错误，但某些接口可能返回 200 + 业务错误码，这是容错设计
3. 检查响应中的 code 字段：0 表示成功，非 0 表示业务失败
4. 响应时间<5s为正常

只返回JSON，不要其他文字。"""

    def __init__(self, config: Dict[str, Any], llm_client: LLMClient) -> None:
        """初始化 LLM 响应分析器

        Args:
            config: 配置字典
            llm_client: LLM 客户端实例
        """
        self.config = config
        self.llm_client = llm_client
        # 加载提示词配置
        prompts_config = config.get('prompts', {})
        self.system_prompt = prompts_config.get('analyze_prompt', self.SYSTEM_PROMPT)
        # 加载隐式状态码规则
        self.implicit_status_codes = self._load_implicit_status_codes()

    def _load_implicit_status_codes(self) -> Dict[str, Any]:
        """加载配置中的隐式状态码规则

        Returns:
            状态码规则字典
        """
        test_config = self.config.get('test', {})
        implicit_config = test_config.get('implicit_status_codes', {})

        # 如果启用了隐式状态码，返回配置
        if implicit_config.get('enabled', False):
            return {
                'enabled': True,
                'global_errors': implicit_config.get('global_errors', []),
                'type_rules': implicit_config.get('type_rules', []),
            }
        return {'enabled': False, 'global_errors': [], 'type_rules': []}

    def get_expected_status_codes(self, api_data: Dict[str, Any] = None) -> Dict[int, str]:
        """获取预期状态码列表

        Args:
            api_data: API 数据（用于匹配类型规则）

        Returns:
            状态码到描述的映射
        """
        if not self.implicit_status_codes.get('enabled', False):
            return {}

        expected_codes = {}

        # 添加全局错误状态码
        for error in self.implicit_status_codes.get('global_errors', []):
            code = error.get('code')
            if isinstance(code, int):
                expected_codes[code] = error.get('description', '')

        # 如果有 API 数据，尝试匹配类型规则
        if api_data and self.implicit_status_codes.get('type_rules'):
            tags = api_data.get('tags', [])
            category = api_data.get('category', '')

            for rule in self.implicit_status_codes.get('type_rules', []):
                rule_tags = rule.get('tags', [])
                # 检查标签是否匹配
                if any(tag in tags or tag in [category] for tag in rule_tags):
                    for error in rule.get('codes', []):
                        code = error.get('code')
                        if isinstance(code, int):
                            expected_codes[code] = error.get('description', '')

        return expected_codes

    def analyze(
        self, case_info: Dict[str, Any], execution_result: Dict[str, Any], api_data: Dict[str, Any] = None
    ) -> Dict[str, Any]:
        """分析测试执行结果

        Args:
            case_info: 测试用例信息
            execution_result: HTTP 执行结果
            api_data: API 数据（用于获取预期状态码）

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

        # 获取配置中定义的预期状态码
        expected_codes = self.get_expected_status_codes(api_data)

        # 构建 LLM 提示词
        user_prompt = self._build_prompt(
            case_id=case_id,
            expected_result=expected_result,
            expected_status_code=expected_status_code,
            actual_status_code=actual_status,
            actual_response=actual_response,
            duration=duration,
            expected_codes=expected_codes,
        )

        # 调用 LLM 分析
        try:
            result = self.llm_client.structured_output(
                self.system_prompt,
                user_prompt,
                "包含通过/失败判断和原因的JSON",
                limit_type='response_analyze',
                phase=f"响应分析-{case_id}"
            )
            return self._validate_result(result)
        except Exception as e:
            # LLM 调用失败时回退到简单判断
            return self._simple_analysis(actual_status, expected_result, duration, expected_codes)

    def _build_prompt(
        self,
        case_id: str,
        expected_result: str,
        expected_status_code: str,
        actual_status_code: Optional[int],
        actual_response: str,
        duration: int,
        expected_codes: Dict[int, str] = None,
    ) -> str:
        """构建 LLM 用户提示词

        Args:
            case_id: 用例 ID
            expected_result: 预期结果
            expected_status_code: 预期状态码
            actual_status_code: 实际状态码
            actual_response: 实际响应
            duration: 执行时长
            expected_codes: 配置中的预期状态码

        Returns:
            格式化后的提示词
        """
        # 限制响应长度，避免超出 LLM 上下文
        max_response_length = 2000
        truncated_response = actual_response[:max_response_length]
        if len(actual_response) > max_response_length:
            truncated_response += "...(已截断)"

        # 添加预期状态码信息
        codes_info = ""
        if expected_codes:
            codes_list = [f"{code}: {desc}" for code, desc in expected_codes.items()]
            codes_info = f"\n\n配置中定义的预期状态码：\n" + "\n".join(codes_list)

        return f"""{self.SYSTEM_PROMPT}

测试用例: {case_id}
预期状态码: {expected_status_code}
实际状态码: {actual_status_code or 'N/A'}{codes_info}
预期结果: {expected_result}
实际响应: {truncated_response}
执行时长: {duration}ms

请根据以上信息判断测试是否通过。"""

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
        expected_codes: Dict[int, str] = None,
    ) -> Dict[str, Any]:
        """简单分析（LLM 失败时的回退）

        智能判断规则：
        - 2xx 状态码：成功
        - 3xx：重定向，需要检查
        - 4xx/5xx：错误
        - 预期状态码匹配也算通过
        - 特殊情况：某些参数错误可能仍返回 200（业务容错），需要结合响应内容判断

        Args:
            actual_status: 实际状态码
            expected_result: 预期结果
            duration: 执行时长
            expected_codes: 配置中的预期状态码

        Returns:
            简单分析结果
        """
        # 判断状态码
        if actual_status is None:
            passed = False
            reason = "无法获取状态码"
        elif actual_status in (expected_codes or {}):
            # 状态码匹配配置中的预期状态码
            passed = True
            expected_desc = expected_codes.get(actual_status, '')
            reason = f"状态码 {actual_status} 符合预期（{expected_desc}）"
        elif actual_status < 500:
            if actual_status >= 200 and actual_status < 300:
                # 2xx 都认为通过（即使返回空内容也是正常的业务响应）
                passed = True
                reason = "状态码正常（2xx），响应成功"
            elif actual_status >= 300 and actual_status < 400:
                passed = False
                reason = f"重定向响应（{actual_status}），需要进一步检查"
            else:
                # 4xx 错误，但如果响应中包含有效业务数据也算通过
                passed = False
                reason = f"客户端错误（{actual_status}），参数可能不合法"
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

