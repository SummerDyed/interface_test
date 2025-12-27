# 智能接口测试框架 - 使用说明

## 1. 项目简介

智能接口测试框架是一个基于大模型的自动化接口测试工具，支持：

- **多格式接口文档解析**：OpenAPI、Postman、Markdown
- **智能测试用例生成**：等价类、边界值、正常流、异常流
- **自动化测试执行**：真实HTTP请求 + LLM响应分析
- **多种执行模式**：完整流程、定点续跑、定时任务
- **可视化报告**：Allure格式测试报告

## 2. 环境准备

### 2.1 系统要求

- Python 3.10+
- pip 或 pipenv

### 2.2 安装依赖

```bash
pip install -r requirements.txt
```

主要依赖：
- `requests` - HTTP客户端
- `pyyaml` - 配置管理
- `openai` - LLM调用
- `apscheduler` - 定时任务
- `pytest` - 测试框架

### 2.3 配置环境变量

```bash
# MiniMax API Key（必需）
export MINIMAX_API_KEY="your_api_key_here"

# 默认认证Token（测试时使用）
export DEFAULT_TOKEN="your_bearer_token_here"
```

## 3. 配置说明

### 3.1 配置文件结构

编辑 `config.yaml`：

```yaml
# 大模型配置
llm:
  provider: minimax        # 大模型厂商
  model: abab6.5-chat      # 模型名称
  api_key: "${MINIMAX_API_KEY}"  # API密钥

# 认证配置
auth:
  default_token: "${DEFAULT_TOKEN}"  # 默认Token
  token_header: "Authorization"      # Token Header
  token_prefix: "Bearer "            # Token前缀

# 测试配置
test:
  retry:
    max_attempts: 3           # 重试上限
    quality_threshold: 0.9    # 清洗质量阈值
    case_quality_threshold: 0.8  # 用例质量阈值
```

### 3.2 文件夹结构

```
intelligent-test/
├── api_documents/           # 接口文档目录
│   ├── openapi.yaml
│   ├── postman_collection.json
│   └── markdown_api.md
│
├── cleaned_data/            # 清洗后的接口数据
├── test_cases/              # 测试用例目录
├── test_results/            # 测试结果目录
├── test_reports/            # 测试报告目录
├── logs/                    # 日志目录
├── config.yaml              # 配置文件
├── requirements.txt         # 依赖文件
└── main.py                  # 入口文件
```

## 4. 快速开始

### 4.1 准备接口文档

将接口文档放入 `api_documents/` 目录，支持以下格式：

**OpenAPI (YAML):**
```yaml
openapi: 3.0.0
paths:
  /api/v1/users:
    get:
      summary: 获取用户列表
      responses:
        '200':
          description: 成功
```

**Postman (JSON):**
```json
{
  "info": { "name": "My API" },
  "item": [
    {
      "name": "Get Users",
      "request": {
        "method": "GET",
        "url": "https://api.example.com/users"
      }
    }
  ]
}
```

**Markdown:**
```markdown
# 用户接口

## 获取用户列表

- **URL**: `/api/v1/users`
- **Method**: GET
- **Response**: 200
```

### 4.2 执行完整测试流程

```bash
python main.py --entry api_documents
```

这将执行完整流程：
1. 解析接口文档 → 2. 数据清洗 → 3. 质量门禁
4. 生成测试用例 → 5. 用例去重 → 6. 测试执行 → 7. 生成报告

## 5. 执行入口选择器

框架支持从任意节点开始执行，满足不同场景需求：

### 5.1 四种入口模式

| 入口点 | 命令 | 说明 |
|--------|------|------|
| `api_documents` | `--entry api_documents` | 从原始文档开始完整流程 |
| `cleaned_data` | `--entry cleaned_data --input <file>` | 跳过清洗，从清洗结果开始 |
| `test_cases` | `--entry test_cases --input <file>` | 跳过清洗和用例生成 |
| `test_results` | `--entry test_results --input <file>` | 仅生成报告 |

