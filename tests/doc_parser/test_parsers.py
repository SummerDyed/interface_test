"""接口文档解析器单元测试"""

import json
import os
import tempfile
from pathlib import Path
from typing import Any, Dict, List

import pytest

from src.doc_parser.base_parser import BaseParser, ParserFactory
from src.doc_parser.openapi_parser import OpenAPIParser
from src.doc_parser.postman_parser import PostmanParser
from src.doc_parser.markdown_parser import MarkdownParser


class TestBaseParser:
    """BaseParser 测试类"""

    def test_base_parser_is_abstract(self) -> None:
        """测试 BaseParser 是抽象类"""

        class MockParser(BaseParser):
            def parse(self, file_path: Path) -> List[Dict[str, Any]]:
                return []

            def supports(self, file_path: Path) -> bool:
                return True

        parser = MockParser()
        assert isinstance(parser, BaseParser)


class TestParserFactory:
    """ParserFactory 测试类"""

    def test_factory_init(self) -> None:
        """测试工厂初始化"""
        factory = ParserFactory()
        assert len(factory._parsers) == 0

    def test_register_parser(self) -> None:
        """测试注册解析器"""
        factory = ParserFactory()
        parser = OpenAPIParser()
        factory.register_parser(parser)
        assert len(factory._parsers) == 1

    def test_get_parser_found(self) -> None:
        """测试获取支持的解析器"""
        factory = ParserFactory()
        openapi_parser = OpenAPIParser()
        factory.register_parser(openapi_parser)

        with tempfile.NamedTemporaryFile(
            suffix='.yaml', delete=False
        ) as f:
            f.write(b'')
            f.flush()
            path = Path(f.name)

        result = factory.get_parser(path)
        assert result is openapi_parser

        os.unlink(path)

    def test_get_parser_not_found(self) -> None:
        """测试获取不支持的解析器"""
        factory = ParserFactory()

        with tempfile.NamedTemporaryFile(
            suffix='.unknown', delete=False
        ) as f:
            f.write(b'')
            f.flush()
            path = Path(f.name)

        result = factory.get_parser(path)
        assert result is None

        os.unlink(path)

    def test_parse_file_success(self) -> None:
        """测试解析单个文件成功"""
        factory = ParserFactory()
        factory.register_parser(OpenAPIParser())

        content = """
openapi: "3.0.0"
info:
  title: Test API
  version: "1.0.0"
paths:
  /users:
    get:
      summary: Get users
"""
        with tempfile.NamedTemporaryFile(
            suffix='.yaml', delete=False
        ) as f:
            f.write(content.encode('utf-8'))
            f.flush()
            path = Path(f.name)

        result = factory.parse_file(path)
        assert len(result) == 1
        assert result[0]['endpoint_path'] == '/users'
        assert result[0]['http_method'] == 'GET'

        os.unlink(path)

    def test_parse_file_not_supported(self) -> None:
        """测试解析不支持的文件格式"""
        factory = ParserFactory()
        factory.register_parser(OpenAPIParser())

        with tempfile.NamedTemporaryFile(
            suffix='.txt', delete=False
        ) as f:
            f.write(b'test')
            f.flush()
            path = Path(f.name)

        with pytest.raises(ValueError) as exc_info:
            factory.parse_file(path)

        assert '不支持' in str(exc_info.value)

        os.unlink(path)

    def test_parse_directory(self) -> None:
        """测试解析目录"""
        factory = ParserFactory()
        factory.register_parser(OpenAPIParser())

        with tempfile.TemporaryDirectory() as tmpdir:
            tmpdir_path = Path(tmpdir)

            # 创建测试文件
            yaml_file = tmpdir_path / 'test.yaml'
            yaml_file.write_text("""
openapi: "3.0.0"
info:
  title: Test API
  version: "1.0.0"
paths:
  /test:
    get:
      summary: Test endpoint
""", 'utf-8')

            json_file = tmpdir_path / 'test2.json'
            json_file.write_text("""
{
  "openapi": "3.0.0",
  "info": {
    "title": "Test API",
    "version": "1.0.0"
  },
  "paths": {
    "/test2": {
      "post": {
        "summary": "Test endpoint 2"
      }
    }
  }
}
""", 'utf-8')

            result = factory.parse_directory(tmpdir_path)
            assert len(result) == 2

    def test_parse_directory_not_exists(self) -> None:
        """测试解析不存在的目录"""
        factory = ParserFactory()

        with pytest.raises(NotADirectoryError):
            factory.parse_directory(Path('/nonexistent/path'))


