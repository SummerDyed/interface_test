"""
报告生成器单元测试
"""

import json
import pytest
from pathlib import Path
from unittest.mock import Mock, patch

from src.nodes.report_generator import ReportGenerator


class TestReportGenerator:
    """ReportGenerator 单元测试类"""

    @pytest.fixture
    def generator(self, tmp_path):
        """创建 ReportGenerator 实例"""
        results_dir = tmp_path / "test_results"
        reports_dir = tmp_path / "test_reports"
        return ReportGenerator(str(results_dir), str(reports_dir))

    @pytest.fixture
    def sample_test_results(self):
        """示例测试结果"""
        return {
            'results': [
                {
                    'case_id': 'TC001',
                    'title': '测试用例1',
                    'passed': True,
                    'failure_reason': ''
                },
                {
                    'case_id': 'TC002',
                    'title': '测试用例2',
                    'passed': False,
                    'failure_reason': '断言失败'
                }
            ],
            'summary': {
                'total': 2,
                'passed': 1,
                'failed': 1,
                'pass_rate': 50.0
            }
        }

    def test_init(self, generator):
        """测试初始化"""
        # 验证路径已正确设置
        assert str(generator.results_dir).endswith("test_results")
        assert str(generator.reports_dir).endswith("test_reports")

    def test_run_creates_reports_dir(self, generator, sample_test_results, tmp_path):
        """测试运行创建报告目录"""
        # 确保目录存在
        generator.results_dir.mkdir(parents=True, exist_ok=True)

        # 创建 results.json
        results_file = generator.results_dir / "results.json"
        with open(results_file, 'w', encoding='utf-8') as f:
            json.dump(sample_test_results, f, ensure_ascii=False)

        generator.run(sample_test_results)

        # 检查报告目录
        report_dirs = list(generator.reports_dir.glob("report_*"))
        assert len(report_dirs) == 1
        assert (report_dirs[0] / "index.html").exists()

    def test_run_creates_simple_report_when_allure_not_available(
        self, generator, sample_test_results, tmp_path
    ):
        """测试 Allure 不可用时生成简单报告"""
        # 确保目录存在
        generator.results_dir.mkdir(parents=True, exist_ok=True)

        # 创建 results.json
        results_file = generator.results_dir / "results.json"
        with open(results_file, 'w', encoding='utf-8') as f:
            json.dump(sample_test_results, f, ensure_ascii=False)

        # 模拟 Allure 不可用
        with patch('src.nodes.report_generator.subprocess.run') as mock_run:
            mock_run.side_effect = FileNotFoundError()

            generator.run(sample_test_results)

        # 检查简单报告已生成
        report_dirs = list(generator.reports_dir.glob("report_*"))
        assert len(report_dirs) == 1
        html_file = report_dirs[0] / "index.html"
        assert html_file.exists()

        content = html_file.read_text(encoding='utf-8')
        assert 'API 测试报告' in content
        assert '总数: 2' in content
        assert '通过: 1' in content
        assert '失败: 1' in content

    def test_run_creates_latest_link(self, generator, sample_test_results, tmp_path):
        """测试创建 latest 链接"""
        # 确保目录存在
        generator.results_dir.mkdir(parents=True, exist_ok=True)

        # 创建 results.json
        results_file = generator.results_dir / "results.json"
        with open(results_file, 'w', encoding='utf-8') as f:
            json.dump(sample_test_results, f, ensure_ascii=False)

        # 模拟 Allure 不可用
        with patch('src.nodes.report_generator.subprocess.run') as mock_run:
            mock_run.side_effect = FileNotFoundError()

            generator.run(sample_test_results)

        latest_link = generator.reports_dir / "latest"
        assert latest_link.exists() or latest_link.is_symlink()

    def test_generate_simple_report_with_empty_results(self, generator, tmp_path):
        """测试空结果生成简单报告"""
        # 不创建 results.json
        output_dir = generator.reports_dir / "report_test"
        output_dir.mkdir(parents=True, exist_ok=True)

        generator._generate_simple_report(str(generator.results_dir), output_dir)

        html_file = output_dir / "index.html"
        assert html_file.exists()

    def test_build_html_report(self, generator):
        """测试 HTML 报告构建"""
        summary = {
            'total': 3,
            'passed': 2,
            'failed': 1,
            'pass_rate': 66.67
        }
        results = [
            {'case_id': 'TC001', 'title': '用例1', 'passed': True, 'failure_reason': ''},
            {'case_id': 'TC002', 'title': '用例2', 'passed': False, 'failure_reason': '错误'},
        ]

        html = generator._build_html_report(summary, results)

        assert 'API 测试报告' in html
        assert '总数: 3' in html
        assert '通过: 2' in html
        assert '失败: 1' in html
        assert 'TC001' in html
        assert 'TC002' in html
        assert '用例1' in html
        assert '用例2' in html

    def test_update_latest_link_symlink(self, generator, tmp_path):
        """测试更新 symlink"""
        # 确保 reports_dir 存在
        generator.reports_dir.mkdir(parents=True, exist_ok=True)

        # 创建报告目录
        report_dir = generator.reports_dir / "report_20251226"
        report_dir.mkdir()
        (report_dir / "index.html").write_text("test")

        latest_link = generator.reports_dir / "latest"
        if latest_link.exists() or latest_link.is_symlink():
            latest_link.unlink()

        # 尝试创建 symlink（可能因权限失败）
        try:
            generator._update_latest_link(report_dir)
            # 如果成功，检查链接
            if latest_link.is_symlink():
                assert latest_link.resolve() == report_dir
        except OSError:
            # Windows 可能不支持 symlink，验证 latest 目录存在
            latest_dir = generator.reports_dir / "latest"
            assert latest_dir.exists()


class TestReportGeneratorEdgeCases:
    """ReportGenerator 边界情况测试类"""

    def test_run_with_missing_results_file(self, tmp_path):
        """测试缺少 results.json"""
        generator = ReportGenerator(
            str(tmp_path / "test_results"),
            str(tmp_path / "test_reports")
        )
        # 不创建 results.json
        test_results = {'results': [], 'summary': {}}

        with patch('src.nodes.report_generator.subprocess.run') as mock_run:
            mock_run.side_effect = FileNotFoundError()

            # 不应抛出异常
            generator.run(test_results)

    def test_build_html_report_empty_results(self, tmp_path):
        """测试空结果 HTML 报告"""
        generator = ReportGenerator(
            str(tmp_path / "test_results"),
            str(tmp_path / "test_reports")
        )

        html = generator._build_html_report({'total': 0, 'passed': 0, 'failed': 0}, [])

        assert 'API 测试报告' in html
        assert '总数: 0' in html

    def test_generate_report_allure_fails(self, tmp_path):
        """测试 Allure 命令失败时的处理"""
        generator = ReportGenerator(
            str(tmp_path / "test_results"),
            str(tmp_path / "test_reports")
        )

        # 确保目录存在
        generator.reports_dir.mkdir(parents=True, exist_ok=True)

        # 模拟 allure 命令失败
        with patch('src.nodes.report_generator.subprocess.run') as mock_run:
            mock_process = Mock()
            mock_process.returncode = 1
            mock_process.stderr = "Allure error"
            mock_run.return_value = mock_process

            output_dir = tmp_path / "test_reports" / "report_test"
            output_dir.mkdir()

            # 应该生成简单报告作为后备
            generator._generate_report(str(generator.results_dir), output_dir)

            # 验证简单报告已生成
            assert (output_dir / "index.html").exists()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
