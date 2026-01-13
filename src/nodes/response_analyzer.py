"""
LLM 响应分析器模块

使用 LLM 分析 HTTP 响应，根据接口业务逻辑和测试场景动态判断测试是否通过。
不使用预定义的断言规则，而是根据返回内容的实际意义来判断。
"""

import json
from typing import Any, Dict, List, Optional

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
    SYSTEM_PROMPT = """根据测试场景、业务响应内容(Business Code/Message)和数据库变化信息，客观判断测试结果是否合理，返回JSON：{"passed": true, "reason": "说明", "actual_result": "摘要"}

判断原则：客观判断接口行为是否符合预期，而不是让测试通过。

【优先级1 - HTTP状态码快速失败（无需LLM）】
- HTTP 500: 服务端内部错误，直接判定失败
- HTTP 503/502: 服务不可用，直接判定失败
- HTTP 401: 未授权错误，由LLM根据业务场景判断（某些场景401是正常的）
- 其他HTTP错误（4xx/5xx）: 交给LLM根据业务码判断

【优先级2 - 业务响应内容（核心判断依据）】
- 业务码(code): 0=成功，其他=失败/错误
- 业务消息(message): 错误时必须有明确描述
- 响应数据(data): 正常时必须有有效业务数据

【优先级3 - 数据库变化（写入/修改/删除操作必须验证）】
- INSERT操作: 数据库必须有新记录创建，change_type=insert
- UPDATE操作: 指定字段必须有实际变化，changed_fields与预期一致
- DELETE操作: 数据库记录必须消失，after_state=None
- 数据库变化是最终判断依据：HTTP成功但数据库无变化 = 失败

【数据库变化数据提交规则】
- 如果operation是insert/update/delete，必须将变更后的完整数据提交给大模型判断
- 数据内容应包含：变更字段、新值、执行前后对比
- 大模型根据数据内容验证：
  1. 数据是否符合业务逻辑要求
  2. 变更的字段和值是否准确
  3. 是否遗漏必改/必填字段

【判断规则】
- 正常场景测试：期望code=0且数据库变化符合预期 → 全部满足=通过
- 无效参数测试：期望code≠0且数据库无变化 → 全部满足=通过
- HTTP 500/502/503：直接失败，无需LLM
- HTTP 401：由LLM根据业务场景判断是否合理
- 数据库变化与HTTP响应必须一致：
  * code=0 + 数据库变化符合预期 → PASS
  * code≠0 + 数据库无变化 → PASS（正确拒绝）
  * code=0 + 数据库无变化 → FAIL（数据未处理）
  * code≠0 + 数据库有变化 → FAIL（数据不一致）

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
        self, case_info: Dict[str, Any], execution_result: Dict[str, Any], api_data: Dict[str, Any] = None,
        database_change: Dict[str, Any] = None
    ) -> Dict[str, Any]:
        """分析测试执行结果

        根据接口业务逻辑和测试场景动态判断测试是否通过。
        不使用预定义的预期结果，而是根据实际返回内容分析。
        可选地综合数据库变化信息进行断言。

        Args:
            case_info: 测试用例信息（包含用例ID、标题、场景描述）
            execution_result: HTTP 执行结果
            api_data: API 数据（包含接口信息、参数信息等）
            database_change: 数据库变化信息（可选，包含 operation, change_type, before_state, after_state, comparison）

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

        # HTTP 5xx（服务端错误）直接判定失败，无需LLM
        # 注意：401 未授权错误不直接判失败，由 LLM 根据业务场景判断
        if actual_status in (500, 502, 503):
            if actual_status == 500:
                reason = "HTTP 500 服务端内部错误，测试不通过"
            elif actual_status == 502:
                reason = "HTTP 502 网关错误，服务不可用"
            else:
                reason = "HTTP 503 服务暂时不可用"
            return {
                'passed': False,
                'reason': reason,
                'actual_result': f"状态码: {actual_status}"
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
            database_change=database_change,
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
        database_change: Dict[str, Any] = None,
    ) -> str:
        """构建 LLM 用户提示词

        根据接口业务逻辑和测试场景构建提示词，让LLM动态判断。
        如果提供了 database_change，将其作为断言的重要参考。

        Args:
            case_id: 用例 ID
            case_title: 用例标题（描述测试场景）
            case_category: 用例类别（equivalence/normal/abnormal/boundary）
            actual_status_code: 实际状态码
            actual_response: 实际响应
            duration: 执行时长
            api_data: API 数据（包含接口信息）
            database_change: 数据库变化信息（可选）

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

        # 构建数据库变化信息（如果有）
        # 查询操作(SELECT)不做数据库变化判断，只展示数据
        # 数据操作(INSERT/UPDATE/DELETE)需要验证数据变化是否生效
        db_info = ""
        is_write_operation = False  # 标记是否为写操作
        if database_change:
            operation = database_change.get('operation', 'unknown')
            change_type = database_change.get('change_type', 'unknown')
            before_state = database_change.get('before_state')
            after_state = database_change.get('after_state')
            comparison = database_change.get('comparison', {})

            # 判断是否为写操作（INSERT/UPDATE/DELETE）
            write_operations = ['insert', 'create', 'add', 'update', 'modify', 'edit', 'delete', 'remove']
            is_write_operation = operation in write_operations

            # 格式化执行前后的数据（移除内部字段）
            def format_state(state):
                if state is None:
                    return "无数据"
                display_fields = {k: v for k, v in state.items() if k not in ['_row', '_cursor']}
                return json.dumps(display_fields, ensure_ascii=False, default=str)[:500]

            before_str = format_state(before_state)
            after_str = format_state(after_state)

            # 构建字段变化摘要
            changes_summary = []
            for field, vals in comparison.items():
                if vals.get('before') != vals.get('after'):
                    changes_summary.append(f"  - {field}: {vals['before']} → {vals['after']}")

            changes_str = "\n".join(changes_summary) if changes_summary else "  无变化"

            # 根据操作类型生成不同的数据内容说明
            data_content_section = ""
            if not is_write_operation:
                # 查询操作(SELECT)：只展示数据，不做变化验证
                if after_state:
                    display_fields = {k: v for k, v in after_state.items() if k not in ['_row', '_cursor']}
                    data_content_section = f"""
