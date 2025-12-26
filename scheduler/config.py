"""
调度器配置模块

定义调度器配置数据类和配置加载器。
"""

from dataclasses import dataclass
from typing import Optional


@dataclass
class SchedulerConfig:
    """调度器配置

    Attributes:
        enabled: 是否启用调度器
        mode: 调度模式 (daily/weekly/custom)
        schedule: Cron 表达式
        timezone: 时区
        webhook_url: Webhook 通知地址
        run_now: 是否立即执行一次
    """
    enabled: bool = False
    mode: str = "daily"
    schedule: str = "0 2 * * *"
    timezone: str = "Asia/Shanghai"
    webhook_url: Optional[str] = None
    run_now: bool = False


class ConfigLoader:
    """调度器配置加载器

    从 config.yaml 加载调度器配置。
    """

    def __init__(self, config_path: str = "config.yaml"):
        """初始化配置加载器

        Args:
            config_path: 配置文件路径
        """
        self.config_path = config_path

    def load(self) -> SchedulerConfig:
        """加载调度器配置

        Returns:
            SchedulerConfig: 调度器配置对象
        """
        import yaml
        from pathlib import Path

        config_path = Path(self.config_path)
        if not config_path.exists():
            return SchedulerConfig()

        try:
            with open(config_path, 'r', encoding='utf-8') as f:
                config = yaml.safe_load(f) or {}
        except yaml.YAMLError:
            return SchedulerConfig()

        scheduler_config = config.get('scheduler', {})
        notification_config = scheduler_config.get('notification', {})

        return SchedulerConfig(
            enabled=scheduler_config.get('enabled', False),
            mode=scheduler_config.get('mode', 'daily'),
            schedule=scheduler_config.get('schedule', '0 2 * * *'),
            timezone=scheduler_config.get('timezone', 'Asia/Shanghai'),
            webhook_url=notification_config.get('webhook_url'),
            run_now=scheduler_config.get('run_now', False),
        )

    def validate(self, config: SchedulerConfig) -> tuple[bool, str]:
        """验证配置有效性

        Args:
            config: 调度器配置

        Returns:
            tuple: (是否有效, 验证消息)
        """
        if not config.enabled:
            return True, "调度器未启用"

        if not config.schedule:
            return False, "Cron 表达式不能为空"

        # 验证 Cron 表达式格式（5 个字段）
        try:
            parts = config.schedule.split()
            if len(parts) != 5:
                return False, "Cron 表达式需要 5 个字段"
        except Exception as e:
            return False, f"Cron 表达式格式错误: {e}"

        return True, "配置有效"
