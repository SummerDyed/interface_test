"""
响应分析器测试模块
"""

import pytest
from unittest.mock import Mock

from src.nodes.response_analyzer import ResponseAnalyzer


class TestResponseAnalyzer:
    """响应分析器测试类"""

    @pytest.fixture
    def mock_llm_client(self):
        """Mock LLM 客户端"""
        client = Mock()
        return client

    @pytest.fixture
    def config(self):
        """测试配置"""
        return {
            'llm': {
                'provider': 'minimax',
                'model': 'abab6.5-chat',
            }
        }

    @pytest.fixture
    def analyzer(self, config, mock_llm_client):
        """响应分析器实例"""
        return ResponseAnalyzer(config, mock_llm_client)

    def test_init(self, analyzer, mock_llm_client):
        """测试初始化"""
        assert analyzer.llm_client == mock_llm_client

    def test_init_without_llm_client(self, config):
        """测试无 LLM 客户端初始化"""
        analyzer = ResponseAnalyzer(config, None)
        assert analyzer.llm_client is None

    def test_analyze_execution_failed(self, analyzer):
        """测试执行失败时的分析"""
        case_info = {'case_id': 'TC001', 'expected_result': 'success'}
        execution_result = {
            'success': False,
            'error': 'Connection timeout',
            'status_code': None,
            'body': None,
            'duration_ms': 100,
        }

        result = analyzer.analyze(case_info, execution_result)

        assert result['passed'] is False
        assert 'Connection timeout' in result['reason']

    def test_analyze_success_with_llm(self, analyzer, mock_llm_client):
        """测试 LLM 分析成功"""
        mock_llm_client.structured_output.return_value = {
            'passed': True,
            'reason': '状态码正常',
            'actual_result': '200 OK'
        }

        case_info = {
            'case_id': 'TC001',
            'expected_result': '返回用户信息',
            'expected_status_code': '200',
        }
        execution_result = {
            'success': True,
            'status_code': 200,
            'body': '{"name": "test"}',
            'duration_ms': 100,
        }

        result = analyzer.analyze(case_info, execution_result)

        assert result['passed'] is True
        mock_llm_client.structured_output.assert_called_once()

    def test_analyze_llm_fallback(self, analyzer, mock_llm_client):
        """测试 LLM 调用失败时回退"""
        mock_llm_client.structured_output.side_effect = Exception('API Error')

        case_info = {
            'case_id': 'TC001',
            'expected_result': 'success',
            'expected_status_code': '200',
        }
        execution_result = {
            'success': True,
            'status_code': 200,
            'body': '{}',
            'duration_ms': 100,
        }

        result = analyzer.analyze(case_info, execution_result)

        assert result['passed'] is True
        assert '状态码正常' in result['reason']

    def test_simple_analysis_success(self, analyzer):
        """测试简单分析 - 成功"""
        result = analyzer._simple_analysis(200, 'success', 1000)

        assert result['passed'] is True
        assert '状态码正常' in result['reason']

    def test_simple_analysis_server_error(self, analyzer):
        """测试简单分析 - 服务器错误"""
        result = analyzer._simple_analysis(500, 'success', 100)

        assert result['passed'] is False
        assert '服务器错误' in result['reason']

    def test_simple_analysis_redirect(self, analyzer):
        """测试简单分析 - 重定向"""
        result = analyzer._simple_analysis(301, 'success', 100)

        assert result['passed'] is False
        assert '重定向' in result['reason']

    def test_simple_analysis_client_error(self, analyzer):
        """测试简单分析 - 客户端错误"""
        result = analyzer._simple_analysis(404, 'success', 100)

        assert result['passed'] is True  # 4xx 视为通过（业务判断）
        assert '状态码 404' in result['reason']

    def test_simple_analysis_timeout(self, analyzer):
        """测试简单分析 - 超时"""
        result = analyzer._simple_analysis(200, 'success', 6000)

        assert result['passed'] is True
        assert '执行时间较长' in result['reason']

    def test_simple_analysis_none_status(self, analyzer):
        """测试简单分析 - 空状态码"""
        result = analyzer._simple_analysis(None, 'success', 100)

        assert result['passed'] is False
        assert '无法获取状态码' in result['reason']

    def test_validate_result_valid(self, analyzer):
        """测试验证有效结果"""
        result = analyzer._validate_result({
            'passed': True,
            'reason': 'OK',
            'actual_result': '200'
        })

        assert result['passed'] is True

    def test_validate_result_missing_fields(self, analyzer):
        """测试验证缺失字段的结果"""
        result = analyzer._validate_result({'some_field': 'value'})

        assert result['passed'] is False
        assert result['reason'] == 'LLM 返回结果格式异常'

    def test_validate_result_not_dict(self, analyzer):
        """测试验证非字典结果"""
        result = analyzer._validate_result("invalid")

        assert result['passed'] is False

    def test_build_prompt(self, analyzer):
        """测试构建提示词"""
        prompt = analyzer._build_prompt(
            case_id='TC001',
            expected_result='返回用户列表',
            expected_status_code='200',
            actual_status_code=200,
            actual_response='{"users": [{"id": 1}]}',
            duration=150,
        )

        assert 'TC001' in prompt
        assert '返回用户列表' in prompt
        assert '200' in prompt

    def test_build_prompt_truncate_long_response(self, analyzer):
        """测试构建提示词时截断长响应"""
        long_response = '{"data": "' + 'x' * 3000 + '"}'
        prompt = analyzer._build_prompt(
            case_id='TC001',
            expected_result='test',
            expected_status_code='200',
            actual_status_code=200,
            actual_response=long_response,
            duration=100,
        )

        # 响应应该被截断并包含截断标记
        assert '(已截断)' in prompt

    def test_build_prompt_none_status(self, analyzer):
        """测试构建提示词时状态码为空"""
        prompt = analyzer._build_prompt(
            case_id='TC001',
            expected_result='test',
            expected_status_code='200',
            actual_status_code=None,
            actual_response='{}',
            duration=100,
        )

        assert 'N/A' in prompt

    def test_analyze_with_none_status(self, analyzer, mock_llm_client):
        """测试分析空状态码"""
        mock_llm_client.structured_output.return_value = {
            'passed': False,
            'reason': 'Status code missing',
            'actual_result': ''
        }

        case_info = {'case_id': 'TC001', 'expected_result': 'test'}
        execution_result = {
            'success': True,
            'status_code': None,
            'body': '{}',
            'duration_ms': 100,
        }

        result = analyzer.analyze(case_info, execution_result)

        assert result['passed'] is False

    def test_analyze_empty_response(self, analyzer, mock_llm_client):
        """测试分析空响应"""
        mock_llm_client.structured_output.return_value = {
            'passed': True,
            'reason': 'Response valid',
            'actual_result': 'Empty response'
        }

        case_info = {'case_id': 'TC001', 'expected_result': 'empty ok'}
        execution_result = {
            'success': True,
            'status_code': 200,
            'body': '',
            'duration_ms': 50,
        }

        result = analyzer.analyze(case_info, execution_result)

        assert result['passed'] is True
