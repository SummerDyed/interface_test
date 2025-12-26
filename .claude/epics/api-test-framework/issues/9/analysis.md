---
issue: 9
started: 2025-12-26T07:15:00Z
status: in_progress
---

# Issue #9 技术分析

## 任务概述

实现测试用例去重、合并为 combined.json，并清理原始用例文件。

**核心功能**：
- 去除用例标题中的序号前缀
- 根据 case_id 去重
- 合并四个用例文件为 combined.json
- 质量门禁通过后删除原始文件

**目标文件**: `nodes/case_deduplicator.py`

## 业务上下文

### 业务价值
- 确保测试用例唯一性，避免重复执行导致的测试资源浪费
- 合并后便于测试执行节点统一处理
- 减少文件数量，简化后续流程

### 用户角色
- 测试开发工程师：需要唯一且规范的测试用例
- 测试执行节点：需要统一的用例输入格式

### 成功指标
- 用例去重率 ≥ 95%
- 合并后 combined.json 包含所有唯一用例
- 原始文件清理后仅保留 combined.json

### 受影响的工作流
- 用例生成流程（四个生成器输出 → 合并去重）
- 测试执行流程（使用 combined.json 作为输入）

### 关键业务规则
- 根据 case_id 去重，保留第一个出现的用例
- 重新生成连续的 case_id (TC001, TC002, ...)
- 质量门禁通过后才能清理原始文件

## 技术方案

### 相关文件分析

**项目结构**：
```
src/nodes/
├── __init__.py
├── quality_gate.py       # 质量门禁（参考模式）
├── data_cleaner.py       # 数据清洗器
├── test_generator.py     # 测试用例生成器（核心参考）
└── generators/
    ├── __init__.py
    ├── base_generator.py # 基础生成器类
    ├── equivalence_generator.py
    ├── boundary_generator.py
    ├── normal_flow_generator.py
    └── abnormal_flow_generator.py
```

**现有模式分析**：
- 继承模式：无需继承基类，作为独立工具类使用
- 文件操作：使用 `Path` from pathlib，`json` 序列化
- 配置访问：`self.config.get('path.to.key', default)`
- 时间戳：`datetime.now(timezone.utc).strftime()` 或 `.isoformat()`
- 输出去向：`test_cases/` 目录
- 文件头注释：使用 `"""中文描述"""` 三引号格式

### 受影响的文件

| 文件 | 操作 | 理由 |
|------|------|------|
| `src/nodes/case_deduplicator.py` | 创建 | 新模块，负责用例去重和合并 |

### 依赖与集成

**依赖模块**：
- `src.nodes.test_generator.TestGenerator` 的输出结果（`Dict[str, List[Dict]]`）
- `src.nodes.quality_gate.QualityGate` 的质量评分
- `src.config_loader.ConfigLoader` 读取质量门禁阈值

**数据流**：
```
TestGenerator.run_parallel() 返回 results
    → CaseDeduplicator.process(results) 处理
    → combined.json + 去重报告
```

**API 合约**：
- 输入：`Dict[str, List[Dict]]`，key 为 'equivalence', 'boundary', 'normal', 'abnormal'
- 输出：`combined.json`（包含所有唯一用例）+ 去重报告

**潜在破坏性变更**：
- 无（仅新增模块，不影响现有功能）

**性能考虑**：
- O(n) 去重（使用 Set）
- 内存中处理，假设单次用例数量 < 10000

## 实施计划

### 决策（更新）
- **操作**: 验证现有实现
- **理由**: 实现已完成，验证功能和代码质量
- **工作量**: 已完成

### 实际实现状态

**已创建文件**：
- `src/nodes/case_deduplicator.py` - 完整实现 (97 行)
- `tests/nodes/test_deduplicator.py` - 完整测试 (20 个测试，100% 覆盖率)

**已验证功能**：
- ✅ 标题序号去除 (`_remove_title_prefix`)
- ✅ case_id 去重 (`_deduplicate_by_id`)
- ✅ case_id 重新生成 (`_regenerate_case_id`)
- ✅ combined.json 保存 (`_save_combined`)
- ✅ 去重报告生成 (`_generate_report`)
- ✅ 原始文件清理 (`cleanup_original_files`)
- ✅ 质量门禁检查 (`cleanup_if_quality_passed`)

### 代码质量

| 指标 | 值 |
|------|-----|
| pylint 评分 | 10.00/10 |
| 测试覆盖率 | 100% |
| 测试数量 | 20 个 |
| 全局测试通过 | 181/181 |

### 文件操作总结

无需修改：
- 实现已完整，无需添加代码

已优化：
- 修复 pylint 警告（重复键、异常类型、else-after-return）
- 添加异常处理测试

## 风险缓解

### 技术风险
| 风险 | 影响 | 缓解策略 |
|------|------|----------|
| 去重逻辑错误 | 高 | 编写完整单元测试覆盖所有场景 |
| case_id 重复 | 高 | 使用 Set 数据结构确保唯一性 |
| 文件清理误删 | 高 | 质量门禁检查 + dry-run 模式 |

### 业务风险
| 风险 | 影响 | 缓解策略 |
|------|------|----------|
| 质量门禁误判 | 中 | 配置文件化阈值，支持调整 |

### 回滚策略
- 回滚计划：删除 `case_deduplicator.py`，流水线回退到使用原始文件
- 数据库迁移：不适用
- 特性开关：不适用
- 监控告警：无

### 验证计划
- 预部署检查：单元测试覆盖率 ≥ 90%
- 后部署监控：合并后用例数量符合预期
- 冒烟测试：验证 combined.json 格式正确

### 监控指标
- 去重率 = (合并前数量 - 去重后数量) / 合并前数量
- 清理成功率 = 成功删除文件数 / 计划删除文件数
