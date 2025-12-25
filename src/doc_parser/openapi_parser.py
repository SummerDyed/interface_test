"""
OpenAPI 解析器模块

支持解析 OpenAPI 3.0 规范的 YAML 和 JSON 格式文档。
"""

import json
from pathlib import Path
from typing import Any, Dict, List

import yaml

from src.doc_parser.base_parser import BaseParser


class OpenAPIParser(BaseParser):
    """OpenAPI 3.0 解析器

    用于解析 OpenAPI 3.0 规范的接口文档，支持 YAML 和 JSON 格式。

    Examples:
        >>> parser = OpenAPIParser()
        >>> parser.supports(Path("openapi.yaml"))
        True
        >>> interfaces = parser.parse(Path("openapi.yaml"))
    """

    SUPPORTED_EXTENSIONS = ['.yaml', '.yml', '.json']
    SUPPORTED_METHODS = ['GET', 'POST', 'PUT', 'DELETE', 'PATCH', 'OPTIONS', 'HEAD']

    def supports(self, file_path: Path) -> bool:
        """检查是否支持该文件

        Args:
            file_path: 要检查的文件路径

        Returns:
            如果是支持的扩展名返回 True
        """
        return file_path.suffix.lower() in self.SUPPORTED_EXTENSIONS

    def parse(self, file_path: Path) -> List[Dict[str, Any]]:
        """解析 OpenAPI 文档

        Args:
            file_path: OpenAPI 文档路径

        Returns:
            接口信息字典列表

        Raises:
            FileNotFoundError: 文件不存在
            ValueError: 文件格式无效
            RuntimeError: 解析过程出错
        """
        if not file_path.exists():
            raise FileNotFoundError(f"文件不存在: {file_path}")

        try:
            spec = self._load_spec(file_path)
        except (yaml.YAMLError, json.JSONDecodeError) as e:
            raise ValueError(f"文件解析错误: {e}") from e

        api_version = self._get_api_version(spec)
        interfaces = self._parse_paths(spec, api_version)

        return interfaces

    def _load_spec(self, file_path: Path) -> Dict[str, Any]:
        """加载 OpenAPI 规范文件

        Args:
            file_path: 文件路径

        Returns:
            解析后的规范字典
        """
        with open(file_path, 'r', encoding='utf-8') as f:
            if file_path.suffix.lower() == '.json':
                return json.load(f)
            return yaml.safe_load(f)

    def _get_api_version(self, spec: Dict[str, Any]) -> str:
        """获取 API 版本

        Args:
            spec: 解析后的规范字典

        Returns:
            API 版本字符串
        """
        return spec.get('openapi', spec.get('swagger', '3.0.0'))

    def _parse_paths(
        self, spec: Dict[str, Any], api_version: str
    ) -> List[Dict[str, Any]]:
        """解析 paths 部分

        Args:
            spec: 解析后的规范字典
            api_version: API 版本

        Returns:
            接口信息字典列表
        """
        interfaces: List[Dict[str, Any]] = []
        paths = spec.get('paths', {})

        for path, methods in paths.items():
            if not isinstance(methods, dict):
                continue

            for method, details in methods.items():
                if not isinstance(details, dict):
                    continue

                method_upper = method.upper()
                if method_upper not in self.SUPPORTED_METHODS:
                    continue

                interface = self._create_interface(
                    path, method_upper, details, api_version
                )
                interfaces.append(interface)

        return interfaces

    def _create_interface(
        self,
        path: str,
        method: str,
        details: Dict[str, Any],
        api_version: str,
    ) -> Dict[str, Any]:
        """创建接口信息字典

        Args:
            path: 接口路径
            method: HTTP 方法
            details: 接口详情字典
            api_version: API 版本

        Returns:
            接口信息字典
        """
        return {
            'endpoint_path': path,
            'http_method': method,
            'endpoint_summary': details.get('summary', ''),
            'endpoint_description': details.get('description', ''),
            'request_parameters': self._extract_parameters(details),
            'request_body_schema': self._extract_request_body(details),
            'response_schemas': self._extract_responses(details),
            'tags': details.get('tags', []),
            'document_format': 'openapi',
            'api_version': api_version,
        }

    def _extract_parameters(self, details: Dict[str, Any]) -> List[Dict[str, Any]]:
        """提取请求参数

        Args:
            details: 接口详情字典

        Returns:
            参数列表
        """
        params: List[Dict[str, Any]] = []
        parameters = details.get('parameters', [])

        for param in parameters:
            if not isinstance(param, dict):
                continue

            schema = param.get('schema', {})
            param_obj = {
                'name': param.get('name', ''),
                'in': param.get('in', ''),
                'type': schema.get('type', 'string'),
                'required': param.get('required', False),
                'description': param.get('description', ''),
            }
            params.append(param_obj)

        return params

    def _extract_request_body(self, details: Dict[str, Any]) -> Dict[str, Any]:
        """提取请求体结构

        Args:
            details: 接口详情字典

        Returns:
            请求体结构字典
        """
        body = details.get('requestBody', {})
        if not isinstance(body, dict):
            return {}

        content = body.get('content', {})
        if not isinstance(content, dict):
            return {}

        for content_type, schema_obj in content.items():
            if 'application/json' in content_type:
                if isinstance(schema_obj, dict):
                    return schema_obj.get('schema', {})
                return {}
        return {}

    def _extract_responses(self, details: Dict[str, Any]) -> Dict[str, Any]:
        """提取响应结构

        Args:
            details: 接口详情字典

        Returns:
            响应结构字典，key 为状态码
        """
        responses: Dict[str, Any] = {}
        response_dict = details.get('responses', {})

        if not isinstance(response_dict, dict):
            return responses

        for status, response in response_dict.items():
            if not isinstance(response, dict):
                continue

            content = response.get('content', {})
            if not isinstance(content, dict):
                continue

            for content_type, schema_obj in content.items():
                if 'application/json' in content_type:
                    if isinstance(schema_obj, dict):
                        responses[status] = schema_obj.get('schema', {})
                    else:
                        responses[status] = {}
                    break

        return responses
