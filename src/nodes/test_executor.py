"""
测试执行器模块

并行执行测试用例，汇总测试结果并生成报告。
支持数据库事务回滚，确保测试数据隔离。
"""

import json
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

from src.nodes.data_preparer import DataPreparer, DynamicValueResolver
from src.nodes.db_manager import DBManager
from src.nodes.db_validator import DBValidator
from src.nodes.http_executor import HTTPExecutor
from src.nodes.response_analyzer import ResponseAnalyzer

logger = logging.getLogger(__name__)


class TestExecutor:
    """测试执行器

    负责读取测试用例、并行执行测试、调用 LLM 分析结果并生成测试报告。
    支持数据库事务回滚，确保测试数据隔离。

    Attributes:
        config: 配置字典
        llm_client: LLM 客户端实例
        http_executor: HTTP 请求执行器
        response_analyzer: LLM 响应分析器
        db_manager: 数据库事务管理器
        data_preparer: 测试数据准备器
        results_dir: 结果输出目录
        timestamp: 时间戳
    """

    def __init__(self, config: Dict[str, Any], llm_client: Any) -> None:
        """初始化测试执行器

        Args:
            config: 配置字典
            llm_client: LLM 客户端实例
        """
        self.config = config
        self.llm_client = llm_client
        self.timeout = config.get('test', {}).get('http_timeout', 30)
        self.http_executor = HTTPExecutor(config)
        self.response_analyzer = ResponseAnalyzer(config, llm_client)
        self.results_dir = Path("test_results")
        self.timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")

        # 初始化数据库管理器（事务回滚功能）
        db_config = config.get('database', {})
        self.db_manager = None
        self.data_preparer = None
        self.db_validator = None
        if db_config.get('enabled', False):
            self.db_manager = DBManager(db_config)
            if self.db_manager.connect():
                self.data_preparer = DataPreparer(self.db_manager)
                # DBValidator 期望的配置格式是 {'database': {...}}
                self.db_validator = DBValidator({'database': db_config})
                if self.db_validator.connect():
                    # 启用变更追踪器
                    self.db_validator.enable_tracker(self.db_manager)
                    print("[DB] 数据库连接成功，事务回滚和数据库验证功能已启用（含变更追踪器）")
                else:
                    print("[DB] 数据库连接成功，但数据库验证功能不可用")
            else:
                print("[DB] 数据库连接失败，事务回滚和数据库验证功能不可用")

    def run(self, combined_data: Dict[str, Any], test_source_file: str = '', test_result_files: List[str] = None) -> Dict[str, Any]:
        """执行测试用例

        Args:
            combined_data: 合并后的测试用例数据（支持 list 或 dict 格式）
            test_source_file: 测试用例源文件路径
            test_result_files: 用例文件列表（用于生成对应的结果文件）

        Returns:
            测试结果，包含 results 和 summary
        """
        print("开始测试执行...")

        # 确保结果目录存在
        self.results_dir.mkdir(parents=True, exist_ok=True)

        # 获取测试用例（支持 list 或 dict 格式）
        if isinstance(combined_data, list):
            test_cases = combined_data
        else:
            test_cases = combined_data.get('test_cases', [])

        if not test_cases:
            print("警告: 测试用例为空")
            return self._empty_result()

        print(f"测试用例总数: {len(test_cases)}")

        # 如果有多个用例文件，为每个文件生成对应的结果文件
        if test_result_files and len(test_result_files) > 1:
            print(f"检测到 {len(test_result_files)} 个用例文件，逐一执行...")
            all_results = []
            for result_file in test_result_files:
                print(f"  执行用例文件: {result_file}")
                # 从文件名获取对应的用例
                file_cases = self._load_cases_from_file(result_file)
                if file_cases:
                    file_results = self._execute_parallel(file_cases)
                    all_results.extend(file_results)
                    # 为每个文件生成对应的结果文件
                    self._save_individual_result(result_file, file_results)
            # 生成总体摘要
            summary = self._generate_summary(all_results, len(all_results))
            output_data = {
                'results': all_results,
                'summary': summary,
                'generated_at': datetime.utcnow().isoformat(),
                'test_cases_files': test_result_files,
                'timestamp': self.timestamp,
            }
            self._print_summary(summary)
            return output_data

        # 原有逻辑：单个文件或合并的用例
        # 确定源文件名
        if test_source_file:
            source_file = test_source_file
        elif test_result_files and len(test_result_files) == 1:
            # 只有一个用例文件时，使用该文件名
            source_file = test_result_files[0]
        else:
            source_file = combined_data.get('test_cases_file', '') if isinstance(combined_data, dict) else ''

        # 并行执行测试
        results = self._execute_parallel(test_cases)

        # 生成摘要
        summary = self._generate_summary(results, len(test_cases))

        # 组装结果
        output_data = {
            'results': results,
            'summary': summary,
            'generated_at': datetime.utcnow().isoformat(),
            'test_cases_file': source_file,
            'timestamp': self.timestamp,
        }

        # 保存结果
        self._save_results(output_data)

        # 打印摘要
        self._print_summary(summary)

        return output_data

    def _load_cases_from_file(self, file_path: str) -> List[Dict[str, Any]]:
        """从文件加载测试用例

        Args:
            file_path: 用例文件路径（支持相对路径和绝对路径）

        Returns:
            测试用例列表
        """
        import json
        import os
        try:
            # 如果是相对路径，尝试添加 test_cases/ 目录前缀
            full_path = file_path
            if not os.path.isabs(file_path):
                # 先尝试直接读取
                if not os.path.exists(file_path):
                    # 尝试添加 test_cases/ 前缀
                    test_cases_dir = self.results_dir.parent / 'test_cases'
                    full_path = str(test_cases_dir / os.path.basename(file_path))
            else:
                full_path = file_path

            with open(full_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data.get('test_cases', [])
            return data if isinstance(data, list) else []
        except Exception as e:
            print(f"    加载用例文件失败: {e} (尝试路径: {full_path})")
            return []

    def _save_individual_result(self, test_file: str, results: List[Dict[str, Any]]) -> None:
        """保存单个用例文件对应的结果文件

        Args:
            test_file: 用例文件名
            results: 执行结果列表
        """
        import os
        import json

        # 从用例文件名生成结果文件名
        basename = os.path.basename(test_file)
        name = os.path.splitext(basename)[0]
        # cases_xxx -> results_xxx
        if name.startswith('cases_'):
            name = name[6:]
        output_filename = f"results_{name}.json"
        output_file = self.results_dir / output_filename

        # 生成摘要
        summary = self._generate_summary(results, len(results))

        output_data = {
            'results': results,
            'summary': summary,
            'generated_at': datetime.utcnow().isoformat(),
            'test_cases_file': test_file,
            'timestamp': self.timestamp,
        }

        with open(output_file, 'w', encoding='utf-8') as f:
            json.dump(output_data, f, ensure_ascii=False, indent=2)
        print(f"    -> 结果保存: {output_file}")

    def _execute_parallel(self, test_cases: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """并行执行测试用例

        Args:
            test_cases: 测试用例列表

        Returns:
            测试结果列表
        """
        max_workers = self.config.get('test', {}).get('max_workers', 5)

        results = []
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = {
                executor.submit(self._execute_case, case): case
                for case in test_cases
            }

            for future in as_completed(futures):
                case = futures[future]
                case_id = case.get('case_id', 'Unknown')

                try:
                    result = future.result()
                    results.append(result)
                    symbol = '[PASS]' if result['passed'] else '[FAIL]'
                    print(f"  {symbol} {case_id}")
                except Exception as e:
                    print(f"  [FAIL] {case_id} - 执行异常: {e}")
                    results.append({
                        'case_id': case_id,
                        'title': case.get('title', ''),
                        'passed': False,
                        'failure_reason': f"执行异常: {str(e)}",
                        'step_results': [],
                        'executed_at': datetime.utcnow().isoformat(),
                    })

        return results

    def _execute_case(self, test_case: Dict[str, Any]) -> Dict[str, Any]:
        """执行单个测试用例

        支持事务回滚和数据准备功能。

        Args:
            test_case: 测试用例（支持 test_steps 或 request 格式）

        Returns:
            用例执行结果
        """
        case_id = test_case.get('case_id', 'Unknown')
        # 设置当前用例ID，用于动态值解析生成唯一数据
        self._current_case_id = case_id

        use_transaction = test_case.get('transaction', False) and self.db_manager is not None

        # 数据准备结果
        setup_result = {}

        # ===== 1. 数据准备阶段 =====
        if test_case.get('setup') and self.data_preparer:
            try:
                setup_config = test_case['setup']
                logger.info(f"数据准备: {setup_config.get('table')} - {setup_config.get('action')}")
                setup_result = self.data_preparer.setup(setup_config)
                if setup_result:
                    print(f"  [SETUP] {case_id} - 数据准备成功")
            except Exception as e:
                print(f"  [SETUP] {case_id} - 数据准备失败: {e}")
                logger.error(f"数据准备失败: {e}")

        # ===== 2. 开启事务（如果启用） =====
        transaction_started = False
        if use_transaction:
            transaction_started = self.db_manager.begin_transaction()
            if transaction_started:
                print(f"  [TX] {case_id} - 事务已开启")

        # ===== 2.5 数据库验证：执行前查询/快照 =====
        database_change = None
        before_state = None
        db_check = test_case.get('database_check', {})
        use_tracker = db_check.get('use_tracker', False)  # 是否使用追踪器

        if self.db_validator and db_check.get('enabled'):
            # 合并 setup_result 到 test_case 中供动态值解析使用
            test_case_with_setup = dict(test_case)
            if setup_result:
                test_case_with_setup.setdefault('setup', {})['result'] = setup_result

            if use_tracker and self.db_validator.tracker:
                # 使用追踪器方案：创建快照
                url = request.get('url', '') if request else ''
                self.db_validator.snapshot_for_tracker(url)
                print(f"  [DB] {case_id} - 追踪器快照已创建")
            else:
                # 原有方案：执行前查询
                before_state = self.db_validator.before_request(test_case_with_setup)
                if before_state is not None:
                    print(f"  [DB] {case_id} - 执行前查询成功")
                else:
                    print(f"  [DB] {case_id} - 执行前查询无数据（可能是 INSERT 操作）")

        # ===== 3. 执行测试 =====
        step_results = []
        all_passed = True
        first_failure_reason = None

        try:
            # 支持两种格式：test_steps 或 request+expected
            test_steps = test_case.get('test_steps', [])
            request = test_case.get('request', {})
            expected = test_case.get('expected', {})

            # 解析请求中的动态值
            if request:
                request = self._resolve_request_values(request, setup_result)

            # 如果有 test_steps，使用旧格式
            if test_steps:
                for step in test_steps:
                    execution_result = self._execute_step_with_setup(step, setup_result)

                    if execution_result.get('success', False):
                        api_info = test_case.get('api_info', {})
                        expected = step.get('expected', {})
                        case_info = {
                            'case_id': test_case.get('case_id', step.get('step', 'Unknown')),
                            'expected_result': expected.get('response', {}),
                            'expected_status_code': str(expected.get('status_code', 200))
                        }
                        analysis = self.response_analyzer.analyze(case_info, execution_result, api_info)
                    else:
                        analysis = {
                            'passed': False,
                            'reason': execution_result.get('error', 'Unknown error'),
                            'actual_result': '',
                        }

                    step_result = {
                        'step': step.get('step', ''),
                        'execution': execution_result,
                        'analysis': analysis,
                    }
                    step_results.append(step_result)

                    if not analysis.get('passed', False):
                        all_passed = False
                        if first_failure_reason is None:
                            first_failure_reason = analysis.get('reason', '')

            # 使用 request + expected 新格式
            elif request:
                execution_result = self._execute_request(request)

                # ===== 3.5 数据库验证：执行后查询/变更检测 =====
                after_state = None
                if self.db_validator and test_case.get('database_check', {}).get('enabled'):
                    test_case_with_setup = dict(test_case)
                    if setup_result:
                        test_case_with_setup.setdefault('setup', {})['result'] = setup_result

                    if use_tracker and self.db_validator.tracker:
                        # 使用追踪器方案：检测变更
                        url = request.get('url', '') if request else ''
                        database_change = self.db_validator.detect_changes_with_tracker(url)
                        print(f"  [DB] {case_id} - 追踪器检测完成: {database_change.get('change_type', 'unknown')}")
                    else:
                        # 原有方案：执行后查询并对比
                        after_state = self.db_validator.after_request(test_case_with_setup)
                        # 获取数据库变化对比
                        database_change = self.db_validator.compare(before_state, after_state, test_case_with_setup)

                # 分析响应
                if execution_result.get('success', False):
                    # 构建 case_info 用于 LLM 分析
                    expected = test_case.get('expected', {})
                    case_info = {
                        'case_id': case_id,
                        'expected_result': expected.get('response', {}),
                        'expected_status_code': str(expected.get('status_code', 200))
                    }
                    # 使用 LLM 进行响应分析（包含数据库变化信息）
                    api_data = test_case.get('api_info', {})
                    analysis = self.response_analyzer.analyze(
                        case_info, execution_result, api_data, database_change
                    )
                else:
                    analysis = {
                        'passed': False,
                        'reason': execution_result.get('error', 'Unknown error'),
                        'actual_result': '',
                    }

                step_result = {
                    'step': 'request',
                    'execution': execution_result,
                    'analysis': analysis,
                }
                step_results.append(step_result)
                all_passed = analysis.get('passed', False)
                first_failure_reason = analysis.get('reason', '')

        except Exception as e:
            all_passed = False
            first_failure_reason = f"执行异常: {str(e)}"
            logger.error(f"用例执行异常: {case_id} - {e}")

        # ===== 4. 提交或回滚 =====
        if transaction_started:
            # 判断是否对数据库产生了修改
            # GET 请求通常不修改数据，不需要回滚
            # POST/PUT/PATCH/DELETE 会修改数据，默认提交（不回滚）
            # 用户可以在用例中设置 transaction=false 来禁用事务
            should_rollback = self._should_rollback(request, test_steps)
            if should_rollback:
                # 回滚事务（如果明确需要回滚）
                self.db_manager.rollback()
                print(f"  [TX] {case_id} - 数据已回滚")
            else:
                # 提交事务（默认行为：实际写入数据）
                self.db_manager.commit() if self.db_manager.in_transaction else None
                print(f"  [TX] {case_id} - 数据已提交（实际写入）")

        # 返回测试结果
        result = {
            'case_id': case_id,
            'title': test_case.get('title', ''),
            'passed': all_passed,
            'failure_reason': first_failure_reason,
            'step_results': step_results,
            'executed_at': datetime.utcnow().isoformat(),
        }

        # 如果有数据库验证结果，也添加到返回中
        if database_change:
            result['database_change'] = database_change

        return result

    def _should_rollback(self, request: Dict[str, Any], test_steps: List[Dict]) -> bool:
        """判断是否应该回滚事务

        只有对数据产生修改的操作才需要回滚：
        - POST/PUT/PATCH/DELETE -> 需要回滚
        - GET/HEAD/OPTIONS -> 不需要回滚

        Args:
            request: 请求配置
            test_steps: 测试步骤列表

        Returns:
            是否应该回滚
        """
        # 检查主请求
        if request:
            method = request.get('method', 'GET').upper()
            if method in ('GET', 'HEAD', 'OPTIONS'):
                return False  # 查询操作，不回滚
            return True  # 修改操作，回滚

        # 检查 test_steps
        if test_steps:
            for step in test_steps:
                method = step.get('method', 'GET').upper()
                if method in ('GET', 'HEAD', 'OPTIONS'):
                    continue  # 查询操作
                return True  # 发现修改操作，需要回滚

        return False  # 默认为不回滚

    def _resolve_request_values(self, request: Dict[str, Any], setup_result: Dict[str, Any]) -> Dict[str, Any]:
        """解析请求中的动态值

        Args:
            request: 原始请求
            setup_result: 数据准备结果

        Returns:
            解析后的请求
        """
        # 派生 resolver 时传入 case_id
        case_id = self._current_case_id if hasattr(self, '_current_case_id') else ''
        resolver = DynamicValueResolver(setup_result or {}, case_id)
        return resolver.resolve(request)

    def _execute_step_with_setup(self, step: Dict[str, Any], setup_result: Dict[str, Any]) -> Dict[str, Any]:
        # 解析请求中的动态值
        resolved_request = self._resolve_request_values(step, setup_result)
        return self.http_executor.execute_request(resolved_request)

    def _execute_request(self, request: Dict[str, Any]) -> Dict[str, Any]:
        """执行 request 格式的 HTTP 请求

        Args:
            request: 请求对象，包含 method, url, headers, params, body

        Returns:
            执行结果字典
        """
        import requests
        import time

        # 解析请求中的动态值（如 ${random_int:...}）
        request = self._resolve_request_values(request, {})

        method = request.get('method', 'GET')
        url = request.get('url', '')
        headers = request.get('headers', {})
        params = request.get('params', {})
        body = request.get('body')

        # 兼容处理：LLM 有时会错误地将 params 嵌套在 'request' 键下
        if isinstance(params, dict) and 'request' in params:
            params = params['request']

        # 替换 ${TOKEN} 占位符或自动添加认证令牌
        auth_config = self.config.get('auth', {})
        test_server = self.config.get('test_server', {})
        services = test_server.get('services', {})

        # 尝试从 URL 匹配服务获取 token
        token = ''
        for service_name, service_config in services.items():
            service_url = service_config.get('url', '')
            if service_url and url.startswith(service_url):
                service_token = service_config.get('token', '')
                if service_token and service_token != '${MAIBAN_AUTH_TOKEN}':
                    token = service_token
                    break

        # 如果没有匹配到服务，使用默认 token
        if not token:
            token = auth_config.get('default_token', '')

        if token:
            headers = dict(headers)
            # 如果没有 Authorization header，自动添加
            if 'Authorization' not in headers:
                headers['Authorization'] = f"Bearer {token}"
            # 替换 ${TOKEN} 占位符
            elif headers.get('Authorization') == 'Bearer ${TOKEN}':
                headers['Authorization'] = f"Bearer {token}"

        # 构建请求头
        request_headers = {
            'Content-Type': 'application/json',
            'Accept': 'application/json',
        }
        request_headers.update(headers)

        start_time = time.time()

        try:
            if method == 'GET':
                response = requests.get(url, headers=request_headers, params=params, timeout=self.timeout)
            elif method == 'POST':
                response = requests.post(url, headers=request_headers, json=body, params=params, timeout=self.timeout)
            elif method == 'PUT':
                response = requests.put(url, headers=request_headers, json=body, params=params, timeout=self.timeout)
            elif method == 'DELETE':
                response = requests.delete(url, headers=request_headers, params=params, timeout=self.timeout)
            elif method == 'PATCH':
                response = requests.patch(url, headers=request_headers, json=body, params=params, timeout=self.timeout)
            else:
                return {
                    'success': False,
                    'url': url,
                    'method': method,
                    'headers': request_headers,
                    'params': params,
                    'body': body,
                    'status_code': None,
                    'response_body': None,
                    'error': f"不支持的 HTTP 方法: {method}",
                    'duration_ms': 0,
                }

            duration_ms = int((time.time() - start_time) * 1000)

            return {
                'success': True,
                'url': url,
                'method': method,
                'headers': request_headers,
                'params': params,
                'body': body,
                'status_code': response.status_code,
                'response_headers': dict(response.headers),
                'response_body': response.text,
                'error': None,
                'duration_ms': duration_ms,
            }

        except requests.exceptions.Timeout:
            return {
                'success': False,
                'url': url,
                'method': method,
                'headers': request_headers,
                'params': params,
                'body': body,
                'status_code': None,
                'response_body': None,
                'error': '请求超时',
                'duration_ms': 0,
            }
        except requests.exceptions.ConnectionError as e:
            return {
                'success': False,
                'url': url,
                'method': method,
                'headers': request_headers,
                'params': params,
                'body': body,
                'status_code': None,
                'response_body': None,
                'error': f"连接错误: {str(e)}",
                'duration_ms': 0,
            }
        except Exception as e:
            return {
                'success': False,
                'url': url,
                'method': method,
                'headers': request_headers,
                'params': params,
                'body': body,
                'status_code': None,
                'response_body': None,
                'error': f"未知错误: {str(e)}",
                'duration_ms': 0,
            }

    def _analyze_response(
        self, test_case: Dict[str, Any], expected: Dict[str, Any], execution_result: Dict[str, Any]
    ) -> Dict[str, Any]:
        """分析 response 是否符合预期

        Args:
            test_case: 测试用例
            expected: 预期结果
            execution_result: 执行结果

        Returns:
            分析结果
        """
        expected_status = expected.get('status_code', 200)
        expected_response = expected.get('response', {})
        actual_status = execution_result.get('status_code')
        actual_body = execution_result.get('response_body', '')

        # 解析响应体
        try:
            actual_response = json.loads(actual_body)
        except (json.JSONDecodeError, TypeError):
            actual_response = actual_body

        # 提取响应码
        actual_code = None
        if isinstance(actual_response, dict):
            actual_code = actual_response.get('code')

        # 步骤1：检查状态码
        if actual_status != expected_status:
            return {
                'passed': False,
                'reason': f"状态码不匹配: 预期 {expected_status}, 实际 {actual_status}",
                'actual_result': f"status={actual_status}",
            }

        # 步骤2：对于预期 200，不检查具体的 response.code（让API自己定义成功码）
        # 如果有具体的断言规则，预期中会包含

        # 步骤2：验证响应数据规则（如果 expected 包含响应验证规则）
        if expected_response:
            # 解析 data 部分（兼容多种响应格式）
            data = actual_response
            if isinstance(actual_response, dict):
                data = actual_response.get('data', actual_response)

            # 验证 data 字段的结构和内容
            if 'data' in expected_response and expected_response['data']:
                data_rules = expected_response['data']

                # 兼容通用格式：data 是字符串（如 "exists", "array_length>=1"）
                if isinstance(data_rules, str):
                    rule = data_rules
                    # 根据 data 的实际类型应用通用规则
                    if data is None:
                        # data 为 null，检查规则是否是 "exists"（应该失败）
                        if rule == 'exists':
                            return {
                                'passed': False,
                                'reason': f"字段 data 不存在或为 null",
                                'actual_result': f"data=null",
                            }
                    elif isinstance(data, dict):
                        # data 是对象
                        if rule == 'exists':
                            # 验证 data 对象存在且非空
                            if len(data) == 0:
                                return {
                                    'passed': False,
                                    'reason': f"字段 data 为空对象",
                                    'actual_result': f"data={{}}",
                                }
                            # data 存在且有内容，验证通过
                            return {
                                'passed': True,
                                'reason': f"验证通过",
                                'actual_result': f"data_type=object",
                            }
                        elif rule.startswith('array_length'):
                            # 对象不能验证 array_length
                            return {
                                'passed': False,
                                'reason': f"data 是对象，不能使用 array_length 规则",
                                'actual_result': f"data_type=object",
                            }
                        else:
                            # 其他规则（如 ">0"）应用于 data 本身
                            rule_result = self._validate_field_value('data', data, rule, {'data': data})
                            if rule_result:
                                return rule_result
                    elif isinstance(data, list):
                        # data 是数组
                        if rule == 'exists':
                            # 验证数组存在（空数组也算存在）
                            return {
                                'passed': True,
                                'reason': f"验证通过",
                                'actual_result': f"data_type=array",
                            }
                        elif rule.startswith('array_length'):
                            # 解析 array_length 规则
                            import re
                            match = re.match(r'array_length(>=|<=|>|<)?(\d+)', rule)
                            if match:
                                op = match.group(1) or '=='
                                threshold = int(match.group(2))
                                actual_len = len(data)
                                if op == '>=':
                                    if actual_len < threshold:
                                        return {
                                            'passed': False,
                                            'reason': f"数组长度不满足 >= {threshold}: 实际 {actual_len}",
                                            'actual_result': f"array_length={actual_len}",
                                        }
                                elif op == '<=':
                                    if actual_len > threshold:
                                        return {
                                            'passed': False,
                                            'reason': f"数组长度不满足 <= {threshold}: 实际 {actual_len}",
                                            'actual_result': f"array_length={actual_len}",
                                        }
                                elif op == '>':
                                    if actual_len <= threshold:
                                        return {
                                            'passed': False,
                                            'reason': f"数组长度不满足 > {threshold}: 实际 {actual_len}",
                                            'actual_result': f"array_length={actual_len}",
                                        }
                                elif op == '<':
                                    if actual_len >= threshold:
                                        return {
                                            'passed': False,
                                            'reason': f"数组长度不满足 < {threshold}: 实际 {actual_len}",
                                            'actual_result': f"array_length={actual_len}",
                                        }
                                elif op == '==':
                                    if actual_len != threshold:
                                        return {
                                            'passed': False,
                                            'reason': f"数组长度不满足 == {threshold}: 实际 {actual_len}",
                                            'actual_result': f"array_length={actual_len}",
                                        }
                                # 所有 array_length 条件满足，验证通过
                                return {
                                    'passed': True,
                                    'reason': f"验证通过",
                                    'actual_result': f"array_length={actual_len}",
                                }
                            else:
                                return {
                                    'passed': False,
                                    'reason': f"无效的 array_length 规则: {rule}",
                                    'actual_result': f"invalid_rule={rule}",
                                }
                        else:
                            # 其他规则应用于数组长度
                            try:
                                rule_result = self._validate_field_value('data', len(data), rule, {'data': len(data)})
                                if rule_result:
                                    return rule_result
                                # 规则验证通过
                                return {
                                    'passed': True,
                                    'reason': f"验证通过",
                                    'actual_result': f"array_length={len(data)}",
                                }
                            except (ValueError, TypeError):
                                return {
                                    'passed': False,
                                    'reason': f"无法将规则 '{rule}' 应用于数组",
                                    'actual_result': f"rule_error",
                                }
                elif isinstance(data_rules, dict):
                    # 原有逻辑：data 是字典，包含具体字段验证规则
                    if isinstance(data, dict):
                        for field, rule in data_rules.items():
                            field_value = data.get(field)
                            rule_result = self._validate_field_value(field, field_value, rule, data)
                            if rule_result:
                                return rule_result
                        # 所有字段验证通过
                        return {
                            'passed': True,
                            'reason': f"验证通过",
                            'actual_result': f"data_type=object",
                        }
                    elif isinstance(data, list):
                        # data 是数组的情况
                        for field, rule in data_rules.items():
                            if field == 'total':
                                rule_result = self._validate_field_value(field, len(data), rule, {'total': len(data)})
                                if rule_result:
                                    return rule_result
                            elif field == 'items' or field == 'nurses' or field == 'list':
                                rule_result = self._validate_field_value(field, data, rule, {field: data})
                                if rule_result:
                                    return rule_result
                        # 所有字段验证通过
                        return {
                            'passed': True,
                            'reason': f"验证通过",
                            'actual_result': f"data_type=array",
                        }

            # 验证 contains（必须包含某些字段）- 兼容旧格式
            if 'contains' in expected_response and expected_response['contains']:
                if isinstance(data, list) and len(data) == 0:
                    return {
                        'passed': False,
                        'reason': "预期返回非空数据列表，但实际返回空列表",
                        'actual_result': f"data=[]",
                    }

            # 验证 min_items（最少数据条数）- 兼容旧格式
            min_items = expected_response.get('min_items', 0)
            if isinstance(data, list) and len(data) < min_items:
                return {
                    'passed': False,
                    'reason': f"返回数据不足: 预期>= {min_items} 条，实际 {len(data)} 条",
                    'actual_result': f"items={len(data)}",
                }

            # 验证 fields_required（必须包含的字段）- 兼容旧格式
            fields_required = expected_response.get('fields_required', [])
            if fields_required and isinstance(data, list) and len(data) > 0:
                first_item = data[0] if isinstance(data[0], dict) else {}
                missing_fields = [f for f in fields_required if f not in first_item]
                if missing_fields:
                    return {
                        'passed': False,
                        'reason': f"响应缺少必填字段: {missing_fields}",
                        'actual_result': f"keys={list(first_item.keys())}",
                    }

            # 验证 code 字段（兼容多种成功码约定）
            expected_code = expected_response.get('code')
            if expected_code is not None:
                actual_code = actual_response.get('code', actual_response.get('errno'))
                # 支持 "!=" 规则（用于验证异常响应）
                if isinstance(expected_code, str) and expected_code.startswith('!='):
                    threshold = expected_code[2:]
                    try:
                        threshold_num = float(threshold)
                        if actual_code == threshold_num:
                            return {
                                'passed': False,
                                'reason': f"响应 code 应 != {threshold_num}: 实际 {actual_code}",
                                'actual_result': f"code={actual_code}",
                            }
                    except (ValueError, TypeError):
                        if str(actual_code) == threshold:
                            return {
                                'passed': False,
                                'reason': f"响应 code 应 != {threshold}: 实际 {actual_code}",
                                'actual_result': f"code={actual_code}",
                            }
                    # 验证通过（actual_code != expected threshold）
                    return {
                        'passed': True,
                        'reason': f"验证通过: code={actual_code} != {threshold}",
                        'actual_result': f"code={actual_code}",
                    }

                # 兼容处理：成功时 code 可能是 0 或 200
                success_codes = [0, 200]
                # 如果期望的是成功（code >= 0），检查实际 code 是否在成功码列表中
                if isinstance(expected_code, (int, float)) and expected_code >= 0:
                    if actual_code not in success_codes:
                        return {
                            'passed': False,
                            'reason': f"响应 code 不在成功码范围内: 预期 {success_codes}, 实际 {actual_code}",
                            'actual_result': f"code={actual_code}",
                        }
                elif actual_code != expected_code:
                    return {
                        'passed': False,
                        'reason': f"响应 code 不匹配: 预期 {expected_code}, 实际 {actual_code}",
                        'actual_result': f"code={actual_code}",
                    }

            # 验证 message 字段（部分匹配）
            expected_message = expected_response.get('message', '')
            if expected_message:
                actual_message = actual_response.get('message', actual_response.get('msg', ''))
                if isinstance(actual_message, str) and expected_message not in actual_message:
                    return {
                        'passed': False,
                        'reason': f"响应 message 不匹配: 预期包含 '{expected_message}'",
                        'actual_result': f"message={actual_message}",
                    }

        # 所有验证通过
        return {
            'passed': True,
            'reason': f"验证通过",
            'actual_result': f"status={actual_status}, data_type={'list' if isinstance(data, list) else 'object'}",
        }

    def _validate_field_value(self, field: str, field_value: Any, rule: Any, context: Dict) -> Dict[str, Any]:
        """验证单个字段值是否符合规则

        Args:
            field: 字段名
            field_value: 字段实际值
            rule: 验证规则
            context: 上下文数据

        Returns:
            验证失败返回错误信息，成功返回 None
        """
        # 确保 rule 是字符串
        if not isinstance(rule, str):
            # 如果 rule 是布尔值或数字，转换为字符串处理
            rule = str(rule)

        # "!=" - 不等于比较（用于验证异常响应，如 code != 0）
        if rule.startswith('!='):
            threshold = rule[2:]
            # 尝试数值比较
            try:
                threshold_num = float(threshold)
                if field_value == threshold_num:
                    return {
                        'passed': False,
                        'reason': f"字段 {field} 值应 != {threshold_num}: 实际 {field_value}",
                        'actual_result': f"{field}={field_value}",
                    }
            except (ValueError, TypeError):
                # 字符串比较
                if str(field_value) == threshold:
                    return {
                        'passed': False,
                        'reason': f"字段 {field} 值应 != {threshold}: 实际 {field_value}",
                        'actual_result': f"{field}={field_value}",
                    }

        # ">0" / "<0" / ">=10" / "<=100" / ">=-5" / "<=1000" - 数值比较
        if rule.startswith('>='):
            threshold = float(rule[2:])
            if field_value is None or float(field_value) < threshold:
                return {
                    'passed': False,
                    'reason': f"字段 {field} 值不满足 >= {threshold}: 实际 {field_value}",
                    'actual_result': f"{field}={field_value}",
                }
        elif rule.startswith('<='):
            threshold = float(rule[2:])
            if field_value is None or float(field_value) > threshold:
                return {
                    'passed': False,
                    'reason': f"字段 {field} 值不满足 <= {threshold}: 实际 {field_value}",
                    'actual_result': f"{field}={field_value}",
                }
        elif rule.startswith('>'):
            threshold = float(rule[1:])
            if field_value is None or float(field_value) <= threshold:
                return {
                    'passed': False,
                    'reason': f"字段 {field} 值不满足 > {threshold}: 实际 {field_value}",
                    'actual_result': f"{field}={field_value}",
                }
        elif rule.startswith('<'):
            threshold = float(rule[1:])
            if field_value is None or float(field_value) >= threshold:
                return {
                    'passed': False,
                    'reason': f"字段 {field} 值不满足 < {threshold}: 实际 {field_value}",
                    'actual_result': f"{field}={field_value}",
                }

        # "exists" - 字段必须存在且非空
        elif rule == 'exists':
            if field_value is None:
                return {
                    'passed': False,
                    'reason': f"字段 {field} 不存在或为 null",
                    'actual_result': f"{field}=null",
                }

        # "not_empty" - 非空字符串/数组
        elif rule == 'not_empty':
            if field_value is None:
                return {
                    'passed': False,
                    'reason': f"字段 {field} 为空",
                    'actual_result': f"{field}=null",
                }
            if isinstance(field_value, str) and len(field_value.strip()) == 0:
                return {
                    'passed': False,
                    'reason': f"字段 {field} 为空字符串",
                    'actual_result': f"{field}=''",
                }
            if isinstance(field_value, (list, dict)) and len(field_value) == 0:
                return {
                    'passed': False,
                    'reason': f"字段 {field} 为空数组/对象",
                    'actual_result': f"{field}={field_value}",
                }

        # "len>=N" / "len<=N" - 长度比较
        elif rule.startswith('len>='):
            threshold = int(rule[5:])
            actual_len = len(field_value) if field_value is not None else 0
            if actual_len < threshold:
                return {
                    'passed': False,
                    'reason': f"字段 {field} 长度不满足 >= {threshold}: 实际 {actual_len}",
                    'actual_result': f"{field}.len={actual_len}",
                }
        elif rule.startswith('len<='):
            threshold = int(rule[5:])
            actual_len = len(field_value) if field_value is not None else 0
            if actual_len > threshold:
                return {
                    'passed': False,
                    'reason': f"字段 {field} 长度不满足 <= {threshold}: 实际 {actual_len}",
                    'actual_result': f"{field}.len={actual_len}",
                }

        # "array_length>=N" - 数组长度比较
        elif rule.startswith('array_length>='):
            threshold = int(rule[14:])
            if not isinstance(field_value, (list, tuple)):
                return {
                    'passed': False,
                    'reason': f"字段 {field} 不是数组类型",
                    'actual_result': f"{field} type={type(field_value).__name__}",
                }
            if len(field_value) < threshold:
                return {
                    'passed': False,
                    'reason': f"数组 {field} 长度不满足 >= {threshold}: 实际 {len(field_value)}",
                    'actual_result': f"{field}.len={len(field_value)}",
                }

        # "in:val1,val2,val3" - 值必须在枚举中
        elif rule.startswith('in:'):
            enum_values = rule[3:].split(',')
            if field_value not in enum_values:
                return {
                    'passed': False,
                    'reason': f"字段 {field} 值必须在 [{', '.join(enum_values)}] 中: 实际 {field_value}",
                    'actual_result': f"{field}={field_value}",
                }

        # "regex:PATTERN" - 正则匹配
        elif rule.startswith('regex:'):
            import re
            pattern = rule[6:]
            if not isinstance(field_value, str):
                return {
                    'passed': False,
                    'reason': f"字段 {field} 不是字符串类型，无法匹配正则",
                    'actual_result': f"{field} type={type(field_value).__name__}",
                }
            if not re.match(pattern, field_value):
                return {
                    'passed': False,
                    'reason': f"字段 {field} 不匹配正则 {pattern}",
                    'actual_result': f"{field}={field_value}",
                }

        return None  # 验证通过

    def _generate_summary(
        self, results: List[Dict[str, Any]], total: int
    ) -> Dict[str, Any]:
        """生成测试结果摘要

        Args:
            results: 测试结果列表
            total: 用例总数

        Returns:
            摘要字典
        """
        passed = sum(1 for r in results if r.get('passed', False))
        failed = total - passed

        return {
            'total': total,
            'passed': passed,
            'failed': failed,
            'pass_rate': round(passed / total * 100, 2) if total > 0 else 0,
        }

    def _save_results(self, output_data: Dict[str, Any]) -> None:
        """保存测试结果

        Args:
            output_data: 测试结果数据
        """
        import os

        # 提取源文件名用于命名
        source_file = output_data.get('test_cases_file', '')
        name = None

        if source_file:
            basename = os.path.basename(source_file)
            name = os.path.splitext(basename)[0]
            # 移除 cases_ 前缀以获取核心名称
            if name.startswith('cases_'):
                name = name[6:]
            # 移除 clean_ 或 cleaned_ 前缀
            if name.startswith('cleaned_'):
                name = name[8:]
            elif name.startswith('clean_'):
                name = name[6:]

        # 如果没有源文件名，尝试从 test_cases 数据中提取接口名称
        if not name:
            test_cases = output_data.get('results', [])
            if test_cases and len(test_cases) > 0:
                # 从第一个用例的URL中提取接口名称
                first_case = test_cases[0]
                url = first_case.get('step_results', [{}])[0].get('execution', {}).get('url', '')
                if url:
                    # 从 URL 路径提取接口名称
                    path = url.split('?')[0]  # 移除查询参数
                    # 获取路径最后一段作为基础
                    path_parts = path.rstrip('/').split('/')
                    if path_parts:
                        last_part = path_parts[-1]
                        name = last_part

        # 如果仍然没有名称，使用时间戳
        if not name:
            name = self.timestamp

        output_filename = f"results_{name}.json"
        output_file = self.results_dir / output_filename
        with open(output_file, 'w', encoding='utf-8') as f:
            json.dump(output_data, f, ensure_ascii=False, indent=2)
        print(f"测试结果已保存: {output_file}")

    def _print_summary(self, summary: Dict[str, Any]) -> None:
        """打印测试摘要

        Args:
            summary: 摘要字典
        """
        print(f"\n测试执行完成:")
        print(f"  总数: {summary['total']}")
        print(f"  通过: {summary['passed']}")
        print(f"  失败: {summary['failed']}")
        print(f"  通过率: {summary['pass_rate']}%")

    def _empty_result(self) -> Dict[str, Any]:
        """返回空结果

        Returns:
            空结果字典
        """
        return {
            'results': [],
            'summary': {
                'total': 0,
                'passed': 0,
                'failed': 0,
                'pass_rate': 0,
            },
            'generated_at': datetime.utcnow().isoformat(),
            'test_cases_file': 'combined.json',
            'timestamp': self.timestamp,
        }

    def close(self) -> None:
        """关闭数据库连接"""
        if self.db_manager:
            self.db_manager.close()
            print("[DB] 数据库连接已关闭")


# 删除本地的 ResponseAnalyzer 类，因为已经使用 src.nodes.response_analyzer.ResponseAnalyzer
# 原有的不完整定义导致导入被覆盖，引发 "'ResponseAnalyzer' object has no attribute 'analyze'" 错误
