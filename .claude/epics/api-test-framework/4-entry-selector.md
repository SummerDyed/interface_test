---
name: 入口选择器 CLI 实现
status: closed
created: 2025-12-25T17:55:38Z
updated: 2025-12-25T16:53:42Z
github: "https://github.com/qianmai-healthy/Interface-test-script/issues/4"
depends_on: ["002"]
parallel: false
deprecated: false
documentation:
  analysis: .claude/epics/api-test-framework/issues/4/analysis.md
  progress: .claude/epics/api-test-framework/issues/4/progress.md
  tests: tests/test_entry_validator.py
---

# 入口选择器 CLI 实现

## 功能特性

实现命令行入口选择器，支持从任意节点开始执行测试流程。

### 核心功能
- `--entry` 参数指定执行入口
- `--input` 参数指定输入文件
- 支持 4 种入口模式
- 参数校验和错误提示

### 用户价值
用户可以根据需要选择从任意节点开始执行，快速复用已有的清洗数据或测试用例，无需重复执行前置节点。

## 用户操作流程

1. 从接口文档开始（完整流程）
   ```bash
   python main.py --entry api_documents
   ```

2. 从清洗数据开始（跳过数据清洗）
   ```bash
   python main.py --entry cleaned_data --input cleaned_data_20251225.json
   ```

3. 从测试用例开始（跳过清洗和用例生成）
   ```bash
   python main.py --entry test_cases --input test_cases/combined.json
   ```

4. 从测试结果开始（仅生成报告）
   ```bash
   python main.py --entry test_results --input test_results/results.json
   ```

## 技术详情

### 实现计划

**Phase 1: CLI 参数解析**
1. 使用 argparse 解析命令行参数
2. 定义入口参数规则
3. 实现帮助信息

**Phase 2: 入口模式处理**
1. 实现入口校验逻辑
2. 实现入口执行逻辑
3. 实现跳过机制触发

**Phase 3: 错误处理**
1. 参数校验失败提示
2. 文件不存在提示
3. 入口不支持提示

### 后端实现

#### CLI 入口 (main.py)

```python
#!/usr/bin/env python3
"""
智能接口测试框架 CLI
"""
import argparse
import sys
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(
        description='智能接口测试框架',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
入口模式:
  api_documents   从接口文档开始完整流程
  cleaned_data    从清洗数据开始（需 --input）
  test_cases      从测试用例开始（需 --input）
  test_results    从测试结果开始（需 --input）

示例:
  python main.py --entry api_documents
  python main.py --entry cleaned_data --input cleaned_data.json
  python main.py --entry test_cases --input test_cases/combined.json
  python main.py --entry test_results --input results.json

定时任务:
  python main.py scheduler start --mode daily
  python main.py scheduler stop
  python main.py scheduler status
        """
    )

    parser.add_argument(
        '--entry',
        type=str,
        choices=['api_documents', 'cleaned_data', 'test_cases', 'test_results'],
        help='指定执行入口'
    )

    parser.add_argument(
        '--input',
        type=str,
        help='指定输入文件（cleaned_data/test_cases/test_results 入口需要）'
    )

    parser.add_argument(
        '--output',
        type=str,
        help='指定输出目录（可选）'
    )

    parser.add_argument(
        'command',
        nargs='?',
        choices=['scheduler'],
        help='子命令'
    )

    args = parser.parse_args()

    if args.command == 'scheduler':
        handle_scheduler(args)
    elif args.entry:
        handle_entry(args)
    else:
        parser.print_help()


def handle_entry(args):
    """处理执行入口"""
    from config_loader import ConfigLoader

    config = ConfigLoader()
    config.load()

    entry_point = args.entry
    input_file = args.input

    # 校验入口参数
    if entry_point in ['cleaned_data', 'test_cases', 'test_results']:
        if not input_file:
            print(f"错误: 入口 '{entry_point}' 需要 --input 参数")
            sys.exit(1)

        input_path = Path(input_file)
        if not input_path.exists():
            print(f"错误: 输入文件不存在: {input_path}")
            sys.exit(1)

    # 根据入口执行
    execute_from_entry(entry_point, input_file, config)


def execute_from_entry(entry_point, input_file, config):
    """从指定入口开始执行"""
    if entry_point == 'api_documents':
        # 完整流程
        from nodes.data_cleaner import DataCleaner
        from nodes.quality_gate import QualityGate
        from nodes.test_generator import TestGenerator
        from nodes.case_deduplicator import CaseDeduplicator
        from nodes.test_executor import TestExecutor
        from nodes.report_generator import ReportGenerator

        # 节点1-2: 数据清洗 + 质量门禁
        cleaned_data = DataCleaner(config).run()
        if not QualityGate(config).check(cleaned_data):
            print("数据清洗质量门禁未通过")
            sys.exit(1)

        # 节点3-4: 测试用例生成 + 去重
        test_cases = TestGenerator(config).run_parallel(cleaned_data)
        combined_cases = CaseDeduplicator(config).process(test_cases)

        # 节点5: 测试执行
        results = TestExecutor(config).run(combined_cases)

        # 节点6: 报告生成
        ReportGenerator(config).run(results)

    elif entry_point == 'cleaned_data':
        # 跳过节点1-2，从测试用例生成开始
        print(f"从清洗数据开始: {input_file}")
        # 加载清洗数据，继续后续流程...

    elif entry_point == 'test_cases':
        # 跳过节点1-4，从测试执行开始
        print(f"从测试用例开始: {input_file}")
        # 加载测试用例，继续后续流程...

    elif entry_point == 'test_results':
        # 跳过节点1-5，仅生成报告
        print(f"从测试结果开始: {input_file}")
        # 加载测试结果，仅生成报告...


def handle_scheduler(args):
    """处理调度器命令"""
    # 调度器命令由 scheduler 子模块处理
    from scheduler.cli import handle_scheduler_command
    handle_scheduler_command(args)


if __name__ == '__main__':
    main()
```

