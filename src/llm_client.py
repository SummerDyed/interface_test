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
        temperature: float = 0.7,
        max_tokens: int = 2048
    ) -> str:
        """发送聊天请求

        Args:
            messages: 消息列表，每条消息包含 role 和 content
            temperature: 温度参数，控制输出随机性
            max_tokens: 最大生成token数

        Returns:
            模型返回的文本内容
        """
        response: ChatCompletion = self.client.chat.completions.create(
            model=self.model,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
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

        # 尝试解析 JSON，如果失败则尝试修复
        try:
            result = json.loads(content)
            if isinstance(result, dict):
                return result
            elif isinstance(result, list):
                # 如果返回的是数组，尝试找第一个包含所需字段的对象
                for item in result:
                    if isinstance(item, dict) and 'quality_score' in item:
                        return item
                raise json.JSONDecodeError("No dict with quality_score found", content, 0)
            else:
                raise json.JSONDecodeError("Expected dict or list", content, 0)
        except json.JSONDecodeError:
            # 尝试找到有效的 JSON 对象部分
            try:
                # 尝试找到 {...} 部分
                for match in re.finditer(r'\{[^{}]*\}', content, re.DOTALL):
                    candidate = match.group()
                    try:
                        result = json.loads(candidate)
                        if isinstance(result, dict) and 'quality_score' in result:
                            return result
                    except json.JSONDecodeError:
                        continue
            except:
                pass
            # 重新抛出原始错误
            raise

    def _extract_json(self, content: str) -> str:
        """从模型返回内容中提取 JSON

        支持从 markdown 代码块或纯文本中提取 JSON 对象或数组。
        优先提取对象，其次是数组。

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

        # 优先尝试找到JSON对象 {...}
        obj_match = self._find_matching_bracket(content, '{', '}')
        if obj_match:
            obj_start = content.find(obj_match)
            # 找到数组开始位置，看哪个先出现
            arr_match = self._find_matching_bracket(content, '[', ']')
            if arr_match:
                arr_start = content.find(arr_match)
                if obj_start < arr_start:
                    return obj_match.strip()
                else:
                    return arr_match.strip()
            else:
                return obj_match.strip()

        # 如果没有对象，尝试找到JSON数组 [...]
        if arr_match:
            return arr_match.strip()

        # 直接返回整个内容
        return content.strip()

    def _find_matching_bracket(self, text: str, open_char: str, close_char: str) -> str:
        """找到匹配的括号内容

        优先返回最外层的匹配括号。

        Args:
            text: 要搜索的文本
            open_char: opening bracket
            close_char: closing bracket

        Returns:
            匹配到的内容，或空字符串
        """
        # 找到所有开括号的位置
        candidates = []
        i = 0
        while i < len(text):
            if text[i] == open_char:
                depth = 0
                in_string = False
                string_char = None
                j = i
                max_iter = len(text)  # 防止无限循环

                while j < len(text) and max_iter > 0:
                    max_iter -= 1
                    char = text[j]

                    if in_string:
                        if char == '\\' and j + 1 < len(text):
                            j += 2
                            continue
                        if char == string_char:
                            in_string = False
                            string_char = None
                    else:
                        if char in ['"', "'"]:
                            in_string = True
                            string_char = char
                        elif char == open_char:
                            depth += 1
                        elif char == close_char:
                            depth -= 1
                            if depth == 0:
                                candidates.append((i, j))
                                break
                    j += 1
            i += 1

        if not candidates:
            return ""

        # 返回最外层的匹配（按长度排序，取最长的）
        candidates.sort(key=lambda x: x[1] - x[0])
        start, end = candidates[-1]

        return text[start:end+1]
