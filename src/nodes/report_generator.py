"""
报告生成器模块

调用 Allure 命令生成 HTML 报告，支持优雅降级为简单 HTML 报告。
"""

import html
import json
import shutil
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.nodes.allure_converter import AllureConverter


def _escape_html(text: Any) -> str:
    """转义HTML特殊字符，防止XSS攻击

    Args:
        text: 任意值，会被转换为字符串

    Returns:
        转义后的字符串
    """
    if text is None:
        return ""
    return html.escape(str(text), quote=True)


def _format_response_with_array_details(data: Any) -> str:
    """格式化响应体

    直接返回JSON格式化结果，不添加额外注释。处理字符串或字典类型。

    Args:
        data: JSON字符串或字典

    Returns:
        格式化后的字符串（已转义HTML）
    """
    try:
        # 如果已经是字典，直接使用
        if isinstance(data, dict):
            formatted = json.dumps(data, indent=2, ensure_ascii=False)
        else:
            # 如果是字符串，尝试解析为JSON
            parsed = json.loads(data)
            if not isinstance(parsed, dict):
                formatted = json.dumps(parsed, indent=2, ensure_ascii=False)
            else:
                formatted = json.dumps(parsed, indent=2, ensure_ascii=False)
        return html.escape(formatted, quote=True)
    except:
        # 如果解析失败，直接转义
        return html.escape(str(data), quote=True)