class TestOpenAPIParser:
    """OpenAPIParser 测试类"""

    def test_supports_yaml(self) -> None:
        """测试支持 YAML 文件"""
        parser = OpenAPIParser()
        with tempfile.NamedTemporaryFile(
            suffix='.yaml', delete=False, mode='w'
        ) as f:
            f.write('')
            path = Path(f.name)
        assert parser.supports(path)
        os.unlink(path)

    def test_supports_yml(self) -> None:
        """测试支持 YML 文件"""
        parser = OpenAPIParser()
        with tempfile.NamedTemporaryFile(
            suffix='.yml', delete=False, mode='w'
        ) as f:
            f.write('')
            path = Path(f.name)
        assert parser.supports(path)
        os.unlink(path)

    def test_supports_json(self) -> None:
        """测试支持 JSON 文件"""
        parser = OpenAPIParser()
        with tempfile.NamedTemporaryFile(
            suffix='.json', delete=False, mode='w'
        ) as f:
            f.write('{}')
            path = Path(f.name)
        assert parser.supports(path)
        os.unlink(path)

    def test_supports_unsupported(self) -> None:
        """测试不支持的文件"""
        parser = OpenAPIParser()
        with tempfile.NamedTemporaryFile(
            suffix='.txt', delete=False, mode='w'
        ) as f:
            f.write('')
            path = Path(f.name)
        assert not parser.supports(path)
        os.unlink(path)

    def test_parse_yaml(self) -> None:
        """测试解析 YAML 文件"""
        parser = OpenAPIParser()

        content = """
openapi: "3.0.0"
info:
  title: Test API
  version: "1.0.0"
paths:
  /users:
    get:
      summary: Get users
      description: Retrieve all users
      parameters:
        - name: page
          in: query
          schema:
            type: integer
          required: false
          description: Page number
      responses:
        "200":
          description: Success
"""
        with tempfile.NamedTemporaryFile(
            suffix='.yaml', delete=False
        ) as f:
            f.write(content.encode('utf-8'))
            f.flush()
            path = Path(f.name)

        result = parser.parse(path)

        assert len(result) == 1
        assert result[0]['endpoint_path'] == '/users'
        assert result[0]['http_method'] == 'GET'
        assert result[0]['endpoint_summary'] == 'Get users'
        assert result[0]['endpoint_description'] == 'Retrieve all users'
        assert result[0]['document_format'] == 'openapi'
        assert result[0]['api_version'] == '3.0.0'

        # 检查参数解析
        params = result[0]['request_parameters']
        assert len(params) == 1
        assert params[0]['name'] == 'page'
        assert params[0]['in'] == 'query'
        assert params[0]['type'] == 'integer'

        os.unlink(path)

    def test_parse_json(self) -> None:
        """测试解析 JSON 文件"""
        parser = OpenAPIParser()

        content = {
            'openapi': '3.0.0',
            'info': {
                'title': 'Test API',
                'version': '1.0.0',
            },
            'paths': {
                '/items': {
                    'post': {
                        'summary': 'Create item',
                        'requestBody': {
                            'content': {
                                'application/json': {
                                    'schema': {
                                        'type': 'object',
                                        'properties': {
                                            'name': {'type': 'string'},
                                        },
                                    },
                                },
                            },
                        },
                    },
                },
            },
        }

        with tempfile.NamedTemporaryFile(
            suffix='.json', delete=False, mode='w'
        ) as f:
            json.dump(content, f)
            f.flush()
            path = Path(f.name)

        result = parser.parse(path)

        assert len(result) == 1
        assert result[0]['endpoint_path'] == '/items'
        assert result[0]['http_method'] == 'POST'
        assert result[0]['endpoint_summary'] == 'Create item'

        # 检查请求体解析
        body = result[0]['request_body_schema']
        assert body.get('type') == 'object'
        assert 'properties' in body

        os.unlink(path)

    def test_parse_multiple_methods(self) -> None:
        """测试解析多种 HTTP 方法"""
        parser = OpenAPIParser()

        content = """
openapi: "3.0.0"
info:
  title: Test API
  version: "1.0.0"
paths:
  /users:
    get:
      summary: Get users
    post:
      summary: Create user
    put:
      summary: Update user
    delete:
      summary: Delete user
"""
        with tempfile.NamedTemporaryFile(
            suffix='.yaml', delete=False
        ) as f:
            f.write(content.encode('utf-8'))
            f.flush()
            path = Path(f.name)

        result = parser.parse(path)

        assert len(result) == 4
        methods = {r['http_method'] for r in result}
        assert methods == {'GET', 'POST', 'PUT', 'DELETE'}

        os.unlink(path)

    def test_parse_file_not_found(self) -> None:
        """测试文件不存在"""
        parser = OpenAPIParser()

        with pytest.raises(FileNotFoundError):
            parser.parse(Path('/nonexistent/file.yaml'))

    def test_parse_invalid_yaml(self) -> None:
        """测试解析无效 YAML"""
        parser = OpenAPIParser()

        with tempfile.NamedTemporaryFile(
            suffix='.yaml', delete=False
        ) as f:
            f.write(b'invalid: yaml: content: [')
            f.flush()
            path = Path(f.name)

        with pytest.raises(ValueError) as exc_info:
            parser.parse(path)

        assert '解析错误' in str(exc_info.value)

        os.unlink(path)


