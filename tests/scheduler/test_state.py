"""调度器状态管理单元测试"""

import json
import os
import tempfile
from datetime import datetime
from pathlib import Path

from scheduler.state import StateManager


class TestStateManager:
    """StateManager 测试类"""

    def test_init_state_file(self):
        """测试初始化状态文件"""
        with tempfile.TemporaryDirectory() as tmpdir:
            state_file = os.path.join(tmpdir, "test_state.json")
            if os.path.exists(state_file):
                os.unlink(state_file)

            state = StateManager(state_file)

            assert Path(state_file).exists()
            status = state.get_status()
            assert status["status"] == "stopped"

    def test_update_status(self):
        """测试更新状态"""
        with tempfile.TemporaryDirectory() as tmpdir:
            state_file = os.path.join(tmpdir, "test_state.json")
            state = StateManager(state_file)
            state.update_status("running")

            status = state.get_status()
            assert status["status"] == "running"

    def test_update_next_run(self):
        """测试更新下次执行时间"""
        with tempfile.TemporaryDirectory() as tmpdir:
            state_file = os.path.join(tmpdir, "test_state.json")
            state = StateManager(state_file)
            next_run = datetime(2025, 12, 27, 2, 0, 0)
            state.update_next_run(next_run)

            status = state.get_status()
            assert status["next_run"] == next_run.isoformat()

    def test_update_next_run_none(self):
        """测试更新下次执行时间为 None"""
        with tempfile.TemporaryDirectory() as tmpdir:
            state_file = os.path.join(tmpdir, "test_state.json")
            state = StateManager(state_file)
            state.update_next_run(None)

            status = state.get_status()
            assert status["next_run"] is None

    def test_update_last_run(self):
        """测试更新最后执行时间"""
        with tempfile.TemporaryDirectory() as tmpdir:
            state_file = os.path.join(tmpdir, "test_state.json")
            state = StateManager(state_file)
            state.update_last_run()

            status = state.get_status()
            assert status["last_run"] is not None

    def test_update_result_success(self):
        """测试更新成功结果"""
        with tempfile.TemporaryDirectory() as tmpdir:
            state_file = os.path.join(tmpdir, "test_state.json")
            state = StateManager(state_file)
            state.update_result("success", None)

            status = state.get_status()
            assert status["last_result"] == "success"
            assert status["error_message"] is None

    def test_update_result_failed(self):
        """测试更新失败结果"""
        with tempfile.TemporaryDirectory() as tmpdir:
            state_file = os.path.join(tmpdir, "test_state.json")
            state = StateManager(state_file)
            state.update_result("failed", "Connection timeout")

            status = state.get_status()
            assert status["last_result"] == "failed"
            assert status["error_message"] == "Connection timeout"

    def test_update_error(self):
        """测试更新错误信息"""
        with tempfile.TemporaryDirectory() as tmpdir:
            state_file = os.path.join(tmpdir, "test_state.json")
            state = StateManager(state_file)
            state.update_error("Scheduler error")

            status = state.get_status()
            assert status["status"] == "error"
            assert status["error_message"] == "Scheduler error"

    def test_reset(self):
        """测试重置状态"""
        with tempfile.TemporaryDirectory() as tmpdir:
            state_file = os.path.join(tmpdir, "test_state.json")
            state = StateManager(state_file)
            state.update_status("running")
            state.update_result("failed", "Error")

            state.reset()

            status = state.get_status()
            assert status["status"] == "stopped"
            assert status["last_result"] is None

    def test_updated_at_field(self):
        """测试 updated_at 字段更新"""
        with tempfile.TemporaryDirectory() as tmpdir:
            state_file = os.path.join(tmpdir, "test_state.json")
            state = StateManager(state_file)

            initial_status = state.get_status()
            initial_updated = initial_status.get("updated_at")

            import time
            time.sleep(0.01)  # 稍微等待

            state.update_status("running")

            updated_status = state.get_status()
            updated_updated = updated_status.get("updated_at")

            assert updated_updated is not None
