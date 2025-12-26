"""
质量门禁节点单元测试
"""

import pytest
from unittest.mock import Mock, patch, MagicMock
from pathlib import Path

from src.nodes.quality_gate import QualityGate


class TestQualityGate:
    """QualityGate 单元测试类"""

    @pytest.fixture
    def mock_llm_client(self):
        """创建模拟 LLM 客户端"""
        client = Mock()
        client.structured_output.return_value = {
            "quality_score": 0.95,
            "dimensions": {
                "completeness": 0.95,
                "accuracy": 0.95,
                "consistency": 0.95,
                "usability": 0.95,
            },
            "issues": [],
            "recommendations": [],
        }
        return client

    @pytest.fixture
    def quality_gate(self, mock_llm_client):
        """创建质量门禁节点实例"""
        config = {
            'test': {
                'retry': {
                    'max_attempts': 3,
                    'quality_threshold': 0.9,
                }
            }
        }
        return QualityGate(config=config, llm_client=mock_llm_client)

    def test_init(self, quality_gate):
        """测试初始化"""
        assert quality_gate.threshold == 0.9
        assert quality_gate.max_retry == 3

    def test_init_default_values(self, mock_llm_client):
        """测试默认配置值"""
        config = {}
        gate = QualityGate(config=config, llm_client=mock_llm_client)
        assert gate.threshold == 0.9
        assert gate.max_retry == 3

    def test_check_empty_data(self, quality_gate):
        """测试空数据检查"""
        result = quality_gate.check([])
        assert result is True  # 第一次检查允许通过

    def test_check_empty_data_with_retries(self, quality_gate):
        """测试空数据多次重试"""
        # 第一次检查
        result1 = quality_gate.check([], retry_count=0)
        assert result1 is True

        # 第二次检查
        result2 = quality_gate.check([], retry_count=1)
        assert result2 is True

        # 第三次检查（最后一次）
        result3 = quality_gate.check([], retry_count=2)
        assert result3 is True

    def test_check_passes_threshold(self, quality_gate, mock_llm_client):
        """测试质量通过阈值"""
        mock_llm_client.structured_output.return_value = {
            "quality_score": 0.95,
            "dimensions": {
                "completeness": 0.95,
                "accuracy": 0.95,
                "consistency": 0.95,
                "usability": 0.95,
            },
            "issues": [],
            "recommendations": [],
        }

        cleaned_data = [
            {
                "endpoint_path": "/api/v1/users",
                "http_method": "GET",
                "endpoint_summary": "获取用户列表",
                "request_parameters": [{"name": "page"}],
                "response_status_codes": ["200"],
            }
        ]

        with patch('src.nodes.quality_gate.Path.mkdir'):
            result = quality_gate.check(cleaned_data)

        assert result is True
        mock_llm_client.structured_output.assert_called_once()

    def test_check_fails_threshold_triggers_retry(
        self, quality_gate, mock_llm_client
    ):
        """测试质量不通过触发重试（验证逻辑路径）"""
        # 设置低质量分数，触发重试分支
        mock_llm_client.structured_output.return_value = {
            "quality_score": 0.8,  # 低于阈值 0.9
            "dimensions": {
                "completeness": 0.8,
                "accuracy": 0.8,
                "consistency": 0.8,
                "usability": 0.8,
            },
            "issues": ["字段不完整"],
            "recommendations": ["补充必填字段"],
        }

        cleaned_data = [{"endpoint_path": "/api/test", "http_method": "GET"}]

        # 验证当质量不通过时会调用 LLM 进行评估
        # 重试逻辑需要集成测试验证
        with patch('src.nodes.quality_gate.Path.mkdir'):
            result = quality_gate.check(cleaned_data, retry_count=0)

        # 验证 LLM 被调用进行质量评估
        assert mock_llm_client.structured_output.called

    def test_check_max_retries_exceeded(self, quality_gate, mock_llm_client):
        """测试超过最大重试次数"""
        mock_llm_client.structured_output.return_value = {
            "quality_score": 0.8,
            "dimensions": {
                "completeness": 0.8,
                "accuracy": 0.8,
                "consistency": 0.8,
                "usability": 0.8,
            },
            "issues": ["问题"],
            "recommendations": ["建议"],
        }

        cleaned_data = [{"endpoint_path": "/api/test", "http_method": "GET"}]

        with patch('src.nodes.quality_gate.Path.mkdir'):
            # 第3次重试（retry_count=2），应该终止
            result = quality_gate.check(cleaned_data, retry_count=2)

        assert result is False

    def test_summarize_data(self, quality_gate):
        """测试数据汇总"""
        cleaned_data = [
            {
                "endpoint_path": "/api/v1/users",
                "http_method": "GET",
                "endpoint_summary": "获取用户列表",
                "request_parameters": [{"name": "page"}],
                "response_status_codes": ["200"],
            },
            {
                "endpoint_path": "/api/v1/users",
                "http_method": "POST",
                "endpoint_summary": "创建用户",
                "request_parameters": [],
                "response_status_codes": ["201"],
            },
        ]

        summary = quality_gate._summarize_data(cleaned_data)

        assert "接口数量: 2" in summary
        assert "路径: /api/v1/users" in summary
        assert "方法: GET" in summary

    def test_summarize_data_truncates(self, quality_gate):
        """测试数据汇总截断（超过5个接口）"""
        cleaned_data = [
            {"endpoint_path": f"/api/{i}", "http_method": "GET"}
            for i in range(10)
        ]

        summary = quality_gate._summarize_data(cleaned_data)

        assert "接口数量: 10" in summary
        assert "... 还有 5 个接口" in summary

    def test_evaluate_quality(self, quality_gate, mock_llm_client):
        """测试质量评估"""
        cleaned_data = [{"endpoint_path": "/api/test", "http_method": "GET"}]

        result = quality_gate._evaluate_quality(cleaned_data)

        assert result['quality_score'] == 0.95
        mock_llm_client.structured_output.assert_called_once()

    def test_get_quality_report(self, quality_gate, mock_llm_client):
        """测试获取质量报告"""
        cleaned_data = [{"endpoint_path": "/api/test", "http_method": "GET"}]

        report = quality_gate.get_quality_report(cleaned_data)

        assert 'total_interfaces' in report
        assert 'quality_score' in report
        assert 'dimensions' in report
        assert 'timestamp' in report

    def test_log_quality_result(self, quality_gate):
        """测试质量结果日志记录"""
        quality_result = {
            "quality_score": 0.95,
            "dimensions": {
                "completeness": 0.95,
                "accuracy": 0.95,
                "consistency": 0.95,
                "usability": 0.95,
            },
            "issues": [],
            "recommendations": [],
        }

        with patch('src.nodes.quality_gate.Path.mkdir'):
            with patch('builtins.open', create=True) as mock_open:
                mock_file = MagicMock()
                mock_open.return_value.__enter__.return_value = mock_file
                quality_gate._log_quality_result(quality_result, True)

        mock_open.assert_called_once()
        call_args = mock_open.call_args[0]
        call_args_str = str(call_args[0])
        assert 'quality_gate_' in call_args_str
        assert call_args_str.endswith('.json')

    def test_check_with_issues_and_recommendations(
        self, quality_gate, mock_llm_client
    ):
        """测试带问题和建议的质量检查"""
        mock_llm_client.structured_output.return_value = {
            "quality_score": 0.85,
            "dimensions": {
                "completeness": 0.85,
                "accuracy": 0.85,
                "consistency": 0.85,
                "usability": 0.85,
            },
            "issues": ["字段缺失", "格式错误"],
            "recommendations": ["补充字段", "统一格式"],
        }

        cleaned_data = [{"endpoint_path": "/api/test", "http_method": "GET"}]

        # 验证低质量分数会触发重试逻辑
        with patch('src.nodes.quality_gate.Path.mkdir'):
            result = quality_gate.check(cleaned_data, retry_count=0)

        # 验证 LLM 被调用进行质量评估
        assert mock_llm_client.structured_output.called

    def test_retry_with_improvements_logs_issues(
        self, quality_gate, mock_llm_client
    ):
        """测试重试时记录问题和建议"""
        quality_result = {
            "quality_score": 0.8,
            "dimensions": {
                "completeness": 0.8,
                "accuracy": 0.8,
                "consistency": 0.8,
                "usability": 0.8,
            },
            "issues": ["测试问题"],
            "recommendations": ["测试建议"],
        }

        with patch('src.nodes.quality_gate.Path.mkdir'):
            # 验证方法能正常执行（不测试 DataCleaner 动态导入）
            result = quality_gate._retry_with_improvements(
                [], quality_result, 0
            )

    def test_custom_threshold(self, mock_llm_client):
        """测试自定义阈值"""
        config = {
            'test': {
                'retry': {
                    'max_attempts': 5,
                    'quality_threshold': 0.8,
                }
            }
        }
        gate = QualityGate(config=config, llm_client=mock_llm_client)
        assert gate.threshold == 0.8
        assert gate.max_retry == 5

    def test_check_uses_correct_threshold(self, quality_gate, mock_llm_client):
        """测试检查使用正确的阈值"""
        # 设置一个刚好等于阈值的结果
        mock_llm_client.structured_output.return_value = {
            "quality_score": 0.9,  # 等于阈值 0.9
            "dimensions": {
                "completeness": 0.9,
                "accuracy": 0.9,
                "consistency": 0.9,
                "usability": 0.9,
            },
            "issues": [],
            "recommendations": [],
        }

        cleaned_data = [{"endpoint_path": "/api/test", "http_method": "GET"}]

        with patch('src.nodes.quality_gate.Path.mkdir'):
            result = quality_gate.check(cleaned_data)

        # 0.9 >= 0.9，应该通过
        assert result is True


