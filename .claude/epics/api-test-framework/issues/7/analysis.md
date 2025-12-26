---
issue: "7"
created: "2025-12-26T02:53:31Z"
---

# Issue #7 分析文档

## 任务概述

实现质量门禁节点（Quality Gate），评估数据清洗后数据的质量，并在质量不达标时触发重试机制。

**核心功能**：
- 评估数据质量评分（阈值 0.9）
- 质量评分 < 0.9 时自动触发重试
- 重试超过 3 次则终止测试
- 生成质量评估报告

**依赖关系**：依赖 #006 数据清洗节点实现完成

## 业务上下文

### 业务价值
质量门禁是测试流程中的关键质量保障环节。数据清洗的质量直接影响后续测试用例生成的有效性：
- **问题预防**：在数据流入下游节点前拦截低质量数据
- **成本节约**：避免在低质量数据上浪费测试执行资源
- **质量可控**：通过评分维度量化数据质量，提供改进方向

### 目标用户
- **测试工程师**：需要高质量的清洗数据来生成有效测试用例
- **开发人员**：通过质量报告了解 API 文档的质量问题
- **DevOps**：通过质量门禁阈值配置控制数据质量标准

### 受影响的工作流程
- 完整测试流程（api_documents 入口）：数据清洗 → **质量门禁** → 测试用例生成
- 从清洗数据开始（cleaned_data 入口）：**质量门禁** → 测试用例生成

### 成功指标
- 质量门禁检查通过率 > 90%
- 重试后质量提升率 > 70%
- 低质量数据问题定位准确率 > 85%

### 关键业务规则
1. 质量门禁阈值可配置（默认 0.9）
2. 最大重试次数可配置（默认 3 次）
3. 质量评分维度：完整性、准确性、一致性、可用性
4. 重试时应将改进建议传递给数据清洗节点
5. 超过最大重试次数应终止测试流程

## 技术方案

### 相关文件分析

| 文件 | 功能 | 复用方式 |
|------|------|----------|
| `src/nodes/data_cleaner.py` | 数据清洗节点 | 重用 `SYSTEM_PROMPT` 模式，依赖 `LLMClient` |
| `src/llm_client.py` | LLM 客户端 | 复用 `structured_output()` 方法 |
| `src/config_loader.py` | 配置加载器 | 复用 `get()` 方法获取配置 |
| `src/nodes/__init__.py` | 节点枚举 | 已有 `QUALITY_GATE_1` 定义 |
| `main.py` | 入口协调 | 已有 `QualityGate` 导入逻辑 |

### 现有架构
```
api_documents → DataCleaner → [清洗数据] → QualityGate → [质量通过] → TestGenerator
                                      ↓
                                 [质量不通过] → 重试 DataCleaner → 最多3次
```

### 扩展点
1. **新增 `src/nodes/quality_gate.py` 文件**
2. **在 `main.py` 中已有导入逻辑**，需实现 `QualityGate` 类
3. **日志目录**：`logs/`（已存在，需新增 quality_gate_*.json）

### 受影响文件

| 操作 | 文件 | 理由 |
|------|------|------|
| 创建 | `src/nodes/quality_gate.py` | 质量门禁核心实现 |
| 创建 | `tests/test_quality_gate.py` | 单元测试 |
| 修改 | `src/nodes/__init__.py` | 导出 QualityGate 类 |

## 依赖与集成

### 依赖模块
- `src.llm_client.LLMClient`：用于调用 LLM 评估数据质量
- `src.config_loader.ConfigLoader`：获取质量阈值和重试配置
- `src.nodes.data_cleaner.DataCleaner`：重试时重新调用清洗

### 被依赖模块
- `main.py`：`execute_from_entry()` 调用 `QualityGate.check()`
- 后续流程（测试用例生成）依赖质量门禁通过

### 数据流
```
输入: cleaned_data (List[Dict])
     ↓
QualityGate.check()
     ├─→ _evaluate_quality() → LLM 结构化输出
     ├─→ 质量评分 >= 阈值 → 返回 True
     └─→ 质量评分 < 阈值 → _retry_with_improvements() → 重试 DataCleaner
输出: True (通过) / False (不通过)
```

### 集成点
1. **配置集成**：`config.test.retry.quality_threshold` 和 `config.test.retry.max_attempts`
2. **日志集成**：`logs/quality_gate_{timestamp}.json`
3. **流程集成**：main.py 中 quality_gate 节点跳过逻辑

### 潜在破坏性变更
- 无破坏性变更
- 质量门禁为新增节点，不影响现有功能

## 实施计划

### 决策
- **操作**：创建新文件
- **理由**：质量门禁是独立业务实体，需要独立的模块
- **工作量**：约 6-8 小时

### 详细步骤

**Phase 1: 质量评估逻辑**
1. 创建 `src/nodes/quality_gate.py` 文件
2. 实现 `QualityGate` 类结构
3. 实现 `_evaluate_quality()` 方法调用 LLM 评估
4. 实现 `_summarize_data()` 方法汇总数据用于评估

**Phase 2: 重试机制**
1. 实现 `check()` 方法的阈值判断逻辑
2. 实现 `_retry_with_improvements()` 方法触发重试
3. 实现终止条件判断（max_retry 次后终止）

**Phase 3: 质量报告**
1. 实现 `_log_quality_result()` 方法记录评估日志
2. 实现 `get_quality_report()` 方法生成报告
3. 添加测试用例

### 文件操作计划

扩展现有文件：
| 操作 | 文件 | 理由 |
|------|------|------|
| 修改 | `src/nodes/__init__.py` | 导出 QualityGate 类 |

创建新文件：
| 操作 | 文件 | 理由 |
|------|------|------|
| 创建 | `src/nodes/quality_gate.py` | 质量门禁核心实现（约 150 行） |
| 创建 | `tests/test_quality_gate.py` | 单元测试（约 200 行） |

理由：质量门禁是独立业务实体，与数据清洗职责分离，符合单一职责原则。

## 风险与缓解

### 技术风险
| 风险 | 影响 | 缓解策略 |
|------|------|----------|
| LLM 评估结果不稳定 | 质量评分波动 | 增加评估提示词的确定性 |
| 重试导致无限循环 | 流程卡死 | 严格限制 max_retry 次数 |
| 质量评分 < 0.9 但无法改进 | 重试无效 | 3次后强制终止，记录日志 |

### 业务风险
| 风险 | 影响 | 缓解策略 |
|------|------|----------|
| 阈值设置过高 | 通过率过低 | 默认 0.9，可配置 |
| 质量报告无改进建议 | 无法定位问题 | LLM 生成具体建议 |

### 回滚策略
- 代码回滚：删除 `src/nodes/quality_gate.py` 和测试文件
- 配置回滚：质量门禁节点通过 `skip_nodes` 跳过
- 无数据库迁移

### 验证计划
- 单元测试覆盖所有分支
- 集成测试验证完整流程
- 手动测试验证日志输出

### 监控指标
- `quality_gate_pass_rate`：质量门禁通过率
- `quality_gate_retry_count`：平均重试次数
- `quality_gate_termination_count`：因超限终止次数
