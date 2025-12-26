---
name: APScheduler 定时任务调度器
status: completed
created: 2025-12-25T17:55:38Z
updated: 2025-12-26T10:36:00Z
github: "https://github.com/qianmai-healthy/Interface-test-script/issues/12"
depends_on: ["011"]
parallel: false
deprecated: false
documentation:
  analysis: .claude/epics/api-test-framework/issues/12/analysis.md
  progress: .claude/epics/api-test-framework/issues/12/progress.md
  tests: tests/scheduler/
---

# APScheduler 定时任务调度器

## 功能特性

实现基于 APScheduler 的定时任务调度器，支持按 Cron 表达式自动执行测试任务。

### 核心功能
- 支持 Cron 表达式配置定时任务
- 守护进程模式持续运行
- 状态持久化到 scheduler_state.json
- 手动控制：start/stop/status/run-now

### 用户价值
用户可设置定时任务（如每天凌晨2点自动执行测试），实现测试自动化。

## 技术详情

### 实现计划

**Phase 1: 调度器配置加载**
1. 实现 scheduler 配置加载器
2. 解析 Cron 表达式
3. 验证配置有效性

**Phase 2: 调度器核心**
1. 实现 APScheduler 封装
2. 实现 Cron 触发器
3. 实现任务执行回调

**Phase 3: 状态持久化**
1. 实现状态保存/读取
2. 实现 next_run 时间更新
3. 实现 last_run 结果记录

### 后端实现

#### 调度器配置 (scheduler/config.py)

```python
from typing import Optional
from dataclasses import dataclass
from pathlib import Path


@dataclass
class SchedulerConfig:
    """调度器配置"""
    enabled: bool = False
    mode: str = "daily"  # daily, weekly, custom
    schedule: str = "0 2 * * *"  # Cron 表达式
    timezone: str = "Asia/Shanghai"
    webhook_url: Optional[str] = None
    run_now: bool = False


class ConfigLoader:
    """调度器配置加载器"""

    def __init__(self, config_path: str = "config.yaml"):
        self.config_path = Path(config_path)

    def load(self) -> SchedulerConfig:
        """加载调度器配置"""
        import yaml

        if not self.config_path.exists():
            return SchedulerConfig()

        with open(self.config_path, 'r', encoding='utf-8') as f:
            config = yaml.safe_load(f) or {}

        scheduler_config = config.get('scheduler', {})

        return SchedulerConfig(
            enabled=scheduler_config.get('enabled', False),
            mode=scheduler_config.get('mode', 'daily'),
            schedule=scheduler_config.get('schedule', '0 2 * * *'),
            timezone=scheduler_config.get('timezone', 'Asia/Shanghai'),
            webhook_url=scheduler_config.get('webhook_url'),
            run_now=scheduler_config.get('run_now', False),
        )

    def validate(self, config: SchedulerConfig) -> tuple[bool, str]:
        """验证配置有效性"""
        if not config.enabled:
            return True, "调度器未启用"

        if not config.schedule:
            return False, "Cron 表达式不能为空"

        # 验证 Cron 表达式格式
        try:
            parts = config.schedule.split()
            if len(parts) != 5:
                return False, "Cron 表达式需要5个字段"
        except Exception as e:
            return False, f"Cron 表达式格式错误: {e}"

        return True, "配置有效"
```

#### 调度器核心 (scheduler/engine.py)

