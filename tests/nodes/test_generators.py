"""
测试用例生成器单元测试

测试四类生成器的功能：等价类划分、边界值分析、正常流、异常流。
"""

import json
import pytest
from pathlib import Path
from unittest.mock import Mock, patch, MagicMock
from datetime import datetime, timezone

from src.nodes.generators.equivalence_generator import EquivalencePartitionGenerator
from src.nodes.generators.boundary_generator import BoundaryValueGenerator
from src.nodes.generators.normal_flow_generator import NormalFlowGenerator
from src.nodes.generators.abnormal_flow_generator import AbnormalFlowGenerator
from src.nodes.test_generator import TestGenerator


class TestEquivalencePartitionGenerator:
    """EquivalencePartitionGenerator 单元测试类"""

    @pytest.fixture
    def mock_llm_client(self):
        """创建模拟 LLM 客户端"""
        client = Mock()
        client.structured_output.return_value = {
            "test_cases": [
                {
                    "case_id": "EQ001",
                    "title": "有效等价类测试",
                    "description": "测试有效输入",
                    "preconditions": "用户已认证",
                    "test_steps": [
                        {
                            "step": 1,
                            "action": "发送 HTTP 请求",
                            "request": {
                                "method": "GET",
                                "url": "/api/v1/users",
                                "headers": {},
                                "params": {"page": 1},
                                "body": {}
                            }
                        }
                    ],
                    "expected_result": "状态码 200，返回用户列表",
                    "test_type": "functional",
                    "priority": 1,
                    "module": "用户管理",
                    "tags": ["等价类", "API测试"],
                    "status": "ready"
                }
            ]
        }
        return client

    @pytest.fixture
    def api_data(self):
        """创建模拟 API 数据"""
        return {
            "endpoint_path": "/api/v1/users",
            "http_method": "GET",
            "endpoint_summary": "获取用户列表",
            "endpoint_description": "分页获取用户列表",
            "request_parameters": [
                {"name": "page", "type": "integer", "required": False, "description": "页码"},
                {"name": "size", "type": "integer", "required": False, "description": "每页数量"}
            ],
            "request_body_example": {},
            "response_status_codes": ["200", "401", "500"]
        }

    def test_init(self, mock_llm_client):
        """测试初始化"""
        config = {'test': {}}
        generator = EquivalencePartitionGenerator(config, mock_llm_client)
        assert generator.config == config
        assert generator.llm_client == mock_llm_client

    def test_generate_returns_test_cases(self, mock_llm_client, api_data):
        """测试生成测试用例"""
        config = {'test': {}}
        generator = EquivalencePartitionGenerator(config, mock_llm_client)

        result = generator.generate(api_data)

        assert len(result) == 1
        assert result[0]['case_id'] == "EQ001"
        assert result[0]['title'] == "有效等价类测试"
        mock_llm_client.structured_output.assert_called_once()

    def test_generate_with_empty_response(self, mock_llm_client, api_data):
        """测试空响应处理"""
        mock_llm_client.structured_output.return_value = {"test_cases": []}

        config = {'test': {}}
        generator = EquivalencePartitionGenerator(config, mock_llm_client)

        result = generator.generate(api_data)

        assert result == []


class TestBoundaryValueGenerator:
    """BoundaryValueGenerator 单元测试类"""

    @pytest.fixture
    def mock_llm_client(self):
        """创建模拟 LLM 客户端"""
        client = Mock()
        client.structured_output.return_value = {
            "test_cases": [
                {
                    "case_id": "BV001",
                    "title": "边界值测试 - 最小值",
                    "description": "测试 page 参数最小值",
                    "preconditions": "用户已认证",
                    "test_steps": [
                        {
                            "step": 1,
                            "action": "发送 HTTP 请求",
                            "request": {
                                "method": "GET",
                                "url": "/api/v1/users",
                                "headers": {},
                                "params": {"page": 1},
                                "body": {}
                            }
                        }
                    ],
                    "expected_result": "状态码 200",
                    "test_type": "functional",
                    "priority": 1,
                    "module": "用户管理",
                    "tags": ["边界值", "API测试"],
                    "status": "ready"
                }
            ]
        }
        return client

    def test_init(self, mock_llm_client):
        """测试初始化"""
        config = {'test': {}}
        generator = BoundaryValueGenerator(config, mock_llm_client)
        assert generator.config == config
        assert generator.llm_client == mock_llm_client

    def test_generate_returns_test_cases(self, mock_llm_client):
        """测试生成测试用例"""
        config = {'test': {}}
        generator = BoundaryValueGenerator(config, mock_llm_client)

        api_data = {"endpoint_path": "/api/v1/users", "http_method": "GET"}
        result = generator.generate(api_data)

        assert len(result) == 1
        assert result[0]['case_id'] == "BV001"


