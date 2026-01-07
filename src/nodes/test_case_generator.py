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
import os

from src.llm_client import LLMClient
from src.nodes.http_executor import HTTPExecutor

# 调试日志函数
def debug_log(message: str):
    """将调试信息写入文件"""
    try:
        log_dir = Path("logs")
        log_dir.mkdir(exist_ok=True)
        log_path = log_dir / "url_debug.log"
        # 使用 UTF-8 编码，避免 Windows GBK 编码问题
        with open(log_path, 'a', encoding='utf-8') as f:
            f.write(f"[{datetime.now().isoformat()}] {message}\n")
    except Exception as e:
        pass  # 静默处理日志错误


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
        # 断言结果缓存 - 避免重复LLM调用
        # key: f"{status_code}_{business_code}_{category}_{title_key}"
        self._assertion_cache: Dict[str, Dict[str, Any]] = {}

    def process_entry(
        self,
        entry: Dict[str, Any],
        interface_summary: str,
        interface_context: Dict[str, Any],
        file_path: str = ''
    ) -> Optional[Dict[str, Any]]:
        """处理单个用例要求条目

        流程：
        1. 开启会话 → 生成测试用例 → 写入test_cases/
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

        # ===== 步骤1: LLM生成测试用例（开启会话）=====
        # 每个用例独立会话，生成和断言在同一会话中复用上下文
        system_prompt = "你是一个专业的API测试用例生成器。根据测试要求生成精确的测试用例JSON。只返回JSON数组，不要任何其他文字。JSON必须严格合法。必须包含所有必填字段，不要只包含被测试的单个字段。"

        test_case = self._generate_case(prompt, case_id, system_prompt)
        if not test_case:
            print(f"    错误: 生成测试用例失败")
            return None

        print(f"    生成成功: {test_case.get('title', title)}")

        # 写入test_cases/
        self._save_test_case(test_case, interface_summary, case_id)

        # ===== 步骤2: 本地执行HTTP请求 =====
        http_result = self._execute_request(test_case, file_path)
        print(f"    执行完成: status={http_result.get('status_code')}, elapsed={http_result.get('elapsed_ms')}ms")

        # ===== 步骤3: LLM断言（同一会话继续，只传递用例+执行结果）=====
        # 只传递测试用例摘要和HTTP响应，不传对话历史
        assertion = self._assert(test_case, http_result, context, case_id, system_prompt)
        passed = assertion.get('passed', False)
        status = "PASS" if passed else "FAIL"
        print(f"    断言: {status} - {assertion.get('reason', '无')}")

        # ===== 步骤4: 构建结果并写入test_results/ =====
        # 使用修复后的request（包含正确的URL）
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

    def _generate_case(
        self,
        prompt: str,
        case_id: str,
        system_prompt: str
    ) -> Optional[Dict[str, Any]]:
        """调用LLM生成测试用例

        Args:
            prompt: 用例要求提示词
            case_id: 用例ID
            system_prompt: 系统提示词

        Returns:
            测试用例字典，失败返回None
        """
        try:
            # 构建生成消息
            generate_messages = [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": prompt}
            ]
            response = self.llm_client.chat(
                messages=generate_messages,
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
            # 获取基础URL（根据文档路径确定服务）
            base_url = ''
            if hasattr(self.config, 'get_server_url') and file_path:
                base_url = self.config.get_server_url(file_path)
                debug_log(f"file_path={file_path}, base_url={base_url}")

            # print(f"      DEBUG: file_path={file_path}, base_url={base_url}")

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

            # 自动添加 Authorization header（如果不存在）
            if 'Authorization' not in request_data.get('headers', {}):
                # 获取对应服务的 token
                token = self.http_executor._get_token(file_path) if hasattr(self.http_executor, '_get_token') else ''
                if token:
                    request_data['headers']['Authorization'] = f'Bearer {token}'
                    print(f"      自动添加Authorization头")

            # 修复URL：如果LLM生成了错误的完整URL，需要替换为正确的服务URL
            if url.startswith('http://') or url.startswith('https://'):
                # 获取正确的base_url
                correct_base = base_url if base_url else ''
                if not correct_base:
                    correct_base = self._get_correct_base_url(file_path)

                debug_log(f"url={url}, base_url={base_url}, correct_base={correct_base}")
                # print(f"      DEBUG: url={url}, base_url={base_url}, correct_base={correct_base}")

                if correct_base:
                    # 从原始URL提取路径部分（移除协议和主机）
                    url_match = re.match(r'https?://[^/]+(.*)', url)
                    if url_match:
                        full_path = url_match.group(1)

                        # 提取端点路径（移除服务前缀如 /admin/api/v1/）
                        # 端点路径应该是 /admin/api/v1/admins 这样的格式
                        endpoint_path = full_path

                        # 移除可能存在的服务名前缀（如 /maiban-user/, /maiban-admin/）
                        # 匹配 /maiban-xxx/ 模式并移除
                        endpoint_path = re.sub(r'/maiban-[^/]+/', '/', endpoint_path)

                        # 组合成正确的URL
                        url = correct_base.rstrip('/') + endpoint_path
                        debug_log(f"修复URL: {url}")
                        # print(f"      修复URL: {url}")
                        # 更新 request_data 中的 URL
                        request_data['url'] = url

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
                'error': result.get('error'),
                'request': request_data  # 返回修复后的request
            }
        except Exception as e:
            return {
                'status_code': None,
                'response': None,
                'elapsed_ms': 0,
                'success': False,
                'error': str(e),
                'request': request_data  # 返回修复后的request
            }

    def _extract_required_params(self, context: Dict[str, Any]) -> List[str]:
        """从API文档中提取必填参数列表

        Args:
            context: 接口上下文

        Returns:
            必填参数名称列表
        """
        required_params = []
        params = context.get('parameters', [])
        for param in params:
            if param.get('required', False):
                param_name = param.get('name', '')
                if param_name:
                    required_params.append(param_name)
        return required_params

    def _extract_optional_params(self, context: Dict[str, Any]) -> List[str]:
        """从API文档中提取非必填参数列表

        Args:
            context: 接口上下文

        Returns:
            非必填参数名称列表
        """
        optional_params = []
        params = context.get('parameters', [])
        for param in params:
            if not param.get('required', False):
                param_name = param.get('name', '')
                if param_name:
                    optional_params.append(param_name)
        return optional_params

    def _assert(
        self,
        test_case: Dict[str, Any],
        http_result: Dict[str, Any],
        context: Dict[str, Any],
        case_id: str,
        system_prompt: str
    ) -> Dict[str, Any]:
        """调用LLM进行断言判断

        Args:
            test_case: 测试用例
            http_result: HTTP执行结果
            context: 接口上下文
            case_id: 用例ID
            system_prompt: 系统提示词（用于生成阶段的）

        Returns:
            断言结果
        """
        # 解析业务响应码
        actual_response = http_result.get('response')
        business_code = None
        business_message = None
        if isinstance(actual_response, dict):
            business_code = actual_response.get('code')
            business_message = actual_response.get('message', '')
        elif isinstance(actual_response, str):
            try:
                parsed = json.loads(actual_response)
                if isinstance(parsed, dict):
                    business_code = parsed.get('code')
                    business_message = parsed.get('message', '')
            except:
                pass

        # 生成缓存key: status_businessCode_category_titleKey
        title = test_case.get('title', '')[:15].replace(' ', '_').replace('测试', '')
        title_key = ''.join(c for c in title if c.isalnum()) if title else 'unknown'
        cache_key = f"{http_result.get('status_code')}_{business_code}_{test_case.get('category')}_{title_key}"

        # 检查缓存 - 命中则直接返回
        if cache_key in self._assertion_cache:
            cached = self._assertion_cache[cache_key].copy()
            cached['cached'] = True  # 标记为缓存命中
            return cached

        # 从context获取HTTP方法，用于构建判断规则
        method = context.get('method', '')
        category = test_case.get('category', '')
        is_boundary = context.get('is_boundary', False)
        is_abnormal = context.get('is_abnormal', False)
        is_required = context.get('is_required', None)  # 必填参数标记
        param_name = context.get('param_name', '')  # 被测试的参数名
        attack_type = context.get('attack_type', '')  # 攻击类型（用于异常测试）

        # 构建断言提示词
        assertion_prompt = self._build_assertion_prompt(test_case, http_result, context, is_required, param_name, attack_type)
        # 打印时忽略编码错误（Windows GBK 控制台可能无法显示某些 Unicode 字符）
        try:
            print(f"    断言提示词:\n{assertion_prompt}")
        except UnicodeEncodeError:
            print(f"    断言提示词: [包含Unicode字符，详见日志文件]")

        try:
            # 根据HTTP方法判断接口类型
            is_query = method.upper() == 'GET'
            is_write = method.upper() in ['POST', 'PUT', 'PATCH', 'DELETE']

            # 构建判断规则 - 智能化的参数容忍度判断
            if is_query:
                if is_required is True:
                    # 必填参数测试：错误容忍度低
                    rules_hint = "查询接口-必填参数：必填参数缺失时，服务器应返回业务错误(code≠0/200)"
                elif is_required is False:
                    # 可选参数测试：错误容忍度高
                    rules_hint = "查询接口-可选参数：可选参数缺失时，服务器可容忍返回成功(code=0/200)"
                else:
                    rules_hint = "查询接口：非必填参数可被容忍返回成功，必填参数缺失返回业务错误"
            elif is_write:
                rules_hint = "增删改接口：所有参数都严格校验，期望code=0或200表示成功"
            else:
                rules_hint = "根据业务码和消息判断结果"

            # 边界值测试特殊规则
            if is_boundary:
                rules_hint += "；边界值测试：服务器拒绝无效值=通过，接受则需根据业务逻辑判断是否合理"

            # 异常测试特殊规则 - 智能判断
            if is_abnormal:
                if attack_type in ['SQL注入', 'XSS攻击', 'JSON注入', 'Unicode注入']:
                    rules_hint += f"；安全测试({attack_type})：服务器应拒绝恶意输入=通过，接受则存在安全漏洞"
                elif attack_type in ['超长字符串', '特殊字符']:
                    rules_hint += f"；输入校验测试({attack_type})：服务器可拒绝或接受，需结合message语义判断"
                else:
                    rules_hint += "；异常测试：服务器拒绝恶意输入=通过；接受则可能存在安全漏洞"

            # 构建断言消息：system + 测试用例摘要 + HTTP响应结果
            # 只传递断言需要的核心信息，不包含之前用例生成的对话历史
            # 专门的断言 system prompt
            assertion_system_prompt = """你是一个专业的API测试断言器。