### 5.2 使用示例

```bash
# 从接口文档开始（完整流程）
python main.py --entry api_documents

# 从清洗数据开始（跳过数据清洗）
python main.py --entry cleaned_data --input cleaned_data/batch_001.json

# 从测试用例开始（跳过清洗和用例生成）
python main.py --entry test_cases --input test_cases/combined.json

# 从测试结果开始（仅生成报告）
python main.py --entry test_results --input test_results/results_20251225.json
```

## 6. 定时任务调度器

### 6.1 定时任务配置

在 `config.yaml` 中配置：

```yaml
scheduler:
  enabled: true                    # 启用定时任务
  timezone: "Asia/Shanghai"        # 时区（本地时间）
  mode: daily                      # 执行模式
  schedule: "0 2 * * *"            # Cron表达式
  run_on_startup: false            # 启动时是否立即执行
  notification:
    enabled: true                  # 启用通知
    webhook_url: "${WEBHOOK_URL}"  # Webhook地址
```

### 6.2 执行模式

| 模式 | Cron表达式 | 说明 |
|------|------------|------|
| `daily` | `0 2 * * *` | 每天凌晨2点 |
| `weekly` | `0 2 * * 1` | 每周一凌晨2点 |
| `monthly` | `0 2 1 * *` | 每月1号凌晨2点 |
| `custom` | 自定义 | 用户定义 |

### 6.3 调度器命令

```bash
# 启动调度器（默认每日凌晨2点）
python main.py scheduler start

# 启动调度器（每周执行）
python main.py scheduler start --mode weekly

# 启动调度器（每月执行）
python main.py scheduler start --mode monthly

# 启动调度器（自定义Cron）
python main.py scheduler start --cron "0 3 * * 1-5"

# 停止调度器
python main.py scheduler stop

# 查看调度器状态
python main.py scheduler status

# 立即执行一次（不改变定时配置）
python main.py scheduler run-now

# 重新加载配置
python main.py scheduler reload
```

## 7. 测试报告

### 7.1 报告位置

测试报告生成在 `test_reports/` 目录：

```
test_reports/
└── report_20251225_020000/
    ├── index.html          # Allure报告首页
    ├── assets/             # 静态资源
    └── plugins/            # 插件
```

### 7.2 查看报告

```bash
# 使用Allure命令行查看报告
allure serve test_reports/report_xxx/
```

或直接在浏览器中打开 `index.html`。

### 7.3 报告内容

- 测试用例通过/失败统计
- 失败用例详情和错误信息
- 测试执行时间统计
- 各接口测试覆盖情况

## 8. 常见问题

### 8.1 LLM调用失败

```
错误: API调用失败
解决:
1. 检查API Key是否正确配置
2. 检查网络连接
3. 确认模型名称是否正确
```

### 8.2 接口文档解析失败

```
错误: 无法解析接口文档
解决:
1. 检查文档格式是否标准
2. 确认文件编码为UTF-8
3. 验证OpenAPI/Postman规范
```

### 8.3 测试执行失败

```
错误: HTTP请求失败
解决:
1. 检查接口地址是否可访问
2. 确认认证Token有效
3. 查看日志获取详细错误信息
```

### 8.4 质量门禁不通过

```
错误: 质量评分低于阈值
解决:
1. 优化接口文档完整性
2. 检查文档格式规范
3. 系统会自动重试3次
```

## 9. 日志查看

### 9.1 日志文件

- `logs/scheduler.log` - 调度器日志
- `logs/execution_xxx.log` - 执行日志

### 9.2 查看日志

```bash
# 实时查看日志
tail -f logs/scheduler.log

# 查看错误日志
grep "ERROR" logs/*.log
```

## 10. 技术支持

如有问题，请查看：

1. `logs/` 目录下的执行日志
2. `test_results/` 目录下的测试结果文件
3. 项目 Issues 页面提交问题
