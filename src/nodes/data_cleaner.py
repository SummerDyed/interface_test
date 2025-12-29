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

    # 系统提示词模板（已压缩）
    SYSTEM_PROMPT = """将API文档转换为JSON数组，每条记录包含：
- doc_id, filename, file_type, document_format
- endpoint_path, http_method, endpoint_summary
- request_parameters (数组), response_status_codes (数组)
- tags, category

要求：
- HTTP方法大写
- request_parameters是数组
- 直接输出JSON数组，不要```json包裹"""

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
        # 从配置读取清洗提示词，fallback 到默认提示词
        prompts_config = config.get('prompts', {})
        self.system_prompt = prompts_config.get('clean_prompt', self.SYSTEM_PROMPT)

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

        # 生成输出文件（每个接口单独一个文件）
        if all_interfaces:
            output_files = []
            for interface in all_interfaces:
                # 优先级: endpoint_summary > test_hints.summary > filename
                endpoint_summary = interface.get('endpoint_summary', '')
                if not endpoint_summary and 'test_hints' in interface:
                    endpoint_summary = interface.get('test_hints', {}).get('summary', '')
                if not endpoint_summary:
                    # 从文件名提取描述作为备选
                    filename = interface.get('filename', '')
                    endpoint_summary = Path(filename).stem.replace('_OpenAPI', '')

                # 清理文件名：移除特殊字符，只保留中文、英文、数字
                import re
                summary_name = re.sub(r'[^\w\u4e00-\u9fff]', '', endpoint_summary)
                summary_name = summary_name.replace(' ', '') if summary_name else 'unknown'

                # 生成文件名: cleaned_{summary}.json
                # 使用原始文件名，不做额外简化
                output_filename = f"cleaned_{summary_name}.json"
                output_file = self.output_dir / output_filename

                with open(output_file, 'w', encoding='utf-8') as f:
                    json.dump([interface], f, ensure_ascii=False, indent=2)

                print(f"  -> 保存: {output_file}")
                output_files.append(output_file)

            print(f"\n数据清洗完成")
            print(f"共 {len(output_files)} 个接口")
            return all_interfaces

        return all_interfaces

    def run_file(self, file_path: str) -> List[Dict[str, Any]]:
        """处理单个文件

        Args:
            file_path: 文件路径

        Returns:
            清洗后的接口数据列表
        """
        print(f"处理文件: {file_path}")
        path = Path(file_path)
        if not path.exists():
            print(f"错误: 文件不存在 {file_path}")
            return []

        # 确保输出目录存在
        self.output_dir.mkdir(parents=True, exist_ok=True)

        try:
            interfaces = self._process_document(path)
            if interfaces:
                # 为每个接口单独生成文件
                output_files = []
                for interface in interfaces:
                    # 优先级: endpoint_summary > test_hints.summary > filename
                    endpoint_summary = interface.get('endpoint_summary', '')
                    if not endpoint_summary and 'test_hints' in interface:
                        endpoint_summary = interface.get('test_hints', {}).get('summary', '')
                    if not endpoint_summary:
                        # 从文件名提取描述作为备选
                        filename = interface.get('filename', '')
                        endpoint_summary = Path(filename).stem.replace('_OpenAPI', '')

                    # 清理文件名：移除特殊字符，只保留中文、英文、数字
                    import re
                    summary_name = re.sub(r'[^\w\u4e00-\u9fff]', '', endpoint_summary)
                    summary_name = summary_name.replace(' ', '') if summary_name else 'unknown'

                    # 生成文件名: cleaned_{summary}.json
                    # 使用原始文件名，不做额外简化
                    output_filename = f"cleaned_{summary_name}.json"
                    output_file = self.output_dir / output_filename

                    with open(output_file, 'w', encoding='utf-8') as f:
                        json.dump([interface], f, ensure_ascii=False, indent=2)

                    print(f"  -> 保存: {output_file}")
                    output_files.append(output_file)

                print(f"清洗完成: 共 {len(interfaces)} 个接口")
            return interfaces
        except Exception as e:
            print(f"处理失败: {e}")
            import traceback
            traceback.print_exc()
            return []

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
        import requests as req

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
            document_format = 'postman'
        elif file_type == '.md':
            document_format = 'markdown'
        else:
            document_format = 'unknown'

        # 构建提示词
        user_prompt = f"请分析以下{file_path.name}文件并转换为标准JSON格式：\n\n{content}"

        # 直接使用 requests 调用 API
        api_key = self.config.get('llm.api_key')
        model = self.config.get('llm.model', 'abab6.5-chat')

        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}"
        }

        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": self.system_prompt},
                {"role": "user", "content": user_prompt}
            ],
            "temperature": 0.3,
            "max_tokens": 4096
        }

        response = req.post(
            "https://api.minimax.chat/v1/chat/completions",
            headers=headers,
            json=payload,
            timeout=120
        )
        response.raise_for_status()
        response_text = response.json()["choices"][0]["message"]["content"]
        json_content = self.llm_client._extract_json(response_text)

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
