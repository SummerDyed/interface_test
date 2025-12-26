"""
命令行接口模块

提供调度器的命令行操作入口。
"""

import sys


def handle_scheduler_command(args):
    """处理调度器命令

    Args:
        args: 解析后的命令行参数
    """
    subcommand = args.subcommand

    if subcommand == 'start':
        handle_start(args)
    elif subcommand == 'stop':
        handle_stop()
    elif subcommand == 'status':
        handle_status()
    elif subcommand == 'run-now':
        handle_run_now()
    else:
        print(f"未知命令: {subcommand}")
        sys.exit(1)


def handle_start(args):
    """处理 start 命令"""
    from .engine import SchedulerEngine

    engine = SchedulerEngine()

    # 如果指定了 schedule，覆盖配置
    if getattr(args, 'schedule', None):
        engine.config.schedule = args.schedule
    if getattr(args, 'mode', None):
        engine.config.mode = args.mode

    engine.start()


def handle_stop():
    """处理 stop 命令"""
    from .state import StateManager
    from pathlib import Path

    state_file = Path("scheduler_state.json")
    if state_file.exists():
        state = StateManager(str(state_file))
        current_status = state.get_status().get('status', 'unknown')

        if current_status not in ('running', 'started'):
            print("[Scheduler] 调度器未运行")
            return

        # 更新状态
        state.update_status("stopped")
        print("[Scheduler] 调度器已停止")
    else:
        print("[Scheduler] 调度器未运行")


def handle_status():
    """处理 status 命令"""
    from .state import StateManager, EnhancedStateManager
    from pathlib import Path

    state_file = Path("scheduler_state.json")
    if not state_file.exists():
        print("[Scheduler] 状态未知（未找到状态文件）")
        return

    # 优先使用 EnhancedStateManager 获取统计信息
    try:
        enhanced_state = EnhancedStateManager(str(state_file))
        status = enhanced_state.get_status()
        stats = enhanced_state.get_statistics()
    except Exception:
        # 回退到基础 StateManager
        state = StateManager(str(state_file))
        status = state.get_status()
        stats = {
            "total_executions": status.get("execution_count", 0),
            "successes": status.get("success_count", 0),
            "failures": status.get("failed_count", 0),
            "success_rate": 0,
        }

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
    next_run = status.get('next_run')
    if next_run:
        print(f"  下次执行: {next_run}")
    else:
        print("  下次执行: N/A")

    last_run = status.get('last_run')
    if last_run:
        print(f"  最后执行: {last_run}")
    else:
        print("  最后执行: N/A")

    last_result = status.get('last_result')
    if last_result:
        print(f"  最后结果: {last_result}")
    else:
        print("  最后结果: N/A")
    print()
    print("统计信息")
    print("-" * 50)
    print(f"  总执行次数: {stats['total_executions']}")
    print(f"  成功次数: {stats['successes']}")
    print(f"  失败次数: {stats['failures']}")
    print(f"  成功率: {stats['success_rate']}%")
    print("=" * 50)

    error_message = status.get('error_message')
    if error_message:
        print(f"\n错误信息: {error_message}")


def handle_run_now():
    """处理 run-now 命令"""
    from .engine import SchedulerEngine

    engine = SchedulerEngine()
    engine.run_once()
