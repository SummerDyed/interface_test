#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""重试失败的测试用例"""

import json
import sys
from pathlib import Path
from src.nodes.http_executor import HTTPExecutor
from src.nodes.db_validator import DBValidator
from src.nodes.response_analyzer import ResponseAnalyzer
from src.llm_client import LLMClient
from src.config_loader import ConfigLoader
import traceback

def retry_failed_cases():
    """重试所有失败的用例并更新结果"""
    results_dir = Path('test_results')
    config = ConfigLoader()

    # 收集失败的用例
    failed_by_interface = {}

    for result_file in results_dir.glob('results_*.json'):
        with open(result_file, 'r', encoding='utf-8') as f:
            results = json.load(f)

        interface_name = result_file.name.replace('results_', '').replace('.json', '')

        for i, case in enumerate(results):
            if not case.get('assertion', {}).get('passed', True):
                case_id = case.get('case_id', '')
                if interface_name not in failed_by_interface:
                    failed_by_interface[interface_name] = []
                failed_by_interface[interface_name].append({
                    'index': i,
                    'case_id': case_id,
                    'case': case
                })

    total_failed = sum(len(cases) for cases in failed_by_interface.values())
    print(f"Total failed cases to retry: {total_failed}")

    # 初始化组件
    llm_client = LLMClient(config)
    http_executor = HTTPExecutor(config)
    db_validator = DBValidator(config)
    response_analyzer = ResponseAnalyzer(config, llm_client)

    # 统计
    retry_passed = 0
    retry_failed = 0

    for interface_name, failed_cases in failed_by_interface.items():
        print(f"\n{'='*60}")
        print(f"Retry interface: {interface_name} ({len(failed_cases)} cases)")
        print(f"{'='*60}")

        result_file = results_dir / f'results_{interface_name}.json'
        with open(result_file, 'r', encoding='utf-8') as f:
            all_results = json.load(f)

        for fail_info in failed_cases:
            idx = fail_info['index']
            case_id = fail_info['case_id']
            case = fail_info['case']

            print(f"\n  [{case_id}] {case.get('title', '')[:50]}")

            try:
                request = case.get('request', {})
                expected = case.get('expected', {})

                # 重新执行HTTP请求
                request = case.get('request', {})
                expected = case.get('expected', {})

                # 构建测试步骤格式
                test_step = {
                    'method': request.get('method', 'GET'),
                    'url': request.get('url', ''),
                    'headers': request.get('headers', {}),
                    'params': request.get('params', {}),
                    'body': request.get('body', {})
                }

                # 清理headers中的敏感信息用于日志
                log_headers = {k: v[:20]+'...' if len(v) > 20 else v
                              for k, v in request.get('headers', {}).items() if k != 'Authorization'}
                print(f"    Request: {test_step['method']} {test_step['url'][:80]}...")
                print(f"    Params: {str(test_step.get('params', {}))[:80]}...")

                http_result = http_executor.execute_request(test_step, doc_path='')
                print(f"    Response: status={http_result.get('status_code')}")

                # 使用现有的数据库验证结果和API数据
                db_validation = case.get('db_validation', {})
                api_data = {
                    'category': case.get('category', ''),
                    'description': case.get('description', '')
                }

                # 重新分析响应
                case_info = {
                    'case_id': case.get('case_id', ''),
                    'title': case.get('title', ''),
                    'category': case.get('category', '')
                }
                analysis_result = response_analyzer.analyze(
                    case_info,
                    http_result,
                    api_data,
                    db_validation
                )

                # 更新结果
                case['http_result'] = http_result
                case['db_validation'] = db_validation
                case['assertion'] = analysis_result
                case['executed_at'] = datetime.now().isoformat() + 'Z'

                # 检查是否通过
                if analysis_result.get('passed', False):
                    print(f"    [PASS] After retry!")
                    retry_passed += 1
                else:
                    print(f"    [FAIL] Still failed: {analysis_result.get('reason', '')[:80]}...")
                    retry_failed += 1

            except Exception as e:
                print(f"    [ERROR] {str(e)[:80]}")
                case['assertion'] = {
                    'passed': False,
                    'reason': f'Retry error: {str(e)}',
                    'cached': False
                }
                retry_failed += 1

        # 保存更新后的结果
        with open(result_file, 'w', encoding='utf-8') as f:
            json.dump(all_results, f, ensure_ascii=False, indent=2)
        print(f"\n  Updated: {result_file.name}")

    print(f"\n{'='*60}")
    print(f"Retry Summary:")
    print(f"  Total failed: {total_failed}")
    print(f"  Now passed: {retry_passed}")
    print(f"  Still failed: {retry_failed}")
    print(f"{'='*60}")

if __name__ == '__main__':
    from datetime import datetime
    retry_failed_cases()
