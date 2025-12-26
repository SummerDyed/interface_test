"""
Allure 转换器单元测试
"""

import os
import pytest
from pathlib import Path
from tempfile import TemporaryDirectory

from src.nodes.allure_converter import AllureConverter


class TestAllureConverter:
    """AllureConverter 单元测试类"""

    @pytest.fixture
    def converter(self, tmp_path):
        """创建 AllureConverter 实例"""
        output_dir = tmp_path / "allure-results"
        return AllureConverter(str(output_dir))

    @pytest.fixture
    def sample_test_results(self):
        """示例测试结果"""
        return {
            'results': [
                {
                    'case_id': 'TC001',
                    'title': '测试用例1',
                    'passed': True,
                    'failure_reason': '',
                    'step_results': [
                        {
                            'step': 1,
                            'execution': {'duration_ms': 100},
                            'analysis': {'passed': True}
                        }
                    ]
                },
                {
                    'case_id': 'TC002',
                    'title': '测试用例2',
                    'passed': False,
                    'failure_reason': '断言失败',
                    'step_results': [
                        {
                            'step': 1,
                            'execution': {'duration_ms': 50},
                            'analysis': {'passed': False}
                        }
                    ]
                }
            ],
            'summary': {
                'total': 2,
                'passed': 1,
                'failed': 1,
                'pass_rate': 50.0
            }
        }

    def test_init(self, converter):
        """测试初始化"""
        # 验证路径已正确设置
        assert str(converter.output_dir).endswith("allure-results")

    def test_convert_creates_output_dir(self, converter, sample_test_results):
        """测试转换创建输出目录"""
        result = converter.convert(sample_test_results)

        assert Path(result).exists()
        assert converter.output_dir.exists()

    def test_convert_creates_test_suite_xml(self, converter, sample_test_results):
        """测试转换生成测试套件 XML"""
        converter.convert(sample_test_results)

        testsuite_file = converter.output_dir / "testsuite.xml"
        assert testsuite_file.exists()

        content = testsuite_file.read_text(encoding='utf-8')
        assert 'test-suite' in content
        assert 'API Test Framework' in content
        assert 'count="2"' in content

    def test_convert_creates_test_case_xml(self, converter, sample_test_results):
        """测试转换生成测试用例 XML"""
        converter.convert(sample_test_results)

        # 应该生成两个测试用例文件
        result_files = list(converter.output_dir.glob("*-result.xml"))
        assert len(result_files) == 2

    def test_convert_with_empty_results(self, converter):
        """测试空结果转换"""
        test_results = {'results': [], 'summary': {'total': 0, 'passed': 0, 'failed': 0}}

        result = converter.convert(test_results)

        assert Path(result).exists()
        testsuite_file = converter.output_dir / "testsuite.xml"
        content = testsuite_file.read_text(encoding='utf-8')
        assert 'count="0"' in content

    def test_escape_xml_basic_chars(self, converter):
        """测试 XML 字符转义"""
        assert converter._escape_xml('&<>"') == '&amp;&lt;&gt;&quot;'

    def test_escape_xml_empty(self, converter):
        """测试空字符串转义"""
        assert converter._escape_xml('') == ''
        assert converter._escape_xml(None) == ''

    def test_escape_xml_with_apostrophe(self, converter):
        """测试单引号转义"""
        assert converter._escape_xml("test's") == "test&apos;s"

    def test_build_steps_xml_with_steps(self, converter):
        """测试步骤 XML 构建"""
        step_results = [
            {'step': 1, 'execution': {'duration_ms': 100}, 'analysis': {'passed': True}},
            {'step': 2, 'execution': {'duration_ms': 50}, 'analysis': {'passed': False}}
        ]

        result = converter._build_steps_xml(step_results, '2025-01-01T00:00:00')

        assert 'Step 1' in result
        assert 'Step 2' in result
        assert 'status="passed"' in result
        assert 'status="failed"' in result

    def test_build_steps_xml_empty(self, converter):
        """测试空步骤 XML"""
        result = converter._build_steps_xml([], '2025-01-01T00:00:00')
        assert result == ''

    def test_convert_handles_special_chars_in_title(self, converter, tmp_path):
        """测试处理标题中的特殊字符"""
        test_results = {
            'results': [
                {
                    'case_id': 'TC003',
                    'title': '测试<特殊>字符&标题',
                    'passed': True,
                    'failure_reason': '',
                    'step_results': []
                }
            ],
            'summary': {'total': 1, 'passed': 1, 'failed': 0}
        }

        converter.convert(test_results)

        result_files = list(converter.output_dir.glob("*-result.xml"))
        assert len(result_files) == 1

        content = result_files[0].read_text(encoding='utf-8')
        assert '&lt;特殊&gt;' in content
        assert '&amp;' in content

    def test_convert_handles_failed_test(self, converter, sample_test_results):
        """测试失败测试用例的 XML 生成"""
        converter.convert(sample_test_results)

        result_files = list(converter.output_dir.glob("*-result.xml"))
        # TC002 是失败的用例
        failed_content = result_files[1].read_text(encoding='utf-8')
        assert 'status="failed"' in failed_content
        assert 'failure' in failed_content


class TestAllureConverterEdgeCases:
    """AllureConverter 边界情况测试类"""

    def test_convert_with_missing_summary_fields(self, tmp_path):
        """测试缺少摘要字段"""
        converter = AllureConverter(str(tmp_path / "allure-results"))
        test_results = {'results': [], 'summary': {}}

        converter.convert(test_results)

        testsuite_file = tmp_path / "allure-results" / "testsuite.xml"
        assert testsuite_file.exists()

    def test_convert_with_missing_case_fields(self, tmp_path):
        """测试缺少用例字段"""
        converter = AllureConverter(str(tmp_path / "allure-results"))
        test_results = {
            'results': [
                {'case_id': 'TC001'},  # 只有 case_id
            ],
            'summary': {'total': 1, 'passed': 0, 'failed': 1}
        }

        result = converter.convert(test_results)
        assert Path(result).exists()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
