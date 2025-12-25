---
name: 接口文档解析器
status: in-progress
created: 2025-12-25T17:55:38Z
updated: 2025-12-25T23:50:00Z
github: "https://github.com/qianmai-healthy/Interface-test-script/issues/3"
depends_on: ["001"]
parallel: false
deprecated: false
documentation:
  analysis: .claude/epics/api-test-framework/issues#3/analysis.md
  progress: .claude/epics/api-test-framework/issues#3/progress.md
  tests: .claude/epics/api-test-framework/issues#3/tests/
last_sync: 2025-12-25T23:50:00Z
completion: 100
commit: 1b07048
---

# 接口文档解析器

## 功能特性

实现多格式接口文档解析器，支持 OpenAPI、Postman Collection 和 Markdown 三种格式。

### 核心功能
- OpenAPI 3.0 YAML/JSON 格式解析
- Postman Collection v2.1 格式解析
- Markdown API 文档解析
- 统一接口信息输出

### 用户价值
用户可以将不同格式的接口文档放入 `api_documents/` 目录，框架自动识别并解析所有支持的格式。

## 用户操作流程

1. 用户将接口文档放入 `api_documents/` 目录
2. 支持的格式：
   - `*.yaml` / `*.yml` - OpenAPI YAML 格式
   - `*.json` - OpenAPI JSON 或 Postman 格式
   - `*.md` - Markdown 格式
3. 运行框架，数据清洗节点自动解析所有文档

## 技术详情

### 实现计划

**Phase 1: 解析器基类和工厂**
1. 定义解析器接口
2. 创建解析器工厂
3. 注册各格式解析器

**Phase 2: OpenAPI 解析器**
1. 解析 OpenAPI 3.0 规范
2. 提取路径、方法、参数、请求/响应
3. 支持 YAML 和 JSON 格式

**Phase 3: Postman 解析器**
1. 解析 Postman Collection
2. 提取请求信息
3. 转换为统一格式

**Phase 4: Markdown 解析器**
1. 解析 Markdown API 文档
2. 使用正则表达式提取信息
3. 转换为统一格式

### 后端实现

#### 解析器基类 (base_parser.py)

```python
from abc import ABC, abstractmethod
from typing import List, Dict, Any, Optional
from pathlib import Path


class BaseParser(ABC):
    """解析器基类"""

    @abstractmethod
    def parse(self, file_path: Path) -> List[Dict[str, Any]]:
        """解析文件，返回接口信息列表"""
        pass

    @abstractmethod
    def supports(self, file_path: Path) -> bool:
        """检查是否支持该文件"""
        pass


class ParserFactory:
    """解析器工厂"""

    def __init__(self):
        self._parsers: List[BaseParser] = []

    def register_parser(self, parser: BaseParser):
        """注册解析器"""
        self._parsers.append(parser)

    def get_parser(self, file_path: Path) -> Optional[BaseParser]:
        """获取适用的解析器"""
        for parser in self._parsers:
            if parser.supports(file_path):
                return parser
        return None

    def parse_file(self, file_path: Path) -> List[Dict[str, Any]]:
        """解析单个文件"""
        parser = self.get_parser(file_path)
        if parser is None:
            raise ValueError(f"不支持的文件格式: {file_path}")
        return parser.parse(file_path)

    def parse_directory(self, directory: Path) -> List[Dict[str, Any]]:
        """解析目录下所有支持的文件"""
        results = []
        for file_path in directory.iterdir():
            if file_path.is_file():
                try:
                    results.extend(self.parse_file(file_path))
                except Exception as e:
                    print(f"解析失败 {file_path}: {e}")
        return results
```

#### OpenAPI 解析器 (openapi_parser.py)

```python
import yaml
import json
from typing import List, Dict, Any
from pathlib import Path


class OpenAPIParser(BaseParser):
    """OpenAPI 解析器"""

    SUPPORTED_EXTENSIONS = ['.yaml', '.yml', '.json']

    def supports(self, file_path: Path) -> bool:
        return file_path.suffix.lower() in self.SUPPORTED_EXTENSIONS

    def parse(self, file_path: Path) -> List[Dict[str, Any]]:
        # 读取文件
        with open(file_path, 'r', encoding='utf-8') as f:
            if file_path.suffix.lower() == '.json':
                spec = json.load(f)
            else:
                spec = yaml.safe_load(f)

        # 解析 paths
        interfaces = []
        paths = spec.get('paths', {})

        for path, methods in paths.items():
            for method, details in methods.items():
                if method.upper() in ['GET', 'POST', 'PUT', 'DELETE', 'PATCH']:
                    interface = {
                        'endpoint_path': path,
                        'http_method': method.upper(),
                        'endpoint_summary': details.get('summary', ''),
                        'endpoint_description': details.get('description', ''),
                        'request_parameters': self._extract_parameters(details),
                        'request_body_schema': self._extract_request_body(details),
                        'response_schemas': self._extract_responses(details),
                        'tags': details.get('tags', []),
                        'document_format': 'openapi',
                        'api_version': spec.get('openapi', '3.0.0'),
                    }
                    interfaces.append(interface)

        return interfaces

    def _extract_parameters(self, details: Dict) -> List[Dict]:
        """提取参数"""
        params = []
        for param in details.get('parameters', []):
            params.append({
                'name': param.get('name'),
                'in': param.get('in'),
                'type': param.get('schema', {}).get('type', 'string'),
                'required': param.get('required', False),
                'description': param.get('description', ''),
            })
        return params

    def _extract_request_body(self, details: Dict) -> Dict:
        """提取请求体"""
        body = details.get('requestBody', {})
        content = body.get('content', {})
        for content_type, schema_obj in content.items():
            if 'application/json' in content_type:
                return schema_obj.get('schema', {})
        return {}

    def _extract_responses(self, details: Dict) -> Dict:
        """提取响应"""
        responses = {}
        for status, response in details.get('responses', {}).items():
            content = response.get('content', {})
            for content_type, schema_obj in content.items():
                if 'application/json' in content_type:
                    responses[status] = schema_obj.get('schema', {})
                    break
        return responses
```

