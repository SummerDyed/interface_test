---
name: api-test-framework
status: in-progress
created: 2025-12-25T17:49:26Z
progress: 100%
prd: .claude/prds/api-test-framework.md
github: "https://github.com/qianmai-healthy/Interface-test-script"
last_sync: 2025-12-26T19:43:12Z
---

# 智能接口测试框架 - 技术实现 Epic

## 1. 项目概述

本项目实现一个基于大模型的智能接口测试框架，支持多格式接口文档解析和自动化测试用例生成。框架采用 Python 开发，通过 LLM 智能生成测试用例，并使用真实的 HTTP 请求执行测试，最终生成 Allure 格式的测试报告。

### 1.1 核心目标

- 实现 OpenAPI、Postman、Markdown 三种格式的接口文档解析
- 基于 LLM 智能生成四类测试用例（等价类、边界值、正常流、异常流）
- 真实 HTTP 请求执行测试，而非 LLM 模拟
- 支持执行入口选择，可从任意节点开始执行
- 支持本地时间定时任务调度

### 1.2 技术栈

| 类别 | 技术选型 | 说明 |
|------|----------|------|
| 语言 | Python 3.10+ | 运行环境 |
| HTTP 客户端 | requests | 发起真实 HTTP 请求 |
| LLM 调用 | openai SDK | MiniMax abab6.5-chat |
| 定时任务 | APScheduler | 本地时间调度 |
| 配置管理 | PyYAML | config.yaml |
| 测试报告 | allure-pytest | Allure 格式 |
| 依赖管理 | pip | 包管理 |

---

## 2. 架构决策

### 2.1 核心架构决策

| 决策点 | 决策方案 | 理由 |
|--------|----------|------|
| 节点执行顺序 | 线性流水线 | 数据流向清晰，便于入口选择 |
| 用例存储 | 文件系统 JSON | 轻量级，无数据库依赖 |
| LLM 接口 | OpenAI 兼容接口 | 适配 MiniMax 等多厂商 |
| 测试执行 | requests 真实请求 | 真实验证接口可用性 |
| 报告生成 | Allure 格式 | 标准化，可集成 CI/CD |
| 调度模式 | APScheduler 守护进程 | 支持本地时间，持久化状态 |

### 2.2 目录结构设计

```
intelligent-test/
├── api_documents/           # 接口文档源目录
├── cleaned_data/            # 清洗后的数据目录
├── test_cases/              # 测试用例目录
├── test_results/            # 测试结果目录
├── test_reports/            # Allure 报告目录
├── logs/                    # 日志目录
├── config.yaml              # 配置文件
├── requirements.txt         # 依赖清单
└── main.py                  # CLI 入口
```

### 2.3 数据流转设计

```
api_documents/*.{yaml/json/md}
         ↓
    数据清洗节点 (LLM)
         ↓
    cleaned_data/cleaned_xxx.json
         ↓
    质量门禁 (评分≥0.9)
         ↓
    并行用例生成节点 × 4
         ↓
    test_cases/{equivalence,boundary,normal,abnormal}_xxx.json
         ↓
    用例去重处理
         ↓
    质量门禁 (评分≥0.8)
         ↓
    合并为 combined.json
         ↓
    测试执行节点 (真实 HTTP + LLM 分析)
         ↓
    test_results/results_xxx.json
         ↓
    报告生成节点 (Allure)
         ↓
    test_reports/report_xxx/
```

---

## 3. 系统架构

