"""
用例去重器单元测试

测试 CaseDeduplicator 的去重、合并和文件清理功能。
"""

import json
import pytest
from pathlib import Path
from unittest.mock import Mock, patch, MagicMock
from datetime import datetime, timezone

from src.nodes.case_deduplicator import CaseDeduplicator


class TestCaseDeduplicator:
    """CaseDeduplicator 单元测试类"""

    @pytest.fixture
    def deduplicator(self, tmp_path):
        """创建 CaseDeduplicator 实例"""
        config = {'test': {'retry': {'case_quality_threshold': 0.8}}}
        deduplicator = CaseDeduplicator(config)
        deduplicator.output_dir = tmp_path / "test_cases"
        deduplicator.output_dir.mkdir(parents=True, exist_ok=True)
        return deduplicator

    @pytest.fixture
    def sample_results(self):
        """创建测试用的用例结果"""
        return {
            'equivalence': [
                {
                    'case_id': 'EQ001',
                    'title': '1. 有效等价类测试',
                    'description': '测试有效输入',
                    'test_steps': [],
                    'expected_result': '状态码 200',
                    'test_type': 'functional',
                    'priority': 1,
                    'module': '用户管理',
                    'tags': ['等价类'],
                    'status': 'ready',
                },
                {
                    'case_id': 'EQ002',
                    'title': '2. 无效等价类测试',
                    'description': '测试无效输入',
                    'test_steps': [],
                    'expected_result': '状态码 400',
                    'test_type': 'functional',
                    'priority': 1,
                    'module': '用户管理',
                    'tags': ['等价类'],
                    'status': 'ready',
                },
            ],
            'boundary': [
                {
                    'case_id': 'BV001',
                    'title': '边界值测试',
                    'description': '测试边界值',
                    'test_steps': [],
                    'expected_result': '状态码 200',
                    'test_type': 'functional',
                    'priority': 1,
                    'module': '用户管理',
                    'tags': ['边界值'],
                    'status': 'ready',
                },
            ],
            'normal': [
                {
                    'case_id': 'NF001',
                    'title': '正常流测试',
                    'description': '测试正常流程',
                    'test_steps': [],
                    'expected_result': '状态码 200',
                    'test_type': 'functional',
                    'priority': 1,
                    'module': '用户管理',
                    'tags': ['正常流'],
                    'status': 'ready',
                },
            ],
            'abnormal': [
                {
                    'case_id': 'AF001',
                    'title': '异常流测试',
                    'description': '测试异常流程',
                    'test_steps': [],
                    'expected_result': '状态码 401',
                    'test_type': 'functional',
                    'priority': 1,
                    'module': '用户管理',
                    'tags': ['异常流'],
                    'status': 'ready',
                },
            ],
        }

    def test_init(self, deduplicator):
        """测试初始化"""
        assert deduplicator.config == {'test': {'retry': {'case_quality_threshold': 0.8}}}
        assert deduplicator.output_dir.exists()

    def test_remove_title_prefix(self, deduplicator):
        """测试去除标题序号前缀"""
        cases = [
            {'title': '1. 测试标题'},
            {'title': '10. 另一个标题'},
            {'title': '无前缀标题'},
            {'title': ''},
            {},
        ]

        result = deduplicator._remove_title_prefix(cases)

        assert result[0]['title'] == '测试标题'
        assert result[1]['title'] == '另一个标题'
        assert result[2]['title'] == '无前缀标题'
        assert result[3]['title'] == ''
        assert result[4].get('title') is None or result[4].get('title') == ''

    def test_deduplicate_by_id(self, deduplicator):
        """测试根据 case_id 去重"""
        cases = [
            {'case_id': 'TC001', 'title': '用例1'},
            {'case_id': 'TC002', 'title': '用例2'},
            {'case_id': 'TC001', 'title': '重复用例'},  # 重复
            {'case_id': 'TC003', 'title': '用例3'},
        ]

        result = deduplicator._deduplicate_by_id(cases)

        assert len(result) == 3
        assert result[0]['case_id'] == 'TC001'
        assert result[1]['case_id'] == 'TC002'
        assert result[2]['case_id'] == 'TC003'

    def test_deduplicate_by_id_with_empty_id(self, deduplicator):
        """测试处理空 case_id - 空ID会被跳过"""
        cases = [
            {'case_id': 'TC001', 'title': '用例1'},
            {'case_id': '', 'title': '空ID用例'},  # 空ID会被跳过
            {'case_id': 'TC002', 'title': '用例2'},
        ]

        result = deduplicator._deduplicate_by_id(cases)

        assert len(result) == 2  # 空ID被跳过
        assert result[0]['case_id'] == 'TC001'
        assert result[1]['case_id'] == 'TC002'

    def test_regenerate_case_id(self, deduplicator):
        """测试重新生成 case_id"""
        cases = [
            {'case_id': 'EQ001', 'title': '用例1'},
            {'case_id': 'EQ002', 'title': '用例2'},
            {'case_id': 'EQ003', 'title': '用例3'},
        ]

        result = deduplicator._regenerate_case_id(cases)

        assert result[0]['case_id'] == 'TC001'
        assert result[1]['case_id'] == 'TC002'
        assert result[2]['case_id'] == 'TC003'

    def test_process_basic(self, deduplicator, sample_results):
        """测试基本处理流程"""
        result = deduplicator.process(sample_results)

        assert 'test_cases' in result
        assert 'generated_at' in result
        assert 'total_count' in result
        assert 'deduplication' in result
        assert 'timestamp' in result

        assert result['total_count'] == 5  # 5 个唯一用例
        assert result['deduplication']['before_count'] == 5
        assert result['deduplication']['after_count'] == 5
        assert result['deduplication']['removed_count'] == 0

    def test_process_with_duplicates(self, deduplicator):
        """测试处理重复用例"""
        results = {
            'equivalence': [
                {'case_id': 'EQ001', 'title': '用例1', 'test_steps': [], 'expected_result': '', 'test_type': 'functional', 'priority': 1, 'module': '', 'tags': [], 'status': 'ready'},
                {'case_id': 'EQ002', 'title': '用例2', 'test_steps': [], 'expected_result': '', 'test_type': 'functional', 'priority': 1, 'module': '', 'tags': [], 'status': 'ready'},
            ],
            'boundary': [
                {'case_id': 'EQ001', 'title': '重复用例', 'test_steps': [], 'expected_result': '', 'test_type': 'functional', 'priority': 1, 'module': '', 'tags': [], 'status': 'ready'},  # 重复
            ],
            'normal': [],
            'abnormal': [],
        }

        result = deduplicator.process(results)

        assert result['total_count'] == 2
        assert result['deduplication']['removed_count'] == 1

        # 验证重复用例被删除
        case_ids = [c['case_id'] for c in result['test_cases']]
        assert 'EQ001' not in case_ids

    def test_process_preserves_source_type(self, deduplicator, sample_results):
        """测试保留来源类型标记"""
        result = deduplicator.process(sample_results)

        for case in result['test_cases']:
            assert 'source_type' in case
            assert case['source_type'] in ['equivalence', 'boundary', 'normal', 'abnormal']

    def test_process_saves_combined_json(self, deduplicator, sample_results):
        """测试保存 combined.json"""
        deduplicator.process(sample_results)

        # 检查 latest.json 存在
        latest_file = deduplicator.output_dir / "combined.json"
        assert latest_file.exists()

        with open(latest_file, 'r', encoding='utf-8') as f:
            data = json.load(f)

        assert 'test_cases' in data
        assert data['total_count'] == 5

    def test_generate_report(self, deduplicator, sample_results):
        """测试生成去重报告"""
        timestamp = "20251226_120000"
        deduplicator.process(sample_results, timestamp=timestamp)

        # 检查报告文件
        report_file = deduplicator.output_dir / f"deduplication_report_{timestamp}.json"
        assert report_file.exists()

        with open(report_file, 'r', encoding='utf-8') as f:
            report = json.load(f)

        assert 'report_generated_at' in report
        assert 'file_timestamp' in report
        assert 'original_counts' in report
        assert 'total_original' in report
        assert 'total_unique' in report
        assert 'deduplicated' in report
        assert 'type_distribution' in report

    def test_count_by_type(self, deduplicator):
        """测试按类型统计"""
        cases = [
            {'source_type': 'equivalence'},
            {'source_type': 'equivalence'},
            {'source_type': 'boundary'},
            {'source_type': 'normal'},
        ]

        result = deduplicator._count_by_type(cases)

        assert result['equivalence'] == 2
        assert result['boundary'] == 1
        assert result['normal'] == 1

    def test_cleanup_original_files(self, deduplicator, sample_results, tmp_path):
        """测试清理原始文件"""
        timestamp = "20251226_120000"

        # 创建模拟的原始文件
        files = [
            deduplicator.output_dir / f"equivalence_{timestamp}.json",
            deduplicator.output_dir / f"boundary_{timestamp}.json",
            deduplicator.output_dir / f"normal_{timestamp}.json",
            deduplicator.output_dir / f"abnormal_{timestamp}.json",
        ]

        for f in files:
            with open(f, 'w', encoding='utf-8') as fp:
                json.dump({'test_cases': []}, fp)

        # 验证文件存在
        for f in files:
            assert f.exists()

        # 执行清理
        deleted_count = deduplicator.cleanup_original_files(timestamp)

        assert deleted_count == 4

        # 验证文件被删除
        for f in files:
            assert not f.exists()

    def test_cleanup_original_files_partial(self, deduplicator, sample_results, tmp_path):
        """测试部分文件存在时的清理"""
        timestamp = "20251226_120000"

        # 只创建部分文件
        equivalence_file = deduplicator.output_dir / f"equivalence_{timestamp}.json"
        with open(equivalence_file, 'w', encoding='utf-8') as f:
            json.dump({'test_cases': []}, f)

        # 执行清理
        deleted_count = deduplicator.cleanup_original_files(timestamp)

        assert deleted_count == 1
        assert not equivalence_file.exists()

    def test_cleanup_if_quality_passed(self, deduplicator, sample_results, tmp_path):
        """测试质量门禁通过后的清理"""
        timestamp = "20251226_120000"

        # 创建模拟的原始文件
        for case_type in ['equivalence', 'boundary', 'normal', 'abnormal']:
            file_path = deduplicator.output_dir / f"{case_type}_{timestamp}.json"
            with open(file_path, 'w', encoding='utf-8') as f:
                json.dump({'test_cases': []}, f)

        # 质量评分 >= 阈值，应该清理
        result = deduplicator.cleanup_if_quality_passed(timestamp, 0.9)

        assert result is True

        # 验证文件被删除
        for case_type in ['equivalence', 'boundary', 'normal', 'abnormal']:
            file_path = deduplicator.output_dir / f"{case_type}_{timestamp}.json"
            assert not file_path.exists()

    def test_cleanup_if_quality_failed(self, deduplicator, sample_results, tmp_path):
        """测试质量门禁未通过时不清理"""
        timestamp = "20251226_120000"

        # 创建模拟的原始文件
        for case_type in ['equivalence', 'boundary', 'normal', 'abnormal']:
            file_path = deduplicator.output_dir / f"{case_type}_{timestamp}.json"
            with open(file_path, 'w', encoding='utf-8') as f:
                json.dump({'test_cases': []}, f)

        # 质量评分 < 阈值，不应该清理
        result = deduplicator.cleanup_if_quality_passed(timestamp, 0.7)

        assert result is False

        # 验证文件仍然存在
        for case_type in ['equivalence', 'boundary', 'normal', 'abnormal']:
            file_path = deduplicator.output_dir / f"{case_type}_{timestamp}.json"
            assert file_path.exists()

    def test_cleanup_uses_config_threshold(self, deduplicator, sample_results, tmp_path):
        """测试使用配置中的阈值"""
        # 使用自定义阈值 0.5
        config = {'test': {'retry': {'case_quality_threshold': 0.5}}}
        deduplicator = CaseDeduplicator(config)
        deduplicator.output_dir = tmp_path / "test_cases"
        deduplicator.output_dir.mkdir(parents=True, exist_ok=True)

        timestamp = "20251226_120000"

        # 创建模拟的原始文件
        for case_type in ['equivalence', 'boundary', 'normal', 'abnormal']:
            file_path = deduplicator.output_dir / f"{case_type}_{timestamp}.json"
            with open(file_path, 'w', encoding='utf-8') as f:
                json.dump({'test_cases': []}, f)

        # 质量评分 = 0.5 >= 阈值 0.5，应该清理
        result = deduplicator.cleanup_if_quality_passed(timestamp, 0.5)

        assert result is True


