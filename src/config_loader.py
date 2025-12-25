"""
配置加载器模块

支持 YAML 格式配置文件解析和环境变量 ${VAR} 替换。
"""

import os
from pathlib import Path
from typing import Any, Dict, Optional


class ConfigLoader:
    """配置加载器

    用于加载和解析 config.yaml 配置文件，支持环境变量替换。

    Attributes:
        config_path: 配置文件路径
        _config: 已加载的配置字典
    """

    def __init__(self, config_path: str = "config.yaml") -> None:
        """初始化配置加载器

        Args:
            config_path: 配置文件路径，默认为 config.yaml
        """
        self.config_path = Path(config_path)
        self._config: Dict[str, Any] = {}

    def load(self) -> Dict[str, Any]:
        """加载配置文件

        读取并解析 YAML 配置文件，同时处理环境变量替换。

        Returns:
            解析后的配置字典

        Raises:
            FileNotFoundError: 配置文件不存在
            ValueError: 配置文件格式错误
        """
        if not self.config_path.exists():
            raise FileNotFoundError(f"配置文件不存在: {self.config_path}")

        try:
            with open(self.config_path, 'r', encoding='utf-8') as f:
                self._config = yaml.safe_load(f)
        except yaml.YAMLError as e:
            raise ValueError(f"配置文件解析错误: {e}")

        # 处理环境变量替换
        self._config = self._resolve_env_vars(self._config)

        return self._config

    def _resolve_env_vars(self, obj: Any) -> Any:
        """递归解析环境变量

        遍历配置对象，将 ${VAR} 格式的字符串替换为环境变量值。

        Args:
            obj: 要处理的对象（dict、list 或其他类型）

        Returns:
            处理后的对象
        """
        if isinstance(obj, dict):
            return {k: self._resolve_env_vars(v) for k, v in obj.items()}
        elif isinstance(obj, list):
            return [self._resolve_env_vars(item) for item in obj]
        elif isinstance(obj, str) and obj.startswith("${") and obj.endswith("}"):
            env_key = obj[2:-1]
            return os.getenv(env_key, "")
        return obj

    def get(self, key: str, default: Any = None) -> Any:
        """获取配置值

        支持点号分隔的路径访问配置值。

        Args:
            key: 配置路径，支持点号分隔，如 "llm.provider"
            default: 当配置不存在时返回的默认值

        Returns:
            配置值或默认值

        Examples:
            >>> loader.get("llm.provider")
            'minimax'
            >>> loader.get("test.retry.max_attempts", 0)
            3
            >>> loader.get("nonexistent.key", "default")
            'default'
        """
        keys = key.split('.')
        value = self._config
        for k in keys:
            if isinstance(value, dict):
                value = value.get(k)
                if value is None:
                    return default
            else:
                return default
        return value if value is not None else default

    @property
    def llm_config(self) -> Dict[str, Any]:
        """获取 LLM 配置

        Returns:
            LLM 配置字典，包含 provider、model、api_key 等
        """
        return self._config.get('llm', {})

    @property
    def auth_config(self) -> Dict[str, Any]:
        """获取认证配置

        Returns:
            认证配置字典，包含 default_token、token_header、token_prefix 等
        """
        return self._config.get('auth', {})

    @property
    def test_config(self) -> Dict[str, Any]:
        """获取测试配置

        Returns:
            测试配置字典，包含 retry、质量门禁等配置
        """
        return self._config.get('test', {})

    @property
    def scheduler_config(self) -> Dict[str, Any]:
        """获取调度器配置

        Returns:
            调度器配置字典，包含 enabled、timezone、schedule 等配置
        """
        return self._config.get('scheduler', {})

    @property
    def entry_config(self) -> Dict[str, Any]:
        """获取执行入口配置

        Returns:
            执行入口配置字典，包含 default 和 allowed 配置
        """
        return self._config.get('entry', {})


# 导入放在文件末尾避免循环依赖
import yaml
