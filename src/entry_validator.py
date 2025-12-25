"""
入口参数验证器模块

提供 CLI 入口参数的验证功能，支持从任意节点开始执行测试流程。
"""

from pathlib import Path
from typing import List, Tuple


class EntryValidator:
    """入口参数验证器

    用于验证 CLI 入口参数的正确性，确保输入文件存在且为有效文件。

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

        return True, ""

    def get_skip_nodes(self, entry: str) -> List[str]:
        """获取需要跳过的节点列表

        根据入口模式返回需要跳过的处理节点。

        Args:
            entry: 入口模式字符串

        Returns:
            需要跳过的节点名称列表
        """
        skip_map = {
            'api_documents': [],  # 无需跳过，执行完整流程
            'cleaned_data': ['data_cleaner', 'quality_gate'],  # 跳过数据清洗和质量门禁
            'test_cases': [
                'data_cleaner',
                'quality_gate',
                'test_generator',
                'case_deduplicator'
            ],  # 跳过数据清洗到用例去重
            'test_results': [
                'data_cleaner',
                'quality_gate',
                'test_generator',
                'case_deduplicator',
                'test_executor'
            ],  # 跳过所有处理节点，仅生成报告
        }
        return skip_map.get(entry, [])

    def get_valid_entries(self) -> List[str]:
        """获取有效入口列表

        Returns:
            有效入口模式列表
        """
        return self.VALID_ENTRIES.copy()
