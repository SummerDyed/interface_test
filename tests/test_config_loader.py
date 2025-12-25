"""配置加载器单元测试"""

import os
import tempfile
from pathlib import Path
from typing import Any, Dict

import pytest

from src.config_loader import ConfigLoader


class TestConfigLoader:
    """ConfigLoader 测试类"""

    def test_load_valid_config(self) -> None:
        """测试加载有效配置文件"""
        config_content = """
llm:
  provider: minimax
  model: abab6.5-chat
test:
  retry:
    max_attempts: 3
"""
        with tempfile.NamedTemporaryFile(
            mode='w', suffix='.yaml', delete=False
        ) as f:
            f.write(config_content)
            f.flush()
            loader = ConfigLoader(f.name)
            config = loader.load()

        assert config['llm']['provider'] == 'minimax'
        assert config['llm']['model'] == 'abab6.5-chat'
        assert config['test']['retry']['max_attempts'] == 3

        os.unlink(f.name)

    def test_env_var_replacement(self) -> None:
        """测试环境变量替换"""
        os.environ['TEST_API_KEY'] = 'secret123'

        config_content = """
llm:
  api_key: "${TEST_API_KEY}"
"""
        with tempfile.NamedTemporaryFile(
            mode='w', suffix='.yaml', delete=False
        ) as f:
            f.write(config_content)
            f.flush()
            loader = ConfigLoader(f.name)
            config = loader.load()

        assert config['llm']['api_key'] == 'secret123'

        del os.environ['TEST_API_KEY']
        os.unlink(f.name)

    def test_missing_env_var_returns_empty(self) -> None:
        """测试缺失的环境变量返回空字符串"""
        config_content = """
llm:
  api_key: "${MISSING_VAR}"
"""
        with tempfile.NamedTemporaryFile(
            mode='w', suffix='.yaml', delete=False
        ) as f:
            f.write(config_content)
            f.flush()
            loader = ConfigLoader(f.name)
            config = loader.load()

        assert config['llm']['api_key'] == ''

        os.unlink(f.name)

    def test_get_simple_key(self) -> None:
        """测试获取简单配置键"""
        config_content = """
llm:
  provider: minimax
"""
        with tempfile.NamedTemporaryFile(
            mode='w', suffix='.yaml', delete=False
        ) as f:
            f.write(config_content)
            f.flush()
            loader = ConfigLoader(f.name)
            loader.load()

        assert loader.get('llm.provider') == 'minimax'

        os.unlink(f.name)

    def test_get_nested_key(self) -> None:
        """测试获取嵌套配置键"""
        config_content = """
test:
  retry:
    max_attempts: 3
    quality_threshold: 0.9
"""
        with tempfile.NamedTemporaryFile(
            mode='w', suffix='.yaml', delete=False
        ) as f:
            f.write(config_content)
            f.flush()
            loader = ConfigLoader(f.name)
            loader.load()

        assert loader.get('test.retry.max_attempts') == 3
        assert loader.get('test.retry.quality_threshold') == 0.9

        os.unlink(f.name)

    def test_get_with_default(self) -> None:
        """测试获取不存在的配置时返回默认值"""
        config_content = """
llm:
  provider: minimax
"""
        with tempfile.NamedTemporaryFile(
            mode='w', suffix='.yaml', delete=False
        ) as f:
            f.write(config_content)
            f.flush()
            loader = ConfigLoader(f.name)
            loader.load()

        assert loader.get('nonexistent.key', 'default') == 'default'
        assert loader.get('llm.nonexistent', 'fallback') == 'fallback'

        os.unlink(f.name)

    def test_get_returns_none_for_missing(self) -> None:
        """测试获取不存在的配置返回 None"""
        config_content = """
llm:
  provider: minimax
"""
        with tempfile.NamedTemporaryFile(
            mode='w', suffix='.yaml', delete=False
        ) as f:
            f.write(config_content)
            f.flush()
            loader = ConfigLoader(f.name)
            loader.load()

        assert loader.get('nonexistent.key') is None

        os.unlink(f.name)

    def test_file_not_found_error(self) -> None:
        """测试配置文件不存在时抛出 FileNotFoundError"""
        loader = ConfigLoader('/nonexistent/path/config.yaml')

        with pytest.raises(FileNotFoundError) as exc_info:
            loader.load()

        assert '配置文件不存在' in str(exc_info.value)

    def test_llm_config_property(self) -> None:
        """测试 LLM 配置属性访问"""
        config_content = """
llm:
  provider: openai
  model: gpt-4
  api_key: "${API_KEY}"
"""
        with tempfile.NamedTemporaryFile(
            mode='w', suffix='.yaml', delete=False
        ) as f:
            f.write(config_content)
            f.flush()
            loader = ConfigLoader(f.name)
            loader.load()

        llm_config = loader.llm_config
        assert llm_config['provider'] == 'openai'
        assert llm_config['model'] == 'gpt-4'

        os.unlink(f.name)

    def test_auth_config_property(self) -> None:
        """测试认证配置属性访问"""
        config_content = """
auth:
  default_token: "${TOKEN}"
  token_header: "Authorization"
  token_prefix: "Bearer "
"""
        with tempfile.NamedTemporaryFile(
            mode='w', suffix='.yaml', delete=False
        ) as f:
            f.write(config_content)
            f.flush()
            loader = ConfigLoader(f.name)
            loader.load()

        auth_config = loader.auth_config
        assert auth_config['token_header'] == 'Authorization'
        assert auth_config['token_prefix'] == 'Bearer '

        os.unlink(f.name)

    def test_test_config_property(self) -> None:
        """测试测试配置属性访问"""
        config_content = """
test:
  retry:
    max_attempts: 5
    quality_threshold: 0.85
"""
        with tempfile.NamedTemporaryFile(
            mode='w', suffix='.yaml', delete=False
        ) as f:
            f.write(config_content)
            f.flush()
            loader = ConfigLoader(f.name)
            loader.load()

        test_config = loader.test_config
        assert test_config['retry']['max_attempts'] == 5

        os.unlink(f.name)

    def test_scheduler_config_property(self) -> None:
        """测试调度器配置属性访问"""
        config_content = """
scheduler:
  enabled: true
  timezone: "Asia/Shanghai"
  schedule: "0 2 * * *"
"""
        with tempfile.NamedTemporaryFile(
            mode='w', suffix='.yaml', delete=False
        ) as f:
            f.write(config_content)
            f.flush()
            loader = ConfigLoader(f.name)
            loader.load()

        scheduler_config = loader.scheduler_config
        assert scheduler_config['enabled'] is True
        assert scheduler_config['timezone'] == 'Asia/Shanghai'

        os.unlink(f.name)

    def test_env_var_in_nested_config(self) -> None:
        """测试嵌套配置中的环境变量替换"""
        os.environ['TEST_TOKEN'] = 'mytoken'

        config_content = """
auth:
  default_token: "${TEST_TOKEN}"
  token_header: "X-Custom-Header"
test:
  retry:
    max_attempts: ${RETRY_COUNT}
"""
        with tempfile.NamedTemporaryFile(
            mode='w', suffix='.yaml', delete=False
        ) as f:
            f.write(config_content)
            f.flush()
            loader = ConfigLoader(f.name)
            loader.load()

        assert loader.get('auth.default_token') == 'mytoken'
        # RETRY_COUNT 未设置，返回空字符串
        assert loader.get('test.retry.max_attempts') == ''

        del os.environ['TEST_TOKEN']
        os.unlink(f.name)

    def test_list_config_with_env_vars(self) -> None:
        """测试列表配置中的环境变量替换"""
        os.environ['ENTRY_PATH'] = '/custom/path'

        config_content = """
entry:
  default: "${ENTRY_PATH}"
  allowed:
    - api_documents
    - cleaned_data
"""
        with tempfile.NamedTemporaryFile(
            mode='w', suffix='.yaml', delete=False
        ) as f:
            f.write(config_content)
            f.flush()
            loader = ConfigLoader(f.name)
            loader.load()

        entry_config = loader.entry_config
        assert entry_config['default'] == '/custom/path'
        assert 'api_documents' in entry_config['allowed']
        assert 'cleaned_data' in entry_config['allowed']

        del os.environ['ENTRY_PATH']
        os.unlink(f.name)
