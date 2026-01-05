"""
HTTP 请求执行器模块

实现测试用例中 HTTP 请求的发送和响应记录。
"""

import json
import re
import time
from typing import Any, Dict, Optional, Tuple

import requests


class HTTPExecutor:
    """HTTP 请求执行器

    负责解析测试步骤中的 HTTP 请求信息并执行真实的 HTTP 请求。

    Attributes:
        config: 配置字典
        auth_config: 认证配置
        default_token: 默认认证 Token
        token_header: Token 请求头名称
        token_prefix: Token 前缀
        timeout: 请求超时时间（秒）
    """

    def __init__(self, config: Dict[str, Any]) -> None:
        """初始化 HTTP 请求执行器

        Args:
            config: 配置字典，包含 auth 和 test 配置
        """
        self.config = config
        self.auth_config = config.get('auth', {})
        self.default_token = self.auth_config.get('default_token', '')
        self.token_header = self.auth_config.get('token_header', 'Authorization')
        self.token_prefix = self.auth_config.get('token_prefix', 'Bearer ')
        self.timeout = config.get('test', {}).get('http_timeout', 30)

    def execute_request(
        self, test_step: Dict[str, Any], base_url: str = ""
    ) -> Dict[str, Any]:
        """执行单个 HTTP 请求

        Args:
            test_step: 测试步骤，可以是：
                      - 包含 action 字段的字典（旧格式，action 为字符串）
                      - 包含 method/url/params/headers 的字典（新格式）
            base_url: 基础 URL（可选，用于补全相对路径）

        Returns:
            执行结果字典，包含 success、status_code、headers、body、duration_ms、error
        """
        # 判断是新格式还是旧格式
        if 'action' in test_step and isinstance(test_step.get('action'), str):
            # 旧格式：action 为字符串
            action = test_step.get('action', '')
            method, url, headers, body = self._parse_action(action)
        else:
            # 新格式：直接包含 method/url/params/headers
            request = test_step if 'method' in test_step else test_step.get('request', {})
            method = request.get('method', 'GET')
            url = request.get('url', '')
            headers = request.get('headers', {})
            body = request.get('body') or request.get('params', {})

        # 构建完整 URL
        if base_url and url and not url.startswith('http'):
            url = base_url.rstrip('/') + url

        # 构建请求头
        request_headers = self._build_headers(headers)

        # 替换 <token> 占位符为真实 token
        request_headers = self._replace_token_placeholder(request_headers)

        # 发送请求并记录时间
        start_time = time.time()
        result = self._send_request(method, url, request_headers, body)
        duration_ms = int((time.time() - start_time) * 1000)

        result['duration_ms'] = duration_ms
        return result

    def _parse_action(self, action: str) -> Tuple[str, str, Dict[str, str], Optional[Any]]:
        """解析 action 字符串中的 HTTP 请求信息

        Args:
            action: 测试步骤的 action 字段

        Returns:
            (method, url, headers, body) 元组
        """
        method = "GET"
        url = ""
        headers = {}
        body = None

        if not action:
            return method, url, headers, body

        # 解析 HTTP 方法和 URL（使用正则表达式）
        # 支持格式: "POST /api/users" 或 "发送HTTP请求: POST /api/users"
        method_url_pattern = r'(GET|POST|PUT|DELETE|PATCH)\s+(https?://[^\s]+|[^\s]+)'
        method_url_match = re.search(method_url_pattern, action, re.IGNORECASE)
        if method_url_match:
            method = method_url_match.group(1).upper()
            url = method_url_match.group(2).strip()

        # 解析 Headers
        if 'Headers:' in action:
            headers_match = re.search(r'Headers:\s*(\{.*?\})', action, re.DOTALL)
            if headers_match:
                try:
                    headers = json.loads(headers_match.group(1))
                except (json.JSONDecodeError, TypeError):
                    pass

        # 解析 Body
        if 'Body:' in action:
            body_match = re.search(r'Body:\s*(\{.*?\})', action, re.DOTALL)
            if body_match:
                try:
                    body = json.loads(body_match.group(1))
                except (json.JSONDecodeError, TypeError):
                    # 尝试解析非 JSON 格式的 Body
                    body_text = body_match.group(1).strip()
                    if body_text and body_text not in ['{}', '[]']:
                        body = body_text

        return method, url, headers, body

    def _replace_token_placeholder(self, headers: Dict[str, str]) -> Dict[str, str]:
        """替换请求头中的 <token> 占位符为真实 token

        Args:
            headers: 请求头字典

        Returns:
            替换后的请求头字典
        """
        if not headers or not self.default_token:
            return headers

        result = {}
        for key, value in headers.items():
            # 替换 <token> 占位符
            if isinstance(value, str) and '<token>' in value:
                value = value.replace('<token>', self.default_token)
            result[key] = value

        return result

    def _build_headers(self, custom_headers: Dict[str, str]) -> Dict[str, str]:
        """构建 HTTP 请求头

        Args:
            custom_headers: 自定义请求头

        Returns:
            完整的请求头字典
        """
        headers = {
            'Content-Type': 'application/json',
            'Accept': 'application/json',
        }

        # 添加认证 Token
        if self.default_token:
            headers[self.token_header] = f"{self.token_prefix}{self.default_token}"

        # 合并自定义 Header
        if custom_headers:
            headers.update(custom_headers)

        return headers

    def _send_request(
        self, method: str, url: str, headers: Dict[str, str], body: Optional[Any]
    ) -> Dict[str, Any]:
        """发送 HTTP 请求并返回结果

        Args:
            method: HTTP 方法
            url: 请求 URL
            headers: 请求头
            body: 请求体

        Returns:
            执行结果字典
        """
        try:
            if method == 'GET':
                response = requests.get(url, headers=headers, timeout=self.timeout)
            elif method == 'POST':
                response = requests.post(url, headers=headers, json=body, timeout=self.timeout)
            elif method == 'PUT':
                response = requests.put(url, headers=headers, json=body, timeout=self.timeout)
            elif method == 'DELETE':
                response = requests.delete(url, headers=headers, timeout=self.timeout)
            elif method == 'PATCH':
                response = requests.patch(url, headers=headers, json=body, timeout=self.timeout)
            else:
                return self._create_error_result(f"不支持的 HTTP 方法: {method}")

            return self._create_success_result(response)

        except requests.exceptions.Timeout:
            return self._create_error_result("请求超时", is_timeout=True)
        except requests.exceptions.ConnectionError as e:
            return self._create_error_result(f"连接错误: {str(e)}")
        except requests.exceptions.TooManyRedirects:
            return self._create_error_result("重定向过多")
        except requests.exceptions.RequestException as e:
            return self._create_error_result(f"请求异常: {str(e)}")
        except Exception as e:
            return self._create_error_result(f"未知错误: {str(e)}")

    def _create_success_result(self, response: requests.Response) -> Dict[str, Any]:
        """创建成功结果

        Args:
            response: requests.Response 对象

        Returns:
            成功结果字典
        """
        return {
            'success': True,
            'status_code': response.status_code,
            'headers': dict(response.headers),
            'body': response.text,
            'error': None,
        }

    def _create_error_result(
        self, error_message: str, is_timeout: bool = False
    ) -> Dict[str, Any]:
        """创建错误结果

        Args:
            error_message: 错误信息
            is_timeout: 是否为超时错误

        Returns:
            错误结果字典
        """
        return {
            'success': False,
            'status_code': None,
            'headers': None,
            'body': None,
            'error': error_message,
            'is_timeout': is_timeout,
        }
