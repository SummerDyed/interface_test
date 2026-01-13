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
import hashlib
import pickle
import random
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
import os

from src.llm_client import LLMClient
from src.nodes.http_executor import HTTPExecutor
from src.nodes.data_preparer import DynamicValueResolver
from src.nodes.db_validator import DBValidator
from src.nodes.db_manager import DBManager
from src.nodes.response_analyzer import ResponseAnalyzer

# 断言持久化缓存文件路径
ASSERTION_CACHE_FILE = Path("cache/assertion_cache.pkl")


def _load_assertion_cache() -> Dict[str, Dict[str, Any]]:
    """加载持久化断言缓存"""
    if ASSERTION_CACHE_FILE.exists():
        try:
            with open(ASSERTION_CACHE_FILE, 'rb') as f:
                return pickle.load(f)
        except Exception:
            pass
    return {}


def _save_assertion_cache(cache: Dict[str, Dict[str, Any]]) -> None:
    """保存断言缓存到文件"""
    cache_dir = ASSERTION_CACHE_FILE.parent
    cache_dir.mkdir(parents=True, exist_ok=True)
    with open(ASSERTION_CACHE_FILE, 'wb') as f:
        pickle.dump(cache, f)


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
        # 断言结果缓存 - 避免重复LLM调用（内存+持久化双层缓存）
        self._assertion_cache: Dict[str, Dict[str, Any]] = _load_assertion_cache()
        print(f"  加载断言缓存: {len(self._assertion_cache)} 条记录")

        # 初始化数据库验证器
        self.db_validator = None
        # 支持 ConfigLoader 对象和普通字典两种配置格式
        if hasattr(config, '_config') and isinstance(config._config, dict):
            db_config = config._config.get('database', {})
        elif isinstance(config, dict):
            db_config = config.get('database', {})
        else:
            db_config = config.get('database', {}) if hasattr(config, 'get') else {}

        if db_config and db_config.get('enabled'):
            # 初始化数据库管理器
            print(f"  [INIT] 数据库配置已启用: enabled={db_config.get('enabled')}")
            self.db_manager = DBManager(db_config)
            manager_connected = self.db_manager.connect()
            print(f"  [INIT] DBManager连接结果: {manager_connected}")
            if manager_connected:
                self.db_validator = DBValidator({'database': db_config})
                validator_connected = self.db_validator.connect()
                print(f"  [INIT] DBValidator连接结果: {validator_connected}")
                if validator_connected:
                    # 启用变更追踪器
                    tracker_enabled = self.db_validator.enable_tracker(self.db_manager)
                    print(f"  [INIT] 追踪器启用结果: {tracker_enabled}")
                    print(f"  [INIT] db_validator.tracker = {self.db_validator.tracker}")
                    print(f"  数据库验证已启用（含变更追踪器）")
                else:
                    print(f"  数据库验证连接失败")
            else:
                print(f"  数据库管理器连接失败")
        else:
            print(f"  [INIT] 数据库未启用或配置缺失: enabled={db_config.get('enabled') if db_config else 'No config'}")

        # 初始化响应分析器（用于结构验证）
        self.response_analyzer = ResponseAnalyzer(config, llm_client)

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
        # 从 interface_context 提取参数定义信息
        params_info = self._extract_params_info(interface_context)

        case_id = entry.get('case_id', 'UNKNOWN')
        title = entry.get('title', '')
        description = entry.get('description', '')
        prompt = entry.get('prompt', '')
        context = entry.get('context', {})

        print(f"  处理用例: {case_id} - {title}")
        print(f"    描述: {description}")

        # ===== 步骤1: LLM生成测试用例（开启会话）=====
        # 每个用例独立会话，生成和断言在同一会话中复用上下文
        system_prompt = """你是一个专业的API测试用例生成器。根据测试要求设计和业务场景设计完整的测试用例JSON。

【核心原则：使用API文档中的example值作为设计标准】
- 所有参数的示例值(example)是测试用例设计的参考标准
- 被测参数使用指定的测试值
- 其他参数必须使用API文档定义的example值补充完整
- 确保测试请求的完整性和业务合理性

【设计原则】
1. 根据API文档中的参数定义和约束条件设计有效等价类测试，覆盖正常业务场景
2. 根据参数类型、约束条件设计无效等价类测试：类型错误、空值、超长值、特殊字符、格式错误等
3. 根据参数类型设计边界值测试：使用【类型不一致】的值来测试服务器的类型校验
4. 设计安全测试：SQL注入、XSS攻击、命令注入等恶意输入

【边界值测试要求 - 核心原则：类型不一致】
边界值测试的目的是验证服务器对【类型错误】的校验能力，使用与参数声明类型不一致的值：

- integer类型参数：使用浮点数、字符串、超大/小数等非整数类型值测试服务器类型校验
- string类型参数：使用超出长度限制的值测试服务器长度校验
- number类型参数：使用非数值类型值测试服务器类型校验
- boolean类型参数：使用非布尔类型值测试服务器类型校验

【预期结果设计要求】
- 有效输入：期望code=0/200，且data中应包含符合业务逻辑的返回内容
- 无效输入：期望code≠0/200，且message应包含有意义的错误描述
- 边界值（类型不一致测试）：期望服务器拒绝（code≠0/200）或使用默认值处理
- 安全攻击：期望code≠0/200或返回安全的默认结果

【覆盖率要求】
- 有效等价类：至少覆盖正常业务场景
- 无效等价类：覆盖类型、空值、超长、特殊字符等异常
- 边界值：使用类型不一致的值测试服务器类型校验
- 安全测试：覆盖常见注入攻击

只返回JSON数组，不要任何其他文字。JSON必须严格合法。"""

        test_case = self._generate_case(prompt, case_id, system_prompt, params_info)
        if not test_case:
            print(f"    错误: 生成测试用例失败")
            return None

        # 验证生成的用例是否有有效的case_id，无效则跳过
        generated_case_id = test_case.get('case_id', '')
        if not generated_case_id or generated_case_id == 'N/A' or generated_case_id != case_id:
            print(f"    跳过: 用例ID无效或与预期不符 (预期:{case_id}, 实际:{generated_case_id})")
            return None

        print(f"    生成成功: {test_case.get('title', title)}")

        # 写入test_cases/
        self._save_test_case(test_case, interface_summary, case_id)

        # ===== 步骤2: 本地执行HTTP请求 =====
        # 如果启用了数据库验证，先执行 before_request
        db_validation = None
        if self.db_validator:
            before_state = self.db_validator.before_request(test_case, context)
            print(f"    数据库查询(前): {'找到记录' if before_state else '未找到记录'}")

        http_result = self._execute_request(test_case, file_path)
        print(f"    执行完成: status={http_result.get('status_code')}, elapsed={http_result.get('elapsed_ms')}ms")

        # 如果启用了数据库验证，执行 after_request 并对比
        if self.db_validator:
            after_state = self.db_validator.after_request(test_case, context)
            print(f"    数据库查询(后): {'找到记录' if after_state else '未找到记录'}")

            # 对比前后状态
            comparison = self.db_validator.compare(before_state, after_state, test_case)
            db_validation = {
                'operation': comparison.get('operation', 'unknown'),
                'change_type': comparison.get('change_type', 'unknown'),
                'before_state': comparison.get('before_state'),
                'after_state': comparison.get('after_state'),
                'success': comparison.get('change_type') != 'no_change'
            }
            print(f"    数据库验证: operation={db_validation.get('operation')}, change={db_validation.get('change_type')}")

        # ===== 步骤3: LLM断言（同一会话继续，只传递用例+执行结果）=====
        # 只传递测试用例摘要和HTTP响应，不传对话历史
        assertion = self._assert(test_case, http_result, context, case_id, system_prompt, db_validation)
        passed = assertion.get('passed', False)
        status = "PASS" if passed else "FAIL"
        print(f"    断言: {status} - {assertion.get('reason', '无')}")

        # ===== 步骤4: 构建结果并写入test_results/ =====
        # 使用修复后的request（包含正确的URL）
        result = self._build_result(test_case, http_result, assertion, entry, db_validation)
        self._save_result(result, interface_summary, case_id)

        return result

    def process_entries_parallel(
        self,
        entries: List[Dict[str, Any]],
        interface_summary: str,
        interface_context: Dict[str, Any],
        file_path: str = ''
    ) -> List[Optional[Dict[str, Any]]]:
        """三阶段异步并行处理多个用例要求

        执行流程（三阶段完全并行）：
        1. 阶段1（生成）：并发调用LLM生成所有测试用例
        2. 阶段2（执行）：并发执行所有HTTP请求
        3. 阶段3（断言）：并发调用LLM进行断言

        Args:
            entries: 用例要求条目列表
            interface_summary: 接口概要名称（用于文件名）
            interface_context: 接口上下文
            file_path: API文档路径（用于获取对应服务的token）

        Returns:
            测试结果列表（按输入顺序）
        """
        from concurrent.futures import ThreadPoolExecutor, as_completed

        # 从 interface_context 提取参数定义信息
        params_info = self._extract_params_info(interface_context)

        n = len(entries)
        print(f"\n三阶段异步并行执行 {n} 个用例...")

        # 预定义system_prompt（所有用例复用同一个）
        system_prompt = """你是一个专业的API测试用例生成器。根据测试要求设计和业务场景设计完整的测试用例JSON。

【核心原则：使用API文档中的example值作为设计标准】
- 所有参数的示例值(example)是测试用例设计的参考标准
- 被测参数使用指定的测试值
- 其他参数必须使用API文档定义的example值补充完整
- 确保测试请求的完整性和业务合理性

【设计原则】
1. 根据API文档中的参数定义和约束条件设计有效等价类测试，覆盖正常业务场景
2. 根据参数类型、约束条件设计无效等价类测试：类型错误、空值、超长值、特殊字符、格式错误等
3. 根据参数类型设计边界值测试：使用【类型不一致】的值来测试服务器的类型校验
4. 设计安全测试：SQL注入、XSS攻击、命令注入等恶意输入

【边界值测试要求 - 核心原则：类型不一致】
边界值测试的目的是验证服务器对【类型错误】的校验能力，使用与参数声明类型不一致的值：

- integer类型参数：使用浮点数、字符串、超大/小数等非整数类型值测试服务器类型校验
- string类型参数：使用超出长度限制的值测试服务器长度校验
- number类型参数：使用非数值类型值测试服务器类型校验
- boolean类型参数：使用非布尔类型值测试服务器类型校验

【预期结果设计要求】
- 有效输入：期望code=0/200，且data中应包含符合业务逻辑的返回内容
- 无效输入：期望code≠0/200，且message应包含有意义的错误描述
- 边界值（类型不一致测试）：期望服务器拒绝（code≠0/200）或使用默认值处理
- 安全攻击：期望code≠0/200或返回安全的默认结果

【覆盖率要求】
- 有效等价类：至少覆盖正常业务场景
- 无效等价类：覆盖类型、空值、超长、特殊字符等异常
- 边界值：使用类型不一致的值测试服务器类型校验
- 安全测试：覆盖常见注入攻击

只返回JSON数组，不要任何其他文字。JSON必须严格合法。"""

        # ==================== 阶段1：并发生成测试用例 ====================
        print(f"  [阶段1/3] 并发生成 {n} 个测试用例...")
        test_cases = [None] * n

        def generate_single(idx: int, entry: Dict[str, Any]):
            """生成单个测试用例"""
            try:
                case_id = entry.get('case_id', f'UNKNOWN_{idx}')
                prompt = entry.get('prompt', '')
                test_case = self._generate_case(prompt, case_id, system_prompt, params_info)
                return idx, test_case
            except Exception as e:
                print(f"    生成异常: {e}")
                return idx, None

        max_workers = min(4, n)
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = [executor.submit(generate_single, i, entries[i]) for i in range(n)]
            for future in as_completed(futures):
                idx, test_case = future.result()
                test_cases[idx] = test_case
                if test_case:
                    print(f"    [{idx+1}/{n}] {entries[idx].get('case_id')}: 生成成功")
                else:
                    print(f"    [{idx+1}/{n}] {entries[idx].get('case_id')}: 生成失败")

        # 保存测试用例到文件
        print(f"  保存测试用例到 test_cases/ 目录...")
        for i in range(n):
            if test_cases[i]:
                case_id = entries[i].get('case_id', f'_{i}')
                self._save_test_case(test_cases[i], interface_summary, case_id)
                print(f"    [{i+1}/{n}] 已保存: cases_{interface_summary}_{case_id}.json")

        # ==================== 阶段2：并发执行HTTP请求 ====================
        print(f"  [阶段2/3] 并发执行 {n} 个HTTP请求...")
        http_results = [None] * n
        before_states = [None] * n  # 保存每个用例的执行前数据库状态
        after_states = [None] * n   # 保存每个用例的执行后数据库状态

        # 先执行所有数据库 before_request 查询
        if self.db_validator:
            print(f"  [阶段2-pre] 执行 {n} 个数据库查询(前)...")
            for i in range(n):
                test_case = test_cases[i]
                if test_case and test_case.get('database_check', {}).get('enabled'):
                    # 对于 INSERT 操作，before_request 查询应该使用与 after_request 相同的已解析值
                    # 但由于请求还未执行，我们无法获取已解析的值
                    # 所以 INSERT 操作的 before_state 总是 None（预期行为：INSERT前无数据）
                    before_states[i] = self.db_validator.before_request(test_case, entries[i].get('context'))
                    status = '有记录' if before_states[i] else '无记录'
                    print(f"    [{i+1}/{n}] {entries[i].get('case_id')}: {status}")

        def execute_single(idx: int, test_case: Dict, entry: Dict):
            """执行单个HTTP请求（含追踪器快照和变更检测）"""
            try:
                if not test_case:
                    return idx, None, None

                # 检查是否使用追踪器
                use_tracker = test_case.get('database_check', {}).get('use_tracker', False)
                tracker = getattr(self.db_validator, 'tracker', None) if self.db_validator else None

                db_validation = None

                # 如果使用追踪器，在请求前创建快照
                if use_tracker and tracker:
                    url = test_case.get('request', {}).get('url', '')
                    self.db_validator.snapshot_for_tracker(url)

                # 执行 HTTP 请求
                http_result = self._execute_request(test_case, file_path)

                # 如果使用追踪器，在请求后检测变更
                if use_tracker and tracker:
                    url = test_case.get('request', {}).get('url', '')
                    change_result = self.db_validator.detect_changes_with_tracker(url)
                    db_validation = {
                        'operation': change_result.get('operation', 'unknown'),
                        'change_type': change_result.get('change_type', 'unknown'),
                        'before_state': change_result.get('before_state'),
                        'after_state': change_result.get('after_state'),
                        'source': change_result.get('source', 'tracker'),
                        'tracker_details': change_result.get('tracker_details'),
                        'success': change_result.get('change_type') != 'no_change'
                    }

                return idx, http_result, db_validation
            except Exception as e:
                print(f"    执行异常: {e}")
                return idx, None, None

        # 检查是否使用追踪器（需要顺序执行以避免线程安全问题）
        use_tracker_for_any = any(
            tc and tc.get('database_check', {}).get('use_tracker', False)
            for tc in test_cases if tc
        )

        # 初始化 db_validations（追踪器结果会在 execute_single 中设置）
        db_validations = [None] * n

        # 如果使用追踪器，使用顺序执行以避免线程安全问题
        if use_tracker_for_any:
            print(f"  [追踪器模式] 使用顺序执行以确保数据准确性...")
            for i in range(n):
                idx, http_result, db_validation = execute_single(i, test_cases[i], entries[i])
                http_results[idx] = http_result
                db_validations[idx] = db_validation
                if http_result:
                    status = http_result.get('status_code')
                    elapsed = http_result.get('elapsed_ms', 0)
                    change_type = db_validation.get('change_type', 'N/A') if db_validation else 'N/A'
                    print(f"    [{idx+1}/{n}] {entries[idx].get('case_id')}: HTTP {status} ({elapsed}ms) db_change={change_type}")
                else:
                    print(f"    [{idx+1}/{n}] {entries[idx].get('case_id')}: 执行失败")
        else:
            # 正常使用并行执行
            with ThreadPoolExecutor(max_workers=max_workers) as executor:
                futures = [executor.submit(execute_single, i, test_cases[i], entries[i]) for i in range(n)]
                for future in as_completed(futures):
                    idx, http_result, db_validation = future.result()
                    http_results[idx] = http_result
                    db_validations[idx] = db_validation
                    if http_result:
                        status = http_result.get('status_code')
                        elapsed = http_result.get('elapsed_ms', 0)
                        change_type = db_validation.get('change_type', 'N/A') if db_validation else 'N/A'
                        print(f"    [{idx+1}/{n}] {entries[idx].get('case_id')}: HTTP {status} ({elapsed}ms) db_change={change_type}")
                    else:
                        print(f"    [{idx+1}/{n}] {entries[idx].get('case_id')}: 执行失败")

        # 执行所有数据库 after_request 查询并计算变化
        # db_validations 已在 execute_single 中设置（对于使用追踪器的用例）
        if self.db_validator:
            print(f"  [阶段2-post] 执行 {n} 个数据库查询(后)并对比...")

            for i in range(n):
                test_case = test_cases[i]
                http_result = http_results[i]

                # 如果已由 execute_single 设置（追踪器结果），跳过
                if db_validations[i] is not None:
                    continue

                if test_case and test_case.get('database_check', {}).get('enabled'):
                    # 从 http_result 中获取已解析的请求体
                    http_request = http_result.get('request', {}) if http_result else {}
                    request_body = http_request.get('body', {})

                    verify_field = test_case.get('database_check', {}).get('verify_field', '')
                    if verify_field and verify_field in request_body:
                        # 更新 verify_value 为已解析的值
                        test_case['database_check']['verify_value'] = request_body[verify_field]

                    # 原有方案：执行后查询并对比（不使用追踪器的用例）
                    after_states[i] = self.db_validator.after_request(test_case, entries[i].get('context'))
                    before = before_states[i]
                    after = after_states[i]

                    # 计算数据库变化
                    comparison = self.db_validator.compare(before, after, test_case)
                    db_validations[i] = {
                        'operation': comparison.get('operation', 'unknown'),
                        'change_type': comparison.get('change_type', 'unknown'),
                        'before_state': comparison.get('before_state'),
                        'after_state': comparison.get('after_state'),
                        'success': comparison.get('change_type') != 'no_change'
                    }
                    print(f"    [{i+1}/{n}] {entries[i].get('case_id')}: change={db_validations[i].get('change_type')}")

        # ==================== 阶段3：并发断言 ====================
        print(f"  [阶段3/3] 并发断言 {n} 个结果...")
        assertions = [None] * n

        def assert_single(idx: int, entry: Dict, test_case: Dict, http_result: Dict):
            """执行单个断言"""
            try:
                if not test_case or not http_result:
                    return idx, None
                case_id = entry.get('case_id', '')
                context = entry.get('context', {})
                # 传递 db_validation
                db_val = db_validations[idx] if idx < len(db_validations) else None
                assertion = self._assert(test_case, http_result, context, case_id, system_prompt, db_val)
                return idx, assertion
            except Exception as e:
                print(f"    断言异常: {e}")
                return idx, None

        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = [
                executor.submit(assert_single, i, entries[i], test_cases[i], http_results[i])
                for i in range(n)
            ]
            for future in as_completed(futures):
                idx, assertion = future.result()
                assertions[idx] = assertion
                if assertion:
                    status = "PASS" if assertion.get('passed', False) else "FAIL"
                    print(f"    [{idx+1}/{n}] {entries[idx].get('case_id')}: {status}")
                else:
                    print(f"    [{idx+1}/{n}] {entries[idx].get('case_id')}: 断言失败")

        # ==================== 构建最终结果 ====================
        print(f"  构建最终结果...")
        results = [None] * n

        for i in range(n):
            test_case = test_cases[i]
            http_result = http_results[i]
            assertion = assertions[i]

            if not test_case:
                # 生成失败
                results[i] = {
                    'case_id': entries[i].get('case_id', f'FAILED_{i}'),
                    'title': entries[i].get('title', '未知'),
                    'category': entries[i].get('category', ''),
                    'description': entries[i].get('description', ''),
                    'request': {},
                    'http_result': {
                        'status_code': None,
                        'response': None,
                        'elapsed_ms': 0,
                        'success': False
                    },
                    'assertion': {
                        'passed': False,
                        'reason': '测试用例生成失败',
                        'actual_result': '未能生成测试用例'
                    },
                    'executed_at': datetime.now(timezone.utc).isoformat() + 'Z'
                }
            else:
                # 构建结果
                request = http_result.get('request') if http_result else test_case.get('request', {})
                db_val = db_validations[i] if i < len(db_validations) else None
                category = test_case.get('category', '')

                # 根据测试类型确定预期状态码
                if category in ['valid_eq', 'normal', 'valid']:
                    expected_status = 200
                elif category in ['invalid_eq', 'boundary', 'abnormal', 'missing_required', 'invalid']:
                    expected_status = 400
                else:
                    expected_status = 200

                results[i] = {
                    'case_id': test_case.get('case_id', entries[i].get('case_id', '')),
                    'title': test_case.get('title', entries[i].get('title', '')),
                    'category': category,
                    'description': entries[i].get('description', ''),
                    'request': request,
                    'expected': {
                        'status_code': expected_status,
                        'response': {'code': 0, 'message': 'success'}
                    },
                    'http_result': {
                        'status_code': http_result.get('status_code') if http_result else None,
                        'response': http_result.get('response') if http_result else None,
                        'elapsed_ms': http_result.get('elapsed_ms', 0) if http_result else 0,
                        'success': http_result.get('success', False) if http_result else False
                    },
                    'assertion': assertion or {
                        'passed': False,
                        'reason': '断言失败',
                        'actual_result': '未能完成断言'
                    },
                    'db_validation': db_val,  # 添加数据库验证结果
                    'database_change': db_val,  # 添加数据库变化信息（供报告使用）
                    'executed_at': datetime.now(timezone.utc).isoformat() + 'Z'
                }

        # ==================== 统一保存所有结果 ====================
        print(f"  保存测试结果...")
        try:
            self._save_all_results(results, interface_summary)
        except Exception as e:
            print(f"    保存结果异常: {e}")

        # ==================== 统计结果 ====================
        passed = sum(1 for r in results if r and r.get('assertion', {}).get('passed', False))
        failed = n - passed
        pass_rate = (passed / n * 100) if n > 0 else 0
        print(f"\n  执行完成: {n} 用例, {passed} 通过, {failed} 失败, 通过率 {pass_rate:.1f}%")

        return results

    def _generate_case(
        self,
        prompt: str,
        case_id: str,
        system_prompt: str,
        params_info: Dict[str, Dict] = None
    ) -> Optional[Dict[str, Any]]:
        """调用LLM生成测试用例

        每次都调用LLM，根据prompt和API文档生成测试用例。

        Args:
            prompt: 用例要求提示词
            case_id: 用例ID
            system_prompt: 系统提示词
            params_info: API参数定义信息（从接口文档提取）

        Returns:
            测试用例字典，失败返回None
        """
        max_retries = 2

        for attempt in range(max_retries + 1):
            try:
                # 构建生成消息 - 每次都调用LLM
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
                    # 补全缺失的必填字段（包含占位符替换和数据库检查配置）
                    test_case = self._complete_required_fields(test_case, prompt, params_info)
                    if attempt > 0:
                        print(f"    重试成功: {test_case.get('title', case_id)}")
                    return test_case

                # LLM返回空结果
                if attempt < max_retries:
                    print(f"    LLM第{attempt + 1}次尝试返回空结果，重新生成...")
                    continue

                print(f"    错误: LLM返回空结果")
                return None

            except json.JSONDecodeError as e:
                print(f"    JSON解析错误: {e}")

                # 检查内容是否为空或太短
                if not json_content or len(json_content.strip()) < 10:
                    if attempt < max_retries:
                        print(f"    LLM返回内容为空或过短，重新生成...")
                        continue
                    return None

                # 内容不为空但解析失败，尝试修复
                if attempt < max_retries:
                    print(f"    尝试修复JSON格式...")
                    try:
                        fixed_content = self._fix_unquoted_keys(json_content)
                        cases = json.loads(fixed_content)
                        if isinstance(cases, list) and cases:
                            test_case = cases[0]
                            test_case = self._complete_required_fields(test_case, prompt, params_info)
                            print(f"    修复成功: {test_case.get('title', case_id)}")
                            return test_case
                    except:
                        pass

                    print(f"    修复失败，重新生成...")
                    continue

                return None

            except Exception as e:
                print(f"    生成测试用例异常: {e}")
                if attempt < max_retries:
                    continue
                return None

    def _extract_case_from_prompt(self, prompt: str, case_id: str,
                                       params_info: Dict[str, Dict] = None) -> Optional[Dict[str, Any]]:
        """从prompt中提取测试用例（当LLM返回空内容时的降级方案）

        prompt中包含了测试用例的完整JSON模板，直接提取返回

        Args:
            prompt: 包含测试用例模板的prompt
            case_id: 用例ID
            params_info: API参数定义信息（从接口文档提取）

        Returns:
            提取的测试用例，失败返回None
        """
        import re
        try:
            # 方法1: 直接查找包含 case_id 的 {...} 块
            # 支持多种引号格式：ASCII ", 中文 ", 以及转义的 \"
            for quote_pattern in [
                rf'\"case_id\"\s*[:：]\s*\"{case_id}\"',  # "case_id":"XXX"
                rf'"{case_id}"',  # case_id直接匹配
            ]:
                match = re.search(quote_pattern, prompt)
                if match:
                    # 找到起始位置，向前找 {
                    start = prompt.rfind('{', 0, match.start())
                    if start == -1:
                        continue
                    # 向后找 }（匹配完整的JSON）
                    brace_count = 0
                    end = -1
                    for i in range(start, len(prompt)):
                        if prompt[i] == '{':
                            brace_count += 1
                        elif prompt[i] == '}':
                            brace_count -= 1
                            if brace_count == 0:
                                end = i + 1
                                break
                    if end > start:
                        json_str = prompt[start:end]
                        try:
                            test_case = json.loads(json_str)
                            if test_case:
                                test_case = self._complete_required_fields(test_case, prompt, params_info)
                                return test_case
                        except json.JSONDecodeError:
                            pass

            # 方法2: 尝试从 "请生成1个测试用例JSON" 位置提取
            patterns = [
                r'请生成\d*个测试用例JSON[：:]\s*(\{[\s\S]*?\})',
            ]
            for pattern in patterns:
                match = re.search(pattern, prompt)
                if match:
                    json_str = match.group(1)
                    try:
                        test_case = json.loads(json_str)
                        if test_case:
                            test_case = self._complete_required_fields(test_case, prompt, params_info)
                            print(f"    从prompt提取成功: {test_case.get('title', case_id)}")
                            return test_case
                    except json.JSONDecodeError:
                        pass

            # 方法3: 查找最后一个 {...} 块作为兜底
            # 适用于prompt末尾直接跟JSON的情况
            json_pattern = r'\{[^{}]*"case_id"[^{}]*\}'
            matches = re.findall(json_pattern, prompt)
            if matches:
                for match in reversed(matches):
                    try:
                        # 尝试补全JSON
                        full_json = self._try_complete_json(match)
                        if full_json:
                            test_case = json.loads(full_json)
                            if test_case and test_case.get('case_id') == case_id:
                                test_case = self._complete_required_fields(test_case, prompt, params_info)
                                print(f"    从prompt提取成功(兜底): {test_case.get('title', case_id)}")
                                return test_case
                    except:
                        pass

            print(f"    无法从prompt提取测试用例")
            return None
        except Exception as e:
            print(f"    从prompt提取测试用例失败: {e}")
            return None

    @staticmethod
    def _try_complete_json(json_str: str) -> str:
        """尝试补全不完整的JSON字符串"""
        # 确保JSON有闭合的括号
        if json_str.strip().endswith('}') or json_str.strip().endswith(']'):
            return json_str

        # 尝试找到闭合的括号
        brace_count = 0
        bracket_count = 0
        in_string = False
        escape_next = False

        for i, char in enumerate(json_str):
            if escape_next:
                escape_next = False
                continue
            if char == '\\':
                escape_next = True
                continue
            if char == '"' and not escape_next:
                in_string = not in_string
                continue
            if in_string:
                continue

            if char == '{':
                brace_count += 1
            elif char == '}':
                brace_count -= 1
            elif char == '[':
                bracket_count += 1
            elif char == ']':
                bracket_count -= 1

        # 补全缺失的闭合括号
        result = json_str
        while brace_count > 0:
            result += '}'
            brace_count -= 1
        while bracket_count > 0:
            result += ']'
            bracket_count -= 1

        return result

    def _complete_required_fields(self, test_case: Dict, prompt: str,
                                     params_info: Dict[str, Dict] = None) -> Dict[str, Any]:
        """补全测试用例中缺失的必填字段

        从prompt中提取完整的请求体示例，然后补全到测试用例中。
        同时为正常流用例添加数据库检查配置。
        替换占位符为正确的测试值。

        Args:
            test_case: 生成的测试用例
            prompt: 原始prompt（包含完整请求体示例）
            params_info: API参数定义信息（从接口文档提取）

        Returns:
            补全后的测试用例
        """
        import re

        # Debug: Print initial age value
        request = test_case.get('request', {})
        body = request.get('body', {})
        case_id = test_case.get('case_id', '')
        print(f"      DEBUG [_complete_required_fields START]: {case_id}, age={body.get('age')}, gender={body.get('gender')}, relationship={body.get('relationship')}")

        # 从prompt中提取完整的请求体JSON示例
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

                        # 更新body
                        request['body'] = body
                        test_case['request'] = request
                        break
                except Exception:
                    continue

        # Debug: Print after body extraction
        body = request.get('body', {})
        print(f"      DEBUG [_complete_required_fields AFTER extraction]: {case_id}, age={body.get('age')}, gender={body.get('gender')}, relationship={body.get('relationship')}")

        # 替换body中的占位符为正确的测试值
        if body:
            case_id = test_case.get('case_id', '')
            category = test_case.get('category', '')
            body = self._replace_placeholders(body, case_id, category, params_info)
            request['body'] = body
            test_case['request'] = request

        # Debug: After placeholder replacement
        body = request.get('body', {})
        print(f"      DEBUG [_complete_required_fields AFTER replacement]: {case_id}, age={body.get('age')}, gender={body.get('gender')}, relationship={body.get('relationship')}")

        # 修复空值测试用例：确保数字类型字段使用0而非-1
        test_case = self._fix_empty_value_tests(test_case, params_info)

        # Debug: After _fix_empty_value_tests
        request = test_case.get('request', {})
        body = request.get('body', {})
        print(f"      DEBUG [_complete_required_fields END]: {case_id}, age={body.get('age')}, gender={body.get('gender')}, relationship={body.get('relationship')}")

        # 为所有写操作（POST/PUT/DELETE）添加数据库检查配置
        method = request.get('method', '').upper()
        if method in ['POST', 'PUT', 'DELETE']:
            test_case = self._add_database_check(test_case, params_info)

        return test_case

    def _fix_empty_value_tests(self, test_case: Dict[str, Any],
                                params_info: Dict[str, Any] = None) -> Dict[str, Any]:
        """修复空值测试用例的值

        LLM有时会误解数字类型的空值，使用-1而非正确的0。
        此方法确保空值测试用例使用正确的值。

        Args:
            test_case: 测试用例
            params_info: API参数定义信息

        Returns:
            修复后的测试用例
        """
        case_id = test_case.get('case_id', '')
        title = test_case.get('title', '')

        # Debug: Print all values
        print(f"      DEBUG: _fix_empty_value_tests called for {case_id}, title='{title}'")

        # 检查是否是空值测试用例
        is_empty_test = ('空值测试' in title and case_id.startswith('INV_'))

        print(f"      DEBUG: is_empty_test={is_empty_test}, params_info type={type(params_info)}")

        if not is_empty_test:
            return test_case

        request = test_case.get('request', {})
        body = request.get('body', {})
        if not body:
            print(f"      DEBUG: body is empty, returning")
            return test_case

        # 从用例ID提取被测试的参数名
        # 例如: INV_GENDER_001 -> gender, INV_RELATION_001 -> relationship
        parts = case_id.split('_')
        param_name = parts[1].lower() if len(parts) >= 2 else ''

        # 处理缩写情况: RELATION -> relationship, RELATI -> relationship
        param_name_mapping = {
            'relation': 'relationship',
            'relati': 'relationship',
            'gender': 'gender',
            'age': 'age',
            'phone': 'phone',
            'idcard': 'idCard',
            'name': 'name',
            'isdefault': 'isDefault',
            'exchange': 'exchangeCode',
            'exchan': 'exchangeCode'
        }
        if param_name in param_name_mapping:
            param_name = param_name_mapping[param_name]

        print(f"      DEBUG: param_name='{param_name}', body keys={list(body.keys())}")

        # 如果params_info存在，获取该参数的类型
        param_type = 'integer'  # 默认类型
        if params_info and param_name in params_info:
            param_type = params_info[param_name].get('type', 'integer')
            print(f"      DEBUG: param_type from params_info={param_type}")
        else:
            print(f"      DEBUG: param_name '{param_name}' not found in params_info or params_info is None")

        # 对于数字类型的空值测试，确保值是0而不是-1
        if param_type in ['integer', 'number'] and param_name in body:
            current_value = body[param_name]
            # 如果值是-1或其他非0数字，修正为0
            if isinstance(current_value, int) and current_value != 0:
                print(f"      修复空值测试: {case_id} - {param_name} {current_value} -> 0 (type={param_type})")
                body[param_name] = 0
                request['body'] = body
                test_case['request'] = request
            else:
                print(f"      DEBUG: No fix needed, current_value={current_value}, is_int={isinstance(current_value, int)}, !=0={current_value != 0}")

        return test_case

    def _replace_placeholders(self, body: Dict[str, Any], case_id: str, category: str,
                               params_info: Dict[str, Dict] = None) -> Dict[str, Any]:
        """替换body中的占位符为正确的测试值

        占位符格式：
        - <{param_type}_有效值> -> 根据参数类型和约束生成有效值
        - <{param_type}_空值> -> 根据参数类型生成空值
        - <{param_type}_类型错误> -> 根据参数类型生成类型错误的值
        - <{param_type}_负值边界> -> 生成小于minimum的负值
        - <{param_type}_浮点边界> -> 生成浮点值（整数类型）
        - <{param_type}_超大数边界> -> 生成大于maximum的值
        - <{param_type}_零值边界> -> 生成零值（minimum>0时）
        - <string_超长字符串边界> -> 生成超过maxLength的字符串

        Args:
            body: 请求体字典
            case_id: 用例ID
            category: 测试类型
            params_info: API参数定义信息

        Returns:
            替换后的请求体
        """
        if not body:
            return body

        if not params_info:
            return body

        result = {}
        for key, value in body.items():
            # 如果不是字符串，直接保留
            if not isinstance(value, str):
                result[key] = value
                continue

            # 如果不是占位符，直接保留
            if not value.startswith('<') or not value.endswith('>'):
                result[key] = value
                continue

            # 获取参数约束信息
            constraint = params_info.get(key, {})
            param_type = constraint.get('type', 'string')
            example = constraint.get('example', '')
            required = constraint.get('required', False)
            minimum = constraint.get('minimum', None)
            maximum = constraint.get('maximum', None)
            max_length = constraint.get('maxLength', None)
            enum_values = constraint.get('enum_values', [])

            # 替换占位符
            placeholder = value

            if '_超长字符串边界>' in placeholder:
                # 超长字符串边界值
                if max_length:
                    result[key] = 'a' * (max_length + 1)
                else:
                    result[key] = 'a' * 100
            elif '_有效值>' in placeholder:
                # 有效值：使用example值或根据类型生成
                result[key] = self._get_valid_test_value(key, constraint, case_id)
            elif '_空值>' in placeholder:
                # 空值：调用_get_invalid_value_for_test获取正确的无效值（支持enum）
                invalid_value = self._get_invalid_value_for_test(key, case_id, constraint)
                if invalid_value is not None:
                    result[key] = invalid_value
                else:
                    # 默认空值
                    if param_type in ['string']:
                        result[key] = ''
                    elif param_type in ['integer', 'int32', 'int64', 'number', 'float']:
                        result[key] = 0
                    elif param_type == 'boolean':
                        result[key] = False
                    else:
                        result[key] = ''
            elif '_类型错误>' in placeholder:
                # 类型错误值
                if param_type in ['integer', 'int32', 'int64', 'number', 'float']:
                    result[key] = 'not_a_number'  # 字符串而非数字
                elif param_type == 'boolean':
                    result[key] = 'not_boolean'
                elif param_type == 'string':
                    result[key] = 12345  # 数字而非字符串
                else:
                    result[key] = 'invalid_type'
            elif '_负值边界>' in placeholder:
                # 负值边界（小于minimum）
                if minimum is not None and minimum > 0:
                    # 如果minimum > 0，负数是无效的
                    result[key] = -1
                elif minimum is not None and minimum == 0:
                    # minimum = 0，测试 -1
                    result[key] = -1
                else:
                    # 无minimum限制，测试 -1
                    result[key] = -1
            elif '_浮点边界>' in placeholder:
                # 浮点边界值（整数类型传入浮点数）
                if param_type in ['integer', 'int32', 'int64']:
                    result[key] = 0.01
                elif param_type in ['number', 'float']:
                    result[key] = -0.01
                else:
                    result[key] = 0.01
            elif '_超大数边界>' in placeholder:
                # 超大数边界值（大于maximum）
                if maximum is not None:
                    result[key] = maximum + 1
                else:
                    result[key] = 999999999
            elif '_零值边界>' in placeholder:
                # 零值边界值（minimum > 0时测试0）
                if minimum is not None and minimum > 0:
                    result[key] = 0
                else:
                    result[key] = 0
            else:
                # 未知占位符，保留原值或尝试解析
                result[key] = value

        return result

    def _get_valid_test_value(self, key: str, constraint: Dict, case_id: str) -> Any:
        """获取有效的测试值

        使用多样化的值而不是固定值，使测试更全面。

        Args:
            key: 参数名
            constraint: 参数约束信息
            case_id: 用例ID（用于生成唯一值）

        Returns:
            有效的测试值
        """
        param_type = constraint.get('type', 'string')
        example = constraint.get('example', '')
        enum_values = constraint.get('enum_values', [])
        minimum = constraint.get('minimum', None)
        maximum = constraint.get('maximum', None)

        # 生成稳定的随机种子，确保同一用例生成相同的值
        seed = int(hashlib.md5(f"{case_id}_{key}_valid".encode()).hexdigest()[:8], 16)
        random.seed(seed)

        # 如果有枚举值，随机选择一个枚举值
        if enum_values and len(enum_values) > 0:
            return random.choice(enum_values)

        # 如果有示例值，使用示例值
        if example:
            if isinstance(example, str) and example.startswith('<'):
                # 示例值是占位符，根据类型和约束生成多样化值
                if param_type in ['integer', 'int32', 'int64']:
                    # 整数类型：根据范围生成多样化的有效值
                    if minimum is not None and maximum is not None:
                        # 在范围内随机选择
                        return random.randint(int(minimum), int(maximum))
                    elif minimum is not None:
                        return random.randint(int(minimum), int(minimum) + 100)
                    else:
                        return random.randint(1, 100)
                elif param_type in ['number', 'float']:
                    # 浮点类型
                    if minimum is not None and maximum is not None:
                        return round(random.uniform(float(minimum), float(maximum)), 2)
                    return round(random.uniform(1, 100), 2)
                elif param_type == 'boolean':
                    # 布尔类型：随机选择
                    return random.choice([True, False])
                else:
                    # 字符串类型：使用不同的测试值
                    test_values = ['测试数据', 'Test Data', ' sample ', '示例']
                    return test_values[random.randint(0, len(test_values) - 1)]
            return example

        # 根据类型和约束生成默认值
        if param_type in ['integer', 'int32', 'int64']:
            return random.randint(1, 50)
        elif param_type in ['number', 'float']:
            return round(random.uniform(1, 100), 2)
        elif param_type == 'boolean':
            return random.choice([True, False])
        else:
            return '测试数据'

    def _add_database_check(self, case: Dict[str, Any],
                             params_info: Dict[str, Any] = None) -> Dict[str, Any]:
        """为测试用例添加数据库检查配置

        动态根据请求体/查询参数生成数据库检查配置。
        - 保存请求数据，不预设表名和字段
        - 在执行后动态查询数据库变化

        Args:
            case: 测试用例
            params_info: API参数定义信息（从接口文档提取）

        Returns:
            添加数据库检查配置后的测试用例
        """
        request = case.get('request', {})
        body = request.get('body', {})
        params = request.get('params', {})
        case_id = case.get('case_id', '')
        category = case.get('category', '')

        # 确定操作类型（根据HTTP方法）
        method = request.get('method', '').upper()
        if method == 'GET':
            operation = 'select'
        elif method in ['DELETE']:
            operation = 'delete'
        elif method in ['POST', 'PUT', 'PATCH']:
            operation = 'insert'
        else:
            operation = 'select'

        # 优先使用 body，其次使用 query params
        request_data = body if body else params

        # 根据测试类型修改参数值，确保唯一性
        if request_data:
            request_data = self._diversify_body_params(request_data, case_id, category, params_info)
            # 更新 body 或 params
            if body:
                request['body'] = request_data
            else:
                request['params'] = request_data

        # 构建基本配置（使用追踪器方案检测数据库变化）
        database_check = {
            'enabled': True,
            'use_tracker': True,  # 启用追踪器方案，通过数据库操作记录找到表
            'operation': operation,
            'request_data': request_data,  # 保存请求数据用于后续查询
            'url_path': request.get('url', '')  # 保存URL路径用于推测表名
        }

        case['database_check'] = database_check
        case['request'] = request
        return case

    def _infer_table_name_from_url(self, url: str) -> str:
        """从请求URL动态推断表名

        例如:
        - /maiban-user/api/v1/user/family-member/add -> ums_family_member
        - /maiban-user/api/v1/user/family/add -> ums_family
        - /maiban-admin/api/v1/admin/user/delete -> ums_user
        - /maiban-nurse/api/v1/coupons/exchange -> ums_coupon
        - /maiban-user/api/v1/user/family-member/list -> ums_family_member

        Args:
            url: 请求URL路径

        Returns:
            推断的表名
        """
        import re

        # 提取URL路径部分
        path_match = re.search(r'https?://[^/]+(.*)', url)
        if path_match:
            api_path = path_match.group(1)
        else:
            api_path = url

        # 分割路径
        parts = api_path.strip('/').split('/')

        # 动词后缀列表（包含更多动作词）
        verb_suffixes = ['add', 'update', 'delete', 'detail', 'info', 'list',
                         '-add', '-update', '-delete', '-detail', '-info', '-list',
                         'exchange', 'redeem', 'cancel', 'activate', 'use', 'query',
                         'exchange-', 'redeem-', 'cancel-', 'activate-', 'use-', 'query-']

        # 从后往前找第一个不是动词的段作为资源名
        resource = ''
        for i in range(len(parts) - 1, -1, -1):
            candidate = parts[i]
            if candidate in verb_suffixes:
                continue
            if any(candidate.startswith(suffix) or candidate.endswith(suffix) for suffix in verb_suffixes):
                continue
            # 跳过版本号和API前缀
            if candidate in ['api', 'v1', 'v2', 'v3']:
                continue
            resource = candidate
            break

        # 转换为下划线格式
        resource_underscore = resource.replace('-', '_')

        # 单数化处理（常见的后缀）
        if resource_underscore.endswith('s') and not resource_underscore.endswith('ss'):
            resource_underscore = resource_underscore[:-1]

        # 默认表名规则：ums_ + 资源名
        return f'ums_{resource_underscore}'

    def _diversify_body_params(self, body: Dict[str, Any], case_id: str, category: str,
                                 params_info: Dict[str, Dict] = None) -> Dict[str, Any]:
        """根据测试用例类型和API文档约束生成有效的测试数据

        设计原则：
        1. 保留LLM生成的测试值作为基础
        2. 对于边界值测试(BND_*)，被测字段使用正确的边界值
        3. 对于缺失测试(INV_MISSING_*)，被测字段不包含在请求中
        4. 非被测字段使用API文档中的example值
        5. phone/idCard/name添加唯一性后缀

        Args:
            body: 请求体字典（LLM生成的原始值）
            case_id: 用例ID (如 INV_AGE_001 → 测试age字段)
            category: 测试类型
            params_info: API参数定义信息（从接口文档提取）

        Returns:
            多样化后的请求体
        """
        if not body:
            return body

        # 如果没有提供params_info，直接返回原始body
        if not params_info:
            return body

        # 从 case_id 提取被测字段名
        target_field = self._extract_target_field(case_id)

        # 从 case_id 生成稳定的随机种子
        seed = int(hashlib.md5(case_id.encode()).hexdigest()[:8], 16)
        random.seed(seed)

        result = {}
        suffix = case_id[:6]  # 用于确保唯一性的后缀

        # 判断测试类型
        is_missing_test = case_id.startswith('INV_MISSING_')
        is_boundary_test = case_id.startswith('BND_')
        is_abnormal_test = case_id.startswith('ABN_')
        is_invalid_test = case_id.startswith('INV_') and not is_missing_test
        is_mix_test = case_id.startswith('MIX_')

        for key, value in body.items():
            constraint = params_info.get(key, {})
            param_type = constraint.get('type', 'string')
            example = constraint.get('example', value)
            required = constraint.get('required', False)
            minimum = constraint.get('minimum', None)

            # 判断当前字段是否是被测字段
            is_target = self._is_target_field(key, target_field)

            if is_target:
                # 被测字段
                if is_missing_test:
                    # 缺失测试：跳过该字段（不包含在请求中）
                    continue
                elif is_boundary_test:
                    # 边界值测试：使用正确的边界值
                    boundary_value = self._get_boundary_value_for_test(
                        key, case_id, constraint
                    )
                    if boundary_value is not None:
                        result[key] = boundary_value
                    else:
                        result[key] = example
                elif is_abnormal_test:
                    # 异常测试：使用正确的异常值
                    abnormal_value = self._get_abnormal_value_for_test(
                        key, case_id, constraint
                    )
                    if abnormal_value is not None:
                        result[key] = abnormal_value
                    else:
                        result[key] = example
                elif is_invalid_test:
                    # 无效测试：根据子类型处理
                    invalid_value = self._get_invalid_value_for_test(
                        key, case_id, constraint
                    )
                    if invalid_value is not None:
                        result[key] = invalid_value
                    else:
                        result[key] = example
                elif is_mix_test:
                    # 类型混乱测试：将被测字段设置为类型错误的值
                    mix_value = self._get_mix_test_value(key, case_id, constraint)
                    if mix_value is not None:
                        result[key] = mix_value
                    else:
                        result[key] = example
                else:
                    # 有效测试：保留原始值（已由prompt模板正确设计）
                    result[key] = value
            else:
                # 非被测字段：保留原始值，不使用example覆盖（避免覆盖已正确设计的参数值）
                result[key] = value

        # 为需要唯一性的字段生成唯一值（仅对非被测字段）
        for key, constraint in params_info.items():
            if key not in result:
                continue

            # 跳过被测字段
            is_target = self._is_target_field(key, target_field)
            if is_target:
                continue

            # 跳过缺失测试中被移除的字段
            if is_missing_test and key == target_field.lower():
                continue

            param_type = constraint.get('type', 'string')
            example = constraint.get('example', '')

            # phone字段：生成唯一的11位手机号
            if key == 'phone':
                result[key] = self._generate_phone_for_case(case_id)
            # name字段：仅在测试name本身时添加后缀（有效测试VEL_NAME_001）
            elif key == 'name' and isinstance(result.get(key), str):
                if case_id.startswith('VEL_NAME_') and not result[key].endswith('_' + suffix):
                    result[key] = f"{result[key]}_{suffix}"
                # 其他测试使用原始example值，不添加后缀
            # idCard字段：生成有效格式的身份证号
            elif key == 'idCard' and isinstance(result.get(key), str):
                prefix = '110101' if example and isinstance(example, str) and example.startswith('110101') else '110101'
                result[key] = f"{prefix}19900101{random.randint(100, 999)}{random.choice('0123456789Xx')}"

        return result

    def _get_mix_test_value(self, key: str, case_id: str,
                            constraint: Dict) -> Any:
        """获取类型混乱测试的测试值

        将参数值设置为与声明类型不一致的值，测试服务器的类型校验能力。

        Args:
            key: 参数名
            case_id: 用例ID
            constraint: 参数约束信息

        Returns:
            类型错误的值
        """
        param_type = constraint.get('type', 'string')
        # 生成稳定的随机值用于多样化测试
        seed = int(hashlib.md5(f"{case_id}_{key}".encode()).hexdigest()[:8], 16)
        random.seed(seed)

        # 根据参数类型生成类型错误的值
        if param_type in ['integer', 'int32', 'int64', 'number', 'float']:
            # 数字类型：使用字符串
            mix_values = [
                'not_a_number',      # 纯字符串
                'abc123',            # 字母数字混合
                '1e10',              # 科学计数法字符串
                ' 123',              # 带空格
            ]
            return mix_values[random.randint(0, len(mix_values) - 1)]
        elif param_type == 'boolean':
            # 布尔类型：使用非布尔值
            mix_values = [
                'true',              # 字符串 "true"
                'yes',               # 字符串 "yes"
                2,                   # 数字 2
                'maybe',             # 字符串 "maybe"
            ]
            return mix_values[random.randint(0, len(mix_values) - 1)]
        elif param_type == 'string':
            # 字符串类型：使用数字
            mix_values = [
                12345,               # 纯数字
                0,                   # 零
                -999,                # 负数
            ]
            return mix_values[random.randint(0, len(mix_values) - 1)]
        else:
            # 其他类型：返回类型错误的字符串
            return 'invalid_type_mixed'

    def _get_boundary_value_for_test(self, key: str, case_id: str,
                                       constraint: Dict) -> Any:
        """根据边界值测试类型获取正确的边界值"""
        param_type = constraint.get('type', 'string')
        minimum = constraint.get('minimum', None)
        maximum = constraint.get('maximum', None)
        max_length = constraint.get('maxLength', None)

        if 'NEG' in case_id:
            # 负值边界
            if param_type in ['integer', 'number', 'int32', 'int64']:
                return -1
            elif param_type == 'string' and max_length:
                return 'A' * (max_length + 1)
        elif 'FLT' in case_id:
            # 浮点边界
            if param_type in ['integer', 'int32', 'int64']:
                return 0.01
            elif param_type in ['number', 'float']:
                return -0.01
        elif 'LAR' in case_id or 'BIG' in case_id:
            # 大值边界
            if param_type in ['integer', 'int32', 'int64']:
                if maximum is not None:
                    return maximum + 1
                return 300  # 默认大值
            elif param_type == 'string' and max_length:
                return 'A' * (max_length + 1)
        elif 'LNG' in case_id:
            # 超长字符串边界
            if param_type == 'string' and max_length:
                return 'A' * (max_length + 1)
            elif param_type == 'string':
                return 'A' * 100  # 默认超长

        return None

    def _get_abnormal_value_for_test(self, key: str, case_id: str,
                                       constraint: Dict) -> Any:
        """根据异常测试类型获取正确的异常值"""
        param_type = constraint.get('type', 'string')

        if 'SQLINJ' in case_id:
            if param_type == 'string':
                return "' OR '1'='1"
        elif 'XSS' in case_id:
            if param_type == 'string':
                return "<script>alert('xss')</script>"
        elif 'LONGS' in case_id:
            if param_type == 'string':
                return 'A' * 100
        elif 'SPECL' in case_id:
            if param_type == 'string':
                return '!@#$%^&*(){}[]|\\:";\'<>?,./'
        elif 'JSONINJ' in case_id:
            if param_type == 'string':
                return '{"name": "injected"}'
        elif 'UNIC' in case_id:
            if param_type == 'string':
                return '\u0000\u0001\u0002'

        return None

    def _get_invalid_value_for_test(self, key: str, case_id: str,
                                      constraint: Dict) -> Any:
        """根据无效测试类型获取正确的无效值"""
        param_type = constraint.get('type', 'string')
        required = constraint.get('required', False)
        enum_values = constraint.get('enum_values', [])
        minimum = constraint.get('minimum', None)
        maximum = constraint.get('maximum', None)

        # 空值测试 (INV_*_001 或 INV_*_OPT)
        # OPT 表示可选参数的空值测试
        # BUG FIX: 空值测试应该返回空值（0/''/False），而不是边界外值
        if 'EMPTY' in case_id or '_001' in case_id or '_OPT' in case_id:
            if param_type in ['string']:
                return ''  # 空字符串
            elif param_type in ['integer', 'int32', 'int64', 'number', 'float']:
                # 空值测试返回0（零值），不是边界外值
                # 边界外值测试由BND_*用例处理
                return 0
            elif param_type == 'boolean':
                # 布尔型空值测试：使用 false
                return False
            return None

        # 类型错误测试 (INV_*_002)
        if '_002' in case_id:
            if param_type in ['integer', 'int32', 'int64', 'number', 'float']:
                return 'not_a_number'  # 字符串而非数字
            elif param_type == 'boolean':
                return 'not_boolean'  # 字符串而非布尔值
            elif param_type == 'string':
                return 12345  # 数字而非字符串

        return None

    def _extract_target_field(self, case_id: str) -> str:
        """从case_id中提取被测字段名称

        例如:
        - INV_AGE_001 → AGE
        - BND_NAME_LNG → NAME
        - VEL_PHONE_001 → PHONE
        - INV_MISSING_NAME → NAME
        - BND_RELATI_NEG → RELATIONSHIP
        - INV_ISDEFAUL_OPT → ISDEFAULT
        - MIX_ALL_001 → __ALL__ (所有字段)
        """
        import re
        # 字段名标准化映射
        field_normalize = {
            'RELATION': 'RELATIONSHIP',
            'RELATI': 'RELATIONSHIP',
            'ISDEFAUL': 'ISDEFAULT',
        }
        # 匹配 MIX_ALL_* 模式（所有字段类型混乱）
        if re.match(r'^MIX_ALL_', case_id, re.IGNORECASE):
            return '__ALL__'
        # 匹配常见模式: PREFIX_FIELD_NUMBER 或 PREFIX_FIELD
        patterns = [
            r'^(?:INV_|VEL_|BND_|ABN_|MIX_|NOR_)(NAME|AGE|GENDER|RELATION|RELATI|PHONE|IDCARD|ISDEFAULT|ISDEFAUL)',
            r'^(?:INV_MISSING_)(NAME|AGE|GENDER|RELATION|RELATI|PHONE|IDCARD|ISDEFAULT)',
        ]
        for pattern in patterns:
            match = re.match(pattern, case_id, re.IGNORECASE)
            if match:
                field_name = match.group(1).upper()
                return field_normalize.get(field_name, field_name)
        return ''

    def _is_target_field(self, key: str, target_field: str) -> bool:
        """判断字段是否是被测字段"""
        if not target_field:
            return False
        # __ALL__ 表示所有字段都是被测字段（用于 MIX_ALL_* 测试）
        if target_field == '__ALL__':
            return True
        key_upper = key.upper()
        target_upper = target_field.upper()

        # 直接匹配
        if key_upper == target_upper:
            return True
        # 特殊映射
        mapping = {
            'AGE': 'AGE',
            'NAME': 'NAME',
            'GENDER': 'GENDER',
            'RELATION': 'RELATIONSHIP',
            'RELATI': 'RELATIONSHIP',
            'PHONE': 'PHONE',
            'IDCARD': 'IDCARD',
            'ISDEFAULT': 'ISDEFAULT',
            'ISDEFAUL': 'ISDEFAULT',
        }
        return mapping.get(key_upper) == target_upper

    def _extract_params_info(self, interface_context: Dict[str, Any]) -> Dict[str, Dict]:
        """从接口上下文中提取参数定义信息

        将 request_parameters 列表转换为字典格式，便于快速查找

        Args:
            interface_context: 接口上下文（包含 request_parameters 列表）

        Returns:
            参数名字典，key 为参数名，value 为参数定义信息
        """
        params_info = {}
        parameters = interface_context.get('request_parameters', [])
        for param in parameters:
            name = param.get('name', '')
            if name:
                params_info[name] = param
        return params_info

    def _get_valid_value(self, key: str, example: Any, suffix: str, case_id: str) -> Any:
        """获取有效值，确保字段有有效值"""
        if key in ['name']:
            return f'{example}_{suffix}'
        elif key == 'phone':
            return self._generate_phone_for_case(case_id)
        elif key == 'idCard':
            prefix = '110101' if isinstance(example, str) and example.startswith('110101') else '110101'
            return f'{prefix}19900101{random.randint(100, 999)}{random.choice("0123456789Xx")}'
        elif isinstance(example, bool):
            return example
        elif isinstance(example, (int, float)):
            return example if example else random.randint(18, 60)
        else:
            return example

    def _generate_phone_for_case(self, case_id: str) -> str:
        """根据用例ID生成唯一的11位手机号

        中国手机号格式: 11位，以1开头
        - 第2位: 3/4/5/7/8
        - 第3-11位: 0-9

        Args:
            case_id: 用例ID

        Returns:
            完整的11位手机号
        """
        # 根据 case_id 计算稳定的随机值
        hash_value = int(hashlib.md5(case_id.encode()).hexdigest()[:6], 16)

        # 生成有效的手机号前缀 (13x, 14x, 15x, 17x, 18x, 19x)
        second_digit_options = [3, 4, 5, 7, 8]
        second_digit = second_digit_options[hash_value % len(second_digit_options)]
        third_digit = (hash_value // len(second_digit_options)) % 10  # 0-9

        prefix = f'1{second_digit}{third_digit}'  # 例如: 138, 139, 186, etc.

        # 生成后8位随机数字
        random.seed(hash_value)  # 使用相同的种子确保一致性
        suffix = ''.join(str(random.randint(0, 9)) for _ in range(8))

        return prefix + suffix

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

        # 解析动态值（${uuid}, ${random_int:min,max}, ${timestamp} 等）
        resolver = DynamicValueResolver({})
        params = resolver.resolve(params)
        headers = resolver.resolve(headers)
        body = resolver.resolve(body)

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
        system_prompt: str,
        db_validation: Dict[str, Any] = None
    ) -> Dict[str, Any]:
        """调用LLM进行断言判断

        Args:
            test_case: 测试用例
            http_result: HTTP执行结果
            context: 接口上下文
            case_id: 用例ID
            system_prompt: 系统提示词（用于生成阶段的）
            db_validation: 数据库验证结果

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

        # 生成缓存key: 包含更多维度以提高命中率
        title = test_case.get('title', '')[:15].replace(' ', '_').replace('测试', '')
        title_key = ''.join(c for c in title if c.isalnum()) if title else 'unknown'
        is_required = context.get('is_required', None)
        is_boundary = context.get('is_boundary', False)
        is_abnormal = context.get('is_abnormal', False)
        attack_type = context.get('attack_type', '')

        # 构建更精确的缓存key
        cache_key = (
            f"{http_result.get('status_code')}_{business_code}_"
            f"{test_case.get('category')}_{title_key}_"
            f"{str(is_required)}_{is_boundary}_{is_abnormal}_{attack_type}"
        )

        # 如果有数据库验证，添加db_validation的hash到缓存key
        # 避免不同数据库状态使用相同的缓存导致错误结果
        if db_validation:
            db_hash = hash((
                db_validation.get('operation', ''),
                db_validation.get('change_type', ''),
                str(db_validation.get('before_state', '')),
                str(db_validation.get('after_state', ''))
            ))
            cache_key = f"{cache_key}_db{db_hash}"

        # 检查缓存 - 命中则直接返回
        if cache_key in self._assertion_cache:
            cached = self._assertion_cache[cache_key].copy()
            cached['cached'] = True  # 标记为缓存命中
            print(f"    断言缓存命中: {cache_key[:50]}...")
            return cached

        # 从context获取HTTP方法，用于构建判断规则
        method = context.get('method', '')
        category = test_case.get('category', '')
        # 从context获取标记，如果context中没有则从category判断
        is_boundary = context.get('is_boundary', False) or category == 'boundary'
        is_abnormal = context.get('is_abnormal', False) or category == 'abnormal'
        is_required = context.get('is_required', None)  # 必填参数标记
        param_name = context.get('param_name', '')  # 被测试的参数名
        attack_type = context.get('attack_type', '')  # 攻击类型（用于异常测试）

        # 构建断言提示词
        assertion_prompt = self._build_assertion_prompt(test_case, http_result, context, is_required, param_name, attack_type, db_validation)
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
                    # 必填参数测试：错误容忍度中等，业务码判断为主
                    rules_hint = "查询接口-必填参数：code≠0表示被拒绝，code=0表示成功，业务码是主要判断依据"
                elif is_required is False:
                    # 可选参数测试：高度容忍
                    rules_hint = "查询接口-可选参数：服务器可成功返回或返回错误，业务码判断为准"
                else:
                    rules_hint = "查询接口：业务码code=0为成功，code≠0为被拒绝"
            elif is_write:
                rules_hint = "增删改接口：业务码code=0为成功，其他值为被拒绝/错误"
            else:
                rules_hint = "根据业务码和消息判断结果"

            # 边界值测试特殊规则 - 高宽容度
            if is_boundary:
                rules_hint += "；边界值测试：服务器拒绝(code≠0)或返回默认值都可接受"

            # 异常测试特殊规则 - 最高宽容度
            if is_abnormal:
                if attack_type in ['SQL注入', 'XSS攻击', 'JSON注入', 'Unicode注入']:
                    rules_hint += f"；安全测试({attack_type})：拒绝、空数据、默认结果都算通过"
                elif attack_type in ['超长字符串', '特殊字符']:
                    rules_hint += f"；输入校验测试({attack_type})：高宽容度，任何非正常业务结果都可接受"
                else:
                    rules_hint += "；异常测试：拒绝、空数据、默认结果都算通过"

            # 构建断言消息：system + 测试用例摘要 + HTTP响应结果
            # 只传递断言需要的核心信息，不包含之前用例生成的对话历史
            # 专门的断言 system prompt
            assertion_system_prompt = """你是一个专业的API测试断言器。
