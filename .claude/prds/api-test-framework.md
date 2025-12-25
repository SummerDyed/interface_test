---
name: api-test-framework
description: 基于大模型的智能接口测试框架，支持多格式接口文档解析和自动化测试用例生成
status: backlog
created: 2025-12-25T08:15:36Z
updated: 2025-12-25T17:42:53Z
---

# 智能接口测试框架 PRD

## 1. 项目概述

### 1.1 背景
随着微服务架构的普及，接口测试已成为质量保障的重要环节。传统接口测试面临以下挑战：
- 测试用例设计依赖人工经验，覆盖率难以保证
- 多格式接口文档（OpenAPI/Postman/Markdown）解析困难
- 测试用例与接口文档难以保持同步
- 异常场景和边界条件容易被遗漏

### 1.2 目标
构建一个基于大模型的智能接口测试框架，实现：
- 自动化解析多格式接口文档
- 智能生成高质量测试用例（等价类、边界值、正常流、异常流）
- 自动化执行测试并生成报告
- 支持大模型厂商和模型的可配置切换

### 1.3 范围

#### 核心功能
- [ ] 多格式接口文档解析（OpenAPI、Postman、Markdown）
- [ ] 大模型驱动的测试用例智能生成
- [ ] 自动化测试执行引擎
- [ ] 测试报告生成（Allure格式）
- [ ] 质量门禁机制（数据清洗质量评分、测试用例质量评分）
- [ ] **执行入口选择器（支持从任意节点/数据源开始执行）**
- [ ] **定时任务调度器（支持本地时间定时触发全流程执行）**

#### 非功能范围
- [ ] 支持MiniMax、OpenAI、Claude等多种大模型
- [ ] 支持API认证令牌配置
- [ ] 支持测试结果持久化存储

---

## 2. 用户故事

### 2.1 核心用户故事

**作为** 测试工程师，
**我希望** 能够自动解析项目中的接口文档，
**以便** 快速获取标准化的接口信息。

**作为** 测试工程师，
**我希望** 系统能根据接口文档自动生成测试用例，
**以便** 减少人工设计测试用例的时间。

**作为** 质量负责人，
**我希望** 系统能生成Allure测试报告，
**以便** 清晰了解测试覆盖率和失败原因。

**作为** 测试工程师，
**我希望** 能够选择从任意节点/数据源开始执行测试流程，
**以便** 快速复用已有的清洗数据或测试用例，无需重复执行前置节点。

**作为** 质量负责人，
**我希望** 能够设置定时任务，在指定时间自动执行完整测试流程，
**以便** 在非工作时间自动运行测试，第二天查看测试报告。

---

## 3. 系统架构

### 3.1 整体流程

```
┌──────────────────────────────────────────────────────────────────┐
│                         完整测试流程                               │
└──────────────────────────────────────────────────────────────────┘

┌─────────────────┐    ┌─────────────────┐    ┌─────────────────┐
│  接口文档文件夹  │ → │    数据清洗节点  │ → │   质量门禁节点   │
│  api_documents/ │    │  LLM调用+解析   │    │  评分≥0.9       │
└─────────────────┘    └─────────────────┘    └─────────────────┘
                                                       │
                              ┌────────────────────────┘
                              │
                              ▼                      (重试≤3次)
                       ┌─────────────────┐
                       │   重试机制       │
                       │  重新数据清洗    │
                       └─────────────────┘

                               │
                               ▼
                       ┌─────────────────┐
                       │   并行生成节点   │───────────────────────┐
                       │  等价类划分      │                       │
                       │  边界值分析      │                       │
                       │  正常流测试      │                       │
                       │  异常流测试      │                       │
                       └─────────────────┘                       │
                               │                                 │
                               ▼                                 │
                       ┌─────────────────┐                       │
                       │   用例去重处理   │                       │
                       │  去标题序号      │                       │
                       └─────────────────┘                       │
                               │                                 │
                               ▼                                 │
                       ┌─────────────────┐                       │
                       │   质量门禁节点   │                       │
                       │  评分≥0.8        │                       │
                       └─────────────────┘                       │
                               │                                 │
              ┌────────────────┴────────────────┐                │
              │                                  │                │
              ▼                                  ▼                │
       ┌─────────────────┐              ┌─────────────────┐       │
       │  合并为          │              │   重试机制       │       │
       │  combined.json  │              │  重新用例生成    │       │
       └─────────────────┘              └─────────────────┘       │
              │                                  │                │
              │                                  │                │
              │                   ┌──────────────┴────────────────┘
              │                   │
              │                   ▼
              │          ┌─────────────────┐
              │          │  删除四个原始文件 │
              │          │  (仅保留combined)│
              │          └─────────────────┘
              │                   │
              └───────────────────┼─────────────────────────┐
                                  │                         │
                                  ▼                         ▼
                        ┌─────────────────┐       ┌─────────────────┐
                        │   测试执行节点   │       │   测试报告节点   │
                        │  真实HTTP请求    │ ←     │  Allure报告生成 │
                        │  +LLM分析响应    │       └─────────────────┘
                        └─────────────────┘
                                  │
                                  ▼
                        ┌─────────────────┐
                        │   测试结果文件   │
                        │  test_results/  │
                        └─────────────────┘
```