#### 入口验证器 (entry_validator.py)

```python
from pathlib import Path
from typing import Tuple[bool, str]


class EntryValidator:
    """入口参数验证器"""

    VALID_ENTRIES = ['api_documents', 'cleaned_data', 'test_cases', 'test_results']

    def validate(self, entry: str, input_file: str = None) -> Tuple[bool, str]:
        """验证入口参数"""
        # 检查入口是否有效
        if entry not in self.VALID_ENTRIES:
            return False, f"无效的入口模式: {entry}"

        # 检查必填参数
        if entry in ['cleaned_data', 'test_cases', 'test_results']:
            if not input_file:
                return False, f"入口 '{entry}' 需要 --input 参数"

            input_path = Path(input_file)
            if not input_path.exists():
                return False, f"输入文件不存在: {input_path}"

            if not input_path.is_file():
                return False, f"输入路径不是文件: {input_path}"

        return True, ""

    def get_skip_nodes(self, entry: str) -> list:
        """获取需要跳过的节点"""
        skip_map = {
            'api_documents': [],  # 无需跳过
            'cleaned_data': ['data_cleaner', 'quality_gate_1'],
            'test_cases': ['data_cleaner', 'quality_gate_1', 'test_generator', 'case_deduplicator'],
            'test_results': ['data_cleaner', 'quality_gate_1', 'test_generator', 'case_deduplicator', 'test_executor'],
        }
        return skip_map.get(entry, [])
```

### 测试策略

#### 单元测试
- 测试参数解析
- 测试入口验证
- 测试输入文件校验
- 测试跳过节点计算
- 测试错误提示

#### 集成测试
- 测试 CLI 完整调用
- 测试不同入口组合

## Task Metadata

- **File**: `main.py`
- **Purpose**: 实现 CLI 入口选择器，支持 --entry 和 --input 参数
- **Leverage**: config_loader.py 配置加载、argparse 标准库
- **Requirements**: PRD 3.2 执行入口选择器、验收标准 6.1

**Prompt**:
```
Role: Python 后端开发工程师
Task: 实现 main.py CLI 入口选择器，支持 --entry 参数指定执行入口 (api_documents/cleaned_data/test_cases/test_results)
Restrictions:
  - 使用 argparse 解析命令行参数
  - api_documents 为默认入口，无需 --input
  - cleaned_data/test_cases/test_results 入口需要 --input 指定文件
  - 支持 --output 可选参数指定输出目录
Success:
  - python main.py --entry api_documents 执行完整流程
  - python main.py --entry cleaned_data --input <file> 跳过数据清洗
  - python main.py --entry test_cases --input <file> 跳过清洗和用例生成
  - python main.py --entry test_results --input <file> 仅生成报告
  - 缺少必填参数时输出明确错误信息
```

## 依赖关系

### 外部依赖
- argparse: 标准库，命令行解析

### 任务依赖
- 依赖 #002 配置文件实现完成

## 工作量估算

- **Size**: M
- **Hours**: 4-6 小时
- **Risk**: Medium

## 验收标准

### 功能验收
- [ ] `--entry api_documents` 可正常执行完整流程
- [ ] `--entry cleaned_data --input <file>` 可跳过数据清洗
- [ ] `--entry test_cases --input <file>` 可跳过清洗和用例生成
- [ ] `--entry test_results --input <file>` 可仅生成报告
- [ ] 缺少必填参数时有明确错误提示
- [ ] 输入文件不存在时有明确错误提示

### 质量验收
- [ ] 帮助信息清晰完整
- [ ] 错误提示友好易懂

### 完成定义
- [ ] 代码已提交
- [ ] 单元测试通过
- [ ] CLI 帮助信息正确