class TestCaseDeduplicatorEdgeCases:
    """CaseDeduplicator 边界情况测试"""

    @pytest.fixture
    def deduplicator(self, tmp_path):
        """创建 CaseDeduplicator 实例"""
        config = {'test': {'retry': {'case_quality_threshold': 0.8}}}
        deduplicator = CaseDeduplicator(config)
        deduplicator.output_dir = tmp_path / "test_cases"
        deduplicator.output_dir.mkdir(parents=True, exist_ok=True)
        return deduplicator

    def test_process_empty_results(self, deduplicator):
        """测试处理空结果"""
        results = {
            'equivalence': [],
            'boundary': [],
            'normal': [],
            'abnormal': [],
        }

        result = deduplicator.process(results)

        assert result['total_count'] == 0
        assert result['deduplication']['before_count'] == 0
        assert result['deduplication']['after_count'] == 0

    def test_process_with_title_prefix_variations(self, deduplicator):
        """测试各种标题前缀格式"""
        cases = [
            {'case_id': 'TC001', 'title': '1. 测试'},
            {'case_id': 'TC002', 'title': '10. 测试'},
            {'case_id': 'TC003', 'title': '100. 测试'},
            {'case_id': 'TC004', 'title': '1.2. 嵌套序号'},
            {'case_id': 'TC005', 'title': '无前缀'},
        ]

        results = {
            'equivalence': cases,
            'boundary': [],
            'normal': [],
            'abnormal': [],
        }

        result = deduplicator.process(results)

        # 验证所有前缀都被去除
        for case in result['test_cases']:
            assert not case['title'].startswith(('1.', '10.', '100.', '1.2.'))

    def test_cleanup_nonexistent_files(self, deduplicator):
        """测试清理不存在的文件"""
        timestamp = "20251226_120000"

        # 不创建任何文件，直接清理
        deleted_count = deduplicator.cleanup_original_files(timestamp)

        assert deleted_count == 0

    def test_cleanup_with_delete_error(self, deduplicator, tmp_path):
        """测试文件删除失败时的异常处理"""
        timestamp = "20251226_120000"

        # 创建一个只读文件来模拟删除失败
        file_path = deduplicator.output_dir / f"equivalence_{timestamp}.json"
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.touch()

        # 设置文件为只读
        file_path.chmod(0o444)

        try:
            # 尝试删除只读文件
            deleted_count = deduplicator.cleanup_original_files(timestamp)

            # 即使删除失败也不应抛出异常
            assert deleted_count >= 0
        finally:
            # 清理：恢复文件权限以便删除
            file_path.chmod(0o644)
            file_path.unlink(missing_ok=True)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
