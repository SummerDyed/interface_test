"""
数据清洗节点模块

调用 LLM 将原始接口文档转换为标准化 JSON 格式。
同时支持直接解析 OpenAPI 格式。
生成包含 test_prompt_entries 的输出，供后续测试用例生成使用。
"""

import hashlib
import json
import re
import urllib.parse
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
    SYSTEM_PROMPT = """将API文档转换为标准JSON数组，每条记录必须包含以下字段：

## 必填字段
- endpoint_path: API路径，如 "/api/v1/user/nurse/recommend"
- http_method: HTTP方法，必须大写，如 "GET", "POST"
- endpoint_summary: 接口名称/概要
- request_parameters: 参数数组，每个参数包含：
  * name: 参数名
  * in: 参数位置（query, path, body, header）
  * type: 参数类型（string, integer, number, boolean）
  * required: 是否必填（true/false）
  * description: 参数描述
  * example: 示例值
  * enum_values: 枚举值数组（如果是枚举类型）
- response_status_codes: 响应状态码数组，如 [{"code": 200, "description": "成功"}]

## 选填字段
- endpoint_description: 接口详细描述
- tags: 标签数组，如 ["技师查询"]
- category: 分类，如 "技师"

## 关键要求
1. **必须提取所有参数**：包括必填和可选参数
2. **展开$ref引用**：查找components/schemas中的定义，提取所有字段
3. **HTTP方法必须大写**
4. **直接输出JSON数组**，不要任何其他文字
5. **不要使用```json代码块包裹**
6. **响应必须完整，以 ] 结尾"""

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

        # 获取数据库配置（用于自动生成 database_check）
        db_config = config.get('database', {})
        self.db_enabled = db_config.get('enabled', False)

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
                # 生成测试提示词条目
                print(f"  生成测试提示词条目...")
                prompt_entries = self._generate_prompt_entries(interface)

                # 构建输出数据（包含 interface + test_prompt_entries）
                output_data = {
                    "interface": interface,
                    "test_prompt_entries": prompt_entries
                }

                # 优先级: endpoint_summary > test_hints.summary > filename
                endpoint_summary = interface.get('endpoint_summary', '')
                if not endpoint_summary and 'test_hints' in interface:
                    endpoint_summary = interface.get('test_hints', {}).get('summary', '')
                if not endpoint_summary:
                    # 从文件名提取描述作为备选
                    filename = interface.get('filename', '')
                    endpoint_summary = Path(filename).stem.replace('_OpenAPI', '')

                # 清理文件名：移除特殊字符，只保留中文、英文、数字
                summary_name = re.sub(r'[^\w\u4e00-\u9fff]', '', endpoint_summary)
                summary_name = summary_name.replace(' ', '') if summary_name else 'unknown'

                # 生成文件名: cleaned_{summary}.json
                output_filename = f"cleaned_{summary_name}.json"
                output_file = self.output_dir / output_filename

                with open(output_file, 'w', encoding='utf-8') as f:
                    json.dump(output_data, f, ensure_ascii=False, indent=2)

                print(f"  -> 保存: {output_file} (含 {len(prompt_entries)} 个测试场景)")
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
                all_output_data = []
                for interface in interfaces:
                    # 生成测试提示词条目（与run()方法保持一致）
                    print(f"  生成测试提示词条目...")
                    prompt_entries = self._generate_prompt_entries(interface)

                    # 构建输出数据（包含 interface + test_prompt_entries）
                    output_data = {
                        "interface": interface,
                        "test_prompt_entries": prompt_entries
                    }
                    all_output_data.append(output_data)

                    # 优先级: endpoint_summary > test_hints.summary > filename
                    endpoint_summary = interface.get('endpoint_summary', '')
                    if not endpoint_summary and 'test_hints' in interface:
                        endpoint_summary = interface.get('test_hints', {}).get('summary', '')
                    if not endpoint_summary:
                        # 从文件名提取描述作为备选
                        filename = interface.get('filename', '')
                        endpoint_summary = Path(filename).stem.replace('_OpenAPI', '')

                    # 清理文件名：移除特殊字符，只保留中文、英文、数字
                    summary_name = re.sub(r'[^\w\u4e00-\u9fff]', '', endpoint_summary)
                    summary_name = summary_name.replace(' ', '') if summary_name else 'unknown'

                    # 生成文件名: cleaned_{summary}.json
                    output_filename = f"cleaned_{summary_name}.json"
                    output_file = self.output_dir / output_filename

                    with open(output_file, 'w', encoding='utf-8') as f:
                        json.dump(output_data, f, ensure_ascii=False, indent=2)

                    print(f"  -> 保存: {output_file} (含 {len(prompt_entries)} 个测试场景)")
                    output_files.append(output_file)

                print(f"清洗完成: 共 {len(interfaces)} 个接口")
            return all_output_data if interfaces else []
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

    def _is_openapi_format(self, content: str) -> bool:
        """检测是否为 OpenAPI 格式

        Args:
            content: 文件内容

        Returns:
            是否为 OpenAPI 格式
        """
        return '"openapi"' in content or '"swagger"' in content

    def _parse_openapi_directly(self, content: str, file_path: Path) -> Optional[List[Dict[str, Any]]]:
        """直接解析 OpenAPI 格式文档

        Args:
            content: 文件内容
            file_path: 文件路径

        Returns:
            解析后的接口列表，失败返回 None
        """
        try:
            data = json.loads(content)
            if not isinstance(data, dict):
                return None

            # 检查是否为 OpenAPI 格式
            if 'openapi' not in data and 'swagger' not in data:
                return None

            paths = data.get('paths', {})
            if not paths:
                return None

            # 提取 schemas 用于展开 $ref
            # 注意：schemas 可能在 components.schemas 下，也可能在 components 下直接定义
            schemas = {}
            components = data.get('components', {})
            if 'schemas' in components:
                schemas = components['schemas']
            else:
                # schemas 直接在 components 下定义（如 NurseRecommendRequest）
                standard_keys = ['securitySchemes', 'security', 'parameters', 'responses', 'requestBodies']
                for key, value in components.items():
                    if key not in standard_keys and isinstance(value, dict):
                        schemas[key] = value

            # 提取 security schemes
            security_schemes = {}
            if 'securitySchemes' in components:
                security_schemes = components['securitySchemes']

            interfaces = []
            timestamp = datetime.now(timezone.utc).isoformat()
            file_hash = hashlib.md5(content.encode()).hexdigest()
            file_type = file_path.suffix.lower()

            for path, methods in paths.items():
                if not path.startswith('/'):
                    continue

                for http_method, operation in methods.items():
                    if http_method.lower() not in ['get', 'post', 'put', 'delete', 'patch']:
                        continue

                    # 基本信息
                    operation_id = operation.get('operationId', '')
                    summary = operation.get('summary', '')
                    description = operation.get('description', '')
                    tags = operation.get('tags', [])

                    # 提取 parameters
                    parameters = []
                    params_from_spec = operation.get('parameters', [])

                    for param in params_from_spec:
                        param_name = param.get('name', '')
                        param_in = param.get('in', 'query')
                        param_required = param.get('required', False)
                        param_desc = param.get('description', '')
                        schema = param.get('schema', {})

                        # 检查 schema 中是否有 $ref
                        if '$ref' in schema:
                            ref_path = schema.get('$ref', '')
                            ref_schema_name = ref_path.split('/')[-1] if '/' in ref_path else ref_path
                            if ref_schema_name in schemas:
                                # 展开 $ref schema 获取所有字段
                                schema_fields = self._extract_schema_fields(schemas[ref_schema_name], schemas)
                                for field in schema_fields:
                                    field['in'] = param_in
                                    field['required'] = field.get('required', False) or param_required
                                    if not field.get('description'):
                                        field['description'] = param_desc
                                    parameters.append(field)
                                continue

                        # 普通参数（非 $ref）
                        if param_name:
                            param_info = {
                                'name': param_name,
                                'in': param_in,
                                'type': schema.get('type', 'string') if schema else 'string',
                                'required': param_required,
                                'description': param_desc,
                            }

                            # 从 schema 获取更多信息
                            if schema:
                                if 'format' in schema:
                                    param_info['format'] = schema['format']
                                if 'example' in schema:
                                    param_info['example'] = schema['example']
                                if 'enum' in schema:
                                    param_info['enum_values'] = schema['enum']
                                # 获取数值范围约束（用于边界值测试）
                                if 'minimum' in schema:
                                    param_info['minimum'] = schema['minimum']
                                if 'maximum' in schema:
                                    param_info['maximum'] = schema['maximum']
                                # 获取字符串长度约束
                                if 'minLength' in schema:
                                    param_info['minLength'] = schema['minLength']
                                if 'maxLength' in schema:
                                    param_info['maxLength'] = schema['maxLength']

                            parameters.append(param_info)

                    # 如果有 request body，尝试展开
                    request_body = operation.get('requestBody', {})
                    if request_body:
                        content = request_body.get('content', {}).get('application/json', {})
                        if content:
                            schema = content.get('schema', {})
                            schema_ref = schema.get('$ref', '')
                            if schema_ref:
                                # 处理 $ref 引用的 schema
                                schema_name = schema_ref.split('/')[-1]
                                if schema_name in schemas:
                                    body_schema = schemas[schema_name]
                                    body_params = self._extract_schema_fields(body_schema, schemas)
                                    for bp in body_params:
                                        bp['in'] = 'body'
                                        bp['name'] = bp.pop('field_name', bp.get('name', ''))
                                    parameters.extend(body_params)
                            elif schema.get('type') == 'object' and 'properties' in schema:
                                # 处理内联 schema（如文件上传接口）
                                required_fields = schema.get('required', [])
                                properties = schema.get('properties', {})
                                for prop_name, prop_spec in properties.items():
                                    prop_type = prop_spec.get('type', 'string')
                                    prop_format = prop_spec.get('format', '')
                                    prop_desc = prop_spec.get('description', '')

                                    param_info = {
                                        'name': prop_name,
                                        'in': 'body',
                                        'type': prop_type,
                                        'format': prop_format,
                                        'required': prop_name in required_fields,
                                        'description': prop_desc,
                                    }

                                    # 添加约束条件
                                    if 'minLength' in prop_spec:
                                        param_info['minLength'] = prop_spec['minLength']
                                    if 'maxLength' in prop_spec:
                                        param_info['maxLength'] = prop_spec['maxLength']
                                    if 'example' in prop_spec:
                                        param_info['example'] = prop_spec['example']

                                    parameters.append(param_info)

                    # 提取响应状态码和响应结构
                    responses = operation.get('responses', {})
                    response_codes = []
                    response_schema = None

                    for status_code, response_spec in responses.items():
                        desc = ''
                        if 'description' in response_spec:
                            desc = response_spec['description']
                        elif '$ref' in response_spec:
                            # 处理响应 $ref（简化处理）
                            pass

                        response_codes.append({
                            'code': int(status_code) if status_code.isdigit() else status_code,
                            'description': desc
                        })

                        # 提取响应结构（只提取 200 成功响应）
                        if status_code == '200' and 'content' in response_spec:
                            content = response_spec['content']
                            # 获取第一个 content type（通常是 */* 或 application/json）
                            first_content = None
                            for content_type in content.keys():
                                first_content = content[content_type]
                                break

                            if first_content and 'schema' in first_content:
                                schema_ref = first_content['schema'].get('$ref', '')
                                if schema_ref:
                                    schema_name = schema_ref.split('/')[-1]
                                    if schema_name in schemas:
                                        response_schema = self._extract_response_schema(
                                            schemas[schema_name], schemas
                                        )

                    # 分类标签
                    category = ''
                    if tags:
                        category = tags[0] if len(tags) == 1 else '混合'

                    interface = {
                        'endpoint_path': path,
                        'http_method': http_method.upper(),
                        'endpoint_summary': summary,
                        'endpoint_description': description,
                        'request_parameters': parameters,
                        'response_status_codes': response_codes,
                        'response_schema': response_schema,  # 响应数据结构
                        'tags': tags,
                        'category': category,
                        'filename': file_path.name,
                        'source_file': str(file_path),  # 保存原始文档完整路径
                        'file_type': file_type,
                        'file_hash': file_hash,
                        'document_format': 'openapi',
                        'uploaded_at': timestamp,
                        'created_at': timestamp,
                        'updated_at': timestamp,
                    }
                    interfaces.append(interface)

            if interfaces:
                print(f"  -> 直接解析成功: {len(interfaces)} 个接口")
                return interfaces

            return None

        except Exception as e:
            print(f"  -> 直接解析失败: {e}")
            return None

    def _extract_schema_fields(self, schema: Dict, all_schemas: Dict) -> List[Dict]:
        """从 schema 中提取字段信息

        Args:
            schema: Schema 定义
            all_schemas: 所有 schemas

        Returns:
            字段列表
        """
        fields = []
        properties = schema.get('properties', {})
        required_fields = schema.get('required', [])

        for field_name, field_schema in properties.items():
            field_info = {
                'field_name': field_name,
                'name': field_name,
                'type': field_schema.get('type', 'string'),
                'description': field_schema.get('description', ''),
                'required': field_name in required_fields,
            }

            # 获取示例值
            if 'example' in field_schema:
                field_info['example'] = field_schema['example']
            elif 'default' in field_schema:
                field_info['example'] = field_schema['default']

            # 获取枚举值
            if 'enum' in field_schema:
                field_info['enum_values'] = field_schema['enum']

            # 获取数值范围约束（用于边界值测试）
            if 'minimum' in field_schema:
                field_info['minimum'] = field_schema['minimum']
            if 'maximum' in field_schema:
                field_info['maximum'] = field_schema['maximum']

            # 获取字符串长度约束
            if 'minLength' in field_schema:
                field_info['minLength'] = field_schema['minLength']
            if 'maxLength' in field_schema:
                field_info['maxLength'] = field_schema['maxLength']

            # 处理嵌套 $ref
            if '$ref' in field_schema:
                ref_name = field_schema['$ref'].split('/')[-1]
                if ref_name in all_schemas:
                    nested_fields = self._extract_schema_fields(all_schemas[ref_name], all_schemas)
                    for nf in nested_fields:
                        nf['name'] = f"{field_name}.{nf['name']}"
                        # 继承父级的 required 状态
                        nf['required'] = nf.get('required', False) or field_name in required_fields
                    fields.extend(nested_fields)
                    continue

            fields.append(field_info)

        return fields

    def _extract_response_schema(self, schema: Dict, all_schemas: Dict) -> Dict[str, Any]:
        """从 schema 中提取响应结构信息

        Args:
            schema: 响应 schema 定义
            all_schemas: 所有 schemas

        Returns:
            响应结构字典，包含字段列表和嵌套结构
        """
        if not schema or not isinstance(schema, dict):
            return {}

        result = {
            'name': schema.get('description', 'Response'),
            'type': schema.get('type', 'object'),
            'description': schema.get('description', ''),
            'fields': []
        }

        properties = schema.get('properties', {})
        for field_name, field_schema in properties.items():
            field_info = {
                'name': field_name,
                'type': field_schema.get('type', 'any'),
                'description': field_schema.get('description', ''),
            }

            # 处理 $ref
            if '$ref' in field_schema:
                ref_name = field_schema['$ref'].split('/')[-1]
                if ref_name in all_schemas:
                    nested_schema = self._extract_response_schema(all_schemas[ref_name], all_schemas)
                    field_info['type'] = 'object'
                    field_info['nested'] = nested_schema
                    field_info['ref'] = ref_name

            # 处理数组类型
            if field_info['type'] == 'array' and 'items' in field_schema:
                items = field_schema['items']
                if '$ref' in items:
                    ref_name = items['$ref'].split('/')[-1]
                    if ref_name in all_schemas:
                        nested_schema = self._extract_response_schema(all_schemas[ref_name], all_schemas)
                        field_info['items'] = {
                            'type': 'object',
                            'nested': nested_schema,
                            'ref': ref_name
                        }
                elif 'type' in items:
                    field_info['items'] = {'type': items['type']}

            # 获取示例值
            if 'example' in field_schema:
                field_info['example'] = field_schema['example']

            # 获取枚举值
            if 'enum' in field_schema:
                field_info['enum_values'] = field_schema['enum']

            result['fields'].append(field_info)

        return result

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

        # 首先检测是否为 OpenAPI 格式
        is_openapi = self._is_openapi_format(content)

        # 如果是 OpenAPI JSON，尝试直接解析
        if is_openapi and file_type == '.json':
            print(f"  检测到 OpenAPI 格式，尝试直接解析...")
            direct_result = self._parse_openapi_directly(content, file_path)
            if direct_result:
                return direct_result
            print(f"  直接解析失败，回退到 LLM 处理")

        # 确定文档格式描述
        if is_openapi:
            document_format = 'openapi'
        elif file_type == '.json':
            document_format = 'postman'
        elif file_type == '.md':
            document_format = 'markdown'
        else:
            document_format = 'unknown'

        # 构建提示词
        user_prompt = f"请分析以下{file_path.name}文件（格式: {document_format}）并转换为标准JSON格式：\n\n{content}"

        # 使用 LLM 客户端调用（带日志记录）
        response_text = self.llm_client.chat(
            messages=[
                {"role": "system", "content": self.system_prompt},
                {"role": "user", "content": user_prompt}
            ],
            temperature=0.1,  # 降低温度提高准确性
            max_tokens=8192,  # 增加 token 限制
            phase=f"数据清洗-{file_path.name}"
        )
        json_content = self.llm_client._extract_json(response_text)

        # 解析 JSON
        try:
            result = json.loads(json_content)
        except json.JSONDecodeError as e:
            print(f"  警告: JSON解析失败 ({e})，使用空数组")
            result = []

        # 处理结果
        interfaces = result if isinstance(result, list) else [result]

        # 补充元数据
        timestamp = datetime.now(timezone.utc).isoformat()
        for interface in interfaces:
            interface['filename'] = file_path.name
            interface['source_file'] = str(file_path)  # 保存原始文档完整路径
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

    def _generate_prompt_entries(self, interface: Dict[str, Any]) -> List[Dict[str, Any]]:
        """生成用例要求队列（基于干净接口数据拼接）

        生成细化的用例要求，每个条目包含：
        - case_id: 标准化的用例ID
        - title: 描述性标题
        - description: 详细描述
        - prompt: LLM生成用例的提示词（干净的接口+要求，无示例）
        - context: 断言时需要的接口上下文

        Args:
            interface: 干净接口数据

        Returns:
            用例要求条目列表
        """
        # 提取接口基本信息
        method = interface.get('http_method', 'GET').upper()
        path = interface.get('endpoint_path', '')
        summary = interface.get('endpoint_summary', '')
        description = interface.get('endpoint_description', '')
        parameters = interface.get('request_parameters', [])
        response_schema = interface.get('response_schema', {})
        source_file = interface.get('source_file', '')

        # 获取测试服务器地址
        base_url = self.config.get('test_server', {}).get('url', 'http://localhost:8201')

        # 从source_file提取服务目录，映射到服务前缀
        directory_mapping = self.config.get('test_server', {}).get('directory_mapping', {})
        service_prefix = ''

        if source_file:
            # 从路径中提取目录名，如 "api_documents/admin/..." -> "admin"
            import os
            source_dir = os.path.basename(os.path.dirname(source_file))
            service_prefix = directory_mapping.get(source_dir, '')

        # 构建完整URL
        if service_prefix:
            full_url = f"{base_url}/{service_prefix}{path}"
        else:
            full_url = f"{base_url}{path}"

        # 分离 body 参数和 query 参数
        body_params = [p for p in parameters if p.get('in') == 'body']
        query_params = [p for p in parameters if p.get('in') != 'body']

        # ========== 新增: 根据API路径自动推断数据库表名 ==========
        def _infer_table_name(api_path: str) -> str:
            """根据API路径自动推断数据库表名

            Args:
                api_path: API路径，如 "/api/v1/user/family-member/add"

            Returns:
                数据库表名，如 "ums_family_member"
            """
            if not self.db_enabled:
                return ''

            # 从路径中提取资源名
            # /api/v1/user/family-member/add -> family-member -> family_member
            # /api/v1/user/family/list -> family -> ums_family
            # /api/v1/user/family -> family -> ums_family
            parts = api_path.strip('/').split('/')

            # 常见的动词后缀（包括单独的动词和带横线的）
            verb_suffixes = ['add', 'update', 'delete', 'detail', 'info', 'list',
                            '-add', '-update', '-delete', '-detail', '-info', '-list']

            # 从后往前找第一个不是动词的段作为资源名
            resource = ''
            for i in range(len(parts) - 1, -1, -1):
                candidate = parts[i]
                if candidate not in verb_suffixes and not any(candidate.endswith(suffix) for suffix in verb_suffixes):
                    resource = candidate
                    break

            # 如果没找到（所有段都是动词），取最后一段
            if not resource and parts:
                resource = parts[-1]

            # 移除可能的后缀（如 family-member -> family）
            for suffix in ['-add', '-update', '-delete', '-detail', '-info', '-list']:
                if resource.endswith(suffix):
                    resource = resource[:-len(suffix)]
                    break

            # 转换为下划线格式
            resource_underscore = resource.replace('-', '_')

            # 默认表名规则：ums_ + 资源名
            return f'ums_{resource_underscore}'

        # ========== 新增: 生成数据库验证配置 ==========
        def _generate_database_check(
            api_method: str,
            api_path: str,
            body_params: List[Dict],
            query_params: List[Dict]
        ) -> Optional[Dict]:
            """根据接口信息自动生成数据库验证配置

            Args:
                api_method: HTTP方法
                api_path: API路径
                body_params: body参数列表
                query_params: query参数列表

            Returns:
                database_check配置字典，如果不需要验证则返回None
            """
            if not self.db_enabled:
                return None

            # 只对写操作生成数据库验证配置
            if api_method.upper() not in ['POST', 'PUT', 'PATCH', 'DELETE']:
                return None

            # 推断表名
            table_name = _infer_table_name(api_path)
            if not table_name:
                return None

            # 根据HTTP方法确定操作类型
            operation_map = {
                'POST': 'insert',
                'PUT': 'update',
                'PATCH': 'update',
                'DELETE': 'delete'
            }
            operation = operation_map.get(api_method.upper(), 'unknown')

            # 选择验证字段
            # 优先级：phone > idCard > name > id > 第一个必填字段
            verify_field = ''
            compare_fields = []

            all_params = body_params + query_params

            # 收集必填字段
            required_fields = [p['name'] for p in all_params if p.get('required', False)]

            # 查找合适的验证字段
            priority_fields = ['phone', 'idCard', 'id', 'name']
            for field in priority_fields:
                for p in all_params:
                    if p['name'] == field:
                        verify_field = field
                        break
                if verify_field:
                    break

            # 如果没有找到，使用第一个必填字段
            if not verify_field and required_fields:
                verify_field = required_fields[0]

            # 如果还是没有，跳过数据库验证
            if not verify_field:
                return None

            # 确定比较字段（使用所有必填字段 + 有example的字段）
            for p in all_params:
                if p.get('required', False) or p.get('example'):
                    field_name = p['name']
                    if field_name not in compare_fields:
                        compare_fields.append(field_name)

            return {
                'enabled': True,
                'operation': operation,
                'table': table_name,
                'verify_field': verify_field,
                'verify_value_source': f'${{{api_method.lower()}.{verify_field}}}',  # 如 ${post.phone}
                'compare_fields': compare_fields
            }

        # 生成 database_check 配置（用于写操作）
        database_check = _generate_database_check(method, path, body_params, query_params)

        # 构建所有参数的默认值（用于测试用例）
        all_params_default = {}
        for p in parameters:
            param_name = p.get('name', '')
            param_type = p.get('type', 'string')
            example = p.get('example', '')
            if param_type == 'boolean':
                all_params_default[param_name] = False if example == '' else example
            elif param_type in ['integer', 'number']:
                all_params_default[param_name] = 0 if example == '' else example
            else:
                all_params_default[param_name] = '' if example == '' else example

        # 构建 body 参数的示例值（用于 POST 请求的完整 body）
        body_example = {}
        for p in body_params:
            param_name = p.get('name', '')
            param_type = p.get('type', 'string')
            example = p.get('example', '')
            if param_type == 'boolean':
                body_example[param_name] = False if example == '' else example
            elif param_type in ['integer', 'number']:
                body_example[param_name] = 0 if example == '' else example
            else:
                body_example[param_name] = '' if example == '' else example

        # 构建参数描述
        params_desc = []
        for param in parameters:
            param_name = param.get('name', '')
            param_type = param.get('type', 'string')
            required = param.get('required', False)
            enum_vals = param.get('enum_values', [])
            example = param.get('example', '')
            desc = param.get('description', '')
            param_in = param.get('in', 'query')

            p = {
                'name': param_name,
                'type': param_type,
                'required': required,
                'enum': enum_vals,
                'example': example,
                'desc': desc,
                'in': param_in
            }
            params_desc.append(p)

        # 生成详细的用例要求队列
        entries = []

        # 导入 json 模块（统一在一个地方导入）
        import json as json_module

        # 判断是否是 POST/PUT/PATCH 请求（使用 body）
        use_body = method in ['POST', 'PUT', 'PATCH'] and body_params

        # 构建完整 body 的 JSON 字符串
        if use_body:
            body_json_str = json_module.dumps(body_example, ensure_ascii=False)
        else:
            body_json_str = '{}'

        def _build_params_with_default(override_param: str = None, override_value = None) -> str:
            """构建包含所有参数的JSON字符串，被测参数使用指定值，其他参数使用默认值"""
            test_params = all_params_default.copy()
            if override_param:
                test_params[override_param] = override_value
            # 移除 body 参数（只保留 query 参数）
            for p in body_params:
                test_params.pop(p.get('name'), None)
            return json_module.dumps(test_params, ensure_ascii=False)

        # ===== 有参数的接口 =====
        if params_desc:
            for p in params_desc:
                param_name = p['name']
                param_type = p['type']
                example_val = p['example'] if p['example'] else f'<{param_type}_有效值>'
                enum_vals = p['enum']
                param_in = p['in']

                # 判断使用 body 还是 query
                is_body_param = param_in == 'body' and use_body

                # 构建参数列表字符串（包含example值作为参考标准）
                params_list_str = '\n'.join([
                    f"- {p['name']} ({p['type']}, {'必填' if p['required'] else '可选'})"
                    f"{', 枚举值: ' + str(p['enum']) if p['enum'] else ''}"
                    f", 示例值: {p.get('example', '无')}"
                    f": {p['desc']}"
                    for p in params_desc
                ])

                # 1. 有效等价类 - 必填参数使用有效值
                if p['required']:
                    # 构建测试用的请求数据（使用占位符，不包含具体值）
                    if is_body_param:
                        # POST/PUT/PATCH: 使用完整 body，被测参数用占位符
                        test_body = body_example.copy()
                        test_body[param_name] = f'<{param_type}_有效值>'
                        request_body_str = json_module.dumps(test_body, ensure_ascii=False)
                        request_part = f'"body":{request_body_str}'
                    else:
                        # GET/DELETE: 使用 query params，包含所有参数
                        params_json = _build_params_with_default(param_name, f'<{param_type}_有效值>')
                        request_body_str = '{}'
                        request_part = f'"params":{params_json}'

                    entries.append({
                        'case_id': f'VEL_{param_name.upper()[:8]}_001',
                        'title': f'{param_name}有效值测试',
                        'description': f'{summary}接口，{param_name}({param_type})必填参数使用有效值',
                        'prompt': f'''接口信息：
- 路径: {method} {path}
- 名称: {summary}
- 描述: {description or "无"}
- URL: {full_url}

参数列表：
{params_list_str}

测试要求：
- 测试参数: {param_name} ({param_type}, 必填)
- 测试类型: 有效等价类（使用符合约束的有效值）

请生成1个测试用例JSON：
[{{"case_id":"VEL_{param_name.upper()[:8]}_001","title":"{param_name}有效值测试","category":"valid_eq","request":{{"method":"{method}","url":"{full_url}",{request_part},"headers":{{}}}},"assertion":{{"expect_status":200,"expect_data_exists":true}}}}]''',
                        'context': {
                            'method': method,
                            'path': path,
                            'summary': summary,
                            'description': description,
                            'response_fields': self._get_response_fields(response_schema),
                            'is_required': False,  # 有效值测试，期望服务器成功处理
                            'param_name': param_name,
                            'request_parameters': parameters  # 传递完整参数定义
                        }
                    })

                    # 2. 无效等价类 - 必填参数使用无效值（空值）
                    # 根据类型确定空值的正确表示方式
                    # 使用实际值而不是占位符，让LLM看到正确的JSON格式
                    if param_type in ['string']:
                        empty_value = ''
                    elif param_type in ['integer', 'number']:
                        empty_value = 0  # 数字类型用0表示空值/零值
                    elif param_type in ['boolean']:
                        empty_value = False
                    else:
                        empty_value = None

                    if is_body_param:
                        test_body = body_example.copy()
                        test_body[param_name] = empty_value
                        request_body_str = json_module.dumps(test_body, ensure_ascii=False)
                        request_part = f'"body":{request_body_str}'
                    else:
                        # GET/DELETE: 使用 query params，包含所有参数
                        params_json = _build_params_with_default(param_name, str(empty_value) if empty_value is not None else '')
                        request_part = f'"params":{params_json}'

                    entries.append({
                        'case_id': f'INV_{param_name.upper()[:8]}_001',
                        'title': f'{param_name}空值测试',
                        'description': f'{summary}接口，{param_name}({param_type})必填参数使用空值',
                        'prompt': f'''接口信息：
- 路径: {method} {path}
- 名称: {summary}
- URL: {full_url}

参数列表：
{params_list_str}

测试要求：
- 测试参数: {param_name} ({param_type}, 必填)
- 测试类型: 无效等价类-空值（使用空值测试必填约束）

请生成1个测试用例JSON：
[{{"case_id":"INV_{param_name.upper()[:8]}_001","title":"{param_name}空值测试","category":"invalid_eq","request":{{"method":"{method}","url":"{full_url}",{request_part},"headers":{{}}}},"assertion":{{"expect_status":400,"expect_data_exists":false}}}}]''',
                        'context': {
                            'method': method,
                            'path': path,
                            'summary': summary,
                            'description': description,
                            'response_fields': self._get_response_fields(response_schema),
                            'is_required': True,  # 标记为必填参数
                            'param_name': param_name,
                            'request_parameters': parameters
                        }
                    })

                    # 3. 无效等价类 - 必填参数使用错误类型
                    if param_type in ['integer', 'number']:
                        # 使用占位符，由LLM根据参数约束生成合适的类型错误值
                        type_error_placeholder = '<string_类型错误>'

                        if is_body_param:
                            test_body = body_example.copy()
                            test_body[param_name] = type_error_placeholder
                            request_body_str = json_module.dumps(test_body, ensure_ascii=False)
                            request_part = f'"body":{request_body_str}'
                        else:
                            params_json = _build_params_with_default(param_name, f'"{type_error_placeholder}"')
                            request_part = f'"params":{params_json}'

                        entries.append({
                            'case_id': f'INV_{param_name.upper()[:6]}_TYPE',
                            'title': f'{param_name}类型错误测试',
                            'description': f'{summary}接口，{param_name}({param_type})必填参数传入字符串类型',
                            'prompt': f'''接口信息：
- 路径: {method} {path}
- 名称: {summary}
- URL: {full_url}

测试要求：
- 测试参数: {param_name} ({param_type}, 必填)
- 测试值: 使用字符串类型值（而非{param_type}类型）
- 期望: 参数校验失败（400）

请生成1个测试用例JSON（只生成JSON，不要其他内容）：
{{"case_id":"INV_{param_name.upper()[:6]}_TYPE","title":"{param_name}类型错误测试","category":"invalid_eq","request":{{"method":"{method}","url":"{full_url}",{request_part},"headers":{{}}}},"assertion":{{"expect_status":400,"expect_error_contains":"类型"}}}}]''',
                            'context': {
                                'method': method,
                                'path': path,
                                'summary': summary,
                                'description': description,
                                'response_fields': self._get_response_fields(response_schema)
                            }
                        })

                    # 4. 边界值 - 数字类型参数
                    if param_type in ['integer', 'number']:
                        # 获取枚举值范围
                        enum_range_info = ''
                        boundary_values = {}
                        if enum_vals:
                            min_enum = min(enum_vals)
                            max_enum = max(enum_vals)
                            enum_range_info = f"- 枚举值范围: {enum_vals}"
                            # 边界值：使用与参数类型一致的值
                            if param_type == 'integer':
                                boundary_values['neg'] = int(min_enum) - 1
                                boundary_values['flt'] = 0.01  # 浮点数，测试类型不一致
                                boundary_values['max'] = int(max_enum) + 1
                            else:  # number/float
                                boundary_values['neg'] = float(min_enum) - 1.0
                                boundary_values['flt'] = 0.01
                                boundary_values['max'] = float(max_enum) + 1.0
                        else:
                            enum_range_info = '- 无枚举值限制'
                            if param_type == 'integer':
                                boundary_values = {'neg': -1, 'flt': 0.01, 'max': 99999}
                            else:
                                boundary_values = {'neg': -1.0, 'flt': 0.01, 'max': 99999.0}

                        # 4.1 负数/超范围边界值测试
                        case_id_bnd = f'BND_{param_name.upper()[:6]}_NEG'
                        boundary_val = boundary_values['neg']

                        if is_body_param:
                            test_body = body_example.copy()
                            test_body[param_name] = boundary_val
                            request_body_str = json_module.dumps(test_body, ensure_ascii=False)
                            request_part = f'"body":{request_body_str}'
                        else:
                            params_json = _build_params_with_default(param_name, str(boundary_val))
                            request_part = f'"params":{params_json}'

                        entries.append({
                            'case_id': case_id_bnd,
                            'title': f'{param_name}边界值测试',
                            'description': f'{summary}接口，{param_name}传入超出范围的数值',
                            'prompt': f'''接口信息：
- 路径: {method} {path}
- 名称: {summary}
- URL: {full_url}

参数定义：
- {param_name} ({param_type})
{enum_range_info}

测试要求：
- 测试参数: {param_name}
- 测试值: {boundary_val}（超出枚举范围）
- 期望: 参数校验失败（400）

请生成1个测试用例JSON（只生成JSON，不要其他内容）：
{{"case_id":"{case_id_bnd}","title":"{param_name}边界值测试","category":"boundary","request":{{"method":"{method}","url":"{full_url}",{request_part},"headers":{{}}}},"assertion":{{"expect_status":400,"expect_error_contains":"参数"}}}}]''',
                            'context': {
                                'method': method,
                                'path': path,
                                'summary': summary,
                                'description': description,
                                'response_fields': self._get_response_fields(response_schema)
                            }
                        })

                        # 4.2 浮点边界值测试（测试 0.01）
                        case_id_bnd = f'BND_{param_name.upper()[:6]}_FLT'
                        boundary_val = boundary_values['flt']

                        if is_body_param:
                            test_body = body_example.copy()
                            test_body[param_name] = boundary_val
                            request_body_str = json_module.dumps(test_body, ensure_ascii=False)
                            request_part = f'"body":{request_body_str}'
                        else:
                            params_json = _build_params_with_default(param_name, str(boundary_val))
                            request_part = f'"params":{params_json}'

                        entries.append({
                            'case_id': case_id_bnd,
                            'title': f'{param_name}浮点数测试',
                            'description': f'{summary}接口，{param_name}整数类型传入浮点数值',
                            'prompt': f'''接口信息：
- 路径: {method} {path}
- 名称: {summary}
- URL: {full_url}

参数定义：
- {param_name} ({param_type})
{enum_range_info}

测试要求：
- 测试参数: {param_name}
- 测试值: {boundary_val}（浮点数，整数类型）
- 期望: 参数校验失败（400）

请生成1个测试用例JSON（只生成JSON，不要其他内容）：
{{"case_id":"{case_id_bnd}","title":"{param_name}浮点数测试","category":"boundary","request":{{"method":"{method}","url":"{full_url}",{request_part},"headers":{{}}}},"assertion":{{"expect_status":400,"expect_error_contains":"参数"}}}}]''',
                            'context': {
                                'method': method,
                                'path': path,
                                'summary': summary,
                                'description': description,
                                'response_fields': self._get_response_fields(response_schema)
                            }
                        })

                        # 4.3 超大数边界值测试
                        case_id_bnd = f'BND_{param_name.upper()[:6]}_LAR'
                        boundary_val = boundary_values['max']

                        if is_body_param:
                            test_body = body_example.copy()
                            test_body[param_name] = boundary_val
                            request_body_str = json_module.dumps(test_body, ensure_ascii=False)
                            request_part = f'"body":{request_body_str}'
                        else:
                            params_json = _build_params_with_default(param_name, str(boundary_val))
                            request_part = f'"params":{params_json}'

                        entries.append({
                            'case_id': case_id_bnd,
                            'title': f'{param_name}超大数测试',
                            'description': f'{summary}接口，{param_name}传入超大数值',
                            'prompt': f'''接口信息：
- 路径: {method} {path}
- 名称: {summary}
- URL: {full_url}

参数定义：
- {param_name} ({param_type})
{enum_range_info}

测试要求：
- 测试参数: {param_name}
- 测试值: {boundary_val}（超出范围的大数值）
- 期望: 参数校验失败（400）

请生成1个测试用例JSON（只生成JSON，不要其他内容）：
{{"case_id":"{case_id_bnd}","title":"{param_name}超大数测试","category":"boundary","request":{{"method":"{method}","url":"{full_url}",{request_part},"headers":{{}}}},"assertion":{{"expect_status":400,"expect_error_contains":"参数"}}}}]''',
                            'context': {
                                'method': method,
                                'path': path,
                                'summary': summary,
                                'description': description,
                                'response_fields': self._get_response_fields(response_schema)
                            }
                        })

                        # 4.4 零值边界值测试（如果 minimum > 0，测试 0）
                        # 获取 minimum 值
                        param_min = param.get('minimum', 0)
                        if param_min > 0:
                            case_id_bnd = f'BND_{param_name.upper()[:6]}_ZERO'
                            boundary_val = 0  # 直接使用0

                            if is_body_param:
                                test_body = body_example.copy()
                                test_body[param_name] = boundary_val
                                request_body_str = json_module.dumps(test_body, ensure_ascii=False)
                                request_part = f'"body":{request_body_str}'
                            else:
                                params_json = _build_params_with_default(param_name, str(boundary_val))
                                request_part = f'"params":{params_json}'

                            entries.append({
                                'case_id': case_id_bnd,
                                'title': f'{param_name}零值测试',
                                'description': f'{summary}接口，{param_name}minimum>0时传入0值',
                                'prompt': f'''接口信息：
- 路径: {method} {path}
- 名称: {summary}
- URL: {full_url}

参数定义：
- {param_name} ({param_type}), minimum={param_min}

测试要求：
- 测试参数: {param_name}
- 测试值: {boundary_val}（minimum>0时传入0）
- 期望: 参数校验失败（400）

请生成1个测试用例JSON（只生成JSON，不要其他内容）：
{{"case_id":"{case_id_bnd}","title":"{param_name}零值测试","category":"boundary","request":{{"method":"{method}","url":"{full_url}",{request_part},"headers":{{}}}},"assertion":{{"expect_status":400,"expect_error_contains":"参数"}}}}]''',
                                'context': {
                                    'method': method,
                                    'path': path,
                                    'summary': summary,
                                    'description': description,
                                    'response_fields': self._get_response_fields(response_schema)
                                }
                            })

                    # 5. 边界值 - 字符串类型参数（超长字符串）
                    if param_type == 'string':
                        case_id_bnd = f'BND_{param_name.upper()[:6]}_LNG'
                        long_string = 'A' * 201  # 直接生成201字符超长字符串

                        # 构建body，被测参数使用具体值
                        simple_body = {}
                        for req_p in params_desc:
                            if req_p.get('required', False) or req_p['name'] == param_name:
                                if req_p['name'] == param_name:
                                    simple_body[param_name] = long_string
                                else:
                                    simple_body[req_p['name']] = req_p.get('example', '')

                        request_body_str = json_module.dumps(simple_body, ensure_ascii=False)

                        entries.append({
                            'case_id': case_id_bnd,
                            'title': f'{param_name}超长字符串测试',
                            'description': f'{summary}接口，{param_name}超过maxLength限制的超长字符串',
                            'prompt': f'''接口信息：
- 路径: {method} {path}
- 名称: {summary}
- URL: {full_url}

参数定义：
- {param_name} (string, 必填)

测试要求：
- 测试参数: {param_name}
- 测试值: 201个字符的超长字符串（超过一般maxLength限制）
- 期望: 参数校验失败（400）

请生成1个测试用例JSON（只生成JSON，不要其他内容）：
{{"case_id":"{case_id_bnd}","title":"{param_name}超长字符串测试","category":"boundary","request":{{"method":"{method}","url":"{full_url}","body":{request_body_str},"headers":{{}}}},"assertion":{{"expect_status":400,"expect_error_contains":"参数"}}}}]''',
                            'context': {
                                'method': method,
                                'path': path,
                                'summary': summary,
                                'description': description,
                                'response_fields': self._get_response_fields(response_schema)
                            }
                        })

                    # 6. 参数错位/混乱测试 - 单个参数类型混乱（保留原有逻辑）
                    if param_type in ['integer', 'number']:
                        # ... 原有逻辑保持不变 ...
                        string_param = None
                        for other_p in params_desc:
                            if other_p['type'] == 'string' and other_p.get('example'):
                                string_param = other_p
                                break

                        if string_param:
                            string_param_name = string_param['name']
                            string_example = string_param['example']

                            mixed_val = string_example
                            case_id_mix = f'MIX_{param_name.upper()[:6]}_{string_param_name.upper()[:4]}'

                            if is_body_param:
                                test_body = body_example.copy()
                                test_body[param_name] = mixed_val
                                request_body_str = json_module.dumps(test_body, ensure_ascii=False)
                                request_part = f'"body":{request_body_str}'
                            else:
                                params_json = _build_params_with_default(param_name, mixed_val)
                                request_part = f'"params":{params_json}'

                            entries.append({
                                'case_id': case_id_mix,
                                'title': f'{param_name}参数类型混乱测试',
                                'description': f'{summary}接口，{param_name}({param_type})传入字符串类型值"{string_example}"测试',
                                'prompt': f'''接口信息：
- 路径: {method} {path}
- 名称: {summary}
- 描述: {description or "无"}
- URL: {full_url}

测试要求：
- 测试参数: {param_name} ({param_type}, 必填)
- 参数混乱: 将String类型参数 {string_param_name} 的example值 "{string_example}" 赋给 {param_name}
- 描述: {p['desc'] or "无"}

请生成1个测试用例JSON：
{{"case_id":"{case_id_mix}","title":"{param_name}参数类型混乱","category":"abnormal","request":{{"method":"{method}","url":"{full_url}",{request_part},"headers":{{}}}},"assertion":{{"expect_status":400,"expect_error_contains":"参数"}}}}]''',
                                'context': {
                                    'method': method,
                                    'path': path,
                                    'summary': summary,
                                    'description': description,
                                    'response_fields': self._get_response_fields(response_schema)
                                }
                            })

                # 7. 全部参数混乱测试 - 单独生成一次
                if p['required'] and param_type in ['integer', 'number']:
                    # 在所有数值参数处理完后，生成一条全部混乱的用例
                    if param_name == 'relationship':  # 确保只生成一次
                        # 构建全部混乱的body
                        all_mixed_body = body_example.copy() if body_example else {}

                        # 将所有数值参数赋字符串值
                        for mixed_p in params_desc:
                            if mixed_p['type'] in ['integer', 'number']:
                                # 找一个字符串参数的example值
                                for str_p in params_desc:
                                    if str_p['type'] == 'string' and str_p.get('example'):
                                        all_mixed_body[mixed_p['name']] = str_p['example']
                                        break

                        # 将所有字符串参数赋数值
                        for str_p in params_desc:
                            if str_p['type'] == 'string' and str_p.get('required'):
                                # 找一个数值参数的example值
                                for num_p in params_desc:
                                    if num_p['type'] in ['integer', 'number'] and num_p.get('example'):
                                        try:
                                            all_mixed_body[str_p['name']] = int(num_p['example'])
                                        except (ValueError, TypeError):
                                            all_mixed_body[str_p['name']] = 999
                                        break

                        # 构建请求
                        if use_body:
                            request_body_str = json_module.dumps(all_mixed_body, ensure_ascii=False)
                            request_part = f'"body":{request_part}'
                            full_request_body = request_body_str
                        else:
                            params_json = json_module.dumps(all_mixed_body, ensure_ascii=False)
                            request_part = f'"params":{params_json}'
                            full_request_body = request_part

                        entries.append({
                            'case_id': 'MIX_ALL_001',
                            'title': '全部参数类型混乱测试',
                            'description': f'{summary}接口，所有参数值类型互换混乱测试',
                            'prompt': f'''接口信息：
- 路径: {method} {path}
- 名称: {summary}
- 描述: {description or "无"}
- URL: {full_url}

测试要求：
- 测试场景: 全部参数类型混乱
- 操作: 将所有数值类型参数的example值换成字符串类型参数的example值，反之亦然

请生成1个测试用例JSON：
{{"case_id":"MIX_ALL_001","title":"全部参数类型混乱","category":"abnormal","request":{{"method":"{method}","url":"{full_url}",{f'"body":{json_module.dumps(all_mixed_body, ensure_ascii=False)}' if use_body else f'"params":{json_module.dumps(all_mixed_body, ensure_ascii=False)}'},"headers":{{}}}},"assertion":{{"expect_status":400,"expect_error_contains":"参数"}}}}]''',
                            'context': {
                                'method': method,
                                'path': path,
                                'summary': summary,
                                'description': description,
                                'response_fields': self._get_response_fields(response_schema)
                            }
                        })

                # 8. 可选参数 - 使用有效值
                if not p['required']:
                    param_val = example_val
                    # 计算JSON中的参数值格式
                    if param_type == 'string' and p['example']:
                        json_param_val = f'"{param_val}"'
                    else:
                        json_param_val = str(param_val)

                    is_body_param = param_in == 'body' and use_body

                    if is_body_param:
                        test_body = body_example.copy()
                        test_body[param_name] = p['example'] if p['example'] else param_val
                        request_body_str = json_module.dumps(test_body, ensure_ascii=False)
                        request_part = f'"body":{request_body_str}'
                    else:
                        # GET/DELETE: 使用 query params，包含所有参数
                        params_json = _build_params_with_default(param_name, p['example'])
                        request_part = f'"params":{params_json}'

                    entries.append({
                        'case_id': f'VEL_{param_name.upper()[:8]}_OPT',
                        'title': f'{param_name}可选参数测试',
                        'description': f'{summary}接口，{param_name}({param_type})可选参数使用有效值',
                        'prompt': f'''接口信息：
- 路径: {method} {path}
- 名称: {summary}
- 描述: {description or "无"}
- URL: {full_url}

测试要求：
- 测试参数: {param_name} ({param_type}, 可选)
- 使用有效值: {param_val}
- 描述: {p['desc'] or "无"}

请生成1个测试用例JSON：
{{"case_id":"VEL_{param_name.upper()[:8]}_OPT","title":"{param_name}可选参数测试","category":"valid_eq","request":{{"method":"{method}","url":"{full_url}",{request_part},"headers":{{}}}},"assertion":{{"expect_status":200,"expect_data_exists":true}}}}]''',
                        'context': {
                            'method': method,
                            'path': path,
                            'summary': summary,
                            'description': description,
                            'response_fields': self._get_response_fields(response_schema),
                            'is_required': False,  # 标记为可选参数
                            'param_name': param_name
                        }
                    })

                    # 5.5 非必填参数空值测试（宽容处理）
                    # 非必填参数传空值时，服务器可使用默认值，返回成功也判 PASS
                    is_body_param = param_in == 'body' and use_body

                    # 布尔类型特殊处理：不测试"空值"，而是测试 true/false 和类型错误
                    if param_type == 'boolean':
                        # 布尔类型测试1: 传入 true 值
                        test_body_true = body_example.copy()
                        test_body_true[param_name] = True
                        body_str_true = json_module.dumps(test_body_true, ensure_ascii=False)

                        # 构建完整请求JSON - 使用规范的命名格式
                        request_json_true = f'"method":"{method}","url":"{full_url}","body":{body_str_true},"headers":{{}}'
                        assertion_json_true = '"expect_status":200,"expect_data_exists":true'
                        # 使用规范命名: VEL_{PARAM_NAME}_TRUE
                        case_id_true = f'VEL_{param_name.upper()[:6]}_TRUE'
                        case_json_true = f'{{"case_id":"{case_id_true}","title":"{param_name}为True测试","category":"valid_eq","request":{{{request_json_true}}},"assertion":{{{assertion_json_true}}}}}'

                        entries.append({
                            'case_id': case_id_true,
                            'title': f'{param_name}为True测试',
                            'description': f'{summary}接口，{param_name}(boolean)可选参数传入True值',
                            'prompt': f'''接口信息：
- 路径: {method} {path}
- 名称: {summary}
- URL: {full_url}

测试要求：
- 测试参数: {param_name} (boolean, 可选)
- 测试值: true（布尔真值）
- 期望: 请求成功

请生成1个测试用例JSON（body中{param_name}必须为true，不要包含其他内容）：
{case_json_true}''',
                            'context': {
                                'method': method,
                                'path': path,
                                'summary': summary,
                                'description': description,
                                'response_fields': self._get_response_fields(response_schema),
                                'is_required': False,
                                'param_name': param_name
                            }
                        })

                        # 布尔类型测试2: 传入 false 值
                        test_body_false = body_example.copy()
                        test_body_false[param_name] = False
                        body_str_false = json_module.dumps(test_body_false, ensure_ascii=False)

                        request_json_false = f'"method":"{method}","url":"{full_url}","body":{body_str_false},"headers":{{}}'
                        assertion_json_false = '"expect_status":200,"expect_data_exists":true'
                        case_id_false = f'VEL_{param_name.upper()[:6]}_FALSE'
                        case_json_false = f'{{"case_id":"{case_id_false}","title":"{param_name}为False测试","category":"valid_eq","request":{{{request_json_false}}},"assertion":{{{assertion_json_false}}}}}'

                        entries.append({
                            'case_id': case_id_false,
                            'title': f'{param_name}为False测试',
                            'description': f'{summary}接口，{param_name}(boolean)可选参数传入False值',
                            'prompt': f'''接口信息：
- 路径: {method} {path}
- 名称: {summary}
- URL: {full_url}

测试要求：
- 测试参数: {param_name} (boolean, 可选)
- 测试值: false（布尔假值）
- 期望: 请求成功

请生成1个测试用例JSON（body中{param_name}必须为false，不要包含其他内容）：
{case_json_false}''',
                            'context': {
                                'method': method,
                                'path': path,
                                'summary': summary,
                                'description': description,
                                'response_fields': self._get_response_fields(response_schema),
                                'is_required': False,
                                'param_name': param_name
                            }
                        })

                        # 布尔类型测试3: 传入类型错误的值（字符串 "true"）
                        test_body_err = body_example.copy()
                        test_body_err[param_name] = "true"  # 字符串，不是布尔值
                        body_str_err = json_module.dumps(test_body_err, ensure_ascii=False)

                        request_json_err = f'"method":"{method}","url":"{full_url}","body":{body_str_err},"headers":{{}}'
                        assertion_json_err = '"expect_status":400,"expect_error_contains":"类型"'
                        case_id_err = f'INV_{param_name.upper()[:6]}_TYP'
                        case_json_err = f'{{"case_id":"{case_id_err}","title":"{param_name}类型错误测试","category":"invalid_eq","request":{{{request_json_err}}},"assertion":{{{assertion_json_err}}}}}'

                        entries.append({
                            'case_id': case_id_err,
                            'title': f'{param_name}类型错误测试',
                            'description': f'{summary}接口，{param_name}(boolean)传入字符串类型值',
                            'prompt': f'''接口信息：
- 路径: {method} {path}
- 名称: {summary}
- URL: {full_url}

测试要求：
- 测试参数: {param_name} (boolean, 可选)
- 错误类型: 传入字符串 "true" 而非布尔类型
- 期望: 参数校验失败（400）

请生成1个测试用例JSON（body中{param_name}必须为字符串"true"，不要包含其他内容）：
{case_json_err}''',
                            'context': {
                                'method': method,
                                'path': path,
                                'summary': summary,
                                'description': description,
                                'response_fields': self._get_response_fields(response_schema),
                                'is_required': False,
                                'param_name': param_name
                            }
                        })
                    else:
                        # 非布尔类型的空值测试
                        # 空值统一使用空字符串 ""
                        empty_value = ''
                        empty_value_display = '""'

                        if is_body_param:
                            # 空值测试：其他参数用example填充，被测参数设为空值
                            test_body = body_example.copy()
                            test_body[param_name] = empty_value
                            request_body_str = json_module.dumps(test_body, ensure_ascii=False)
                            request_part = f'"body":{request_body_str}'
                        else:
                            # GET请求：其他参数用example填充，被测参数设为空值
                            params_json = _build_params_with_default(param_name, empty_value)
                            request_part = f'"params":{params_json}'

                        # 构建请求部分
                        request_json = f'"method":"{method}","url":"{full_url}",{request_part},"headers":{{}}'
                        assertion_json = '"expect_status":200,"expect_data_exists":true'
                        case_id_empty = f'INV_{param_name.upper()[:6]}_EMPTY'
                        template = f'{{"case_id":"{case_id_empty}","title":"{param_name}空值测试","category":"invalid_eq","request":{{{request_json}}},"assertion":{{{assertion_json}}}}}'

                        entries.append({
                            'case_id': case_id_empty,
                            'title': f'{param_name}空值测试',
                            'description': f'{summary}接口，{param_name}({param_type})可选参数使用空值',
                            'prompt': f'''接口信息：
- 路径: {method} {path}
- 名称: {summary}
- 描述: {description or "无"}
- URL: {full_url}

测试要求：
- 测试参数: {param_name} ({param_type}, 可选)
- 使用空值: {empty_value_display}
- 其他参数: 使用API文档中的example值填充
- 描述: {p['desc'] or "无"}

请生成1个测试用例JSON（{param_name}值为{empty_value_display}，其他参数使用example填充）：
{template}''',
                            'context': {
                                'method': method,
                                'path': path,
                                'summary': summary,
                                'description': description,
                                'response_fields': self._get_response_fields(response_schema),
                                'is_required': False,
                                'param_name': param_name
                            }
                        })

                # 6. 枚举值测试
                if enum_vals:
                    for i, enum_val in enumerate(enum_vals):
                        # 计算JSON中的参数值格式
                        if isinstance(enum_val, (int, float)):
                            json_enum_val = str(enum_val)
                            json_expect_val = str(enum_val)
                            # 枚举命名: ENU_PAGE_1 (参数名_值)
                            case_id_enum = f'ENU_{param_name.upper()[:6]}_{enum_val}'
                        else:
                            json_enum_val = f'"{enum_val}"'
                            json_expect_val = f'"{enum_val}"'
                            case_id_enum = f'ENU_{param_name.upper()[:6]}_{enum_val}'

                        is_body_param = param_in == 'body' and use_body

                        if is_body_param:
                            test_body = body_example.copy()
                            test_body[param_name] = enum_val
                            request_body_str = json_module.dumps(test_body, ensure_ascii=False)
                            request_part = f'"body":{request_body_str}'
                        else:
                            # GET/DELETE: 使用 query params，包含所有参数
                            params_json = _build_params_with_default(param_name, enum_val)
                            request_part = f'"params":{params_json}'

                        # 构建请求部分
                        request_json = f'"method":"{method}","url":"{full_url}",{request_part},"headers":{{}}'
                        assertion_json = '"expect_status":200,"expect_data_exists":true'
                        template = f'{{"case_id":"{case_id_enum}","title":"{param_name}枚举值","category":"enum","request":{{{request_json}}},"assertion":{{{assertion_json}}}}}'

                        entries.append({
                            'case_id': case_id_enum,
                            'title': f'{param_name}枚举值{enum_val}测试',
                            'description': f'{summary}接口，{param_name}({param_type})使用枚举值{enum_val}',
                            'prompt': f'''接口信息：
- 路径: {method} {path}
- 名称: {summary}
- 描述: {description or "无"}
- URL: {full_url}

测试要求：
- 测试参数: {param_name} ({param_type})
- 枚举值: {enum_val}
- 描述: {p['desc'] or "无"}

请生成1个测试用例JSON：
{template}''',
                            'context': {
                                'method': method,
                                'path': path,
                                'summary': summary,
                                'description': description,
                                'response_fields': self._get_response_fields(response_schema),
                                'is_required': p.get('required', False),
                                'param_name': param_name
                            }
                        })

                # 6.5 异常场景测试 - SQL注入/XSS/超长字符串/特殊字符（仅String类型参数）
                if param_type == 'string':
                    exception_cases = [
                        {
                            'type': 'SQL注入',
                            'value': "'; DROP TABLE users; --",
                            'case_id_suffix': 'SQLINJ',
                            'title': f'{param_name}SQL注入测试',
                            'desc': '测试SQL注入攻击字符串'
                        },
                        {
                            'type': 'XSS攻击',
                            'value': '<script>alert("xss")</script>',
                            'case_id_suffix': 'XSS',
                            'title': f'{param_name}XSS攻击测试',
                            'desc': '测试XSS攻击字符串'
                        },
                        {
                            'type': '超长字符串',
                            'value': 'a' * 1000,
                            'case_id_suffix': 'LONGS',
                            'title': f'{param_name}超长字符串测试',
                            'desc': '测试超长字符串边界'
                        },
                        {
                            'type': '特殊字符',
                            'value': '!@#$%^&*()_+-=[]{}|;\':",./<>?`~',
                            'case_id_suffix': 'SPECL',
                            'title': f'{param_name}特殊字符测试',
                            'desc': '测试特殊字符集'
                        },
                        {
                            'type': 'JSON注入',
                            'value': '{"admin": true}',
                            'case_id_suffix': 'JSONINJ',
                            'title': f'{param_name}JSON注入测试',
                            'desc': '测试JSON注入攻击'
                        },
                        {
                            'type': 'Unicode注入',
                            'value': '\u0000\u0001\u0002',
                            'case_id_suffix': 'UNIC',
                            'title': f'{param_name}Unicode注入测试',
                            'desc': '测试Unicode控制字符注入'
                        }
                    ]

                    for exc in exception_cases:
                        # 构建测试请求
                        if is_body_param:
                            test_body = body_example.copy()
                            test_body[param_name] = exc['value']
                            request_body_str = json_module.dumps(test_body, ensure_ascii=False)
                            request_part = f'"body":{request_body_str}'
                        else:
                            # GET/DELETE: 使用 query params，包含所有参数
                            # URL编码特殊字符
                            encoded_value = urllib.parse.quote(exc['value'])
                            params_json = _build_params_with_default(param_name, encoded_value)
                            request_part = f'"params":{params_json}'

                        entries.append({
                            'case_id': f'ABN_{param_name.upper()[:6]}_{exc["case_id_suffix"]}',
                            'title': exc['title'],
                            'description': f'{summary}接口，{param_name}异常场景测试 - {exc["desc"]}',
                            'prompt': f'''接口信息：
- 路径: {method} {path}
- 名称: {summary}
- 描述: {description or "无"}
- URL: {full_url}

测试要求：
- 测试参数: {param_name} (string)
- 异常类型: {exc['type']}
- 测试值: {exc['value'][:100]}{'...(已截断)' if len(exc['value']) > 100 else ''}
- 描述: {p['desc'] or "无"}

请生成1个测试用例JSON：
{{"case_id":"ABN_{param_name.upper()[:6]}_{exc["case_id_suffix"]}","title":"{exc['title']}","category":"abnormal","request":{{"method":"{method}","url":"{full_url}",{request_part},"headers":{{}}}},"assertion":{{"expect_status":200,"expect_data_exists":true}}}}]''',
                            'context': {
                                'method': method,
                                'path': path,
                                'summary': summary,
                                'description': description,
                                'response_fields': self._get_response_fields(response_schema),
                                'is_abnormal': True,
                                'is_required': p.get('required', False),
                                'param_name': param_name,
                                'attack_type': exc['type']
                            }
                        })

        # ===== POST/PUT/PATCH 的完整请求体测试 =====
        if use_body:
            # 7. 必填参数缺失测试
            for p in body_params:
                if p['required']:
                    test_body = body_example.copy()
                    del test_body[p['name']]
                    request_body_str = json_module.dumps(test_body, ensure_ascii=False)
                    request_part = f'"body":{request_body_str}'
                    entries.append({
                        'case_id': f'INV_MISSING_{p["name"].upper()[:6]}',
                        'title': f'必填参数{p["name"]}缺失测试',
                        'description': f'{summary}接口，缺失必填参数{p["name"]}',
                        'prompt': f'''接口信息：
- 路径: {method} {path}
- 名称: {summary}
- 描述: {description or "无"}
- URL: {full_url}
- 必填参数: {", ".join([bp["name"] for bp in body_params if bp["required"]])}

测试要求：
- 测试场景: 缺失必填参数 {p['name']}
- 其他必填参数使用有效值

请生成1个测试用例JSON：
{{"case_id":"INV_MISSING_{p["name"].upper()[:6]}","title":"必填参数{p["name"]}缺失测试","category":"invalid_eq","request":{{"method":"{method}","url":"{full_url}",{request_part},"headers":{{}}}},"assertion":{{"expect_status":400,"expect_error_contains":"必填"}}}}]''',
                        'context': {
                            'method': method,
                            'path': path,
                            'summary': summary,
                            'description': description,
                            'response_fields': self._get_response_fields(response_schema),
                            'is_required': True,  # 标记为必填参数
                            'param_name': param_name
                        }
                    })

            # 8. 正常创建/更新测试（使用完整有效请求体）
            entries.append({
                'case_id': f'NOR_{method}_001',
                'title': f'{summary}正常请求',
                'description': f'{summary}接口，使用完整有效请求体',
                'prompt': f'''接口信息：
- 路径: {method} {path}
- 名称: {summary}
- 描述: {description or "无"}
- URL: {full_url}
- 参数列表: {", ".join([f"{p['name']}({p['type']})" for p in body_params])}

测试要求：
- 测试场景: 正常请求
- 所有参数使用有效值

请生成1个测试用例JSON：
{{"case_id":"NOR_{method}_001","title":"{summary}正常请求","category":"normal","request":{{"method":"{method}","url":"{full_url}","body":{body_json_str},"headers":{{}}}},"assertion":{{"expect_status":200,"expect_data_exists":true}}}}]''',
                'context': {
                    'method': method,
                    'path': path,
                    'summary': summary,
                    'description': description,
                    'response_fields': self._get_response_fields(response_schema),
                    'database_check': database_check  # 新增: 自动生成的数据库验证配置
                }
            })

            # 9. 空请求体测试
            entries.append({
                'case_id': f'INV_EMPTY_001',
                'title': f'{summary}空请求体测试',
                'description': f'{summary}接口，请求体为空',
                'prompt': f'''接口信息：
- 路径: {method} {path}
- 名称: {summary}
- 描述: {description or "无"}
- URL: {full_url}

测试要求：
- 测试场景: 空请求体
- 不传递任何参数

请生成1个测试用例JSON：
{{"case_id":"INV_EMPTY_001","title":"{summary}空请求体","category":"invalid_eq","request":{{"method":"{method}","url":"{full_url}","body":{{}},"headers":{{}}}},"assertion":{{"expect_status":400,"expect_error_contains":"参数"}}}}]''',
                'context': {
                    'method': method,
                    'path': path,
                    'summary': summary,
                    'description': description,
                    'response_fields': self._get_response_fields(response_schema)
                }
            })

        # ===== 无参数的接口（认证等测试）=====
        if not params_desc and method == 'GET':
            # 正常无认证请求
            entries.append({
                'case_id': 'NOR_NOAUTH_001',
                'title': f'{summary}无认证请求',
                'description': f'{summary}接口，正常请求（无Authorization头）',
                'prompt': f'''接口信息：
- 路径: {method} {path}
- 名称: {summary}
- 描述: {description or "无"}
- URL: {full_url}

测试要求：
- 测试场景: 不带认证请求
- 不携带Authorization头

请生成1个测试用例JSON：
{{"case_id":"NOR_NOAUTH_001","title":"{summary}无认证","category":"normal","request":{{"method":"{method}","url":"{full_url}","params":{{}},"headers":{{}}}},"assertion":{{"expect_status":401,"expect_data_exists":false}}}}]''',
                'context': {
                    'method': method,
                    'path': path,
                    'summary': summary,
                    'description': description,
                    'response_fields': self._get_response_fields(response_schema)
                }
            })

            # 正常带认证请求
            entries.append({
                'case_id': 'NOR_AUTH_001',
                'title': f'{summary}带认证请求',
                'description': f'{summary}接口，正常请求（带有效Authorization头）',
                'prompt': f'''接口信息：
- 路径: {method} {path}
- 名称: {summary}
- 描述: {description or "无"}
- URL: {full_url}

测试要求：
- 测试场景: 带认证请求
- 携带有效Authorization头: Bearer <token>

请生成1个测试用例JSON：
{{"case_id":"NOR_AUTH_001","title":"{summary}带认证","category":"normal","request":{{"method":"{method}","url":"{full_url}","params":{{}},"headers":{{"Authorization":"Bearer <token>"}}}},"assertion":{{"expect_status":200,"expect_data_exists":true}}}}]''',
                'context': {
                    'method': method,
                    'path': path,
                    'summary': summary,
                    'description': description,
                    'response_fields': self._get_response_fields(response_schema)
                }
            })

            # 异常无效Token请求
            entries.append({
                'case_id': 'ABN_AUTH_001',
                'title': f'{summary}无效Token请求',
                'description': f'{summary}接口，异常请求（带无效Authorization头）',
                'prompt': f'''接口信息：
- 路径: {method} {path}
- 名称: {summary}
- 描述: {description or "无"}
- URL: {full_url}

测试要求：
- 测试场景: 无效Token请求
- 携带无效Authorization头: Bearer invalid_token

请生成1个测试用例JSON：
{{"case_id":"ABN_AUTH_001","title":"{summary}无效Token","category":"abnormal","request":{{"method":"{method}","url":"{full_url}","params":{{}},"headers":{{"Authorization":"Bearer invalid_token"}}}},"assertion":{{"expect_status":401,"expect_error_contains":"未授权"}}}}]''',
                'context': {
                    'method': method,
                    'path': path,
                    'summary': summary,
                    'description': description,
                    'response_fields': self._get_response_fields(response_schema)
                }
            })

            # ========== 新增: 响应结构验证测试 ==========
            if response_schema and response_schema.get('fields'):
                fields_info = response_schema.get('fields', [])
                required_fields = [f['name'] for f in fields_info if f.get('required', False)]
                optional_fields = [f['name'] for f in fields_info if not f.get('required', False)]

                entries.append({
                    'case_id': 'RSP_STRUCT_001',
                    'title': f'{summary}响应结构验证',
                    'description': f'{summary}接口，验证返回字段与API文档定义一致',
                    'prompt': f'''接口信息：
- 路径: {method} {path}
- 名称: {summary}
- 描述: {description or "无"}
- URL: {full_url}

响应数据结构定义：
- 必填字段: {required_fields}
- 可选字段: {optional_fields}

测试要求：
- 测试场景: 验证返回数据的字段完整性
- 验证点:
  1. 所有必填字段必须存在且不为空
  2. 字段类型与定义一致
  3. 关联字段一致性（如 gender 与 genderText）

请生成1个测试用例JSON：
{{"case_id":"RSP_STRUCT_001","title":"{summary}响应结构验证","category":"valid_eq","request":{{"method":"{method}","url":"{full_url}","params":{{}},"headers":{{"Authorization":"Bearer <token>"}}}},"assertion":{{"expect_status":200,"validate_response_structure":true}}}}]''',
                    'context': {
                        'method': method,
                        'path': path,
                        'summary': summary,
                        'description': description,
                        'response_fields': self._get_response_fields(response_schema),
                        'response_schema': response_schema,
                        'validate_structure': True,  # 标记为结构验证测试
                        'required_fields': required_fields
                    }
                })

            # ========== 新增: 空数据场景测试 ==========
            entries.append({
                'case_id': 'NOR_EMPTY_001',
                'title': f'{summary}空数据场景测试',
                'description': f'{summary}接口，验证无数据时返回正确的空结构',
                'prompt': f'''接口信息：
- 路径: {method} {path}
- 名称: {summary}
- 描述: {description or "无"}
- URL: {full_url}

测试要求：
- 测试场景: 无数据场景
- 期望: 返回 code=0，data为空数组 [] 或空对象 {{}}
- 验证: 空数据时响应结构仍然正确

请生成1个测试用例JSON：
{{"case_id":"NOR_EMPTY_001","title":"{summary}空数据场景","category":"normal","request":{{"method":"{method}","url":"{full_url}","params":{{}},"headers":{{"Authorization":"Bearer <token>"}}}},"assertion":{{"expect_status":200,"expect_empty_data":true}}}}]''',
                'context': {
                    'method': method,
                    'path': path,
                    'summary': summary,
                    'description': description,
                    'response_fields': self._get_response_fields(response_schema),
                    'validate_empty_data': True
                }
            })

        # ========== 新增: GET查询接口的分页参数测试 ==========
        # 检查是否有查询参数（包括分页参数）
        query_params = [p for p in params_desc if p.get('in') != 'body']
        has_pagination = any(p['name'] in ['pageNum', 'pageSize', 'page', 'pageSize', 'limit'] for p in query_params)

        if method == 'GET' and query_params and not (not params_desc and method == 'GET'):
            # 遍历查询参数生成测试用例
            for p in query_params:
                param_name = p['name']
                param_type = p['type']
                is_pagination = param_name in ['pageNum', 'pageSize', 'page', 'limit']

                if is_pagination:
                    # 分页参数边界值测试
                    test_values = [
                        (0, f'{param_name}为零值测试'),
                        (-1, f'{param_name}为负数测试'),
                        (99999, f'{param_name}为超大数测试'),
                    ]

                    for test_val, test_title in test_values:
                        case_id_suffix = f'PAG_{param_name.upper()[:4]}_{"ZERO" if test_val == 0 else "NEG" if test_val == -1 else "MAX"}'

                        # 构建测试参数
                        test_params = {}
                        for qp in query_params:
                            if qp['name'] == param_name:
                                test_params[param_name] = test_val
                            elif qp.get('example'):
                                test_params[qp['name']] = qp['example']

                        params_json = json_module.dumps(test_params, ensure_ascii=False)

                        entries.append({
                            'case_id': case_id_suffix,
                            'title': test_title,
                            'description': f'{summary}接口，{param_name}={test_val}边界值测试',
                            'prompt': f'''接口信息：
- 路径: {method} {path}
- 名称: {summary}
- 描述: {description or "无"}
- URL: {full_url}

参数列表：
{chr(10).join([f"- {qp['name']} ({qp['type']}, {'必填' if qp['required'] else '可选'})" for qp in query_params])}

测试要求：
- 测试参数: {param_name} ({param_type})
- 测试值: {test_val}
- 场景: 分页参数边界值测试

请生成1个测试用例JSON：
{{"case_id":"{case_id_suffix}","title":"{test_title}","category":"boundary","request":{{"method":"{method}","url":"{full_url}","params":{params_json},"headers":{{"Authorization":"Bearer <token>"}}}},"assertion":{{"expect_status":200}}}}]''',
                            'context': {
                                'method': method,
                                'path': path,
                                'summary': summary,
                                'description': description,
                                'response_fields': self._get_response_fields(response_schema),
                                'response_schema': response_schema,
                                'param_name': param_name,
                                'is_pagination': True
                            }
                        })

        return entries

    def _get_response_fields(self, response_schema: Dict) -> List[str]:
        """从响应schema中提取字段名列表"""
        if not response_schema or not isinstance(response_schema, dict):
            return []
        fields = []
        for field in response_schema.get('fields', []):
            fields.append(field.get('name', ''))
        return [f for f in fields if f]
