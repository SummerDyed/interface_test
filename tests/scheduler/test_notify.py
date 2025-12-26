"""调度器通知单元测试"""

import pytest
from unittest.mock import patch, MagicMock

from scheduler.notify import NotificationManager


class TestNotificationManager:
    """NotificationManager 测试类"""

    def test_init(self):
        """测试初始化"""
        manager = NotificationManager("https://example.com/webhook")
        assert manager.webhook_url == "https://example.com/webhook"
        assert manager.timeout == 10

    def test_init_custom_timeout(self):
        """测试自定义超时时间"""
        manager = NotificationManager("https://example.com/webhook", timeout=30)
        assert manager.timeout == 30

    @patch('scheduler.notify.requests.post')
    def test_send_success(self, mock_post):
        """测试发送成功通知"""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_post.return_value = mock_response

        manager = NotificationManager("https://example.com/webhook")
        result = manager.send("success")

        assert result is True
        mock_post.assert_called_once()
        call_args = mock_post.call_args
        assert call_args[1]['json']['status'] == "success"
        assert call_args[1]['json']['event'] == "scheduler_execution"

    @patch('scheduler.notify.requests.post')
    def test_send_failure(self, mock_post):
        """测试发送失败通知"""
        mock_response = MagicMock()
        mock_response.status_code = 500
        mock_post.return_value = mock_response

        manager = NotificationManager("https://example.com/webhook")
        result = manager.send("failed", "Connection error")

        assert result is False
        mock_post.assert_called_once()
        call_args = mock_post.call_args
        assert call_args[1]['json']['status'] == "failed"
        assert call_args[1]['json']['error'] == "Connection error"

    @patch('scheduler.notify.requests.post')
    def test_send_with_error(self, mock_post):
        """测试发送带错误信息的通知"""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_post.return_value = mock_response

        manager = NotificationManager("https://example.com/webhook")
        result = manager.send("failed", "Timeout waiting for response")

        assert result is True
        call_args = mock_post.call_args
        assert call_args[1]['json']['error'] == "Timeout waiting for response"

    @patch('scheduler.notify.requests.post')
    def test_send_no_webhook_url(self, mock_post):
        """测试未配置 Webhook URL"""
        manager = NotificationManager("")
        result = manager.send("success")

        assert result is False
        mock_post.assert_not_called()

    @patch('scheduler.notify.requests.post')
    def test_send_timeout(self, mock_post):
        """测试发送超时"""
        import requests
        mock_post.side_effect = requests.Timeout()

        manager = NotificationManager("https://example.com/webhook")
        result = manager.send("success")

        assert result is False

    @patch('scheduler.notify.requests.post')
    def test_send_request_exception(self, mock_post):
        """测试发送请求异常"""
        import requests
        mock_post.side_effect = requests.RequestException("Network error")

        manager = NotificationManager("https://example.com/webhook")
        result = manager.send("success")

        assert result is False
