"""
HTTP 执行器测试模块
"""

import pytest
from unittest.mock import Mock, patch, MagicMock

from src.nodes.http_executor import HTTPExecutor


class TestHTTPExecutor:
    """HTTP 执行器测试类"""

    @pytest.fixture
    def config(self):
        """测试配置"""
        return {
            'auth': {
                'default_token': 'test_token_123',
                'token_header': 'Authorization',
                'token_prefix': 'Bearer ',
            },
            'test': {
                'http_timeout': 30,
            }
        }

    @pytest.fixture
    def executor(self, config):
        """HTTP 执行器实例"""
        return HTTPExecutor(config)

    def test_init(self, executor, config):
        """测试初始化"""
        assert executor.default_token == 'test_token_123'
        assert executor.token_header == 'Authorization'
        assert executor.token_prefix == 'Bearer '
        assert executor.timeout == 30

    def test_init_with_empty_config(self):
        """测试空配置初始化"""
        executor = HTTPExecutor({})
        assert executor.default_token == ''
        assert executor.timeout == 30

    def test_parse_action_get(self, executor):
        """测试解析 GET 请求"""
        action = "发送HTTP请求: GET /api/users"
        method, url, headers, body = executor._parse_action(action)

        assert method == 'GET'
        assert url == '/api/users'
        assert headers == {}
        assert body is None

    def test_parse_action_post_with_body(self, executor):
        """测试解析 POST 请求带 Body"""
        action = '发送HTTP请求: POST /api/users Body: {"name": "test"}'
        method, url, headers, body = executor._parse_action(action)

        assert method == 'POST'
        assert url == '/api/users'
        assert body == {'name': 'test'}

    def test_parse_action_with_headers(self, executor):
        """测试解析带 Headers 的请求"""
        action = '发送HTTP请求: GET /api/users Headers: {"X-Custom": "value"}'
        method, url, headers, body = executor._parse_action(action)

        assert method == 'GET'
        assert headers.get('X-Custom') == 'value'

    def test_parse_action_put(self, executor):
        """测试解析 PUT 请求"""
        action = "更新用户: PUT /api/users/1"
        method, url, headers, body = executor._parse_action(action)

        assert method == 'PUT'
        assert url == '/api/users/1'

    def test_parse_action_delete(self, executor):
        """测试解析 DELETE 请求"""
        action = "删除用户: DELETE /api/users/1"
        method, url, headers, body = executor._parse_action(action)

        assert method == 'DELETE'
        assert url == '/api/users/1'

    def test_parse_action_patch(self, executor):
        """测试解析 PATCH 请求"""
        action = "部分更新: PATCH /api/users/1 Body: {\"name\": \"new\"}"
        method, url, headers, body = executor._parse_action(action)

        assert method == 'PATCH'

    def test_parse_action_lowercase(self, executor):
        """测试解析小写方法名"""
        action = "get /api/users"
        method, url, headers, body = executor._parse_action(action)

        assert method == 'GET'

    def test_parse_action_empty(self, executor):
        """测试解析空 action"""
        method, url, headers, body = executor._parse_action('')

        assert method == 'GET'
        assert url == ''

    def test_build_headers(self, executor):
        """测试构建请求头"""
        custom = {'X-Custom': 'value'}
        headers = executor._build_headers(custom)

        assert headers['Content-Type'] == 'application/json'
        assert headers['Accept'] == 'application/json'
        assert headers['Authorization'] == 'Bearer test_token_123'
        assert headers['X-Custom'] == 'value'

    def test_build_headers_no_token(self, executor):
        """测试无 Token 时构建请求头"""
        executor.default_token = ''
        headers = executor._build_headers({})

        assert 'Authorization' not in headers

    @patch('src.nodes.http_executor.requests.get')
    def test_send_request_get_success(self, mock_get, executor):
        """测试 GET 请求成功"""
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.text = '{"success": true}'
        mock_response.headers = {'Content-Type': 'application/json'}
        mock_get.return_value = mock_response

        result = executor._send_request('GET', 'http://test.com/api', {}, None)

        assert result['success'] is True
        assert result['status_code'] == 200
        assert result['body'] == '{"success": true}'
        mock_get.assert_called_once()

    @patch('src.nodes.http_executor.requests.post')
    def test_send_request_post_success(self, mock_post, executor):
        """测试 POST 请求成功"""
        import requests as req
        mock_response = Mock()
        mock_response.status_code = 201
        mock_response.text = '{"id": 1}'
        mock_response.headers = {}
        mock_post.return_value = mock_response

        result = executor._send_request('POST', 'http://test.com/api', {}, {'name': 'test'})

        assert result['success'] is True
        assert result['status_code'] == 201

    @patch('src.nodes.http_executor.requests.get')
    def test_send_request_timeout(self, mock_get, executor):
        """测试请求超时"""
        import requests as req
        mock_get.side_effect = req.exceptions.Timeout()

        result = executor._send_request('GET', 'http://test.com/api', {}, None)

        assert result['success'] is False
        assert result['error'] == '请求超时'
        assert result.get('is_timeout') is True

    @patch('src.nodes.http_executor.requests.get')
    def test_send_request_connection_error(self, mock_get, executor):
        """测试连接错误"""
        import requests as req
        mock_get.side_effect = req.exceptions.ConnectionError('Connection refused')

        result = executor._send_request('GET', 'http://test.com/api', {}, None)

        assert result['success'] is False
        assert 'Connection refused' in result['error']

    @patch('src.nodes.http_executor.requests.get')
    def test_send_request_unsupported_method(self, mock_get, executor):
        """测试不支持的方法"""
        result = executor._send_request('OPTIONS', 'http://test.com/api', {}, None)

        assert result['success'] is False
        assert '不支持的 HTTP 方法' in result['error']

    @patch('src.nodes.http_executor.requests.get')
    def test_execute_request_with_base_url(self, mock_get, executor):
        """测试带 base_url 的请求执行"""
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.text = '{}'
        mock_response.headers = {}
        mock_get.return_value = mock_response

        result = executor.execute_request(
            {'action': 'GET /api/users'},
            base_url='http://base.com'
        )

        assert result['success'] is True
        mock_get.assert_called_once()
        call_args = mock_get.call_args
        assert 'http://base.com/api/users' in call_args[0][0]

    @patch('src.nodes.http_executor.requests.get')
    def test_execute_request_full_url(self, mock_get, executor):
        """测试完整 URL 的请求执行"""
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.text = '{}'
        mock_response.headers = {}
        mock_get.return_value = mock_response

        result = executor.execute_request(
            {'action': 'GET http://full.com/api/users'},
            base_url='http://base.com'
        )

        assert result['success'] is True
        call_args = mock_get.call_args
        assert call_args[0][0] == 'http://full.com/api/users'

    def test_create_success_result(self, executor):
        """测试创建成功结果"""
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.text = '{"data": 1}'
        mock_response.headers = {'Content-Type': 'application/json'}

        result = executor._create_success_result(mock_response)

        assert result['success'] is True
        assert result['status_code'] == 200
        assert result['body'] == '{"data": 1}'
        assert result['error'] is None

    def test_create_error_result(self, executor):
        """测试创建错误结果"""
        result = executor._create_error_result('Test error')

        assert result['success'] is False
        assert result['status_code'] is None
        assert result['body'] is None
        assert result['error'] == 'Test error'
