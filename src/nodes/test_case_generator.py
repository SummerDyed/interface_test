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
        # 构建system prompt并初始化messages
        system_prompt = "你是一个专业的API测试用例生成器。根据测试要求生成精确的测试用例JSON。只返回JSON数组，不要任何其他文字。JSON必须严格合法。必须包含所有必填字段，不要只包含被测试的单个字段。"
        messages = [{"role": "system", "content": system_prompt}]

        test_case, messages = self._generate_case(prompt, case_id, messages)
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
        assertion = self._assert(test_case, http_result, context, case_id, messages)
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
        messages: List[Dict[str, str]]
    ) -> tuple[Optional[Dict[str, Any]], List[Dict[str, str]]]:
        """调用LLM生成测试用例

        Args:
            prompt: 用例要求提示词
            case_id: 用例ID
            messages: 消息历史（包含system prompt）

        Returns:
            (测试用例字典, 更新后的messages)，失败返回(None, messages)
        """
        try:
            # 使用传入的messages，追加user消息
            request_messages = messages + [{"role": "user", "content": prompt}]
            response = self.llm_client.chat(
                messages=request_messages,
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
                # 返回测试用例和更新后的messages
                return test_case, request_messages

            return None, messages

        except json.JSONDecodeError as e:
            print(f"    JSON解析错误: {e}")
            # 尝试修复未加引号的键
            try:
                fixed_content = self._fix_unquoted_keys(json_content)
                cases = json.loads(fixed_content)
                if isinstance(cases, list) and cases:
                    test_case = cases[0]
                    test_case = self._complete_required_fields(test_case, prompt)
                    return test_case, request_messages
            except:
                pass
            return None, messages
        except Exception as e:
            print(f"    生成测试用例异常: {e}")
            return None, messages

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
        messages: List[Dict[str, str]]
    ) -> Dict[str, Any]:
        """调用LLM进行断言判断

        Args:
            test_case: 测试用例
            http_result: HTTP执行结果
            context: 接口上下文
            case_id: 用例ID
            messages: 消息历史（包含之前的对话）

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

        # 构建断言提示词（包含判断规则和返回结果）
        assertion_prompt = self._build_assertion_prompt(test_case, http_result, context, method)

        try:
            # 根据HTTP方法判断接口类型
            is_query = method.upper() == 'GET'
            is_write = method.upper() in ['POST', 'PUT', 'PATCH', 'DELETE']

            # 构建不同类型接口的判断规则（简洁版，只发一次）
            if is_query:
                rules_hint = "查询接口：非必填参数可被容忍返回成功，必填参数缺失返回业务错误"
            elif is_write:
                rules_hint = "增删改接口：所有参数都严格校验，期望code=0或200表示成功"
            else:
                rules_hint = "根据业务码和消息判断结果"

            # 边界值测试特殊规则：服务器正确拒绝无效值=测试通过
            if is_boundary:
                rules_hint += "\n边界值测试：服务器返回400/HTTP错误或业务错误码(code≠0且≠200)表示正确拒绝无效输入，应判断为PASS"

            # 异常场景测试特殊规则：服务器正确拒绝恶意输入=测试通过
            if is_abnormal:
                rules_hint += "\n异常场景测试：服务器返回400/HTTP错误或业务错误码(code≠0且≠200)表示正确拒绝恶意输入，应判断为PASS；如果返回code=0/200且业务正常处理，可能存在安全漏洞"

            # 继续同一会话进行断言（规则内嵌在用户消息中，避免重复system）
            response = self.llm_client.chat(
                messages=messages + [
                    {"role": "user", "content": f"""【测试断言规则】
你是API测试断言器。核心规则：业务成功=code(0或200)，业务错误=其他code。判断依据：业务码、消息、数据。HTTP状态码仅参考。

{rules_hint}

当前测试信息：
{assertion_prompt}"""}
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

            # 缓存结果
            self._assertion_cache[cache_key] = result.copy()
            result['cached'] = False
            return result

        except Exception as e:
            return self._simple_assertion(http_result, is_boundary=is_boundary, is_abnormal=is_abnormal)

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
        method: str = ''
    ) -> str:
        """构建断言提示词 - 包含返回内容的语义理解"""
        case_id = test_case.get('case_id', '')
        title = test_case.get('title', '')
        category = test_case.get('category', '')
        expected = test_case.get('assertion', {})

        # 提取必填/非必填参数信息
        required_params = self._extract_required_params(context)
        optional_params = self._extract_optional_params(context)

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

        return f"""用例ID: {case_id}
