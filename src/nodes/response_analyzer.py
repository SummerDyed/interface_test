"""
LLM 响应分析器模块

使用 LLM 分析 HTTP 响应，根据接口业务逻辑和测试场景动态判断测试是否通过。
不使用预定义的断言规则，而是根据返回内容的实际意义来判断。
"""

import json
from typing import Any, Dict, Optional

from src.llm_client import LLMClient


class ResponseAnalyzer:
    """LLM 响应分析器

    负责调用 LLM 分析测试执行结果，根据接口业务逻辑动态判断测试是否通过。

    Attributes:
        config: 配置字典
        llm_client: LLM 客户端实例
        system_prompt: 系统提示词
    """

    # 系统提示词模板
    SYSTEM_PROMPT = """根据测试场景和实际返回内容，客观判断测试结果是否合理，返回JSON：{"passed": true, "reason": "说明", "actual_result": "摘要"}

判断原则：客观判断接口行为是否符合预期，而不是让测试通过。

1. 核心判断依据：
   - 正常场景测试：应该返回成功（code=200且data有效），返回业务错误 = 失败
   - 无效参数测试：应该返回业务错误（code=400），返回业务错误 = 通过
   - 参数缺失测试：应该返回业务错误，返回业务错误 = 通过
   - HTTP 500 = 服务端内部错误，永远判定失败

2. 客观分析响应内容：
   - 如果响应包含明确的业务错误信息（如"XXX不能为空"、"XXX格式不正确"、"XXX值无效"），说明接口正确地拒绝了无效输入
   - 如果响应是"操作成功"或返回有效的业务数据（数字ID），说明请求被正确处理

3. 关键：
   - 测试用例的 title 描述了测试意图，根据意图判断响应是否合理
   - 无效参数测试 → 期望错误响应 → 收到错误 = 正确（passed=True）
   - 正常场景测试 → 期望成功响应 → 收到错误 = 问题（passed=False）
   - HTTP 500 永远说明服务端有问题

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

    def analyze(
        self, case_info: Dict[str, Any], execution_result: Dict[str, Any], api_data: Dict[str, Any] = None
    ) -> Dict[str, Any]:
        """分析测试执行结果

        根据接口业务逻辑和测试场景动态判断测试是否通过。
        不使用预定义的预期结果，而是根据实际返回内容分析。

        Args:
            case_info: 测试用例信息（包含用例ID、标题、场景描述）
            execution_result: HTTP 执行结果
            api_data: API 数据（包含接口信息、参数信息等）

        Returns:
            分析结果，包含 passed、reason、actual_result
        """
        # 提取用例信息
        case_id = case_info.get('case_id', 'Unknown')
        case_title = case_info.get('title', '')
        case_category = case_info.get('category', '')

        # 提取执行结果信息
        actual_status = execution_result.get('status_code')
        actual_response = execution_result.get('response_body', execution_result.get('body', ''))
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
            case_title=case_title,
            case_category=case_category,
            actual_status_code=actual_status,
            actual_response=actual_response,
            duration=duration,
            api_data=api_data,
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
            return self._simple_analysis(actual_status, duration)

    def _build_prompt(
        self,
        case_id: str,
        case_title: str,
        case_category: str,
        actual_status_code: Optional[int],
        actual_response: str,
        duration: int,
        api_data: Dict[str, Any] = None,
    ) -> str:
        """构建 LLM 用户提示词

        根据接口业务逻辑和测试场景构建提示词，让LLM动态判断。

        Args:
            case_id: 用例 ID
            case_title: 用例标题（描述测试场景）
            case_category: 用例类别（equivalence/normal/abnormal/boundary）
            actual_status_code: 实际状态码
            actual_response: 实际响应
            duration: 执行时长
            api_data: API 数据（包含接口信息）

        Returns:
            格式化后的提示词
        """
        # 确保响应是字符串类型
        if not isinstance(actual_response, str):
            actual_response = str(actual_response)

        # 限制响应长度，避免超出 LLM 上下文
        max_response_length = 2000
        truncated_response = actual_response[:max_response_length]
        if len(actual_response) > max_response_length:
            truncated_response += "...(已截断)"

        # 提取接口信息
        endpoint_path = api_data.get('endpoint_path', '') if api_data else ''
        http_method = api_data.get('http_method', '') if api_data else ''
        tags = api_data.get('tags', []) if api_data else []
        category = api_data.get('category', '') if api_data else ''

        # 构建场景描述
        category_desc = {
            'equivalence': '等价类测试（有效/无效参数值）',
            'boundary': '边界值测试（边界条件）',
            'normal': '正常流程测试（happy path）',
            'abnormal': '异常流程测试（错误处理）',
        }.get(case_category, '未知类型测试')

        return f"""接口信息：
- 路径: {http_method} {endpoint_path}
- 标签: {', '.join(tags) if tags else category}
- 测试类型: {category_desc}

测试场景: {case_title}
实际状态码: {actual_status_code or 'N/A'}
实际响应: {truncated_response}
执行时长: {duration}ms

请根据接口用途和测试场景，分析实际返回内容是否合理，判断测试是否通过。
注意：
- 不要根据预设的预期结果判断，而是根据返回内容的实际含义判断
- 正常场景：返回code=0或有效业务数据即为通过
- 异常场景：返回错误提示或业务错误码即为通过
- 未登录时返回401是正常的认证错误"""

    def _validate_result(self, result: Dict[str, Any]) -> Dict[str, Any]:
        """验证 LLM 返回结果的格式

        Args:
            result: LLM 返回的结果

        Returns:
            验证后的结果
        """
        if not isinstance(result, dict):
            # 非字典结果，尝试解析
            return {
                'passed': False,
                'reason': 'LLM 返回结果格式异常',
                'actual_result': str(result)[:200] if result else ''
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
        duration: int,
    ) -> Dict[str, Any]:
        """简单分析（LLM 失败时的回退）

        简单的状态码判断规则：
        - 2xx 状态码：成功
        - 3xx：重定向
        - 4xx：客户端错误
        - 5xx：服务端错误

        Args:
            actual_status: 实际状态码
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
                # 2xx 都认为通过
                passed = True
                reason = "状态码正常（2xx），响应成功"
            elif actual_status >= 300 and actual_status < 400:
                passed = False
                reason = f"重定向响应（{actual_status}），需要进一步检查"
            else:
                # 4xx 错误视为正常业务响应（参数错误等）
                passed = True
                reason = f"客户端错误（{actual_status}），属于正常业务错误响应"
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