根据测试用例信息和服务器响应结果，判断测试是否通过。

判断规则：
1. 业务成功 = code(0或200)
2. 业务错误 = code不是0或200
3. 安全/边界测试时：
   - 服务器拒绝恶意输入(code≠0/200) → PASS
   - 服务器识别攻击后使用默认参数处理并返回(code=0/200) → PASS（防御策略：攻击转为默认值）
   - 服务器直接接受恶意输入且使用原参数 → FAIL（安全漏洞）
4. 根据测试类型(有效值/异常/边界/安全)综合判断

请返回JSON格式：
{
    "passed": true/false,  // 测试是否通过
    "reason": "判断理由说明",
    "actual_result": "实际结果描述"
}

只返回JSON，不要任何其他文字。"""
            assertion_messages = [
                {"role": "system", "content": assertion_system_prompt},
                {"role": "user", "content": assertion_prompt}
            ]

            # 同一会话继续断言
            response = self.llm_client.chat(
                messages=assertion_messages,
                temperature=0.1,
                max_tokens=512,
                phase=f"断言-{case_id}"
            )
            json_content = self.llm_client._extract_json(response)

            # 调试日志：记录提取的JSON内容
            debug_log(f"[{case_id}] 提取的JSON内容: {json_content[:500] if len(json_content) > 500 else json_content}")

            result = json.loads(json_content)

            # 调试日志：记录解析结果
            debug_log(f"[{case_id}] 解析结果: {str(result)[:500]}")

            # 确保字段完整
            if 'passed' not in result:
                result['passed'] = False
            if 'reason' not in result:
                result['reason'] = '断言结果无说明'
            if 'actual_result' not in result:
                result['actual_result'] = str(http_result.get('response', ''))[:200]

            # 缓存结果
            self._assertion_cache[cache_key] = result.copy()
            result['cached'] = False

            # 后处理：对于 ABN 测试，根据用户需求调整判断结果
            # 规则：如果返回 code=200 + 空列表，视为服务器正确处理了攻击，应判 PASS
            if is_abnormal and not result.get('passed', True):
                response = http_result.get('response', {})
                if isinstance(response, dict):
                    business_code = response.get('code')
                    business_data = response.get('data')
                    if business_code in [0, 200] and isinstance(business_data, dict):
                        data_list = business_data.get('list', [])
                        data_total = business_data.get('total', 0)
                        if (isinstance(data_list, list) and len(data_list) == 0) or data_total == 0:
                            result['passed'] = True
                            result['reason'] = f'安全测试通过：服务器返回默认结果(空列表)，攻击输入被安全处理(后处理修正)'

            return result

        except Exception as e:
            # 从请求中提取params作为request_params
            request_params = test_case.get('request', {}).get('params', {})
            return self._simple_assertion(
                http_result,
                request_params=request_params,
                is_boundary=is_boundary,
                is_abnormal=is_abnormal,
                is_required=is_required
            )

    def _fix_url_service(self, url: str, doc_path: str) -> str:
        """修复URL中的服务名称

        根据文档路径中的目录名确定正确的服务，替换URL中的错误服务名

        Args:
            url: 原始URL（可能包含错误的服务名）
            doc_path: API文档路径

        Returns:
            修复后的URL
        """
        if not doc_path or not url:
            return url

        # 获取目录名
        parent_name = Path(doc_path).parent.name
        mapping = {
            'user': 'maiban-user',
            'nurse': 'maiban-nurse',
            'admin': 'maiban-admin',
            'auth': 'maiban-auth'
        }
        correct_service = mapping.get(parent_name, '')

        if not correct_service:
            return url

        # 查找当前URL中的服务名
        import re
        # 匹配 /maiban-xxx/ 模式
        service_pattern = r'/maiban-(user|nurse|admin|auth)/'
        match = re.search(service_pattern, url)

        if match:
            current_service = match.group(1)
            # 如果服务名不匹配，进行替换
            if current_service != correct_service.split('-')[-1]:
                url = re.sub(r'/maiban-[^/]+/', f'/{correct_service}/', url)
                print(f"      修复服务: maiban-{current_service} -> {correct_service}")

        return url

    def _get_correct_base_url(self, doc_path: str) -> str:
        """根据文档路径获取正确的服务基础URL

        Args:
            doc_path: API文档路径

        Returns:
            正确的服务基础URL
        """
        if not doc_path:
            return ''

        # 获取服务配置 - 兼容 ConfigLoader 对象和字典
        if hasattr(self.config, '_config'):
            # ConfigLoader 对象
            config_dict = self.config._config
            services = config_dict.get('test_server', {}).get('services', {})
            mapping = config_dict.get('test_server', {}).get('directory_mapping', {})
        elif isinstance(self.config, dict):
            # 字典
            services = self.config.get('test_server', {}).get('services', {})
            mapping = self.config.get('test_server', {}).get('directory_mapping', {})
        else:
            return ''

        # 从路径提取目录名
        parent_name = Path(doc_path).parent.name
        service_name = mapping.get(parent_name, '')

        debug_log(f"_get_correct_base_url: doc_path={doc_path}, parent_name={parent_name}, service_name={service_name}, services_keys={list(services.keys()) if services else 'empty'}")

        if service_name and service_name in services:
            url = services[service_name].get('url', '')
            debug_log(f"found service URL: {url}")
            return url

        # 回退映射
        fallback_mapping = {
            'user': 'http://120.79.173.8:8201/maiban-user',
            'nurse': 'http://120.79.173.8:8201/maiban-nurse',
            'admin': 'http://120.79.173.8:8201/maiban-admin',
            'auth': 'http://120.79.173.8:8201/maiban-auth'
        }
        fallback_url = fallback_mapping.get(parent_name, '')
        debug_log(f"fallback URL: {fallback_url}")
        return fallback_url

    def _build_assertion_prompt(
        self,
        test_case: Dict[str, Any],
        http_result: Dict[str, Any],
        context: Dict[str, Any],
        is_required: bool = None,
        param_name: str = '',
        attack_type: str = ''
    ) -> str:
        """构建断言提示词 - 包含返回内容的语义理解和业务场景分析"""
        case_id = test_case.get('case_id', '')
        title = test_case.get('title', '')
        category = test_case.get('category', '')
        description = test_case.get('description', '')
        expected = test_case.get('assertion', {})

        # 从context获取业务上下文（兼容不同字段名）
        interface_summary = context.get('interface_summary') or context.get('summary', '')
        endpoint = context.get('endpoint') or context.get('path', '')
        api_description = context.get('description', '')
        method = context.get('method', '')  # 从context获取HTTP方法

        actual_status = http_result.get('status_code')
        actual_response = http_result.get('response')
        elapsed = http_result.get('elapsed_ms', 0)
        success = http_result.get('success', False)
        error = http_result.get('error', '')

        # 解析业务响应码和数据
        business_code = None
        business_message = None
        business_data = None
        response_structure = None
        if isinstance(actual_response, dict):
            business_code = actual_response.get('code')
            business_message = actual_response.get('message', '')
            business_data = actual_response.get('data')
            response_structure = list(actual_response.keys()) if actual_response else []
        elif isinstance(actual_response, str):
            try:
                parsed = json.loads(actual_response)
                if isinstance(parsed, dict):
                    business_code = parsed.get('code')
                    business_message = parsed.get('message', '')
                    business_data = parsed.get('data')
                    response_structure = list(parsed.keys()) if parsed else []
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
        test_scenario = ""
        tolerance_level = ""  # 错误容忍度说明

        if category in ['valid_eq', 'normal']:
            test_intent = "验证有效输入能正确处理并返回成功响应"
            test_scenario = "这是一个正常业务场景测试，期望服务器成功处理请求"
        elif category in ['invalid_eq']:
            test_intent = f"验证无效输入能正确拒绝，错误信息应包含'{expect_error}'相关描述"
            if is_required is True:
                test_scenario = f"【必填参数严格校验】{param_name}是必填参数，传入无效值时服务器必须返回业务错误码(code≠0/200)"
                tolerance_level = "【错误容忍度：低】必填参数测试，服务器必须拒绝无效值，返回错误码"
            elif is_required is False:
                test_scenario = f"【非必填参数宽容处理】{param_name}是非必填参数，传入无效值时服务器可使用默认值，返回成功码也是可接受的"
                tolerance_level = "【错误容忍度：高】非必填参数测试，服务器可宽容处理（使用默认值），返回成功(code=0/200)也判PASS"
            else:
                test_scenario = "这是一个异常测试，期望服务器拒绝无效输入并返回业务错误码"
                tolerance_level = "【错误容忍度：低】参数校验测试，期望返回业务错误码"
        elif category == 'abnormal':
            test_intent = f"验证恶意输入({attack_type})能被正确过滤和拒绝"
            if attack_type in ['SQL注入', 'XSS攻击', 'JSON注入', 'Unicode注入']:
                test_scenario = f"安全攻击测试({attack_type})：服务器应检测并拒绝恶意输入，保护系统安全"
                tolerance_level = "【错误容忍度：极低】安全相关测试，恶意输入必须被拒绝，接受则存在安全漏洞"
            else:
                test_scenario = f"异常输入测试({attack_type})：服务器应正确处理异常情况"
                tolerance_level = "【错误容忍度：中】异常输入测试，需结合message语义判断处理是否合理"
        elif category == 'boundary':
            test_intent = "验证边界值能被正确处理"
            test_scenario = "边界值测试：输入在有效范围边缘，期望服务器正确处理"
            tolerance_level = "【错误容忍度：中】边界值测试，拒绝或接受都可能合理，需结合业务逻辑判断"
        else:
            test_intent = "根据测试场景验证预期行为"
            test_scenario = "根据测试类型判断预期行为"

        # 业务码语义分析
        code_semantic = ""
        if business_code in [0, 200]:
            code_semantic = "✓ 业务成功：code=0或200表示请求被成功处理"
        elif business_code == 40001:
            code_semantic = "✗ 参数错误：请求参数不合法"
        elif business_code == 40101:
            code_semantic = "✗ 未授权：需要登录或Token无效"
        elif business_code == 40301:
            code_semantic = "✗ 权限不足：无权限执行此操作"
        elif business_code == 40401:
            code_semantic = "✗ 资源不存在：指定的数据不存在"
        elif business_code == 50001:
            code_semantic = "✗ 服务器错误：内部处理异常"
        else:
            code_semantic = f"? 未知业务码：code={business_code}，需要结合message判断"

        # 检测是否使用了默认值处理（攻击防御策略）
        default_check_info = ""
        is_business_success = business_code in [0, 200]  # 在此作用域内定义
        if category in ['abnormal', 'boundary'] and is_business_success:
            # 从请求参数获取被测试的参数值
            req_params = test_case.get('request', {}).get('params', {})
            if isinstance(business_data, dict):
                default_checks = []
                # 检查 pageNum 是否被修正
                req_page_num = req_params.get('pageNum')
                resp_page_num = business_data.get('pageNum')
                if req_page_num == 0 and resp_page_num == 1:
                    default_checks.append("pageNum: 0→1(默认页码)")

                # 检查 pageSize 是否被修正
                req_page_size = req_params.get('pageSize')
                resp_page_size = business_data.get('pageSize')
                if req_page_size == 0 and resp_page_size and resp_page_size > 0:
                    default_checks.append(f"pageSize: 0→{resp_page_size}(默认数量)")

                if default_checks:
                    default_check_info = f"\n【防御策略检测】服务器使用了默认参数处理：{'; '.join(default_checks)}"

        return f"""【业务场景分析】
