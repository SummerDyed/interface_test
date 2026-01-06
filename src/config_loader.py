"""
配置加载器模块

支持 YAML 格式配置文件解析和环境变量 ${VAR} 替换。
"""

import os
import yaml
from pathlib import Path
from typing import Any, Dict


def _resolve_env_vars(obj: Any) -> Any:
    """递归解析环境变量

    遍历配置对象，将 ${VAR} 格式的字符串替换为环境变量值。

    Args:
        obj: 要处理的对象（dict、list 或其他类型）

    Returns:
        处理后的对象
    """
    if isinstance(obj, dict):
        return {k: _resolve_env_vars(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_resolve_env_vars(item) for item in obj]
    if isinstance(obj, str) and obj.startswith("${") and obj.endswith("}"):
        env_key = obj[2:-1]
        return os.getenv(env_key, "")
    return obj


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
            raise ValueError(f"配置文件解析错误: {e}") from e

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
        if isinstance(obj, list):
            return [self._resolve_env_vars(item) for item in obj]
        if isinstance(obj, str) and obj.startswith("${") and obj.endswith("}"):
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

    @property
    def database_config(self) -> Dict[str, Any]:
        """获取数据库配置

        Returns:
            数据库配置字典，包含连接信息和事务设置
        """
        return self._config.get('database', {})

    @property
    def parameter_defaults(self) -> Dict[str, Any]:
        """获取参数默认配置

        加载并返回 config/parameters.yaml 中的参数默认配置。
        包含 global_defaults（全局通用参数）和 api_defaults（按接口配置）。

        Returns:
            参数配置字典，包含 global_defaults、api_defaults、parameter_constraints
        """
        # 尝试加载独立的参数配置文件
        params_path = Path("config/parameters.yaml")
        if params_path.exists():
            try:
                with open(params_path, 'r', encoding='utf-8') as f:
                    return yaml.safe_load(f) or {}
            except yaml.YAMLError:
                pass
        # 如果独立文件不存在，尝试从主配置中获取（向后兼容）
        return self._config.get('parameter_defaults', {})

    def get_api_default_params(self, endpoint: str) -> Dict[str, Any]:
        """获取指定接口的参数默认值

        Args:
            endpoint: API路径，如 "/api/v1/user/nurse/recommend"

        Returns:
            参数默认值字典，不存在返回空字典
        """
        param_config = self.parameter_defaults
        api_defaults = param_config.get('api_defaults', {})
        return api_defaults.get(endpoint, {})

    def get_global_default(self, param_name: str) -> Any:
        """获取全局通用参数的默认值

        Args:
            param_name: 参数名，如 "page"、"status"

        Returns:
            默认值，不存在返回 None
        """
        param_config = self.parameter_defaults
        global_defaults = param_config.get('global_defaults', {})
        for category in global_defaults.values():
            if param_name in category:
                return category[param_name]
        return None

    def get_param_constraint(self, param_name: str) -> Dict[str, Any]:
        """获取参数的约束定义

        Args:
            param_name: 参数名

        Returns:
            约束定义字典，包含 type、min、max、enum 等
        """
        param_config = self.parameter_defaults
        constraints = param_config.get('parameter_constraints', {})
        return constraints.get(param_name, {})

    def get_server_url(self, doc_path: str = '') -> str:
        """根据 API 文档路径获取对应的服务 URL

        通过目录名映射到服务，返回该服务的 URL

        Args:
            doc_path: API 文档路径，如 "api_documents/user/xxx.json"

        Returns:
            服务 URL，如果未找到映射返回空字符串
        """
        services = self._config.get('test_server', {}).get('services', {})
        mapping = self._config.get('test_server', {}).get('directory_mapping', {})

        # 如果没有配置 services，返回空
        if not services:
            return self._config.get('test_server', {}).get('url', '')

        # 从路径提取目录名
        if doc_path:
            parent_name = Path(doc_path).parent.name
            service_name = mapping.get(parent_name, mapping.get('default', ''))
        else:
            service_name = mapping.get('default', '')

        # 调试输出
        print(f"      DEBUG: doc_path={doc_path}, parent_name={parent_name}, service_name={service_name}")

        if service_name and service_name in services:
            url = services[service_name].get('url', '')
            print(f"      DEBUG: returning service URL: {url}")
            return url

        # 如果找不到映射，返回默认的test_server.url
        default_url = self._config.get('test_server', {}).get('url', '')
        print(f"      DEBUG: returning default URL: {default_url}")
        return default_url

    def get_server_token(self, doc_path: str = '') -> str:
        """根据 API 文档路径获取对应的服务 Token

        通过目录名映射到服务，返回该服务的 Token

        Args:
            doc_path: API 文档路径，如 "api_documents/user/xxx.json"

        Returns:
            服务 Token，如果未找到映射返回默认 Token
        """
        services = self._config.get('test_server', {}).get('services', {})
        mapping = self._config.get('test_server', {}).get('directory_mapping', {})

        # 从路径提取目录名
        if doc_path:
            parent_name = Path(doc_path).parent.name
            service_name = mapping.get(parent_name, mapping.get('default', ''))
        else:
            service_name = mapping.get('default', '')

        if service_name and service_name in services:
            token = services[service_name].get('token', '')
            if token:
                return token

        # 返回默认 Token
        return self.auth_config.get('default_token', '')