根据测试用例信息、业务响应内容(Business Code/Message)和数据库变化信息综合判断测试结果。

【最高判断优先级：业务码 > 业务消息 > 数据库实际操作】
1. 业务码(code) = 0 → 业务成功
2. 业务码(code) ≠ 0 → 业务失败/拒绝（看message理解原因）
3. 数据库实际操作：写入操作必须有实际变化，查询操作验证返回数据

【HTTP状态码已预处理】
- HTTP 500/502/503/504 等服务端错误已在预处理阶段直接判定失败
- 注意：HTTP 401 未授权错误不直接判失败，由 LLM 根据业务场景判断是否合理
- 当前进入断言的请求HTTP状态码均为正常(200/404等)、业务错误(400等)或未授权(401)
- 除5xx外无需关注HTTP状态码，专注业务码和数据库判断

【核心判断原则】
- 业务码是最终判断依据
- 业务消息(message)用于理解失败原因，不作为失败依据
- 数据库变化是重要参考，写入操作必须有实际变化

【必填参数宽容度规则 - 核心】

1. 必填参数测试 (is_required=true)
   - 宽容度: 极低
   - 期望: code=0 或 HTTP 200（正常业务成功）
   - code≠0 = 失败（除非有明确的业务合理性）
   - 数据库必须有实际变化
   - 例: name必填测试传入空值 → 应该返回明确的业务错误(code≠0)