class ReportGenerator:
    """Allure 报告生成器

    负责生成测试报告，支持 Allure 和简单 HTML 两种格式。

    Attributes:
        results_dir: 测试结果目录
        reports_dir: 报告输出目录
        converter: Allure XML 转换器
        default_token: 默认认证 token
    """

    def _calculate_summary(self, results: List[Dict]) -> Dict[str, Any]:
        """计算测试结果摘要

        Args:
            results: 测试结果列表

        Returns:
            包含 total, passed, failed, pass_rate 的字典
        """
        total = len(results)
        passed = sum(1 for r in results if r.get('assertion', {}).get('passed', False))
        failed = total - passed
        pass_rate = round(passed / total * 100, 2) if total > 0 else 0
        return {
            'total': total,
            'passed': passed,
            'failed': failed,
            'pass_rate': pass_rate
        }

    def __init__(
        self,
        results_dir: str = "test_results",
        reports_dir: str = "test_reports",
        default_token: str = None
    ) -> None:
        """初始化报告生成器

        Args:
            results_dir: 测试结果目录
            reports_dir: 报告输出目录
            default_token: 默认认证 token（从配置文件读取）
        """
        self.results_dir = Path(results_dir)
        self.reports_dir = Path(reports_dir)
        self.converter = AllureConverter()
        self.default_token = default_token

    def run(self, test_results: Dict[str, Any] = None, timestamp: str = None) -> None:
        """生成测试报告

        Args:
            test_results: 测试结果数据（可选，如果不传则从结果目录读取）
            timestamp: 时间戳（可选，如果不传则使用当前时间）
        """
        print("开始生成测试报告...")

        # 确保结果目录存在
        self.results_dir.mkdir(parents=True, exist_ok=True)

        # 使用传入的时间戳或生成新的
        if timestamp is None:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        report_output_dir = self.reports_dir / f"report_{timestamp}"

        # 如果传入的是列表（新格式：test_case_generator 返回的结果列表）
        if test_results and isinstance(test_results, list):
            # 新格式：直接使用传入的结果列表生成报告
            self._generate_from_results_list(test_results, report_output_dir, timestamp)
            return

        # 获取所有结果文件
        result_files = list(self.results_dir.glob("results_*.json"))

        if result_files and len(result_files) > 1:
            # 多个结果文件：收集所有数据到单个报告
            print(f"发现 {len(result_files)} 个结果文件，生成统一报告")
            all_results = []
            total_summary = {'total': 0, 'passed': 0, 'failed': 0}

            for result_file in result_files:
                with open(result_file, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                # 兼容两种格式：{'results': [...], 'summary': {...}} 或纯数组 [...]
                if isinstance(data, list):
                    results = data
                    summary = self._calculate_summary(results)
                else:
                    results = data.get('results', [])
                    summary = data.get('summary', {})

                all_results.append({
                    'file_name': result_file.name.replace('results_', '').replace('.json', ''),
                    'results': results,
                    'summary': summary
                })

                total_summary['total'] += summary.get('total', 0)
                total_summary['passed'] += summary.get('passed', 0)
                total_summary['failed'] += summary.get('failed', 0)

            # 计算通过率
            if total_summary['total'] > 0:
                total_summary['pass_rate'] = round(total_summary['passed'] / total_summary['total'] * 100, 2)
            else:
                total_summary['pass_rate'] = 0

            # 生成统一报告
            self._build_combined_report(all_results, total_summary, report_output_dir, timestamp)
            print(f"报告已生成: {report_output_dir}")

        elif result_files and len(result_files) == 1:
            # 单个结果文件
            self._generate_report_for_file(result_files[0], timestamp)
        else:
            # 如果没有独立结果文件，使用传入的结果数据
            if test_results:
                self._generate_from_data(test_results, timestamp)
            else:
                # 回退到读取 results.json
                self._generate_simple_report(str(self.results_dir), self.reports_dir / "report_fallback")

    def _generate_report_for_file(self, result_file: Path, timestamp: str = None) -> None:
        """为单个结果文件生成报告

        Args:
            result_file: 结果文件路径
            timestamp: 时间戳
        """
        if timestamp is None:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

        print(f"  处理结果文件: {result_file.name}")

        with open(result_file, 'r', encoding='utf-8') as f:
            test_results = json.load(f)

        # 支持两种格式：字典 {summary, results} 或直接列表
        if isinstance(test_results, dict):
            summary = test_results.get('summary', {})
            results = test_results.get('results', [])
        else:
            # 直接列表格式，计算摘要
            results = test_results if isinstance(test_results, list) else []
            passed = sum(1 for r in results if r.get('assertion', {}).get('passed', False))
            total = len(results)
            summary = {
                'total': total,
                'passed': passed,
                'failed': total - passed,
                'pass_rate': round(passed / total * 100, 2) if total > 0 else 0
            }

        # 转换新格式结果为报告期望格式
        results = self._convert_results_format(results)

        # 从结果文件名提取核心名称
        report_name = result_file.name.replace('results_', '').replace('.json', '')

        # 报告目录：report_时间戳
        report_output_dir = self.reports_dir / f"report_{timestamp}"

        # 生成 HTML 报告，文件名：report_接口名.html
        self._build_and_save_report(summary, results, report_output_dir, report_name)

        # 更新 latest 链接
        latest_link = self.reports_dir / "latest"
        self._update_latest_link(latest_link, report_output_dir)

        print(f"    报告已生成: {report_output_dir / f'report_{report_name}.html'}")

    def _convert_results_format(self, results: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """将新格式结果转换为报告期望的格式

        新格式: {case_id, title, request, http_result, assertion}
        报告格式: {case_id, title, passed, failure_reason, step_results}

        Args:
            results: 新格式结果列表

        Returns:
            转换后的结果列表
        """
        converted = []
        for result in results:
            http_result = result.get('http_result', {})
            assertion = result.get('assertion', {})

            # 构建 step_results（兼容旧格式）
            step_results = []

            # 如果有 http_result，添加 request step
            if http_result:
                request = result.get('request', {})

                # 解析响应体
                response_body = http_result.get('response', '')
                if isinstance(response_body, str):
                    try:
                        response_body = json.loads(response_body)
                    except (json.JSONDecodeError, TypeError):
                        pass

                step_results.append({
                    'step': 'request',
                    'execution': {
                        'url': request.get('url', ''),
                        'method': request.get('method', 'GET'),
                        'headers': request.get('headers', {}),
                        'params': request.get('params', {}),
                        'body': request.get('body', {}),
                        'duration_ms': http_result.get('elapsed_ms', 0),
                        'status_code': http_result.get('status_code'),
                        'response_body': response_body
                    },
                    'analysis': {
                        'passed': assertion.get('passed', False),
                        'reason': assertion.get('reason', ''),
                        'actual_result': assertion.get('actual_result', '')
                    }
                })

            # 如果有数据库验证，添加 database step
            db_validation = result.get('database_change', {})
            if db_validation:
                db_step = {
                    'step': 'database',
                    'execution': {
                        'operation': db_validation.get('operation', 'unknown'),
                        'change_type': db_validation.get('change_type', 'unknown'),
                        'before_state': db_validation.get('before_state'),
                        'after_state': db_validation.get('after_state'),
                        'success': db_validation.get('success', False)
                    },
                    'analysis': {
                        'passed': db_validation.get('success', False),
                        'operation': db_validation.get('operation', 'unknown'),
                        'change_type': db_validation.get('change_type', 'unknown'),
                        'before_state': str(db_validation.get('before_state', 'N/A'))[:200],
                        'after_state': str(db_validation.get('after_state', 'N/A'))[:200]
                    }
                }
                step_results.append(db_step)

            # 构建转换后的结果
            converted_result = {
                'case_id': result.get('case_id', 'N/A'),
                'title': result.get('title', 'N/A'),
                'passed': assertion.get('passed', False),
                'failure_reason': assertion.get('reason', '') if not assertion.get('passed', True) else '',
                'step_results': step_results,
                'database_change': db_validation  # 保留原始数据供后续使用
            }
            converted.append(converted_result)

        return converted

    def _generate_from_data(self, test_results: Dict[str, Any], timestamp: str = None) -> None:
        """从传入数据生成报告

        Args:
            test_results: 测试结果数据
            timestamp: 时间戳
        """
        if timestamp is None:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

        # 从 test_cases_file 提取名称
        source_file = test_results.get('test_cases_file', '')
        if source_file:
            import os
            basename = os.path.basename(source_file)
            name = os.path.splitext(basename)[0]
            # 移除 cases_ 或 cleaned_ 前缀
            if name.startswith('cases_'):
                name = name[6:]
            elif name.startswith('cleaned_'):
                name = name[8:]
            report_name = name
        else:
            report_name = "report"

        report_output_dir = self.reports_dir / f"report_{timestamp}"

        summary = test_results.get('summary', {})
        results = test_results.get('results', [])

        self._build_and_save_report(summary, results, report_output_dir, report_name)
        self._update_latest_link(self.reports_dir / "latest", report_output_dir)

        print(f"测试报告已生成: {report_output_dir}")

    def _generate_from_results_list(self, results_list: List[Dict[str, Any]], report_output_dir: Path, timestamp: str = None) -> None:
        """从结果列表生成报告（新格式）

        Args:
            results_list: 测试结果列表
            report_output_dir: 报告输出目录
            timestamp: 时间戳
        """
        if timestamp is None:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

        report_output_dir.mkdir(parents=True, exist_ok=True)

        # 从结果中提取接口名称作为报告文件名
        # 优先使用 title 字段，如果 title 包含接口名则提取
        report_name = "test_results"
        if results_list:
            first_result = results_list[0]
            title = first_result.get('title', '')
            if title:
                # 从标题提取接口名称（如 "查询家庭成员列表无认证" -> "查询家庭成员列表"）
                import re
                # 移除测试类型后缀（如 "无认证"、"带认证"等）
                clean_title = re.sub(r'(无认证|带认证|有效值测试|空值测试|类型错误测试|边界值测试|缺失测试|正常请求|空请求体|无效Token)$', '', title)
                if clean_title:
                    safe_name = re.sub(r'[^\w\u4e00-\u9fff]', '', clean_title)
                    safe_name = safe_name.replace(' ', '') if safe_name else 'test_results'
                    report_name = safe_name

        # 计算汇总统计
        total = len(results_list)
        passed = sum(1 for r in results_list if r.get('assertion', {}).get('passed', False))
        failed = total - passed
        pass_rate = round(passed / total * 100, 2) if total > 0 else 0

        summary = {
            'total': total,
            'passed': passed,
            'failed': failed,
            'pass_rate': pass_rate
        }

        # 转换结果列表为报告格式
        results = []
        for result in results_list:
            # 从新格式转换为报告期望的格式
            assertion = result.get('assertion', {})
            http_result = result.get('http_result', {})

            # 构建 step_results
            step_results = [
                {
                    'step': 'request',
                    'execution': {
                        'url': result.get('request', {}).get('url', ''),
                        'method': result.get('request', {}).get('method', 'GET'),
                        'headers': result.get('request', {}).get('headers', {}),
                        'params': result.get('request', {}).get('params', {}),
                        'body': result.get('request', {}).get('body', {}),
                        'duration_ms': http_result.get('elapsed_ms', 0),
                        'status_code': http_result.get('status_code'),
                        'response_body': http_result.get('response')
                    },
                    'analysis': {
                        'passed': assertion.get('passed', False),
                        'reason': assertion.get('reason', ''),
                        'actual_result': assertion.get('actual_result', '')
                    }
                }
            ]

            # 如果有数据库验证，添加 database step
            db_validation = result.get('database_change', {})
            if db_validation:
                db_step = {
                    'step': 'database',
                    'execution': {
                        'operation': db_validation.get('operation', 'unknown'),
                        'change_type': db_validation.get('change_type', 'unknown'),
                        'before_state': db_validation.get('before_state'),
                        'after_state': db_validation.get('after_state'),
                        'success': db_validation.get('success', False)
                    },
                    'analysis': {
                        'passed': db_validation.get('success', False),
                        'operation': db_validation.get('operation', 'unknown'),
                        'change_type': db_validation.get('change_type', 'unknown'),
                        'before_state': str(db_validation.get('before_state', 'N/A'))[:200],
                        'after_state': str(db_validation.get('after_state', 'N/A'))[:200]
                    }
                }
                step_results.append(db_step)

            converted = {
                'case_id': result.get('case_id', 'N/A'),
                'title': result.get('title', 'N/A'),
                'passed': assertion.get('passed', False),
                'failure_reason': assertion.get('reason', ''),
                'step_results': step_results,
                'database_change': db_validation  # 保留原始数据供后续使用
            }
            results.append(converted)

        # 生成报告
        self._build_and_save_report(summary, results, report_output_dir, report_name)
        self._update_latest_link(self.reports_dir / "latest", report_output_dir)

        print(f"测试报告已生成: {report_output_dir / f'report_{report_name}.html'}")
        print(f"  总数: {total}, 通过: {passed}, 失败: {failed}, 通过率: {pass_rate}%")

    def _build_combined_report(
        self,
        all_data: List[Dict[str, Any]],
        total_summary: Dict[str, Any],
        report_output_dir: Path,
        timestamp: str
    ) -> None:
        """构建合并的测试报告

        Args:
            all_data: 所有结果数据列表
            total_summary: 总体摘要
            report_output_dir: 报告输出目录
            timestamp: 时间戳
        """
        report_output_dir.mkdir(parents=True, exist_ok=True)

        # 生成 index.html 作为总览
        index_html = self._build_combined_index_html(all_data, total_summary, timestamp)
        with open(report_output_dir / "index.html", 'w', encoding='utf-8') as f:
            f.write(index_html)

        # 收集所有失败用例用于生成汇总报告
        all_failed_results = []

        # 只为本次测试的接口生成报告
        for data in all_data:
            file_name = data['file_name']
            results = data['results']
            summary = data['summary']
            # 转换新格式结果为报告期望格式
            results = self._convert_results_format(results)

            # 收集失败用例
            for result in results:
                if not result.get('passed', False):
                    all_failed_results.append(result)

            # 只生成主报告，不再生成单独的失败报告
            self._build_single_report(summary, results, report_output_dir, file_name)

        # 生成失败用例汇总报告
        self._generate_failed_summary_report(all_failed_results, report_output_dir)

        # 更新 latest 链接
        self._update_latest_link(self.reports_dir / "latest", report_output_dir)

    def _build_single_report(
        self,
        summary: Dict[str, Any],
        results: List[Dict[str, Any]],
        report_output_dir: Path,
        report_name: str
    ) -> None:
        """构建并保存单个接口报告（不包含失败用例报告）

        Args:
            summary: 测试摘要
            results: 测试结果列表
            report_output_dir: 报告输出目录
            report_name: 报告名称（用于生成 HTML 文件名）
        """
        report_output_dir.mkdir(parents=True, exist_ok=True)

        # 如果结果已经有 step_results 字段，说明已经转换过，直接使用
        # 否则需要转换（避免双重转换导致数据丢失）
        if results and len(results) > 0 and 'step_results' in results[0]:
            converted_results = results
        else:
            converted_results = self._convert_results_format(results)

        html_content = self._build_html_report(summary, converted_results, report_name)

        # HTML 文件名：report_接口名.html
        html_filename = f"report_{report_name}.html"
        with open(report_output_dir / html_filename, 'w', encoding='utf-8') as f:
            f.write(html_content)

    def _generate_failed_summary_report(
        self,
        failed_results: List[Dict[str, Any]],
        report_output_dir: Path
    ) -> None:
        """生成失败用例汇总报告

        Args:
            failed_results: 所有失败用例列表
            report_output_dir: 报告输出目录
        """
        if not failed_results:
            print(f"  无失败用例，不生成失败报告")
            return

        # 注意：failed_results 已经在 _build_combined_report() 中转换过了，无需再次转换

        # 计算摘要
        failed_summary = {
            'total': len(failed_results),
            'passed': 0,
            'failed': len(failed_results),
            'pass_rate': 0
        }

        # 生成失败报告
        html_content = self._build_html_report(failed_summary, failed_results, "失败用例汇总")

        # 文件名：failed.html
        with open(report_output_dir / "failed.html", 'w', encoding='utf-8') as f:
            f.write(html_content)

        print(f"  失败用例报告已生成: {report_output_dir / 'failed.html'}")

    def _build_combined_index_html(
        self,
        all_data: List[Dict[str, Any]],
        total_summary: Dict[str, Any],
        timestamp: str
    ) -> str:
        """构建合并报告的索引页

        Args:
            all_data: 所有结果数据列表
            total_summary: 总体摘要
            timestamp: 时间戳

        Returns:
            HTML 内容
        """
        total = total_summary.get('total', 0)
        passed = total_summary.get('passed', 0)
        failed = total_summary.get('failed', 0)
        pass_rate = total_summary.get('pass_rate', 0)

        # 构建接口列表
        interfaces_html = ""
        for data in all_data:
            file_name = data['file_name']
            summary = data['summary']
            int_total = summary.get('total', 0)
            int_passed = summary.get('passed', 0)
            int_failed = summary.get('failed', 0)
            int_pass_rate = summary.get('pass_rate', 0)

            interfaces_html += f"""
            <div class="interface-card">
                <div class="interface-name">{file_name}</div>
                <div class="interface-stats">
                    <span class="stat-item">总数: {int_total}</span>
                    <span class="stat-item passed">通过: {int_passed}</span>
                    <span class="stat-item failed">失败: {int_failed}</span>
                    <span class="stat-item">通过率: {int_pass_rate}%</span>
                </div>
                <a href="report_{file_name}.html" class="report-link">查看详情</a>
            </div>
            """

        return f"""<!DOCTYPE html>
<html>
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>测试报告汇总 - {timestamp}</title>
    <style>
        :root {{
            --primary-color: #4a6cf7;
            --success-color: #10b981;
            --danger-color: #ef4444;
            --bg-color: #f8fafc;
            --card-bg: #ffffff;
            --text-primary: #1e293b;
            --text-secondary: #64748b;
            --border-color: #e2e8f0;
        }}
        body {{
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
            margin: 0;
            padding: 20px;
            background: var(--bg-color);
            color: var(--text-primary);
            line-height: 1.6;
        }}
        .container {{
            max-width: 1200px;
            margin: 0 auto;
        }}
        h1 {{
            color: var(--primary-color);
            font-size: 28px;
            margin-bottom: 30px;
            padding-bottom: 15px;
            border-bottom: 3px solid var(--primary-color);
        }}
        .summary {{
            background: var(--card-bg);
            border-radius: 12px;
            padding: 25px;
            margin-bottom: 30px;
            box-shadow: 0 4px 6px -1px rgba(0, 0, 0, 0.1);
        }}
        .stats {{
            display: flex;
            gap: 20px;
            flex-wrap: wrap;
            margin-top: 20px;
        }}
        .stat {{
            flex: 1;
            min-width: 150px;
            padding: 20px;
            background: linear-gradient(135deg, var(--bg-color) 0%, #f1f5f9 100%);
            border-radius: 10px;
            text-align: center;
            border: 1px solid var(--border-color);
        }}
        .stat .number {{
            font-size: 36px;
            font-weight: bold;
            color: var(--primary-color);
        }}
        .stat.passed .number {{ color: var(--success-color); }}
        .stat.failed .number {{ color: var(--danger-color); }}
        .stat .label {{
            color: var(--text-secondary);
            font-size: 14px;
            margin-top: 5px;
        }}
        .interfaces {{
            display: grid;
            gap: 20px;
            grid-template-columns: repeat(auto-fill, minmax(350px, 1fr));
        }}
        .interface-card {{
            background: var(--card-bg);
            border-radius: 12px;
            padding: 20px;
            box-shadow: 0 4px 6px -1px rgba(0, 0, 0, 0.1);
        }}
        .interface-name {{
            font-size: 18px;
            font-weight: bold;
            color: var(--text-primary);
            margin-bottom: 15px;
        }}
        .interface-stats {{
            display: flex;
            gap: 10px;
            flex-wrap: wrap;
            margin-bottom: 15px;
        }}
        .stat-item {{
            padding: 4px 10px;
            border-radius: 6px;
            font-size: 13px;
            background: var(--bg-color);
        }}
        .stat-item.passed {{ color: var(--success-color); }}
        .stat-item.failed {{ color: var(--danger-color); }}
        .report-link {{
            display: inline-block;
            padding: 8px 16px;
            background: var(--primary-color);
            color: white;
            text-decoration: none;
            border-radius: 6px;
            font-size: 14px;
        }}
        .report-link:hover {{
            background: #3b5bdb;
        }}
        .timestamp {{
            text-align: right;
            color: var(--text-secondary);
            font-size: 12px;
            margin-top: 30px;
        }}
    </style>
</head>
<body>
    <div class="container">
        <h1>测试报告汇总 - {timestamp}</h1>

        <div class="summary">
            <h2>总体汇总</h2>
            <div class="stats">
                <div class="stat">
                    <div class="number">{total}</div>
                    <div class="label">总数</div>
                </div>
                <div class="stat passed">
                    <div class="number">{passed}</div>
                    <div class="label">通过</div>
                </div>
                <div class="stat failed">
                    <div class="number">{failed}</div>
                    <div class="label">失败</div>
                </div>
                <div class="stat">
                    <div class="number">{pass_rate}%</div>
                    <div class="label">通过率</div>
                </div>
            </div>
        </div>

        <h2>接口详情</h2>
        <div class="interfaces">
            {interfaces_html}
        </div>

        <div class="timestamp">
            报告生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
        </div>
    </div>
</body>
</html>
"""

    def _build_and_save_report(
        self,
        summary: Dict[str, Any],
        results: List[Dict[str, Any]],
        report_output_dir: Path,
        report_name: str = "report"
    ) -> None:
        """构建并保存报告

        Args:
            summary: 测试摘要
            results: 测试结果列表
            report_output_dir: 报告输出目录
            report_name: 报告名称（用于生成 HTML 文件名）
        """
        report_output_dir.mkdir(parents=True, exist_ok=True)

        # 如果结果已经有 step_results 字段，说明已经转换过，直接使用
        # 否则需要转换（避免双重转换导致数据丢失）
        if results and len(results) > 0 and 'step_results' in results[0]:
            converted_results = results
        else:
            converted_results = self._convert_results_format(results)

        html_content = self._build_html_report(summary, converted_results, report_name)

        # HTML 文件名：report_接口名.html
        html_filename = f"report_{report_name}.html"
        with open(report_output_dir / html_filename, 'w', encoding='utf-8') as f:
            f.write(html_content)

        # 生成失败用例报告
        self._build_and_save_failed_report(summary, converted_results, report_output_dir, report_name)

    def _build_and_save_failed_report(
        self,
        summary: Dict[str, Any],
        results: List[Dict[str, Any]],
        report_output_dir: Path,
        report_name: str = "report"
    ) -> None:
        """构建并保存失败用例报告

        Args:
            summary: 测试摘要
            results: 测试结果列表（已转换格式）
            report_output_dir: 报告输出目录
            report_name: 报告名称（用于生成 HTML 文件名）
        """
        # 筛选失败用例：passed 为 False 的用例（排除 None 和 True）
        failed_results = [r for r in results if r.get('passed') is False]

        # 如果没有失败用例，跳过
        if not failed_results:
            print(f"  无失败用例，不生成失败报告")
            return

        # 计算失败用例的摘要
        failed_summary = {
            'total': len(failed_results),
            'passed': 0,
            'failed': len(failed_results),
            'pass_rate': 0
        }

        # 生成失败报告（统一命名为 failed.html）
        failed_report_name = f"失败用例汇总"
        html_content = self._build_html_report(failed_summary, failed_results, failed_report_name)

        # 文件名：failed.html
        html_filename = "failed.html"
        with open(report_output_dir / html_filename, 'w', encoding='utf-8') as f:
            f.write(html_content)

        print(f"  失败用例报告已生成: {report_output_dir / html_filename}")

    def _update_single_link(self, link_path: Path, target_dir: Path) -> None:
        """更新单个最新报告链接

        Args:
            link_path: 链接路径
            target_dir: 目标目录
        """
        if link_path.exists() or link_path.is_symlink():
            link_path.unlink()
        try:
            link_path.symlink_to(target_dir)
        except OSError:
            # Windows 不支持 symlink，复制一份
            latest_dir = self.reports_dir / "latest"
            if latest_dir.exists():
                shutil.rmtree(latest_dir)
            shutil.copytree(target_dir, latest_dir)

    def _generate_report(self, results_dir: str, output_dir: Path) -> None:
        """调用 allure generate 生成报告

        Args:
            results_dir: Allure 结果目录
            output_dir: 报告输出目录
        """
        output_dir.mkdir(parents=True, exist_ok=True)

        try:
            # 调用 allure 命令
            result = subprocess.run(
                ['allure', 'generate', results_dir, '-o', str(output_dir)],
                capture_output=True,
                text=True,
                check=False
            )

            if result.returncode == 0:
                print("Allure 报告生成成功")
            else:
                print(f"Allure 命令执行失败: {result.stderr}")
                # 生成简单的 HTML 报告作为后备
                self._generate_simple_report(results_dir, output_dir)

        except FileNotFoundError:
            print("Allure 命令未找到，使用简单报告格式")
            self._generate_simple_report(results_dir, output_dir)

    def _generate_simple_report(self, results_dir: str, output_dir: Path, report_name: str = "Report") -> None:
        """生成简单的 HTML 报告（Allure 不可用时）

        Args:
            results_dir: 测试结果目录
            output_dir: 报告输出目录
            report_name: 报告名称
        """
        # 读取测试结果
        results_file = self.results_dir / "results.json"
        if results_file.exists():
            with open(results_file, 'r', encoding='utf-8') as f:
                test_results = json.load(f)
        else:
            test_results = {'results': [], 'summary': {}}

        summary = test_results.get('summary', {})
        results = test_results.get('results', [])

        # 生成 HTML
        html_content = self._build_html_report(summary, results, report_name)

        output_dir.mkdir(parents=True, exist_ok=True)
        with open(output_dir / "index.html", 'w', encoding='utf-8') as f:
            f.write(html_content)

        print(f"简单报告已生成: {output_dir / 'index.html'}")

    def _build_html_report(
        self,
        summary: Dict[str, Any],
        results: List[Dict[str, Any]],
        report_name: str = "Report"
    ) -> str:
        """构建 HTML 报告内容

        Args:
            summary: 测试摘要
            results: 测试结果列表
            report_name: 报告名称（用于标题）

        Returns:
            HTML 内容
        """
        total = summary.get('total', 0)
        summary_passed = summary.get('passed', 0)  # 使用不同的变量名避免遮蔽
        failed = summary.get('failed', 0)
        pass_rate = summary.get('pass_rate', 0)

        # 构建测试详情 HTML 和侧边栏
        details_html = ""
        sidebar_html = ""
        for idx, result in enumerate(results):
            # 获取状态码用于判断底色
            status_code = None
            step_results = result.get('step_results', [])

            # 检查是否有执行结果（用于判断是否为"未执行/生成失败"用例）
            has_execution = len(step_results) > 0
            if not has_execution:
                # 检查原始数据中是否有 http_result
                has_execution = bool(result.get('http_result'))

            for step in step_results:
                exec_result = step.get('execution', {})
                status_code = exec_result.get('status_code')
                if status_code:
                    break

            # 根据通过状态和状态码确定样式类
            result_passed = result.get('passed')
            if not has_execution:
                # 未执行/生成失败的用例
                status_class = "not-executed"
                bg_class = "bg-not-executed"
                status_text = "未执行"
            elif result_passed:
                status_class = "passed"
                bg_class = "bg-passed"
                status_text = "通过"
            else:
                if status_code and status_code >= 500:
                    status_class = "failed-5xx"
                    bg_class = "bg-failed-5xx"
                else:
                    status_class = "failed"
                    bg_class = "bg-failed"
                status_text = "失败"
            case_id = _escape_html(result.get('case_id', 'N/A'))
            title = _escape_html(result.get('title', 'N/A'))
            failure_reason = _escape_html(result.get('failure_reason', ''))
            case_anchor = f"case-{idx}"

            # 提取请求和响应详情
            step_results = result.get('step_results', [])
            request_details = ""
            response_details = ""
            token_details = ""
            validation_details = ""
            db_details = ""

            for step in step_results:
                step_name = step.get('step', '')
                exec_result = step.get('execution', {})
                analysis = step.get('analysis', {})

                if step_name == 'request':
                    # 请求详情
                    url = _escape_html(exec_result.get('url', 'N/A'))
                    method = _escape_html(exec_result.get('method', 'N/A'))
                    duration = exec_result.get('duration_ms', 0)
                    body = exec_result.get('body', '')
                    params = exec_result.get('params', {})

                    # 获取 token（优先使用请求头中的，其次使用默认 token）
                    headers = exec_result.get('headers', {})
                    auth_header = headers.get('Authorization', 'N/A')

                    # 如果请求头中没有 token，尝试使用默认 token
                    if (auth_header == 'N/A' or not auth_header) and self.default_token:
                        auth_header = f'Bearer {self.default_token}'

                    # 格式化请求参数和请求体（使用转义函数）
                    params_display = _escape_html(json.dumps(params, indent=2, ensure_ascii=False)) if params else '无'
                    body_display = _escape_html(json.dumps(body, indent=2, ensure_ascii=False)) if isinstance(body, (dict, list)) else _escape_html(body if body else '无')

                    request_details = f"""
                    <div class="request-details">
                        <h4>请求</h4>
                        <table class="details-table">
                            <tr><td class="label">URL</td><td class="value">{url}</td></tr>
                            <tr><td class="label">方法</td><td class="value">{method}</td></tr>
                            <tr><td class="label">耗时</td><td class="value">{duration}ms</td></tr>
                        </table>
                        <details open>
                            <summary>参数 (params)</summary>
                            <pre class="code-block">{params_display}</pre>
                        </details>
                        {f'''
                        <details open>
                            <summary>请求体 (body)</summary>
                            <pre class="code-block">{body_display}</pre>
                        </details>
                        ''' if body else ''}
                    </div>
                    """

                    # Token 单独显示（始终显示，因为 auth_header 现在总有值）
                    token_details = f"""
                    <div class="token-details">
                        <h4>Token</h4>
                        <table class="details-table">
                            <tr><td class="label">Authorization</td><td class="value token">{_escape_html(auth_header)}</td></tr>
                        </table>
                    </div>
                    """ if auth_header and auth_header != 'N/A' else ''

                    # 响应详情（在新格式中，响应数据在同一 step）
                    resp_body = exec_result.get('response_body', '')
                    status_code = exec_result.get('status_code', 'N/A')
                    if resp_body:
                        # 使用增强的格式化函数，显示数组字段的详细结构
                        formatted_body = _format_response_with_array_details(resp_body)

                        response_details = f"""
                        <div class="response-details">
                            <h4>响应</h4>
                            <table class="details-table">
                                <tr><td class="label">状态码</td><td class="value">{status_code}</td></tr>
                            </table>
                            <details open>
                                <summary>响应体</summary>
                                <pre class="code-block">{formatted_body}</pre>
                            </details>
                        </div>
                        """

                    # 验证详情 - 显示预期规则和实际结果
                    validation_details = ""

                    # 获取数据库验证信息
                    db_validation = result.get('database_change', {})
                    if db_validation:
                        db_operation = db_validation.get('operation', 'unknown')
                        db_change_type = db_validation.get('change_type', 'unknown')
                        db_before = db_validation.get('before_state')
                        db_after = db_validation.get('after_state')
                        db_success = db_validation.get('success', False)
                        db_source = db_validation.get('source', 'compare')  # compare/tracker
                        db_tables = db_validation.get('tables', [])
                        db_tracker_details = db_validation.get('tracker_details', [])

                        # 格式化数据库状态（增加长度限制以完整展示）
                        def format_db_state(state, max_len=2000):
                            if state is None:
                                return "无数据"
                            display = {k: v for k, v in state.items() if k not in ['_row', '_cursor']}
                            formatted = json.dumps(display, indent=2, ensure_ascii=False, default=str)
                            if len(formatted) > max_len:
                                return _escape_html(formatted[:max_len] + f"\n... (共 {len(formatted)} 字符，已截断)")
                            return _escape_html(formatted)

                        before_display = format_db_state(db_before)
                        after_display = format_db_state(db_after)

                        # 判断是否为写操作
                        write_operations = ['insert', 'create', 'add', 'update', 'modify', 'edit', 'delete', 'remove']
                        is_write = db_operation in write_operations

                        # 根据操作类型显示不同的标签
                        if db_operation in ['insert', 'create', 'add']:
                            db_op_label = "新增数据"
                            db_change_label = "创建记录"
                        elif db_operation in ['update', 'modify', 'edit']:
                            db_op_label = "更新数据"
                            db_change_label = "更新记录"
                        elif db_operation in ['delete', 'remove']:
                            db_op_label = "删除数据"
                            db_change_label = "删除记录"
                        else:
                            db_op_label = "查询数据"
                            db_change_label = "查询结果"

                        # 来源标识
                        source_label = "追踪器" if db_source == 'tracker' else "对比"
                        source_badge = f'<span class="validation-status passed">{_escape_html(source_label)}</span>'

                        # 表信息
                        tables_info = ""
                        if db_tables:
                            tables_info = f'''
                                <tr>
                                    <td class="label">涉及表</td>
                                    <td class="value">{_escape_html(", ".join(db_tables))}</td>
                                </tr>'''

                        # 查询操作不显示验证状态
                        if is_write:
                            db_status = "通过" if db_success else "失败"
                            db_status_class = "passed" if db_success else "failed"
                            status_row = f'''
                                <tr>
                                    <td class="label">验证状态</td>
                                    <td class="value">
                                        <span class="validation-status {db_status_class}">{_escape_html(db_status)}</span>
                                    </td>
                                </tr>
                                <tr>
                                    <td class="label">变化类型</td>
                                    <td class="value">{_escape_html(db_change_type)}</td>
                                </tr>'''
                        else:
                            status_row = ""

                        # 构建数据库详情
                        if is_write:
                            # 构建追踪器详细信息
                            tracker_details_html = ""
                            if db_tracker_details:
                                details_list = []
                                for detail in db_tracker_details[:5]:  # 最多显示5条
                                    detail_table = _escape_html(detail.get('table', 'unknown'))
                                    detail_op = _escape_html(detail.get('operation', 'unknown'))
                                    detail_before = _escape_html(json.dumps(detail.get('before', {}), indent=4, ensure_ascii=False, default=str)[:300])
                                    detail_after = _escape_html(json.dumps(detail.get('after', {}), indent=4, ensure_ascii=False, default=str)[:300])
                                    details_list.append(f"- 表: {detail_table}, 操作: {detail_op}\n  Before: {detail_before}\n  After: {detail_after}")
                                tracker_content = "\n".join(details_list)
                                tracker_details_html = f'''
                                <details>
                                    <summary>详细变更信息</summary>
                                    <pre class="code-block small">{tracker_content}</pre>
                                </details>'''

                            db_details = f"""
                        <div class="db-details">
                            <h4>数据库验证 {source_badge}</h4>
                            <table class="details-table">
                                <tr>
                                    <td class="label">操作类型</td>
                                    <td class="value">{_escape_html(db_op_label)}</td>
                                </tr>
                                {tables_info}
                                {status_row}
                            </table>
                            <details open>
                                <summary>执行前 (Before)</summary>
                                <pre class="code-block small">{before_display}</pre>
                            </details>
                            <details open>
                                <summary>执行后 (After)</summary>
                                <pre class="code-block small">{after_display}</pre>
                            </details>
                            {tracker_details_html}
                        </div>"""
                        else:
                            # 查询操作只显示结果
                            display_data = after_display if after_display != "无数据" else before_display
                            db_details = f"""
                        <div class="db-details">
                            <h4>查询数据</h4>
                            <table class="details-table">
                                <tr>
                                    <td class="label">变化类型</td>
                                    <td class="value">{_escape_html(db_change_type)}</td>
                                </tr>
                            </table>
                            <details open>
                                <summary>查询结果</summary>
                                <pre class="code-block small">{display_data}</pre>
                            </details>
                        </div>
                        """

                    if analysis:
                        expected = result.get('validation', {})  # 预期验证规则
                        actual_result = _escape_html(analysis.get('actual_result', ''))
                        analysis_reason = _escape_html(analysis.get('reason', ''))
                        analysis_passed = analysis.get('passed', True)

                        # 获取验证规则显示
                        expected_rules = ""
                        if expected:
                            expected_rules = _escape_html(json.dumps(expected, indent=2, ensure_ascii=False))
                        else:
                            expected_rules = _escape_html("使用默认验证规则（status_code=200, data存在）")

                        validation_details = f"""
                        <div class="validation-details">
                            <h4>验证结果</h4>
                            <table class="details-table">
                                <tr>
                                    <td class="label">验证状态</td>
                                    <td class="value">
                                        <span class="validation-status {'passed' if analysis_passed else 'failed'}">
                                            {'通过' if analysis_passed else '失败'}
                                        </span>
                                    </td>
                                </tr>
                                <tr>
                                    <td class="label">预期规则</td>
                                    <td class="value"><pre class="code-block small">{expected_rules}</pre></td>
                                </tr>
                                <tr>
                                    <td class="label">实际结果</td>
                                    <td class="value"><pre class="code-block small">{actual_result}</pre></td>
                                </tr>
                                {f'<tr><td class="label">验证说明</td><td class="value">{analysis_reason}</td></tr>' if analysis_reason else ''}
                            </table>
                        </div>
                        """

                elif step_name == 'response':
                    # 响应详情（仅当明确是 response 步骤时）
                    status_code = exec_result.get('status_code', 'N/A')
                    resp_body = exec_result.get('response_body', '')

                    # 格式化响应体（使用增强的格式化函数）
                    formatted_body = _format_response_with_array_details(resp_body)

                    response_details = f"""
                    <div class="response-details">
                        <h4>响应</h4>
                        <table class="details-table">
                            <tr><td class="label">状态码</td><td class="value">{status_code}</td></tr>
                        </table>
                        <details open>
                            <summary>响应体</summary>
                            <pre class="code-block">{formatted_body}</pre>
                        </details>
                    </div>
                    """

            # 只在测试失败时显示失败原因
            failure_display = f'<div class="failure-reason"><strong>失败原因：</strong>{failure_reason}</div>' if not result.get('passed') and failure_reason else ''

            details_html += f"""
    <div class="case {status_class} {bg_class}" id="{case_anchor}">
        <div class="case-header">
            <span class="case-id">[{case_id}]</span>
            <span class="case-title">{title}</span>
            <span class="status-badge {status_class}">{status_text}</span>
        </div>
        {request_details}
        {token_details}
        {response_details}
        {validation_details}
        {db_details}
        {failure_display}
    </div>
"""

            # 侧边栏用例项
            sidebar_html += f"""
            <a href="#{case_anchor}" class="sidebar-case {status_class} {bg_class}" onclick="selectCase(this)">
                <span class="sidebar-case-id">{case_id}</span>
                <span class="sidebar-case-title">{title}</span>
                <span class="sidebar-status-indicator {status_class}"></span>
            </a>
"""

        html_content = f"""<!DOCTYPE html>
<html>
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{report_name} - 测试报告</title>
    <style>
        :root {{
            --primary-color: #4a6cf7;
            --success-color: #10b981;
            --danger-color: #ef4444;
            --warning-color: #f59e0b;
            --bg-color: #f8fafc;
            --card-bg: #ffffff;
            --text-primary: #1e293b;
            --text-secondary: #64748b;
            --border-color: #e2e8f0;
            --sidebar-width: 280px;
        }}
        * {{
            box-sizing: border-box;
        }}
        html {{
            scroll-behavior: smooth;
        }}
        body {{
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif;
            margin: 0;
            background: var(--bg-color);
            color: var(--text-primary);
            line-height: 1.6;
        }}
        .main-wrapper {{
            display: flex;
            min-height: 100vh;
        }}
        /* 左侧边栏 */
        .sidebar {{
            width: var(--sidebar-width);
            background: var(--card-bg);
            border-right: 1px solid var(--border-color);
            height: 100vh;
            position: fixed;
            left: 0;
            top: 0;
            overflow-y: auto;
            z-index: 100;
            display: flex;
            flex-direction: column;
        }}
        .sidebar-header {{
            padding: 20px;
            border-bottom: 1px solid var(--border-color);
            background: linear-gradient(135deg, var(--primary-color) 0%, #3b5bdb 100%);
            color: white;
        }}
        .sidebar-header h2 {{
            margin: 0;
            font-size: 16px;
            font-weight: 600;
        }}
        .sidebar-stats {{
            display: flex;
            gap: 8px;
            margin-top: 10px;
            font-size: 12px;
        }}
        .sidebar-stat {{
            padding: 2px 8px;
            border-radius: 10px;
            background: rgba(255,255,255,0.2);
        }}
        .sidebar-stat.passed {{ background: rgba(16, 185, 129, 0.3); }}
        .sidebar-stat.failed {{ background: rgba(239, 68, 68, 0.3); }}
        .sidebar-case-list {{
            flex: 1;
            overflow-y: auto;
            padding: 10px;
        }}
        .sidebar-case {{
            display: flex;
            align-items: center;
            gap: 8px;
            padding: 10px 12px;
            border-radius: 8px;
            text-decoration: none;
            color: var(--text-primary);
            font-size: 13px;
            margin-bottom: 4px;
            transition: all 0.2s ease;
            border: 1px solid transparent;
        }}
        .sidebar-case:hover {{
            background: var(--bg-color);
        }}
        .sidebar-case.active {{
            background: #eef2ff;
            border-color: var(--primary-color);
        }}
        .sidebar-case.passed .sidebar-status-indicator {{ background: var(--success-color); }}
        .sidebar-case.failed .sidebar-status-indicator {{ background: var(--danger-color); }}
        .sidebar-case.failed-5xx .sidebar-status-indicator {{ background: var(--danger-color); }}
        .sidebar-case.active.passed .sidebar-status-indicator {{ background: var(--success-color); }}
        .sidebar-case.active.failed .sidebar-status-indicator {{ background: var(--danger-color); }}
        .sidebar-case.active.failed-5xx .sidebar-status-indicator {{ background: var(--danger-color); }}
        /* 背景色样式 */
        .sidebar-case.bg-passed {{ background: #d1fae5; }}
        .sidebar-case.bg-passed:hover {{ background: #a7f3d0; }}
        .sidebar-case.bg-passed.active {{ background: #6ee7b7; }}
        .sidebar-case.bg-failed {{ background: #fef3c7; }}
        .sidebar-case.bg-failed:hover {{ background: #fde68a; }}
        .sidebar-case.bg-failed.active {{ background: #fcd34d; }}
        .sidebar-case.bg-failed-5xx {{ background: #fee2e2; }}
        .sidebar-case.bg-failed-5xx:hover {{ background: #fecaca; }}
        .sidebar-case.bg-failed-5xx.active {{ background: #fca5a5; }}
        .sidebar-case.bg-not-executed {{ background: #f1f5f9; }}
        .sidebar-case.bg-not-executed:hover {{ background: #e2e8f0; }}
        .sidebar-case.bg-not-executed.active {{ background: #cbd5e1; }}
        .sidebar-status-indicator {{
            width: 8px;
            height: 8px;
            border-radius: 50%;
            flex-shrink: 0;
        }}
        .sidebar-case-id {{
            font-weight: 600;
            color: var(--text-secondary);
            font-size: 12px;
            min-width: 45px;
        }}
        .sidebar-case-title {{
            flex: 1;
            overflow: hidden;
            text-overflow: ellipsis;
            white-space: nowrap;
        }}
        /* 主内容区 */
        .main-content {{
            flex: 1;
            margin-left: var(--sidebar-width);
            padding: 20px 30px;
            min-height: 100vh;
        }}
        .container {{
            max-width: 100%;
            margin: 0;
        }}
        h1 {{
            color: var(--primary-color);
            font-size: 28px;
            margin-bottom: 30px;
            padding-bottom: 15px;
            border-bottom: 3px solid var(--primary-color);
        }}
        .summary {{
            background: var(--card-bg);
            border-radius: 12px;
            padding: 25px;
            margin-bottom: 30px;
            box-shadow: 0 4px 6px -1px rgba(0, 0, 0, 0.1);
        }}
        .summary h2 {{
            margin-top: 0;
            color: var(--text-primary);
            font-size: 20px;
        }}
        .stats {{
            display: flex;
            gap: 20px;
            flex-wrap: wrap;
            margin-top: 20px;
        }}
        .stat {{
            flex: 1;
            min-width: 150px;
            padding: 20px;
            background: linear-gradient(135deg, var(--bg-color) 0%, #f1f5f9 100%);
            border-radius: 10px;
            text-align: center;
            border: 1px solid var(--border-color);
        }}
        .stat .number {{
            font-size: 36px;
            font-weight: bold;
            color: var(--primary-color);
        }}
        .stat.passed .number {{ color: var(--success-color); }}
        .stat.failed .number {{ color: var(--danger-color); }}
        .stat .label {{
            color: var(--text-secondary);
            font-size: 14px;
            margin-top: 5px;
        }}
        .case {{
            background: var(--card-bg);
            border-radius: 12px;
            margin-bottom: 20px;
            box-shadow: 0 4px 6px -1px rgba(0, 0, 0, 0.1);
            overflow: hidden;
        }}
        .case-header {{
            padding: 15px 20px;
            background: linear-gradient(135deg, #f8fafc 0%, #f1f5f9 100%);
            border-bottom: 1px solid var(--border-color);
            display: flex;
            align-items: center;
            gap: 12px;
            flex-wrap: wrap;
        }}
        .case.passed .case-header {{
            border-left: 4px solid var(--success-color);
        }}
        .case.failed .case-header {{
            border-left: 4px solid var(--danger-color);
        }}
        .case.failed-5xx .case-header {{
            border-left: 4px solid var(--danger-color);
        }}
        /* 卡片背景色 */
        .case.bg-passed {{
            background: #f0fdf4;
            border: 1px solid #bbf7d0;
        }}
        .case.bg-failed {{
            background: #fffbeb;
            border: 1px solid #fde68a;
        }}
        .case.bg-failed-5xx {{
            background: #fef2f2;
            border: 1px solid #fecaca;
        }}
        .case.bg-not-executed {{
            background: #f8fafc;
            border: 1px solid #e2e8f0;
        }}
        .case.not-executed .case-header {{
            border-left: 4px solid #94a3b8;
        }}
        .case-id {{
            font-weight: bold;
            color: var(--text-secondary);
        }}
        .case-title {{
            flex: 1;
            font-weight: 500;
        }}
        .status-badge {{
            padding: 4px 12px;
            border-radius: 20px;
            font-size: 12px;
            font-weight: 600;
            text-transform: uppercase;
        }}
        .status-badge.passed {{
            background: #d1fae5;
            color: #059669;
        }}
        .status-badge.failed {{
            background: #fee2e2;
            color: #dc2626;
        }}
        .request-details, .response-details, .token-details {{
            padding: 15px 20px;
            border-bottom: 1px solid var(--border-color);
        }}
        .request-details h4, .response-details h4, .token-details h4 {{
            margin: 0 0 12px 0;
            color: var(--primary-color);
            font-size: 14px;
        }}
        .token-details {{
            background: #f8fafc;
        }}
        .details-table {{
            width: 100%;
            border-collapse: collapse;
            margin-bottom: 10px;
        }}
        .details-table td {{
            padding: 6px 0;
            border: none;
        }}
        .details-table .label {{
            width: 100px;
            color: var(--text-secondary);
            font-size: 13px;
        }}
        .details-table .value {{
            font-family: 'Monaco', 'Consolas', monospace;
            font-size: 13px;
            word-break: break-all;
        }}
        .details-table .token {{
            color: var(--text-secondary);
            font-size: 11px;
        }}
        details {{
            margin-top: 8px;
        }}
        details summary {{
            cursor: pointer;
            color: var(--primary-color);
            font-size: 13px;
            padding: 5px 0;
        }}
        details summary:hover {{
            color: #3b5bdb;
        }}
        .code-block {{
            background: #1e293b;
            color: #e2e8f0;
            padding: 12px;
            border-radius: 8px;
            font-family: 'Monaco', 'Consolas', monospace;
            font-size: 12px;
            overflow-x: auto;
            margin: 8px 0;
            white-space: pre-wrap;
            word-break: break-word;
        }}
        .failure-reason {{
            padding: 15px 20px;
            background: #fef2f2;
            color: #dc2626;
            font-size: 13px;
        }}
        .validation-details {{
            padding: 15px 20px;
            border-bottom: 1px solid var(--border-color);
            background: #f0f9ff;
        }}
        .validation-details h4 {{
            margin: 0 0 12px 0;
            color: #0369a1;
            font-size: 14px;
        }}
        .validation-status {{
            padding: 4px 12px;
            border-radius: 20px;
            font-size: 12px;
            font-weight: 600;
        }}
        .validation-status.passed {{
            background: #d1fae5;
            color: #059669;
        }}
        .validation-status.failed {{
            background: #fee2e2;
            color: #dc2626;
        }}
        .db-details {{
            padding: 15px 20px;
            border-bottom: 1px solid var(--border-color);
            background: #f0fdf4;
        }}
        .db-details h4 {{
            margin: 0 0 12px 0;
            color: #166534;
            font-size: 14px;
        }}
        .code-block.small {{
            background: #1e293b;
            color: #e2e8f0;
            padding: 8px;
            border-radius: 6px;
            font-family: 'Monaco', 'Consolas', monospace;
            font-size: 11px;
            overflow-x: auto;
            margin: 4px 0;
            white-space: pre-wrap;
            word-break: break-word;
            max-height: 150px;
            overflow-y: auto;
        }}
        /* 数组结构注释样式 */
        .code-block .array-comment {{
            color: #94a3b8;
            font-style: italic;
        }}
        .code-block .array-field {{
            color: #38bdf8;
        }}
        .code-block .array-empty {{
            color: #fbbf24;
            font-weight: bold;
        }}
        h2 {{
            color: var(--text-primary);
            font-size: 22px;
            margin: 30px 0 20px 0;
        }}
        .timestamp {{
            text-align: right;
            color: var(--text-secondary);
            font-size: 12px;
            margin-top: 30px;
        }}
        /* 滚动到顶部按钮 */
        .scroll-top-btn {{
            position: fixed;
            bottom: 20px;
            right: 20px;
            width: 40px;
            height: 40px;
            border-radius: 50%;
            background: var(--primary-color);
            color: white;
            border: none;
            cursor: pointer;
            display: flex;
            align-items: center;
            justify-content: center;
            font-size: 18px;
            box-shadow: 0 2px 10px rgba(0,0,0,0.2);
            z-index: 1000;
            opacity: 0.8;
            transition: opacity 0.2s;
        }}
        .scroll-top-btn:hover {{
            opacity: 1;
        }}
    </style>
</head>
<body>
    <div class="main-wrapper">
        <!-- 左侧边栏 -->
        <div class="sidebar">
            <div class="sidebar-header">
                <h2>{report_name}</h2>
                <div class="sidebar-stats">
                    <span class="sidebar-stat">{total}个用例</span>
                    <span class="sidebar-stat passed">{summary_passed}通过</span>
                    <span class="sidebar-stat failed">{failed}失败</span>
                </div>
            </div>
            <div class="sidebar-case-list">
{sidebar_html}
            </div>
        </div>

        <!-- 主内容区 -->
        <div class="main-content">
            <div class="container">
                <h1>{report_name} - 测试报告</h1>

                <div class="summary">
                    <h2>测试汇总</h2>
                    <div class="stats">
                        <div class="stat">
                            <div class="number">{total}</div>
                            <div class="label">总数</div>
                        </div>
                        <div class="stat passed">
                            <div class="number">{summary_passed}</div>
                            <div class="label">通过</div>
                        </div>
                        <div class="stat failed">
                            <div class="number">{failed}</div>
                            <div class="label">失败</div>
                        </div>
                        <div class="stat">
                            <div class="number">{pass_rate}%</div>
                            <div class="label">通过率</div>
                        </div>
                    </div>
                </div>

                <h2>测试详情</h2>
{details_html}

                <div class="timestamp">
                    报告生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
                </div>
            </div>
        </div>
    </div>

    <!-- 滚动到顶部按钮 -->
    <button class="scroll-top-btn" onclick="scrollToTop()" title="回到顶部">↑</button>

    <script>
        // 高亮当前选中的用例
        function selectCase(element) {{
            // 移除其他 active 状态
            document.querySelectorAll('.sidebar-case').forEach(el => el.classList.remove('active'));
            // 添加当前 active 状态
            element.classList.add('active');
        }}

        // 滚动监听，高亮可见的用例
        const caseElements = document.querySelectorAll('.case');
        const sidebarLinks = document.querySelectorAll('.sidebar-case');

        function updateActiveCase() {{
            let currentCase = '';

            caseElements.forEach((caseEl, index) => {{
                const rect = caseEl.getBoundingClientRect();
                if (rect.top >= 0 && rect.top <= 200) {{
                    currentCase = 'case-' + index;
                }}
            }});

            sidebarLinks.forEach(link => {{
                link.classList.remove('active');
                if (link.getAttribute('href') === '#' + currentCase) {{
                    link.classList.add('active');
                }}
            }});
        }}

        // 滚动到顶部
        function scrollToTop() {{
            window.scrollTo({{ top: 0, behavior: 'smooth' }});
        }}

        // 监听滚动事件
        window.addEventListener('scroll', updateActiveCase);

        // 初始化时高亮第一个
        if (sidebarLinks.length > 0) {{
            sidebarLinks[0].classList.add('active');
        }}
    </script>
</body>
</html>
"""

        return html_content

    def _update_latest_link(self, link_path: Path, target_dir: Path) -> None:
        """更新 latest 链接

        Args:
            link_path: 链接路径
            target_dir: 目标目录
        """
        if link_path.exists() or link_path.is_symlink():
            link_path.unlink()
        try:
            link_path.symlink_to(target_dir)
        except OSError:
            # Windows 不支持 symlink，复制一份
            latest_dir = self.reports_dir / "latest"
            if latest_dir.exists():
                shutil.rmtree(latest_dir)
            shutil.copytree(target_dir, latest_dir)
