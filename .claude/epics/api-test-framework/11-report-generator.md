---
name: Allure 报告生成
status: in-progress
created: 2025-12-25T17:55:38Z
updated: 2025-12-26T09:07:24Z
github: "https://github.com/qianmai-healthy/Interface-test-script/issues/11"
depends_on: ["010"]
parallel: false
deprecated: false
documentation:
  analysis: .claude/epics/api-test-framework/issues/11/analysis.md
  progress: .claude/epics/api-test-framework/issues/11/progress.md
  tests: .claude/epics/api-test-framework/issues/11/tests/
---

# Allure 报告生成

## 功能特性

实现 Allure 格式的测试报告生成器，将测试结果转换为 Allure XML 格式并生成 HTML 报告。

### 核心功能
- 将测试结果转换为 Allure XML 格式
- 调用 allure generate 生成 HTML 报告
- 输出到 test_reports 目录

### 用户价值
用户获得标准化的 Allure 测试报告，可视化查看测试覆盖率、通过率、失败原因等。

## 技术详情

### 实现计划

**Phase 1: Allure XML 转换器**
1. 理解 Allure XML 格式
2. 实现测试用例转换
3. 实现测试套件转换

**Phase 2: 报告生成器**
1. 调用 allure generate 命令
2. 生成 HTML 报告
3. 报告结构组织

**Phase 3: 报告展示**
1. 配置报告路径
2. 提供查看方式
3. 报告清理策略

### 后端实现

#### Allure XML 转换器 (allure_converter.py)

```python
import json
import os
from typing import Dict, Any, List
from datetime import datetime
from pathlib import Path
import time


class AllureConverter:
    """Allure XML 转换器"""

    def __init__(self, config):
        self.config = config
        self.output_dir = Path("test_results/allure-results")
        self.report_dir = Path("test_reports")

    def convert(self, test_results: Dict[str, Any]) -> str:
        """
        将测试结果转换为 Allure XML 格式

        Args:
            test_results: 测试结果数据

        Returns:
            Allure 结果目录路径
        """
        print("开始转换为 Allure XML 格式...")

        # 创建输出目录
        self.output_dir.mkdir(parents=True, exist_ok=True)

        # 转换测试套件
        suite_uuid = f"suite-{int(time.time() * 1000)}"
        self._write_test_suite(suite_uuid, test_results)

        # 转换每个测试用例
        results = test_results.get('results', [])
        for result in results:
            self._write_test_case(result, suite_uuid)

        print(f"Allure XML 已生成: {self.output_dir}")
        return str(self.output_dir)

    def _write_test_suite(self, suite_uuid: str, test_results: Dict[str, Any]):
        """写入测试套件 XML"""
        summary = test_results.get('summary', {})
        timestamp = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")

        xml_content = f"""<?xml version="1.0" encoding="UTF-8"?>
<nsuite:test-suite xmlns:nsuite="urn:model.allure.qatools.yandex.ru" start="{timestamp}" stop="{timestamp}" version="">
    <name>API Test Framework</name>
    <title>API Test Framework</title>
    <test-cases count="{summary.get('total', 0)}">
        <passed>{summary.get('passed', 0)}</passed>
        <failed>{summary.get('failed', 0)}</failed>
        <broken>0</broken>
        <skipped>0</skipped>
        <pending>0</pending>
    </test-cases>
</nsuite:test-suite>
"""

        with open(self.output_dir / "testsuite.xml", 'w', encoding='utf-8') as f:
            f.write(xml_content)

    def _write_test_case(self, result: Dict[str, Any], suite_uuid: str):
        """写入测试用例 XML"""
        case_id = result.get('case_id', 'Unknown')
        title = result.get('title', '')
        passed = result.get('passed', False)
        timestamp = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")

        # 生成唯一 ID
        test_uuid = f"{case_id}-{int(time.time() * 1000)}"

        # 构建 steps XML
        steps_xml = ""
        step_results = result.get('step_results', [])
        for step in step_results:
            step_num = step.get('step', 0)
            execution = step.get('execution', {})
            analysis = step.get('analysis', {})

            status = "passed" if analysis.get('passed', False) else "failed"
            duration = execution.get('duration_ms', 0)

            steps_xml += f"""
        <step start="{timestamp}" stop="{timestamp}" status="{status}" duration="{duration}">
            <name>Step {step_num}</name>
            <attachments>
            </attachments>
            <steps>
            </steps>
        </step>
"""

        # 构建 failure XML（如果失败）
        failure_xml = ""
        if not passed:
            failure_reason = result.get('failure_reason', '')
            failure_xml = f"""
        <failure>
            <message>Test failed</message>
            <stack-trace></stack-trace>
            <test-stage-status>
                <message>{failure_reason}</message>
            </test-stage-status>
        </failure>
"""

        status = "passed" if passed else "failed"

        xml_content = f"""<?xml version="1.0" encoding="UTF-8"?>
<nsuite:test-case xmlns:nsuite="urn:model.allure.qatools.yandex.ru" start="{timestamp}" stop="{timestamp}" status="{status}" id="{case_id}">
    <name>{title}</name>
    <title>{title}</title>
    <time>{0}</time>
    <description></description>
    <severity>normal</severity>
    <status-message></status-message>
    <attachments>
    </attachments>
    <steps>
{steps_xml}
    </steps>{failure_xml}
</nsuite:test-case>
"""

        with open(self.output_dir / f"{test_uuid}-result.xml", 'w', encoding='utf-8') as f:
            f.write(xml_content)
```