接口名称: {interface_summary}
接口路径: {method} {endpoint}
接口描述: {api_description}
测试场景: {test_scenario}
{tolerance_level}

【测试用例】
ID: {case_id}
标题: {title}
类型: {category}
用例描述: {description}
测试意图: {test_intent}
被测试参数: {param_name if param_name else 'N/A'}
攻击类型: {attack_type if attack_type else 'N/A'}

【实际返回内容 - 核心判断依据】
业务码(code): {business_code}
业务码语义: {code_semantic}
业务消息(message): {business_message}
响应结构字段: {response_structure if response_structure else 'N/A'}

【实际返回内容 - 数据详情】
业务数据(data): {json.dumps(business_data, ensure_ascii=False)[:300] if business_data else 'N/A'}{default_check_info}

【完整响应】
{response_str}

【性能指标】
响应时间: {elapsed}ms
HTTP状态码: {actual_status}（该API通常返回200，关注业务码）

【预期结果】
期望业务码: {expect_status}
期望数据存在: {expect_data}
期望错误包含: {expect_error}

【智能判断指南】
1. 正常测试(code=0/200)：期望服务器成功处理请求
2. 必填参数测试：期望服务器严格校验，必填参数缺失/无效时返回业务错误(code≠0/200)
3. 可选参数测试：服务器可灵活处理，返回成功或错误都可接受
4. 安全攻击测试(SQL注入/XSS等)：
   - 拒绝恶意输入(code≠0/200) → PASS
   - 使用默认参数处理返回(code=0/200) → PASS（防御策略：识别攻击后转为默认值）
   - 直接接受恶意输入 → FAIL（安全漏洞）
