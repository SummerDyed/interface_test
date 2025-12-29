"""
综合测试用例生成器模块

根据清洗后的接口信息生成测试用例，直接输出到 JSON 文件。

核心功能：
1. 从配置文件读取测试提示词
2. 生成四大类测试用例（等价类、边界值、正常流、异常流）
3. 保存为 cases_接口名称.json
4. 每个接口使用独立 LLM 会话，避免干扰
"""

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

from src.llm_client import LLMClient


class ComprehensiveTestGenerator:
    """综合测试用例生成器

    根据接口信息生成测试用例，保存为 JSON 文件。

    Attributes:
        config: 配置字典
        llm_client: LLM 客户端实例
        output_dir: 输出目录
        system_prompt: 测试用例生成提示词
    """

    def __init__(self, config: Dict[str, Any], llm_client: Any) -> None:
        """初始化综合测试用例生成器

        Args:
            config: 配置字典
            llm_client: LLM 客户端实例
        """
        self.config = config
        self.llm_client = llm_client
        self.output_dir = Path("test_cases")

        # 测试服务器地址（从 test_server.url 获取）
        self.base_url = config.get('test_server', {}).get('url', 'http://120.79.173.8:8201')

        # 从配置文件读取测试提示词
        self.system_prompt = self._load_test_prompt()

    def _load_test_prompt(self) -> str:
        """从配置文件加载测试提示词

        Returns:
            测试提示词文本
        """
        default_prompt = """生成API测试用例JSON数组，只包含指定类别。

格式要求：
[{"case_id": "TC001", "title": "...", "category": "equivalence",
  "request": {"method": "GET", "url": "http://172.20.0.14:8082/api/v1/...", "params": {...}},
  "expected": {"status_code": 200, "response": {"code": 0, "data": {"contains": true}}}}]

只输出JSON数组，不要其他文字。"""

        try:
            prompts_config = self.config.get('prompts', {})
            if 'test_prompt' in prompts_config:
                return prompts_config['test_prompt']
            test_config = self.config.get('test', {})
            if 'test_prompt' in test_config:
                return test_config['test_prompt']
            if 'prompt' in test_config:
                return test_config['prompt']
        except Exception:
            pass

        return default_prompt

    def _generate_by_category(
        self,
        api_data: Dict[str, Any],
        category: str,
        count: int,
        retry_count: int = 0
    ) -> List[Dict[str, Any]]:
        """按类别生成指定数量的测试用例

        Args:
            api_data: API数据
            category: 用例类别
            count: 需要生成的用例数量
            retry_count: 当前重试次数

        Returns:
            该类别的测试用例列表
        """
        max_retry = 5  # 增加重试次数
        user_prompt = self._format_api_for_prompt(api_data)

        # 根据类别生成对应的提示词
        if category == 'equivalence':
            prompt = f"""{user_prompt}

# 任务：生成 {count} 个等价类测试用例

## 关键要求（必须遵守）：
1. 【必须】所有用例必须包含必填参数（required标记的参数），使用具体有效值
2. 【禁止】只使用API文档中定义的参数，禁止添加未定义的参数（如page/pageSize等）
3. 每个查询参数设计有效值和无效值的用例
4. 枚举类型参数必须测试所有枚举值
5. 设计至少 {max(3, count//3)} 个多条件组合查询
6. 每个用例必须有独特的参数组合

## 必填参数处理规则（严格遵守）：
- 每个用例必须包含所有必填参数（查看API文档中required字段）
- 必填参数使用具体有效值（不是变量名或占位符）

## 禁止使用的参数：
- 分页参数（page, pageSize）：只有列表类API才需要
- 与当前API无关的参数
- 只使用当前API的request_parameters中定义的参数

## expected 断言规则（严格遵守）：
- 成功时：status_code=200, response.code=0
- response.data 必须使用验证规则，不能用具体数字：
  * data 是对象：用 "exists"
  * data 中的数组：用 "array_length>=1" 或 "array_length>=0"
  * data 中的数字：用 ">0"
  * **绝对禁止**臆测字段名（total, list, items, availability_list 等）

## 输出格式：
```json
[
  {{
    "case_id": "TC001",
    "title": "场景描述",
    "category": "equivalence",
    "request": {{"method": "GET", "url": "...", "params": {{"参数名": "参数值"}}}},
    "expected": {{
      "status_code": 200,
      "response": {{
        "code": 0,
        "data": "exists"
      }}
    }}
  }}
]
```

- 生成 {count} 个用例
- 只返回JSON数组，不要其他文字
"""
        elif category == 'boundary':
            prompt = f"""{user_prompt}

# 任务：生成 {count} 个边界值测试用例

## 关键要求（必须遵守）：
1. 【必须】所有用例必须包含必填参数（required标记的参数），使用具体有效值
2. 【禁止】只测试API文档中定义的参数的边界值，禁止添加未定义的参数
3. 数值参数：测试0、负数、超大值(如99999)
4. 字符串参数：测试空字符串""
5. 枚举参数：测试无效枚举值

## 必填参数处理规则（严格遵守）：
- 每个用例必须包含所有必填参数（查看API文档中required字段）
- 必填参数使用具体有效值（不是变量名或占位符）

## 禁止使用的参数：
- 分页参数（page, pageSize）：只有列表类API才需要测试边界值
- 与当前API无关的参数
- 只测试当前API的request_parameters中定义的参数

## expected 断言要求（必须遵守）：
- 边界值错误时 status_code 为 400
- response.code 为 40001 或其他错误码
- response.message 必须包含错误描述关键词（如"参数错误"、"无效"、"超出范围"）
- response.data 视情况可为空 {{}} 或包含具体验证

## 输出格式示例：
```json
{{
  "case_id": "TC001",
  "title": "参数为零值",
  "category": "boundary",
  "request": {{"method": "GET", "url": "...", "params": {{"参数名": 0}}}},
  "expected": {{
    "status_code": 400,
    "response": {{
      "code": 40001,
      "message": "参数错误",
      "data": {{}}
    }}
  }}
}}
```

- 生成 {count} 个用例，一个不能少
- 返回纯JSON数组格式
- 不要有任何其他文字或说明
"""
        elif category == 'normal':
            prompt = f"""{user_prompt}

# 任务：生成 {count} 个正常流测试用例

## 关键要求（必须遵守）：
1. 【必须】所有用例必须包含必填参数（required标记的参数），使用具体有效值
2. 【禁止】只使用API文档中定义的参数，禁止添加未定义的参数
3. 单条件查询：每个参数至少1个有效值用例
4. 多条件组合：设计至少 {max(3, count//2)} 个组合查询

## 必填参数处理规则（严格遵守）：
- 每个用例必须包含所有必填参数（查看API文档中required字段）
- 必填参数使用具体有效值（不是变量名或占位符）

## 禁止使用的参数：
- 分页参数（page, pageSize）：只有列表类API才需要
- 与当前API无关的参数
- 只使用当前API的request_parameters中定义的参数

## expected 断言规则（严格遵守）：
- 成功时：status_code=200, response.code=0
- response.data 必须使用验证规则，不能用具体数字：
  * data 是对象：用 "exists"
  * data 中的数组：用 "array_length>=1" 或 "array_length>=0"
  * data 中的数字：用 ">0"
  * **绝对禁止**臆测字段名（total, list, items 等）

## 输出格式：
```json
[
  {{
    "case_id": "TC001",
    "title": "场景描述",
    "category": "normal",
    "request": {{"method": "GET", "url": "...", "params": {{"参数名": "参数值"}}}},
    "expected": {{
      "status_code": 200,
      "response": {{
        "code": 0,
        "data": "exists"
      }}
    }}
  }}
]
```

- 生成 {count} 个用例
- 只返回JSON数组，不要其他文字
"""
        else:  # abnormal
            prompt = f"""{user_prompt}

# 任务：生成 {count} 个异常流测试用例

## 关键要求（必须遵守）：
1. 【必须】所有用例必须包含必填参数（required标记的参数），使用具体有效值
2. 【禁止】只测试API文档中定义的参数的异常情况，禁止添加未定义的参数
3. 参数类型错误：数字字段传入字符串
4. 参数值无效：使用不在枚举范围内的值
5. 参数超范围：使用超过maximum的值
6. 每种异常类型至少1个用例

## 必填参数处理规则（严格遵守）：
- 每个用例必须包含所有必填参数（查看API文档中required字段）
- 必填参数使用具体有效值（不是变量名或占位符）

## 禁止使用的参数：
- 分页参数（page, pageSize）：只有列表类API才需要测试异常
- 与当前API无关的参数
- 只测试当前API的request_parameters中定义的参数

## expected 断言要求（必须遵守）：
- 参数类型错误：status_code=400, code=40001, message包含"类型"
- 参数值无效：status_code=400, code=40001, message包含"无效"
- 参数超范围：status_code=400, code=40001, message包含"超出范围"
- response.data 视情况可为空 {{}} 或包含具体验证

## 输出格式示例：
```json
{{
  "case_id": "TC001",
  "title": "参数类型错误",
  "category": "abnormal",
  "request": {{"method": "GET", "url": "...", "params": {{"参数名": "字符串"}}}},
  "expected": {{
    "status_code": 400,
    "response": {{
      "code": 40001,
      "message": "参数类型错误",
      "data": {{}}
    }}
  }}
}}
```

- 生成 {count} 个用例，一个不能少
- 返回纯JSON数组格式
- 不要有任何其他文字或说明
"""

        # 使用 LLM 生成
        client = LLMClient(self.config)
        try:
            result = client.structured_output(
                self.system_prompt,
                prompt,
                f"返回包含 {count} 个用例的JSON数组，每用例含case_id,title,category,request,expected",
                limit_type='test_generate'
            )

            # 处理返回结果
            if isinstance(result, list):
                test_cases = result
            elif isinstance(result, dict):
                test_cases = self._extract_test_cases(result)
            else:
                test_cases = []

            # 裁剪或填充到指定数量
            if len(test_cases) > count:
                test_cases = test_cases[:count]
            elif len(test_cases) < count:
                # 数量不足，触发重试
                if retry_count < max_retry - 1:
                    print(f"  警告: {category} 只生成 {len(test_cases)}/{count} 个用例，重试 ({retry_count + 1}/{max_retry})...")
                    return self._generate_by_category(api_data, category, count, retry_count + 1)
                else:
                    # 重试次数用尽，生成补充用例（这是最后手段）
                    missing = count - len(test_cases)
                    print(f"  警告: {category} 重试后仍只有 {len(test_cases)} 个，补充 {missing} 个...")
                    supplement_cases = self._generate_supplement_cases(api_data, category, missing, test_cases)
                    test_cases.extend(supplement_cases)

            # 修复URL
            test_cases = self._fix_case_urls(test_cases, api_data)
            return test_cases

        except Exception as e:
            if retry_count < max_retry - 1:
                print(f"  生成失败: {e}，重试 ({retry_count + 1}/{max_retry})...")
                return self._generate_by_category(api_data, category, count, retry_count + 1)
            return []

    def _generate_supplement_cases(
        self,
        api_data: Dict[str, Any],
        category: str,
        missing: int,
        existing_cases: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """生成补充用例（当LLM返回不足时）

        Args:
            api_data: API数据
            category: 用例类别
            missing: 缺失数量
            existing_cases: 已存在的用例

        Returns:
            补充的用例列表
        """
        supplement_cases = []
        endpoint_path = api_data.get('endpoint_path', '')
        http_method = api_data.get('http_method', '').upper()
        request_params = api_data.get('request_parameters', {})

        # 获取基础URL
        base_url = self.base_url.rstrip('/')
        full_path = endpoint_path
        config_base_path = self.config.get('llm', {}).get('base_path', '')
        if config_base_path:
            if not endpoint_path.startswith(config_base_path):
                full_path = config_base_path.rstrip('/') + '/' + endpoint_path.lstrip('/')
        full_url = f"{base_url}{full_path}"

        # 根据类别生成补充用例
        start_id = len(existing_cases) + 1

        # 动态生成通用补充用例模板
        supplement_templates = self._build_generic_templates(api_data, category)

        for i in range(min(missing, len(supplement_templates))):
            template = supplement_templates[i]
            case = {
                "case_id": f"{category[:3].upper()}{start_id + i:03d}",
                "title": f"{template['desc']}",
                "category": category,
                "description": f"补充用例：{template['desc']}",
                "priority": "P2",
                "request": {
                    "method": http_method,
                    "url": full_url,
                    "headers": {"Content-Type": "application/json"},
                    "params": template.get("params", {}),
                    "body": None if http_method in ['GET', 'DELETE'] else {}
                },
                "expected": {
                    "status_code": 200 if category == 'normal' else 400,
                    "response": {"code": 0 if category == 'normal' else 40001}
                }
            }
            supplement_cases.append(case)

        return supplement_cases

    def _build_generic_templates(self, api_data: Dict[str, Any], category: str) -> List[Dict[str, Any]]:
        """根据API参数动态生成通用补充用例模板

        Args:
            api_data: API数据
            category: 用例类别

        Returns:
            用例模板列表
        """
        request_params = api_data.get('request_parameters', {})
        http_method = api_data.get('http_method', '').upper()
        templates = []

        # 提取参数信息
        params_info = self._extract_params_for_templates(request_params)

        # 获取常见的参数名（用于边界值测试）
        param_names = list(params_info.keys())

        if category == 'equivalence':
            # 等价类补充用例 - 基于实际参数
            templates = [
                {"params": {}, "desc": "无参数查询"},
            ]
            # 添加参数中的可选枚举值测试（如果有枚举参数）
            for param_name, param_info in params_info.items():
                if param_info.get('enum_values'):
                    first_enum = param_info['enum_values'][0]
                    templates.append({
                        "params": {param_name: first_enum},
                        "desc": f"测试{param_name}枚举值{first_enum}"
                    })
                    break

        elif category == 'boundary':
            # 边界值补充用例 - 基于实际参数类型
            templates = []
            first_numeric_param = None
            first_string_param = None

            for param_name, param_info in params_info.items():
                ptype = param_info.get('type', 'string')
                if not first_numeric_param and ptype in ['integer', 'number']:
                    first_numeric_param = param_name
                if not first_string_param and ptype == 'string':
                    first_string_param = param_name

            # 数值参数边界
            if first_numeric_param:
                templates.extend([
                    {"params": {first_numeric_param: 0}, "desc": f"{first_numeric_param}为零值"},
                    {"params": {first_numeric_param: -1}, "desc": f"{first_numeric_param}为负数"},
                    {"params": {first_numeric_param: 99999}, "desc": f"{first_numeric_param}为超大值"},
                ])
            else:
                # 无数值参数时使用通用示例
                templates = [
                    {"params": {"id": 0}, "desc": "ID为零值"},
                    {"params": {"id": -1}, "desc": "ID为负数"},
                    {"params": {"id": 99999}, "desc": "ID为超大值"},
                ]

            # 字符串参数边界
            if first_string_param:
                templates.append({"params": {first_string_param: ""}, "desc": f"{first_string_param}为空字符串"})

        elif category == 'normal':
            # 正常流补充用例
            templates = [
                {"params": {}, "desc": "无参数查询"},
            ]

        else:  # abnormal
            # 异常流补充用例 - 基于参数类型
            templates = []
            first_numeric_param = None

            for param_name, param_info in params_info.items():
                if param_info.get('type') in ['integer', 'number'] and not first_numeric_param:
                    first_numeric_param = param_name
                    break

            if first_numeric_param:
                templates = [
                    {"params": {first_numeric_param: "not_a_number"}, "desc": f"{first_numeric_param}类型错误"},
                    {"params": {first_numeric_param: -999999}, "desc": f"{first_numeric_param}超范围值"},
                ]
            else:
                templates = [
                    {"params": {"id": "invalid"}, "desc": "ID类型错误"},
                    {"params": {"id": -999999}, "desc": "ID超范围值"},
                ]

            # 添加无效枚举值测试（如果有）
            for param_name, param_info in params_info.items():
                if param_info.get('enum_values'):
                    invalid_value = "invalid_" + param_name
                    templates.append({
                        "params": {param_name: invalid_value},
                        "desc": f"{param_name}无效枚举值"
                    })
                    break

        return templates[:15]  # 最多15个模板

    def _extract_params_for_templates(self, request_params: Any) -> Dict[str, Dict]:
        """提取参数信息用于生成模板

        Args:
            request_params: 请求参数

        Returns:
            参数信息字典
        """
        params_info = {}

        # 情况1: schema.properties 格式
        if isinstance(request_params, dict):
            if 'schema' in request_params and 'properties' in request_params.get('schema', {}):
                schema = request_params['schema']
                for field_name, field_schema in schema.get('properties', {}).items():
                    params_info[field_name] = {
                        'type': field_schema.get('type', 'string'),
                        'enum_values': field_schema.get('enum', []),
                        'required': field_name in schema.get('required', []),
                    }
                return params_info

            # path_params, query_params, body_params 格式
            for param_type in ['path_params', 'query_params', 'body_params', 'headers']:
                params = request_params.get(param_type, [])
                if isinstance(params, list):
                    for p in params:
                        if isinstance(p, dict):
                            params_info[p.get('name', '')] = {
                                'type': p.get('type', 'string'),
                                'enum_values': p.get('enum', []),
                                'required': p.get('required', False),
                            }

        # 情况2: list 格式（OpenAPI标准）
        if isinstance(request_params, list):
            for param in request_params:
                if isinstance(param, dict):
                    # 有 fields 字段
                    if 'fields' in param:
                        fields = param.get('fields', [])
                        for field in fields:
                            if isinstance(field, dict):
                                params_info[field.get('name', '')] = {
                                    'type': field.get('type', 'string'),
                                    'enum_values': field.get('enum', []),
                                    'required': field.get('required', False),
                                }
                    # 有 schema.properties
                    elif 'schema' in param and 'properties' in param.get('schema', {}):
                        schema = param.get('schema', {})
                        for field_name, field_schema in schema.get('properties', {}).items():
                            if isinstance(field_schema, dict):
                                params_info[field_name] = {
                                    'type': field_schema.get('type', 'string'),
                                    'enum_values': field_schema.get('enum', []),
                                    'required': field_name in schema.get('required', []),
                                }

        return params_info

    def _count_api_params(self, api_data: Dict[str, Any]) -> int:
        """统计API参数数量

        Args:
            api_data: API 数据字典

        Returns:
            参数总数
        """
        request_params = api_data.get('request_parameters', [])
        params_info = self._extract_params_for_templates(request_params)
        return max(len(params_info), 5)  # 最少5个参数

    def generate(self, api_data: Dict[str, Any]) -> List[Dict[str, Any]]:
        """生成测试用例

        Args:
            api_data: 清洗后的 API 数据字典

        Returns:
            测试用例列表（每个类别8-10个）
        """
        # 分析API参数数量，动态调整用例数量
        request_params = api_data.get('request_parameters', [])
        param_count = self._count_api_params(api_data)

        # 根据参数数量调整用例数量（最少每类8个，最多每类12个）
        base_count = max(8, min(12, param_count // 2 + 4))

        # 按类别分别生成，确保每类有足够的用例
        category_counts = {
            'equivalence': base_count,   # 等价类
            'boundary': base_count,      # 边界值
            'normal': base_count - 2,    # 正常流略少
            'abnormal': base_count,      # 异常流
        }

        all_cases = []
        for category, count in category_counts.items():
            cases = self._generate_by_category(api_data, category, count)
            # 重新编号 case_id
            for i, case in enumerate(cases):
                case['case_id'] = f"{category[:3].upper()}{i+1:03d}"
            all_cases.extend(cases)
            print(f"    -> {category}: 生成了 {len(cases)} 个用例")

        # 智能去重：只去除 request.params 完全相同的用例（真正的参数组合重复）
        seen_params = set()
        unique_cases = []
        for case in all_cases:
            params = case.get('request', {}).get('params', {})
            # 将 params 转换为可哈希的字符串
            params_key = json.dumps(params, sort_keys=True, default=str)
            if params_key not in seen_params:
                seen_params.add(params_key)
                unique_cases.append(case)

        print(f"    -> 去重: {len(all_cases)} -> {len(unique_cases)} 个用例")
        return unique_cases

    def _fix_case_urls(self, test_cases: List[Dict[str, Any]], api_data: Dict[str, Any]) -> List[Dict[str, Any]]:
        """修复测试用例中的 URL，添加完整路径前缀

        Args:
            test_cases: 测试用例列表
            api_data: API 数据字典

        Returns:
            修复后的测试用例列表
        """
        import re
        endpoint_path = api_data.get('endpoint_path', '')
        # 优先使用配置文件中的 base_path（test_server 或 llm），其次使用数据中的 base_path
        config_base_path = self.config.get('test_server', {}).get('base_path', '')
        if not config_base_path:
            config_base_path = self.config.get('llm', {}).get('base_path', '')
        data_base_path = api_data.get('base_path', '')

        # 处理 endpoint_path，确保包含 /api/v1/ 前缀
        if endpoint_path.startswith('/v1/') and not endpoint_path.startswith('/api/v1/'):
            endpoint_path = '/api' + endpoint_path

        # 拼接数据中的 base_path（如果有）
        if data_base_path:
            if not endpoint_path.startswith(data_base_path):
                endpoint_path = data_base_path.rstrip('/') + '/' + endpoint_path.lstrip('/')

        # 最后拼接配置文件中的 base_path
        full_path = endpoint_path
        if config_base_path:
            if not endpoint_path.startswith(config_base_path):
                full_path = config_base_path.rstrip('/') + '/' + endpoint_path.lstrip('/')
            else:
                full_path = endpoint_path

        # 构建完整 URL
        base_url = self.base_url.rstrip('/')
        full_url = f"{base_url}{full_path}"

        # 提取路径参数及其示例值
        path_params = self._extract_path_params(endpoint_path)

        fixed_cases = []
        for case in test_cases:
            case = dict(case)  # 复制一份
            request = case.get('request', {})
            if request:
                # 替换 URL，并替换路径参数
                if 'url' in request:
                    url = full_url
                    # 替换路径参数
                    for param_name, param_value in path_params.items():
                        url = url.replace(f'{{{param_name}}}', str(param_value))
                    request['url'] = url
                case['request'] = request
            fixed_cases.append(case)

        return fixed_cases

    def _extract_path_params(self, endpoint_path: str) -> Dict[str, str]:
        """从路径中提取参数名和示例值

        Args:
            endpoint_path: API 路径，如 /api/v1/nurse/{nurseId}/availability

        Returns:
            参数名字典
        """
        params = {}
        import re
        param_matches = re.findall(r'\{(\w+)\}', endpoint_path)
        for i, param_name in enumerate(param_matches):
            # 根据参数类型提供示例值
            if 'Id' in param_name or 'id' in param_name:
                params[param_name] = '123'
            elif 'date' in param_name.lower():
                params[param_name] = '2023-10-01'
            else:
                params[param_name] = 'value'
        return params

    def _format_api_for_prompt(self, api_data: Dict[str, Any]) -> str:
        """格式化 API 信息用于提示词

        Args:
            api_data: API 数据字典

        Returns:
            格式化的 API 描述文本
        """
        request_params = api_data.get('request_parameters', {})
        status_codes = api_data.get('response_status_codes', api_data.get('status_codes', {}))
        test_hints = api_data.get('test_hints', {})
        tags = api_data.get('tags', [])
        category = api_data.get('category', '')

        # 识别接口类型
        http_method = api_data.get('http_method', '').upper()
        is_query = http_method == 'GET'
        endpoint_path = api_data.get('endpoint_path', '')

        # 判断是否为分页查询接口
        has_pagination = 'page' in str(request_params) or 'pageSize' in str(request_params) or 'limit' in str(request_params)

        # 格式化请求参数
        params_text = ""
        if isinstance(request_params, dict):
            all_params = []
            for param_type in ['path_params', 'query_params', 'body_params', 'headers']:
                params = request_params.get(param_type, [])
                if params:
                    param_type_name = param_type.replace('_params', '').upper()
                    for p in params:
                        required = '必填' if p.get('required') else '可选'
                        all_params.append(f"  [{param_type_name}] {p.get('name', '')} - {p.get('description', '')} (类型: {p.get('type', 'any')}, {required})")
            params_text = "\n".join(all_params)
        elif isinstance(request_params, list):
            all_params = []
            for param in request_params:
                if isinstance(param, dict):
                    # 情况1: 有 fields 字段
                    if 'fields' in param:
                        fields = param.get('fields', [])
                        param_type = param.get('in', 'query').upper()
                        param_name = param.get('name', '')
                        param_desc = param.get('description', '')
                        all_params.append(f"  [{param_type}] {param_name} - {param_desc}")
                        all_params.append(f"    包含以下字段:")
                        for field in fields:
                            field_name = field.get('name', '')
                            field_desc = field.get('description', '')
                            field_type = field.get('type', 'any')
                            field_enum = field.get('enum', [])
                            required = '必填' if field.get('required') else '可选'
                            if field_enum:
                                all_params.append(f"      - {field_name} ({field_type}, 可选值: {', '.join(field_enum)}, {required}) - {field_desc}")
                            else:
                                all_params.append(f"      - {field_name} ({field_type}, {required}) - {field_desc}")
                    # 情况2: 有 schema.properties（OpenAPI 标准格式）
                    elif 'schema' in param and 'properties' in param.get('schema', {}):
                        schema = param.get('schema', {})
                        param_type = param.get('in', 'query').upper()
                        param_name = param.get('name', 'query')
                        param_desc = param.get('description', '查询参数')
                        all_params.append(f"  [{param_type}] {param_name} - {param_desc}")
                        all_params.append(f"    包含以下字段:")
                        for field_name, field_schema in schema.get('properties', {}).items():
                            if isinstance(field_schema, dict):
                                field_desc = field_schema.get('description', '')
                                field_type = field_schema.get('type', 'any')
                                field_enum = field_schema.get('enum', [])
                                field_example = field_schema.get('example', '')
                                required = '必填' if field_name in schema.get('required', []) else '可选'
                                if field_enum:
                                    enum_examples = ', '.join(str(e) for e in field_enum)
                                    all_params.append(f"      - {field_name} ({field_type}, 可选值: [{enum_examples}], {required}) - {field_desc}")
                                    if field_example:
                                        all_params.append(f"        示例值: {field_example}")
                                else:
                                    all_params.append(f"      - {field_name} ({field_type}, {required}) - {field_desc}")
                                    if field_example:
                                        all_params.append(f"        示例值: {field_example}")
                    # 情况3: 普通参数
                    else:
                        param_type = param.get('in', 'query').upper()
                        required = '必填' if param.get('required') else '可选'
                        all_params.append(f"  [{param_type}] {param.get('name', '')} - {param.get('description', '')} (类型: {param.get('type', 'any')}, {required})")
            params_text = "\n".join(all_params) if all_params else json.dumps(request_params, ensure_ascii=False, indent=2)

        # 构建接口类型提示
        interface_type_hint = ""
        if is_query:
            interface_type_hint = "\n## 接口类型：查询类接口\n重点验证：筛选条件、分页参数、数据完整性、返回字段结构"
            if has_pagination:
                interface_type_hint += "\n- 分页参数：page=1正常、page=0/负数、超大页码、pageSize边界值"
            interface_type_hint += "\n- 筛选参数：必须为每个查询字段设计有效值和无效值的用例"
            interface_type_hint += "\n- 组合查询：设计多条件组合查询用例"
        else:
            interface_type_hint = "\n## 接口类型：写操作接口\n重点验证：必填参数、唯一性约束、关联业务规则、权限校验"

        # 构建响应信息提示
        response_info = api_data.get('response_schema', api_data.get('response_structure', {}))
        response_hint = ""

        # 检测是否为单一对象查询（路径中有参数如 {nurseId}）
        has_path_params = '{' in endpoint_path

        if response_info:
            response_hint = f"\n## 响应结构信息\n{json.dumps(response_info, ensure_ascii=False, indent=2)}"
        elif has_path_params:
            # 单一对象查询接口 - 如 /api/v1/nurse/{nurseId}/availability
            response_hint = """
## 响应结构信息
这是一个查询单个对象（或工作日历）的接口，data 返回对象结构：
- data 是对象，包含技师信息和工作时间安排
- 不要臆测字段名，使用通用验证规则

## 响应验证规则（必须严格遵守）
- success 时：status_code=200, response.code=0
- response.data 是对象，使用以下验证方式：
  * data 本身用 "exists"
  * data 中的数字字段用 ">0"
  * data 中的数组用 "array_length>=0"
- **绝对禁止**在 expected 中臆测字段名（如 total, list, items, availability_list 等）
"""
        else:
            # 列表查询接口
            response_hint = """
## 响应结构信息
这是一个列表查询接口：
- 返回 data 包含列表数据
## 响应验证规则（必须严格遵守）
- success 时：status_code=200, response.code=0
- response.data 使用以下验证方式：
  * 列表字段用 "array_length>=1" 或 "array_length>=0"
  * 不要臆测具体字段名
- **绝对禁止**臆测不存在的字段名
"""

        return f"""
# API 接口信息

## 基本信息
- 路径: {endpoint_path}
- 方法: {http_method}
- 概要: {api_data.get('endpoint_summary', '')}
- 描述: {api_data.get('endpoint_description', '')}
- 标签: {', '.join(tags) if tags else '无'}
- 分类: {category}

## 请求参数
{params_text}{interface_type_hint}{response_hint}

## 响应状态码
{json.dumps(status_codes, ensure_ascii=False, indent=2)}

## 测试提示
{json.dumps(test_hints, ensure_ascii=False, indent=2)}

请根据上述接口信息生成测试用例，确保：
1. 四大类不重复，每个用例设计独特的参数组合
2. 查询类接口重点验证：筛选条件、分页参数、数据完整性、返回字段结构
3. 写操作接口重点验证：必填校验、唯一性、业务规则、权限控制
4. **expected 响应验证规则**：
   - success 时：status_code=200, response.code 可以是 0 或 200（不要预设具体值）
   - success 时只验证 data 存在且结构正确，不要验证具体的 code 值
   - response.data 必须使用通用验证规则：
     * data 是对象用 "exists"
     * data 中的数组用 "array_length>=1" 或 "array_length>=0"
     * data 中的数字用 ">0"
   - **绝对禁止**臆测具体字段名
5. **禁止臆测的响应字段**：
   - 不要写 "total", "list", "items", "availability_list" 等臆测字段
   - 不要写具体数字如 0, 50, 100 作为预期值
   - 只使用通用验证规则
"""

    def _extract_test_cases(self, result: Any) -> List[Dict[str, Any]]:
        """从 LLM 返回结果中提取测试用例

        Args:
            result: LLM 返回的结果

        Returns:
            测试用例列表
        """
        if isinstance(result, list):
            return result
        if isinstance(result, dict):
            # 如果包含 case_id，说明是单个用例对象，放到数组中
            if 'case_id' in result:
                return [result]
            # 尝试多种可能的字段名
            test_cases = result.get('test_cases', [])
            if not test_cases:
                test_cases = result.get('cases', [])
            if not test_cases:
                test_cases = result.get('data', [])
            if not test_cases:
                # 尝试在嵌套字典中查找
                for key in ['result', 'results', 'output', 'response']:
                    nested = result.get(key, {})
                    if isinstance(nested, list):
                        return nested
                    if isinstance(nested, dict) and 'test_cases' in nested:
                        return nested['test_cases']
            return test_cases if isinstance(test_cases, list) else []
        return []

    def _extract_json(self, content: str) -> str:
        """从模型返回内容中提取 JSON

        Args:
            content: 模型返回的原始内容

        Returns:
            提取的 JSON 字符串
        """
        import re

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

        Args:
            text: 要搜索的文本
            open_char: opening bracket
            close_char: closing bracket

        Returns:
            匹配到的内容，或空字符串
        """
        candidates = []
        i = 0
        while i < len(text):
            if text[i] == open_char:
                depth = 0
                in_string = False
                string_char = None
                j = i
                max_iter = len(text)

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

    def _get_output_filename(self, api_data: Dict[str, Any]) -> str:
        """根据 API 数据生成输出文件名

        命名规则: cases_接口名称.json
        优先使用 endpoint_summary（API文档中的名称），其次使用 endpoint_path

        Args:
            api_data: API 数据字典

        Returns:
            输出文件名
        """
        # 优先使用 endpoint_summary（API文档中的名称，如"技师完整信息列表"）
        summary = api_data.get('endpoint_summary', '').strip()
        if summary:
            # 清理文件名中的非法字符
            import re
            name = re.sub(r'[\\/:*?"<>|\s]', '_', summary)
            return f"cases_{name}.json"

        # 回退到 endpoint_path
        endpoint = api_data.get('endpoint_path', '')
        if endpoint:
            # 清理路径，生成简洁名称
            # /api/v1/nurses/available-time -> nurses_available_time
            name = endpoint.strip('/').replace('/', '_')
            # 移除开头的 api_v1_ 前缀
            if name.startswith('api_v1_'):
                name = name[7:]
            return f"cases_{name}.json"

        # 回退到时间戳命名
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        return f"cases_{timestamp}.json"

    def save_results(
        self,
        cases: List[Dict[str, Any]],
        api_data: Dict[str, Any],
    ) -> Path:
        """保存测试用例到文件

        Args:
            cases: 测试用例列表
            api_data: API 数据字典（用于生成文件名）

        Returns:
            保存的文件路径
        """
        self.output_dir.mkdir(parents=True, exist_ok=True)

        filename = self._get_output_filename(api_data)

        output_data = {
            'test_cases': cases,
            'generated_at': datetime.now(timezone.utc).isoformat(),
            'total_count': len(cases),
            'statistics': self._generate_statistics(cases),
        }

        output_file = self.output_dir / filename
        with open(output_file, 'w', encoding='utf-8') as f:
            json.dump(output_data, f, ensure_ascii=False, indent=2)

        return output_file

    def _generate_statistics(self, cases: List[Dict[str, Any]]) -> Dict[str, Any]:
        """生成用例统计信息

        Args:
            cases: 测试用例列表

        Returns:
            统计信息字典
        """
        categories = {}

        for case in cases:
            category = case.get('category', 'unknown')
            categories[category] = categories.get(category, 0) + 1

        return {
            'by_category': categories,
            'total': len(cases),
        }
