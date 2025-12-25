"""
解析器基类和工厂模块

定义了解析器的抽象接口和解析器工厂，用于管理不同格式的解析器。
"""

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Dict, List, Optional


class BaseParser(ABC):
    """解析器基类

    所有文档解析器都需要继承此类并实现抽象方法。

    Attributes:
        supported_extensions: 支持的文件扩展名列表
    """

    @abstractmethod
    def parse(self, file_path: Path) -> List[Dict[str, Any]]:
        """解析文件，返回接口信息列表

        Args:
            file_path: 要解析的文件路径

        Returns:
            接口信息字典列表，每个字典包含:
                - endpoint_path: 接口路径
                - http_method: HTTP 方法
                - endpoint_summary: 接口摘要
                - endpoint_description: 接口描述
                - request_parameters: 请求参数
                - request_body_schema: 请求体结构
                - response_schemas: 响应结构
                - tags: 标签
                - document_format: 文档格式
                - api_version: API 版本

        Raises:
            FileNotFoundError: 文件不存在
            ValueError: 文件格式不支持
            RuntimeError: 解析过程出错
        """
        pass

    @abstractmethod
    def supports(self, file_path: Path) -> bool:
        """检查是否支持该文件

        Args:
            file_path: 要检查的文件路径

        Returns:
            如果支持返回 True，否则返回 False
        """
        pass


class ParserFactory:
    """解析器工厂

    用于管理解析器的注册和获取，根据文件自动选择合适的解析器。

    Examples:
        >>> factory = ParserFactory()
        >>> factory.register_parser(OpenAPIParser())
        >>> factory.register_parser(PostmanParser())
        >>> factory.register_parser(MarkdownParser())
        >>> interfaces = factory.parse_file(Path("api.yaml"))
    """

    def __init__(self) -> None:
        """初始化解析器工厂"""
        self._parsers: List[BaseParser] = []

    def register_parser(self, parser: BaseParser) -> None:
        """注册解析器

        Args:
            parser: 要注册的解析器实例
        """
        self._parsers.append(parser)

    def get_parser(self, file_path: Path) -> Optional[BaseParser]:
        """获取适用的解析器

        遍历已注册的解析器，返回第一个支持该文件的解析器。

        Args:
            file_path: 要解析的文件路径

        Returns:
            适用的解析器实例，如果不存在返回 None
        """
        for parser in self._parsers:
            if parser.supports(file_path):
                return parser
        return None

    def parse_file(self, file_path: Path) -> List[Dict[str, Any]]:
        """解析单个文件

        Args:
            file_path: 要解析的文件路径

        Returns:
            接口信息字典列表

        Raises:
            ValueError: 没有找到支持该文件格式的解析器
            FileNotFoundError: 文件不存在
        """
        parser = self.get_parser(file_path)
        if parser is None:
            raise ValueError(f"不支持的文件格式: {file_path}")
        return parser.parse(file_path)

    def parse_directory(self, directory: Path) -> List[Dict[str, Any]]:
        """解析目录下所有支持的文件

        递归遍历目录下的所有文件，解析支持的文件格式。
        解析失败的文件会记录错误但不会中断整体处理。

        Args:
            directory: 要解析的目录路径

        Returns:
            所有解析出的接口信息列表

        Raises:
            NotADirectoryError: 目录路径不存在
        """
        if not directory.exists():
            raise NotADirectoryError(f"目录不存在: {directory}")

        if not directory.is_dir():
            raise NotADirectoryError(f"路径不是目录: {directory}")

        results: List[Dict[str, Any]] = []

        for file_path in directory.rglob("*"):
            if file_path.is_file():
                try:
                    interfaces = self.parse_file(file_path)
                    results.extend(interfaces)
                except Exception as e:
                    print(f"[WARN] 解析失败 {file_path}: {e}")

        return results
