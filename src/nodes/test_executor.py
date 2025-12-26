"""
测试执行器模块

并行执行测试用例，汇总测试结果并生成报告。
"""

import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

from src.nodes.http_executor import HTTPExecutor
from src.nodes.response_analyzer import ResponseAnalyzer


class TestExecutor:
    """测试执行器

    负责读取测试用例、并行执行测试、调用 LLM 分析结果并生成测试报告。

    Attributes:
        config: 配置字典
        llm_client: LLM 客户端实例
        http_executor: HTTP 请求执行器
        response_analyzer: LLM 响应分析器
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
        self.http_executor = HTTPExecutor(config)
        self.response_analyzer = ResponseAnalyzer(config, llm_client)
        self.results_dir = Path("test_results")
        self.timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")

    def run(self, combined_data: Dict[str, Any]) -> Dict[str, Any]:
        """执行测试用例

        Args:
            combined_data: 合并后的测试用例数据

        Returns:
            测试结果，包含 results 和 summary
        """
        print("开始测试执行...")

        # 确保结果目录存在
        self.results_dir.mkdir(parents=True, exist_ok=True)

        # 获取测试用例
        test_cases = combined_data.get('test_cases', [])
        if not test_cases:
            print("警告: 测试用例为空")
            return self._empty_result()

        print(f"测试用例总数: {len(test_cases)}")

        # 并行执行测试
        results = self._execute_parallel(test_cases)

        # 生成摘要
        summary = self._generate_summary(results, len(test_cases))

        # 组装结果
        output_data = {
            'results': results,
            'summary': summary,
            'generated_at': datetime.utcnow().isoformat(),
            'test_cases_file': combined_data.get('source_file', 'combined.json'),
            'timestamp': self.timestamp,
        }

        # 保存结果
        self._save_results(output_data)

        # 打印摘要
        self._print_summary(summary)

        return output_data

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
                    symbol = '✓' if result['passed'] else '✗'
                    print(f"  [{symbol}] {case_id}")
                except Exception as e:
                    print(f"  [✗] {case_id} - 执行异常: {e}")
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

        Args:
            test_case: 测试用例

        Returns:
            用例执行结果
        """
        case_id = test_case.get('case_id', 'Unknown')
        test_steps = test_case.get('test_steps', [])

        step_results = []
        all_passed = True
        first_failure_reason = None

        for step in test_steps:
            # 执行 HTTP 请求
            try:
                execution_result = self.http_executor.execute_request(step)
            except Exception as e:
                execution_result = {
                    'success': False,
                    'error': f"HTTP 请求异常: {str(e)}",
                    'status_code': None,
                    'body': None,
                    'duration_ms': 0,
                }

            # 调用 LLM 分析响应
            if execution_result.get('success', False):
                analysis = self.response_analyzer.analyze(test_case, execution_result)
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

        return {
            'case_id': case_id,
            'title': test_case.get('title', ''),
            'passed': all_passed,
            'failure_reason': first_failure_reason,
            'step_results': step_results,
            'executed_at': datetime.utcnow().isoformat(),
        }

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
        # 保存带时间戳的版本
        output_file = self.results_dir / f"results_{self.timestamp}.json"
        with open(output_file, 'w', encoding='utf-8') as f:
            json.dump(output_data, f, ensure_ascii=False, indent=2)
        print(f"测试结果已保存: {output_file}")

        # 保存 latest.json（总是最新）
        latest_file = self.results_dir / "results.json"
        with open(latest_file, 'w', encoding='utf-8') as f:
            json.dump(output_data, f, ensure_ascii=False, indent=2)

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
