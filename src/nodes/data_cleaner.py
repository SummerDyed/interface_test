"""
数据清洗节点模块

调用 LLM 将原始接口文档转换为标准化 JSON 格式。
"""

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional


class DataCleaner:
    """数据清洗节点

    负责将原始接口文档转换为标准化 JSON 格式。

    Attributes:
        config: 配置字典
        llm_client: LLM 客户端实例
        documents_dir: 文档目录路径
        output_dir: 输出目录路径
    """

    # 系统提示词模板
    SYSTEM_PROMPT = """你是一个数据清洗专家，请将API文档转换为JSON数组格式。

每条记录包含字段：
- doc_id: 文档批次ID
- filename: 原始文件名
- file_type: 文件类型
- document_format: 文档格式
- endpoint_path: 端点路径
- http_method: HTTP方法
- endpoint_summary: 简要描述
- request_parameters: 请求参数列表（数组格式）
- response_status_codes: 响应状态码列表（数组格式）
- tags: 标签列表
- category: 分类

要求：
1. 提取所有端点，每个端点一个JSON对象
2. 输出纯JSON数组，不要用```json包裹
3. HTTP方法用大写
4. request_parameters必须是数组
"""

    def __init__(
        self,
        config: Dict[str, Any],
        llm_client: Any,
        documents_dir: str = "api_documents",
        output_dir: str = "cleaned_data"
    ) -> None:
        """初始化数据清洗节点

        Args:
            config: 配置字典
            llm_client: LLM 客户端实例
            documents_dir: 文档目录路径
            output_dir: 输出目录路径
        """
        self.config = config
        self.llm_client = llm_client
        self.documents_dir = Path(documents_dir)
        self.output_dir = Path(output_dir)

    def run(self) -> List[Dict[str, Any]]:
        """执行数据清洗

        Returns:
            清洗后的接口数据列表
        """
        print("开始数据清洗...")

        # 确保输出目录存在
        self.output_dir.mkdir(parents=True, exist_ok=True)

        # 获取所有文档文件
        doc_files = self._get_document_files()
        if not doc_files:
            print("警告: 接口文档目录为空")
            return []

        all_interfaces = []
        errors = []

        # 遍历处理每个文档
        for doc_file in doc_files:
            print(f"处理文档: {doc_file.name}")
            try:
                interfaces = self._process_document(doc_file)
                all_interfaces.extend(interfaces)
            except Exception as e:
                error_msg = f"处理文档 {doc_file.name} 失败: {e}"
                print(f"错误: {error_msg}")
                errors.append(error_msg)

        if errors:
            print(f"\n处理完成，但有 {len(errors)} 个文档出错：")
            for error in errors:
                print(f"  - {error}")

        # 生成输出文件名（使用第一个文档的文件名）
        if all_interfaces:
            source_name = all_interfaces[0].get('filename', '')
            if source_name:
                output_file = self.output_dir / f"cleaned_{Path(source_name).stem}.json"
            else:
                timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
                output_file = self.output_dir / f"cleaned_{timestamp}.json"

            with open(output_file, 'w', encoding='utf-8') as f:
                json.dump(all_interfaces, f, ensure_ascii=False, indent=2)
            print(f"\n数据清洗完成")
            print(f"输出文件: {output_file}")
            print(f"共提取 {len(all_interfaces)} 个接口")
        else:
            print("\n没有提取到任何接口数据")

        return all_interfaces

    def _get_document_files(self) -> List[Path]:
        """获取文档目录下所有支持的文件

        Returns:
            文档文件路径列表
        """
        if not self.documents_dir.exists():
            return []

        # 支持的文档格式
        extensions = ['.yaml', '.yml', '.json', '.md']

        files = []
        for ext in extensions:
            files.extend(self.documents_dir.glob(f"*{ext}"))
            files.extend(self.documents_dir.glob(f"**/*{ext}"))

        return sorted(set(files))

    def _process_document(self, file_path: Path) -> List[Dict[str, Any]]:
        """处理单个文档

        Args:
            file_path: 文档文件路径

        Returns:
            提取的接口数据列表
        """
        # 读取文档内容
        with open(file_path, 'r', encoding='utf-8') as f:
            content = f.read()

        # 计算文件哈希
        file_hash = hashlib.md5(content.encode()).hexdigest()

        # 确定文档格式
        file_type = file_path.suffix.lower()
        if file_type in ['.yaml', '.yml']:
            document_format = 'openapi'
        elif file_type == '.json':
            document_format = 'postman'  # 假设 JSON 为 Postman 格式
        elif file_type == '.md':
            document_format = 'markdown'
        else:
            document_format = 'unknown'

        # 构建提示词
        user_prompt = f"请分析以下{file_path.name}文件并转换为标准JSON格式：\n\n{content}"

        # 调用 LLM (使用 chat 方法直接获取 JSON)
        messages = [
            {"role": "system", "content": self.SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt}
        ]
        response = self.llm_client.chat(messages, temperature=0.3)
        json_content = self.llm_client._extract_json(response)

        # 解析 JSON
        try:
            result = json.loads(json_content)
        except json.JSONDecodeError:
            print(f"警告: JSON解析失败，使用空数组")
            result = []

        # 处理结果
        interfaces = result if isinstance(result, list) else [result]

        # 补充元数据
        timestamp = datetime.now(timezone.utc).isoformat()
        for interface in interfaces:
            interface['filename'] = file_path.name
            interface['file_type'] = file_type
            interface['file_hash'] = file_hash
            interface['document_format'] = document_format
            interface['uploaded_at'] = timestamp
            interface['created_at'] = timestamp
            interface['updated_at'] = timestamp

        return interfaces

    def _calculate_completeness_score(self, interface: Dict[str, Any]) -> int:
        """计算接口完整性评分

        Args:
            interface: 接口数据字典

        Returns:
            完整性评分（0-100）
        """
        required_fields = [
            'endpoint_path',
            'http_method',
            'endpoint_summary',
            'request_parameters',
            'response_status_codes',
        ]

        optional_fields = [
            'endpoint_description',
            'request_body_schema',
            'request_body_example',
            'authentication_type',
            'response_schemas',
            'error_codes',
            'tags',
            'category',
        ]

        score = 0
        max_score = 100

        # 必填字段每项 15 分
        for field in required_fields:
            if interface.get(field):
                score += 15

        # 可选字段每项 5 分
        for field in optional_fields:
            if interface.get(field):
                score += 5

        return min(score, max_score)
