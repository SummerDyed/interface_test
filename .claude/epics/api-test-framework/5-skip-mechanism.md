---
name: 跳过机制与参数校验
status: closed
created: 2025-12-25T17:55:38Z
updated: 2025-12-25T17:32:33Z
github: "https://github.com/qianmai-healthy/Interface-test-script/issues/5"
depends_on: ["004"]
parallel: false
deprecated: false
documentation:
  analysis: .claude/epics/api-test-framework/issues/5/analysis.md
  progress: .claude/epics/api-test-framework/issues/5/progress.md
  tests: tests/test_entry_validator.py
---

# 跳过机制与参数校验

## 功能特性

实现节点跳过机制和入口参数校验，确保从任意入口开始执行时正确跳过前置节点。

### 核心功能
- 根据入口自动跳过前置节点
- 验证输入文件存在性和有效性
- 验证输出目录可写性
- 跳过机制与质量门禁联动

### 用户价值
用户可以灵活选择执行起点，框架自动处理节点跳过逻辑，确保流程正确执行。

## 技术详情

### 实现计划

**Phase 1: 节点跳过机制**
1. 定义节点编号和依赖关系
2. 实现跳过节点列表计算
3. 实现节点执行控制器

**Phase 2: 参数校验**
1. 验证输入文件格式
2. 验证 JSON 数据结构
3. 验证数据完整性

**Phase 3: 跳过与质量门禁联动**
1. 跳过节点时正确传递数据
2. 质量门禁正确处理已跳过的情况

### 后端实现

#### 节点定义 (nodes/__init__.py)

```python
from enum import Enum


class Node(Enum):
    """执行节点枚举"""
    DATA_CLEANER = 1          # 数据清洗节点
    QUALITY_GATE_1 = 2        # 质量门禁（清洗结果）
    TEST_GENERATOR = 3        # 测试用例生成节点
    CASE_DEDUPLICATOR = 4     # 用例去重节点
    QUALITY_GATE_2 = 5        # 质量门禁（测试用例）
    TEST_EXECUTOR = 6         # 测试执行节点
    REPORT_GENERATOR = 7      # 报告生成节点


# 节点依赖关系
NODE_DEPENDENCIES = {
    Node.DATA_CLEANER: [],
    Node.QUALITY_GATE_1: [Node.DATA_CLEANER],
    Node.TEST_GENERATOR: [Node.QUALITY_GATE_1],
    Node.CASE_DEDUPLICATOR: [Node.TEST_GENERATOR],
    Node.QUALITY_GATE_2: [Node.CASE_DEDUPLICATOR],
    Node.TEST_EXECUTOR: [Node.QUALITY_GATE_2],
    Node.REPORT_GENERATOR: [Node.TEST_EXECUTOR],
}

# 入口对应的跳过节点
ENTRY_SKIP_MAP = {
    'api_documents': [],
    'cleaned_data': [Node.DATA_CLEANER, Node.QUALITY_GATE_1],
    'test_cases': [Node.DATA_CLEANER, Node.QUALITY_GATE_1, Node.TEST_GENERATOR, Node.CASE_DEDUPLICATOR],
    'test_results': [Node.DATA_CLEANER, Node.QUALITY_GATE_1, Node.TEST_GENERATOR, Node.CASE_DEDUPLICATOR, Node.TEST_EXECUTOR],
}
```

#### 节点执行控制器 (node_controller.py)

```python
from typing import Dict, Any, List, Optional
from pathlib import Path
from nodes import Node, NODE_DEPENDENCIES, ENTRY_SKIP_MAP


class NodeController:
    """节点执行控制器"""

    def __init__(self, config):
        self.config = config
        self.skip_nodes: List[Node] = []
        self.node_results: Dict[Node, Any] = {}

    def set_entry_point(self, entry: str, input_data: Any = None):
        """设置入口点"""
        self.skip_nodes = ENTRY_SKIP_MAP.get(entry, [])

        # 如果有输入数据，直接设置
        if input_data is not None:
            if entry == 'cleaned_data':
                self.node_results[Node.DATA_CLEANER] = input_data
            elif entry == 'test_cases':
                # 从测试用例开始，需要设置到 CASE_DEDUPLICATOR 之后
                self._simulate_deduplicator_output(input_data)

    def _simulate_deduplicator_output(self, cases: List[Dict]) -> None:
        """模拟去重节点输出"""
        # 设置所有前置节点的结果
        self.node_results[Node.DATA_CLEANER] = None
        self.node_results[Node.QUALITY_GATE_1] = None
        self.node_results[Node.TEST_GENERATOR] = None
        self.node_results[Node.CASE_DEDUPLICATOR] = {
            'cases': cases,
            'quality_score': 0.85,  # 假设已通过
        }

    def should_skip(self, node: Node) -> bool:
        """检查是否应该跳过该节点"""
        return node in self.skip_nodes

    def run_node(self, node: Node, node_executor) -> Any:
        """执行节点（考虑跳过机制）"""
        if self.should_skip(node):
            print(f"跳过节点: {node.name}")
            return self._get_cached_result(node)

        # 执行节点
        result = node_executor.execute(self.node_results.get(self._get_predecessor(node)))

        # 缓存结果
        self.node_results[node] = result

        return result

    def _get_predecessor(self, node: Node) -> Optional[Node]:
        """获取前置节点"""
        deps = NODE_DEPENDENCIES.get(node, [])
        if deps:
            return deps[-1]
        return None

    def _get_cached_result(self, node: Node) -> Any:
        """获取缓存的节点结果"""
        return self.node_results.get(node)
```