#### Markdown 解析器 (markdown_parser.py)

```python
import re
from typing import List, Dict, Any
from pathlib import Path


class MarkdownParser(BaseParser):
    """Markdown API 解析器"""

    def supports(self, file_path: Path) -> bool:
        return file_path.suffix.lower() == '.md'

    def parse(self, file_path: Path) -> List[Dict[str, Any]]:
        with open(file_path, 'r', encoding='utf-8') as f:
            content = f.read()

        interfaces = []

        # 解析 API 定义模式
        # 模式1: ### METHOD /path
        # 模式2: **Method:** GET
        pattern = r'(?:###\s+)?([A-Z]+)\s+(/[^\s]+)'

        matches = re.findall(pattern, content)

        for method, path in matches:
            interface = {
                'endpoint_path': path,
                'http_method': method,
                'endpoint_summary': self._extract_summary(content, path),
                'endpoint_description': '',
                'request_parameters': [],
                'request_body_schema': {},
                'response_schemas': {},
                'tags': [],
                'document_format': 'markdown',
                'api_version': '1.0.0',
            }
            interfaces.append(interface)

        return interfaces

    def _extract_summary(self, content: str, path: str) -> str:
        """提取 API 描述"""
        # 查找 path 后的描述文本
        pattern = rf'{re.escape(path)}[^\n]*\n(.*?)(?=\n###|\n##|\Z)'
        match = re.search(pattern, content, re.DOTALL)
        if match:
            summary_block = match.group(1).strip()
            lines = summary_block.split('\n')
            for line in lines:
                line = line.strip().lstrip('-*')
                if line and not line.startswith('**'):
                    return line[:100]
        return ''
```

### 测试策略

#### 单元测试
- 测试 OpenAPI YAML 解析
- 测试 OpenAPI JSON 解析
- 测试 Postman Collection 解析
- 测试 Markdown 解析
- 测试工厂选择正确解析器
- 测试错误处理

#### 测试数据
- 创建测试用 OpenAPI YAML 文件
- 创建测试用 Postman JSON 文件
- 创建测试用 Markdown 文件

## Task Metadata

- **File**: `doc_parser/`
- **Purpose**: 实现多格式接口文档解析器 (OpenAPI/Postman/Markdown)
- **Leverage**: config_loader.py 配置加载
- **Requirements**: PRD 1.3 核心功能、验收标准 6.1

**Prompt**:
```
Role: Python 后端开发工程师
Task: 创建 doc_parser 目录，实现三个解析器：OpenAPIParser、PostmanParser、MarkdownParser，以及 ParserFactory 工厂类
Restrictions:
  - 每个解析器需继承 BaseParser 抽象类
  - ParserFactory.get_parser() 根据文件扩展名自动选择解析器
  - 解析结果统一为 List[Dict] 格式，包含 endpoint_path、http_method、endpoint_summary 等字段
  - 不支持的格式抛出 ValueError 异常
Success:
  - OpenAPIParser 能解析 OpenAPI 3.0 YAML/JSON 文件
  - PostmanParser 能解析 Postman Collection v2.1 格式
  - MarkdownParser 能用正则表达式提取 Markdown 中的 API 信息
  - ParserFactory.parse_directory() 能递归解析目录下所有支持的文件
  - 单元测试覆盖四种格式的解析
```

## 依赖关系

### 外部依赖
- PyYAML: YAML 解析

### 任务依赖
- 依赖 #001 项目初始化完成

## 工作量估算

- **Size**: M
- **Hours**: 6-8 小时
- **Risk**: Medium

## 验收标准

### 功能验收
- [ ] 支持 OpenAPI YAML 格式解析
- [ ] 支持 OpenAPI JSON 格式解析
- [ ] 支持 Postman Collection 格式解析
- [ ] 支持 Markdown 格式解析
- [ ] 解析器工厂能自动选择正确解析器
- [ ] 解析结果包含完整接口信息

### 质量验收
- [ ] 错误格式有友好提示
- [ ] 支持的文件扩展名正确识别
- [ ] 解析失败不中断程序

### 完成定义
- [ ] 代码已提交
- [ ] 单元测试通过
- [ ] 能正确解析示例文档
