"""
LLM 客户端模块

封装与大语言模型 API 的通信，支持 MiniMax OpenAI 兼容接口。
"""

import json
import re
from typing import Any, Dict, List, Optional
from openai import OpenAI
from openai.types.chat import ChatCompletion


class LLMClient:
    """LLM 客户端

    用于与大语言模型 API 通信，提供聊天请求和结构化输出功能。

    Attributes:
        client: OpenAI 兼容客户端实例
        provider: LLM 提供商名称
        model: 模型名称
    """

    def __init__(self, config: Dict[str, Any]) -> None:
        """初始化 LLM 客户端

        Args:
            config: 配置字典，包含 provider、model、api_key 等配置项
        """
        self.provider = config.get('provider', 'minimax')
        self.model = config.get('model', 'abab6.5-chat')
        api_key = config.get('api_key', '')

        if self.provider == 'minimax':
            base_url = "https://api.minimax.chat/v1"
        else:
            base_url = None

        self.client = OpenAI(
            api_key=api_key,
            base_url=base_url
        )

    def chat(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.7
    ) -> str:
        """发送聊天请求

        Args:
            messages: 消息列表，每条消息包含 role 和 content
            temperature: 温度参数，控制输出随机性

        Returns:
            模型返回的文本内容
        """
        response: ChatCompletion = self.client.chat.completions.create(
            model=self.model,
            messages=messages,
            temperature=temperature,
        )
        return response.choices[0].message.content or ""

    def structured_output(
        self,
        system_prompt: str,
        user_prompt: str,
        output_format: str = "json"
    ) -> Dict[str, Any]:
        """获取结构化 JSON 输出

        Args:
            system_prompt: 系统提示词
            user_prompt: 用户提示词
            output_format: 输出格式说明

        Returns:
            解析后的 JSON 数据字典
        """
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": f"{user_prompt}\n\n请以 JSON 格式输出：{output_format}"},
        ]

        content = self.chat(messages)

        # 提取 JSON 内容
        content = self._extract_json(content)

        # 解析 JSON
        return json.loads(content)

    def _extract_json(self, content: str) -> str:
        """从模型返回内容中提取 JSON

        支持从 markdown 代码块或纯文本中提取 JSON。

        Args:
            content: 模型返回的原始内容

        Returns:
            提取的 JSON 字符串
        """
        # 尝试从 ```json 代码块中提取
        json_block_match = re.search(
            r'```json\s*\n(.+?)\n```',
            content,
            re.DOTALL
        )
        if json_block_match:
            return json_block_match.group(1).strip()

        # 尝试从 ``` 代码块中提取
        code_block_match = re.search(
            r'```\s*\n(.+?)\n```',
            content,
            re.DOTALL
        )
        if code_block_match:
            return code_block_match.group(1).strip()

        # 尝试直接解析整个内容
        content = content.strip()

        # 移除可能的前后缀文本
        content = re.sub(r'^[\s\S]*?\{', '{', content)
        content = re.sub(r'\}[\s\S]*$', '}', content)

        return content