class TestPostmanParser:
    """PostmanParser 测试类"""

    def test_supports_json(self) -> None:
        """测试支持 JSON 文件"""
        parser = PostmanParser()
        with tempfile.NamedTemporaryFile(
            suffix='.json', delete=False, mode='w'
        ) as f:
            f.write('{}')
            path = Path(f.name)
        assert parser.supports(path)
        os.unlink(path)

    def test_supports_unsupported(self) -> None:
        """测试不支持的文件"""
        parser = PostmanParser()
        with tempfile.NamedTemporaryFile(
            suffix='.yaml', delete=False, mode='w'
        ) as f:
            f.write('')
            path = Path(f.name)
        assert not parser.supports(path)
        os.unlink(path)

    def test_parse_collection(self) -> None:
        """测试解析 Postman Collection"""
        parser = PostmanParser()

        content = {
            'info': {
                'name': 'Test Collection',
                'schema': 'https://schema.getpostman.com/json/collection/v2.1.0/collection.json',
            },
            'item': [
                {
                    'name': 'Get Users',
                    'request': {
                        'method': 'GET',
                        'url': {
                            'raw': 'https://api.example.com/users?page=1',
                            'host': ['api', 'example', 'com'],
                            'path': ['users'],
                            'query': [
                                {
                                    'key': 'page',
                                    'value': '1',
                                    'disabled': False,
                                },
                            ],
                        },
                        'header': [],
                    },
                },
                {
                    'name': 'Create User',
                    'request': {
                        'method': 'POST',
                        'url': 'https://api.example.com/users',
                        'header': [
                            {
                                'key': 'Content-Type',
                                'value': 'application/json',
                            },
                        ],
                        'body': {
                            'mode': 'raw',
                            'raw': '{"name": "test"}',
                            'options': {
                                'header': [
                                    {
                                        'key': 'Content-Type',
                                        'value': 'application/json',
                                    },
                                ],
                            },
                        },
                    },
                },
            ],
        }

        with tempfile.NamedTemporaryFile(
            suffix='.json', delete=False, mode='w'
        ) as f:
            json.dump(content, f)
            f.flush()
            path = Path(f.name)

        result = parser.parse(path)

        assert len(result) == 2

        # 验证第一个接口
        get_interface = next(
            (i for i in result if i['http_method'] == 'GET'), None
        )
        assert get_interface is not None
        assert get_interface['endpoint_path'] == '/users'
        assert get_interface['endpoint_summary'] == 'Get Users'
        assert get_interface['document_format'] == 'postman'

        # 验证第二个接口
        post_interface = next(
            (i for i in result if i['http_method'] == 'POST'), None
        )
        assert post_interface is not None
        assert post_interface['endpoint_path'] == '/users'
        assert post_interface['endpoint_summary'] == 'Create User'

        os.unlink(path)

    def test_parse_nested_items(self) -> None:
        """测试解析嵌套的 items"""
        parser = PostmanParser()

        content = {
            'info': {
                'name': 'Test Collection',
                'schema': 'https://schema.getpostman.com/json/collection/v2.1.0/collection.json',
            },
            'item': [
                {
                    'name': 'Users Folder',
                    'item': [
                        {
                            'name': 'Get Users',
                            'request': {
                                'method': 'GET',
                                'url': 'https://api.example.com/users',
                            },
                        },
                    ],
                },
            ],
        }

        with tempfile.NamedTemporaryFile(
            suffix='.json', delete=False, mode='w'
        ) as f:
            json.dump(content, f)
            f.flush()
            path = Path(f.name)

        result = parser.parse(path)

        assert len(result) == 1
        assert result[0]['http_method'] == 'GET'

        os.unlink(path)

    def test_parse_invalid_json(self) -> None:
        """测试解析无效 JSON"""
        parser = PostmanParser()

        with tempfile.NamedTemporaryFile(
            suffix='.json', delete=False
        ) as f:
            f.write(b'invalid json')
            f.flush()
            path = Path(f.name)

        with pytest.raises(ValueError) as exc_info:
            parser.parse(path)

        assert 'JSON 解析错误' in str(exc_info.value)

        os.unlink(path)

    def test_parse_not_postman_collection(self) -> None:
        """测试解析非 Postman Collection 格式"""
        parser = PostmanParser()

        content = {'some': 'other', 'format': 'data'}

        with tempfile.NamedTemporaryFile(
            suffix='.json', delete=False, mode='w'
        ) as f:
            json.dump(content, f)
            f.flush()
            path = Path(f.name)

        with pytest.raises(ValueError) as exc_info:
            parser.parse(path)

        assert 'Postman Collection' in str(exc_info.value)

        os.unlink(path)


