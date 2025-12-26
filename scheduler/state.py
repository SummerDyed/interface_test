"""
状态管理模块

管理调度器状态的持久化。
"""

import json
import threading
from dataclasses import dataclass, asdict
from datetime import datetime
from pathlib import Path
from typing import Optional, Dict, Any, List


@dataclass
class StateSnapshot:
    """状态快照"""
    timestamp: str
    status: str
    mode: str
    schedule: str
    next_run: Optional[str] = None
    last_run: Optional[str] = None
    last_result: Optional[str] = None
    error_message: Optional[str] = None
    execution_count: int = 0
    success_count: int = 0
    failed_count: int = 0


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
            "execution_count": 0,
            "success_count": 0,
            "failed_count": 0,
            "created_at": datetime.utcnow().isoformat(),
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


class EnhancedStateManager:
    """增强状态管理器

    提供线程安全的状态管理、快照功能和统计信息。
    """

    STATE_FILE = "scheduler_state.json"
    HISTORY_DIR = "scheduler_history"

    def __init__(self, state_file: Optional[str] = None, history_dir: Optional[str] = None):
        """初始化增强状态管理器

        Args:
            state_file: 状态文件路径，默认 scheduler_state.json
            history_dir: 历史记录目录，默认 scheduler_history
        """
        self.state_file = Path(state_file) if state_file else Path(self.STATE_FILE)
        self.history_dir = Path(history_dir) if history_dir else Path(self.HISTORY_DIR)
        self._lock = threading.Lock()
        self._ensure_files()

    def _ensure_files(self):
        """确保必要文件存在"""
        # 创建历史目录
        self.history_dir.mkdir(exist_ok=True)

        # 初始化状态文件
        if not self.state_file.exists():
            self._init_state()

    def _init_state(self):
        """初始化状态"""
        initial_state = {
            "status": "stopped",
            "mode": "daily",
            "schedule": "0 2 * * *",
            "next_run": None,
            "last_run": None,
            "last_result": None,
            "error_message": None,
            "timezone": "Asia/Shanghai",
            "execution_count": 0,
            "success_count": 0,
            "failed_count": 0,
            "created_at": datetime.utcnow().isoformat(),
            "updated_at": datetime.utcnow().isoformat(),
        }
        self._save_state(initial_state)

    def _save_state(self, state: Dict[str, Any]):
        """保存状态（线程安全）"""
        with self._lock:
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

    def get_snapshot(self) -> StateSnapshot:
        """获取状态快照

        Returns:
            StateSnapshot: 当前状态快照
        """
        state = self.get_status()
        return StateSnapshot(
            timestamp=datetime.utcnow().isoformat(),
            status=state.get("status", "unknown"),
            mode=state.get("mode", "daily"),
            schedule=state.get("schedule", "0 2 * * *"),
            next_run=state.get("next_run"),
            last_run=state.get("last_run"),
            last_result=state.get("last_result"),
            error_message=state.get("error_message"),
            execution_count=state.get("execution_count", 0),
            success_count=state.get("success_count", 0),
            failed_count=state.get("failed_count", 0),
        )

    def save_snapshot(self):
        """保存状态快照到历史"""
        snapshot = self.get_snapshot()
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        history_file = self.history_dir / f"snapshot_{timestamp}.json"

        with open(history_file, 'w', encoding='utf-8') as f:
            json.dump(asdict(snapshot), f, ensure_ascii=False, indent=2)

    def increment_execution(self, success: bool):
        """增加执行计数

        Args:
            success: 是否成功
        """
        state = self.get_status()
        if isinstance(state, dict):
            state["execution_count"] = state.get("execution_count", 0) + 1
            if success:
                state["success_count"] = state.get("success_count", 0) + 1
            else:
                state["failed_count"] = state.get("failed_count", 0) + 1
            self._save_state(state)
            self.save_snapshot()

    def get_statistics(self) -> Dict[str, Any]:
        """获取统计信息

        Returns:
            dict: 统计信息
        """
        state = self.get_status()
        exec_count = state.get("execution_count", 0)
        success_count = state.get("success_count", 0)
        failed_count = state.get("failed_count", 0)

        return {
            "total_executions": exec_count,
            "successes": success_count,
            "failures": failed_count,
            "success_rate": round(success_count / exec_count * 100, 2) if exec_count > 0 else 0,
        }

    def get_history(self, limit: int = 10) -> List[Dict[str, Any]]:
        """获取执行历史

        Args:
            limit: 返回记录数量限制

        Returns:
            list: 历史记录列表
        """
        history = []
        if self.history_dir.exists():
            for file in sorted(self.history_dir.glob("snapshot_*.json"), reverse=True)[:limit]:
                with open(file, 'r', encoding='utf-8') as f:
                    history.append(json.load(f))
        return history

    def clear_history(self):
        """清理历史记录"""
        if self.history_dir.exists():
            for file in self.history_dir.glob("*.json"):
                file.unlink()
