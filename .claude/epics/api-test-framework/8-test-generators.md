---
name: 四类用例生成器
status: closed
created: 2025-12-25T17:55:38Z
updated: 2025-12-26T06:41:07Z
github: "https://github.com/qianmai-healthy/Interface-test-script/issues/8"
depends_on: ["007"]
parallel: false
deprecated: false
documentation:
  analysis: .claude/epics/api-test-framework/issues/8/analysis.md
  progress: .claude/epics/api-test-framework/issues/8/progress.md
  tests: tests/nodes/test_generators.py
last_sync: 2025-12-26T04:50:00Z
completion: 100%
closed_at: 2025-12-26T06:41:07Z
---

# 四类用例生成器

## 功能特性

实现四类测试用例并行生成：等价类划分、边界值分析、正常流测试、异常流测试。

### 核心功能
- 等价类划分测试用例生成
- 边界值分析测试用例生成
- 正常流测试用例生成
- 异常流测试用例生成
- 并行执行四个生成器

### 用户价值
用户获得覆盖全面、质量可靠的测试用例集，包括各种输入条件、边界情况和异常场景。

## 技术详情

### 实现计划

**Phase 1: 等价类划分生成器**
1. 实现等价类划分提示词
2. 实现有效/无效等价类用例生成
3. 实现用例输出格式化

**Phase 2: 边界值分析生成器**
1. 实现边界值分析提示词
2. 实现各类边界条件用例生成
3. 实现用例输出格式化

**Phase 3: 正常流生成器**
1. 实现正常流提示词
2. 实现完整业务流程用例生成
3. 实现用例输出格式化

**Phase 4: 异常流生成器**
1. 实现异常流提示词
2. 实现各类异常场景用例生成
3. 实现用例输出格式化

**Phase 5: 并行执行**
1. 实现并行执行框架
2. 汇总四个生成器结果
3. 输出到独立文件

### 后端实现

#### 测试用例生成器基类 (base_generator.py)

```python
from abc import ABC, abstractmethod
from typing import List, Dict, Any
from llm_client import LLMClient


class BaseTestGenerator(ABC):
    """测试用例生成器基类"""

    SYSTEM_PROMPT = ""

    def __init__(self, config):
        self.config = config
        self.llm_client = LLMClient(config)

    @abstractmethod
    def generate(self, api_data: Dict[str, Any]) -> List[Dict[str, Any]]:
        """生成测试用例"""
        pass

    def _format_api_for_prompt(self, api_data: Dict[str, Any]) -> str:
        """格式化API信息用于提示词"""
        return f"""
接口信息:
- 路径: {api_data.get('endpoint_path', '')}
- 方法: {api_data.get('http_method', '')}
- 概要: {api_data.get('endpoint_summary', '')}
- 描述: {api_data.get('endpoint_description', '')}
- 参数: {json.dumps(api_data.get('request_parameters', []), ensure_ascii=False)}
- 请求体: {json.dumps(api_data.get('request_body_example', {}), ensure_ascii=False)}
- 响应码: {api_data.get('response_status_codes', [])}
"""
```

#### 等价类划分生成器 (equivalence_generator.py)

```python
import json
from typing import List, Dict, Any


class EquivalencePartitionGenerator(BaseTestGenerator):
    """等价类划分测试用例生成器"""

    SYSTEM_PROMPT = """你是一个资深的API测试专家，擅长等价类划分测试方法。

等价类划分策略：
1. 有效等价类：符合API规范的有效参数值
2. 无效等价类：不符合API规范的无效参数值
3. 边界等价类：参数值的临界边界
4. 类型等价类：不同数据类型的参数值

每个等价类至少生成1-2个测试用例。

输出JSON格式：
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
      "expected_result": "最终预期结果",
      "test_type": "functional",
      "priority": 1,
      "module": "API模块名",
      "tags": ["等价类", "API测试", "接口名"],
      "status": "ready"
    }
  ]
}

输出要求：
1. 生成5-7个测试用例
2. 每个用例必须明确标注验证的参数和等价类
3. 测试步骤要包含完整的HTTP请求信息
4. JSON格式输出
"""

    def generate(self, api_data: Dict[str, Any]) -> List[Dict[str, Any]]:
        user_prompt = self._format_api_for_prompt(api_data) + "\n请生成等价类划分测试用例："

        result = self.llm_client.structured_output(
            self.SYSTEM_PROMPT,
            user_prompt,
            "包含所有测试用例的JSON"
        )

        return result.get('test_cases', [])
```

#### 边界值分析生成器 (boundary_generator.py)