```mermaid
graph TB
    subgraph CLI 层
        CLI[main.py CLI 入口]
        Parser[参数解析器]
        EntrySelector[入口选择器]
    end

    subgraph 配置层
        ConfigLoader[配置加载器]
        EnvVar[环境变量解析]
    end

    subgraph 核心引擎
        DataCleaner[数据清洗节点]
        QualityGate1[质量门禁 - 清洗]
        TestGenerator[并行用例生成器]
        CaseDeduplicator[用例去重器]
        QualityGate2[质量门禁 - 用例]
        TestExecutor[测试执行节点]
        ReportGenerator[报告生成节点]
    end

    subgraph 调度器
        Scheduler[APScheduler]
        StateManager[状态管理器]
        Notifier[Webhook 通知器]
    end

    subgraph 外部集成
        LLM[LLM API MiniMax]
        HTTP[目标 API 服务器]
        Allure[Allure 命令行]
    end

    subgraph 数据存储
        API_docs[api_documents/]
        Cleaned_data[cleaned_data/]
        Test_cases[test_cases/]
        Results[test_results/]
        Reports[test_reports/]
        Logs[logs/]
        State[scheduler_state.json]
    end

    CLI --> Parser
    Parser --> EntrySelector
    EntrySelector --> ConfigLoader

    ConfigLoader --> DataCleaner
    ConfigLoader --> TestExecutor
    ConfigLoader --> Scheduler

    DataCleaner --> QualityGate1
    QualityGate1 -->|通过| TestGenerator
    QualityGate1 -->|失败| DataCleaner

    TestGenerator --> CaseDeduplicator
    CaseDeduplicator --> QualityGate2
    QualityGate2 -->|通过| TestExecutor
    QualityGate2 -->|失败| TestGenerator

    TestExecutor --> ReportGenerator
    TestExecutor --> LLM
    TestExecutor --> HTTP

    Scheduler --> StateManager
    StateManager --> State
    StateManager --> Notifier
    Notifier --> LLM

    DataCleaner --> API_docs
    DataCleaner --> Cleaned_data
    TestGenerator --> Test_cases
    TestExecutor --> Results
    ReportGenerator --> Reports
    Scheduler --> Logs
```

---

## 4. 技术方案

### 4.1 接口文档解析器

**功能**: 解析 OpenAPI、Postman、Markdown 三种格式的接口文档

**实现方案**:
- OpenAPI: 使用 `pyyaml` 解析 YAML/JSON 格式的 OpenAPI 3.0 规范
- Postman: 解析 Postman Collection v2.1 格式
- Markdown: 使用正则表达式提取 API 信息（method、path、description）

**PRD 覆盖**: 1.1 背景、3.4 文件夹结构、4.4 接口文档清洗节点

### 4.2 数据清洗与质量门禁

**功能**: 调用 LLM 提取标准化接口信息，评分验证

**实现方案**:
- LLM 调用: 使用 OpenAI 兼容接口，传入文档内容和提示词
- 质量评分: LLM 返回 completeness_score (0-1)
- 重试机制: 质量评分 < 0.9 时重试，最多 3 次

**PRD 覆盖**: 1.2 目标、4.5 质量门禁节点、5.3 数据模型 (CleanedAPIData)

### 4.3 测试用例生成器

**功能**: 并行生成四类测试用例

**实现方案**:
- 等价类划分节点: 生成有效/无效/边界/类型等价类用例
- 边界值分析节点: 生成数值/长度/数量/时间边界用例
- 正常流测试节点: 生成完整业务流程用例
- 异常流测试节点: 生成输入/认证/业务/系统/网络异常用例
- 并行执行: 使用 `concurrent.futures.ThreadPoolExecutor`

**PRD 覆盖**: 4.6 测试用例生成节点、5.3 数据模型 (TestCase)

### 4.4 用例去重与合并

**功能**: 去除重复用例，合并为 combined.json

**实现方案**:
- 去重规则: 去除标题序号前缀，根据 case_id 去重
- 文件合并: 合并四个用例文件为一个 combined.json
- 文件清理: 质量门禁通过后删除四个原始文件

**PRD 覆盖**: 4.6.5 用例去重处理、验收标准 6.1

### 4.5 测试执行引擎

**功能**: 真实 HTTP 请求执行测试

**实现方案**:
- HTTP 请求: 使用 `requests` 库发起 GET/POST/PUT/DELETE/PATCH 请求
- 认证: 使用配置的 Bearer Token
- 响应分析: 调用 LLM 判断响应是否符合预期
- 结果记录: 状态码、响应时间、响应体、LLM 分析结果

**PRD 覆盖**: 4.8 测试执行节点、5.3 数据模型 (TestResult)

### 4.6 报告生成器

**功能**: 生成 Allure 格式测试报告