```python
import signal
import sys
from datetime import datetime
from typing import Optional, Callable
from pathlib import Path
from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.events import EVENT_JOB_EXECUTED, EVENT_JOB_ERROR

from .config import SchedulerConfig, ConfigLoader
from .state import StateManager


class SchedulerEngine:
    """调度器引擎"""

    def __init__(self):
        self.config = ConfigLoader().load()
        self.state = StateManager()
        self.scheduler: Optional[BlockingScheduler] = None
        self.running = False

    def start(self):
        """启动调度器"""
        valid, message = self.config.validate(self.config)
        if not valid:
            print(f"配置错误: {message}")
            return False

        print(f"启动调度器...")
        print(f"  模式: {self.config.mode}")
        print(f"  Cron: {self.config.schedule}")
        print(f"  时区: {self.config.timezone}")

        # 更新状态
        self.state.update_status("running")

        # 创建调度器
        self.scheduler = BlockingScheduler(timezone=self.config.timezone)

        # 注册信号处理
        signal.signal(signal.SIGINT, self._signal_handler)
        signal.signal(signal.SIGTERM, self._signal_handler)

        # 添加任务
        self._add_job()

        # 监听执行事件
        self.scheduler.add_listener(
            self._job_listener,
            EVENT_JOB_EXECUTED | EVENT_JOB_ERROR
        )

        try:
            if self.config.run_now:
                print("立即执行一次...")
                self._execute_job()
                self.config.run_now = False

            self.running = True
            print("调度器已启动，等待定时任务...")
            self.scheduler.start()
        except KeyboardInterrupt:
            self.stop()
        except Exception as e:
            print(f"调度器错误: {e}")
            self.state.update_error(str(e))
            return False

        return True

    def stop(self):
        """停止调度器"""
        print("正在停止调度器...")
        self.running = False

        if self.scheduler:
            self.scheduler.shutdown(wait=False)

        self.state.update_status("stopped")
        print("调度器已停止")

    def run_once(self):
        """立即执行一次"""
        self._execute_job()

    def status(self) -> dict:
        """获取调度器状态"""
        return self.state.get_status()

    def _add_job(self):
        """添加定时任务"""
        trigger = CronTrigger.from_crontab(
            self.config.schedule,
            timezone=self.config.timezone
        )

        self.scheduler.add_job(
            self._execute_job,
            trigger=trigger,
            id='api_test_job',
            name='API Test Execution',
            replace_existing=True,
        )

        # 计算下次执行时间
        next_run = self.scheduler.get_job('api_test_job').next_run_time
        self.state.update_next_run(next_run)

    def _execute_job(self):
        """执行测试任务"""
        print(f"[{datetime.now()}] 开始执行测试任务...")

        self.state.update_status("running")
        self.state.update_last_run()

        try:
            # 调用主流程
            from main import main
            main()  # 执行完整测试流程

            print(f"[{datetime.now()}] 任务执行完成")
            self.state.update_result("success")
            self._send_notification("success")

        except Exception as e:
            print(f"[{datetime.now()}] 任务执行失败: {e}")
            self.state.update_result("failed", str(e))
            self._send_notification("failed", str(e))

        # 更新下次执行时间
        if self.scheduler:
            next_run = self.scheduler.get_job('api_test_job').next_run_time
            self.state.update_next_run(next_run)

    def _job_listener(self, event):
        """任务执行事件监听"""
        if event.exception:
            print(f"任务执行异常: {event.exception}")
        else:
            print("任务执行完成")

    def _signal_handler(self, signum, frame):
        """信号处理"""
        print(f"收到信号 {signum}")
        self.stop()
        sys.exit(0)

    def _send_notification(self, status: str, error: str = None):
        """发送通知"""
        if not self.config.webhook_url:
            return

        from .notify import NotificationManager
        notify = NotificationManager(self.config.webhook_url)
        notify.send(status, error)
```

#### 状态管理 (scheduler/state.py)