### 3.2 执行入口选择器

**入口节点支持**：

| 入口点 | 数据源 | 说明 |
|--------|--------|------|
| `api_documents` | 接口文档目录 | 从原始接口文档开始完整流程 |
| `cleaned_data` | 清洗后数据文件 | 跳过数据清洗，从清洗结果开始 |
| `test_cases` | 测试用例目录 | 跳过数据清洗和用例生成，从已有用例开始 |
| `test_results` | 测试结果文件 | 仅生成报告，跳过测试执行 |

**执行流程**：
```
# 从接口文档开始（完整流程）
python main.py --entry api_documents

# 从清洗数据开始（跳过数据清洗）
python main.py --entry cleaned_data --input cleaned_data_20251225.json

# 从测试用例开始（跳过清洗和用例生成）
python main.py --entry test_cases --input test_cases/combined.json

# 从测试结果开始（仅生成报告）
python main.py --entry test_results --input test_results/results.json
```

### 3.3 定时任务调度器

**定时执行策略**：

| 执行模式 | Cron表达式 | 说明 |
|----------|------------|------|
| 每日执行 | `0 2 * * *` | 每天凌晨2点执行 |
| 每周执行 | `0 2 * * 1` | 每周一凌晨2点执行 |
| 月度执行 | `0 2 1 * *` | 每月1号凌晨2点执行 |
| 自定义 | 用户定义 | 支持标准Cron表达式 |

**定时任务配置**：
```yaml
scheduler:
  enabled: true                    # 是否启用定时任务
  timezone: "Asia/Shanghai"        # 时区配置（本地时间）
  schedule: "0 2 * * *"            # Cron表达式
  mode: daily                      # 预设模式（可覆盖schedule）
  run_on_startup: false            # 启动时是否立即执行一次
  notification:
    enabled: true                  # 执行完成是否通知
    webhook_url: "${WEBHOOK_URL}"  # 通知Webhook
```

**命令行定时操作**：
```bash
# 启动定时任务（默认每日凌晨2点）
python main.py scheduler start

# 启动定时任务（每周一执行）
python main.py scheduler start --mode weekly

# 启动定时任务（自定义Cron）
python main.py scheduler start --cron "0 3 * * 1-5"

# 停止定时任务
python main.py scheduler stop

# 查看定时任务状态
python main.py scheduler status

# 立即执行一次（不改变定时配置）
python main.py scheduler run-now
```

### 3.4 文件夹结构

```
intelligent-test/
├── api_documents/           # 接口文档目录
│   ├── openapi.yaml
│   ├── postman_collection.json
│   └── markdown_api.md
│
├── cleaned_data/            # 清洗后的接口数据目录
│   └── cleaned_xxx.json
│
├── test_cases/              # 测试用例目录
│   ├── equivalence_xxx.json
│   ├── boundary_xxx.json
│   ├── normal_xxx.json
│   ├── abnormal_xxx.json
│   └── combined.json        # 合并去重后的用例
│
├── test_results/            # 测试结果目录
│   └── results_xxx.json
│
├── test_reports/            # 测试报告目录
│   └── report_xxx/
│
├── logs/                    # 日志目录
│   ├── scheduler.log        # 调度器日志
│   └── execution_xxx.log    # 执行日志
│
├── config.yaml              # 配置文件
├── requirements.txt         # 依赖文件
└── main.py                  # 入口文件
```

