---
name: 状态持久化与 Webhook 通知
status: completed
created: 2025-12-25T17:55:38Z
updated: 2025-12-26T12:15:00Z
github: "https://github.com/qianmai-healthy/Interface-test-script/issues/13"
depends_on: ["012"]
parallel: false
deprecated: false
documentation:
  analysis: .claude/epics/api-test-framework/issues/13/analysis.md
  progress: .claude/epics/api-test-framework/issues/13/progress.md
  tests: tests/scheduler/test_state.py tests/scheduler/test_notify.py
---

# 状态持久化与 Webhook 通知

## 功能特性

实现调度器状态持久化和执行结果 Webhook 通知，支持 start/stop/status/run-now 命令行操作。

### 核心功能
- scheduler_state.json 状态文件管理
- Webhook 通知发送
- CLI 命令处理

### 用户价值
用户可通过命令行查看调度器状态、启动/停止调度器、立即执行测试，并接收执行结果通知。

## 技术详情

### 实现计划

**Phase 1: 状态管理增强**
1. 实现状态文件读写锁
2. 实现状态快照功能
3. 实现状态历史记录

**Phase 2: 通知增强**
1. 实现多格式 Webhook 通知
2. 实现通知重试机制
3. 实现通知历史记录

**Phase 3: CLI 命令**
1. 实现 scheduler 子命令
2. 实现 start/stop/status/run-now
3. 实现命令帮助信息

### 后端实现

#### 增强状态管理 (scheduler/enhanced_state.py)

```python
import json
import threading
from datetime import datetime
from pathlib import Path
from typing import Optional, Dict, Any, List
from dataclasses import dataclass, field, asdict


@dataclass
class StateSnapshot:
    """状态快照"""
    timestamp: str
    status: str
    mode: str
    schedule: str
    next_run: Optional[str]
    last_run: Optional[str]
    last_result: Optional[str]
    error_message: Optional[str]
    execution_count: int
    success_count: int
    failed_count: int


class EnhancedStateManager:
    """增强状态管理器"""

    STATE_FILE = "scheduler_state.json"
    HISTORY_DIR = "scheduler_history"

    def __init__(self):
        self.state_file = Path(self.STATE_FILE)
        self.history_dir = Path(self.HISTORY_DIR)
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
        """获取状态"""
        if not self.state_file.exists():
            return {"status": "unknown"}

        with open(self.state_file, 'r', encoding='utf-8') as f:
            return json.load(f)

    def get_snapshot(self) -> StateSnapshot:
        """获取状态快照"""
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
        """增加执行计数"""
        state = self.get_status()
        state["execution_count"] = state.get("execution_count", 0) + 1
        if success:
            state["success_count"] = state.get("success_count", 0) + 1
        else:
            state["failed_count"] = state.get("failed_count", 0) + 1
        self._save_state(state)
        self.save_snapshot()

    def get_statistics(self) -> Dict[str, Any]:
        """获取统计信息"""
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
        """获取执行历史"""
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
```

#### 增强通知器 (scheduler/enhanced_notify.py)

```python
import json
import time
import requests
from datetime import datetime
from typing import Optional, Dict, Any
from enum import Enum
from dataclasses import dataclass, asdict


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


class EnhancedNotificationManager:
    """增强通知管理器"""

    def __init__(self, webhook_url: str, max_retries: int = 3, retry_delay: int = 5):
        self.webhook_url = webhook_url
        self.max_retries = max_retries
        self.retry_delay = retry_delay

    def send(self, notification_type: NotificationType,
             message: str, details: Optional[Dict[str, Any]] = None,
             status: str = "success"):
        """发送通知"""
        if not self.webhook_url:
            return

        payload = NotificationPayload(
            type=notification_type.value,
            timestamp=datetime.utcnow().isoformat(),
            status=status,
            message=message,
            details=details,
        )

        self._send_with_retry(asdict(payload))

    def _send_with_retry(self, payload: Dict[str, Any], retries: int = 0):
        """带重试的发送"""
        try:
            response = requests.post(
                self.webhook_url,
                json=payload,
                headers={"Content-Type": "application/json"},
                timeout=30,
            )

            if response.status_code in (200, 201, 204):
                print("通知发送成功")
                return

            # 重试逻辑
            if retries < self.max_retries:
                time.sleep(self.retry_delay)
                self._send_with_retry(payload, retries + 1)
            else:
                print(f"通知发送失败: {response.status_code} {response.text}")

        except requests.exceptions.Timeout:
            if retries < self.max_retries:
                time.sleep(self.retry_delay)
                self._send_with_retry(payload, retries + 1)
            else:
                print("通知发送超时，已达最大重试次数")
        except Exception as e:
            print(f"通知发送异常: {e}")

    def send_execution_result(self, success: bool, error: Optional[str] = None):
        """发送执行结果通知"""
        if success:
            self.send(
                NotificationType.SUCCESS,
                "测试执行成功",
                {"error": None}
            )
        else:
            self.send(
                NotificationType.FAILED,
                f"测试执行失败: {error}",
                {"error": error}
            )
```

