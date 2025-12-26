---
issue: "12"
created: "2025-12-26T09:30:59Z"
---

# Issue #12 Analysis

## Task Overview

实现基于 APScheduler 的定时任务调度器，支持按 Cron 表达式自动执行测试任务。

### 核心功能
- 支持 Cron 表达式配置定时任务
- 守护进程模式持续运行
- 状态持久化到 scheduler_state.json
- 手动控制：start/stop/status/run-now

### 验收标准
- [ ] 能加载 config.yaml 中的 scheduler 配置
- [ ] 能解析 Cron 表达式
- [ ] 能按计划时间执行任务
- [ ] 能处理信号优雅停止
- [ ] 能更新 scheduler_state.json 状态

## Business Context

### 业务价值
用户可设置定时任务（如每天凌晨 2 点自动执行测试），实现测试自动化，无需人工干预即可定期执行接口测试，确保接口稳定性。

### 目标用户
- DevOps 工程师：需要定期自动化测试
- 测试工程师：需要定时回归测试
- 开发团队：需要持续监控接口健康状态

### 成功指标
- 定时任务按 Cron 表达式准时触发
- 调度器稳定性：7x24 小时运行不崩溃
- 状态文件正确更新，无数据丢失

### 关键业务规则
- config.yaml 中 `scheduler.enabled: true` 时才启动调度器
- 任务执行失败时发送 Webhook 通知（如果配置了 webhook_url）
- 守护进程模式需要处理 SIGINT/SIGTERM 信号实现优雅停止

## Technical Approach

### 相关文件分析

**现有配置加载器 (`src/config_loader.py`)**
- 已有 `scheduler_config` 属性返回 scheduler 配置
- 配置结构包含：enabled、mode、schedule、timezone、webhook_url、run_now
- 使用 YAML 格式加载，支持环境变量 ${VAR} 替换

**主入口 (`main.py`)**
- 已有 `handle_scheduler` 函数作为调度器命令入口
- 尝试从 `scheduler.cli` 导入 `handle_scheduler_command`
- 支持 scheduler 子命令解析

**现有架构模式**
- 节点式执行流程：data_cleaner → quality_gate → test_generator → case_deduplicator → test_executor → report_generator
- 配置加载器模式：ConfigLoader 类负责配置解析
- 状态文件模式：JSON 格式持久化

### 实现策略
1. 复用 `src/config_loader.py` 的 `scheduler_config` 属性获取配置
2. 新建 `scheduler/` 目录，包含独立的 config.py、engine.py、state.py、notify.py、cli.py
3. 调度器调用 `main.py` 的 `execute_full_pipeline()` 执行完整测试流程
4. 状态文件 `scheduler_state.json` 与其他节点配置分离管理

## Affected Files

### 需要创建的文件

| 文件 | 职责 | 理由 |
|------|------|------|
| `scheduler/config.py` | 调度器配置数据类 | 独立的配置模型，与 `src/config_loader.py` 职责分离 |
| `scheduler/engine.py` | APScheduler 封装核心 | 新的业务实体，需要独立模块管理调度逻辑 |
| `scheduler/state.py` | 状态持久化管理 | 独立的状态管理职责，状态文件与节点分离 |
| `scheduler/notify.py` | Webhook 通知发送 | 独立的通知功能，可复用和测试 |
| `scheduler/cli.py` | 命令行接口 | 与 `main.py` 的 `handle_scheduler` 解耦 |
| `tests/scheduler/` | 单元测试目录 | 需要覆盖所有新功能 |

### 需要修改的文件

| 文件 | 修改内容 | 理由 |
|------|----------|------|
| `main.py` | 添加 scheduler 命令处理逻辑 | 集成调度器 CLI |
| `requirements.txt` | 添加 apscheduler 依赖 | 调度器核心依赖 |

## Dependencies & Integration

### 跨模块依赖

**依赖的模块**
- `src.config_loader.ConfigLoader`: 获取调度器配置（复用现有 `scheduler_config` 属性）
- `main.py`: 执行完整测试流程 `execute_full_pipeline()`

**依赖该模块的模块**
- `main.py`: 调度器命令入口集成

### API 合约

**命令行接口**:
```
python main.py scheduler start [--mode daily|weekly|custom] [--schedule "0 2 * * *"]
python main.py scheduler stop
python main.py scheduler status
python main.py scheduler run-now
```

**配置文件接口** (`config.yaml`):
```yaml
scheduler:
  enabled: true
  mode: daily  # daily, weekly, custom
  schedule: "0 2 * * *"  # Cron 表达式
  timezone: "Asia/Shanghai"
  webhook_url: "https://example.com/webhook"
  run_now: false
```