【查询返回数据】
{json.dumps(display_fields, ensure_ascii=False, indent=2, default=str)}

请验证：返回数据是否符合业务逻辑（结构、字段值、列表内容等）。"""
                elif before_state:
                    display_fields = {k: v for k, v in before_state.items() if k not in ['_row', '_cursor']}
                    data_content_section = f"""
【查询返回数据】
{json.dumps(display_fields, ensure_ascii=False, indent=2, default=str)}

请验证：返回数据是否符合业务逻辑。"""
            elif operation in ['insert', 'create', 'add'] and after_state:
                # INSERT: 展示新创建的数据内容
                display_fields = {k: v for k, v in after_state.items() if k not in ['_row', '_cursor']}
                data_content_section = f"""
【新创建的数据内容】
{json.dumps(display_fields, ensure_ascii=False, indent=2, default=str)}

请验证：新创建的数据是否符合业务逻辑要求（如必填字段是否完整、数据类型是否正确等）。"""
            elif operation in ['update', 'modify', 'edit'] and after_state:
                # UPDATE: 展示变更的字段和新值
                changed_fields = comparison.get('changed_fields', {})
                if changed_fields:
                    data_content_section = f"""
【变更的字段及新值】
{json.dumps(changed_fields, ensure_ascii=False, indent=2, default=str)}

请验证：字段变更是否符合业务逻辑要求（值是否正确、是否遗漏必改字段等）。"""
                else:
                    data_content_section = f"""
【更新后数据】
{after_str}

