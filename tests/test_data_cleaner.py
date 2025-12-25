"""
数据清洗节点单元测试
"""

import json
import pytest
from pathlib import Path
from unittest.mock import Mock, patch, MagicMock
from src.nodes.data_cleaner import DataCleaner


class TestDataCleaner:
    """DataCleaner 单元测试类"""

    @pytest.fixture
    def mock_llm_client(self):
        """创建模拟 LLM 客户端"""
        client = Mock()
        client.structured_output.return_value = [
            {
                "endpoint_path": "/api/v1/users",
                "http_method": "GET",
                "endpoint_summary": "获取用户列表",
                "request_parameters": [{"name": "page", "type": "integer"}],
                "response_status_codes": ["200"],
            }
        ]
        return client

    @pytest.fixture
    def data_cleaner(self, mock_llm_client, tmp_path):
        """创建数据清洗节点实例"""
        config = {'test': {'retry': {'max_attempts': 3}}}

        documents_dir = tmp_path / "api_documents"
        documents_dir.mkdir()

        output_dir = tmp_path / "cleaned_data"
        output_dir.mkdir()

        return DataCleaner(
            config=config,
            llm_client=mock_llm_client,
            documents_dir=str(documents_dir),
            output_dir=str(output_dir)
        )

    def test_init(self, data_cleaner):
        """测试初始化"""
        assert data_cleaner.config == {'test': {'retry': {'max_attempts': 3}}}
        assert data_cleaner.documents_dir.exists()
        assert data_cleaner.output_dir.exists()

    def test_get_document_files_empty_dir(self, data_cleaner):
        """测试空目录返回空列表"""
        result = data_cleaner._get_document_files()

        assert result == []

    @patch('src.nodes.data_cleaner.datetime')
    def test_process_document(self, mock_datetime, data_cleaner, mock_llm_client, tmp_path):
        """测试处理单个文档"""
        mock_now = MagicMock()
        mock_now.isoformat.return_value = "2025-12-25T18:00:00+00:00"
        mock_datetime.now.return_value = mock_now

        # 创建测试文档
        doc_file = data_cleaner.documents_dir / "test.yaml"
        doc_file.write_text("openapi: 3.0.0\ninfo:\n  title: Test API")

        result = data_cleaner._process_document(doc_file)

        assert len(result) == 1
        interface = result[0]
        assert interface['endpoint_path'] == "/api/v1/users"
        assert interface['http_method'] == "GET"
        assert interface['filename'] == "test.yaml"
        assert interface['file_type'] == '.yaml'
        assert 'file_hash' in interface
        assert 'uploaded_at' in interface

    def test_process_document_json_format_detection(self, data_cleaner, mock_llm_client, tmp_path):
        """测试文档格式识别"""
        doc_file = data_cleaner.documents_dir / "test.json"
        doc_file.write_text('{"info": "test"}')

        result = data_cleaner._process_document(doc_file)

        assert len(result) == 1
        assert result[0]['document_format'] == 'postman'

    def test_process_document_md_format_detection(self, data_cleaner, mock_llm_client, tmp_path):
        """测试 Markdown 格式识别"""
        doc_file = data_cleaner.documents_dir / "test.md"
        doc_file.write_text("# Test API")

        result = data_cleaner._process_document(doc_file)

        assert len(result) == 1
        assert result[0]['document_format'] == 'markdown'

    def test_process_document_yaml_format_detection(self, data_cleaner, mock_llm_client, tmp_path):
        """测试 YAML 格式识别"""
        doc_file = data_cleaner.documents_dir / "test.yaml"
        doc_file.write_text("openapi: 3.0.0")

        result = data_cleaner._process_document(doc_file)

        assert len(result) == 1
        assert result[0]['document_format'] == 'openapi'

    def test_process_document_file_hash(self, data_cleaner, mock_llm_client, tmp_path):
        """测试文件哈希计算"""
        doc_file = data_cleaner.documents_dir / "test.yaml"
        content = "test content"
        doc_file.write_text(content)

        result = data_cleaner._process_document(doc_file)

        # 相同内容应该产生相同哈希
        import hashlib
        expected_hash = hashlib.md5(content.encode()).hexdigest()
        assert result[0]['file_hash'] == expected_hash

    def test_process_document_multiple_interfaces(self, data_cleaner, mock_llm_client, tmp_path):
        """测试处理返回多个接口"""
        mock_llm_client.structured_output.return_value = [
            {"endpoint_path": "/api/v1/users", "http_method": "GET"},
            {"endpoint_path": "/api/v1/users", "http_method": "POST"},
        ]

        doc_file = data_cleaner.documents_dir / "test.yaml"
        doc_file.write_text("test")

        result = data_cleaner._process_document(doc_file)

        assert len(result) == 2
        assert result[0]['endpoint_path'] == "/api/v1/users"
        assert result[1]['endpoint_path'] == "/api/v1/users"

    @patch('src.nodes.data_cleaner.datetime')
    def test_run_empty_directory(self, mock_datetime, data_cleaner):
        """测试空目录处理"""
        mock_now = MagicMock()
        mock_now.isoformat.return_value = "2025-12-25T18:00:00+00:00"
        mock_datetime.now.return_value = mock_now

        result = data_cleaner.run()

        assert result == []

    @patch('src.nodes.data_cleaner.datetime')
    def test_run_with_documents(self, mock_datetime, data_cleaner, mock_llm_client, tmp_path):
        """测试处理文档目录"""
        mock_now = MagicMock()
        mock_now.isoformat.return_value = "2025-12-25T18:00:00+00:00"
        mock_now.strftime.return_value = "20251225_180000"
        mock_datetime.now.return_value = mock_now

        # 创建测试文档
        doc_file = data_cleaner.documents_dir / "test.yaml"
        doc_file.write_text("test content")

        result = data_cleaner.run()

        assert len(result) == 1
        assert (data_cleaner.output_dir / "cleaned_20251225_180000.json").exists()

    def test_run_handles_errors_gracefully(self, data_cleaner, mock_llm_client, tmp_path):
        """测试错误处理"""
        # 创建一个无效文档
        doc_file = data_cleaner.documents_dir / "test.yaml"
        doc_file.write_text("test")

        # 让 LLM 调用失败
        mock_llm_client.structured_output.side_effect = Exception("LLM error")

        # 应该捕获异常并继续处理
        result = data_cleaner.run()

        assert result == []

    def test_calculate_completeness_score_full(self, tmp_path):
        """测试完整性评分 - 满分"""
        interface = {
            'endpoint_path': '/api/test',
            'http_method': 'GET',
            'endpoint_summary': 'Test',
            'request_parameters': [{'name': 'page'}],  # 非空列表
            'response_status_codes': ['200'],
            'endpoint_description': 'Desc',
            'request_body_schema': {'type': 'object'},
            'request_body_example': {'data': 'test'},
            'authentication_type': 'none',
            'response_schemas': {'200': {'type': 'object'}},
            'error_codes': [{'code': 400}],
            'tags': ['users'],
            'category': 'test',
        }

        with patch('src.nodes.data_cleaner.datetime') as mock_datetime:
            mock_now = MagicMock()
            mock_now.isoformat.return_value = "2025-12-25T18:00:00+00:00"
            mock_datetime.now.return_value = mock_now

            config = {}
            client = Mock()
            cleaner = DataCleaner(config, client, str(tmp_path), str(tmp_path))
            score = cleaner._calculate_completeness_score(interface)

        # 5个必填字段 * 15 + 8个可选字段 * 5 = 75 + 40 = 115，上限为100
        assert score == 100

    def test_calculate_completeness_score_partial(self, tmp_path):
        """测试完整性评分 - 部分字段"""
        interface = {
            'endpoint_path': '/api/test',
            'http_method': 'GET',
            # 缺少其他必填字段
        }

        with patch('src.nodes.data_cleaner.datetime') as mock_datetime:
            mock_now = MagicMock()
            mock_now.isoformat.return_value = "2025-12-25T18:00:00+00:00"
            mock_datetime.now.return_value = mock_now

            config = {}
            client = Mock()
            cleaner = DataCleaner(config, client, str(tmp_path), str(tmp_path))
            score = cleaner._calculate_completeness_score(interface)

        # 只有2个必填字段 = 2 * 15 = 30
        assert score == 30

    def test_calculate_completeness_score_empty(self, tmp_path):
        """测试完整性评分 - 空接口"""
        interface = {}

        with patch('src.nodes.data_cleaner.datetime') as mock_datetime:
            mock_now = MagicMock()
            mock_now.isoformat.return_value = "2025-12-25T18:00:00+00:00"
            mock_datetime.now.return_value = mock_now

            config = {}
            client = Mock()
            cleaner = DataCleaner(config, client, str(tmp_path), str(tmp_path))
            score = cleaner._calculate_completeness_score(interface)

        assert score == 0

    def test_get_document_files_with_multiple_extensions(self, data_cleaner, tmp_path):
        """测试获取多种扩展名的文档"""
        # 创建测试文件
        (data_cleaner.documents_dir / "test.yaml").write_text("yaml")
        (data_cleaner.documents_dir / "test.json").write_text("json")
        (data_cleaner.documents_dir / "test.md").write_text("md")
        (data_cleaner.documents_dir / "test.txt").write_text("txt")  # 不支持

        result = data_cleaner._get_document_files()

        # 应该只返回支持的格式
        assert len(result) == 3
        extensions = {f.suffix.lower() for f in result}
        assert extensions == {'.yaml', '.json', '.md'}

    def test_get_document_files_recursive(self, data_cleaner, tmp_path):
        """测试递归获取文档"""
        subdir = data_cleaner.documents_dir / "subdir"
        subdir.mkdir()

        (data_cleaner.documents_dir / "root.yaml").write_text("root")
        (subdir / "nested.yaml").write_text("nested")

        result = data_cleaner._get_document_files()

        assert len(result) == 2

    def test_run_output_file_format(self, data_cleaner, mock_llm_client, tmp_path):
        """测试输出文件格式正确"""
        doc_file = data_cleaner.documents_dir / "test.yaml"
        doc_file.write_text("test")

        data_cleaner.run()

        # 查找输出文件
        output_files = list(data_cleaner.output_dir.glob("cleaned_*.json"))
        assert len(output_files) == 1

        # 验证 JSON 格式
        with open(output_files[0], 'r', encoding='utf-8') as f:
            data = json.load(f)

        assert isinstance(data, list)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