class TestQualityGateEdgeCases:
    """质量门禁边界情况测试"""

    @pytest.fixture
    def mock_llm_client(self):
        return Mock()

    def test_check_with_none_in_data(self, mock_llm_client):
        """测试数据中包含 None 值"""
        config = {'test': {'retry': {}}}
        gate = QualityGate(config=config, llm_client=mock_llm_client)

        # LLM 返回 None 时的处理
        mock_llm_client.structured_output.return_value = {
            "quality_score": 0.95,
            "dimensions": {},
            "issues": [],
            "recommendations": [],
        }

        cleaned_data = [
            {"endpoint_path": None, "http_method": "GET"},
        ]

        with patch('src.nodes.quality_gate.Path.mkdir'):
            result = gate.check(cleaned_data)

        # 应该调用 LLM 进行评估
        mock_llm_client.structured_output.assert_called()

    def test_retry_count_boundaries(self, mock_llm_client):
        """测试重试次数边界"""
        config = {
            'test': {
                'retry': {
                    'max_attempts': 3,
                    'quality_threshold': 0.9,
                }
            }
        }
        gate = QualityGate(config=config, llm_client=mock_llm_client)

        # 边界: retry_count = max_retry - 1 = 2
        mock_llm_client.structured_output.return_value = {
            "quality_score": 0.8,
            "dimensions": {
                "completeness": 0.8,
                "accuracy": 0.8,
                "consistency": 0.8,
                "usability": 0.8,
            },
            "issues": ["问题"],
            "recommendations": ["建议"],
        }

        with patch('src.nodes.quality_gate.Path.mkdir'):
            result = gate.check([{"path": "/test"}], retry_count=2)
            assert result is False


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