---

## 4. 详细需求

### 4.1 执行入口选择器配置

**配置项**：
```yaml
# 执行入口配置
entry:
  default: api_documents  # 默认入口
  allowed:
    - api_documents   # 完整流程
    - cleaned_data    # 从清洗数据开始
    - test_cases      # 从测试用例开始
    - test_results    # 从测试结果开始
```

**命令行参数**：
- `--entry <entry_point>`: 指定执行入口（必填）
- `--input <file_path>`: 指定输入文件（清洗数据/测试用例/测试结果入口需要）
- `--output <dir_path>`: 指定输出目录（可选）

**入口校验规则**：
1. `api_documents`: 检查api_documents目录是否存在且非空
2. `cleaned_data`: 检查指定的清洗数据文件是否存在
3. `test_cases`: 检查指定的测试用例文件是否存在
4. `test_results`: 检查指定的测试结果文件是否存在

**跳过机制**：
- 从`cleaned_data`入口：跳过节点1（数据清洗）和节点2（质量门禁）
- 从`test_cases`入口：跳过节点1-4（清洗、门禁、用例生成）
- 从`test_results`入口：跳过节点1-6（清洗、门禁、用例生成、执行），仅执行报告生成

### 4.2 定时任务调度器配置

**定时任务配置项**：
```yaml
# 定时任务配置
scheduler:
  enabled: false                   # 是否启用定时任务（默认关闭）
  timezone: "Asia/Shanghai"        # 时区（使用本地时间）
  mode: daily                      # 预设模式：daily/weekly/monthly/custom
  schedule: "0 2 * * *"            # 自定义Cron表达式（仅mode=custom时生效）
  run_on_startup: false            # 启动时是否立即执行一次
  notification:
    enabled: false                 # 是否启用执行完成通知
    webhook_url: ""                # Webhook通知地址
```

**定时任务管理器功能**：

| 功能 | 说明 |
|------|------|
| 启动调度器 | 根据配置启动定时任务 |
| 停止调度器 | 暂停定时任务执行 |
| 查看状态 | 显示当前调度器状态和下次执行时间 |
| 立即执行 | 触发一次立即执行（不修改定时配置） |
| 时区支持 | 支持本地时区配置 |
| 持久化 | 调度器状态持久化到文件 |

**定时任务管理器命令**：

```bash
# 启动调度器（默认每日凌晨2点）
python main.py scheduler start

# 启动调度器（每周执行）
python main.py scheduler start --mode weekly

# 启动调度器（每月执行）
python main.py scheduler start --mode monthly

# 启动调度器（自定义Cron表达式）
python main.py scheduler start --cron "0 3 * * 1-5"

# 停止调度器
python main.py scheduler stop

# 查看调度器状态
python main.py scheduler status

# 立即执行一次
python main.py scheduler run-now

# 重新加载配置
python main.py scheduler reload
```

**技术实现**：
- 使用 `schedule` 库或 APScheduler 实现定时任务
- 调度器状态存储在 `scheduler_state.json` 文件
- 支持进程守护，防止调度器意外停止
- 执行日志记录到 `logs/scheduler.log`

### 4.3 配置文件 (config.yaml)

```yaml
# 大模型配置
llm:
  provider: minimax  # 大模型厂商
  model: abab6.5-chat  # 模型名称
  api_key: "${MINIMAX_API_KEY}"  # API密钥（支持环境变量）

# 认证配置
auth:
  default_token: "${DEFAULT_TOKEN}"  # 默认认证令牌
  token_header: "Authorization"  # Token header名称
  token_prefix: "Bearer "  # Token前缀

# 测试配置
test:
  retry:
    max_attempts: 3  # 重试上限
    quality_threshold: 0.9  # 质量门禁阈值（清洗）
    case_quality_threshold: 0.8  # 测试用例质量阈值
```

### 4.4 接口文档清洗节点

**节点职责**：
- 解析api_documents目录下的所有接口文档
- 调用大模型提取标准化接口信息
- 输出标准化JSON格式到清洗结果文件