**状态文件接口** (`scheduler_state.json`):
```json
{
  "status": "running",
  "mode": "daily",
  "schedule": "0 2 * * *",
  "next_run": "2025-12-27T02:00:00",
  "last_run": "2025-12-26T02:00:00",
  "last_result": "success",
  "error_message": null,
  "timezone": "Asia/Shanghai",
  "updated_at": "2025-12-26T02:00:01"
}
```

### 数据流

```
config.yaml → ConfigLoader.scheduler_config → SchedulerEngine
                                                    ↓
                                            APScheduler (BlockingScheduler)
                                                    ↓
                                            StateManager (scheduler_state.json)
                                                    ↓
                                            NotificationManager (webhook)
                                                    ↓
                                            main.execute_full_pipeline()
```

### 性能考虑
- BlockingScheduler 阻塞主线程，适合守护进程运行
- 状态文件写入频率低（仅任务开始/结束时）
- Webhook 通知异步发送，失败不影响主流程

## Implementation Plan

### 决策
- **行动**: 实现定时任务调度器
- **方法**: 创建新的 scheduler 模块，复用现有配置加载器
- **预估工作量**: 6-8 小时，约 400 行代码

### 详细步骤

**Phase 1: 调度器配置加载**
1.1 创建 `scheduler/config.py`，定义 `SchedulerConfig` 数据类
1.2 创建 `scheduler/cli.py`，实现命令行参数解析
1.3 实现配置验证逻辑

**Phase 2: 调度器核心**
2.1 创建 `scheduler/engine.py`，实现 `SchedulerEngine` 类
2.2 实现 CronTrigger 触发器配置
2.3 实现任务执行回调 `_execute_job()`
2.4 实现信号处理（SIGINT/SIGTERM）

**Phase 3: 状态持久化**
3.1 创建 `scheduler/state.py`，实现 `StateManager` 类
3.2 实现状态保存/读取/更新逻辑

**Phase 4: 通知集成**
4.1 创建 `scheduler/notify.py`，实现 `NotificationManager` 类
4.2 实现 Webhook 通知发送

**Phase 5: CLI 集成**
5.1 完善 `main.py` 的 `handle_scheduler()` 函数
5.2 集成所有模块，测试 start/stop/status/run-now 命令

### 文件操作总结

**Extend existing**:
- `main.py`: 添加 scheduler 命令处理逻辑（修改约 20 行）

**Create new**:
- `scheduler/__init__.py`: 模块初始化，导出主要类
- `scheduler/config.py`: 调度器配置数据类（约 60 行）
- `scheduler/engine.py`: APScheduler 引擎（约 180 行）
- `scheduler/state.py`: 状态管理器（约 80 行）
- `scheduler/notify.py`: 通知管理器（约 50 行）
- `scheduler/cli.py`: CLI 入口（约 40 行）

**理由**: 定时任务调度是独立的功能模块，与现有测试流程节点职责分离，需要独立的目录结构管理。

## Risk Mitigation

### 技术风险

| 风险 | 影响 | 缓解策略 |
|------|------|----------|
| APScheduler 依赖问题 | 中 | 在 requirements.txt 中明确 apscheduler>=3.10.0 |
| 状态文件读写冲突 | 低 | 使用 JSON 锁机制，文件操作原子化 |
| 信号处理不优雅 | 中 | 实现完整的 SIGINT/SIGTERM 处理，确保资源释放 |
| Webhook 通知失败 | 低 | 捕获异常，记录错误，不中断主流程 |

### 业务风险

| 风险 | 影响 | 缓解策略 |
|------|------|----------|
| 定时任务未准时触发 | 高 | 使用 APScheduler 内置的 CronTrigger，测试验证触发时间 |
| 任务执行超时 | 中 | 设置合理的超时时间，记录执行日志 |

### 回滚策略
- 代码回滚：使用 Git 回退到上一版本
- 功能禁用：在 config.yaml 中设置 `scheduler.enabled: false`
- 数据恢复：scheduler_state.json 可手动编辑修复

### 验证计划
- 单元测试：配置加载、状态管理、Cron 解析
- 集成测试：完整 start/stop 流程
- 手动测试：定时触发验证（可使用短周期 Cron 表达式测试）

### 监控告警
- 监控：scheduler_state.json 中的 status 和 last_result 字段
- 告警：任务执行失败时通过 Webhook 发送通知
