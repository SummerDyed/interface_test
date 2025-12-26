"""
通知模块

实现 Webhook 通知功能。
"""

from datetime import datetime
from typing import Optional
import requests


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