#### 报告生成器 (report_generator.py)

```python
import subprocess
import shutil
from typing import Dict, Any
from datetime import datetime
from pathlib import Path


class ReportGenerator:
    """Allure 报告生成器"""

    def __init__(self, config):
        self.config = config
        self.results_dir = Path("test_results")
        self.reports_dir = Path("test_reports")
        self.converter = AllureConverter(config)

    def run(self, test_results: Dict[str, Any]):
        """
        生成测试报告

        Args:
            test_results: 测试结果数据
        """
        print("开始生成测试报告...")

        # 生成 Allure XML
        allure_results_dir = self.converter.convert(test_results)

        # 生成时间戳目录
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        report_output_dir = self.reports_dir / f"report_{timestamp}"

        # 调用 allure generate
        self._generate_report(allure_results_dir, report_output_dir)

        # 复制 latest 链接
        latest_link = self.reports_dir / "latest"
        if latest_link.exists() or latest_link.is_symlink():
            latest_link.unlink()
        try:
            latest_link.symlink_to(report_output_dir)
        except OSError:
            # Windows 不支持 symlink，复制一份
            shutil.copytree(report_output_dir, self.reports_dir / "latest", dirs_exist_ok=True)

        print(f"测试报告已生成: {report_output_dir}")
        print(f"查看报告: 打开 {report_output_dir}/index.html")

    def _generate_report(self, results_dir: str, output_dir: Path):
        """
        调用 allure generate 生成报告

        Args:
            results_dir: Allure 结果目录
            output_dir: 报告输出目录
        """
        output_dir.mkdir(parents=True, exist_ok=True)

        try:
            # 调用 allure 命令
            result = subprocess.run(
                ['allure', 'generate', results_dir, '-o', str(output_dir)],
                capture_output=True,
                text=True
            )

            if result.returncode == 0:
                print("Allure 报告生成成功")
            else:
                print(f"Allure 命令执行失败: {result.stderr}")
                # 生成简单的 HTML 报告作为后备
                self._generate_simple_report(results_dir, output_dir)

        except FileNotFoundError:
            print("Allure 命令未找到，使用简单报告格式")
            self._generate_simple_report(results_dir, output_dir)

    def _generate_simple_report(self, results_dir: str, output_dir: Path):
        """
        生成简单的 HTML 报告（Allure 不可用时）

        Args:
            results_dir: 测试结果目录
            output_dir: 报告输出目录
        """
        # 读取测试结果
        results_file = Path(results_dir).parent / "results.json"
        if results_file.exists():
            with open(results_file, 'r', encoding='utf-8') as f:
                test_results = json.load(f)
        else:
            test_results = {'results': [], 'summary': {}}

        summary = test_results.get('summary', {})
        results = test_results.get('results', [])

        # 生成 HTML
        html_content = f"""<!DOCTYPE html>
<html>
<head>
    <title>测试报告</title>
    <style>
        body {{ font-family: Arial, sans-serif; margin: 20px; }}
        .summary {{ background: #f5f5f5; padding: 20px; border-radius: 5px; }}
        .passed {{ color: green; }}
        .failed {{ color: red; }}
        table {{ border-collapse: collapse; width: 100%; }}
        th, td {{ border: 1px solid #ddd; padding: 8px; text-align: left; }}
        th {{ background-color: #4CAF50; color: white; }}
        .case {{ margin-bottom: 20px; border: 1px solid #ddd; padding: 10px; }}
    </style>
</head>
<body>
    <h1>API 测试报告</h1>
    <div class="summary">
        <h2>汇总</h2>
        <p>总数: {summary.get('total', 0)}</p>
        <p>通过: <span class="passed">{summary.get('passed', 0)}</span></p>
        <p>失败: <span class="failed">{summary.get('failed', 0)}</span></p>
        <p>通过率: {summary.get('pass_rate', 0)}%</p>
    </div>

    <h2>测试详情</h2>
"""

        for result in results:
            status_class = "passed" if result.get('passed') else "failed"
            html_content += f"""
    <div class="case">
        <h3 class="{status_class}">[{result.get('case_id', 'N/A')}] {result.get('title', 'N/A')}</h3>
        <p>状态: <span class="{status_class}">{'通过' if result.get('passed') else '失败'}</span></p>
        <p>失败原因: {result.get('failure_reason', 'N/A')}</p>
    </div>
"""

        html_content += """
</body>
</html>
"""

        with open(output_dir / "index.html", 'w', encoding='utf-8') as f:
            f.write(html_content)

        print(f"简单报告已生成: {output_dir / 'index.html'}")
```

