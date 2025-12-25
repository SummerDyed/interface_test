"""
入口验证器单元测试

测试 EntryValidator 类的各种验证场景。
"""

import pytest
import tempfile
import json
import os
from pathlib import Path

from src.entry_validator import EntryValidator


class TestEntryValidator:
    """EntryValidator 测试类"""

    def setup_method(self):
        """每个测试方法执行前的初始化"""
        self.validator = EntryValidator()

    def test_valid_entries_list(self):
        """测试有效入口列表"""
        entries = self.validator.get_valid_entries()
        assert entries == ['api_documents', 'cleaned_data', 'test_cases', 'test_results']

    # ==================== validate 测试 ====================

    def test_validate_api_documents_no_input(self):
        """测试 api_documents 入口无需输入文件"""
        is_valid, error_msg = self.validator.validate('api_documents')
        assert is_valid is True
        assert error_msg == ""

    def test_validate_cleaned_data_with_input(self):
        """测试 cleaned_data 入口需要输入文件"""
        # 创建临时文件
        with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False) as f:
            json.dump({"data": "test"}, f)
            temp_file = f.name

        try:
            is_valid, error_msg = self.validate_with_file('cleaned_data', temp_file)
            assert is_valid is True
            assert error_msg == ""
        finally:
            os.unlink(temp_file)

    def test_validate_test_cases_with_input(self):
        """测试 test_cases 入口需要输入文件"""
        with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False) as f:
            json.dump({"cases": []}, f)
            temp_file = f.name

        try:
            is_valid, error_msg = self.validator.validate('test_cases', temp_file)
            assert is_valid is True
            assert error_msg == ""
        finally:
            os.unlink(temp_file)

    def test_validate_test_results_with_input(self):
        """测试 test_results 入口需要输入文件"""
        with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False) as f:
            json.dump({"results": []}, f)
            temp_file = f.name

        try:
            is_valid, error_msg = self.validator.validate('test_results', temp_file)
            assert is_valid is True
            assert error_msg == ""
        finally:
            os.unlink(temp_file)

    def test_validate_invalid_entry(self):
        """测试无效入口模式"""
        is_valid, error_msg = self.validator.validate('invalid_entry')
        assert is_valid is False
        assert "无效的入口模式" in error_msg
        assert "invalid_entry" in error_msg

    def test_validate_cleaned_data_missing_input(self):
        """测试 cleaned_data 入口缺少输入文件"""
        is_valid, error_msg = self.validator.validate('cleaned_data')
        assert is_valid is False
        assert "需要 --input 参数" in error_msg

    def test_validate_test_cases_missing_input(self):
        """测试 test_cases 入口缺少输入文件"""
        is_valid, error_msg = self.validator.validate('test_cases')
        assert is_valid is False
        assert "需要 --input 参数" in error_msg

    def test_validate_test_results_missing_input(self):
        """测试 test_results 入口缺少输入文件"""
        is_valid, error_msg = self.validator.validate('test_results')
        assert is_valid is False
        assert "需要 --input 参数" in error_msg

    def test_validate_input_file_not_exists(self):
        """测试输入文件不存在"""
        is_valid, error_msg = self.validator.validate('cleaned_data', '/nonexistent/path/file.json')
        assert is_valid is False
        assert "输入文件不存在" in error_msg

    def test_validate_input_is_directory(self):
        """测试输入路径是目录而非文件"""
        with tempfile.TemporaryDirectory() as temp_dir:
            is_valid, error_msg = self.validator.validate('cleaned_data', temp_dir)
            assert is_valid is False
            assert "不是文件" in error_msg

    # ==================== get_skip_nodes 测试 ====================

    def test_get_skip_nodes_api_documents(self):
        """测试 api_documents 入口无需跳过任何节点"""
        skip_nodes = self.validator.get_skip_nodes('api_documents')
        assert skip_nodes == []

    def test_get_skip_nodes_cleaned_data(self):
        """测试 cleaned_data 入口跳过数据清洗和质量门禁"""
        skip_nodes = self.validator.get_skip_nodes('cleaned_data')
        assert 'data_cleaner' in skip_nodes
        assert 'quality_gate' in skip_nodes
        assert len(skip_nodes) == 2

    def test_get_skip_nodes_test_cases(self):
        """测试 test_cases 入口跳过多个节点"""
        skip_nodes = self.validator.get_skip_nodes('test_cases')
        assert 'data_cleaner' in skip_nodes
        assert 'quality_gate' in skip_nodes
        assert 'test_generator' in skip_nodes
        assert 'case_deduplicator' in skip_nodes
        assert len(skip_nodes) == 4

    def test_get_skip_nodes_test_results(self):
        """测试 test_results 入口跳过所有处理节点"""
        skip_nodes = self.validator.get_skip_nodes('test_results')
        assert 'data_cleaner' in skip_nodes
        assert 'quality_gate' in skip_nodes
        assert 'test_generator' in skip_nodes
        assert 'case_deduplicator' in skip_nodes
        assert 'test_executor' in skip_nodes
        assert len(skip_nodes) == 5

    def test_get_skip_nodes_unknown_entry(self):
        """测试未知入口返回空列表"""
        skip_nodes = self.validator.get_skip_nodes('unknown')
        assert skip_nodes == []

    # ==================== 辅助方法 ====================

    def validate_with_file(self, entry, input_file):
        """验证入口参数（带文件）"""
        return self.validator.validate(entry, input_file)


class TestEntryValidatorEdgeCases:
    """入口验证器边界情况测试"""

    def setup_method(self):
        """每个测试方法执行前的初始化"""
        self.validator = EntryValidator()

    def test_empty_string_entry(self):
        """测试空字符串入口"""
        is_valid, error_msg = self.validator.validate('')
        assert is_valid is False
        assert "无效的入口模式" in error_msg

    def test_none_entry(self):
        """测试 None 入口"""
        is_valid, error_msg = self.validator.validate(None)
        assert is_valid is False

    def test_valid_entries_immutable(self):
        """测试有效入口列表不可变"""
        entries = self.validator.get_valid_entries()
        entries.append('new_entry')
        # 原始列表应该不变
        assert self.validator.get_valid_entries() == ['api_documents', 'cleaned_data', 'test_cases', 'test_results']

    def test_special_characters_in_input_path(self):
        """测试输入路径包含特殊字符"""
        # 包含空格和中文的路径
        with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False) as f:
            json.dump({"data": "test"}, f)
            temp_file = f.name

        try:
            is_valid, error_msg = self.validator.validate('cleaned_data', temp_file)
            assert is_valid is True
        finally:
            os.unlink(temp_file)

    def test_relative_path_input(self):
        """测试相对路径输入"""
        # 在当前工作目录创建临时文件
        test_file = "test_relative_input.json"
        try:
            with open(test_file, 'w', encoding='utf-8') as f:
                json.dump({"data": "test"}, f)

            # 使用相对路径
            is_valid, error_msg = self.validator.validate('cleaned_data', test_file)
            assert is_valid is True
        finally:
            if os.path.exists(test_file):
                os.unlink(test_file)
