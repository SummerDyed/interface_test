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
import pickle
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
import os

from src.llm_client import LLMClient
from src.nodes.http_executor import HTTPExecutor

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
        entry_context = entry.get('context', {})
        context = entry.get('context', {})

        print(f"  处理用例: {case_id} - {title}")
        print(f"    描述: {description}")

        # ===== 步骤1: LLM生成测试用例（开启会话）=====
        # 每个用例独立会话，生成和断言在同一会话中复用上下文
        system_prompt = """你是一个专业的API测试用例生成器。根据测试要求设计和业务场景设计完整的测试用例JSON。

【核心要求】
1. 生成真实的测试数据：所有参数值必须是符合业务逻辑的、真实可用的数据
2. 禁止使用占位符：不允许使用 `<xxx_测试值>`、`xxx_default_value` 等占位符
3. 禁止硬编码值：不要使用 `test`、`demo`、`123` 等无意义的硬编码值

【参数值生成规范】
1. 字符串参数：根据参数含义生成有意义的真实文本
2. 数值参数：使用合理的业务数值
3. 布尔参数：true/false
4. 对象/数组参数：使用真实的JSON结构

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

【重要】边界值必须是与参数声明类型不一致的值：
- age=29（整数）→ 有效值 → VEL
- gender=0（整数）→ 有效值 → VEL
- 边界值测试应使用类型错误值，如age=29.5（浮点）、age="30"（字符串）、name=超长字符串等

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

        test_case = self._generate_case(prompt, case_id, system_prompt, entry_context)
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

        n = len(entries)
        print(f"\n三阶段异步并行执行 {n} 个用例...")

        # 预定义system_prompt（所有用例复用同一个）
        system_prompt = """你是一个专业的API测试用例生成器。根据测试要求设计和业务场景设计完整的测试用例JSON。

【核心要求】
1. 生成真实的测试数据：所有参数值必须是符合业务逻辑的、真实可用的数据
2. 禁止使用占位符：不允许使用 `<xxx_测试值>`、`xxx_default_value` 等占位符
3. 禁止硬编码值：不要使用 `test`、`demo`、`123` 等无意义的硬编码值

【参数值生成规范】
1. 字符串参数：根据参数含义生成有意义的真实文本
2. 数值参数：使用合理的业务数值
3. 布尔参数：true/false
4. 对象/数组参数：使用真实的JSON结构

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

