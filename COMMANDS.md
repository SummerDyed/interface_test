# 智能测试系统 - 操作文档

## 目录

- [快速开始](#快速开始)
- [主命令](#主命令)
- [数据清洗](#数据清洗)
- [测试执行](#测试执行)
- [报告生成](#报告生成)
- [失败用例重试](#失败用例重试)
- [辅助脚本](#辅助脚本)

---

## 快速开始

```bash
# 1. 配置 config.yaml 中的 API token
# 2. 执行完整测试流程
python main.py --entry api_documents

# 3. 查看报告
open test_reports/latest/index.html
```

---

## 主命令

### 执行完整测试流程

从 API 文档开始，执行数据清洗、用例生成、执行、断言全流程：

```bash
python main.py --entry api_documents
```

### 从清洗数据继续执行

指定已清洗的数据文件继续后续流程：

```bash
python main.py --entry cleaned_data --input cleaned_data/接口名.json
```

**参数说明**：
- `--entry`: 入口类型 (`api_documents` | `cleaned_data`)
- `--input`: 清洗数据文件路径（仅 cleaned_data 模式需要）
- `--output`: 输出目录（可选）
- `--force`: 强制重新执行已完成的接口

**示例**：

```bash
# 执行单个接口
python main.py --entry cleaned_data --input cleaned_data/获取技师个人资料.json

# 强制重新执行
python main.py --entry cleaned_data --input cleaned_data/获取技师个人资料.json --force
```

---

## 数据清洗

### 独立执行数据清洗

清洗 API 文档生成标准化数据：

```bash
python main.py --entry api_documents
```

清洗后的数据保存在 `cleaned_data/` 目录：

```
cleaned_data/
├── cleaned_获取技师个人资料.json
├── cleaned_更新工作时间设置.json
└── ...
```

---

## 测试执行

### 顺序执行（每接口一个 LLM 会话）

```bash
# 默认顺序执行
python main.py --entry cleaned_data --input cleaned_data/接口.json
```

### 并行执行（多接口同时测试）

```bash
python main.py --entry api_documents --parallel true
```

**注意**：并行执行会增加 token 消耗，建议仅在验证重试逻辑时使用。

---

## 报告生成

### 自动生成报告

测试执行完成后自动生成，报告位置：`test_reports/`

```bash
# 手动生成报告
python -c "from src.nodes.report_generator import ReportGenerator; ReportGenerator().run()"
```

### 报告结构

```
test_reports/
├── latest/                    # 最新报告软链接
└── report_YYYYMMDD_HHMMSS/    # 时间戳报告目录
    ├── index.html             # 测试汇总首页
    ├── failed.html            # 失败用例详情
    └── report_接口名.html     # 各接口独立报告
```

---

## 失败用例重试

### 重试所有失败用例

```bash
python retry_failed.py
```

**功能**：
- 扫描 `test_results/` 中所有失败用例
- 重新执行 HTTP 请求
- 使用 LLM 重新分析响应
- 更新结果文件（自动覆盖）
- 重新生成报告

**输出示例**：

```
============================================================
Retry interface: 上传相册图片 (8 cases)
============================================================

  [VEL_ALBUMTYP_OPT] albumType可选参数-使用有效值1
    Request: POST http://120.79.173.8:8201/...
    Response: status=500
    [FAIL] Still failed: HTTP 500 服务端内部错误...

  ...

============================================================
Retry Summary:
  Total failed: 25
  Now passed: 17
  Still failed: 8
============================================================
```

---

## 辅助脚本

### 刷新 Token

更新配置中的认证 token：

```bash
python scripts/refresh_token.py
```

### 运行测试

```bash
# 运行所有测试
python -m pytest

# 运行指定测试文件
python -m pytest tests/nodes/test_report_generator.py

# 运行并查看详细输出
python -m pytest -v
```

---

## 目录结构

```
intelligent-test/
├── main.py                    # 主入口
├── retry_failed.py            # 失败用例重试脚本
├── config.yaml                # 配置文件
├── api_documents/             # API 文档目录
│   └── nurse/                 # 服务名
│       ├── 获取技师个人资料_OpenAPI.json
│       └── ...
├── cleaned_data/              # 清洗后的数据
│   └── cleaned_*.json
├── test_results/              # 测试执行结果
│   └── results_*.json
├── test_reports/              # 测试报告
│   └── report_*/
├── src/
│   ├── main.py               # 主流程逻辑
│   ├── config_loader.py      # 配置加载
│   ├── llm_client.py         # LLM 客户端
│   └── nodes/
│       ├── data_cleaner.py       # 数据清洗
│       ├── test_case_generator.py # 用例生成
│       ├── http_executor.py      # HTTP 执行
│       ├── db_validator.py       # 数据库验证
│       ├── response_analyzer.py  # 响应分析
│       └── report_generator.py   # 报告生成
└── scripts/
    └── refresh_token.py      # Token 刷新
```

---

## 常见问题

### 1. 401 未授权错误

Token 过期，需更新 `config.yaml` 中的 token：

```bash
# 更新 nurse 服务的 token
# 编辑 config.yaml，替换 maiban-nurse 下的 token 值
```

### 2. 500 服务端错误

服务器内部错误，需检查后端服务日志。

### 3. mysql-replication 警告

Binlog 监控功能需要安装依赖：

```bash
pip install mysql-replication
```

### 4. 报告未更新

重新生成报告：

```bash
python -c "from src.nodes.report_generator import ReportGenerator; ReportGenerator().run()"
```

---

## 配置文件说明

`config.yaml` 配置结构：

```yaml
services:
  maiban-nurse:              # 服务名
    url: http://xxx:8201/maiban-nurse
    token: eyJ0eXAiOi...     # JWT token

llm:
  model: minimax-vision
  api_key: xxx
  base_url: https://api.minimax.chat

prompts:
  # 提示词配置
```

---

## Token 消耗参考

| 操作 | 预估 Token |
|------|-----------|
| 数据清洗 (1 接口) | ~1,000 |
| 用例生成 (1 用例) | ~4,000 |
| 响应分析 (1 用例) | ~2,000 |
| 单接口完整流程 (30 用例) | ~180,000 |

---

## 最佳实践

1. **顺序执行**：生产环境使用默认顺序执行，降低 token 消耗
2. **Token 刷新**：Token 过期前及时更新
3. **定期清理**：清理旧的测试报告 `test_reports/`
4. **监控日志**：关注 `src/logger.py` 日志输出