**输入**：api_documents/*.{yaml/json/md}
**输出**：清洗后的接口数据文件

**LLM提示词**：
```
你是一个数据清洗专家，请将API文档转换为以下JSON格式：

{
  "doc_id": "batch_20251222_001",
  "filename": "文件名.yaml",
  "file_type": "yaml",
  "file_hash": "MD5哈希",
  "document_format": "openapi",
  "api_version": "1.0.0",
  "endpoint_path": "/api/v1/xxx",
  "http_method": "POST",
  "endpoint_summary": "简要描述",
  "endpoint_description": "详细描述",
  "request_parameters": [{"name":"参数名","in":"body","type":"string","required":true}],
  "request_body_schema": {"type":"object","properties":{}},
  "request_body_example": {"username":"test"},
  "authentication_type": "none",
  "authentication_details": null,
  "response_status_codes": ["200","400"],
  "response_schemas": {"200":{"type":"object"}},
  "response_examples": {"200":{"code":0}},
  "error_codes": [{"code":400,"message":"错误"}],
  "tags": ["标签1"],
  "category": "auth",
  "completeness_score": 95,
  "validation_errors": [],
  "uploaded_at": "2025-12-22T12:00:00Z",
  "created_at": "2025-12-22T12:00:00Z",
  "updated_at": "2025-12-22T12:00:00Z"
}

要求：
1. 提取所有端点，每个端点一个JSON对象
2. 所有JSON字段用标准格式
3. HTTP方法用大写 (GET/POST/PUT/DELETE/PATCH)
4. 计算完整性评分 (0-100)
5. 输出数组格式

开始清洗：
```

### 4.5 质量门禁节点（清洗结果）

**节点职责**：
- 评估清洗后数据的质量评分
- 质量评分 < 0.9 时触发重试
- 重试超过3次则终止测试

**重试机制**：
- 重试时覆盖原接口数据文档
- 最大重试次数：3次

### 4.6 测试用例生成节点（并行）

四个节点并行执行，各自生成不同类型的测试用例：

#### 4.6.1 等价类划分节点

**LLM提示词**：
```
你是一个资深的API测试专家，擅长等价类划分测试方法。请根据API接口文档，生成高质量的测试用例。

等价类划分策略：
1. 有效等价类：符合API规范的有效参数值
2. 无效等价类：不符合API规范的无效参数值
3. 边界等价类：参数值的临界边界
4. 类型等价类：不同数据类型的参数值
5. 每个等价类至少生成1-2个测试用例

输出JSON格式（test_cases表结构）：
{
  "test_cases": [
    {
      "case_id": "TCXXX",
      "title": "测试用例标题",
      "description": "详细描述测试目的、验证的参数等价类、测试的API接口",
      "preconditions": "前置条件描述（认证状态、环境准备、数据准备）",
      "test_steps": [
        {
          "step": 1,
          "action": "发送HTTP请求",
          "expected": "预期响应"
        }
      ],
      "expected_result": "最终预期结果（响应状态码、响应体、数据库变化等）",
      "test_type": "functional",
      "priority": 1,
      "module": "API模块名",
      "tags": ["等价类", "API测试", "接口名", "标签"],
      "status": "ready"
    }
  ]
}

输出要求：
1. 生成5-7个测试用例
2. 每个用例必须明确标注验证的参数和等价类
3. 测试步骤要包含完整的HTTP请求信息
4. JSON格式输出
5. 重点关注参数验证、类型检查、格式验证
```

#### 4.6.2 边界值分析节点

**LLM提示词**：
```
你是一个资深的API测试专家，擅长边界值分析方法。请根据API接口文档，生成高质量的测试用例。

边界值分析策略：
1. 数值边界：参数的最小值、最大值
2. 长度边界：字符串、数组的最小长度、最大长度
3. 数量边界：分页参数、限制数量的边界
4. 时间边界：时间戳、日期的边界
5. 精确度边界：小数位、浮点数的精度边界

输出JSON格式（test_cases表结构）：
{
  "test_cases": [
    {
      "case_id": "TCXXX",
      "title": "测试用例标题",
      "description": "详细描述测试目的、验证的边界值、测试的API接口",
      "preconditions": "前置条件描述（认证状态、环境准备、数据准备）",
      "test_steps": [
        {
          "step": 1,
          "action": "发送HTTP请求",
          "expected": "预期响应"
        }
      ],
      "expected_result": "最终预期结果（响应状态码、响应体、数据库变化等）",
      "test_type": "functional",
      "priority": 1,
      "module": "API模块名",
      "tags": ["边界值", "API测试", "接口名", "标签"],
      "status": "ready"
    }
  ]
}

输出要求：
1. 生成5-8个测试用例
2. 每个用例必须明确标注验证的边界值
3. 测试步骤要包含完整的HTTP请求信息
4. JSON格式输出
5. 重点关注数值限制、长度限制、分页边界等
```

#### 4.6.3 正常流测试节点

**LLM提示词**：
```
你是一个资深的API测试专家，擅长正常流测试方法。请根据API接口文档，生成高质量的测试用例。

正常流测试策略：
1. 完整业务流程：从开始到结束的完整API调用序列
2. 典型使用场景：最常见、最重要的API调用方式
3. 最佳实践路径：按照推荐方式使用API的流程
4. 数据正确性：确保输入数据完全符合API规范
5. 期望行为：验证API按设计规范正常工作

输出JSON格式（test_cases表结构）：
{
  "test_cases": [
    {
      "case_id": "TCXXX",
      "title": "测试用例标题",
      "description": "详细描述测试目的、正常流路径、验证的业务逻辑、API调用序列",
      "preconditions": "前置条件描述（认证状态、环境准备、已有数据）",
      "test_steps": [
        {
          "step": 1,
          "action": "发送HTTP请求",
          "expected": "预期响应"
        }
      ],
      "expected_result": "最终预期结果（响应状态码、响应体、数据变化、状态转换）",
      "test_type": "functional",
      "priority": 1,
      "module": "API模块名",
      "tags": ["正常流", "API测试", "接口名", "标签"],
      "status": "ready"
    }
  ]
}

输出要求：
1. 生成3-5个测试用例
2. 每个用例代表一条完整的正常API调用路径
3. 测试步骤要详细、按顺序、可执行
4. 覆盖核心业务流程
5. 确保输入数据的正确性和完整性
6. JSON格式输出
```

#### 4.6.4 异常流测试节点

**LLM提示词**：
```
你是一个资深的API测试专家，擅长异常流测试方法。请根据API接口文档，生成高质量的测试用例。

异常流测试策略：
1. 输入异常：错误的参数格式、类型、范围、必填项
2. 认证异常：无效Token、Token过期、权限不足
3. 业务异常：违反业务规则、资源不存在、状态冲突
4. 系统异常：服务器错误、数据库异常、依赖服务不可用
5. 网络异常：超时、连接中断、服务不可达

输出JSON格式（test_cases表结构）：
{
  "test_cases": [
    {
      "case_id": "TCXXX",
      "title": "测试用例标题",
      "description": "详细描述测试目的、异常场景、错误处理验证点、测试的API接口",
      "preconditions": "前置条件描述（异常发生前的状态）",
      "test_steps": [
        {
          "step": 1,
          "action": "发送HTTP请求",
          "expected": "预期响应"
        }
      ],
      "expected_result": "最终预期结果（错误状态码、错误信息、错误处理方式）",
      "test_type": "functional",
      "priority": 1,
      "module": "API模块名",
      "tags": ["异常流", "API测试", "接口名", "错误处理"],
      "status": "ready"
    }
  ]
}

输出要求：
1. 生成7-10个测试用例
2. 输入异常：3-4个用例
3. 认证异常：2个用例
4. 业务异常：2个用例
5. 系统异常：1-2个用例
6. 每个用例必须明确标注异常类型
7. 验证错误提示的友好性和准确性
8. JSON格式输出
```

#### 4.6.5 用例去重处理

**去重规则**：
- 去除用例标题中的序号前缀（如"1. 测试xxx" → "测试xxx"）
- 根据case_id去重，保留第一个出现的用例

**去重时机**：在四个并行节点生成用例完成后、质量门禁节点执行前进行去重处理

**文件合并策略**：
- 合并四个节点生成的用例文件为一个 combined.json
- 质量门禁（测试用例）评分 ≥ 0.8 后，删除四个原始用例文件（equivalence_xxx.json、boundary_xxx.json、normal_xxx.json、abnormal_xxx.json）
- 仅保留 combined.json 作为后续测试执行的输入

### 4.7 质量门禁节点（测试用例）

**节点职责**：
- 评估测试用例的质量评分
- 质量评分 < 0.8 时触发重试
- 重试超过3次则终止测试

### 4.8 测试执行节点

**节点职责**：
- 读取去重后的测试用例文件
- 使用 `requests` 库发起**真实HTTP请求**调用接口
- 根据清洗后的接口数据构建请求（URL、Method、Headers、Body）
- 使用配置的认证Token（Bearer Token）
- 记录实际响应状态码、响应时间、响应体
- 调用LLM分析响应结果是否符合预期
- 生成测试结果文件

**执行流程**：
```
1. 读取 test_cases/combined.json 中的测试用例
2. 解析测试步骤中的HTTP请求信息
3. 发起真实HTTP请求（GET/POST/PUT/DELETE/PATCH）
4. 记录响应：状态码、响应时间、响应体
5. 调用LLM分析：响应是否与预期一致
6. 生成 test_results/results_xxx.json
```

**LLM响应分析提示词**：
```
你是一个测试结果分析专家，请根据以下测试执行结果，判断测试是否通过：

测试用例信息：
- 用例ID：{case_id}
- 预期结果：{expected_result}
- 预期状态码：{expected_status_code}

实际执行结果：
- 实际状态码：{actual_status_code}
- 实际响应：{actual_response}
- 执行时长：{duration}ms

请判断测试是否通过：
1. 状态码是否匹配
2. 响应体是否包含预期内容或符合预期格式
3. 响应时间是否在合理范围内（< 5s）

请返回JSON格式：
{
  "passed": true/false,
  "reason": "通过/失败的原因说明",
  "actual_result": "实际响应摘要"
}
```

**输出**：test_results/results_xxx.json

### 4.9 报告生成节点

**节点职责**：
- 解析测试结果文件
- 生成Allure格式的测试报告
- 输出到test_reports目录

---

## 5. 技术详情

### 5.1 技术栈

- **语言**: Python 3.10+
- **依赖管理**: pip/pipenv
- **HTTP客户端**: requests
- **LLM调用**: MiniMax SDK / OpenAI兼容接口
- **报告生成**: allure-pytest / 自定义模板
- **定时任务**: APScheduler
- **配置管理**: PyYAML

### 5.2 依赖清单 (requirements.txt)

```
# Core
requests>=2.31.0
pyyaml>=6.0

# LLM
openai>=1.0.0

# Scheduler
apscheduler>=3.10.0

# Testing
pytest>=7.4.0
allure-pytest>=2.13.0

# Utilities
python-dotenv>=1.0.0
```

### 5.3 数据模型

#### 清洗后的接口数据 (CleanedAPIData)
| 字段 | 类型 | 说明 |
|------|------|------|
| doc_id | string | 文档批次ID |
| filename | string | 原文件名 |
| file_type | string | 文件类型 |
| file_hash | string | 文件MD5哈希 |
| document_format | string | 文档格式（openapi/postman/markdown） |
| api_version | string | API版本 |
| endpoint_path | string | 端点路径 |
| http_method | string | HTTP方法 |
| endpoint_summary | string | 简要描述 |
| endpoint_description | string | 详细描述 |
| request_parameters | array | 请求参数列表 |
| request_body_schema | object | 请求体Schema |
| request_body_example | object | 请求体示例 |
| authentication_type | string | 认证类型 |
| authentication_details | object | 认证详情 |
| response_status_codes | array | 响应状态码列表 |
| response_schemas | object | 响应Schema |
| response_examples | object | 响应示例 |
| error_codes | array | 错误码列表 |
| tags | array | 标签 |
| category | string | 分类 |
| completeness_score | number | 完整性评分 |
| validation_errors | array | 验证错误 |
| uploaded_at | string | 上传时间 |
| created_at | string | 创建时间 |
| updated_at | string | 更新时间 |

#### 测试用例 (TestCase)
| 字段 | 类型 | 说明 |
|------|------|------|
| case_id | string | 用例ID（TC001格式） |
| title | string | 用例标题 |
| description | string | 详细描述 |
| preconditions | string | 前置条件 |
| test_steps | array | 测试步骤 |
| expected_result | string | 期望结果 |
| test_type | string | 测试类型 |
| priority | number | 优先级（1-4） |
| module | string | 模块名 |
| tags | array | 标签 |
| status | string | 状态 |

#### 测试结果 (TestResult)
| 字段 | 类型 | 说明 |
|------|------|------|
| result_id | string | 结果ID |
| test_case_id | string | 关联用例ID |
| report_id | string | 报告ID |
| execution_status | string | 执行状态 |
| execution_duration | number | 执行时长 |
| actual_result | string | 实际结果 |
| expected_result | string | 期望结果 |
| error_message | string | 错误信息 |
| failure_reason | string | 失败原因 |
| logs | array | 执行日志 |
| attachments | array | 附件 |
| created_at | string | 创建时间 |
| updated_at | string | 更新时间 |

---

## 6. 验收标准

### 6.1 功能验收

- [ ] 配置文件支持大模型厂商、模型、API Key配置
- [ ] 配置文件支持默认Token配置
- [ ] 能够解析OpenAPI、Postman、Markdown格式的接口文档
- [ ] 数据清洗节点能生成标准化接口数据
- [ ] 质量门禁节点能正确评分并触发重试
- [ ] 四个测试用例生成节点能并行执行
- [ ] 用例能正确去重（去除标题序号）
- [ ] 质量门禁通过后，四个原始用例文件被删除，仅保留combined.json
- [ ] 测试执行节点能发起真实HTTP请求
- [ ] 测试执行节点能调用LLM分析响应结果
- [ ] 测试结果文件能正确生成
- [ ] Allure报告能正确生成
- [ ] 执行入口选择器支持4种入口模式
- [ ] 从任意入口开始能正确跳过前置节点
- [ ] 入口参数校验能正确识别无效输入
- [ ] 定时任务调度器支持每日/每周/每月/自定义模式
- [ ] 定时任务能正确触发全流程执行
- [ ] 调度器支持启动/停止/状态查看/立即执行命令
- [ ] 定时任务使用本地时间按时执行

### 6.2 非功能验收

- [ ] 支持MiniMax abab6.5-chat模型
- [ ] 支持配置切换不同大模型
- [ ] 测试框架可独立运行
- [ ] 错误信息清晰可理解
- [ ] 支持重试机制和质量门禁

---

## 7. 依赖关系

### 7.1 外部依赖

- **MiniMax API**: 提供LLM能力
- **Python 3.10+**: 运行环境
- **APScheduler**: 定时任务调度
- **Allure**: 测试报告生成

### 7.2 内部依赖

- 无内部依赖，作为独立模块存在

---

## 8. 风险与缓解

| 风险 | 可能性 | 影响 | 缓解措施 |
|------|--------|------|----------|
| LLM API调用失败 | 中 | 高 | 添加重试机制和错误处理 |
| 接口文档格式不规范 | 高 | 中 | 增强文档解析容错能力 |
| 大模型生成质量不稳定 | 中 | 中 | 质量门禁机制确保输出质量 |
| Token过期失效 | 低 | 高 | 支持Token刷新机制 |

---

## 9. 里程碑

### M0: 基础框架搭建
- [ ] 项目初始化
- [ ] 配置文件实现（config.yaml）
- [ ] 接口文档解析器（OpenAPI/Postman/Markdown）

### M1: 执行入口选择器
- [ ] 入口选择器实现（4种入口模式）
- [ ] 跳过机制实现（节点1-6）
- [ ] 入口参数校验

### M2: 数据清洗与质量门禁
- [ ] 数据清洗节点
- [ ] 质量门禁节点
- [ ] 重试机制

### M3: 测试用例生成
- [ ] 等价类节点
- [ ] 边界值节点
- [ ] 正常流节点
- [ ] 异常流节点
- [ ] 用例去重

### M4: 测试执行与报告
- [ ] 测试执行节点（真实HTTP请求）
- [ ] 测试结果生成
- [ ] Allure报告生成

### M5: 定时任务调度器
- [ ] 调度器核心实现（APScheduler）
- [ ] 状态持久化（scheduler_state.json）
- [ ] Webhook通知
- [ ] 调度器命令（start/stop/status/run-now）

---

## 10. 后续迭代

### v2.0 规划
- [ ] 支持更多大模型厂商（OpenAI、Claude、文心一言）
- [ ] 支持测试用例持久化到数据库
- [ ] 支持CI/CD集成
- [ ] 提供Web管理界面
