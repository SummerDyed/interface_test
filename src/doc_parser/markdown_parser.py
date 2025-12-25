"""
Markdown 解析器模块

支持解析 Markdown 格式的 API 文档。
"""

import re
from pathlib import Path
from typing import Any, Dict, List, Pattern


class MarkdownParser:
    """Markdown API 文档解析器

    用于解析 Markdown 格式的 API 文档，使用正则表达式提取 API 信息。

    Examples:
        >>> parser = MarkdownParser()
        >>> parser.supports(Path("api.md"))
        True
        >>> interfaces = parser.parse(Path("api.md"))
    """

    # 预编译正则表达式，提高解析性能
    _ENDPOINT_PATTERN: Pattern[str] = re.compile(
        r'(?:###\s*)?([A-Z]+)\s+(/[^\s]*)',
        re.MULTILINE,
    )
    _HEADER_PATTERN: Pattern[str] = re.compile(r'^#{1,6}\s+(.+)$', re.MULTILINE)

    def supports(self, file_path: Path) -> bool:
        """检查是否支持该文件

        Args:
            file_path: 要检查的文件路径

        Returns:
            如果是 .md 文件返回 True
        """
        return file_path.suffix.lower() == '.md'

    def parse(self, file_path: Path) -> List[Dict[str, Any]]:
        """解析 Markdown API 文档

        Args:
            file_path: Markdown 文件路径

        Returns:
            接口信息字典列表

        Raises:
            FileNotFoundError: 文件不存在
            RuntimeError: 解析过程出错
        """
        if not file_path.exists():
            raise FileNotFoundError(f"文件不存在: {file_path}")

        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                content = f.read()
        except IOError as e:
            raise RuntimeError(f"读取文件失败: {e}") from e

        return self._parse_content(content)

    def _parse_content(self, content: str) -> List[Dict[str, Any]]:
        """解析文档内容

        Args:
            content: Markdown 内容

        Returns:
            接口信息字典列表
        """
        interfaces: List[Dict[str, Any]] = []

        # 查找所有 API 定义
        matches = self._ENDPOINT_PATTERN.findall(content)

        for method, path in matches:
            if method not in self._get_supported_methods():
                continue

            interface = self._create_interface(content, method, path)
            interfaces.append(interface)

        return interfaces

    def _get_supported_methods(self) -> set:
        """获取支持的 HTTP 方法

        Returns:
            HTTP 方法集合
        """
        return {'GET', 'POST', 'PUT', 'DELETE', 'PATCH', 'OPTIONS', 'HEAD'}

    def _create_interface(
        self, content: str, method: str, path: str
    ) -> Dict[str, Any]:
        """创建接口信息字典

        Args:
            content: 文档内容
            method: HTTP 方法
            path: 接口路径

        Returns:
            接口信息字典
        """
        summary = self._extract_summary(content, path)

        return {
            'endpoint_path': path,
            'http_method': method,
            'endpoint_summary': summary,
            'endpoint_description': self._extract_description(content, path),
            'request_parameters': [],
            'request_body_schema': {},
            'response_schemas': {},
            'tags': self._extract_tags(content),
            'document_format': 'markdown',
            'api_version': '1.0.0',
        }

    def _extract_summary(self, content: str, path: str) -> str:
        """提取 API 摘要

        查找路径后面的描述性文本作为摘要。

        Args:
            content: 文档内容
            path: 接口路径

        Returns:
            API 摘要字符串
        """
        # 查找路径在内容中的位置
        pattern = rf'{re.escape(path)}[^\n]*\n(.*?)(?=\n###|\n##|\Z)'
        match = re.search(pattern, content, re.DOTALL)

        if not match:
            return ''

        summary_block = match.group(1).strip()
        lines = summary_block.split('\n')

        for line in lines:
            line = line.strip().lstrip('-*#')
            if line and not line.startswith('**') and not line.startswith('|'):
                return line[:100].strip()

        return ''

    def _extract_description(self, content: str, path: str) -> str:
        """提取 API 描述

        查找路径后面的多行描述文本。

        Args:
            content: 文档内容
            path: 接口路径

        Returns:
            API 描述字符串
        """
        pattern = rf'{re.escape(path)}[^\n]*\n(.*?)(?=\n###|\n##|\Z)'
        match = re.search(pattern, content, re.DOTALL)

        if not match:
            return ''

        summary_block = match.group(1).strip()
        lines = summary_block.split('\n')

        descriptions = []
        for line in lines:
            line = line.strip()
            line = line.lstrip('-*#')
            if line and not line.startswith('**') and not line.startswith('|'):
                descriptions.append(line)

        return '\n'.join(descriptions)[:500]

    def _extract_tags(self, content: str) -> List[str]:
        """提取文档标签

        查找文档中的标题作为标签。

        Args:
            content: 文档内容

        Returns:
            标签列表
        """
        tags: List[str] = []

        headers = self._HEADER_PATTERN.findall(content)
        for header in headers[:3]:
            header = header.strip()
            if header and len(header) < 50:
                tags.append(header)

        return tags