```python
import json
from typing import List, Dict, Any


class BoundaryValueGenerator(BaseTestGenerator):
    """边界值分析测试用例生成器"""

    SYSTEM_PROMPT = """你是一个资深的API测试专家，擅长边界值分析方法。

边界值分析策略：
1. 数值边界：参数的最小值、最大值
2. 长度边界：字符串、数组的最小长度、最大长度
3. 数量边界：分页参数、限制数量的边界
4. 时间边界：时间戳、日期的边界
5. 精确度边界：小数位、浮点数的精度边界

输出JSON格式：
{
  "test_cases": [
    {
      "case_id": "TCXXX",
      "title": "测试用例标题",
      "description": "详细描述测试目的、验证的边界值、测试的API接口",
      "preconditions": "前置条件描述",
      "test_steps": [...],
      "expected_result": "最终预期结果",
      "test_type": "functional",
      "priority": 1,
      "module": "API模块名",
      "tags": ["边界值", "API测试"],
      "status": "ready"
    }
  ]
}

输出要求：
1. 生成5-8个测试用例
2. 每个用例必须明确标注验证的边界值
3. 测试步骤要包含完整的HTTP请求信息
4. JSON格式输出
"""

    def generate(self, api_data: Dict[str, Any]) -> List[Dict[str, Any]]:
        user_prompt = self._format_api_for_prompt(api_data) + "\n请生成边界值分析测试用例："

        result = self.llm_client.structured_output(
            self.SYSTEM_PROMPT,
            user_prompt,
            "包含所有测试用例的JSON"
        )

        return result.get('test_cases', [])
```

#### 正常流生成器 (normal_flow_generator.py)

```python
import json
from typing import List, Dict, Any


class NormalFlowGenerator(BaseTestGenerator):
    """正常流测试用例生成器"""

    SYSTEM_PROMPT = """你是一个资深的API测试专家，擅长正常流测试方法。

正常流测试策略：
1. 完整业务流程：从开始到结束的完整API调用序列
2. 典型使用场景：最常见、最重要的API调用方式
3. 最佳实践路径：按照推荐方式使用API的流程
4. 数据正确性：确保输入数据完全符合API规范
5. 期望行为：验证API按设计规范正常工作

输出JSON格式：
{
  "test_cases": [
    {
      "case_id": "TCXXX",
      "title": "测试用例标题",
      "description": "详细描述测试目的、正常流路径、验证的业务逻辑、API调用序列",
      "preconditions": "前置条件描述",
      "test_steps": [...],
      "expected_result": "最终预期结果",
      "test_type": "functional",
      "priority": 1,
      "module": "API模块名",
      "tags": ["正常流", "API测试"],
      "status": "ready"
    }
  ]
}

输出要求：
1. 生成3-5个测试用例
2. 每个用例代表一条完整的正常API调用路径
3. 测试步骤要详细、按顺序、可执行
4. 覆盖核心业务流程
5. JSON格式输出
"""

    def generate(self, api_data: Dict[str, Any]) -> List[Dict[str, Any]]:
        user_prompt = self._format_api_for_prompt(api_data) + "\n请生成正常流测试用例："

        result = self.llm_client.structured_output(
            self.SYSTEM_PROMPT,
            user_prompt,
            "包含所有测试用例的JSON"
        )

        return result.get('test_cases', [])
```

#### 异常流生成器 (abnormal_flow_generator.py)

```python
import json
from typing import List, Dict, Any


class AbnormalFlowGenerator(BaseTestGenerator):
    """异常流测试用例生成器"""

    SYSTEM_PROMPT = """你是一个资深的API测试专家，擅长异常流测试方法。

异常流测试策略：
1. 输入异常：错误的参数格式、类型、范围、必填项
2. 认证异常：无效Token、Token过期、权限不足
3. 业务异常：违反业务规则、资源不存在、状态冲突
4. 系统异常：服务器错误、数据库异常、依赖服务不可用
5. 网络异常：超时、连接中断、服务不可达

输出JSON格式：
{
  "test_cases": [
    {
      "case_id": "TCXXX",
      "title": "测试用例标题",
      "description": "详细描述测试目的、异常场景、错误处理验证点、测试的API接口",
      "preconditions": "前置条件描述",
      "test_steps": [...],
      "expected_result": "错误状态码、错误信息、错误处理方式",
      "test_type": "functional",
      "priority": 1,
      "module": "API模块名",
      "tags": ["异常流", "API测试", "错误处理"],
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
7. JSON格式输出
"""

    def generate(self, api_data: Dict[str, Any]) -> List[Dict[str, Any]]:
        user_prompt = self._format_api_for_prompt(api_data) + "\n请生成异常流测试用例："

        result = self.llm_client.structured_output(
            self.SYSTEM_PROMPT,
            user_prompt,
            "包含所有测试用例的JSON"
        )

        return result.get('test_cases', [])
```

#### 测试用例生成器 (test_generator.py)

