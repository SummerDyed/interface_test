"""调度器引擎单元测试"""

import pytest
from unittest.mock import patch, MagicMock
from datetime import datetime

from scheduler.engine import SchedulerEngine
from scheduler.config import SchedulerConfig


class TestSchedulerEngine:
    """SchedulerEngine 测试类"""

    @pytest.fixture
    def mock_engine(self):
        """创建模拟引擎"""
        with patch('scheduler.engine.ConfigLoader') as mock_config_loader:
            config = SchedulerConfig(enabled=True, schedule="0 2 * * *")
            mock_config_loader.return_value.load.return_value = config
            mock_config_loader.return_value.validate.return_value = (True, "配置有效")

            engine = SchedulerEngine()
            engine.scheduler = MagicMock()
            engine.state = MagicMock()
            return engine, mock_config_loader

    def test_running_initial_value(self, mock_engine):
        """测试初始运行状态"""
        engine, _ = mock_engine
        assert engine.running is False

    def test_set_job_callback(self, mock_engine):
        """测试设置任务回调"""
        engine, _ = mock_engine
        callback = MagicMock()
        engine.set_job_callback(callback)
        assert engine._job_callback == callback

    def test_status(self, mock_engine):
        """测试获取状态"""
        engine, _ = mock_engine
        engine.state.get_status.return_value = {
            "status": "running",
            "schedule": "0 2 * * *",
        }

        status = engine.status()

        assert status["status"] == "running"
        engine.state.get_status.assert_called_once()

    def test_add_job(self, mock_engine):
        """测试添加任务"""
        engine, _ = mock_engine
        mock_job = MagicMock()
        mock_job.next_run_time = datetime(2025, 12, 27, 2, 0, 0)
        engine.scheduler.get_job.return_value = mock_job

        engine._add_job()

        engine.scheduler.add_job.assert_called_once()
        call_args = engine.scheduler.add_job.call_args
        assert call_args[1]['id'] == 'api_test_job'
        assert call_args[1]['name'] == 'API Test Execution'

    def test_execute_job_with_callback(self, mock_engine):
        """测试执行任务（使用回调）"""
        engine, _ = mock_engine
        mock_job = MagicMock()
        mock_job.next_run_time = datetime(2025, 12, 27, 2, 0, 0)
        engine.scheduler.get_job.return_value = mock_job

        callback = MagicMock()
        engine.set_job_callback(callback)

        success = engine._execute_job()

        assert success is True
        callback.assert_called_once()

    def test_execute_job_failure(self, mock_engine):
        """测试执行任务失败"""
        engine, _ = mock_engine
        mock_job = MagicMock()
        mock_job.next_run_time = datetime(2025, 12, 27, 2, 0, 0)
        engine.scheduler.get_job.return_value = mock_job

        callback = MagicMock(side_effect=Exception("Test error"))
        engine.set_job_callback(callback)

        success = engine._execute_job()

        assert success is False

    def test_job_listener_no_exception(self, mock_engine):
        """测试任务监听器（无异常）"""
        engine, _ = mock_engine
        mock_event = MagicMock()
        mock_event.exception = None

        engine._job_listener(mock_event)  # 不应报错

    def test_job_listener_with_exception(self, mock_engine):
        """测试任务监听器（有异常）"""
        engine, _ = mock_engine
        mock_event = MagicMock()
        mock_event.exception = Exception("Test error")

        engine._job_listener(mock_event)  # 不应报错

    def test_send_notification(self, mock_engine):
        """测试发送通知"""
        engine, _ = mock_engine
        with patch('scheduler.engine.NotificationManager') as mock_class:
            mock_notification = MagicMock()
            mock_notification.send.return_value = True
            mock_class.return_value = mock_notification
            engine.config.webhook_url = "https://example.com/webhook"

            engine._send_notification("success")

            mock_class.assert_called_once_with("https://example.com/webhook")
            mock_notification.send.assert_called_once_with("success", None)

    def test_send_notification_no_url(self, mock_engine):
        """测试未配置 URL 时不发送通知"""
        engine, _ = mock_engine
        with patch('scheduler.engine.NotificationManager') as mock_class:
            engine.config.webhook_url = None

            engine._send_notification("success")

            mock_class.assert_not_called()
