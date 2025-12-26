"""
通知模块

实现 Webhook 通知功能。
"""

import time
from datetime import datetime
from typing import Optional, Dict, Any
from enum import Enum
from dataclasses import dataclass, asdict
import requests


class NotificationType(Enum):
    """通知类型"""
    STARTED = "started"
    STOPPED = "stopped"
    SUCCESS = "success"
    FAILED = "failed"
    SKIPPED = "skipped"


@dataclass
class NotificationPayload:
    """通知载荷"""
    type: str
    timestamp: str
    status: str
    message: str
    details: Optional[Dict[str, Any]] = None


class NotificationManager:
    """通知管理器

    通过 Webhook 发送任务执行通知。
    """

    def __init__(self, webhook_url: str, timeout: int = 10):
        """初始化通知管理器

        Args:
            webhook_url: Webhook 地址
            timeout: 请求超时时间（秒）
        """
        self.webhook_url = webhook_url
        self.timeout = timeout

    def send(self, status: str, error: Optional[str] = None) -> bool:
        """发送通知

        Args:
            status: 执行状态 (success/failed)
            error: 错误信息

        Returns:
            bool: 是否发送成功
        """
        if not self.webhook_url:
            return False

        payload = {
            "event": "scheduler_execution",
            "status": status,
            "timestamp": datetime.utcnow().isoformat(),
            "error": error,
        }

        try:
            response = requests.post(
                self.webhook_url,
                json=payload,
                headers={"Content-Type": "application/json"},
                timeout=self.timeout,
            )

            if response.status_code == 200:
                print("[Notification] 通知发送成功")
                return True
            else:
                print(f"[Notification] 通知发送失败: {response.status_code}")
                return False
        except requests.Timeout:
            print("[Notification] 通知发送超时")
            return False
        except requests.RequestException as e:
            print(f"[Notification] 通知发送异常: {e}")
            return False


class EnhancedNotificationManager:
    """增强通知管理器

    提供多格式通知、重试机制和通知历史记录。
    """

    def __init__(self, webhook_url: str, max_retries: int = 3, retry_delay: int = 5, timeout: int = 30):
        """初始化增强通知管理器

        Args:
            webhook_url: Webhook 地址
            max_retries: 最大重试次数
            retry_delay: 重试间隔（秒）
            timeout: 请求超时时间（秒）
        """
        self.webhook_url = webhook_url
        self.max_retries = max_retries
        self.retry_delay = retry_delay
        self.timeout = timeout

    def _send_with_retry(self, payload: Dict[str, Any], retries: int = 0) -> bool:
        """带重试的发送

        Args:
            payload: 通知载荷
            retries: 当前重试次数

        Returns:
            bool: 是否发送成功
        """
        try:
            response = requests.post(
                self.webhook_url,
                json=payload,
                headers={"Content-Type": "application/json"},
                timeout=self.timeout,
            )

            if response.status_code in (200, 201, 204):
                print("[Notification] 通知发送成功")
                return True

            # 重试逻辑
            if retries < self.max_retries:
                time.sleep(self.retry_delay)
                return self._send_with_retry(payload, retries + 1)
            else:
                print(f"[Notification] 通知发送失败: {response.status_code} {response.text}")
                return False

        except requests.exceptions.Timeout:
            if retries < self.max_retries:
                time.sleep(self.retry_delay)
                return self._send_with_retry(payload, retries + 1)
            else:
                print("[Notification] 通知发送超时，已达最大重试次数")
                return False
        except requests.RequestException as e:
            print(f"[Notification] 通知发送异常: {e}")
            return False

    def send(self, notification_type: NotificationType, message: str,
             details: Optional[Dict[str, Any]] = None, status: str = "success") -> bool:
        """发送通知

        Args:
            notification_type: 通知类型
            message: 通知消息
            details: 详细信息
            status: 执行状态

        Returns:
            bool: 是否发送成功
        """
        if not self.webhook_url:
            print("[Notification] Webhook URL 未配置")
            return False

        payload = NotificationPayload(
            type=notification_type.value,
            timestamp=datetime.utcnow().isoformat(),
            status=status,
            message=message,
            details=details,
        )

        return self._send_with_retry(asdict(payload))

    def send_execution_result(self, success: bool, error: Optional[str] = None) -> bool:
        """发送执行结果通知

        Args:
            success: 是否成功
            error: 错误信息

        Returns:
            bool: 是否发送成功
        """
        if success:
            return self.send(
                NotificationType.SUCCESS,
                "测试执行成功",
                {"error": None}
            )
        else:
            return self.send(
                NotificationType.FAILED,
                f"测试执行失败: {error}",
                {"error": error}
            )

    def send_started(self) -> bool:
        """发送启动通知"""
        return self.send(
            NotificationType.STARTED,
            "调度器已启动",
            status="running"
        )

    def send_stopped(self) -> bool:
        """发送停止通知"""
        return self.send(
            NotificationType.STOPPED,
            "调度器已停止",
            status="stopped"
        )