请验证：数据更新是否正确。"""
            elif operation in ['delete', 'remove'] and before_state:
                # DELETE: 展示被删除的数据
                display_fields = {k: v for k, v in before_state.items() if k not in ['_row', '_cursor']}
                data_content_section = f"""
【被删除的数据】
{json.dumps(display_fields, ensure_ascii=False, indent=2, default=str)}

请验证：删除的数据是否正确（确认删除的是目标数据）。"""

            # 生成数据库验证总结
            if not is_write_operation:
                # 查询操作：只展示数据，不做变化验证
                db_info = f"""
## 数据库数据展示
【操作类型】: 查询操作 (SELECT)
【返回数据】:
{after_str if after_str else before_str if before_str else '无数据'}
{data_content_section}

【判断规则】
- 查询操作：根据返回数据的结构、字段值、列表内容判断是否符合业务逻辑
- code=0 且 data有效 = 通过
- code≠0 且 message有错误描述 = 通过（正常业务错误）"""
            elif operation in ['insert', 'create', 'add']:
                db_info = f"""
## 数据库变化验证
【操作类型】: 新增数据 (INSERT)
【执行前状态】: {before_str}
【执行后状态】: {after_str}
【变化类型】: {change_type}
{data_content_section}

【判断规则】
- 通过条件：code=0 且 数据库有新记录
- 失败条件：code=0 但 数据库无变化，或 code≠0 但 数据库有记录"""
            elif operation in ['update', 'modify', 'edit']:
                db_info = f"""
## 数据库变化验证
【操作类型】: 更新数据 (UPDATE)
【执行前状态】: {before_str}
【执行后状态】: {after_str}
【字段变化】:
{changes_str if changes_str else "  无变化"}
{data_content_section}

【判断规则】
- 通过条件：code=0 且 指定字段值正确更新
- 失败条件：code=0 但 字段值未更新，或 code≠0 但 数据库已变化"""
            elif operation in ['delete', 'remove']:
                db_info = f"""
## 数据库变化验证
【操作类型】: 删除数据 (DELETE)
【执行前状态】: {before_str}
【执行后状态】: {after_str}
【变化类型】: {change_type}
{data_content_section}

【判断规则】
- 通过条件：code=0 且 数据库记录消失
- 失败条件：code=0 但 记录仍存在，或 code≠0 但 记录已删除"""
            else:
                db_info = f"""
## 数据库变化
【操作类型】: {operation}
【变化类型】: {change_type}
【执行前】: {before_str}
【执行后】: {after_str}
{data_content_section}"""

        return f"""【接口信息】
- 路径: {http_method} {endpoint_path}
- 标签: {', '.join(tags) if tags else category}
- 测试类型: {category_desc}

【测试场景】
{case_title}

【实际返回内容 - 核心判断依据】
HTTP状态码: {actual_status_code or 'N/A'}（仅作通讯判断，非业务结果）
业务码(code): {actual_status_code or 'N/A'}
业务消息(message): {truncated_response}

【数据库变化验证】{db_info}

请根据业务码(Business Code)和业务消息(Business Message)判断测试结果：
- code=0 表示业务成功，code≠0 表示业务失败/错误
- 数据库变化是写入/修改/删除操作的最终判断依据
- HTTP 5xx/401 已在前置检查中判定失败，此处仅判断业务逻辑