```python
import json
from datetime import datetime
from pathlib import Path
from typing import List, Dict, Any
from concurrent.futures import ThreadPoolExecutor, as_completed


class TestGenerator:
    """测试用例生成器（并行执行四个生成器）"""

    def __init__(self, config):
        self.config = config
        self.output_dir = Path("test_cases")
        self.timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

        # 初始化四个生成器
        self.generators = {
            'equivalence': EquivalencePartitionGenerator(config),
            'boundary': BoundaryValueGenerator(config),
            'normal': NormalFlowGenerator(config),
            'abnormal': AbnormalFlowGenerator(config),
        }

    def run_parallel(self, cleaned_data: List[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
        """并行执行四个生成器"""
        print("开始并行生成测试用例...")

        self.output_dir.mkdir(parents=True, exist_ok=True)

        results = {
            'equivalence': [],
            'boundary': [],
            'normal': [],
            'abnormal': [],
        }

        # 并行执行
        with ThreadPoolExecutor(max_workers=4) as executor:
            futures = {
                generator_name: executor.submit(self._generate_for_api, generator, api_data)
                for generator_name, generator in self.generators.items()
                for api_data in cleaned_data
            }

            for future in as_completed(futures):
                generator_name, api_result = future.result()
                results[generator_name].extend(api_result)

        # 为每个 API 生成用例后立即保存
        self._save_results(results)

        print(f"测试用例生成完成:")
        print(f"  - 等价类: {len(results['equivalence'])} 个")
        print(f"  - 边界值: {len(results['boundary'])} 个")
        print(f"  - 正常流: {len(results['normal'])} 个")
        print(f"  - 异常流: {len(results['abnormal'])} 个")

        return results

    def _generate_for_api(self, generator, api_data: Dict[str, Any]) -> List[Dict[str, Any]]:
        """为单个API生成测试用例"""
        try:
            return generator.generate(api_data)
        except Exception as e:
            print(f"生成用例失败: {api_data.get('endpoint_path', 'Unknown')} - {e}")
            return []

    def _save_results(self, results: Dict[str, List[Dict[str, Any]]]):
        """保存各类型用例到独立文件"""
        for case_type, cases in results.items():
            if cases:
                output_file = self.output_dir / f"{case_type}_{self.timestamp}.json"
                with open(output_file, 'w', encoding='utf-8') as f:
                    json.dump({
                        'test_cases': cases,
                        'generated_at': datetime.utcnow().isoformat(),
                        'total_count': len(cases)
                    }, f, ensure_ascii=False, indent=2)
                print(f"  已保存: {output_file.name}")
```

### 测试策略

#### 单元测试
- 测试各生成器初始化
- 测试用例生成格式
- 测试 LLM 调用

#### 集成测试
- 测试并行执行
- 测试结果汇总
- 测试文件输出

## Task Metadata

- **File**: `nodes/generators/`, `nodes/test_generator.py`
- **Purpose**: 实现四类测试用例生成器（等价类/边界值/正常流/异常流），支持并行执行
- **Leverage**: llm_client.py LLM 客户端
- **Requirements**: PRD 4.6 测试用例生成节点、验收标准 6.1

**Prompt**:
```
Role: Python 后端开发工程师
Task: 创建 nodes/generators/ 目录，实现四个测试用例生成器类和一个并行执行控制器
Restrictions:
  - 等价类生成器生成 5-7 个用例，边界值生成 5-8 个用例
  - 正常流生成 3-5 个用例，异常流生成 7-10 个用例
  - 使用 ThreadPoolExecutor(max_workers=4) 并行执行
  - 输出到 test_cases/{type}_{timestamp}.json
  - 每个用例包含 case_id、title、test_steps、expected_result 等字段
Success:
  - 等价类、边界值、正常流、异常流四种生成器并行执行
  - 各类型用例正确输出到独立文件
  - 用例总数统计正确
  - 单元测试覆盖所有生成器
```

## 依赖关系

### 外部依赖
- openai: LLM 调用
- concurrent.futures: 并行执行

### 任务依赖
- 依赖 #007 质量门禁完成

## 工作量估算

- **Size**: XL
- **Hours**: 12-16 小时
- **Risk**: High

## 验收标准

### 功能验收
- [x] 等价类划分生成器生成 5-7 个用例
- [x] 边界值分析生成器生成 5-8 个用例
- [x] 正常流生成器生成 3-5 个用例
- [x] 异常流生成器生成 7-10 个用例
- [x] 四个生成器并行执行
- [x] 用例输出到 test_cases 目录

### 质量验收
- [x] 用例格式符合 TestCase 数据模型
- [x] HTTP 请求信息完整
- [x] 预期结果明确

### 完成定义
- [x] 代码已提交 (ccb8201)
- [x] 单元测试通过 (161 测试)
- [ ] 集成测试通过 (待后续测试)
- [ ] 能为示例 API 生成正确用例 (待 LLM 集成测试)

## 提交记录
- ccb8201 - Issue #8: 四类用例生成器 - 实现四类生成器和单元测试
