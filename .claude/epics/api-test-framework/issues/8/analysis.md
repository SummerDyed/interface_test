---
issue: 8
created: 2025-12-26T03:50:40Z
---

# Issue #8 分析

## 任务概述

实现四类测试用例并行生成器：等价类划分、边界值分析、正常流测试、异常流测试。

### 验收标准
- 等价类划分生成器生成 5-7 个用例
- 边界值分析生成器生成 5-8 个用例
- 正常流生成器生成 3-5 个用例
- 异常流生成器生成 7-10 个用例
- 四个生成器并行执行
- 用例输出到 test_cases 目录

## 业务上下文

### 业务价值
- 为 API 测试提供全面覆盖的测试用例
- 用户获得高质量、可执行的测试用例集
- 减少手动编写测试用例的工作量
- 确保测试覆盖各种边界情况和异常场景

### 目标用户
- API 测试工程师
- 开发人员自测
- 质量保证团队

### 受影响的工作流程
- 测试用例生成流程（数据清洗 → 用例生成 → 去重 → 执行）

### 成功指标
- 用例生成完整率 ≥ 95%
- 用例通过质量门禁率 ≥ 80%
- 每 API 平均用例数 20-30 个

### 关键业务规则
- 每个用例必须包含完整的 HTTP 请求信息
- 用例必须有明确的预期结果
- 用例必须标注测试类型和优先级

## 技术方案

### 相关文件分析

**现有实现可复用**:
- `src/llm_client.py`: 提供 `structured_output` 方法，支持 JSON 结构化输出
- `src/nodes/data_cleaner.py`: 数据清洗节点模式，可作为生成器基类参考
- `src/nodes/quality_gate.py`: 质量门禁模式，提供质量评分逻辑

**需要创建的新文件**:
- `src/nodes/generators/base_generator.py`: 生成器基类
- `src/nodes/generators/equivalence_generator.py`: 等价类划分生成器
- `src/nodes/generators/boundary_generator.py`: 边界值分析生成器
- `src/nodes/generators/normal_flow_generator.py`: 正常流生成器
- `src/nodes/generators/abnormal_flow_generator.py`: 异常流生成器
- `src/nodes/test_generator.py`: 并行执行控制器
- `tests/nodes/test_generators.py`: 单元测试

### 架构设计

**生成器基类模式**:
```python
class BaseTestGenerator(ABC):
    SYSTEM_PROMPT = ""

    def __init__(self, config, llm_client):
        self.config = config
        self.llm_client = llm_client

    @abstractmethod
    def generate(self, api_data) -> List[Dict]:
        pass
```

**并行执行模式**:
```python
class TestGenerator:
    def __init__(self, config):
        self.generators = {
            'equivalence': EquivalencePartitionGenerator(config, llm_client),
            'boundary': BoundaryValueGenerator(config, llm_client),
            'normal': NormalFlowGenerator(config, llm_client),
            'abnormal': AbnormalFlowGenerator(config, llm_client),
        }

    def run_parallel(self, cleaned_data):
        with ThreadPoolExecutor(max_workers=4) as executor:
            # 并行执行
```

### 扩展点
- 可通过配置调整各生成器的用例数量
- 可添加新的生成器类型（只需继承基类）

## 受影响文件

| 文件 | 操作 | 理由 |
|------|------|------|
| `src/nodes/generators/base_generator.py` | 创建 | 新业务实体，生成器基类 |
| `src/nodes/generators/equivalence_generator.py` | 创建 | 新业务实体，等价类生成器 |
| `src/nodes/generators/boundary_generator.py` | 创建 | 新业务实体，边界值生成器 |
| `src/nodes/generators/normal_flow_generator.py` | 创建 | 新业务实体，正常流生成器 |
| `src/nodes/generators/abnormal_flow_generator.py` | 创建 | 新业务实体，异常流生成器 |
| `src/nodes/test_generator.py` | 创建 | 新业务实体，并行控制器 |
| `tests/nodes/test_generators.py` | 创建 | 单元测试 |

## 依赖与集成

### 依赖模块
- `src/llm_client.py`: LLM 客户端（必选）
- `src/config_loader.py`: 配置加载（必选）

### 被依赖模块
- `src/nodes/test_generator.py`: 被用例去重器依赖
- 后续的测试执行节点依赖用例文件

### API 契约
- 输入: `List[Dict[str, Any]]` (CleanedAPIData 格式)
- 输出: `Dict[str, List[Dict[str, Any]]]` (四类用例)
- 输出文件: `test_cases/{type}_{timestamp}.json`

### 数据流向
```
cleaned_data/*.json → TestGenerator.run_parallel() → test_cases/{equivalence,boundary,normal,abnormal}_*.json
```

### 性能影响
- 并行执行 4 个生成器，减少总执行时间约 50-70%
- 每个 API 约生成 20-30 个用例

### 迁移策略
- 全新功能，无需迁移
- 后续如需修改生成器，只需修改对应文件

## 实现计划

### 决策
- **操作**: 创建新文件实现
- **理由**: 四类生成器是全新的业务实体，需要独立的模块和文件
- **工作量**: 大型 (12-16 小时)

### 详细步骤

**Phase 1: 创建目录结构和基类** (2-3 小时)
1. 创建 `src/nodes/generators/` 目录
2. 实现 `base_generator.py` 基类

**Phase 2: 实现四类生成器** (6-8 小时)
3. 实现 `equivalence_generator.py`
4. 实现 `boundary_generator.py`
5. 实现 `normal_flow_generator.py`
6. 实现 `abnormal_flow_generator.py`

**Phase 3: 实现并行执行控制器** (2-3 小时)
7. 实现 `test_generator.py` 并行执行逻辑

**Phase 4: 单元测试** (2-3 小时)
8. 编写各生成器的单元测试

### 文件操作摘要

扩展现有:
- 无需扩展现有文件

创建新文件:
- `src/nodes/generators/base_generator.py`: 生成器抽象基类
- `src/nodes/generators/equivalence_generator.py`: 等价类划分生成器
- `src/nodes/generators/boundary_generator.py`: 边界值分析生成器
- `src/nodes/generators/normal_flow_generator.py`: 正常流生成器
- `src/nodes/generators/abnormal_flow_generator.py`: 异常流生成器
- `src/nodes/test_generator.py`: 并行执行控制器
- `tests/nodes/test_generators.py`: 单元测试

**理由**: 四类生成器是独立的业务实体，需要独立的模块和文件来保持代码组织和可测试性。

## 风险缓解

### 技术风险
| 风险 | 影响 | 缓解策略 |
|------|------|----------|
| LLM 生成质量不稳定 | 中 | 质量门禁机制 (评分≥0.8) |
| 并行执行资源竞争 | 低 | ThreadPoolExecutor 限制 workers=4 |
| LLM API 调用超时 | 中 | 设置超时时间，错误捕获 |

### 业务风险
| 风险 | 影响 | 缓解策略 |
|------|------|----------|
| 用例覆盖不全 | 中 | 明确各生成器的用例数量要求 |
| 生成格式不一致 | 低 | 统一使用 TestCase 数据模型 |

### 回滚策略
- 回滚计划: 删除 `src/nodes/generators/` 目录和 `test_generator.py`
- 数据库迁移: 不适用（文件系统存储）
- 监控告警: 检查 logs/ 目录下的错误日志

### 验证计划
- 预部署检查: 运行单元测试，确保覆盖率 ≥ 90%
- 后部署监控: 检查用例文件生成情况
- 冒烟测试: 验证能为示例 API 生成正确用例