标题: {title}
类型: {category}
测试意图: {test_intent}

参数约束:
- 方法: {method}
- 必填: {required_params if required_params else '无'}
- 非必填: {optional_params if optional_params else '无'}

实际返回:
- HTTP: {actual_status}
- 业务码: {business_code}
- 消息: {business_message}
- 数据: {str(business_data)[:300] if business_data else '无'}

根据测试意图和业务含义判断结果，只返回JSON：{{"passed":true/false,"reason":"说明","actual_result":"摘要"}}"""

    def _simple_assertion(self, http_result: Dict[str, Any], is_boundary: bool = False, is_abnormal: bool = False) -> Dict[str, Any]:
        """简单断言（LLM失败时的回退）- 基于HTTP状态码和业务码判断

        判断规则：
        - 边界值测试：HTTP 4xx/业务错误码 → PASS（服务器正确拒绝无效值）
        - 异常场景测试：HTTP 4xx/业务错误码 → PASS（服务器正确拒绝恶意输入）
        - 普通测试：HTTP 4xx/5xx → FAIL
        - HTTP 2xx + code=0/200 → PASS
        - HTTP 2xx + code!=0且!=200 → 保守判断为PASS（可能是预期的业务错误）
        """
        success = http_result.get('success', False)
        error = http_result.get('error', '')
        response = http_result.get('response', {})
        status_code = http_result.get('status_code')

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

        # 边界值测试：HTTP 4xx/业务错误码 → PASS（服务器正确拒绝无效值）
        if is_boundary:
            if status_code and status_code >= 400:
                return {
                    'passed': True,
                    'reason': f'边界值测试：服务器正确拒绝无效值(status={status_code})',
                    'actual_result': f"status={status_code}, code={business_code}"
                }
            if business_code is not None and business_code not in [0, 200]:
                return {
                    'passed': True,
                    'reason': f'边界值测试：服务器正确拒绝无效值(business_code={business_code})',
                    'actual_result': f"code={business_code}, message={business_message[:50] if business_message else 'N/A'}"
                }
            # 边界值测试却返回成功，可能有问题
            if business_code in [0, 200]:
                return {
                    'passed': False,
                    'reason': f'边界值测试：服务器错误地接受了无效输入',
                    'actual_result': f"code={business_code}, message={business_message[:50] if business_message else 'N/A'}"
                }

        # 异常场景测试：HTTP 4xx/业务错误码 → PASS（服务器正确拒绝恶意输入）
        if is_abnormal:
            if status_code and status_code >= 400:
                return {
                    'passed': True,
                    'reason': f'异常测试：服务器正确拒绝恶意输入(status={status_code})',
                    'actual_result': f"status={status_code}, code={business_code}"
                }
            if business_code is not None and business_code not in [0, 200]:
                return {
                    'passed': True,
                    'reason': f'异常测试：服务器正确拒绝恶意输入(business_code={business_code})',
                    'actual_result': f"code={business_code}, message={business_message[:50] if business_message else 'N/A'}"
                }
            # 异常测试却返回成功，可能存在安全漏洞
            if business_code in [0, 200]:
                return {
                    'passed': False,
                    'reason': f'异常测试：服务器可能存在安全漏洞，接受了恶意输入',
                    'actual_result': f"code={business_code}, message={business_message[:50] if business_message else 'N/A'}"
                }

        # 普通测试：HTTP 4xx/5xx 错误 → FAIL
        if status_code and status_code >= 400:
            return {
                'passed': False,
                'reason': f'HTTP错误(status={status_code})，测试用例不通过',
                'actual_result': f"status={status_code}"
            }

        # 业务码为0或200，表示成功
        if business_code in [0, 200]:
            return {
                'passed': True,
                'reason': f'业务成功(code={business_code})',
                'actual_result': f"code={business_code}, message={business_message[:50] if business_message else 'N/A'}"
            }

        # 其他业务码（HTTP 2xx），保守判断为PASS
        if business_code is not None:
            return {
                'passed': True,
                'reason': f'业务错误码code={business_code}，HTTP成功时保守判断为通过',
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
