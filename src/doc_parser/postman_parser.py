"""
Postman Collection 解析器模块

支持解析 Postman Collection v2.1 格式的接口文档。
"""

import json
from pathlib import Path
from typing import Any, Dict, List, Optional


class PostmanParser:
    """Postman Collection v2.1 解析器

    用于解析 Postman Collection 格式的接口文档。

    Examples:
        >>> parser = PostmanParser()
        >>> parser.supports(Path("collection.json"))
        True
        >>> interfaces = parser.parse(Path("collection.json"))
    """

    SUPPORTED_EXTENSIONS = ['.json']
    METHOD_MAP = {
        'GET': 'get',
        'POST': 'post',
        'PUT': 'put',
        'DELETE': 'delete',
        'PATCH': 'patch',
        'HEAD': 'head',
        'OPTIONS': 'options',
    }

    def supports(self, file_path: Path) -> bool:
        """检查是否支持该文件

        Args:
            file_path: 要检查的文件路径

        Returns:
            如果是支持的扩展名返回 True
        """
        return file_path.suffix.lower() in self.SUPPORTED_EXTENSIONS

    def parse(self, file_path: Path) -> List[Dict[str, Any]]:
        """解析 Postman Collection 文档

        Args:
            file_path: Postman Collection 文件路径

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
            with open(file_path, 'r', encoding='utf-8') as f:
                collection = json.load(f)
        except json.JSONDecodeError as e:
            raise ValueError(f"JSON 解析错误: {e}") from e

        if not self._is_postman_collection(collection):
            raise ValueError("不是有效的 Postman Collection 格式")

        interfaces = self._parse_items(
            collection.get('item', []),
            collection.get('info', {}),
        )

        return interfaces

    def _is_postman_collection(self, collection: Dict[str, Any]) -> bool:
        """检查是否是 Postman Collection 格式

        Args:
            collection: 要检查的字典

        Returns:
            如果是 Postman Collection 格式返回 True
        """
        return 'item' in collection and 'info' in collection

    def _parse_items(
        self,
        items: List[Dict[str, Any]],
        info: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        """递归解析 items

        Args:
            items: items 列表
            info: 集合信息

        Returns:
            接口信息字典列表
        """
        interfaces: List[Dict[str, Any]] = []

        for item in items:
            if not isinstance(item, dict):
                continue

            # 如果有 request，则是终端接口
            if 'request' in item:
                # 优先使用 item 的 name，其次使用 request 的 name
                item_name = item.get('name', item.get('request', {}).get('name', ''))
                interface = self._parse_request(
                    item.get('request', {}), info, item_name
                )
                if interface:
                    interfaces.append(interface)

            # 递归处理子文件夹
            if 'item' in item:
                child_interfaces = self._parse_items(item['item'], info)
                interfaces.extend(child_interfaces)

        return interfaces

    def _parse_request(
        self, request: Dict[str, Any], info: Dict[str, Any], item_name: str = ""
    ) -> Optional[Dict[str, Any]]:
        """解析单个请求

        Args:
            request: 请求字典
            info: 集合信息

        Returns:
            接口信息字典，如果没有有效的 URL 则返回 None
        """
        url = request.get('url', {})
        if isinstance(url, dict):
            raw_url = url.get('raw', '')
            path = self._parse_path_from_url(raw_url)
        elif isinstance(url, str):
            path = self._parse_path_from_url(url)
        else:
            path = ''

        if not path:
            return None

        method = request.get('method', 'GET').upper()
        if method not in self.METHOD_MAP:
            method = 'GET'

        header_dict = request.get('header', [])
        if isinstance(header_dict, list):
            headers = {
                h.get('key', ''): h.get('value', '')
                for h in header_dict
                if isinstance(h, dict) and h.get('key')
            }
        else:
            headers = {}

        body = request.get('body', {})
        body_schema = self._parse_body(body)

        return {
            'endpoint_path': path,
            'http_method': method,
            'endpoint_summary': item_name or request.get('name', ''),
            'endpoint_description': '',
            'request_parameters': self._parse_url_params(url),
            'request_body_schema': body_schema,
            'response_schemas': {},
            'tags': [info.get('name', 'Postman Collection')],
            'document_format': 'postman',
            'api_version': info.get('schema', '').split('/')[-1] or '2.1.0',
        }

    def _parse_path_from_url(self, url: str) -> str:
        """从 URL 中提取路径

        Args:
            url: 完整 URL

        Returns:
            路径部分
        """
        if not url:
            return ''

        # 移除协议和域名
        if '://' in url:
            parts = url.split('://', 1)
            if len(parts) > 1:
                url = parts[1]

        # 移除域名部分
        if '/' in url:
            index = url.find('/')
            if index != -1:
                url = url[index:]

        return url.split('?')[0] if url else ''

    def _parse_url_params(self, url: Any) -> List[Dict[str, Any]]:
        """解析 URL 参数

        Args:
            url: URL 字典或字符串

        Returns:
            参数列表
        """
        params: List[Dict[str, Any]] = []

        if not isinstance(url, dict):
            return params

        query = url.get('query', [])
        if not isinstance(query, list):
            return params

        for param in query:
            if not isinstance(param, dict):
                continue

            params.append({
                'name': param.get('key', ''),
                'in': 'query',
                'type': 'string',
                'required': param.get('disabled', False) is False,
                'description': param.get('description', ''),
            })

        return params

    def _parse_body(self, body: Dict[str, Any]) -> Dict[str, Any]:
        """解析请求体

        Args:
            body: 请求体字典

        Returns:
            请求体结构字典
        """
        if not isinstance(body, dict):
            return {}

        mode = body.get('mode', '')

        if mode == 'raw':
            raw = body.get('raw', '')
            if isinstance(raw, str):
                content_type = self._get_content_type(body)
                if 'json' in content_type.lower():
                    try:
                        return json.loads(raw)
                    except json.JSONDecodeError:
                        return {'raw': raw}
            return {'raw': raw}

        if mode == 'formdata':
            form = body.get('formdata', [])
            if isinstance(form, list):
                form_dict = {}
                for item in form:
                    if isinstance(item, dict) and item.get('key'):
                        form_dict[item['key']] = item.get('value', '')
                return form_dict

        if mode == 'urlencoded':
            urlencoded = body.get('urlencoded', [])
            if isinstance(urlencoded, list):
                urlencoded_dict = {}
                for item in urlencoded:
                    if isinstance(item, dict) and item.get('key'):
                        urlencoded_dict[item['key']] = item.get('value', '')
                return urlencoded_dict

        return {}

    def _get_content_type(self, body: Dict[str, Any]) -> str:
        """获取 Content-Type

        Args:
            body: 请求体字典

        Returns:
            Content-Type 字符串
        """
        header = body.get('options', {}).get('header', [])
        if not isinstance(header, list):
            return ''

        for h in header:
            if isinstance(h, dict):
                key = h.get('key', '')
                if key.lower() == 'content-type':
                    return h.get('value', '')
        return ''