**实现方案**:
- 结果转换: 将测试结果转换为 Allure XML 格式
- 报告生成: 调用 `allure generate` 命令
- 报告输出: 输出到 test_reports/report_xxx/ 目录

**PRD 覆盖**: 4.9 报告生成节点、验收标准 6.1

### 4.7 执行入口选择器

**功能**: 支持从任意节点开始执行

**实现方案**:
- 入口模式: api_documents / cleaned_data / test_cases / test_results
- 跳过机制: 根据入口模式跳过前置节点
- 参数校验: 验证入口参数的有效性

**PRD 覆盖**: 3.2 执行入口选择器、4.1 执行入口选择器配置

### 4.8 定时任务调度器

**功能**: 本地时间定时触发执行

**实现方案**:
- 调度器: APScheduler，使用 cron 触发器
- 时区配置: Asia/Shanghai (本地时间)
- 状态持久化: scheduler_state.json
- 命令支持: start / stop / status / run-now / reload
- 通知: Webhook 回调

**PRD 覆盖**: 3.3 定时任务调度器、4.2 定时任务调度器配置

---

## 5. 实现策略

### 5.1 开发阶段划分

**Phase 1: 基础框架 (M0)**
- 项目初始化与依赖配置
- config.yaml 配置文件实现
- 接口文档解析器实现

**Phase 2: 执行入口选择器 (M1)**
- 入口选择器 CLI 实现
- 跳过机制逻辑实现
- 参数校验实现

**Phase 3: 数据清洗与质量门禁 (M2)**
- 数据清洗节点实现
- LLM 调用封装
- 质量门禁与重试机制

**Phase 4: 测试用例生成 (M3)**
- 四类用例生成器并行实现
- 用例去重与合并逻辑
- 文件清理机制

**Phase 5: 测试执行与报告 (M4)**
- HTTP 请求执行引擎
- LLM 响应分析
- Allure 报告生成

**Phase 6: 定时任务调度器 (M5)**
- APScheduler 集成
- 状态持久化
- Webhook 通知

### 5.2 测试策略

| 层级 | 测试内容 | 工具 |
|------|----------|------|
| 单元测试 | 各节点核心函数 | pytest |
| 集成测试 | 完整流程执行 | pytest + fixture |
| E2E 测试 | CLI 命令完整执行 | shell 脚本 |

### 5.3 风险缓解

| 风险 | 缓解措施 |
|------|----------|
| LLM API 调用失败 | 重试机制 + 错误日志 |
| 接口文档格式不规范 | 容错解析 + 友好错误提示 |
| LLM 生成质量不稳定 | 质量门禁机制 |
| Token 过期 | 配置支持 Token 刷新 |

---

## 6. 任务分解预览

### Phase 1: 基础框架 (M0)
- [x] 001 - 项目初始化与依赖配置
  - 创建 requirements.txt
  - 配置 Python 环境
  - **PRD 覆盖**: 5.1 技术栈、5.2 依赖清单

- [x] 002 - 配置文件实现 (config.yaml)
  - 实现配置加载器
  - 支持环境变量解析
  - **PRD 覆盖**: 4.3 配置文件、验收标准 6.1

- [x] 003 - 接口文档解析器
  - OpenAPI 解析器
  - Postman 解析器
  - Markdown 解析器
  - **PRD 覆盖**: 1.3 核心功能、验收标准 6.1

### Phase 2: 执行入口选择器 (M1)
- [x] 004 - 入口选择器 CLI 实现
  - --entry 参数解析
  - --input 参数解析
  - **PRD 覆盖**: 3.2 执行入口选择器、验收标准 6.1

- [x] 005 - 跳过机制与参数校验
  - 节点跳过逻辑
  - 入口参数校验
  - **PRD 覆盖**: 4.1 执行入口选择器配置、验收标准 6.1

### Phase 3: 数据清洗与质量门禁 (M2)
- [x] 006 - 数据清洗节点实现
  - LLM 调用封装
  - 文档解析与标准化
  - 输出文件生成
  - **PRD 覆盖**: 4.4 接口文档清洗节点、验收标准 6.1