#### 参数校验器 (validator.py)

```python
import json
from pathlib import Path
from typing import Tuple[bool, str, Any]


class Validator:
    """参数校验器"""

    def validate_input_file(self, file_path: str) -> Tuple[bool, str, Any]:
        """验证输入文件"""
        path = Path(file_path)

        # 检查文件存在
        if not path.exists():
            return False, f"文件不存在: {file_path}", None

        if not path.is_file():
            return False, f"不是文件: {file_path}", None

        # 检查文件扩展名
        if path.suffix not in ['.json']:
            return False, f"不支持的文件格式: {path.suffix}", None

        # 尝试解析 JSON
        try:
            with open(path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            return True, "文件有效", data
        except json.JSONDecodeError as e:
            return False, f"JSON 解析失败: {e}", None

    def validate_cleaned_data(self, data: Any) -> Tuple[bool, str]:
        """验证清洗后的接口数据"""
        if not isinstance(data, list):
            return False, "清洗数据应该是列表格式"

        if len(data) == 0:
            return False, "清洗数据为空"

        # 检查必填字段
        required_fields = ['endpoint_path', 'http_method', 'endpoint_summary']
        for item in data:
            for field in required_fields:
                if field not in item:
                    return False, f"缺少必填字段: {field}"

        return True, "数据有效"

    def validate_test_cases(self, data: Any) -> Tuple[bool, str]:
        """验证测试用例数据"""
        if not isinstance(data, dict):
            return False, "测试用例应该是对象格式"

        if 'test_cases' not in data:
            return False, "缺少 test_cases 字段"

        cases = data['test_cases']
        if not isinstance(cases, list):
            return False, "test_cases 应该是列表格式"

        if len(cases) == 0:
            return False, "测试用例为空"

        # 检查必填字段
        required_fields = ['case_id', 'title', 'test_steps']
        for case in cases:
            for field in required_fields:
                if field not in case:
                    return False, f"用例缺少必填字段: {field}"

        return True, "数据有效"

    def validate_test_results(self, data: Any) -> Tuple[bool, str]:
        """验证测试结果数据"""
        if not isinstance(data, dict):
            return False, "测试结果应该是对象格式"

        if 'results' not in data:
            return False, "缺少 results 字段"

        return True, "数据有效"

    def validate_output_dir(self, dir_path: str) -> Tuple[bool, str]:
        """验证输出目录"""
        path = Path(dir_path)

        if path.exists() and not path.is_dir():
            return False, f"路径不是目录: {dir_path}"

        if not path.exists():
            try:
                path.mkdir(parents=True, exist_ok=True)
                return True, "目录已创建"
            except Exception as e:
                return False, f"无法创建目录: {e}"

        return True, "目录有效"
```

### 测试策略

#### 单元测试
- 测试节点跳过判断
- 测试跳过节点列表计算
- 测试输入文件验证
- 测试数据格式验证
- 测试输出目录验证

#### 集成测试
- 测试完整跳过流程
- 测试入口与跳过联动

## Task Metadata

- **File**: `nodes/__init__.py`, `node_controller.py`, `validator.py`
- **Purpose**: 实现节点跳过机制和参数校验
- **Leverage**: 无（新建模块）
- **Requirements**: PRD 4.1 执行入口选择器配置、验收标准 6.1

**Prompt**:
```
Role: Python 后端开发工程师
Task: 实现节点跳过机制，包括 Node 枚举定义、ENTRY_SKIP_MAP 映射表、NodeController 控制器和 Validator 校验器
Restrictions:
  - Node 枚举包含 7 个节点：DATA_CLEANER, QUALITY_GATE_1, TEST_GENERATOR, CASE_DEDUPLICATOR, QUALITY_GATE_2, TEST_EXECUTOR, REPORT_GENERATOR
  - ENTRY_SKIP_MAP 定义四种入口对应的跳过节点列表
  - Validator.validate_input_file() 验证 JSON 文件存在性和格式
  - Validator.validate_cleaned_data() 验证清洗数据包含必填字段
Success:
  - NodeController.should_skip() 正确判断节点是否应跳过
  - Validator 验证输入文件不存在/格式错误/数据不完整时返回明确错误
  - 跳过机制不影响后续节点正确获取前置数据
```

## 依赖关系

### 外部依赖
- json: 标准库

### 任务依赖
- 依赖 #004 入口选择器 CLI 实现完成

## 工作量估算

- **Size**: S
- **Hours**: 4-6 小时
- **Risk**: Medium

## 验收标准

### 功能验收
- [ ] 从 cleaned_data 入口正确跳过数据清洗和质量门禁
- [ ] 从 test_cases 入口正确跳过清洗、门禁、用例生成、去重
- [ ] 从 test_results 入口正确跳过清洗到测试执行
- [ ] 输入文件不存在时返回明确错误
- [ ] 输入文件格式错误时返回明确错误
- [ ] 数据格式不正确时返回明确错误

### 质量验收
- [ ] 跳过机制不影响后续节点的数据获取
- [ ] 错误信息清晰易懂

### 完成定义
- [ ] 代码已提交
- [ ] 单元测试通过
- [ ] 集成测试通过
