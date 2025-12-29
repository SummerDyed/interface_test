"""
报告生成器模块

调用 Allure 命令生成 HTML 报告，支持优雅降级为简单 HTML 报告。
"""

import json
import shutil
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

from src.nodes.allure_converter import AllureConverter


class ReportGenerator:
    """Allure 报告生成器

    负责生成测试报告，支持 Allure 和简单 HTML 两种格式。

    Attributes:
        results_dir: 测试结果目录
        reports_dir: 报告输出目录
        converter: Allure XML 转换器
    """

    def __init__(
        self,
        results_dir: str = "test_results",
        reports_dir: str = "test_reports"
    ) -> None:
        """初始化报告生成器

        Args:
            results_dir: 测试结果目录
            reports_dir: 报告输出目录
        """
        self.results_dir = Path(results_dir)
        self.reports_dir = Path(reports_dir)
        self.converter = AllureConverter()

    def run(self, test_results: Dict[str, Any] = None) -> None:
        """生成测试报告

        Args:
            test_results: 测试结果数据（可选，如果不传则从结果目录读取）
        """
        print("开始生成测试报告...")

        # 确保结果目录存在
        self.results_dir.mkdir(parents=True, exist_ok=True)

        # 获取所有结果文件
        result_files = list(self.results_dir.glob("results_*.json"))

        if result_files:
            print(f"发现 {len(result_files)} 个独立结果文件")
            # 为每个结果文件生成独立报告
            for result_file in result_files:
                self._generate_report_for_file(result_file)
        else:
            # 如果没有独立结果文件，使用传入的结果数据
            if test_results:
                self._generate_from_data(test_results)
            else:
                # 回退到读取 results.json
                self._generate_simple_report(str(self.results_dir), self.reports_dir / "report_fallback")

    def _generate_report_for_file(self, result_file: Path) -> None:
        """为单个结果文件生成报告

        Args:
            result_file: 结果文件路径
        """
        print(f"  处理结果文件: {result_file.name}")

        with open(result_file, 'r', encoding='utf-8') as f:
            test_results = json.load(f)

        summary = test_results.get('summary', {})
        results = test_results.get('results', [])

        # 生成时间戳
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

        # 从结果文件名提取核心名称：results_技师可预约时间查询.json -> 技师可预约时间查询
        report_name = result_file.name.replace('results_', '').replace('.json', '')

        # 报告目录：report_技师可预约时间查询_时间戳
        report_output_dir = self.reports_dir / f"report_{report_name}_{timestamp}"

        # 生成 HTML 报告，文件名：report_技师可预约时间查询.html
        self._build_and_save_report(summary, results, report_output_dir, report_name)

        # 更新 latest 链接
        latest_link = self.reports_dir / f"latest_{report_name}"
        self._update_single_link(latest_link, report_output_dir)

        print(f"    报告已生成: {report_output_dir}")

    def _generate_from_data(self, test_results: Dict[str, Any]) -> None:
        """从传入数据生成报告

        Args:
            test_results: 测试结果数据
        """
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

        report_output_dir = self.reports_dir / f"report_{report_name}_{timestamp}"

        summary = test_results.get('summary', {})
        results = test_results.get('results', [])

        self._build_and_save_report(summary, results, report_output_dir, report_name)
        self._update_latest_link(report_output_dir)

        print(f"测试报告已生成: {report_output_dir}")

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

        html_content = self._build_html_report(summary, results)

        # HTML 文件名：report_技师可预约时间查询.html
        html_filename = f"report_{report_name}.html"
        with open(report_output_dir / html_filename, 'w', encoding='utf-8') as f:
            f.write(html_content)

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
            latest_dir = self.reports_dir / link_path.name.replace('latest_', 'latest_')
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
        passed = summary.get('passed', 0)
        failed = summary.get('failed', 0)
        pass_rate = summary.get('pass_rate', 0)

        # 构建测试详情 HTML
        details_html = ""
        for result in results:
            status_class = "passed" if result.get('passed') else "failed"
            status_text = "通过" if result.get('passed') else "失败"
            case_id = result.get('case_id', 'N/A')
            title = result.get('title', 'N/A')
            failure_reason = result.get('failure_reason', '')

            # 提取请求和响应详情
            step_results = result.get('step_results', [])
            request_details = ""
            response_details = ""

            for step in step_results:
                step_name = step.get('step', '')
                exec_result = step.get('execution', {})

                if step_name == 'request':
                    # 请求详情
                    url = exec_result.get('url', 'N/A')
                    method = exec_result.get('method', 'N/A')
                    duration = exec_result.get('duration_ms', 0)
                    body = exec_result.get('body', '')
                    params = exec_result.get('params', {})

                    # 获取 token（从 config 或 headers）
                    headers = exec_result.get('headers', {})
                    auth_header = headers.get('Authorization', 'N/A')

                    request_details = f"""
                    <div class="request-details">
                        <h4>请求信息</h4>
                        <table class="details-table">
                            <tr><td class="label">URL</td><td class="value">{url}</td></tr>
                            <tr><td class="label">方法</td><td class="value">{method}</td></tr>
                            <tr><td class="label">耗时</td><td class="value">{duration}ms</td></tr>
                            <tr><td class="label">Token</td><td class="value token">{auth_header[:50]}...{auth_header[-20:] if len(auth_header) > 50 else ''}</td></tr>
                        </table>
                        <details>
                            <summary>请求参数</summary>
                            <pre class="code-block">{json.dumps(params, indent=2, ensure_ascii=False) if params else '无'}</pre>
                        </details>
                        <details>
                            <summary>请求体</summary>
                            <pre class="code-block">{body if body else '无'}</pre>
                        </details>
                    </div>
                    """

                elif step_name == 'response' or 'analysis' in step:
                    # 响应详情
                    status_code = exec_result.get('status_code', 'N/A')
                    resp_body = exec_result.get('body', '')
                    resp_headers = exec_result.get('headers', {})

                    # 格式化响应体
                    try:
                        formatted_body = json.dumps(json.loads(resp_body), indent=2, ensure_ascii=False)
                    except:
                        formatted_body = resp_body

                    response_details = f"""
                    <div class="response-details">
                        <h4>响应信息</h4>
                        <table class="details-table">
                            <tr><td class="label">状态码</td><td class="value">{status_code}</td></tr>
                        </table>
                        <details>
                            <summary>响应体</summary>
                            <pre class="code-block">{formatted_body}</pre>
                        </details>
                    </div>
                    """

            details_html += f"""
    <div class="case {status_class}">
        <div class="case-header">
            <span class="case-id">[{case_id}]</span>
            <span class="case-title">{title}</span>
            <span class="status-badge {status_class}">{status_text}</span>
        </div>
        {request_details}
        {response_details}
        {f'<div class="failure-reason"><strong>失败原因：</strong>{failure_reason}</div>' if failure_reason else ''}
    </div>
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
        }}
        body {{
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif;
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
        .request-details, .response-details {{
            padding: 15px 20px;
            border-bottom: 1px solid var(--border-color);
        }}
        .request-details h4, .response-details h4 {{
            margin: 0 0 12px 0;
            color: var(--primary-color);
            font-size: 14px;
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
    </style>
</head>
<body>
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

        <h2>测试详情</h2>
{details_html}

        <div class="timestamp">
            报告生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
        </div>
    </div>
</body>
</html>
"""

        return html_content

    def _update_latest_link(self, report_output_dir: Path) -> None:
        """更新 latest 链接

        Args:
            report_output_dir: 报告输出目录
        """
        latest_link = self.reports_dir / "latest"
        if latest_link.exists() or latest_link.is_symlink():
            latest_link.unlink()
        try:
            latest_link.symlink_to(report_output_dir)
        except OSError:
            # Windows 不支持 symlink，复制一份
            latest_dir = self.reports_dir / "latest"
            if latest_dir.exists():
                shutil.rmtree(latest_dir)
            shutil.copytree(report_output_dir, latest_dir)