- [x] 007 - 质量门禁与重试机制
  - 质量评分解析
  - 重试逻辑 (≤3次)
  - 终止条件处理
  - **PRD 覆盖**: 4.5 质量门禁节点、验收标准 6.1

### Phase 4: 测试用例生成 (M3)
- [x] 008 - 四类用例生成器
  - 等价类划分节点
  - 边界值分析节点
  - 正常流测试节点
  - 异常流测试节点
  - **PRD 覆盖**: 4.6 测试用例生成节点、验收标准 6.1

- [x] 009 - 用例去重、合并与清理
  - 用例去重逻辑
  - 文件合并为 combined.json
  - 原始文件删除
  - **PRD 覆盖**: 4.6.5 用例去重处理、验收标准 6.1

### Phase 5: 测试执行与报告 (M4)
- [x] 010 - 测试执行引擎
  - HTTP 请求发起
  - 认证 Token 应用
  - LLM 响应分析
  - 结果记录
  - **PRD 覆盖**: 4.8 测试执行节点、验收标准 6.1

- [x] 011 - Allure 报告生成
  - 结果转换 XML
  - Allure 命令调用
  - **PRD 覆盖**: 4.9 报告生成节点、验收标准 6.1

### Phase 6: 定时任务调度器 (M5)
- [x] 012 - APScheduler 集成
  - 调度器核心实现
  - cron 表达式解析
  - 本地时区配置
  - **PRD 覆盖**: 3.3 定时任务调度器、验收标准 6.1

- [x] 013 - 状态持久化与通知
  - scheduler_state.json 管理
  - Webhook 通知
  - start/stop/status/run-now 命令
  - **PRD 覆盖**: 4.2 定时任务调度器配置、验收标准 6.1

---

## 7. 依赖关系

### 7.1 外部依赖

| 依赖 | 版本 | 用途 | 来源 |
|------|------|------|------|
| Python | 3.10+ | 运行环境 | python.org |
| requests | >=2.31.0 | HTTP 客户端 | PyPI |
| pyyaml | >=6.0 | 配置解析 | PyPI |
| openai | >=1.0.0 | LLM 调用 | PyPI |
| apscheduler | >=3.10.0 | 定时任务 | PyPI |
| pytest | >=7.4.0 | 测试框架 | PyPI |
| allure-pytest | >=2.13.0 | 报告生成 | PyPI |
| python-dotenv | >=1.0.0 | 环境变量 | PyPI |

### 7.2 外部服务

| 服务 | 用途 | 协议 |
|------|------|------|
| MiniMax API | LLM 能力 | HTTPS REST |
| 目标 API 服务器 | 被测接口 | HTTPS REST |
| Webhook URL | 通知回调 | HTTPS POST |

### 7.3 内部依赖

| 组件 | 依赖方 | 依赖内容 |
|------|--------|----------|
| 配置加载器 | 所有节点 | config.yaml |
| 数据清洗节点 | 测试用例生成 | cleaned_data |
| 用例去重器 | 测试执行 | combined.json |
| 测试执行引擎 | 报告生成 | test_results |

### 7.4 关键路径

```
配置加载器 → 数据清洗 → 质量门禁 → 测试用例生成 → 用例去重 → 测试执行 → 报告生成
                                              ↓
                                        定时调度器 (独立并行)
```

---

## 8. 成功标准

### 8.1 功能标准

| 验收项 | 成功标准 |
|--------|----------|
| 接口文档解析 | 支持 OpenAPI/Postman/Markdown 三种格式 |
| 数据清洗 | 生成标准化 JSON，质量评分可用 |
| 用例生成 | 四类用例并行生成，评分≥0.8 通过 |
| 用例去重 | 去除序号前缀，按 case_id 去重 |
| 测试执行 | 真实 HTTP 请求，LLM 分析响应 |
| 报告生成 | Allure 报告可正常打开 |
| 入口选择 | 4 种入口模式，跳过机制正确 |
| 定时调度 | 本地时间执行，状态持久化 |

### 8.2 质量标准

| 指标 | 标准 |
|------|------|
| 代码覆盖率 | ≥ 80% |
| 单元测试通过率 | 100% |
| LLM 重试次数 | ≤ 3 次 |
| 质量门禁阈值 | 清洗≥0.9，用例≥0.8 |

