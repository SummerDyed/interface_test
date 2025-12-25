---
name: 数据清洗节点实现
status: in-progress
created: 2025-12-25T17:55:38Z
updated: 2025-12-25T18:02:16Z
github: "https://github.com/qianmai-healthy/Interface-test-script/issues/6"
depends_on: ["002", "003"]
parallel: false
deprecated: false
documentation:
  analysis: .claude/epics/api-test-framework/issues/6/analysis.md
  progress: .claude/epics/api-test-framework/issues/6/progress.md
  tests: tests/
---

# 数据清洗节点实现

## 功能特性

实现数据清洗节点，调用 LLM 将原始接口文档转换为标准化 JSON 格式。

### 核心功能
- 解析接口文档目录
- 调用 LLM 提取标准化信息
- 输出标准化清洗结果
- 支持重试机制

### 用户价值
用户只需将接口文档放入目录，框架自动调用 LLM 提取标准化接口信息，生成可用的清洗数据。

## 技术详情

### 实现计划

**Phase 1: LLM 客户端封装**
1. 创建 LLM 调用封装
2. 支持 MiniMax abab6.5-chat
3. 实现请求/响应处理

**Phase 2: 数据清洗逻辑**
1. 构建 LLM 提示词
2. 解析 LLM 响应
3. 输出标准化 JSON

**Phase 3: 批量处理**
1. 遍历文档目录
2. 并发/串行处理
3. 结果合并输出

### 后端实现

#### LLM 客户端 (llm_client.py)

```python
import json
from typing import Dict, Any, List, Optional
from openai import OpenAI


class LLMClient:
    """LLM 客户端"""

    def __init__(self, config):
        self.config = config
        self.provider = config.get('llm.provider', 'minimax')
        self.model = config.get('llm.model', 'abab6.5-chat')
        self.api_key = config.get('llm.api_key', '')

        # 初始化客户端
        if self.provider == 'minimax':
            # MiniMax 使用 OpenAI 兼容接口
            self.client = OpenAI(
                api_key=self.api_key,
                base_url="https://api.minimax.chat/v1"
            )
        else:
            self.client = OpenAI(api_key=self.api_key)

    def chat(self, messages: List[Dict[str, str]], temperature: float = 0.7) -> str:
        """发送聊天请求"""
        response = self.client.chat.completions.create(
            model=self.model,
            messages=messages,
            temperature=temperature,
        )
        return response.choices[0].message.content

    def structured_output(self, system_prompt: str, user_prompt: str, output_format: str = "json") -> Dict[str, Any]:
        """获取结构化输出"""
        messages = [
            {"role": "system", "content": system_prompt + f"\n\n请以 JSON 格式输出。{output_format}"},
            {"role": "user", "content": user_prompt},
        ]

        content = self.chat(messages)

        # 提取 JSON
        if "```json" in content:
            content = content.split("```json")[1].split("```")[0]
        elif "```" in content:
            content = content.split("```")[1].split("```")[0]

        return json.loads(content.strip())
```

#### 数据清洗节点 (data_cleaner.py)

```python
import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import List, Dict, Any


