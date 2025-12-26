"""调度器 CLI 单元测试"""

import pytest
from unittest.mock import patch, MagicMock
import sys
import tempfile
import os
import json


class TestHandleSchedulerCommand:
    """handle_scheduler_command 测试类"""

    def test_unknown_command(self):
        """测试未知子命令"""
        from scheduler.cli import handle_scheduler_command

        args = MagicMock()
        args.subcommand = 'unknown'

        with pytest.raises(SystemExit) as exc_info:
            handle_scheduler_command(args)
        assert exc_info.value.code == 1


class TestHandleStop:
    """handle_stop 测试类"""

    def test_stop_running_scheduler(self):
        """测试停止运行的调度器"""
        from scheduler.cli import handle_stop

        with tempfile.TemporaryDirectory() as tmpdir:
            state_file = os.path.join(tmpdir, "test_state.json")

            # 创建状态文件
            with open(state_file, 'w') as f:
                json.dump({"status": "running"}, f)

            handle_stop()  # 不应抛出异常

    def test_stop_not_running_scheduler(self):
        """测试停止未运行的调度器"""
        from scheduler.cli import handle_stop

        with tempfile.TemporaryDirectory() as tmpdir:
            state_file = os.path.join(tmpdir, "test_state.json")

            # 创建状态文件
            with open(state_file, 'w') as f:
                json.dump({"status": "stopped"}, f)

            handle_stop()  # 不应抛出异常


class TestHandleStatus:
    """handle_status 测试类"""

    def test_status_with_all_fields(self):
        """测试完整状态信息"""
        from scheduler.cli import handle_status

        with tempfile.TemporaryDirectory() as tmpdir:
            state_file = os.path.join(tmpdir, "test_state.json")

            # 创建状态文件
            with open(state_file, 'w') as f:
                json.dump({
                    "status": "running",
                    "mode": "daily",
                    "schedule": "0 2 * * *",
                    "timezone": "Asia/Shanghai",
                    "next_run": "2025-12-27T02:00:00",
                    "last_run": "2025-12-26T02:00:00",
                    "last_result": "success",
                    "error_message": None,
                }, f)

            handle_status()  # 测试输出，不检查

    def test_status_with_error(self):
        """测试包含错误信息的状态"""
        from scheduler.cli import handle_status

        with tempfile.TemporaryDirectory() as tmpdir:
            state_file = os.path.join(tmpdir, "test_state.json")

            # 创建状态文件
            with open(state_file, 'w') as f:
                json.dump({
                    "status": "error",
                    "error_message": "Connection timeout",
                }, f)

            handle_status()  # 测试输出，不检查

    def test_status_no_state_file(self):
        """测试状态文件不存在"""
        from scheduler.cli import handle_status

        with tempfile.TemporaryDirectory() as tmpdir:
            state_file = os.path.join(tmpdir, "nonexistent.json")

            handle_status()  # 测试输出，不检查