【重要】边界值必须是与参数声明类型不一致的值：
- age=29（整数）→ 有效值 → VEL
- gender=0（整数）→ 有效值 → VEL
- 边界值测试应使用类型错误值，如age=29.5（浮点）、age="30"（字符串）、name=超长字符串等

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
                entry_context = entry.get('context', {})
                test_case = self._generate_case(prompt, case_id, system_prompt, entry_context)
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
                # 补全缺失的必填字段
                prompt = entries[i].get('prompt', '')
                entry_context = entries[i].get('context', {})
                test_cases[i] = self._complete_required_fields(test_cases[i], prompt, entry_context)

                case_id = entries[i].get('case_id', f'_{i}')
                self._save_test_case(test_cases[i], interface_summary, case_id)
                print(f"    [{i+1}/{n}] 已保存: cases_{interface_summary}_{case_id}.json")

        # ==================== 阶段2：并发执行HTTP请求 ====================
        print(f"  [阶段2/3] 并发执行 {n} 个HTTP请求...")
        http_results = [None] * n

        def execute_single(idx: int, test_case: Dict):
            """执行单个HTTP请求"""
            try:
                if not test_case:
                    return idx, None
                http_result = self._execute_request(test_case, file_path)
                return idx, http_result
            except Exception as e:
                print(f"    执行异常: {e}")
                return idx, None

        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = [executor.submit(execute_single, i, test_cases[i]) for i in range(n)]
            for future in as_completed(futures):
                idx, http_result = future.result()
                http_results[idx] = http_result
                if http_result:
                    status = http_result.get('status_code')
                    elapsed = http_result.get('elapsed_ms', 0)
                    print(f"    [{idx+1}/{n}] {entries[idx].get('case_id')}: HTTP {status} ({elapsed}ms)")
                else:
                    print(f"    [{idx+1}/{n}] {entries[idx].get('case_id')}: 执行失败")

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
                assertion = self._assert(test_case, http_result, context, case_id, system_prompt)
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
                results[i] = {
                    'case_id': test_case.get('case_id', entries[i].get('case_id', '')),
                    'title': test_case.get('title', entries[i].get('title', '')),
                    'category': test_case.get('category', ''),
                    'description': entries[i].get('description', ''),
                    'request': request,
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
                    'executed_at': datetime.now(timezone.utc).isoformat() + 'Z'
                }

            # 保存到文件
            try:
                self._save_result(results[i], interface_summary, entries[i].get('case_id', f'_{i}'))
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
        entry_context: Dict[str, Any] = None
    ) -> Optional[Dict[str, Any]]:
        """调用LLM生成测试用例（支持失败重试和降级方案）

        策略：
        1. 首先尝试LLM生成测试用例
        2. 如果LLM返回空/解析失败，从prompt中提取作为降级方案
        3. 如果降级方案也失败，重新开启新对话重试
        4. 最终失败才返回None

        Args:
            prompt: 用例要求提示词
            case_id: 用例ID
            system_prompt: 系统提示词

        Returns:
            测试用例字典，失败返回None
        """
        max_retries = 2  # LLM重试次数
        fallback_tried = False  # 标记是否尝试过降级方案

        for attempt in range(max_retries + 1):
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
                    test_case = self._complete_required_fields(test_case, prompt, entry_context)
                    if attempt > 0:
                        print(f"    重试成功: {test_case.get('title', case_id)}")
                    return test_case

                # LLM返回空结果，尝试降级方案
                print(f"    LLM第{attempt + 1}次尝试返回空结果，尝试从prompt提取...")
                fallback_case = self._extract_case_from_prompt(prompt, case_id, entry_context)
                if fallback_case:
                    return fallback_case

                # 降级方案也失败，如果还有重试机会则重新开启对话
                if attempt < max_retries:
                    print(f"    降级方案失败，重新开启对话进行第{attempt + 2}次尝试...")
                    continue

                # 所有尝试都失败
                print(f"    错误: 生成测试用例失败，已尝试所有策略")
                return None

            except json.JSONDecodeError as e:
                print(f"    JSON解析错误: {e}")

                # 检查内容是否为空或太短
                if not json_content or len(json_content.strip()) < 10:
                    print(f"    LLM返回内容为空或过短，尝试从prompt提取...")
                    fallback_case = self._extract_case_from_prompt(prompt, case_id, entry_context)
                    if fallback_case:
                        return fallback_case

                    # 降级方案也失败，如果还有重试机会则重新开启对话
                    if attempt < max_retries:
                        print(f"    降级方案失败，重新开启对话进行第{attempt + 2}次尝试...")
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
                            test_case = self._complete_required_fields(test_case, prompt, entry_context)
                            print(f"    修复成功: {test_case.get('title', case_id)}")
                            return test_case
                    except:
                        pass

                    # 修复失败，尝试降级方案
                    print(f"    修复失败，尝试从prompt提取...")
                    fallback_case = self._extract_case_from_prompt(prompt, case_id, entry_context)
                    if fallback_case:
                        return fallback_case

                    # 降级方案也失败，如果还有重试机会则重新开启对话
                    if attempt < max_retries:
                        print(f"    降级方案失败，重新开启对话进行第{attempt + 2}次尝试...")
                        continue

                return None

            except Exception as e:
                print(f"    生成测试用例异常: {e}")

                # 尝试降级方案
                print(f"    异常处理中，尝试从prompt提取...")
                fallback_case = self._extract_case_from_prompt(prompt, case_id, entry_context)
                if fallback_case:
                    return fallback_case

                if attempt < max_retries:
                    print(f"    异常处理完成，重新开启对话进行第{attempt + 2}次尝试...")
                    continue

                return None

    def _extract_case_from_prompt(self, prompt: str, case_id: str, entry_context: Dict[str, Any] = None) -> Optional[Dict[str, Any]]:
        """从prompt中提取测试用例（当LLM返回空内容时的降级方案）

        prompt中包含了测试用例的完整JSON模板，直接提取返回

        Args:
            prompt: 包含测试用例模板的prompt
            case_id: 用例ID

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
                                test_case = self._complete_required_fields(test_case, prompt, entry_context)
                                print(f"    从prompt提取成功: {test_case.get('title', case_id)}")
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
                            test_case = self._complete_required_fields(test_case, prompt, entry_context)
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
                                test_case = self._complete_required_fields(test_case, prompt, entry_context)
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

    def _complete_required_fields(self, test_case: Dict, prompt: str, entry_context: Dict[str, Any] = None) -> Dict[str, Any]:
        """补全测试用例中缺失的必填字段

        从prompt中提取完整的请求体示例，然后补全到测试用例中

        Args:
            test_case: 生成的测试用例
            prompt: 原始prompt（包含完整请求体示例）
            entry_context: 条目上下文（包含参数定义和默认值信息）

        Returns:
            补全后的测试用例
        """
        import re
        import json as json_module

        request = test_case.get('request', {})
        body = request.get('body', {})

        # 从prompt中提取完整的请求体JSON示例
        # 使用更健壮的方法：查找 "body":{...} 模式
        body_json_pattern = r'"body":\s*(\{[^}]*(?:\{[^}]*\}[^}]*)*\})'
        matches = re.findall(body_json_pattern, prompt)

        if matches:
            for match in reversed(matches):
                try:
                    # 修复 JSON（添加缺失的引号等）
                    fixed_json = self._fix_unquoted_keys(match)
                    # 解析 JSON
                    full_body = json_module.loads(fixed_json)
                    if isinstance(full_body, dict):
                        # 补全缺失的字段并替换占位符
                        for key, value in full_body.items():
                            original_value = body.get(key)
                            # 如果原值不存在或是占位符，则使用完整body中的值
                            if key not in body or self._is_placeholder(str(original_value)):
                                body[key] = value
                                if key not in request.get('body', {}):
                                    print(f"      补全字段: {key} = {value}")
                            else:
                                # 原值存在但可能是占位符，需要替换
                                body[key] = self._replace_placeholders(str(original_value), key, entry_context)
                        # 更新body
                        request['body'] = body
                        test_case['request'] = request
                        break
                except Exception as e:
                    continue

        # 再次检查body中的所有值，替换任何剩余的占位符
        for key in list(body.keys()):
            value = body[key]
            if self._is_placeholder(str(value)):
                new_value = self._replace_placeholders(str(value), key, entry_context)
                if new_value != value:
                    body[key] = new_value
                    print(f"      替换占位符: {key} = {new_value}")

        request['body'] = body
        test_case['request'] = request
        return test_case

    def _is_placeholder(self, value: str) -> bool:
        """检查值是否是占位符"""
        import re
        placeholder_patterns = [
            r'^<.*_有效值>$',           # <integer_有效值>, <string_有效值>
            r'^<.*_测试值>$',           # <content_测试值>
            r'^<.*>$',                  # 其他 <xxx>
        ]
        for pattern in placeholder_patterns:
            if re.match(pattern, str(value)):
                return True
        return False

    def _replace_placeholders(self, value: str, param_name: str, interface_context: Dict[str, Any] = None) -> str:
        """替换值中的占位符为合理默认值

        Args:
            value: 要替换的值
            param_name: 参数名
            interface_context: 接口上下文（包含参数定义和默认值信息）
        """
        import re
        placeholder_patterns = [
            r'^<.*_有效值>$',           # <integer_有效值>, <string_有效值>
            r'^<.*_测试值>$',           # <content_测试值>
            r'^<.*>$',                  # 其他 <xxx>
        ]
        for pattern in placeholder_patterns:
            if re.match(pattern, str(value)):
                # 首先尝试从接口上下文中获取默认值
                if interface_context:
                    parameters = interface_context.get('request_parameters', [])
                    for param in parameters:
                        if param.get('name') == param_name:
                            # 如果有default字段，使用default值
                            if 'default' in param:
                                return param['default']
                            # 如果是可选参数但没有default，根据参数类型生成合理默认值
                            param_type = param.get('type', 'string')
                            if param_type == 'integer' or param_type == 'number':
                                return 1
                            elif param_type == 'boolean':
                                return True
                            else:
                                return f'{param_name}_default_value'

                # 如果没有接口上下文，根据参数名生成合理的默认值
                if 'type' in param_name.lower():
                    return 1
                elif 'id' in param_name.lower():
                    return 1
                elif 'time' in param_name.lower():
                    return '2024-01-01T00:00:00Z'
                elif 'date' in param_name.lower():
                    return '2024-01-01'
                else:
                    return f'{param_name}_default_value'
        return value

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

            # 自动添加 Authorization header（仅当需要认证时）
            case_id = test_case.get('case_id', '')
            title = test_case.get('title', '')
            description = test_case.get('description', '')

            # 检查是否是无认证用例：如果case_id以NOR_NOAUTH_开头或description中包含"无认证"
            is_no_auth_case = (
                case_id.startswith('NOR_NOAUTH_') or
                '无认证' in description or
                '无Authorization' in description or
                '不带Authorization' in description
            )

            if 'Authorization' not in request_data.get('headers', {}) and not is_no_auth_case:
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
根据测试用例信息、服务器实际响应和业务场景综合判断测试结果。

【判断优先级】（从高到低）
1. 响应数据(data)：核心判断依据——检查返回数据的结构、字段值、列表内容是否符合业务逻辑
2. 业务消息(message)：辅助判断——错误消息是否明确、有意义
3. 业务状态码(code)：参考依据——0/200=成功，其他=失败/错误，但需结合返回数据综合判断
4. HTTP状态码：仅作连通性参考——200=网络正常，其他=网络问题

【判断规则】
- 有效输入：期望data符合业务逻辑（如列表非空、字段值正确等）
- 无效输入：期望message包含有意义的错误描述，code≠0/200
- 边界值测试：期望服务器拒绝无效值=**PASS**；使用默认值或接受都需根据业务逻辑判断
- 安全攻击：期望被拒绝（code≠0/200）或返回安全的默认结果

【重要】不要严格按照用例的预期结果判断。应该根据：
1. 响应数据的业务含义和结构
2. 业务消息的语义
3. 测试场景的业务逻辑
综合判断测试是否达到预期效果。允许服务器使用合理的默认值处理。

【边界值测试判断标准】
- 发送超出有效范围的参数值（如超长字符串、超出范围的数字）
- 服务器返回错误（code≠0/200）→ **PASS**（正确拒绝了无效值）
- 服务器返回成功（code=0/200）且使用默认值 → **PASS**（正确使用了默认值）
- 服务器返回成功（code=0/200）且接受了无效值 → **FAIL**（不应接受无效值）

请返回JSON格式：
{
    "passed": true/false,
    "reason": "结合业务场景和实际响应的判断理由",
    "actual_result": "实际结果描述（包含关键业务信息）"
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

        # 业务码语义分析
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