class DataCleaner:
    """数据清洗节点"""

    SYSTEM_PROMPT = """你是一个数据清洗专家，请将API文档转换为以下JSON格式：

{
  "doc_id": "batch_20251222_001",
  "filename": "文件名.yaml",
  "file_type": "yaml",
  "file_hash": "MD5哈希",
  "document_format": "openapi",
  "api_version": "1.0.0",
  "endpoint_path": "/api/v1/xxx",
  "http_method": "POST",
  "endpoint_summary": "简要描述",
  "endpoint_description": "详细描述",
  "request_parameters": [{"name":"参数名","in":"body","type":"string","required":true}],
  "request_body_schema": {"type":"object","properties":{}},
  "request_body_example": {"username":"test"},
  "authentication_type": "none",
  "authentication_details": null,
  "response_status_codes": ["200","400"],
  "response_schemas": {"200":{"type":"object"}},
  "response_examples": {"200":{"code":0}},
  "error_codes": [{"code":400,"message":"错误"}],
  "tags": ["标签1"],
  "category": "auth",
  "completeness_score": 95,
  "validation_errors": [],
  "uploaded_at": "2025-12-22T12:00:00Z",
  "created_at": "2025-12-22T12:00:00Z",
  "updated_at": "2025-12-22T12:00:00Z"
}

要求：
1. 提取所有端点，每个端点一个JSON对象
2. 所有JSON字段用标准格式
3. HTTP方法用大写 (GET/POST/PUT/DELETE/PATCH)
4. 计算完整性评分 (0-100)
5. 输出数组格式
"""

    def __init__(self, config):
        self.config = config
        self.llm_client = LLMClient(config)
        self.documents_dir = Path("api_documents")
        self.output_dir = Path("cleaned_data")

    def run(self) -> List[Dict[str, Any]]:
        """执行数据清洗"""
        print("开始数据清洗...")

        # 确保输出目录存在
        self.output_dir.mkdir(parents=True, exist_ok=True)

        # 获取所有文档文件
        doc_files = list(self.documents_dir.glob("*.*"))
        if not doc_files:
            print("警告: 接口文档目录为空")
            return []

        all_interfaces = []

        # 遍历处理每个文档
        for doc_file in doc_files:
            print(f"处理文档: {doc_file.name}")
            interfaces = self._process_document(doc_file)
            all_interfaces.extend(interfaces)

        # 生成输出文件名
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        output_file = self.output_dir / f"cleaned_{timestamp}.json"

        # 保存结果
        with open(output_file, 'w', encoding='utf-8') as f:
            json.dump(all_interfaces, f, ensure_ascii=False, indent=2)

        print(f"数据清洗完成，输出文件: {output_file}")
        print(f"共提取 {len(all_interfaces)} 个接口")

        return all_interfaces

    def _process_document(self, file_path: Path) -> List[Dict[str, Any]]:
        """处理单个文档"""
        # 读取文档内容
        with open(file_path, 'r', encoding='utf-8') as f:
            content = f.read()

        # 计算文件哈希
        file_hash = hashlib.md5(content.encode()).hexdigest()

        # 构建提示词
        user_prompt = f"请分析以下API文档并转换为标准JSON格式：\n\n{content}"

        # 调用 LLM
        result = self.llm_client.structured_output(
            self.SYSTEM_PROMPT,
            user_prompt,
            "包含所有端点的JSON数组"
        )

        # 处理结果
        interfaces = result if isinstance(result, list) else [result]

        # 补充元数据
        for interface in interfaces:
            interface['filename'] = file_path.name
            interface['file_type'] = file_path.suffix
            interface['file_hash'] = file_hash
            interface['uploaded_at'] = datetime.utcnow().isoformat()
            interface['created_at'] = datetime.utcnow().isoformat()
            interface['updated_at'] = datetime.utcnow().isoformat()

        return interfaces
```

### 测试策略

#### 单元测试
- 测试 LLM 客户端初始化
- 测试 LLM 调用
- 测试 JSON 响应解析
- 测试文件哈希计算

#### 集成测试
- 测试完整清洗流程
- 测试多文档处理
- 测试输出文件格式

## Task Metadata

- **File**: `llm_client.py`, `data_cleaner.py`
- **Purpose**: 实现 LLM 客户端和数据清洗节点
- **Leverage**: config_loader.py 配置加载
- **Requirements**: PRD 4.4 接口文档清洗节点、验收标准 6.1

**Prompt**:
```
Role: Python 后端开发工程师
Task: 实现 LLM 客户端和数据清洗节点，支持调用 MiniMax abab6.5-chat 提取标准化接口信息
Restrictions:
  - LLMClient 使用 OpenAI 兼容接口 (base_url=https://api.minimax.chat/v1)
  - structured_output() 方法支持 JSON 格式响应解析
  - DataCleaner.run() 解析 api_documents/ 目录，输出到 cleaned_data/
  - 每条接口数据包含 25 个标准字段 (endpoint_path, http_method 等)
Success:
  - LLMClient.structured_output() 正确调用 API 并解析 JSON 响应
  - DataCleaner.run() 生成 cleaned_xxx.json 文件
  - 提取的接口信息符合 CleanedAPIData 数据模型
  - 文件哈希计算正确，输出目录自动创建
```

## 依赖关系

### 外部依赖
- openai: LLM 调用
- hashlib: 文件哈希

### 任务依赖
- 依赖 #002 配置文件实现完成
- 依赖 #003 接口文档解析器完成

## 工作量估算

- **Size**: L
- **Hours**: 8-12 小时
- **Risk**: High

## 验收标准

### 功能验收
- [ ] 能解析 api_documents 目录下所有文档
- [ ] 能调用 LLM 提取接口信息
- [ ] 提取结果包含必填字段
- [ ] 能计算文件哈希
- [ ] 输出标准化 JSON 文件
- [ ] 输出文件保存到 cleaned_data 目录

### 质量验收
- [ ] LLM API 调用失败有重试机制
- [ ] 错误文档不影响其他文档处理
- [ ] 输出格式符合数据模型定义

### 完成定义
- [ ] 代码已提交
- [ ] 单元测试通过
- [ ] 集成测试通过
- [ ] 能正确清洗示例接口文档
