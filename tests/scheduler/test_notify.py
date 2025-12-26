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


class TestNotificationType:
    """NotificationType 测试类"""

    def test_notification_types(self):
        """测试通知类型枚举"""
        from scheduler.notify import NotificationType

        assert NotificationType.STARTED.value == "started"
        assert NotificationType.STOPPED.value == "stopped"
        assert NotificationType.SUCCESS.value == "success"
        assert NotificationType.FAILED.value == "failed"
        assert NotificationType.SKIPPED.value == "skipped"


class TestNotificationPayload:
    """NotificationPayload 测试类"""

    def test_create_payload(self):
        """测试创建通知载荷"""
        from scheduler.notify import NotificationPayload

        payload = NotificationPayload(
            type="success",
            timestamp="2025-12-26T10:00:00",
            status="success",
            message="测试执行成功",
            details={"error": None}
        )

        assert payload.type == "success"
        assert payload.status == "success"
        assert payload.details["error"] is None


class TestEnhancedNotificationManager:
    """EnhancedNotificationManager 测试类"""

    def test_init(self):
        """测试初始化"""
        from scheduler.notify import EnhancedNotificationManager

        manager = EnhancedNotificationManager(
            webhook_url="https://example.com/webhook",
            max_retries=3,
            retry_delay=5,
            timeout=30
        )

        assert manager.webhook_url == "https://example.com/webhook"
        assert manager.max_retries == 3
        assert manager.retry_delay == 5
        assert manager.timeout == 30

    @patch('scheduler.notify.requests.post')
    def test_send_success(self, mock_post):
        """测试发送成功通知"""
        from scheduler.notify import EnhancedNotificationManager, NotificationType

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_post.return_value = mock_response

        manager = EnhancedNotificationManager("https://example.com/webhook")
        result = manager.send(
            NotificationType.SUCCESS,
            "测试执行成功",
            {"error": None}
        )

        assert result is True
        mock_post.assert_called_once()

    @patch('scheduler.notify.requests.post')
    def test_send_failure_no_retry(self, mock_post):
        """测试发送失败通知（不重试）"""
        from scheduler.notify import EnhancedNotificationManager, NotificationType

        mock_response = MagicMock()
        mock_response.status_code = 500
        mock_post.return_value = mock_response

        manager = EnhancedNotificationManager(
            "https://example.com/webhook",
            max_retries=0
        )
        result = manager.send(NotificationType.FAILED, "测试失败")

        assert result is False
        mock_post.assert_called_once()

    @patch('scheduler.notify.requests.post')
    def test_send_no_webhook_url(self, mock_post):
        """测试未配置 Webhook URL"""
        from scheduler.notify import EnhancedNotificationManager, NotificationType

        manager = EnhancedNotificationManager("")
        result = manager.send(NotificationType.SUCCESS, "消息")

        assert result is False
        mock_post.assert_not_called()

    @patch('scheduler.notify.requests.post')
    def test_send_execution_result_success(self, mock_post):
        """测试发送执行成功结果"""
        from scheduler.notify import EnhancedNotificationManager

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_post.return_value = mock_response

        manager = EnhancedNotificationManager("https://example.com/webhook")
        result = manager.send_execution_result(True, None)

        assert result is True

    @patch('scheduler.notify.requests.post')
    def test_send_execution_result_failure(self, mock_post):
        """测试发送执行失败结果"""
        from scheduler.notify import EnhancedNotificationManager

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_post.return_value = mock_response

        manager = EnhancedNotificationManager("https://example.com/webhook")
        result = manager.send_execution_result(False, "Connection timeout")

        assert result is True

    @patch('scheduler.notify.requests.post')
    def test_send_started(self, mock_post):
        """测试发送启动通知"""
        from scheduler.notify import EnhancedNotificationManager

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_post.return_value = mock_response

        manager = EnhancedNotificationManager("https://example.com/webhook")
        result = manager.send_started()

        assert result is True

    @patch('scheduler.notify.requests.post')
    def test_send_stopped(self, mock_post):
        """测试发送停止通知"""
        from scheduler.notify import EnhancedNotificationManager

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_post.return_value = mock_response

        manager = EnhancedNotificationManager("https://example.com/webhook")
        result = manager.send_stopped()

        assert result is True
