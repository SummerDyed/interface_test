"""
状态管理模块

管理调度器状态的持久化。
"""

import json
from datetime import datetime
from pathlib import Path
from typing import Optional, Dict, Any


class StateManager:
    """调度器状态管理器

    负责调度器状态的持久化存储和读取。
    """

    STATE_FILE = "scheduler_state.json"

    def __init__(self, state_file: Optional[str] = None):
        """初始化状态管理器

        Args:
            state_file: 状态文件路径，默认 scheduler_state.json
        """
        self.state_file = Path(state_file) if state_file else Path(self.STATE_FILE)
        self._ensure_state_file()

    def _ensure_state_file(self):
        """确保状态文件存在"""
        if not self.state_file.exists():
            # 确保父目录存在
            self.state_file.parent.mkdir(parents=True, exist_ok=True)
            self._init_state()

    def _init_state(self):
        """初始化状态文件"""
        initial_state = {
            "status": "stopped",
            "mode": "daily",
            "schedule": "0 2 * * *",
            "next_run": None,
            "last_run": None,
            "last_result": None,
            "error_message": None,
            "timezone": "Asia/Shanghai",
            "updated_at": datetime.utcnow().isoformat(),
        }
        self._save_state(initial_state)

    def _save_state(self, state: Dict[str, Any]):
        """保存状态

        Args:
            state: 状态字典
        """
        state["updated_at"] = datetime.utcnow().isoformat()
        with open(self.state_file, 'w', encoding='utf-8') as f:
            json.dump(state, f, ensure_ascii=False, indent=2)

    def get_status(self) -> Dict[str, Any]:
        """获取状态

        Returns:
            dict: 状态信息
        """
        if not self.state_file.exists():
            return {"status": "unknown"}

        try:
            with open(self.state_file, 'r', encoding='utf-8') as f:
                return json.load(f)
        except (json.JSONDecodeError, IOError):
            return {"status": "error", "error": "Failed to read state file"}

    def update_status(self, status: str):
        """更新状态

        Args:
            status: 状态值
        """
        state = self.get_status()
        if isinstance(state, dict):
            state["status"] = status
            self._save_state(state)

    def update_next_run(self, next_run: Optional[datetime]):
        """更新下次执行时间

        Args:
            next_run: 下次执行时间
        """
        state = self.get_status()
        if isinstance(state, dict):
            state["next_run"] = next_run.isoformat() if next_run else None
            self._save_state(state)

    def update_last_run(self):
        """更新最后执行时间"""
        state = self.get_status()
        if isinstance(state, dict):
            state["last_run"] = datetime.utcnow().isoformat()
            self._save_state(state)

    def update_result(self, result: str, error: Optional[str] = None):
        """更新执行结果

        Args:
            result: 执行结果 (success/failed)
            error: 错误信息
        """
        state = self.get_status()
        if isinstance(state, dict):
            state["last_result"] = result
            state["error_message"] = error
            self._save_state(state)

    def update_error(self, error: str):
        """更新错误信息

        Args:
            error: 错误信息
        """
        state = self.get_status()
        if isinstance(state, dict):
            state["status"] = "error"
            state["error_message"] = error
            self._save_state(state)

    def reset(self):
        """重置状态"""
        self._init_state()
