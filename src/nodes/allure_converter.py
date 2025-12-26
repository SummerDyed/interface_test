"""
Allure XML 转换器模块

将测试结果转换为 Allure XML 格式，支持 Allure 报告生成器使用。
"""

import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List


class AllureConverter:
    """Allure XML 转换器

    负责将测试结果转换为 Allure XML 格式。

    Attributes:
        output_dir: Allure XML 输出目录
    """

    def __init__(self, output_dir: str = "test_results/allure-results") -> None:
        """初始化 Allure 转换器

        Args:
            output_dir: Allure XML 结果输出目录
        """
        self.output_dir = Path(output_dir)

    def convert(self, test_results: Dict[str, Any]) -> str:
        """将测试结果转换为 Allure XML 格式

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

    def _write_test_suite(self, suite_uuid: str, test_results: Dict[str, Any]) -> None:  # pylint: disable=unused-argument
        """写入测试套件 XML

        Args:
            suite_uuid: 测试套件 UUID (预留参数)
            test_results: 测试结果数据
        """
        summary = test_results.get('summary', {})
        timestamp = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")

        # 清理 XML 特殊字符
        total = self._escape_xml(str(summary.get('total', 0)))
        passed = self._escape_xml(str(summary.get('passed', 0)))
        failed = self._escape_xml(str(summary.get('failed', 0)))

        xml_content = f"""<?xml version="1.0" encoding="UTF-8"?>
<nsuite:test-suite xmlns:nsuite="urn:model.allure.qatools.yandex.ru" start="{timestamp}" stop="{timestamp}" version="">
    <name>API Test Framework</name>
    <title>API Test Framework</title>
    <test-cases count="{total}">
        <passed>{passed}</passed>
        <failed>{failed}</failed>
        <broken>0</broken>
        <skipped>0</skipped>
        <pending>0</pending>
    </test-cases>
</nsuite:test-suite>
"""

        with open(self.output_dir / "testsuite.xml", 'w', encoding='utf-8') as f:
            f.write(xml_content)

    def _write_test_case(self, result: Dict[str, Any], suite_uuid: str) -> None:  # pylint: disable=unused-argument
        """写入测试用例 XML

        Args:
            result: 单个测试用例结果
            suite_uuid: 测试套件 UUID (预留参数)
        """
        case_id = self._escape_xml(result.get('case_id', 'Unknown'))
        title = self._escape_xml(result.get('title', ''))
        passed = result.get('passed', False)
        timestamp = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")

        # 生成唯一 ID
        test_uuid = f"{case_id}-{int(time.time() * 1000)}"

        # 构建 steps XML
        steps_xml = self._build_steps_xml(result.get('step_results', []), timestamp)

        # 构建 failure XML（如果失败）
        failure_xml = ""
        if not passed:
            failure_reason = self._escape_xml(result.get('failure_reason', ''))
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
    <time>0</time>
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

    def _build_steps_xml(self, step_results: List[Dict[str, Any]], timestamp: str) -> str:
        """构建步骤 XML

        Args:
            step_results: 步骤结果列表
            timestamp: 时间戳

        Returns:
            步骤 XML 字符串
        """
        if not step_results:
            return ""

        steps_xml = ""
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

        return steps_xml

    def _escape_xml(self, text: str) -> str:
        """转义 XML 特殊字符

        Args:
            text: 原始文本

        Returns:
            转义后的文本
        """
        if not text:
            return ""
        return (text
            .replace('&', '&amp;')
            .replace('<', '&lt;')
            .replace('>', '&gt;')
            .replace('"', '&quot;')
            .replace("'", '&apos;'))
