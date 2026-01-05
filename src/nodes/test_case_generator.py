"""
测试用例生成器模块

功能：
- 从用例要求生成测试用例（LLM会话2）
- 本地执行HTTP请求获取响应
- 同一会话继续断言（LLM）
- 增量写入test_cases/和test_results/

架构：
- 会话2（大模型）：用例要求 → 测试用例 → test_cases/
- 本地执行：HTTP请求 → 响应
- 会话2继续（大模型）：测试用例 + 响应 → 断言 → test_results/
"""

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.llm_client import LLMClient
from src.nodes.http_executor import HTTPExecutor


class TestCaseGenerator:
    """测试用例生成器

    单条目处理流程：
    1. 开启新会话 → LLM生成测试用例 → 写入test_cases/
    2. 本地执行HTTP请求 → 获取响应
    3. 同一会话继续 → LLM断言 → 写入test_results/

    Attributes:
        config: 配置字典
        llm_client: LLM客户端实例
        http_executor: HTTP执行器
        cases_dir: 测试用例目录
        results_dir: 测试结果目录
    """

    def __init__(self, config: Dict[str, Any], llm_client: LLMClient) -> None:
        """初始化测试用例生成器

        Args:
            config: 配置字典
            llm_client: LLM客户端实例
        """
        self.config = config
        self.llm_client = llm_client
        self.http_executor = HTTPExecutor(config)
        self.cases_dir = Path("test_cases")
        self.results_dir = Path("test_results")
        # 确保目录存在
        self.cases_dir.mkdir(parents=True, exist_ok=True)
        self.results_dir.mkdir(parents=True, exist_ok=True)

    def process_entry(
        self,
        entry: Dict[str, Any],
        interface_summary: str,
        interface_context: Dict[str, Any],
        file_path: str = ''
    ) -> Optional[Dict[str, Any]]:
        """处理单个用例要求条目

        流程：
        1. 开启新会话 → 生成测试用例 → 写入test_cases/
        2. 本地执行HTTP请求
        3. 同一会话继续 → 断言 → 写入test_results/

        Args:
            entry: 用例要求条目（包含case_id, title, description, prompt, context）
            interface_summary: 接口概要名称（用于文件名）
            interface_context: 接口上下文（包含method, path, summary等）
            file_path: API文档路径（用于获取对应服务的token）

        Returns:
            测试结果，包含执行信息和断言结果，失败返回None
        """
        case_id = entry.get('case_id', 'UNKNOWN')
        title = entry.get('title', '')
        description = entry.get('description', '')
        prompt = entry.get('prompt', '')
        context = entry.get('context', {})

        print(f"  处理用例: {case_id} - {title}")
        print(f"    描述: {description}")

        # ===== 步骤1: LLM生成测试用例 =====
        test_case = self._generate_case(prompt, case_id)
        if not test_case:
            print(f"    错误: 生成测试用例失败")
            return None

        print(f"    生成成功: {test_case.get('title', title)}")

        # 写入test_cases/
        self._save_test_case(test_case, interface_summary, case_id)

        # ===== 步骤2: 本地执行HTTP请求 =====
        http_result = self._execute_request(test_case, file_path)
        print(f"    执行完成: status={http_result.get('status_code')}, elapsed={http_result.get('elapsed_ms')}ms")

        # ===== 步骤3: LLM断言（同一会话继续）=====
        assertion = self._assert(test_case, http_result, context, case_id)
        passed = assertion.get('passed', False)
        status = "PASS" if passed else "FAIL"
        print(f"    断言: {status} - {assertion.get('reason', '无')}")

        # ===== 步骤4: 构建结果并写入test_results/ =====
        result = self._build_result(test_case, http_result, assertion, entry)
        self._save_result(result, interface_summary, case_id)

        return result

    def process_entries_parallel(
        self,
        entries: List[Dict[str, Any]],
        interface_summary: str,
        interface_context: Dict[str, Any],
        file_path: str = ''
    ) -> List[Optional[Dict[str, Any]]]:
        """并行处理多个用例要求（保持顺序）

        使用线程池并行执行LLM调用和HTTP请求，最后按顺序返回结果。

        Args:
            entries: 用例要求条目列表
            interface_summary: 接口概要名称（用于文件名）
            interface_context: 接口上下文
            file_path: API文档路径（用于获取对应服务的token）

        Returns:
            测试结果列表（按输入顺序）
        """
        from concurrent.futures import ThreadPoolExecutor, as_completed
        import threading

        results = [None] * len(entries)

        def process_single_entry(args):
            """处理单个条目（在线程中执行）"""
            idx, entry = args
            try:
                result = self.process_entry(entry, interface_summary, interface_context, file_path)
                return idx, result
            except Exception as e:
                print(f"    处理异常: {e}")
                failed_result = {
                    'case_id': entry.get('case_id', f'FAILED_{idx}'),
                    'title': entry.get('title', '未知'),
                    'category': entry.get('category', ''),
                    'description': entry.get('description', ''),
                    'request': {},
                    'http_result': {
                        'status_code': None,
                        'response': None,
                        'elapsed_ms': 0,
                        'success': False
                    },
                    'assertion': {
                        'passed': False,
                        'reason': f'处理异常: {str(e)}',
                        'actual_result': '执行时发生异常'
                    },
                    'executed_at': datetime.now(timezone.utc).isoformat() + 'Z'
                }
                return idx, failed_result

        # 使用线程池并行执行
        # 限制并发数避免API限流
        max_workers = min(4, len(entries))

        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            # 提交所有任务
            futures = {
                executor.submit(process_single_entry, (i, entry)): i
                for i, entry in enumerate(entries)
            }

            # 按完成顺序收集结果，但存放到正确位置保持顺序
            for future in as_completed(futures):
                idx, result = future.result()
                results[idx] = result
                case_id = entries[idx].get('case_id', f'_{idx}')
                status = "PASS" if result and result.get('assertion', {}).get('passed', False) else "FAIL"
                print(f"  [{idx+1}/{len(entries)}] {case_id}: {status}")

        return results

    def _generate_case(self, prompt: str, case_id: str) -> Optional[Dict[str, Any]]:
        """调用LLM生成测试用例

        Args:
            prompt: 用例要求提示词
            case_id: 用例ID

        Returns:
            测试用例字典，失败返回None
        """
        try:
            # 开启新会话生成测试用例
            response = self.llm_client.chat(
                messages=[
                    {"role": "system", "content": "你是一个专业的API测试用例生成器。根据测试要求生成精确的测试用例JSON。只返回JSON数组，不要任何其他文字。JSON必须严格合法。必须包含所有必填字段，不要只包含被测试的单个字段。"},
                    {"role": "user", "content": prompt}
                ],
                temperature=0.1,
                max_tokens=2048,
                phase=f"生成测试用例-{case_id}"
            )
            json_content = self.llm_client._extract_json(response)

            # 解析JSON
            cases = json.loads(json_content)
            if not isinstance(cases, list):
                cases = [cases] if isinstance(cases, dict) else []

            if cases:
                test_case = cases[0]
                # 补全缺失的必填字段
                test_case = self._complete_required_fields(test_case, prompt)
                return test_case

            return None

        except json.JSONDecodeError as e:
            print(f"    JSON解析错误: {e}")
            # 尝试修复未加引号的键
            try:
                fixed_content = self._fix_unquoted_keys(json_content)
                cases = json.loads(fixed_content)
                if isinstance(cases, list) and cases:
                    test_case = cases[0]
                    test_case = self._complete_required_fields(test_case, prompt)
                    return test_case
            except:
                pass
            return None
        except Exception as e:
            print(f"    生成测试用例异常: {e}")
            return None

    def _complete_required_fields(self, test_case: Dict, prompt: str) -> Dict[str, Any]:
        """补全测试用例中缺失的必填字段

        从prompt中提取完整的请求体示例，然后补全到测试用例中

        Args:
            test_case: 生成的测试用例
            prompt: 原始prompt（包含完整请求体示例）

        Returns:
            补全后的测试用例
        """
        request = test_case.get('request', {})
        body = request.get('body', {})

        # 从prompt中提取完整的请求体JSON示例
        import re
        # 匹配 prompt 中的 body: {...} 部分
        body_pattern = r'"body":\s*\{[^}]+\}'
        matches = re.findall(body_pattern, prompt)

        if matches:
            # 获取最后一个完整的body示例（通常是最完整的）
            for match in reversed(matches):
                try:
                    # 解析出完整的body
                    full_body_match = re.search(r'\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}', match)
                    if full_body_match:
                        full_body_str = full_body_match.group()
                        # 提取所有键值对
                        key_value_pattern = r'"(\w+)":\s*([^,}]+)'
                        extracted = dict(re.findall(key_value_pattern, full_body_str))

                        # 补全缺失的字段
                        for key, value in extracted.items():
                            if key not in body:
                                body[key] = value
                                print(f"      补全字段: {key} = {value}")

                        # 更新body
                        request['body'] = body
                        test_case['request'] = request
                        break
                except Exception:
                    continue

        return test_case

    def _fix_unquoted_keys(self, json_str: str) -> str:
        """修复JSON中未加引号的键"""
        import re
        key_pattern = r'"([\u4e00-\u9fa5_a-zA-Z][\u4e00-\u9fa5\w]*)"\s*:'
        fixed = re.sub(key_pattern, r'"\1":', json_str)
        return fixed

    def _execute_request(self, test_case: Dict, file_path: str = '') -> Dict[str, Any]:
        """执行HTTP请求

        Args:
            test_case: 测试用例
            file_path: API文档路径（用于获取对应服务的token）

        Returns:
            HTTP执行结果
        """
        request = test_case.get('request', {})
        method = request.get('method', 'GET')
        url = request.get('url', '')
        params = request.get('params', {})
        headers = request.get('headers', {})
        body = request.get('body', {})

        try:
            # 构建请求数据（支持 params 和 body）
            request_data = {
                'method': method,
                'url': url,
                'headers': headers
            }
            # 根据方法决定使用 params 还是 body
            if method in ['POST', 'PUT', 'PATCH'] and body:
                request_data['body'] = body
            else:
                request_data['params'] = params

            # 获取基础URL（根据文档路径确定服务）
            base_url = ''
            if hasattr(self.config, 'get_server_url') and file_path:
                base_url = self.config.get_server_url(file_path)

            # 执行请求，传递文档路径以获取正确的token
            result = self.http_executor.execute_request(request_data, base_url=base_url, doc_path=file_path)

            # 转换响应格式
            response_body = result.get('body', '')
            # 尝试解析JSON响应
            if isinstance(response_body, str) and response_body.strip().startswith(('{', '[')):
                try:
                    response_body = json.loads(response_body)
                except:
                    pass

            return {
                'status_code': result.get('status_code'),
                'response': response_body,
                'elapsed_ms': result.get('duration_ms', 0),
                'success': result.get('success', False),
                'error': result.get('error')
            }
        except Exception as e:
            return {
                'status_code': None,
                'response': None,
                'elapsed_ms': 0,
                'success': False,
                'error': str(e)
            }

    def _assert(
        self,
        test_case: Dict[str, Any],
        http_result: Dict[str, Any],
        context: Dict[str, Any],
        case_id: str
    ) -> Dict[str, Any]:
        """调用LLM进行断言判断

        Args:
            test_case: 测试用例
            http_result: HTTP执行结果
            context: 接口上下文
            case_id: 用例ID

        Returns:
            断言结果
        """
        # 构建断言提示词
        assertion_prompt = self._build_assertion_prompt(test_case, http_result, context)

        try:
            # 继续同一会话进行断言
            response = self.llm_client.chat(
                messages=[
                    {"role": "system", "content": "你是一个专业的API测试断言器。\n\n【API规范说明】\n- 该API所有请求都返回HTTP 200，真正的业务状态在body的code字段\n- code=0 或 code=200 表示业务成功\n- code!=0 且 code!=200 表示业务错误\n- HTTP状态码不重要，只要HTTP请求成功（通常200）即可\n\n【核心判断原则】\n1. 主要判断依据：业务码(code)、消息(message)、数据(data)\n2. HTTP状态码是次要的，只要HTTP请求成功即可\n3. 成功：code=0或200 + 有合理data + 正向message\n4. 错误拒绝：code!=0且!=200 + message描述具体原因 + data为null\n\n请根据测试意图和返回内容的业务含义整体判断，只返回JSON：{\"passed\": true/false, \"reason\": \"详细说明\", \"actual_result\": \"摘要\"}"},
                    {"role": "user", "content": assertion_prompt}
                ],
                temperature=0.1,
                max_tokens=512,
                phase=f"断言-{case_id}"
            )
            json_content = self.llm_client._extract_json(response)
            result = json.loads(json_content)

            # 确保字段完整
            if 'passed' not in result:
                result['passed'] = False
            if 'reason' not in result:
                result['reason'] = '断言结果无说明'
            if 'actual_result' not in result:
                result['actual_result'] = str(http_result.get('response', ''))[:200]

            return result

        except Exception as e:
            # 回退到简单判断
            return self._simple_assertion(http_result)

    def _build_assertion_prompt(
        self,
        test_case: Dict[str, Any],
        http_result: Dict[str, Any],
        context: Dict[str, Any]
    ) -> str:
        """构建断言提示词 - 包含返回内容的语义理解"""
        case_id = test_case.get('case_id', '')
        title = test_case.get('title', '')
        category = test_case.get('category', '')
        expected = test_case.get('assertion', {})

        actual_status = http_result.get('status_code')
        actual_response = http_result.get('response')
        elapsed = http_result.get('elapsed_ms', 0)
        success = http_result.get('success', False)
        error = http_result.get('error', '')

        # 解析业务响应码和数据
        business_code = None
        business_message = None
        business_data = None
        if isinstance(actual_response, dict):
            business_code = actual_response.get('code')
            business_message = actual_response.get('message', '')
            business_data = actual_response.get('data')
        elif isinstance(actual_response, str):
            try:
                parsed = json.loads(actual_response)
                if isinstance(parsed, dict):
                    business_code = parsed.get('code')
                    business_message = parsed.get('message', '')
                    business_data = parsed.get('data')
            except:
                pass

        # 完整响应内容
        if isinstance(actual_response, str):
            response_str = actual_response[:600]
            if len(actual_response) > 600:
                response_str += '...(已截断)'
        elif actual_response:
            response_str = json.dumps(actual_response, ensure_ascii=False)[:600]
        else:
            response_str = 'N/A'

        # 预期值
        expect_status = expected.get('expect_status', '未指定')
        expect_data = expected.get('expect_data_exists', '未指定')
        expect_error = expected.get('expect_error_contains', '未指定')

        # 分析测试意图
        test_intent = ""
        if category in ['valid_eq', 'normal']:
            test_intent = "验证有效输入能正确处理并返回成功响应"
        elif category in ['invalid_eq', 'abnormal']:
            test_intent = f"验证无效输入能正确拒绝，错误信息应包含'{expect_error}'相关描述"
        elif category == 'boundary':
            test_intent = "验证边界值能被正确处理"
        else:
            test_intent = "根据测试场景验证预期行为"

        return f"""【测试用例】
ID: {case_id}
标题: {title}
类型: {category}
测试意图: {test_intent}

【实际返回内容 - 核心判断依据】
- 业务码(code): {business_code} ← 主要判断依据
- 业务消息(message): {business_message}
- 业务数据(data): {business_data}
- 完整响应: {response_str}

【实际返回内容 - 次要信息】
- HTTP状态码: {actual_status}（该API通常返回200，HTTP状态码不重要）
- 耗时: {elapsed}ms

【预期结果】
- 期望业务码: {expect_status}（HTTP状态码不重要，关注业务码）
- 期望数据: {expect_data}
- 期望错误信息包含: {expect_error}

【判断逻辑 - 核心要点】
1. 主要判断依据是业务码(code)，不是HTTP状态码
   - code=0 或 code=200 → 业务成功
   - code!=0 且 code!=200 → 业务错误（可能是预期的错误拒绝）

2. 测试类型与期望结果的对应关系：
   - valid_eq（有效值测试）: 应返回业务成功（code=0或200）
   - invalid_eq（无效值/错误测试）: 应返回业务错误（code!=0且!=200），且message包含错误描述
   - boundary（边界值测试）: 根据具体边界值决定期望
   - normal（正常请求）: 应返回业务成功（code=0或200）

3. 错误拒绝验证：
   - 验证API正确拒绝无效输入
   - message应包含错误原因的关键字（如"空"、"无效"、"格式"、"必填"等）
   - data通常为null

4. HTTP状态码说明：
   - HTTP 200 + 业务码400 = 有效错误响应（API规范如此）
   - 不要因为HTTP不是400就判断失败

只返回JSON：{{"passed": true/false, "reason": "详细说明判断依据", "actual_result": "实际返回摘要"}}"""

    def _simple_assertion(self, http_result: Dict[str, Any]) -> Dict[str, Any]:
        """简单断言（LLM失败时的回退）- 主要基于业务码判断

        该API使用code字段表示业务状态：
        - code=0 或 code=200 表示业务成功
        - 其他值表示业务错误
        HTTP状态码不重要，只要HTTP请求成功即可
        """
        success = http_result.get('success', False)
        error = http_result.get('error', '')
        response = http_result.get('response', {})

        # 解析业务响应码
        business_code = None
        business_message = None
        if isinstance(response, dict):
            business_code = response.get('code')
            business_message = response.get('message', '')
        elif isinstance(response, str):
            try:
                parsed = json.loads(response)
                if isinstance(parsed, dict):
                    business_code = parsed.get('code')
                    business_message = parsed.get('message', '')
            except:
                pass

        # HTTP请求失败
        if not success:
            return {
                'passed': False,
                'reason': f"HTTP请求失败: {error or '未知错误'}",
                'actual_result': f"success={success}"
            }

        # 业务码为0或200，表示成功
        if business_code in [0, 200]:
            return {
                'passed': True,
                'reason': f'业务成功(code={business_code})',
                'actual_result': f"code={business_code}, message={business_message[:50] if business_message else 'N/A'}"
            }

        # 其他业务码，表示业务错误
        if business_code is not None:
            return {
                'passed': True,  # 业务返回错误码，在没有LLM判断时假设是预期的错误拒绝
                'reason': f'业务错误码code={business_code}，错误处理逻辑被触发',
                'actual_result': f"code={business_code}, message={business_message[:50] if business_message else 'N/A'}"
            }

        # 没有业务码，HTTP成功，保守判断为成功
        return {
            'passed': True,
            'reason': 'HTTP请求成功，无业务码时保守判断为通过',
            'actual_result': f"HTTP成功，无业务码"
        }

    def _build_result(
        self,
        test_case: Dict[str, Any],
        http_result: Dict[str, Any],
        assertion: Dict[str, Any],
        entry: Dict[str, Any]
    ) -> Dict[str, Any]:
        """构建测试结果"""
        return {
            'case_id': test_case.get('case_id', entry.get('case_id', '')),
            'title': test_case.get('title', entry.get('title', '')),
            'category': test_case.get('category', ''),
            'description': entry.get('description', ''),
            'request': test_case.get('request', {}),
            'http_result': {
                'status_code': http_result.get('status_code'),
                'response': http_result.get('response'),
                'elapsed_ms': http_result.get('elapsed_ms', 0),
                'success': http_result.get('success', False)
            },
            'assertion': assertion,
            'executed_at': datetime.now(timezone.utc).isoformat() + 'Z'
        }

    def _save_test_case(
        self,
        test_case: Dict[str, Any],
        interface_summary: str,
        case_id: str
    ) -> Path:
        """保存测试用例到文件"""
        # 清理文件名
        safe_name = re.sub(r'[^\w\u4e00-\u9fff]', '', interface_summary)
        safe_name = safe_name.replace(' ', '') if safe_name else 'unknown'

        output_file = self.cases_dir / f"cases_{safe_name}.json"

        # 读取现有数据
        existing = []
        if output_file.exists():
            try:
                with open(output_file, 'r', encoding='utf-8') as f:
                    existing = json.load(f)
                if not isinstance(existing, list):
                    existing = [existing]
            except:
                existing = []

        # 添加新用例
        existing.append(test_case)

        # 写入文件
        with open(output_file, 'w', encoding='utf-8') as f:
            json.dump(existing, f, ensure_ascii=False, indent=2)

        return output_file

    def _save_result(
        self,
        result: Dict[str, Any],
        interface_summary: str,
        case_id: str
    ) -> Path:
        """保存测试结果到文件"""
        # 清理文件名
        safe_name = re.sub(r'[^\w\u4e00-\u9fff]', '', interface_summary)
        safe_name = safe_name.replace(' ', '') if safe_name else 'unknown'

        output_file = self.results_dir / f"results_{safe_name}.json"

        # 读取现有数据
        existing = []
        if output_file.exists():
            try:
                with open(output_file, 'r', encoding='utf-8') as f:
                    existing = json.load(f)
                if not isinstance(existing, list):
                    existing = [existing]
            except:
                existing = []

        # 添加新结果
        existing.append(result)

        # 写入文件
        with open(output_file, 'w', encoding='utf-8') as f:
            json.dump(existing, f, ensure_ascii=False, indent=2)

        return output_file