2. 非必填参数测试 (is_required=false 或 非被测参数)
   - 宽容度: 较高
   - 期望: 灵活，取决于测试类型
   - 服务器可以成功或拒绝，都可接受

3. 边界值测试 (boundary)
   - 期望: code≠0 (被拒绝) 或 使用默认值处理
   - 宽容度: 非常高，任何拒绝结果都通过

4. 异常/安全测试 (abnormal)
   - 期望: code≠0 (被拒绝) 或 返回安全的默认结果
   - 宽容度: 最高级别，任何结果都可通过
   - 除非: 返回正常业务数据才需要怀疑

【数据库判断规则】
- INSERT: 必须有新记录创建
- UPDATE: 指定字段必须有实际变化
- DELETE: 记录必须消失
- SELECT: 验证返回数据的业务逻辑
- 数据库变化与业务码必须一致

请返回JSON格式：
{
    "passed": true/false,
    "reason": "结合必填/非必填参数、业务码、数据库变化的综合判断理由",
    "actual_result": "实际结果描述（业务码、消息、数据关键信息）"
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

            # 缓存结果（内存+持久化双层缓存）
            self._assertion_cache[cache_key] = result.copy()
            _save_assertion_cache(self._assertion_cache)  # 持久化保存
            result['cached'] = False

            # 后处理：对于边界值测试，服务器拒绝无效值应判 PASS
            if is_boundary and not result.get('passed', True):
                response = http_result.get('response', {})
                if isinstance(response, dict):
                    business_code = response.get('code')
                    # 处理HTTP 400格式响应（无code字段，有status字段）
                    if business_code is None:
                        http_status = response.get('status')
                        if http_status and http_status != 200:
                            business_code = http_status
                    # 边界值测试：服务器拒绝无效值（code≠0/200）→ PASS
                    if business_code and business_code not in [0, 200]:
                        result['passed'] = True
                        result['reason'] = f'边界值测试通过：服务器拒绝无效值(业务码={business_code})(后处理修正)'
                        # 添加后处理标记
                        result['post_processed'] = True

            # 后处理：对于 ABN 测试，根据用户需求调整判断结果
            # 规则：如果返回 code=200 + 空列表，视为服务器正确处理了攻击，应判 PASS
            if is_abnormal and not result.get('passed', True):
                response = http_result.get('response', {})
                if isinstance(response, dict):
                    business_code = response.get('code')
                    # 处理HTTP 400格式响应
                    if business_code is None:
                        http_status = response.get('status')
                        if http_status:
                            business_code = http_status
                    business_data = response.get('data')
                    if business_code in [0, 200] and isinstance(business_data, dict):
                        data_list = business_data.get('list', [])
                        data_total = business_data.get('total', 0)
                        if (isinstance(data_list, list) and len(data_list) == 0) or data_total == 0:
                            result['passed'] = True
                            result['reason'] = f'安全测试通过：服务器返回默认结果(空列表)，攻击输入被安全处理(后处理修正)'
                            result['post_processed'] = True

            # ==================== 新增: 响应结构验证 ====================
            # 检查是否需要执行响应结构验证
            validate_structure = context.get('validate_structure', False)
            validate_empty_data = context.get('validate_empty_data', False)

            if validate_structure or validate_empty_data:
                actual_response = http_result.get('response', {})

                if validate_structure and isinstance(actual_response, dict):
                    # 执行响应结构验证
                    expected_schema = context.get('response_schema', {})
                    required_fields = context.get('required_fields', [])

                    struct_result = self.response_analyzer.validate_response_structure(
                        actual_response,
                        expected_schema,
                        required_fields
                    )

                    # 将结构验证结果合并到最终断言结果
                    if not struct_result.get('passed', True):
                        result['passed'] = False
                        result['reason'] = f'响应结构验证失败: {struct_result.get("reason", "")}'
                        result['actual_result'] = struct_result.get('reason', '')

                    # 记录结构验证详情
                    result['structure_validation'] = {
                        'passed': struct_result.get('passed', True),
                        'missing_fields': struct_result.get('missing_fields', []),
                        'type_errors': struct_result.get('type_errors', []),
                        'consistency_issues': struct_result.get('consistency_issues', []),
                        'warnings': struct_result.get('warnings', [])
                    }

                elif validate_empty_data and isinstance(actual_response, dict):
                    # 执行空数据场景验证
                    empty_result = self.response_analyzer.validate_empty_data_response(actual_response)

                    # 将空数据验证结果合并到最终断言结果
                    if not empty_result.get('passed', True):
                        result['passed'] = False
                        result['reason'] = f'空数据场景验证失败: {empty_result.get("reason", "")}'
                        result['actual_result'] = empty_result.get('actual_result', '')

                    # 记录空数据验证详情
                    result['empty_data_validation'] = {
                        'passed': empty_result.get('passed', True),
                        'reason': empty_result.get('reason', ''),
                        'actual_result': empty_result.get('actual_result', '')
                    }

            return result

        except Exception as e:
            # 从请求中提取params作为request_params
            request_params = test_case.get('request', {}).get('params', {})
            return self._simple_assertion(
                http_result,
                request_params=request_params,
                is_boundary=is_boundary,
                is_abnormal=is_abnormal,
                is_required=is_required,
                category=category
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
        attack_type: str = '',
        db_validation: Dict[str, Any] = None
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

            # 如果没有业务码但有HTTP状态码，说明是HTTP层错误（如400 Bad Request）
            # HTTP 400 对于参数类型错误/请求格式错误是合理的拒绝
            if business_code is None and actual_response.get('status'):
                business_code = actual_response.get('status')
                # 从 HTTP 400 响应中提取错误信息作为 message
                if not business_message:
                    business_message = actual_response.get('error', 'HTTP请求错误')
        elif isinstance(actual_response, str):
            try:
                parsed = json.loads(actual_response)
                if isinstance(parsed, dict):
                    business_code = parsed.get('code')
                    business_message = parsed.get('message', '')
                    business_data = parsed.get('data')
                    response_structure = list(parsed.keys()) if parsed else []

                    # HTTP 层错误处理
                    if business_code is None and parsed.get('status'):
                        business_code = parsed.get('status')
                        if not business_message:
                            business_message = parsed.get('error', 'HTTP请求错误')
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

        # 业务码语义分析 - 通用化处理
        code_semantic = ""
        if business_code in [0, 200]:
            code_semantic = "✓ 业务成功：code=0或200表示请求被成功处理"
        elif business_code == 400:
            code_semantic = "✗ HTTP 400 Bad Request：请求格式错误或参数类型不匹配（服务器正确拒绝无效输入）"
        elif business_code == 401:
            code_semantic = "✗ 未授权：需要登录或Token无效"
        elif business_code == 403:
            code_semantic = "✗ 权限不足：无权限执行此操作"
        elif business_code == 404:
            code_semantic = "✗ 资源不存在：指定的数据不存在"
        elif business_code == 500:
            code_semantic = "✗ 服务器错误：内部处理异常"
        elif business_code is not None and 40000 <= business_code <= 49999:
            code_semantic = f"✗ 业务参数错误：code={business_code}，请求参数不合法"
        elif business_code is not None and 40000 <= business_code <= 40999:
            code_semantic = f"✗ 业务错误：code={business_code}，业务逻辑校验失败"
        elif business_code is not None and business_code > 40000:
            code_semantic = f"✗ 业务错误：code={business_code}，需结合message判断具体原因"
        elif business_code is not None:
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

        # 数据库验证信息 - 详细展示数据库变化
        db_info = ""
        db_error = ""
        if db_validation:
            operation = db_validation.get('operation', 'unknown')
            change_type = db_validation.get('change_type', 'unknown')
            before_state = db_validation.get('before_state')
            after_state = db_validation.get('after_state')
            comparison = db_validation.get('comparison', {})
            db_success = db_validation.get('success', False)
            db_message = db_validation.get('message', '')

            # 构建详细的数据库状态描述
            before_fields = ""
            after_fields = ""
            if before_state:
                # 提取关键字段（排除内部字段）
                display_fields = {k: v for k, v in before_state.items() if k not in ['_row', '_cursor']}
                before_fields = json.dumps(display_fields, ensure_ascii=False, default=str)[:200]
            if after_state:
                display_fields = {k: v for k, v in after_state.items() if k not in ['_row', '_cursor']}
                after_fields = json.dumps(display_fields, ensure_ascii=False, default=str)[:200]

            # 根据操作类型生成不同的验证要点
            if operation == 'insert':
                db_check_point = "INSERT验证要点：执行前无记录 → 执行后有新记录，数据正确插入"
                success_criteria = "通过条件：code=0/200 且 数据库有新记录(id存在)"
                failure_criteria = "失败条件：code=0/200 但 数据库无变化，或 code≠0/200 但 数据库有记录"
            elif operation == 'update':
                changed_fields = comparison.get('changed_fields', {})
                db_check_point = f"UPDATE验证要点：执行前后记录存在，字段变化: {list(changed_fields.keys())}"
                success_criteria = "通过条件：code=0/200 且 指定字段值正确更新"
                failure_criteria = "失败条件：code=0/200 但 指定字段值未更新，或 code≠0/200 但 数据库已变化"
            elif operation == 'delete':
                db_check_point = "DELETE验证要点：执行前有记录 → 执行后无记录，数据已删除"
                success_criteria = "通过条件：code=0/200 且 数据库记录已消失"
                failure_criteria = "失败条件：code=0/200 但 记录仍存在，或 code≠0/200 但 记录已删除"
            else:
                db_check_point = f"操作类型: {operation}"
                success_criteria = "根据操作类型判断"
                failure_criteria = "根据操作类型判断"

            db_info = f"""
【数据库变化验证 - 核心参考】
{db_check_point}

执行前状态: {before_fields if before_fields else '无记录'}
执行后状态: {after_fields if after_fields else '无记录'}
变化类型: {change_type}

成功标准: {success_criteria}
失败标准: {failure_criteria}

验证结果: {'✓ 数据变化符合预期' if db_success else '✗ 数据变化异常'}

【断言综合判断规则】
1. HTTP响应与数据库变化必须一致：
   - code=0/200 + 数据库变化符合预期 → PASS
   - code≠0/200 + 数据库无变化 → PASS（服务器正确拒绝）
   - code=0/200 + 数据库无变化 → FAIL（请求成功但数据未处理）
   - code≠0/200 + 数据库有变化 → FAIL（服务器拒绝但数据已变化，数据不一致）

2. 优先使用数据库变化作为最终判断依据，HTTP响应码仅作参考
3. 结合 test_scenario 和 tolerance_level 做出最终判断
"""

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
{db_info}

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
6. 【数据库验证】如果有数据库变化验证：
   - 必须优先检查数据库变化是否与HTTP响应一致
   - code=0/200 + 数据库变化符合预期 → PASS
   - code=0/200 + 数据库无变化 → FAIL（数据未处理）
   - code≠0/200 + 数据库无变化 → PASS（正确拒绝）
   - code≠0/200 + 数据库有变化 → FAIL（数据不一致）
7. 最终判断：结合code语义、message含义、数据库变化、test_scenario和tolerance_level综合判断"""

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
        is_required: bool = None,
        category: str = ''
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
        # 从category补充判断标记
        is_boundary = is_boundary or category == 'boundary'
        is_abnormal = is_abnormal or category == 'abnormal'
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
            # 处理HTTP 400/500等错误响应格式（无code字段，有status字段）
            if business_code is None:
                http_status = response.get('status')
                if http_status and http_status != 200:
                    # HTTP状态码非200时，将HTTP状态码作为业务码处理
                    business_code = http_status
                    business_message = response.get('error', response.get('message', f'HTTP {http_status}'))
        elif isinstance(response, str):
            try:
                parsed = json.loads(response)
                if isinstance(parsed, dict):
                    business_code = parsed.get('code')
                    business_message = parsed.get('message', '')
                    business_data = parsed.get('data')
                    # 处理HTTP错误响应格式
                    if business_code is None:
                        http_status = parsed.get('status')
                        if http_status and http_status != 200:
                            business_code = http_status
                            business_message = parsed.get('error', f'HTTP {http_status}')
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
        entry: Dict[str, Any],
        db_validation: Dict[str, Any] = None
    ) -> Dict[str, Any]:
        """构建测试结果"""
        # 优先使用修复后的request（包含正确的URL）
        request = http_result.get('request') if http_result.get('request') else test_case.get('request', {})

        # 根据测试类型确定预期状态码
        category = test_case.get('category', '')
        if category in ['valid_eq', 'normal', 'valid']:
            expected_status = 200
        elif category in ['invalid_eq', 'boundary', 'abnormal', 'missing_required', 'invalid']:
            expected_status = 400
        else:
            expected_status = 200  # 默认期望成功

        return {
            'case_id': test_case.get('case_id', entry.get('case_id', '')),
            'title': test_case.get('title', entry.get('title', '')),
            'category': category,
            'description': entry.get('description', ''),
            'request': request,
            'expected': {
                'status_code': expected_status,
                'response': {'code': 0, 'message': 'success'}
            },
            'http_result': {
                'status_code': http_result.get('status_code'),
                'response': http_result.get('response'),
                'elapsed_ms': http_result.get('elapsed_ms', 0),
                'success': http_result.get('success', False)
            },
            'assertion': assertion,
            'db_validation': db_validation,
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

        # Debug: Print the age value being saved
        body = test_case.get('request', {}).get('body', {})
        print(f"      DEBUG: _save_test_case: case_id={case_id}, age={body.get('age')}, gender={body.get('gender')}, relationship={body.get('relationship')}")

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

        # 添加 expected 字段（根据测试类型确定预期状态码）
        category = test_case.get('category', '')
        if category in ['valid_eq', 'normal', 'valid']:
            expected_status = 200
        elif category in ['invalid_eq', 'boundary', 'abnormal', 'missing_required', 'invalid']:
            expected_status = 400
        else:
            expected_status = 200

        test_case_with_expected = dict(test_case)
        test_case_with_expected['expected'] = {
            'status_code': expected_status,
            'response': {'code': 0, 'message': 'success'}
        }

        # 检查是否已存在相同 case_id，存在则替换，不存在则追加
        result_case_id = test_case_with_expected.get('case_id', '')
        filtered = [r for r in existing if r.get('case_id', '') != result_case_id]
        filtered.append(test_case_with_expected)

        # 写入文件
        with open(output_file, 'w', encoding='utf-8') as f:
            json.dump(filtered, f, ensure_ascii=False, indent=2)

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

        # 检查是否已存在相同 case_id，存在则替换，不存在则追加
        result_case_id = result.get('case_id', '')
        filtered = [r for r in existing if r.get('case_id', '') != result_case_id]
        filtered.append(result)

        # 写入文件
        with open(output_file, 'w', encoding='utf-8') as f:
            json.dump(filtered, f, ensure_ascii=False, indent=2)

        return output_file

    def _save_all_results(
        self,
        results: List[Dict[str, Any]],
        interface_summary: str
    ) -> Path:
        """保存所有测试结果到文件（一次性保存，避免并发写入问题）"""
        # 清理文件名
        safe_name = re.sub(r'[^\w\u4e00-\u9fff]', '', interface_summary)
        safe_name = safe_name.replace(' ', '') if safe_name else 'unknown'

        output_file = self.results_dir / f"results_{safe_name}.json"

        # 过滤掉 None 结果
        valid_results = [r for r in results if r is not None]

        # 打印调试信息
        print(f"  [DEBUG] 准备保存 {len(valid_results)} 条结果")
        if valid_results:
            first_result = valid_results[0]
            db_val = first_result.get('db_validation')
            print(f"  [DEBUG] db_validation after_state: {db_val.get('after_state') if db_val else 'None'}")

        # 写入文件（一次性写入）
        try:
            # 定义 JSON 编码器以处理 datetime 和其他特殊类型
            def json_encoder(obj):
                from datetime import datetime, date
                from decimal import Decimal
                if isinstance(obj, datetime):
                    return obj.strftime('%Y-%m-%d %H:%M:%S')
                elif isinstance(obj, date):
                    return obj.strftime('%Y-%m-%d')
                elif isinstance(obj, Decimal):
                    return str(obj)
                raise TypeError(f"Object of type {type(obj)} is not JSON serializable")

            json_content = json.dumps(valid_results, ensure_ascii=False, indent=2, default=json_encoder)
            print(f"  [DEBUG] JSON内容长度: {len(json_content)}")
            with open(output_file, 'w', encoding='utf-8') as f:
                f.write(json_content)
            print(f"    结果已保存: {output_file}")
        except Exception as e:
            print(f"    保存结果异常: {e}")
            import traceback
            traceback.print_exc()

        return output_file