class TestNormalFlowGenerator:
    """NormalFlowGenerator 单元测试类"""

    @pytest.fixture
    def mock_llm_client(self):
        """创建模拟 LLM 客户端"""
        client = Mock()
        client.structured_output.return_value = {
            "test_cases": [
                {
                    "case_id": "NF001",
                    "title": "正常流测试 - 获取用户列表",
                    "description": "验证正常获取用户列表流程",
                    "preconditions": "用户已认证",
                    "test_steps": [
                        {
                            "step": 1,
                            "action": "发送 HTTP 请求",
                            "request": {
                                "method": "GET",
                                "url": "/api/v1/users",
                                "headers": {"Authorization": "Bearer token"},
                                "params": {},
                                "body": {}
                            }
                        }
                    ],
                    "expected_result": "状态码 200，返回用户列表",
                    "test_type": "functional",
                    "priority": 1,
                    "module": "用户管理",
                    "tags": ["正常流", "API测试"],
                    "status": "ready"
                }
            ]
        }
        return client

    def test_init(self, mock_llm_client):
        """测试初始化"""
        config = {'test': {}}
        generator = NormalFlowGenerator(config, mock_llm_client)
        assert generator.config == config
        assert generator.llm_client == mock_llm_client

    def test_generate_returns_test_cases(self, mock_llm_client):
        """测试生成测试用例"""
        config = {'test': {}}
        generator = NormalFlowGenerator(config, mock_llm_client)

        api_data = {"endpoint_path": "/api/v1/users", "http_method": "GET"}
        result = generator.generate(api_data)

        assert len(result) == 1
        assert result[0]['case_id'] == "NF001"


class TestAbnormalFlowGenerator:
    """AbnormalFlowGenerator 单元测试类"""

    @pytest.fixture
    def mock_llm_client(self):
        """创建模拟 LLM 客户端"""
        client = Mock()
        client.structured_output.return_value = {
            "test_cases": [
                {
                    "case_id": "AF001",
                    "title": "异常流测试 - 未授权访问",
                    "description": "测试未授权用户访问",
                    "preconditions": "用户未认证",
                    "test_steps": [
                        {
                            "step": 1,
                            "action": "发送 HTTP 请求",
                            "request": {
                                "method": "GET",
                                "url": "/api/v1/users",
                                "headers": {},
                                "params": {},
                                "body": {}
                            }
                        }
                    ],
                    "expected_result": "状态码 401，错误信息 Unauthorized",
                    "test_type": "functional",
                    "priority": 1,
                    "module": "用户管理",
                    "tags": ["异常流", "API测试", "错误处理"],
                    "status": "ready"
                }
            ]
        }
        return client

    def test_init(self, mock_llm_client):
        """测试初始化"""
        config = {'test': {}}
        generator = AbnormalFlowGenerator(config, mock_llm_client)
        assert generator.config == config
        assert generator.llm_client == mock_llm_client

    def test_generate_returns_test_cases(self, mock_llm_client):
        """测试生成测试用例"""
        config = {'test': {}}
        generator = AbnormalFlowGenerator(config, mock_llm_client)

        api_data = {
            "endpoint_path": "/api/v1/users",
            "http_method": "GET",
            "authentication_type": "bearer"
        }
        result = generator.generate(api_data)

        assert len(result) == 1
        assert result[0]['case_id'] == "AF001"


