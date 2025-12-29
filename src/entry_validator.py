"""
入口参数验证器模块

提供 CLI 入口参数的验证功能，支持从任意节点开始执行测试流程。
同时提供数据结构和输出目录的验证功能。
"""

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Tuple


class EntryValidator:
    """入口参数验证器

    用于验证 CLI 入口参数的正确性，确保输入文件存在且为有效文件。
    同时提供数据结构和输出目录的验证功能。

    Attributes:
        VALID_ENTRIES: 有效的入口模式列表
    """

    VALID_ENTRIES = ['api_documents', 'cleaned_data', 'test_cases', 'test_results']

    def validate(self, entry: str, input_file: str = None) -> Tuple[bool, str]:
        """验证入口参数

        Args:
            entry: 入口模式字符串
            input_file: 输入文件路径（cleaned_data/test_cases/test_results 入口需要）

        Returns:
            元组 (is_valid: bool, error_message: str)
            - is_valid: 验证是否通过
            - error_message: 错误信息（验证通过时为空字符串）
        """
        # 检查入口是否有效
        if entry not in self.VALID_ENTRIES:
            return False, f"无效的入口模式: {entry}，可选值: {', '.join(self.VALID_ENTRIES)}"

        # 检查必填参数
        if entry in ['cleaned_data', 'test_cases', 'test_results']:
            if not input_file:
                return False, f"入口 '{entry}' 需要 --input 参数指定输入文件"

            input_path = Path(input_file)
            if not input_path.exists():
                return False, f"输入文件不存在: {input_path}"

            if not input_path.is_file():
                return False, f"输入路径不是文件: {input_path}"

            # 验证 JSON 格式
            is_valid, error_msg = self._validate_json_format(input_file)
            if not is_valid:
                return False, error_msg

        return True, ""

    def _validate_json_format(self, file_path: str) -> Tuple[bool, str]:
        """验证 JSON 文件格式

        Args:
            file_path: 文件路径

        Returns:
            元组 (is_valid: bool, error_message: str)
        """
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                json.load(f)
            return True, ""
        except json.JSONDecodeError as e:
            return False, f"JSON 格式错误: {e}"
        except Exception as e:
            return False, f"读取文件失败: {e}"

    def get_skip_nodes(self, entry: str) -> List[str]:
        """获取需要跳过的节点列表

        根据入口模式返回需要跳过的处理节点。支持环境变量控制：
        - SKIP_QUALITY_GATE: 跳过质量门禁
        - SKIP_CASE_QUALITY: 跳过用例质量门禁

        Args:
            entry: 入口模式字符串

        Returns:
            需要跳过的节点名称列表
        """
        skip_map = {
            'api_documents': [],  # 无需跳过，执行完整流程
            'cleaned_data': ['data_cleaner', 'quality_gate'],
            # 跳过数据清洗和质量门禁，直接生成测试用例并执行
            'test_cases': [
                'data_cleaner',
                'quality_gate',
                'test_generator',
                'case_quality_gate'
            ],  # 跳过数据清洗到测试用例质量门禁
            'test_results': [
                'data_cleaner',
                'quality_gate',
                'test_generator',
                'case_quality_gate',
                'test_executor'
            ],  # 跳过所有处理节点，仅生成报告
        }

        result = skip_map.get(entry, []).copy()

        # 环境变量控制：跳过质量门禁
        if os.environ.get('SKIP_QUALITY_GATE'):
            if 'quality_gate' not in result:
                result.append('quality_gate')

        # 环境变量控制：跳过用例质量门禁
        if os.environ.get('SKIP_CASE_QUALITY'):
            if 'case_quality_gate' not in result:
                result.append('case_quality_gate')

        return result

    def get_valid_entries(self) -> List[str]:
        """获取有效入口列表

        Returns:
            有效入口模式列表
        """
        return self.VALID_ENTRIES.copy()

    def validate_cleaned_data(self, data: Any) -> Tuple[bool, str]:
        """验证清洗后的接口数据

        Args:
            data: 清洗后的数据

        Returns:
            元组 (is_valid: bool, error_message: str)
        """
        if data is None:
            return False, "数据为空"

        if not isinstance(data, list):
            return False, "清洗数据应该是列表格式"

        if len(data) == 0:
            return False, "清洗数据为空"

        # 检查必填字段
        required_fields = ['endpoint_path', 'http_method', 'endpoint_summary']
        for item in data:
            if not isinstance(item, dict):
                return False, "数据项应该是对象格式"

            for field in required_fields:
                if field not in item:
                    return False, f"缺少必填字段: {field}"

        return True, "数据有效"

    def validate_test_cases(self, data: Any) -> Tuple[bool, str]:
        """验证测试用例数据

        Args:
            data: 测试用例数据

        Returns:
            元组 (is_valid: bool, error_message: str)
        """
        if data is None:
            return False, "数据为空"

        # 支持两种格式：直接数组 或 {"test_cases": [...], "total_count": ...}
        if isinstance(data, list):
            cases = data
        elif isinstance(data, dict):
            if 'test_cases' in data:
                cases = data['test_cases']
            else:
                return False, "缺少 test_cases 字段"
        else:
            return False, "测试用例格式无效"

        if not isinstance(cases, list):
            return False, "test_cases 应该是列表格式"

        if len(cases) == 0:
            return False, "测试用例为空"

        # 检查必填字段（新格式：case_id, title, request, expected）
        required_fields = ['case_id', 'title', 'request', 'expected']
        for case in cases:
            if not isinstance(case, dict):
                return False, "用例应该是对象格式"

            for field in required_fields:
                if field not in case:
                    return False, f"用例缺少必填字段: {field}"

        return True, "数据有效"

    def validate_test_results(self, data: Any) -> Tuple[bool, str]:
        """验证测试结果数据

        Args:
            data: 测试结果数据

        Returns:
            元组 (is_valid: bool, error_message: str)
        """
        if data is None:
            return False, "数据为空"

        if not isinstance(data, dict):
            return False, "测试结果应该是对象格式"

        if 'results' not in data:
            return False, "缺少 results 字段"

        return True, "数据有效"

    def validate_output_dir(self, dir_path: str) -> Tuple[bool, str]:
        """验证输出目录

        Args:
            dir_path: 目录路径

        Returns:
            元组 (is_valid: bool, error_message: str)
        """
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