class TestMarkdownParser:
    """MarkdownParser 测试类"""

    def test_supports_md(self) -> None:
        """测试支持 MD 文件"""
        parser = MarkdownParser()
        with tempfile.NamedTemporaryFile(
            suffix='.md', delete=False, mode='w'
        ) as f:
            f.write('')
            path = Path(f.name)
        assert parser.supports(path)
        os.unlink(path)

    def test_supports_unsupported(self) -> None:
        """测试不支持的文件"""
        parser = MarkdownParser()
        with tempfile.NamedTemporaryFile(
            suffix='.txt', delete=False, mode='w'
        ) as f:
            f.write('')
            path = Path(f.name)
        assert not parser.supports(path)
        os.unlink(path)

    def test_parse_simple_endpoints(self) -> None:
        """测试解析简单接口定义"""
        parser = MarkdownParser()

        content = """
# API Documentation

## Users

### GET /users
Get all users

### POST /users
Create a new user
"""
        with tempfile.NamedTemporaryFile(
            suffix='.md', delete=False, mode='w'
        ) as f:
            f.write(content)
            f.flush()
            path = Path(f.name)

        result = parser.parse(path)

        assert len(result) == 2

        get_interface = next(
            (i for i in result if i['http_method'] == 'GET'), None
        )
        assert get_interface is not None
        assert get_interface['endpoint_path'] == '/users'
        assert get_interface['endpoint_summary'] == 'Get all users'
        assert get_interface['document_format'] == 'markdown'

        post_interface = next(
            (i for i in result if i['http_method'] == 'POST'), None
        )
        assert post_interface is not None

        os.unlink(path)

    def test_parse_with_hashes(self) -> None:
        """测试解析带 ### 的接口定义"""
        parser = MarkdownParser()

        content = """
### GET /api/items
Get all items
### PUT /api/items/{id}
Update an item
"""
        with tempfile.NamedTemporaryFile(
            suffix='.md', delete=False, mode='w'
        ) as f:
            f.write(content)
            f.flush()
            path = Path(f.name)

        result = parser.parse(path)

        assert len(result) == 2

        os.unlink(path)

    def test_parse_no_endpoints(self) -> None:
        """测试解析无接口定义的文档"""
        parser = MarkdownParser()

        content = """
# Just a title

Some description

- Item 1
- Item 2
"""
        with tempfile.NamedTemporaryFile(
            suffix='.md', delete=False, mode='w'
        ) as f:
            f.write(content)
            f.flush()
            path = Path(f.name)

        result = parser.parse(path)

        assert len(result) == 0

        os.unlink(path)

    def test_parse_file_not_found(self) -> None:
        """测试文件不存在"""
        parser = MarkdownParser()

        with pytest.raises(FileNotFoundError):
            parser.parse(Path('/nonexistent/file.md'))

    def test_parse_extracts_tags(self) -> None:
        """测试提取标签"""
        parser = MarkdownParser()

        content = """
# API Documentation

## Users Section

### GET /users
"""
        with tempfile.NamedTemporaryFile(
            suffix='.md', delete=False, mode='w'
        ) as f:
            f.write(content)
            f.flush()
            path = Path(f.name)

        result = parser.parse(path)

        assert len(result) == 1
        assert 'Users Section' in result[0]['tags']

        os.unlink(path)
