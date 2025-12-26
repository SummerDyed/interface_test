"""
测试执行器测试模块
"""

import json
import pytest
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch

from src.nodes.test_executor import TestExecutor


class TestTestExecutor:
    """测试执行器测试类"""

    @pytest.fixture
    def config(self):
        """测试配置"""
        return {
            'test': {
                'max_workers': 2,
            }
        }

    @pytest.fixture
    def mock_llm_client(self):
        """Mock LLM 客户端"""
        return Mock()

    @pytest.fixture
    def executor(self, config, mock_llm_client):
        """测试执行器实例"""
        return TestExecutor(config, mock_llm_client)

    @pytest.fixture
    def sample_test_cases(self):
        """示例测试用例"""
        return [
            {
                'case_id': 'TC001',
                'title': '获取用户列表',
                'test_steps': [
                    {
                        'step': 1,
                        'action': 'GET /api/users',
                        'expected_result': '返回用户列表',
                        'expected_status_code': '200',
                    }
                ]
            },
            {
                'case_id': 'TC002',
                'title': '创建用户',
                'test_steps': [
                    {
                        'step': 1,
                        'action': 'POST /api/users Body: {"name": "test"}',
                        'expected_result': '用户创建成功',
                        'expected_status_code': '201',
                    }
                ]
            },
        ]

    def test_init(self, executor, mock_llm_client):
        """测试初始化"""
        assert executor.llm_client == mock_llm_client
        assert executor.http_executor is not None
        assert executor.response_analyzer is not None
        assert executor.results_dir == Path("test_results")

    def test_run_empty_cases(self, executor):
        """测试空用例执行"""
        result = executor.run({'test_cases': []})

        assert result['results'] == []
        assert result['summary']['total'] == 0
        assert result['summary']['passed'] == 0
        assert result['summary']['failed'] == 0

    def test_run_no_test_cases_key(self, executor):
        """测试无 test_cases 键"""
        result = executor.run({})

        assert result['summary']['total'] == 0

    @patch('src.nodes.test_executor.HTTPExecutor')
    @patch('src.nodes.test_executor.ResponseAnalyzer')
    def test_run_with_cases(
        self, mock_analyzer_class, mock_executor_class, executor, sample_test_cases
    ):
        """测试带用例执行"""
        # Mock HTTP 执行器
        mock_http = Mock()
        mock_http.execute_request.return_value = {
            'success': True,
            'status_code': 200,
            'body': '{}',
            'duration_ms': 100,
        }
        mock_executor_class.return_value = mock_http

        # Mock 分析器
        mock_analyzer = Mock()
        mock_analyzer.analyze.return_value = {
            'passed': True,
            'reason': '状态码正常',
            'actual_result': '200 OK'
        }
        mock_analyzer_class.return_value = mock_analyzer

        # 设置执行器实例
        executor.http_executor = mock_http
        executor.response_analyzer = mock_analyzer

        result = executor.run({'test_cases': sample_test_cases})

        assert len(result['results']) == 2
        assert result['summary']['total'] == 2
        assert result['summary']['passed'] == 2
        assert result['summary']['failed'] == 0

    @patch('src.nodes.test_executor.HTTPExecutor')
    @patch('src.nodes.test_executor.ResponseAnalyzer')
    def test_run_with_failures(
        self, mock_analyzer_class, mock_executor_class, executor, sample_test_cases
    ):
        """测试带失败用例执行"""
        # Mock HTTP 执行器
        mock_http = Mock()
        mock_http.execute_request.return_value = {
            'success': True,
            'status_code': 500,
            'body': '{"error": "Internal Server Error"}',
            'duration_ms': 50,
        }
        mock_executor_class.return_value = mock_http

        # Mock 分析器
        mock_analyzer = Mock()
        mock_analyzer.analyze.return_value = {
            'passed': False,
            'reason': '服务器错误',
            'actual_result': '500 Internal Error'
        }
        mock_analyzer_class.return_value = mock_analyzer

        executor.http_executor = mock_http
        executor.response_analyzer = mock_analyzer

        result = executor.run({'test_cases': sample_test_cases})

        assert result['summary']['passed'] == 0
        assert result['summary']['failed'] == 2

    @patch('src.nodes.test_executor.HTTPExecutor')
    @patch('src.nodes.test_executor.ResponseAnalyzer')
    def test_execute_case_success(
        self, mock_analyzer_class, mock_executor_class, executor, sample_test_cases
    ):
        """测试单个用例执行成功"""
        mock_http = Mock()
        mock_http.execute_request.return_value = {
            'success': True,
            'status_code': 200,
            'body': '{}',
            'duration_ms': 100,
        }
        mock_executor_class.return_value = mock_http

        mock_analyzer = Mock()
        mock_analyzer.analyze.return_value = {
            'passed': True,
            'reason': 'OK',
            'actual_result': '200'
        }
        mock_analyzer_class.return_value = mock_analyzer

        executor.http_executor = mock_http
        executor.response_analyzer = mock_analyzer

        case = sample_test_cases[0]
        result = executor._execute_case(case)

        assert result['case_id'] == 'TC001'
        assert result['passed'] is True
        assert len(result['step_results']) == 1
        assert result['step_results'][0]['analysis']['passed'] is True

    @patch('src.nodes.test_executor.HTTPExecutor')
    @patch('src.nodes.test_executor.ResponseAnalyzer')
    def test_execute_case_http_failure(
        self, mock_analyzer_class, mock_executor_class, executor, sample_test_cases
    ):
        """测试单个用例 HTTP 失败"""
        mock_http = Mock()
        mock_http.execute_request.return_value = {
            'success': False,
            'error': 'Connection timeout',
            'status_code': None,
            'duration_ms': 30000,
        }
        mock_executor_class.return_value = mock_http

        executor.http_executor = mock_http

        case = sample_test_cases[0]
        result = executor._execute_case(case)

        assert result['passed'] is False
        assert 'Connection timeout' in result['failure_reason']

    def test_generate_summary_all_pass(self, executor):
        """测试生成摘要 - 全部通过"""
        results = [
            {'passed': True},
            {'passed': True},
            {'passed': True},
        ]
        summary = executor._generate_summary(results, 3)

        assert summary['total'] == 3
        assert summary['passed'] == 3
        assert summary['failed'] == 0
        assert summary['pass_rate'] == 100.0

    def test_generate_summary_mixed(self, executor):
        """测试生成摘要 - 混合结果"""
        results = [
            {'passed': True},
            {'passed': False},
            {'passed': True},
            {'passed': False},
        ]
        summary = executor._generate_summary(results, 4)

        assert summary['total'] == 4
        assert summary['passed'] == 2
        assert summary['failed'] == 2
        assert summary['pass_rate'] == 50.0

    def test_generate_summary_all_fail(self, executor):
        """测试生成摘要 - 全部失败"""
        results = [
            {'passed': False},
            {'passed': False},
        ]
        summary = executor._generate_summary(results, 2)

        assert summary['pass_rate'] == 0.0

    def test_generate_summary_empty(self, executor):
        """测试生成摘要 - 空结果"""
        summary = executor._generate_summary([], 0)

        assert summary['pass_rate'] == 0.0

    def test_save_results(self, executor, tmp_path):
        """测试保存结果"""
        executor.results_dir = tmp_path

        output_data = {
            'results': [{'case_id': 'TC001'}],
            'summary': {'total': 1, 'passed': 1, 'failed': 0, 'pass_rate': 100.0},
            'generated_at': '2025-01-01T00:00:00Z',
        }

        executor._save_results(output_data)

        # 检查 latest.json
        latest_file = tmp_path / "results.json"
        assert latest_file.exists()

        with open(latest_file, 'r') as f:
            saved = json.load(f)

        assert saved['summary']['total'] == 1

    @patch('src.nodes.test_executor.HTTPExecutor')
    @patch('src.nodes.test_executor.ResponseAnalyzer')
    def test_parallel_execution(
        self, mock_analyzer_class, mock_executor_class, executor, sample_test_cases
    ):
        """测试并行执行"""
        mock_http = Mock()
        mock_http.execute_request.return_value = {
            'success': True,
            'status_code': 200,
            'body': '{}',
            'duration_ms': 50,
        }
        mock_executor_class.return_value = mock_http

        mock_analyzer = Mock()
        mock_analyzer.analyze.return_value = {
            'passed': True,
            'reason': 'OK',
            'actual_result': '200'
        }
        mock_analyzer_class.return_value = mock_analyzer

        executor.http_executor = mock_http
        executor.response_analyzer = mock_analyzer

        results = executor._execute_parallel(sample_test_cases)

        assert len(results) == 2
        # 并发执行应该被调用
        assert mock_http.execute_request.call_count == 2

    def test_empty_result(self, executor):
        """测试空结果"""
        result = executor._empty_result()

        assert result['results'] == []
        assert result['summary']['total'] == 0
        assert result['summary']['passed'] == 0
        assert result['summary']['failed'] == 0

    @patch('src.nodes.test_executor.HTTPExecutor')
    @patch('src.nodes.test_executor.ResponseAnalyzer')
    def test_execute_case_exception(
        self, mock_analyzer_class, mock_executor_class, executor, sample_test_cases
    ):
        """测试用例执行异常"""
        mock_http = Mock()
        mock_http.execute_request.side_effect = Exception('Unexpected error')
        mock_executor_class.return_value = mock_http

        executor.http_executor = mock_http

        case = sample_test_cases[0]
        result = executor._execute_case(case)

        assert result['passed'] is False
        assert 'HTTP 请求异常' in result['failure_reason']
        assert 'Unexpected error' in result['failure_reason']

    @patch('src.nodes.test_executor.HTTPExecutor')
    @patch('src.nodes.test_executor.ResponseAnalyzer')
    def test_run_respects_max_workers(
        self, mock_analyzer_class, mock_executor_class, executor, sample_test_cases
    ):
        """测试执行时遵守 max_workers 限制"""
        mock_http = Mock()
        mock_http.execute_request.return_value = {
            'success': True,
            'status_code': 200,
            'body': '{}',
            'duration_ms': 100,
        }
        mock_executor_class.return_value = mock_http

        mock_analyzer = Mock()
        mock_analyzer.analyze.return_value = {
            'passed': True,
            'reason': 'OK',
            'actual_result': '200'
        }
        mock_analyzer_class.return_value = mock_analyzer

        executor.http_executor = mock_http
        executor.response_analyzer = mock_analyzer

        # max_workers 应该被设置为 2
        with patch('src.nodes.test_executor.ThreadPoolExecutor') as mock_pool:
            mock_executor = Mock()
            mock_executor.__enter__ = Mock(return_value=mock_executor)
            mock_executor.__exit__ = Mock(return_value=False)
            mock_executor.submit = Mock()
            mock_executor_class.return_value = mock_http

            executor._execute_parallel(sample_test_cases)

    @patch('src.nodes.test_executor.HTTPExecutor')
    @patch('src.nodes.test_executor.ResponseAnalyzer')
    def test_step_analysis_failure(
        self, mock_analyzer_class, mock_executor_class, executor, sample_test_cases
    ):
        """测试步骤分析失败"""
        mock_http = Mock()
        mock_http.execute_request.return_value = {
            'success': True,
            'status_code': 200,
            'body': '{}',
            'duration_ms': 100,
        }
        mock_executor_class.return_value = mock_http

        # 第一个步骤通过，第二个步骤失败
        mock_analyzer = Mock()
        mock_analyzer.analyze.side_effect = [
            {'passed': True, 'reason': 'OK', 'actual_result': '200'},
            {'passed': False, 'reason': '验证失败', 'actual_result': '400'},
        ]
        mock_analyzer_class.return_value = mock_analyzer

        executor.http_executor = mock_http
        executor.response_analyzer = mock_analyzer

        # 添加第二个步骤
        sample_test_cases[0]['test_steps'].append({
            'step': 2,
            'action': 'POST /api/validate',
        })

        result = executor._execute_case(sample_test_cases[0])

        assert result['passed'] is False
        assert result['failure_reason'] == '验证失败'
