"""
调度器引擎模块

实现基于 APScheduler 的定时任务调度引擎。
"""

import signal
import sys
from datetime import datetime
from typing import Optional, Callable

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.events import EVENT_JOB_EXECUTED, EVENT_JOB_ERROR

from .config import ConfigLoader
from .state import StateManager
from .notify import NotificationManager


class SchedulerEngine:
    """调度器引擎

    管理 APScheduler 调度器的生命周期，支持 Cron 表达式定时执行测试任务。
    """

    def __init__(self, config_path: str = "config.yaml"):
        """初始化调度器引擎

        Args:
            config_path: 配置文件路径
        """
        self.config_loader = ConfigLoader(config_path)
        self.config = self.config_loader.load()
        self.state = StateManager()
        self.scheduler: Optional[BlockingScheduler] = None
        self.running = False
        self._job_callback: Optional[Callable] = None

    def set_job_callback(self, callback: Callable):
        """设置任务执行回调

        Args:
            callback: 无参数的回调函数
        """
        self._job_callback = callback

    def start(self) -> bool:
        """启动调度器

        Returns:
            bool: 是否成功启动
        """
        valid, message = self.config_loader.validate(self.config)
        if not valid:
            print(f"[Scheduler] 配置错误: {message}")
            return False

        print("[Scheduler] 启动调度器...")
        print(f"[Scheduler]   模式: {self.config.mode}")
        print(f"[Scheduler]   Cron: {self.config.schedule}")
        print(f"[Scheduler]   时区: {self.config.timezone}")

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
                print("[Scheduler] 立即执行一次...")
                self._execute_job()
                self.config.run_now = False

            self.running = True
            print("[Scheduler] 调度器已启动，等待定时任务...")
            self.scheduler.start()
        except KeyboardInterrupt:
            self.stop()
        except Exception as e:
            print(f"[Scheduler] 调度器错误: {e}")
            self.state.update_error(str(e))
            return False

        return True

    def stop(self):
        """停止调度器"""
        print("[Scheduler] 正在停止调度器...")
        self.running = False

        if self.scheduler:
            self.scheduler.shutdown(wait=False)

        self.state.update_status("stopped")
        print("[Scheduler] 调度器已停止")

    def run_once(self):
        """立即执行一次"""
        self._execute_job()

    def status(self) -> dict:
        """获取调度器状态

        Returns:
            dict: 状态信息
        """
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
        job = self.scheduler.get_job('api_test_job')
        if job and job.next_run_time:
            self.state.update_next_run(job.next_run_time)

    def _execute_job(self):
        """执行测试任务"""
        timestamp = datetime.now().isoformat()
        print(f"[Scheduler] [{timestamp}] 开始执行测试任务...")

        self.state.update_status("running")
        self.state.update_last_run()

        success = True
        error_message = None

        try:
            # 调用主流程
            if self._job_callback:
                self._job_callback()
            else:
                from main import main as run_main
                run_main()

            print(f"[Scheduler] [{datetime.now().isoformat()}] 任务执行完成")
            self.state.update_result("success", None)
            self._send_notification("success")
        except Exception as e:
            print(f"[Scheduler] [{datetime.now().isoformat()}] 任务执行失败: {e}")
            success = False
            error_message = str(e)
            self.state.update_result("failed", error_message)
            self._send_notification("failed", error_message)

        # 更新下次执行时间
        if self.scheduler:
            job = self.scheduler.get_job('api_test_job')
            if job and job.next_run_time:
                self.state.update_next_run(job.next_run_time)

        return success

    def _job_listener(self, event):
        """任务执行事件监听

        Args:
            event: 任务事件
        """
        if event.exception:
            print(f"[Scheduler] 任务执行异常: {event.exception}")
        else:
            print("[Scheduler] 任务执行完成")

    def _signal_handler(self, signum, frame):
        """信号处理

        Args:
            signum: 信号编号
            frame: 栈帧
        """
        print(f"[Scheduler] 收到信号 {signum}")
        self.stop()
        sys.exit(0)

    def _send_notification(self, status: str, error: Optional[str] = None):
        """发送通知

        Args:
            status: 执行状态 (success/failed)
            error: 错误信息
        """
        if not self.config.webhook_url:
            return

        try:
            notify = NotificationManager(self.config.webhook_url)
            notify.send(status, error)
        except Exception as e:
            print(f"[Scheduler] 通知发送失败: {e}")
