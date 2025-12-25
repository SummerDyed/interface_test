"""
LLM 客户端单元测试
"""

import pytest
from unittest.mock import Mock, patch, MagicMock
from src.llm_client import LLMClient


class TestLLMClient:
    """LLMClient 单元测试类"""

    def test_init_with_minimax_provider(self):
        """测试使用 MiniMax 提供商初始化"""
        config = {
            'provider': 'minimax',
            'model': 'abab6.5-chat',
            'api_key': 'test-api-key'
        }

        client = LLMClient(config)

        assert client.provider == 'minimax'
        assert client.model == 'abab6.5-chat'

    def test_init_with_default_values(self):
        """测试使用默认值初始化"""
        config = {}

        client = LLMClient(config)

        assert client.provider == 'minimax'
        assert client.model == 'abab6.5-chat'
        assert client.client.api_key == ''

    @patch('src.llm_client.OpenAI')
    def test_chat_returns_content(self, mock_openai):
        """测试聊天请求返回内容"""
        # Setup mock
        mock_response = Mock()
        mock_response.choices = [Mock()]
        mock_response.choices[0].message.content = "测试回复"
        mock_openai.return_value.chat.completions.create.return_value = mock_response

        config = {'api_key': 'test-key'}
        client = LLMClient(config)

        messages = [
            {"role": "system", "content": "你是一个助手"},
            {"role": "user", "content": "你好"}
        ]

        result = client.chat(messages)

        assert result == "测试回复"
        mock_openai.return_value.chat.completions.create.assert_called_once()

    @patch('src.llm_client.OpenAI')
    def test_chat_with_custom_temperature(self, mock_openai):
        """测试使用自定义温度参数"""
        mock_response = Mock()
        mock_response.choices = [Mock()]
        mock_response.choices[0].message.content = "回复"
        mock_openai.return_value.chat.completions.create.return_value = mock_response

        config = {'api_key': 'test-key'}
        client = LLMClient(config)

        messages = [{"role": "user", "content": "test"}]

        client.chat(messages, temperature=0.1)

        call_kwargs = mock_openai.return_value.chat.completions.create.call_args.kwargs
        assert call_kwargs['temperature'] == 0.1

    @patch('src.llm_client.OpenAI')
    def test_chat_empty_content(self, mock_openai):
        """测试空内容处理"""
        mock_response = Mock()
        mock_response.choices = [Mock()]
        mock_response.choices[0].message.content = ""
        mock_openai.return_value.chat.completions.create.return_value = mock_response

        config = {'api_key': 'test-key'}
        client = LLMClient(config)

        result = client.chat([{"role": "user", "content": "test"}])

        assert result == ""

    @patch('src.llm_client.OpenAI')
    def test_structured_output_with_json_block(self, mock_openai):
        """测试从 JSON 代码块中提取结构化输出"""
        json_content = '{"key": "value", "list": [1, 2, 3]}'
        mock_response = Mock()
        mock_response.choices = [Mock()]
        mock_response.choices[0].message.content = f"```json\n{json_content}\n```"
        mock_openai.return_value.chat.completions.create.return_value = mock_response

        config = {'api_key': 'test-key'}
        client = LLMClient(config)

        result = client.structured_output("系统提示", "用户提示")

        assert result == {"key": "value", "list": [1, 2, 3]}

    @patch('src.llm_client.OpenAI')
    def test_structured_output_with_plain_json(self, mock_openai):
        """测试从纯文本中提取 JSON"""
        json_content = '{"key": "value"}'
        mock_response = Mock()
        mock_response.choices = [Mock()]
        mock_response.choices[0].message.content = json_content
        mock_openai.return_value.chat.completions.create.return_value = mock_response

        config = {'api_key': 'test-key'}
        client = LLMClient(config)

        result = client.structured_output("系统提示", "用户提示")

        assert result == {"key": "value"}

    @patch('src.llm_client.OpenAI')
    def test_extract_json_from_json_block(self, mock_openai):
        """测试从 markdown 代码块提取 JSON"""
        json_content = '{"test": true}'
        mock_response = Mock()
        mock_response.choices = [Mock()]
        mock_response.choices[0].message.content = f"```json\n{json_content}\n```"
        mock_openai.return_value.chat.completions.create.return_value = mock_response

        config = {'api_key': 'test-key'}
        client = LLMClient(config)

        result = client.structured_output("system", "user")

        assert result == {"test": True}

    @patch('src.llm_client.OpenAI')
    def test_extract_json_from_code_block_without_lang(self, mock_openai):
        """测试从无语言标识的代码块提取 JSON"""
        json_content = '{"test": true}'
        mock_response = Mock()
        mock_response.choices = [Mock()]
        mock_response.choices[0].message.content = f"```\n{json_content}\n```"
        mock_openai.return_value.chat.completions.create.return_value = mock_response

        config = {'api_key': 'test-key'}
        client = LLMClient(config)

        result = client.structured_output("system", "user")

        assert result == {"test": True}

    @patch('src.llm_client.OpenAI')
    def test_structured_output_with_array(self, mock_openai):
        """测试返回数组格式"""
        array_content = '[{"id": 1}, {"id": 2}]'
        mock_response = Mock()
        mock_response.choices = [Mock()]
        mock_response.choices[0].message.content = f"```json\n{array_content}\n```"
        mock_openai.return_value.chat.completions.create.return_value = mock_response

        config = {'api_key': 'test-key'}
        client = LLMClient(config)

        result = client.structured_output("system", "user")

        assert result == [{"id": 1}, {"id": 2}]

    @patch('src.llm_client.OpenAI')
    def test_structured_output_message_format(self, mock_openai):
        """测试结构化输出的消息格式"""
        mock_response = Mock()
        mock_response.choices = [Mock()]
        mock_response.choices[0].message.content = '{"result": "ok"}'
        mock_openai.return_value.chat.completions.create.return_value = mock_response

        config = {'api_key': 'test-key'}
        client = LLMClient(config)

        client.structured_output("system prompt", "user prompt", "json")

        call_args = mock_openai.return_value.chat.completions.create.call_args
        messages = call_args.kwargs['messages']

        assert len(messages) == 2
        assert messages[0]['role'] == 'system'
        assert 'system prompt' in messages[0]['content']
        assert messages[1]['role'] == 'user'
        assert 'user prompt' in messages[1]['content']
        assert 'JSON' in messages[1]['content']

    @patch('src.llm_client.OpenAI')
    def test_minimax_base_url(self, mock_openai):
        """测试 MiniMax API base_url 设置"""
        config = {
            'provider': 'minimax',
            'api_key': 'test-key'
        }

        LLMClient(config)

        mock_openai.assert_called_once_with(
            api_key='test-key',
            base_url='https://api.minimax.chat/v1'
        )


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