```python
import json
from datetime import datetime
from pathlib import Path
from typing import Optional, Dict, Any


class StateManager:
    """调度器状态管理器"""

    STATE_FILE = "scheduler_state.json"

    def __init__(self):
        self.state_file = Path(self.STATE_FILE)
        self._ensure_state_file()

    def _ensure_state_file(self):
        """确保状态文件存在"""
        if not self.state_file.exists():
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
        """保存状态"""
        state["updated_at"] = datetime.utcnow().isoformat()
        with open(self.state_file, 'w', encoding='utf-8') as f:
            json.dump(state, f, ensure_ascii=False, indent=2)

    def get_status(self) -> Dict[str, Any]:
        """获取状态"""
        if not self.state_file.exists():
            return {"status": "unknown"}

        with open(self.state_file, 'r', encoding='utf-8') as f:
            return json.load(f)

    def update_status(self, status: str):
        """更新状态"""
        state = self.get_status()
        state["status"] = status
        self._save_state(state)

    def update_next_run(self, next_run: datetime):
        """更新下次执行时间"""
        state = self.get_status()
        state["next_run"] = next_run.isoformat() if next_run else None
        self._save_state(state)

    def update_last_run(self):
        """更新最后执行时间"""
        state = self.get_status()
        state["last_run"] = datetime.utcnow().isoformat()
        self._save_state(state)

    def update_result(self, result: str, error: str = None):
        """更新执行结果"""
        state = self.get_status()
        state["last_result"] = result
        state["error_message"] = error
        self._save_state(state)

    def update_error(self, error: str):
        """更新错误信息"""
        state = self.get_status()
        state["status"] = "error"
        state["error_message"] = error
        self._save_state(state)
```

#### 通知器 (scheduler/notify.py)

```python
from typing import Optional
import requests
import json


class NotificationManager:
    """通知管理器"""

    def __init__(self, webhook_url: str):
        self.webhook_url = webhook_url

    def send(self, status: str, error: Optional[str] = None):
        """发送通知"""
        if not self.webhook_url:
            return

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
                timeout=10,
            )

            if response.status_code == 200:
                print("通知发送成功")
            else:
                print(f"通知发送失败: {response.status_code}")
        except Exception as e:
            print(f"通知发送异常: {e}")
```

### 测试策略

#### 单元测试
- 测试配置加载和验证
- 测试 Cron 表达式解析
- 测试状态保存/读取

#### 集成测试
- 测试完整调度流程
- 测试 start/stop 命令
- 测试状态持久化

## Task Metadata

- **File**: `scheduler/config.py`, `scheduler/engine.py`, `scheduler/state.py`, `scheduler/notify.py`
- **Purpose**: 实现基于 APScheduler 的定时任务调度器，支持 Cron 表达式配置和状态持久化
- **Leverage**: config_loader.py 配置加载、main.py 主流程
- **Requirements**: PRD 4.10 定时任务调度器、验收标准 6.1

**Prompt**:
```
Role: Python 后端开发工程师
Task: 实现 APScheduler 定时任务调度器，包括配置加载、调度器核心、状态管理和通知
Restrictions:
  - 使用 BlockingScheduler 实现守护进程模式
  - 支持 Cron 表达式配置，解析 5 个字段
  - 状态持久化到 scheduler_state.json
  - 支持 start/stop/run-now 命令
  - 执行完成后发送 Webhook 通知（如果配置了 webhook_url）
  - config.yaml 中 scheduler.enabled: true 时才启动调度器
Success:
  - SchedulerEngine.start() 正确启动调度器
  - 按 Cron 表达式定时执行测试任务
  - 状态文件 (scheduler_state.json) 正确更新
  - start/stop 命令正常工作
  - Webhook 通知在执行完成后发送
```

## 依赖关系

### 外部依赖
- apscheduler>=3.10.0: 定时任务调度

### 任务依赖
- 依赖 #011 报告生成器完成

## 工作量估算

- **Size**: M
- **Hours**: 6-8 小时
- **Risk**: Medium

## 验收标准

### 功能验收
- [x] 能加载 config.yaml 中的 scheduler 配置
- [x] 能解析 Cron 表达式
- [x] 能按计划时间执行任务
- [x] 能处理信号优雅停止
- [x] 能更新 scheduler_state.json 状态

### 质量验收
- [x] 调度器稳定运行不泄漏资源
- [x] 状态文件格式正确
- [x] 错误处理友好

### 完成定义
- [x] 代码已提交
- [x] 单元测试通过
- [x] 集成测试通过
- [x] 能正确执行定时任务
