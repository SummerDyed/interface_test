"""
日志模块

提供流程阶段和大模型交互信息的日志记录功能。
"""

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional


class PipelineLogger:
    """流程日志记录器

    记录测试流程的各个阶段以及与大语言模型的交互信息。

    Attributes:
        log_dir: 日志目录
        log_file: 日志文件路径
        current_phase: 当前流程阶段
    """

    def __init__(self, log_dir: str = "logs") -> None:
        """初始化日志记录器

        Args:
            log_dir: 日志目录，默认为 logs
        """
        self.log_dir = Path(log_dir)
        self.log_dir.mkdir(parents=True, exist_ok=True)

        # 使用时间戳作为日志文件名
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.log_file = self.log_dir / f"pipeline_{timestamp}.log"
        self.current_phase = ""

        # 初始化日志文件
        self._write_header()

    def _write_header(self) -> None:
        """写入日志文件头部信息"""
        header = {
            "created_at": datetime.now().isoformat(),
            "pipeline_version": "1.0.0",
        }
        with open(self.log_file, 'w', encoding='utf-8') as f:
            f.write(f"=== 智能接口测试流程日志 ===\n")
            f.write(f"开始时间: {header['created_at']}\n")
            f.write("=" * 50 + "\n\n")

    def log_phase(self, phase: str, message: str, details: Optional[Dict] = None) -> None:
        """记录流程阶段

        Args:
            phase: 阶段名称
            message: 阶段消息
            details: 详细信息（可选）
        """
        self.current_phase = phase
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        log_entry = {
            "timestamp": timestamp,
            "type": "phase",
            "phase": phase,
            "message": message,
            "details": details,
        }

        with open(self.log_file, 'a', encoding='utf-8') as f:
            f.write(f"\n[{timestamp}] [阶段] {phase}\n")
            f.write(f"  消息: {message}\n")
            if details:
                f.write(f"  详情: {json.dumps(details, ensure_ascii=False, indent=4)}\n")

    def log_llm_request(
        self,
        phase: str,
        messages: List[Dict[str, str]],
        model: str,
        temperature: float = 0.7,
        estimated_input_tokens: int = 0,
    ) -> None:
        """记录大模型请求

        Args:
            phase: 调用阶段
            messages: 消息列表
            model: 模型名称
            temperature: 温度参数
            estimated_input_tokens: 预估输入token数
        """
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        # 截取消息内容（避免日志过大）
        truncated_messages = []
        total_chars = 0
        for msg in messages:
            truncated_msg = {
                "role": msg.get("role", ""),
            }
            content = msg.get("content", "")
            total_chars += len(content)
            # 如果内容超过500字符，截取并标记
            if len(content) > 500:
                truncated_msg["content"] = content[:500] + "... (截断)"
            else:
                truncated_msg["content"] = content
            truncated_messages.append(truncated_msg)

        # 估算输入token（约4字符=1token）
        if estimated_input_tokens == 0:
            estimated_input_tokens = total_chars // 4

        log_entry = {
            "timestamp": timestamp,
            "type": "llm_request",
            "phase": phase,
            "model": model,
            "temperature": temperature,
            "messages_count": len(messages),
            "input_chars": total_chars,
            "estimated_input_tokens": estimated_input_tokens,
            "messages": truncated_messages,
        }

        with open(self.log_file, 'a', encoding='utf-8') as f:
            f.write(f"\n[{timestamp}] [LLM请求] {phase}\n")
            f.write(f"  模型: {model}\n")
            f.write(f"  温度: {temperature}\n")
            f.write(f"  消息数: {len(messages)}\n")
            f.write(f"  输入token: ~{estimated_input_tokens}\n")
            f.write("  消息内容:\n")
            for i, msg in enumerate(truncated_messages):
                role = msg.get("role", "unknown")
                content = msg.get("content", "")
                f.write(f"    [{i+1}] {role}:\n")
                # 每行缩进显示
                for line in content.split('\n'):
                    if line.strip():
                        f.write(f"      {line[:100]}\n")
                        if len(line) > 100:
                            f.write(f"      ... (共 {len(line)} 字符)\n")

    def log_llm_response(
        self,
        phase: str,
        response_length: int,
        has_error: bool = False,
        error_message: Optional[str] = None,
        truncated_content: Optional[str] = None,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        total_tokens: int = 0,
    ) -> None:
        """记录大模型响应

        Args:
            phase: 调用阶段
            response_length: 响应内容长度
            has_error: 是否有错误
            error_message: 错误信息
            truncated_content: 截取的响应内容预览
            prompt_tokens: 输入token数
            completion_tokens: 输出token数
            total_tokens: 总token数
        """
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        with open(self.log_file, 'a', encoding='utf-8') as f:
            f.write(f"\n[{timestamp}] [LLM响应] {phase}\n")
            f.write(f"  响应长度: {response_length} 字符\n")
            if prompt_tokens or completion_tokens or total_tokens:
                f.write(f"  Token统计: 输入={prompt_tokens}, 输出={completion_tokens}, 总计={total_tokens}\n")
            if has_error:
                f.write(f"  状态: 错误\n")
                f.write(f"  错误信息: {error_message}\n")
            else:
                f.write(f"  状态: 成功\n")
                if truncated_content:
                    f.write(f"  内容预览: {truncated_content[:200]}...\n")

    def log_data_operation(
        self,
        operation: str,
        data_type: str,
        source: Optional[str] = None,
        count: Optional[int] = None,
        details: Optional[Dict] = None,
    ) -> None:
        """记录数据操作

        Args:
            operation: 操作类型（read/write/transform）
            data_type: 数据类型（api_document/cleaned_data/test_case/result）
            source: 数据源
            count: 数据条数
            details: 详细信息
        """
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        with open(self.log_file, 'a', encoding='utf-8') as f:
            f.write(f"\n[{timestamp}] [数据操作] {operation}\n")
            f.write(f"  数据类型: {data_type}\n")
            if source:
                f.write(f"  数据源: {source}\n")
            if count is not None:
                f.write(f"  数据条数: {count}\n")
            if details:
                f.write(f"  详情: {json.dumps(details, ensure_ascii=False, indent=4)}\n")

    def log_test_result(
        self,
        test_file: str,
        total: int,
        passed: int,
        failed: int,
        pass_rate: float,
    ) -> None:
        """记录测试结果统计

        Args:
            test_file: 测试用例文件名
            total: 总用例数
            passed: 通过数
            failed: 失败数
            pass_rate: 通过率
        """
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        with open(self.log_file, 'a', encoding='utf-8') as f:
            f.write(f"\n[{timestamp}] [测试结果] {test_file}\n")
            f.write(f"  总用例数: {total}\n")
            f.write(f"  通过: {passed}\n")
            f.write(f"  失败: {failed}\n")
            f.write(f"  通过率: {pass_rate:.2%}\n")

    def log_error(self, error_type: str, message: str, details: Optional[Dict] = None) -> None:
        """记录错误信息

        Args:
            error_type: 错误类型
            message: 错误消息
            details: 详细信息
        """
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        with open(self.log_file, 'a', encoding='utf-8') as f:
            f.write(f"\n[{timestamp}] [错误] {error_type}\n")
            f.write(f"  消息: {message}\n")
            if details:
                f.write(f"  详情: {json.dumps(details, ensure_ascii=False, indent=4)}\n")

    def log_summary(self) -> None:
        """写入流程结束总结"""
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        with open(self.log_file, 'a', encoding='utf-8') as f:
            f.write(f"\n{'=' * 50}\n")
            f.write(f"流程结束时间: {timestamp}\n")
            f.write(f"日志文件: {self.log_file}\n")
            f.write("=" * 50 + "\n")

    @property
    def log_path(self) -> str:
        """获取日志文件路径"""
        return str(self.log_file)


# 全局日志实例
_logger: Optional[PipelineLogger] = None


def get_logger(log_dir: str = "logs") -> PipelineLogger:
    """获取全局日志实例

    Args:
        log_dir: 日志目录

    Returns:
        PipelineLogger 实例
    """
    global _logger
    if _logger is None:
        _logger = PipelineLogger(log_dir)
    return _logger


def reset_logger() -> None:
    """重置日志实例（用于新流程）"""
    global _logger
    _logger = None
