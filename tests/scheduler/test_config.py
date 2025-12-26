"""调度器配置单元测试"""

import tempfile
import os

from scheduler.config import SchedulerConfig, ConfigLoader


class TestSchedulerConfig:
    """SchedulerConfig 测试类"""

    def test_default_values(self):
        """测试默认配置值"""
        config = SchedulerConfig()
        assert config.enabled is False
        assert config.mode == "daily"
        assert config.schedule == "0 2 * * *"
        assert config.timezone == "Asia/Shanghai"
        assert config.webhook_url is None
        assert config.run_now is False

    def test_custom_values(self):
        """测试自定义配置值"""
        config = SchedulerConfig(
            enabled=True,
            mode="weekly",
            schedule="0 3 * * 1",
            timezone="UTC",
            webhook_url="https://example.com/webhook",
            run_now=True,
        )
        assert config.enabled is True
        assert config.mode == "weekly"
        assert config.schedule == "0 3 * * 1"
        assert config.timezone == "UTC"
        assert config.webhook_url == "https://example.com/webhook"
        assert config.run_now is True


class TestConfigLoader:
    """ConfigLoader 测试类"""

    def test_load_default_config(self):
        """测试加载默认配置（文件不存在）"""
        loader = ConfigLoader("/nonexistent/config.yaml")
        config = loader.load()

        assert config.enabled is False
        assert config.mode == "daily"
        assert config.schedule == "0 2 * * *"

    def test_load_valid_config(self):
        """测试加载有效配置文件"""
        config_content = """
scheduler:
  enabled: true
  mode: weekly
  schedule: "0 3 * * 1"
  timezone: "UTC"
  notification:
    webhook_url: "https://example.com/webhook"
  run_now: true
"""
        with tempfile.NamedTemporaryFile(
            mode='w', suffix='.yaml', delete=False
        ) as f:
            f.write(config_content)
            f.flush()
            loader = ConfigLoader(f.name)
            config = loader.load()

        assert config.enabled is True
        assert config.mode == "weekly"
        assert config.schedule == "0 3 * * 1"
        assert config.timezone == "UTC"
        assert config.webhook_url == "https://example.com/webhook"
        assert config.run_now is True

        os.unlink(f.name)

    def test_load_empty_scheduler_section(self):
        """测试加载空的 scheduler 配置节"""
        config_content = """
llm:
  provider: minimax
"""
        with tempfile.NamedTemporaryFile(
            mode='w', suffix='.yaml', delete=False
        ) as f:
            f.write(config_content)
            f.flush()
            loader = ConfigLoader(f.name)
            config = loader.load()

        assert config.enabled is False
        assert config.mode == "daily"
        assert config.schedule == "0 2 * * *"

        os.unlink(f.name)

    def test_validate_disabled_scheduler(self):
        """测试验证未启用的调度器"""
        config = SchedulerConfig(enabled=False)
        loader = ConfigLoader()

        valid, message = loader.validate(config)
        assert valid is True
        assert message == "调度器未启用"

    def test_validate_valid_config(self):
        """测试验证有效的调度器配置"""
        config = SchedulerConfig(
            enabled=True,
            schedule="0 2 * * *",
        )
        loader = ConfigLoader()

        valid, message = loader.validate(config)
        assert valid is True
        assert message == "配置有效"

    def test_validate_empty_schedule(self):
        """测试验证空 Cron 表达式"""
        config = SchedulerConfig(
            enabled=True,
            schedule="",
        )
        loader = ConfigLoader()

        valid, message = loader.validate(config)
        assert valid is False
        assert "Cron 表达式不能为空" in message

    def test_validate_invalid_cron_format(self):
        """测试验证无效的 Cron 格式"""
        config = SchedulerConfig(
            enabled=True,
            schedule="0 2 *",  # 只有 3 个字段
        )
        loader = ConfigLoader()

        valid, message = loader.validate(config)
        assert valid is False
        assert "需要 5 个字段" in message