class TestTestGenerator:
    """TestGenerator 单元测试类"""

    @pytest.fixture
    def mock_llm_client(self):
        """创建模拟 LLM 客户端"""
        client = Mock()
        client.structured_output.return_value = {
            "test_cases": [
                {
                    "case_id": "EQ001",
                    "title": "测试",
                    "description": "测试描述",
                    "preconditions": "",
                    "test_steps": [],
                    "expected_result": "预期结果",
                    "test_type": "functional",
                    "priority": 1,
                    "module": "测试",
                    "tags": ["测试"],
                    "status": "ready"
                }
            ]
        }
        return client

    @pytest.fixture
    def test_generator(self, mock_llm_client, tmp_path):
        """创建 TestGenerator 实例"""
        config = {'test': {}}
        return TestGenerator(config, mock_llm_client)

    def test_init(self, test_generator):
        """测试初始化"""
        assert hasattr(test_generator, 'config')
        assert hasattr(test_generator, 'llm_client')
        assert hasattr(test_generator, 'generators')
        assert 'equivalence' in test_generator.generators
        assert 'boundary' in test_generator.generators
        assert 'normal' in test_generator.generators
        assert 'abnormal' in test_generator.generators

    def test_generate_for_api(self, test_generator, mock_llm_client):
        """测试单个 API 用例生成"""
        api_data = {"endpoint_path": "/api/v1/users", "http_method": "GET"}

        generator = test_generator.generators['equivalence']
        result = test_generator._generate_for_api(generator, api_data)

        assert len(result) == 1
        mock_llm_client.structured_output.assert_called_once()

    def test_generate_for_api_with_error(self, test_generator, mock_llm_client):
        """测试 API 用例生成错误处理"""
        api_data = {"endpoint_path": "/api/v1/users", "http_method": "GET"}
        mock_llm_client.structured_output.side_effect = Exception("LLM error")

        generator = test_generator.generators['equivalence']
        result = test_generator._generate_for_api(generator, api_data)

        assert result == []

    @patch('src.nodes.test_generator.Path.mkdir')
    def test_run_parallel_with_empty_data(self, mock_mkdir, test_generator):
        """测试空数据处理"""
        results = test_generator.run_parallel([])

        assert results['equivalence'] == []
        assert results['boundary'] == []
        assert results['normal'] == []
        assert results['abnormal'] == []

    @patch('src.nodes.test_generator.Path.mkdir')
    def test_run_parallel_with_data(self, mock_mkdir, test_generator, mock_llm_client, tmp_path):
        """测试并行执行"""
        cleaned_data = [
            {
                "endpoint_path": "/api/v1/users",
                "http_method": "GET",
                "endpoint_summary": "获取用户列表",
                "endpoint_description": "",
                "request_parameters": [],
                "request_body_example": {},
                "response_status_codes": ["200"]
            }
        ]

        results = test_generator.run_parallel(cleaned_data)

        assert len(results['equivalence']) == 1
        assert len(results['boundary']) == 1
        assert len(results['normal']) == 1
        assert len(results['abnormal']) == 1

    def test_save_results(self, test_generator, tmp_path):
        """测试结果保存"""
        # 使用临时目录
        test_dir = tmp_path / "test_cases"
        test_dir.mkdir(parents=True, exist_ok=True)
        test_generator.output_dir = test_dir
        test_generator.timestamp = "test123"

        results = {
            'equivalence': [
                {"case_id": "EQ001", "title": "测试1"}
            ],
            'boundary': [],
            'normal': [],
            'abnormal': []
        }

        test_generator._save_results(results)

        output_files = list(test_generator.output_dir.glob("equivalence_*.json"))
        assert len(output_files) == 1

        with open(output_files[0], 'r', encoding='utf-8') as f:
            saved_data = json.load(f)

        assert 'test_cases' in saved_data
        assert saved_data['total_count'] == 1
        assert 'generated_at' in saved_data

    def test_run_calls_run_parallel(self, test_generator, mock_llm_client):
        """测试 run 方法调用 run_parallel"""
        with patch.object(test_generator, 'run_parallel', return_value={}) as mock_method:
            test_generator.run([])
            mock_method.assert_called_once()


class TestGeneratorsEdgeCases:
    """生成器边界情况测试"""

    def test_equivalence_generator_with_missing_fields(self):
        """测试等价类生成器处理缺失字段"""
        client = Mock()
        client.structured_output.return_value = {"test_cases": []}

        generator = EquivalencePartitionGenerator({}, client)
        api_data = {}  # 空数据

        result = generator.generate(api_data)
        assert result == []

    def test_boundary_generator_with_missing_auth(self):
        """测试边界值生成器处理缺失认证信息"""
        client = Mock()
        client.structured_output.return_value = {"test_cases": []}

        generator = BoundaryValueGenerator({}, client)
        api_data = {"endpoint_path": "/api/v1/users"}  # 无认证类型

        result = generator.generate(api_data)
        assert result == []

    def test_abnormal_flow_generator_with_no_auth(self):
        """测试异常流生成器处理无认证类型"""
        client = Mock()
        client.structured_output.return_value = {"test_cases": []}

        generator = AbnormalFlowGenerator({}, client)
        api_data = {
            "endpoint_path": "/api/v1/users",
            "http_method": "GET"
            # 无 authentication_type
        }

        result = generator.generate(api_data)
        assert result == []


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