5. 边界值测试：拒绝、使用默认值、或接受都可能合理，需结合业务逻辑判断
6. 最终判断：结合code语义、message含义、是否使用默认值、test_scenario和tolerance_level综合判断"""

    def _is_using_default_value(self, request_params: Dict, http_result: Dict) -> tuple:
        """检测服务器是否使用了默认参数值处理请求

        Args:
            request_params: 请求参数
            http_result: HTTP响应结果

        Returns:
            (is_using_default, default_info) - 是否使用了默认值，默认值信息
        """
        response = http_result.get('response', {})
        if isinstance(response, str):
            try:
                response = json.loads(response)
            except:
                return False, ""

        data = response.get('data', {})
        if not isinstance(data, dict):
            return False, ""

        # 常见默认值检测
        defaults_info = []

        # pageNum 检测
        req_page_num = request_params.get('pageNum')
        resp_page_num = data.get('pageNum')
        if req_page_num == 0 and resp_page_num == 1:
            defaults_info.append(f"pageNum: 输入0 → 返回1(默认页码)")

        # pageSize 检测
        req_page_size = request_params.get('pageSize')
        resp_page_size = data.get('pageSize')
        if req_page_size == 0 and resp_page_size and resp_page_size > 0:
            defaults_info.append(f"pageSize: 输入0 → 返回{resp_page_size}(默认每页数量)")

        return len(defaults_info) > 0, "; ".join(defaults_info)

    def _simple_assertion(
        self,
        http_result: Dict[str, Any],
        request_params: Dict = None,
        is_boundary: bool = False,
        is_abnormal: bool = False,
        is_required: bool = None
    ) -> Dict[str, Any]:
        """简单断言（LLM失败时的回退）- 以业务码为准，HTTP码为辅

        判断规则：
        - 以业务响应码(code)为主要判断依据
        - HTTP状态码仅作为辅助参考
        - 边界值/异常测试：业务码≠0/200 → PASS（服务器正确拒绝）
        - 边界值/异常测试：业务码=0/200但使用默认参数处理 → PASS（服务器正确使用默认值）
        - 正常测试：业务码=0/200 → PASS
        - 正常测试：业务码≠0/200 → FAIL（服务器拒绝有效输入）
        """
        success = http_result.get('success', False)
        error = http_result.get('error', '')
        response = http_result.get('response', {})
        status_code = http_result.get('status_code')

        # 解析业务响应码和数据
        business_code = None
        business_message = None
        business_data = None
        if isinstance(response, dict):
            business_code = response.get('code')
            business_message = response.get('message', '')
            business_data = response.get('data')
        elif isinstance(response, str):
            try:
                parsed = json.loads(response)
                if isinstance(parsed, dict):
                    business_code = parsed.get('code')
                    business_message = parsed.get('message', '')
                    business_data = parsed.get('data')
            except:
                pass

        # 构建实际结果描述
        actual_result = f"业务码={business_code}, message={business_message[:50] if business_message else 'N/A'}"
        if status_code:
            actual_result += f", HTTP状态码={status_code}"

        # HTTP请求失败
        if not success:
            return {
                'passed': False,
                'reason': f"HTTP请求失败: {error or '未知错误'}",
                'actual_result': actual_result
            }

        # 业务成功判断
        is_business_success = business_code in [0, 200]

        # 边界值测试：期望服务器拒绝无效值或使用默认值处理
        if is_boundary:
            if not is_business_success:
                return {
                    'passed': True,
                    'reason': f'边界值测试通过：服务器拒绝无效值(业务码={business_code})',
                    'actual_result': actual_result
                }
            else:
                # 检查是否使用了默认值处理
                if request_params:
                    is_default, default_info = self._is_using_default_value(request_params, http_result)
                    if is_default:
                        return {
                            'passed': True,
                            'reason': f'边界值测试通过：服务器使用默认值处理({default_info})',
                            'actual_result': actual_result
                        }
                return {
                    'passed': False,
                    'reason': f'边界值测试失败：服务器接受了无效输入(业务码={business_code})',
                    'actual_result': actual_result
                }

        # 异常测试：期望服务器拒绝恶意输入或使用默认值处理
        # 用户需求：攻击测试处理策略是转为默认值，如果返回的是默认结果也判pass
        # 默认结果定义：code=200 + 返回空列表（暗示攻击输入被忽略/使用默认值）
        if is_abnormal:
            if not is_business_success:
                return {
                    'passed': True,
                    'reason': f'安全测试通过：服务器拒绝恶意输入(业务码={business_code})',
                    'actual_result': actual_result
                }
            else:
                # 优先检查是否使用了默认值处理（pageSize/pageNum变化）
                if request_params:
                    is_default, default_info = self._is_using_default_value(request_params, http_result)
                    if is_default:
                        return {
                            'passed': True,
                            'reason': f'安全测试通过：服务器识别攻击并使用默认值处理({default_info})',
                            'actual_result': actual_result
                        }

                # 检查是否返回默认结果（空列表，暗示攻击被忽略/使用默认值）
                # 这种情况说明服务器虽然返回code=200，但攻击输入被安全处理（返回空数据）
                if isinstance(business_data, dict):
                    data_list = business_data.get('list', [])
                    data_total = business_data.get('total', 0)
                    # 如果返回空列表，视为攻击被正确处理（忽略恶意输入）
                    if (isinstance(data_list, list) and len(data_list) == 0) or data_total == 0:
                        return {
                            'passed': True,
                            'reason': f'安全测试通过：服务器返回默认结果(空列表)，攻击输入被安全处理',
                            'actual_result': actual_result
                        }

                return {
                    'passed': False,
                    'reason': f'安全警告：服务器接受了恶意输入，可能存在安全漏洞(业务码={business_code})',
                    'actual_result': actual_result
                }

        # 必填参数测试：期望服务器严格校验
        if is_required is True:
            if not is_business_success:
                return {
                    'passed': True,
                    'reason': f'必填参数校验通过：服务器拒绝无效值(业务码={business_code})',
                    'actual_result': actual_result
                }
            else:
                return {
                    'passed': False,
                    'reason': f'必填参数校验失败：服务器接受了无效的必填参数(业务码={business_code})',
                    'actual_result': actual_result
                }

        # 普通测试：期望业务成功
        if is_business_success:
            return {
                'passed': True,
                'reason': f'业务成功(业务码={business_code})',
                'actual_result': actual_result
            }
        else:
            return {
                'passed': False,
                'reason': f'业务失败：期望成功但服务器返回业务码={business_code}',
                'actual_result': actual_result
            }

    def _build_result(
        self,
        test_case: Dict[str, Any],
        http_result: Dict[str, Any],
        assertion: Dict[str, Any],
        entry: Dict[str, Any]
    ) -> Dict[str, Any]:
        """构建测试结果"""
        # 优先使用修复后的request（包含正确的URL）
        request = http_result.get('request') if http_result.get('request') else test_case.get('request', {})
        return {
            'case_id': test_case.get('case_id', entry.get('case_id', '')),
            'title': test_case.get('title', entry.get('title', '')),
            'category': test_case.get('category', ''),
            'description': entry.get('description', ''),
            'request': request,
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