#### CLI 命令处理器 (main_scheduler.py)

```python
import argparse
import sys
from pathlib import Path

# 添加项目根目录到路径
sys.path.insert(0, str(Path(__file__).parent))

from scheduler.config import ConfigLoader, SchedulerConfig
from scheduler.engine import SchedulerEngine
from scheduler.enhanced_state import EnhancedStateManager


def cmd_start(args):
    """启动调度器"""
    config = ConfigLoader().load()

    if not config.enabled:
        print("警告: 调度器未在配置中启用")
        print("请在 config.yaml 中设置: scheduler.enabled: true")
        return 1

    engine = SchedulerEngine()
    return 0 if engine.start() else 1


def cmd_stop(args):
    """停止调度器"""
    engine = SchedulerEngine()
    engine.stop()
    print("调度器已停止")
    return 0


def cmd_status(args):
    """查看调度器状态"""
    state_manager = EnhancedStateManager()
    status = state_manager.get_status()
    stats = state_manager.get_statistics()

    print("=" * 50)
    print("调度器状态")
    print("=" * 50)
    print(f"  状态: {status.get('status', 'unknown')}")
    print(f"  模式: {status.get('mode', 'daily')}")
    print(f"  Cron: {status.get('schedule', '0 2 * * *')}")
    print(f"  时区: {status.get('timezone', 'Asia/Shanghai')}")
    print()
    print("执行信息")
    print("-" * 50)
    print(f"  下次执行: {status.get('next_run', 'N/A')}")
    print(f"  最后执行: {status.get('last_run', 'N/A')}")
    print(f"  最后结果: {status.get('last_result', 'N/A')}")
    print()
    print("统计信息")
    print("-" * 50)
    print(f"  总执行次数: {stats['total_executions']}")
    print(f"  成功次数: {stats['successes']}")
    print(f"  失败次数: {stats['failures']}")
    print(f"  成功率: {stats['success_rate']}%")
    print("=" * 50)

    if status.get('error_message'):
        print(f"\n错误信息: {status['error_message']}")

    return 0


def cmd_run_now(args):
    """立即执行测试"""
    print("立即执行测试...")
    engine = SchedulerEngine()
    engine.run_once()
    return 0


def main_scheduler():
    """主入口"""
    parser = argparse.ArgumentParser(
        description="API Test Framework Scheduler"
    )
    parser.add_argument(
        'command',
        choices=['start', 'stop', 'status', 'run-now'],
        help='Scheduler command'
    )

    args = parser.parse_args()

    commands = {
        'start': cmd_start,
        'stop': cmd_stop,
        'status': cmd_status,
        'run-now': cmd_run_now,
    }

    return commands[args.command](args)


if __name__ == '__main__':
    sys.exit(main_scheduler())
```

### 测试策略

#### 单元测试
- 测试状态快照生成
- 测试统计信息计算
- 测试通知重试机制

#### 集成测试
- 测试 CLI 命令完整流程
- 测试状态历史记录
- 测试 Webhook 通知

## Task Metadata

- **File**: `scheduler/enhanced_state.py`, `scheduler/enhanced_notify.py`, `main_scheduler.py`
- **Purpose**: 实现增强的状态持久化和 Webhook 通知，支持状态快照、历史记录和 CLI 命令
- **Leverage**: scheduler/state.py、scheduler/notify.py
- **Requirements**: PRD 4.11 状态持久化、4.12 Webhook 通知、验收标准 6.1

**Prompt**:
```
Role: Python 后端开发工程师
Task: 实现增强的状态管理和通知模块，支持 CLI 命令行操作
Restrictions:
  - EnhancedStateManager 支持状态快照和历史记录
  - 状态历史保存在 scheduler_history/ 目录
  - EnhancedNotificationManager 支持通知重试机制
  - CLI 命令：python main.py scheduler start/stop/status/run-now
  - status 命令显示完整的统计信息（执行次数/成功/失败/成功率）
Success:
  - scheduler status 命令显示完整的调度器状态和统计
  - 执行历史正确记录到 scheduler_history/
  - Webhook 通知带重试机制
  - 所有 CLI 命令正常工作
```

## 依赖关系

### 外部依赖
- apscheduler>=3.10.0: 定时任务调度
- requests>=2.31.0: HTTP 请求

### 任务依赖
- 依赖 #012 APScheduler 定时任务调度器完成

## 工作量估算

- **Size**: S
- **Hours**: 4-6 小时
- **Risk**: Low

## 验收标准

### 功能验收
- [ ] 能查看 scheduler_state.json 状态
- [ ] 能执行 start/stop/status/run-now 命令
- [ ] 能发送 Webhook 通知
- [ ] 能记录执行历史

### 质量验收
- [ ] 命令帮助信息清晰
- [ ] 错误提示友好
- [ ] 状态显示完整

### 完成定义
- [ ] 代码已提交
- [ ] 单元测试通过
- [ ] 集成测试通过
- [ ] CLI 命令正常工作