请综合判断测试是否通过，只返回JSON。HTTP 401由你根据业务场景判断是否合理。"""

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

    # ==================== 新增: 响应结构验证相关方法 ====================

    def validate_response_structure(
        self,
        actual_response: Dict[str, Any],
        expected_schema: Dict[str, Any],
        required_fields: List[str] = None
    ) -> Dict[str, Any]:
        """验证响应结构与API文档定义一致

        Args:
            actual_response: 实际响应数据
            expected_schema: 期望的响应结构定义
            required_fields: 必填字段列表

        Returns:
            验证结果，包含 passed, missing_fields, type_errors, consistency_issues
        """
        result = {
            'passed': True,
            'missing_fields': [],
            'type_errors': [],
            'consistency_issues': [],
            'warnings': []
        }

        if not actual_response:
            result['passed'] = False
            result['reason'] = '响应为空'
            return result

        # 提取数据部分
        data = actual_response.get('data')
        if data is None:
            result['passed'] = False
            result['missing_fields'].append('data')
            return result

        # 处理数组类型响应
        if isinstance(data, list):
            items = data
        elif isinstance(data, dict):
            items = [data]
        else:
            result['passed'] = False
            result['type_errors'].append(f'data类型应为array或object，实际为{type(data).__name__}')
            return result

        if not items:
            # 空数据场景，检查是否有警告
            if required_fields:
                result['warnings'].append('响应为空数组，但定义了必填字段')
            return result

        # 验证每条记录
        expected_fields = expected_schema.get('fields', []) if expected_schema else []

        for idx, item in enumerate(items):
            if not isinstance(item, dict):
                continue

            # 1. 检查必填字段
            for field in expected_fields:
                field_name = field.get('name', '')
                if field.get('required', False) and field_name not in item:
                    result['missing_fields'].append(f'[{idx}].{field_name}')

            # 2. 检查字段类型
            for field in expected_fields:
                field_name = field.get('name', '')
                expected_type = field.get('type', 'string')
                if field_name in item:
                    actual_value = item[field_name]
                    actual_type = self._get_python_type(actual_value)
                    if not self._is_type_compatible(actual_type, expected_type):
                        result['type_errors'].append(
                            f'[{idx}].{field_name}: 期望{expected_type}，实际{actual_type}'
                        )

            # 3. 检查关联字段一致性
            consistency_issues = self._check_field_consistency(item)
            result['consistency_issues'].extend(
                f'[{idx}].{issue}' for issue in consistency_issues
            )

        # 设置最终结果
        if result['missing_fields'] or result['type_errors']:
            result['passed'] = False

        result['reason'] = self._format_validation_result(result)
        return result

    def _get_python_type(self, value: Any) -> str:
        """获取Python类型名称"""
        if value is None:
            return 'null'
        if isinstance(value, bool):
            return 'boolean'
        if isinstance(value, int):
            return 'integer'
        if isinstance(value, float):
            return 'number'
        if isinstance(value, str):
            return 'string'
        if isinstance(value, list):
            return 'array'
        if isinstance(value, dict):
            return 'object'
        return 'unknown'

    def _is_type_compatible(self, actual_type: str, expected_type: str) -> bool:
        """检查类型是否兼容"""
        # 类型映射
        type_mapping = {
            'integer': ['integer', 'number'],
            'number': ['number', 'integer', 'float'],
            'boolean': ['boolean'],
            'string': ['string'],
            'array': ['array'],
            'object': ['object'],
        }

        expected_options = type_mapping.get(expected_type.lower(), [expected_type.lower()])
        return actual_type.lower() in expected_options

    def _check_field_consistency(self, item: Dict[str, Any]) -> List[str]:
        """检查关联字段一致性

        例如: gender (0/1/2) 与 genderText (未知/男/女) 是否一致
        """
        issues = []

        # gender 与 genderText 一致性检查
        if 'gender' in item and 'genderText' in item:
            gender = item['gender']
            gender_text = item['genderText']

            # 定义标准的 gender 映射
            gender_map = {
                0: '未知',
                1: '男',
                2: '女',
                '0': '未知',
                '1': '男',
                '2': '女',
            }

            expected_text = gender_map.get(gender)
            if expected_text and expected_text != gender_text:
                issues.append(
                    f'gender={gender} 应对应 genderText="{expected_text}"，实际为"{gender_text}"'
                )

        # relationship 与 relationshipText 一致性检查
        if 'relationship' in item and 'relationshipText' in item:
            rel = item['relationship']
            rel_text = item['relationshipText']

            # 常见的关系映射
            relationship_map = {
                1: '本人',
                2: '配偶',
                3: '子女',
                4: '父母',
                5: '其他',
                '1': '本人',
                '2': '配偶',
                '3': '子女',
                '4': '父母',
                '5': '其他',
            }

            expected_text = relationship_map.get(rel)
            if expected_text and expected_text != rel_text:
                issues.append(
                    f'relationship={rel} 应对应 relationshipText="{expected_text}"，实际为"{rel_text}"'
                )

        # status 与 statusText 一致性检查
        if 'status' in item and 'statusText' in item:
            status = item['status']
            status_text = item['statusText']

            status_map = {
                0: '禁用',
                1: '启用',
                2: '待审核',
                3: '已拒绝',
                '0': '禁用',
                '1': '启用',
                '2': '待审核',
                '3': '已拒绝',
            }

            expected_text = status_map.get(status)
            if expected_text and expected_text != status_text:
                issues.append(
                    f'status={status} 应对应 statusText="{expected_text}"，实际为"{status_text}"'
                )

        return issues

    def _format_validation_result(self, result: Dict[str, Any]) -> str:
        """格式化验证结果为字符串"""
        parts = []

        if result['missing_fields']:
            parts.append(f"缺失字段: {', '.join(result['missing_fields'][:5])}")
            if len(result['missing_fields']) > 5:
                parts[-1] += f" 等共{len(result['missing_fields'])}个"

        if result['type_errors']:
            parts.append(f"类型错误: {', '.join(result['type_errors'][:3])}")
            if len(result['type_errors']) > 3:
                parts[-1] += f" 等共{len(result['type_errors'])}个"

        if result['consistency_issues']:
            parts.append(f"字段不一致: {', '.join(result['consistency_issues'][:3])}")
            if len(result['consistency_issues']) > 3:
                parts[-1] += f" 等共{len(result['consistency_issues'])}个"

        if result.get('warnings'):
            parts.append(f"警告: {', '.join(result['warnings'][:3])}")

        if not parts:
            return "响应结构验证通过"

        return "; ".join(parts)

    def validate_empty_data_response(
        self,
        actual_response: Dict[str, Any]
    ) -> Dict[str, Any]:
        """验证空数据场景响应

        Args:
            actual_response: 实际响应数据

        Returns:
            验证结果
        """
        result = {
            'passed': True,
            'reason': '',
            'actual_result': ''
        }

        if not actual_response:
            result['passed'] = False
            result['reason'] = '响应为空'
            result['actual_result'] = 'N/A'
            return result

        # 检查业务码
        code = actual_response.get('code', -1)
        if code != 0:
            result['passed'] = False
            result['reason'] = f'期望code=0，实际code={code}'
            result['actual_result'] = str(actual_response)
            return result

        # 检查data字段
        data = actual_response.get('data')
        if data is None:
            result['passed'] = False
            result['reason'] = 'data字段不存在'
            result['actual_result'] = str(actual_response)
            return result

        # 检查是否为空数组或空对象
        if isinstance(data, list):
            if len(data) == 0:
                result['reason'] = 'data为空数组，符合空数据场景预期'
                result['actual_result'] = 'code=0, data=[]'
            else:
                result['passed'] = False
                result['reason'] = f'期望空数据，实际返回{len(data)}条记录'
                result['actual_result'] = f'code=0, data={len(data)}条'
        elif isinstance(data, dict):
            if len(data) == 0:
                result['reason'] = 'data为空对象，符合空数据场景预期'
                result['actual_result'] = 'code=0, data={}'
            else:
                result['passed'] = False
                result['reason'] = f'期望空数据，data包含{len(data)}个字段'
                result['actual_result'] = f'code=0, data={list(data.keys())}'
        else:
            result['passed'] = False
            result['reason'] = f'data类型应为array或object，实际为{type(data).__name__}'
            result['actual_result'] = str(actual_response)

        return result