### 测试策略

#### 单元测试
- 测试 XML 格式生成
- 测试数据转换
- 测试报告结构

#### 集成测试
- 测试完整报告生成流程
- 测试 allure 命令调用
- 测试报告可读性

## Task Metadata

- **File**: `nodes/allure_converter.py`, `nodes/report_generator.py`
- **Purpose**: 实现 Allure 格式的测试报告生成器，支持 Allure XML 和简单 HTML 两种格式
- **Leverage**: test_executor.py 测试结果
- **Requirements**: PRD 4.9 报告生成节点、验收标准 6.1

**Prompt**:
```
Role: Python 后端开发工程师
Task: 实现 Allure 报告生成器，将测试结果转换为 Allure XML 格式并生成 HTML 报告
Restrictions:
  - AllureConverter 将测试结果转换为 Allure XML 格式
  - 生成的 XML 文件保存在 test_results/allure-results/ 目录
  - ReportGenerator 调用 allure generate 命令生成 HTML 报告
  - 报告输出到 test_reports/report_{timestamp}/ 目录
  - Allure 命令不可用时生成简单的 HTML 报告作为后备
Success:
  - Allure XML 格式符合规范
  - allure generate 成功生成 HTML 报告
  - 报告包含测试汇总（总数/通过/失败/通过率）
  - 报告包含测试详情和失败原因
  - Allure 不可用时简单报告正常显示
```

## 依赖关系

### 外部依赖
- subprocess: 调用外部命令
- allure-commandline: 报告生成（可选）

### 任务依赖
- 依赖 #010 测试执行引擎完成

## 工作量估算

- **Size**: M
- **Hours**: 6-8 小时
- **Risk**: Medium

## 验收标准

### 功能验收
- [ ] 能将测试结果转换为 Allure XML 格式
- [ ] 能调用 allure generate 生成 HTML 报告
- [ ] 报告输出到 test_reports 目录
- [ ] 报告包含测试汇总（总数/通过/失败）
- [ ] 报告包含测试详情
- [ ] Allure 不可用时生成简单 HTML 报告

### 质量验收
- [ ] XML 格式符合 Allure 规范
- [ ] 报告结构清晰
- [ ] 失败用例有详细原因

### 完成定义
- [ ] 代码已提交
- [ ] 单元测试通过
- [ ] 集成测试通过
- [ ] 能正确生成示例测试报告
