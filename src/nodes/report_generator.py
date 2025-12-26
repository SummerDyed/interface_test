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

    def run(self, test_results: Dict[str, Any]) -> None:
        """生成测试报告

        Args:
            test_results: 测试结果数据
        """
        print("开始生成测试报告...")

        # 确保结果目录存在
        self.results_dir.mkdir(parents=True, exist_ok=True)

        # 生成 Allure XML
        allure_results_dir = self.converter.convert(test_results)

        # 生成时间戳目录
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        report_output_dir = self.reports_dir / f"report_{timestamp}"

        # 调用 allure generate
        self._generate_report(allure_results_dir, report_output_dir)

        # 复制 latest 链接
        self._update_latest_link(report_output_dir)

        print(f"测试报告已生成: {report_output_dir}")
        print(f"查看报告: 打开 {report_output_dir}/index.html")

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

    def _generate_simple_report(self, results_dir: str, output_dir: Path) -> None:  # pylint: disable=unused-argument
        """生成简单的 HTML 报告（Allure 不可用时）

        Args:
            results_dir: 测试结果目录
            output_dir: 报告输出目录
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
        html_content = self._build_html_report(summary, results)

        with open(output_dir / "index.html", 'w', encoding='utf-8') as f:
            f.write(html_content)

        print(f"简单报告已生成: {output_dir / 'index.html'}")

    def _build_html_report(
        self,
        summary: Dict[str, Any],
        results: List[Dict[str, Any]]
    ) -> str:
        """构建 HTML 报告内容

        Args:
            summary: 测试摘要
            results: 测试结果列表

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

            details_html += f"""
    <div class="case">
        <h3 class="{status_class}">[{case_id}] {title}</h3>
        <p>状态: <span class="{status_class}">{status_text}</span></p>
        <p>失败原因: {failure_reason if failure_reason else 'N/A'}</p>
    </div>
"""

        html_content = f"""<!DOCTYPE html>
<html>
<head>
    <title>API 测试报告</title>
    <style>
        body {{ font-family: Arial, sans-serif; margin: 20px; }}
        .summary {{ background: #f5f5f5; padding: 20px; border-radius: 5px; margin-bottom: 20px; }}
        .passed {{ color: green; }}
        .failed {{ color: red; }}
        table {{ border-collapse: collapse; width: 100%; margin-top: 20px; }}
        th, td {{ border: 1px solid #ddd; padding: 8px; text-align: left; }}
        th {{ background-color: #4CAF50; color: white; }}
        .case {{ margin-bottom: 20px; border: 1px solid #ddd; padding: 10px; border-radius: 5px; }}
        .case h3 {{ margin-top: 0; }}
        .stats {{ display: flex; gap: 20px; margin-bottom: 10px; }}
        .stat {{ padding: 10px 20px; background: #e0e0e0; border-radius: 5px; }}
    </style>
</head>
<body>
    <h1>API 测试报告</h1>

    <div class="summary">
        <h2>汇总</h2>
        <div class="stats">
            <div class="stat">总数: {total}</div>
            <div class="stat passed">通过: {passed}</div>
            <div class="stat failed">失败: {failed}</div>
            <div class="stat">通过率: {pass_rate}%</div>
        </div>
    </div>

    <h2>测试详情</h2>
{details_html}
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
