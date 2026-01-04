"""
LLM 客户端模块

封装与大语言模型 API 的通信，支持 MiniMax OpenAI 兼容接口。
"""

import json
import re
from typing import Any, Dict, List, Optional
import requests

# 日志记录器
_logger = None


def _get_logger():
    """获取日志记录器"""
    global _logger
    if _logger is None:
        try:
            from src.logger import get_logger
            _logger = get_logger()
        except ImportError:
            _logger = None
    return _logger


class LLMClient:
    """LLM 客户端

    用于与大语言模型 API 通信，提供聊天请求和结构化输出功能。

    Attributes:
        provider: LLM 提供商名称
        model: 模型名称
        api_key: API 密钥
        base_url: API 基础 URL
    """

    def __init__(self, config: Any) -> None:
        """初始化 LLM 客户端

        Args:
            config: ConfigLoader 实例或配置字典，包含 provider、model、api_key 等配置项
        """
        # 提取 llm 配置（统一处理）
        if hasattr(config, 'get') and hasattr(config, '_config'):
            # ConfigLoader 对象
            llm_config = {
                'provider': config.get('llm.provider', 'minimax'),
                'model': config.get('llm.model', 'abab6.5-chat'),
                'api_key': config.get('llm.api_key', ''),
                'base_url': config.get('llm.base_url', ''),
                'limits': config.get('llm.limits', {}),
            }
        else:
            # 字典
            llm_config = config.get('llm', {}) if isinstance(config, dict) else {}

        self.provider = llm_config.get('provider', 'minimax')
        self.model = llm_config.get('model', 'abab6.5-chat')
        self.api_key = llm_config.get('api_key', '')
        limits_config = llm_config.get('limits', {})

        # 响应限制规则
        self.max_output_tokens = limits_config.get('max_output_tokens', 4096)
        self.no_cache = limits_config.get('no_cache', True)
        self.soft_limit = limits_config.get('soft_limit', True)

        # 场景化 token 限制
        self.token_limits = limits_config.get('token_limits', {
            'quality_check': 512,
            'data_clean': 2048,
            'test_generate': 8192,
            'response_analyze': 256,
            'data_enhance': 2048,
            'default': 1024,
        })

        # 设置 base_url
        config_base_url = llm_config.get('base_url', '')
        if self.provider == 'minimax' and config_base_url:
            self.base_url = config_base_url
        elif self.provider == 'minimax':
            self.base_url = 'https://api.minimax.chat/v1/chat/completions'
        else:
            self.base_url = config_base_url or ''

    def chat(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.7,
        max_tokens: int = None,
        soft_limit: bool = None,
        limit_type: str = "default",
        phase: str = "default"
    ) -> str:
        """发送聊天请求

        Args:
            messages: 消息列表，每条消息包含 role 和 content
            temperature: 温度参数，控制输出随机性
            max_tokens: 最大生成token数（仅硬限制模式生效）
            soft_limit: True=软限制(提示词引导，不截断)，False=硬限制(API截断)，默认使用配置
            limit_type: 场景类型，用于获取对应的 token 限制（quality_check/data_clean/test_generate/response_analyze/data_enhance/default）
            phase: 调用阶段名称（用于日志记录）

        Returns:
            模型返回的文本内容
        """
        import requests

        # 记录请求日志
        logger = _get_logger()
        if logger:
            logger.log_llm_request(
                phase=phase,
                messages=messages,
                model=self.model,
                temperature=temperature,
            )

        # 决定使用软限制还是硬限制
        use_soft_limit = soft_limit if soft_limit is not None else self.soft_limit

        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}"
        }

        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
        }

        # 硬限制模式：传递 max_tokens 参数
        if not use_soft_limit:
            if max_tokens is None:
                # 根据场景类型获取对应的 token 限制
                max_tokens = self.token_limits.get(limit_type, self.token_limits.get('default', 1024))
            payload["max_tokens"] = max_tokens

        # 禁用缓存（MiniMax 使用 audit_check=false）
        if self.no_cache and self.provider == 'minimax':
            payload["audit_check"] = False

        try:
            response = requests.post(
                self.base_url,
                headers=headers,
                json=payload,
                timeout=120,
                proxies={'http': None, 'https': None}  # 禁用代理
            )
            response.raise_for_status()

            result = response.json()
            content = result["choices"][0]["message"]["content"]

            # 提取token使用量
            usage = result.get("usage", {})
            prompt_tokens = usage.get("prompt_tokens", 0)
            completion_tokens = usage.get("completion_tokens", 0)
            total_tokens = usage.get("total_tokens", 0)

            # 记录响应日志（包含token计量）
            if logger:
                logger.log_llm_response(
                    phase=phase,
                    response_length=len(content),
                    has_error=False,
                    truncated_content=content[:200] if content else None,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    total_tokens=total_tokens,
                )

            # 软限制模式：检查输出长度（如果需要可以添加警告日志）
            if use_soft_limit:
                # 估算token数（约4字符=1token），仅用于监控
                estimated_tokens = len(content) // 4
                if estimated_tokens > self.max_output_tokens:
                    import warnings
                    warnings.warn(
                        f"输出长度({estimated_tokens} tokens)超过建议限制({self.max_output_tokens})，"
                        f"建议优化提示词以缩短响应。"
                    )

            return content

        except Exception as e:
            # 记录错误日志
            if logger:
                logger.log_llm_response(
                    phase=phase,
                    response_length=0,
                    has_error=True,
                    error_message=str(e),
                )
            raise

    def structured_output(
        self,
        system_prompt: str,
        user_prompt: str,
        output_format: str = "json",
        limit_type: str = "default",
        phase: str = "default"
    ) -> Dict[str, Any]:
        """获取结构化 JSON 输出

        Args:
            system_prompt: 系统提示词
            user_prompt: 用户提示词
            output_format: 输出格式说明
            limit_type: 场景类型，用于获取对应的 token 限制
            phase: 调用阶段名称（用于日志记录）

        Returns:
            解析后的 JSON 数据字典
        """
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": f"{user_prompt}\n\n请以 JSON 格式输出：{output_format}"},
        ]

        # 强制使用硬限制，确保返回完整的 JSON
        content = self.chat(messages, soft_limit=False, limit_type=limit_type, phase=phase)

        # 提取 JSON 内容
        content = self._extract_json(content)

        # 尝试解析 JSON
        try:
            result = json.loads(content)
            return result
        except json.JSONDecodeError:
            # 尝试找到有效的 JSON 部分
            # 尝试找到 {...} 部分
            for match in re.finditer(r'\{[^{}]*\}', content, re.DOTALL):
                candidate = match.group()
                try:
                    result = json.loads(candidate)
                    return result
                except json.JSONDecodeError:
                    continue
            # 尝试找到 [...] 部分
            for match in re.finditer(r'\[[^\[\]]*\]', content, re.DOTALL):
                candidate = match.group()
                try:
                    result = json.loads(candidate)
                    return result
                except json.JSONDecodeError:
                    continue
            # 重新抛出原始错误
            raise

    def _extract_json(self, content: str) -> str:
        """从模型返回内容中提取 JSON

        支持从 markdown 代码块或纯文本中提取 JSON 对象或数组。

        Args:
            content: 模型返回的原始内容

        Returns:
            提取的 JSON 字符串
        """
        # 先清理内容，去除 ```json 和 ``` 标记
        cleaned = content
        # 去除 ```json ... ``` 之间的内容（但保留 JSON）
        cleaned = re.sub(r'```json\s*', '', cleaned)
        cleaned = re.sub(r'\n```\s*', '', cleaned)
        cleaned = re.sub(r'```\s*', '', cleaned)

        # 优先尝试找到JSON数组 [...]（测试用例通常返回数组）
        arr_match = self._find_matching_bracket(cleaned, '[', ']')
        obj_match = self._find_matching_bracket(cleaned, '{', '}')
        if arr_match:
            arr_start = cleaned.find(arr_match)
            if obj_match:
                obj_start = cleaned.find(obj_match)
                # 如果数组在对象前面，返回数组
                if arr_start <= obj_start:
                    return arr_match.strip()
            else:
                return arr_match.strip()
        elif obj_match:
            # 没有数组，只有对象
            return obj_match.strip()

        # 直接返回清理后的内容
        return cleaned.strip()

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