### 8.3 非功能标准

| 指标 | 标准 |
|------|------|
| LLM 支持 | MiniMax abab6.5-chat |
| 可配置性 | 支持多模型切换 |
| 错误信息 | 清晰可理解 |
| 独立性 | 可独立运行 |

---

## 9. 质量验证

### 9.1 PRD 功能覆盖检查

| PRD 功能项 | 状态 | 对应任务 |
|------------|------|----------|
| 多格式接口文档解析 | ✅ 覆盖 | 003 |
| 大模型驱动测试用例生成 | ✅ 覆盖 | 008 |
| 自动化测试执行引擎 | ✅ 覆盖 | 010 |
| Allure 报告生成 | ✅ 覆盖 | 011 |
| 质量门禁机制 | ✅ 覆盖 | 006, 007 |
| 执行入口选择器 | ✅ 覆盖 | 004, 005 |
| 定时任务调度器 | ✅ 覆盖 | 012, 013 |
| MiniMax abab6.5-chat 支持 | ✅ 覆盖 | 006, 008, 010 |
| API 认证令牌配置 | ✅ 覆盖 | 002 |
| 测试结果持久化 | ✅ 覆盖 | 010 |

### 9.2 任务覆盖检查

| 检查项 | PRD 引用 | Epic 状态 |
|--------|----------|-----------|
| OpenAPI 解析器 | 1.3 核心功能 | ✅ 003 |
| Postman 解析器 | 1.3 核心功能 | ✅ 003 |
| Markdown 解析器 | 1.3 核心功能 | ✅ 003 |
| LLM 数据清洗 | 4.4 接口文档清洗节点 | ✅ 006 |
| 质量门禁 (清洗) | 4.5 质量门禁节点 | ✅ 007 |
| 等价类用例生成 | 4.6.1 等价类划分节点 | ✅ 008 |
| 边界值用例生成 | 4.6.2 边界值分析节点 | ✅ 008 |
| 正常流用例生成 | 4.6.3 正常流测试节点 | ✅ 008 |
| 异常流用例生成 | 4.6.4 异常流测试节点 | ✅ 008 |
| 用例去重合并 | 4.6.5 用例去重处理 | ✅ 009 |
| 质量门禁 (用例) | 4.7 质量门禁节点 | ✅ 009 |
| 真实 HTTP 执行 | 4.8 测试执行节点 | ✅ 010 |
| LLM 响应分析 | 4.8 测试执行节点 | ✅ 010 |
| Allure 报告生成 | 4.9 报告生成节点 | ✅ 011 |
| 入口选择器 CLI | 3.2 执行入口选择器 | ✅ 004 |
| 跳过机制 | 4.1 执行入口选择器配置 | ✅ 005 |
| APScheduler 集成 | 3.3 定时任务调度器 | ✅ 012 |
| 状态持久化 | 4.2 定时任务调度器配置 | ✅ 013 |
| Webhook 通知 | 4.2 定时任务调度器配置 | ✅ 013 |

### 9.3 数据模型覆盖

| 数据模型 | 字段数 | 覆盖状态 |
|----------|--------|----------|
| CleanedAPIData | 25 | ✅ 完整 |
| TestCase | 11 | ✅ 完整 |
| TestResult | 13 | ✅ 完整 |

### 9.4 API 接口覆盖

| 接口类型 | 说明 | 实现方式 |
|----------|------|----------|
| LLM API | MiniMax abab6.5-chat | openai SDK |
| Webhook | 执行完成通知 | requests POST |
| 目标 API | 被测接口 | requests 库 |

---

## 10. 后续工作

### 10.1 任务分解

运行 `/pm:epic-decompose api-test-framework` 将 Epic 分解为具体任务文件。

### 10.2 开发顺序建议

1. **M0 基础框架** → M1 入口选择器 (依赖配置)
2. **M2 数据清洗** → M3 用例生成 (依赖清洗结果)
3. **M4 测试执行** → M5 定时调度 (可并行)

---

*Epic 创建完成时间: 2025-12-25T17:49:26Z*
*PRD 源文件: .claude/prds/api-test-framework.md*
