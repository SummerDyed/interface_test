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
from typing import Any, Dict, List, Optional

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

## 重要规则
1. **必须包含所有必填参数**：测试用例的params必须包含API文档中标记为required=true的所有参数
2. **使用文档中的示例值**：必填参数使用文档提供的example值
3. **params是平铺结构**：直接包含所有参数名和值

格式要求：
[{"case_id": "TC001", "title": "...", "category": "equivalence",
  "request": {"method": "GET", "url": "...", "params": {"必填参数1": "示例值1", "必填参数2": "示例值2", "目标测试参数": "测试值"}},
  "expected": {"status_code": 200, "response": {"data": "exists"}}}]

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
        retry_count: int = 0,
        already_generated: Optional[List[Dict[str, Any]]] = None
    ) -> List[Dict[str, Any]]:
        """按类别生成指定数量的测试用例（逐条生成，带多样性控制）

        Args:
            api_data: API数据
            category: 用例类别
            count: 需要生成的用例数量
            retry_count: 当前重试次数
            already_generated: 已生成的用例列表（用于避免重复）

        Returns:
            该类别的测试用例列表
        """
        max_retry = 5
        user_prompt = self._format_api_for_prompt(api_data)
        request_params = api_data.get('request_parameters', {})
        params_info = self._extract_params_for_templates(request_params)
        param_names = list(params_info.keys())

        # 如果没有指定参数名，使用默认列表
        if not param_names:
            param_names = ['param1', 'param2', 'param3', 'param4', 'param5']

        # 计算需要测试的参数索引（每个参数测试一次，循环使用）
        param_indices = [(i % len(param_names)) for i in range(count)]
        unique_param_indices = []
        seen = set()
        for idx in param_indices:
            if idx not in seen:
                seen.add(idx)
                unique_param_indices.append(idx)

        # 如果已生成用例，提取已使用的参数-值组合
        used_combinations = set()
        if already_generated:
            for case in already_generated:
                if case.get('category') == category:
                    params = case.get('request', {}).get('params', {})
                    for pname, pvalue in params.items():
                        used_combinations.add((pname, str(pvalue)))

        # 根据类别生成对应的提示词（每次生成1个用例）
        if category == 'equivalence':
            prompt_template = """{user_prompt}

# 任务：生成第 {idx} 个等价类测试用例

## 参数覆盖规则
- 测试用例针对特定参数进行等价类划分测试
- 其他参数固定使用API文档中定义的example值不变
- 每个用例只改变目标参数的值为枚举值或有效值

## params 构建规则
params 必须包含 API 文档中的全部参数，结构为扁平键值对：
- 目标测试参数 {param_name}：使用枚举值或有效值
- 其他所有参数：使用API文档中该参数定义的 example 值（不要改变）

## 用例命名规则
用例标题应描述具体的业务场景，禁止使用"[参数名]使用[具体值]"这种无意义格式。
应使用有业务含义的描述，如："类目筛选"、"评分范围"、"近距离开放技师"、"高级认证技师"等。

只返回 1 个用例的JSON对象，不要其他文字。
"""
        elif category == 'boundary':
            prompt_template = """{user_prompt}

# 任务：生成第 {idx} 个边界值测试用例

## 参数覆盖规则
- 测试用例针对特定参数进行边界值测试
- 其他参数固定使用API文档中定义的example值不变

## params 构建规则
params 必须包含 API 文档中的全部参数：
- 目标测试参数 {param_name}：设置为边界值
  * 数值类型参数：0, -1, 999999等
  * 字符串/日期类型参数：空字符串 ""
- 其他所有参数：使用API文档中该参数定义的 example 值（不要改变）

## 用例命名规则
用例标题应描述具体的业务场景，禁止使用"[参数名]设为[边界值]"这种无意义格式。
应使用有业务含义的描述，如："最小分页值"、"空开始日期"、"零页码"等。

只返回 1 个用例的JSON对象，不要其他文字。
"""
        elif category == 'normal':
            prompt_template = """{user_prompt}

# 任务：生成第 {idx} 个正常流测试用例

## 参数覆盖规则
- 测试用例验证API在正常输入下的功能
- 其他参数固定使用API文档中定义的example值不变

## params 构建规则
params 必须包含 API 文档中的全部参数：
- 目标测试参数 {param_name}：使用有效值进行正常场景测试
- 其他所有参数：使用API文档中该参数定义的 example 值（不要改变）

## 用例命名规则
用例标题应描述具体的业务场景，禁止使用"正常使用"或"测试参数有效值"这种无意义格式。
应使用有业务含义的描述，如："近距离开放技师"、"高级认证技师"等。

只返回 1 个用例的JSON对象，不要其他文字。
"""
        else:  # abnormal
            prompt_template = """{user_prompt}

# 任务：生成第 {idx} 个异常流测试用例

## 参数覆盖规则
- 测试用例验证API对异常输入的处理
- 其他参数固定使用API文档中定义的example值不变
- 只将目标参数设置为异常值

## params 构建规则
params 必须包含 API 文档中的全部参数：
- 目标测试参数 {param_name}：设置为异常值
  * 必填参数缺失：不传该参数（省略该字段）
  * 类型错误：传字符串给数值参数
  * 无效枚举值：传不在枚举范围内的值
- 其他所有参数：使用API文档中该参数定义的 example 值（不要改变）

## 用例命名规则
用例标题应明确说明业务异常场景，禁止使用"异常流测试"或"测试参数异常"这种无意义格式。
应使用有业务含义的描述，如："无效类目ID"、"缺失必填参数"、"类型错误"等。

只返回 1 个用例的JSON对象，不要其他文字。
"""

        # 使用 LLM 逐条生成
        client = LLMClient(self.config)
        test_cases = []

        for i in range(count):
            # 获取当前要测试的参数名
            param_name = param_names[i % len(param_names)]

            # 格式化已使用的组合列表
            used_list = ", ".join([f"{p}={v}" for p, v in used_combinations]) if used_combinations else "无"

            # 填充提示词模板
            current_prompt = prompt_template.format(
                user_prompt=user_prompt,
                idx=i + 1,
                param_name=param_name,
                used_list=used_list
            )

            try:
                endpoint_path = api_data.get('endpoint_path', 'unknown')
                result = client.structured_output(
                    self.system_prompt,
                    current_prompt,
                    "返回1个用例的JSON对象，包含case_id,title,category,request,expected",
                    limit_type='test_generate',
                    phase=f"测试用例生成-{category}-{endpoint_path}"
                )

                # 处理返回结果
                if isinstance(result, list):
                    case = result[0] if result else None
                elif isinstance(result, dict):
                    case = self._extract_single_case(result)
                else:
                    case = None

                if case:
                    case['case_id'] = f"{category[:3].upper()}{i+1:03d}"
                    # 补充缺失的必填参数
                    case = self._supplement_required_params(case, api_data)
                    test_cases.append(case)
                    # 记录已使用的参数-值组合
                    params = case.get('request', {}).get('params', {})
                    for pname, pvalue in params.items():
                        used_combinations.add((pname, str(pvalue)))
                else:
                    supplement = self._generate_single_supplement(api_data, category, i, param_name)
                    if supplement:
                        test_cases.append(supplement)

            except Exception as e:
                print(f"  生成第 {i+1} 个用例失败: {e}，尝试补充...")
                supplement = self._generate_single_supplement(api_data, category, i, param_name)
                if supplement:
                    test_cases.append(supplement)

        # 修复URL
        test_cases = self._fix_case_urls(test_cases, api_data)
        return test_cases

    def _extract_single_case(self, result: Dict) -> Optional[Dict]:
        """从 LLM 返回结果中提取单个测试用例

        Args:
            result: LLM 返回的结果

        Returns:
            单个测试用例字典
        """
        if isinstance(result, dict):
            # 如果包含 case_id，说明是单个用例对象
            if 'case_id' in result:
                return result
            # 尝试多种可能的字段名
            test_cases = result.get('test_cases', [])
            cases = result.get('cases', [])
            data = result.get('data', [])
            if test_cases and isinstance(test_cases, list):
                return test_cases[0] if test_cases else None
            if cases and isinstance(cases, list):
                return cases[0] if cases else None
            if data and isinstance(data, list):
                return data[0] if data else None
        return None

    def _generate_single_supplement(
        self,
        api_data: Dict[str, Any],
        category: str,
        index: int,
        target_param: str = ""
    ) -> Optional[Dict[str, Any]]:
        """生成单个补充用例

        Args:
            api_data: API数据
            category: 用例类别
            index: 用例索引
            target_param: 目标测试参数名

        Returns:
            补充的用例
        """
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

        # 提取参数信息
        params_info = self._extract_params_for_templates(request_params)

        # 获取必填参数及其示例值，用于补充到所有测试用例
        required_params = self._get_required_params_with_examples(params_info)

        # 根据类别生成补充用例
        case_id = f"{category[:3].upper()}{index+1:03d}"

        if category == 'equivalence':
            # 等价类 - 使用第一个枚举值或空参数
            for param_name, param_info in params_info.items():
                if param_info.get('enum_values'):
                    # 合并必填参数和目标参数
                    test_params = required_params.copy()
                    test_params[param_name] = param_info['enum_values'][0]
                    return {
                        "case_id": case_id,
                        "title": f"测试{param_name}枚举值{param_info['enum_values'][0]}",
                        "category": category,
                        "description": f"补充用例：测试{param_name}枚举值",
                        "priority": "P2",
                        "request": {
                            "method": http_method,
                            "url": full_url,
                            "headers": {"Content-Type": "application/json"},
                            "params": test_params,
                        },
                        "expected": {
                            "status_code": 200,
                            "response": {"code": 0, "data": "exists"}
                        }
                    }
            # 没有枚举值时返回包含必填参数的用例
            return {
                "case_id": case_id,
                "title": "使用必填参数查询",
                "category": category,
                "description": "补充用例：使用必填参数查询",
                "priority": "P2",
                "request": {
                    "method": http_method,
                    "url": full_url,
                    "headers": {"Content-Type": "application/json"},
                    "params": required_params,
                },
                "expected": {
                    "status_code": 200,
                    "response": {"code": 0, "data": "exists"}
                }
            }

        elif category == 'boundary':
            # 边界值 - 测试零值
            first_numeric_param = None
            for param_name, param_info in params_info.items():
                if param_info.get('type') in ['integer', 'number']:
                    first_numeric_param = param_name
                    break

            if first_numeric_param:
                boundary_values = [0, -1]
                value = boundary_values[index % len(boundary_values)]
                titles = {0: "为零值", -1: "为负数"}
                # 合并必填参数和目标参数
                test_params = required_params.copy()
                test_params[first_numeric_param] = value
                return {
                    "case_id": case_id,
                    "title": f"{first_numeric_param}{titles.get(value, '')}",
                    "category": category,
                    "description": f"补充用例：{first_numeric_param}{titles.get(value, '')}",
                    "priority": "P2",
                    "request": {
                        "method": http_method,
                        "url": full_url,
                        "headers": {"Content-Type": "application/json"},
                        "params": test_params,
                    },
                    "expected": {
                        "status_code": 400,
                        "response": {"message": "参数错误"}
                    }
                }
            # 默认 - 无法生成边界值用例时返回None，让调用方处理
            return None

        elif category == 'normal':
            # 正常流 - 返回None，让LLM生成更合适的用例
            return None

        else:  # abnormal
            # 异常流 - 测试类型错误
            first_numeric_param = None
            for param_name, param_info in params_info.items():
                if param_info.get('type') in ['integer', 'number']:
                    first_numeric_param = param_name
                    break

            if first_numeric_param:
                # 合并必填参数和目标参数
                test_params = required_params.copy()
                test_params[first_numeric_param] = "invalid_type"
                return {
                    "case_id": case_id,
                    "title": f"{first_numeric_param}类型错误",
                    "category": category,
                    "description": f"补充用例：{first_numeric_param}类型错误",
                    "priority": "P2",
                    "request": {
                        "method": http_method,
                        "url": full_url,
                        "headers": {"Content-Type": "application/json"},
                        "params": test_params,
                    },
                    "expected": {
                        "status_code": 400,
                        "response": {"message": "参数错误"}
                    }
                }
            # 默认 - 无法生成异常用例时返回None
            return None

    def _extract_params_for_templates(self, request_params: Any) -> Dict[str, Dict]:
        """提取参数信息用于生成模板

        Args:
            request_params: 请求参数

        Returns:
            参数信息字典，包含必填字段标记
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
                        'example': field_schema.get('example', ''),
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
                                'example': p.get('example', ''),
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
                                    'example': field.get('example', ''),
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
                                    'example': field_schema.get('example', ''),
                                }
                    # 普通参数（可能来自展开的 $ref）
                    else:
                        param_name = param.get('name', '')
                        if param_name:
                            params_info[param_name] = {
                                'type': param.get('type', 'string'),
                                'enum_values': param.get('enum', []),
                                'required': param.get('required', False),
                                'example': param.get('example', ''),
                            }

        return params_info

    def _get_required_params_with_examples(self, params_info: Dict[str, Dict]) -> Dict[str, Any]:
        """提取必填参数及其示例值

        Args:
            params_info: 参数信息字典

        Returns:
            必填参数字典 {参数名: 示例值}
        """
        required = {}
        for name, info in params_info.items():
            if info.get('required'):
                # 只使用API文档中提供的示例值
                # 不自动生成默认值，让LLM根据上下文生成合理的值
                example = info.get('example')
                if example:
                    required[name] = example
                # 没有示例值时不自动填充，由LLM根据接口语义生成
        return required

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

    def _supplement_required_params(self, case: Dict[str, Any], api_data: Dict[str, Any]) -> Dict[str, Any]:
        """补充测试用例的必填参数

        如果测试用例缺少必填参数，使用API文档中的示例值补充。

        Args:
            case: 测试用例
            api_data: API 数据

        Returns:
            补充后的测试用例
        """
        # 复制用例避免修改原始数据
        case = case.copy()
        if 'request' not in case:
            return case

        case['request'] = case['request'].copy()
        params = case['request'].get('params', {})

        # 获取必填参数
        request_params = api_data.get('request_parameters', [])
        params_info = self._extract_params_for_templates(request_params)
        required_params = self._get_required_params_with_examples(params_info)

        # 补充缺失的必填参数
        supplemented = False
        for param_name, example_value in required_params.items():
            if param_name not in params:
                params[param_name] = example_value
                supplemented = True

        if supplemented:
            case['request']['params'] = params
            case['description'] = case.get('description', '') + ' [已补充必填参数]'

        return case

    def _generate_all_categories(
        self,
        api_data: Dict[str, Any],
        counts: Dict[str, int]
    ) -> List[Dict[str, Any]]:
        """分批生成测试用例（精度优先策略）

        第一批：等价类 + 边界值（各8个，合计16个）
        第二批：正常流 + 异常流（各6-8个，合计14个）

        Args:
            api_data: API数据
            counts: 各类别需要生成的用例数量

        Returns:
            所有测试用例列表
        """
        user_prompt = self._format_api_for_prompt(api_data)
        request_params = api_data.get('request_parameters', {})
        params_info = self._extract_params_for_templates(request_params)
        param_names = list(params_info.keys())

        if not param_names:
            param_names = ['param1', 'param2', 'param3', 'param4', 'param5']

        params_list = ", ".join(param_names)
        client = LLMClient(self.config)
        endpoint_path = api_data.get('endpoint_path', 'unknown')

        # ========== 第一批：等价类 + 边界值 ==========
        # 构建输出格式字符串（避免嵌套 f-string 语法错误）
        batch1_stats = f'"equivalence": {counts.get("equivalence", 8)}, "boundary": {counts.get("boundary", 8)}'
        batch1_prompt = f"""{user_prompt}

# 任务：生成等价类和边界值测试用例（共 {counts.get('equivalence', 8) + counts.get('boundary', 8)} 个）

## API参数列表
{params_list}

## 等价类用例要求 ({counts.get('equivalence', 8)} 个)
每个用例测试一个参数的有效值，确保覆盖所有参数。
标题格式: "[参数名]使用[具体有效值]"
示例: "nurseId使用有效值123"

## 边界值用例要求 ({counts.get('boundary', 8)} 个)
每个用例测试一个参数的边界值：
- 数值参数: 0, -1
- 字符串/日期: ""
标题格式: "[参数名]设为[边界值]"
示例: "startDate设为空字符串"

## 输出格式
{{"test_cases": [所有用例], "statistics": {{{batch1_stats}}}}}

每个用例必须包含：case_id(EQU001开始), title, category, request(method/url/params), expected(status_code/response)

只返回JSON。"""

        # ========== 第二批：正常流 + 异常流 ==========
        batch2_stats = f'"normal": {counts.get("normal", 6)}, "abnormal": {counts.get("abnormal", 8)}'
        batch2_prompt = f"""{user_prompt}

# 任务：生成正常流和异常流测试用例（共 {counts.get('normal', 6) + counts.get('abnormal', 8)} 个）

## API参数列表
{params_list}

## 正常流用例要求 ({counts.get('normal', 6)} 个)
所有必填参数使用有效值，测试API正常功能。
标题格式: "正常使用" 或 "[参数名]正常查询"

## 异常流用例要求 ({counts.get('abnormal', 8)} 个)
每个用例测试一个参数的异常情况：
- 必填参数缺失: 省略该参数（不要传null）
- 类型错误: 传字符串给数值参数
- 无效值: 传特殊值如 "invalid", "test"
标题格式: "[参数名]缺失" 或 "[参数名]类型错误" 或 "[参数名]无效值"

## 输出格式
{{"test_cases": [所有用例], "statistics": {{{batch2_stats}}}}}

每个用例必须包含：case_id(NOR001/ABN001开始), title, category, request(不包含不需要的参数), expected

只返回JSON。"""

        all_cases = []

        try:
            # 第一批：等价类 + 边界值
            result1 = client.structured_output(
                self.system_prompt,
                batch1_prompt,
                "返回包含test_cases数组的JSON",
                limit_type='test_generate',
                phase=f"测试用例生成-第一批-{endpoint_path}"
            )
            if isinstance(result1, dict):
                batch1_cases = result1.get('test_cases', result1.get('cases', []))
            elif isinstance(result1, list):
                batch1_cases = result1
            else:
                batch1_cases = []

            if batch1_cases:
                all_cases.extend(batch1_cases)
                print(f"  -> 第一批完成: {len(batch1_cases)} 个用例")
        except Exception as e:
            print(f"  -> 第一批失败，使用备用生成: {e}")
            all_cases.extend(self._generate_fallback_batch(api_data, counts, ['equivalence', 'boundary']))

        try:
            # 第二批：正常流 + 异常流
            result2 = client.structured_output(
                self.system_prompt,
                batch2_prompt,
                "返回包含test_cases数组的JSON",
                limit_type='test_generate',
                phase=f"测试用例生成-第二批-{endpoint_path}"
            )
            if isinstance(result2, dict):
                batch2_cases = result2.get('test_cases', result2.get('cases', []))
            elif isinstance(result2, list):
                batch2_cases = result2
            else:
                batch2_cases = []

            if batch2_cases:
                all_cases.extend(batch2_cases)
                print(f"  -> 第二批完成: {len(batch2_cases)} 个用例")
        except Exception as e:
            print(f"  -> 第二批失败，使用备用生成: {e}")
            all_cases.extend(self._generate_fallback_batch(api_data, counts, ['normal', 'abnormal']))

        if not all_cases:
            print("  -> LLM完全失败，使用完整备用生成...")
            return self._generate_fallback(api_data, counts)

        # 修复URL
        all_cases = self._fix_case_urls(all_cases, api_data)
        return all_cases

    def _generate_fallback_batch(
        self,
        api_data: Dict[str, Any],
        counts: Dict[str, int],
        categories: list
    ) -> List[Dict[str, Any]]:
        """备用生成：只生成指定类别"""
        endpoint_path = api_data.get('endpoint_path', '')
        http_method = api_data.get('http_method', '').upper()
        request_params = api_data.get('request_parameters', {})
        params_info = self._extract_params_for_templates(request_params)

        base_url = self.base_url.rstrip('/')
        config_base_path = self.config.get('llm', {}).get('base_path', '')
        full_path = config_base_path.rstrip('/') + '/' + endpoint_path.lstrip('/') if config_base_path else endpoint_path
        full_url = f"{base_url}{full_path}"

        # 提取路径参数
        import re
        path_params = {}
        for pn in re.findall(r'\{(\w+)\}', endpoint_path):
            path_params[pn] = '123' if 'Id' in pn or 'id' in pn else 'value'
        for pn, pv in path_params.items():
            full_url = full_url.replace(f'{{{pn}}}', str(pv))

        test_cases = []
        case_num = {'equivalence': 1, 'boundary': 1, 'normal': 1, 'abnormal': 1}

        for cat in categories:
            for i in range(counts.get(cat, 6)):
                param_name = list(params_info.keys())[i % len(params_info)] if params_info else 'param1'
                param_info = params_info.get(param_name, {})

                if cat == 'equivalence':
                    value = param_info.get('enum_values', [1, 2, 3])[0] if param_info.get('enum_values') else 123
                    test_cases.append({
                        "case_id": f"EQU{case_num['equivalence']:03d}",
                        "title": f"{param_name}使用有效值",
                        "category": "equivalence",
                        "request": {"method": http_method, "url": full_url, "headers": {"Content-Type": "application/json"}, "params": {param_name: value}},
                        "expected": {"status_code": 200, "response": {"data": "exists"}}
                    })
                    case_num['equivalence'] += 1

                elif cat == 'boundary':
                    ptype = param_info.get('type', 'string')
                    value = 0 if ptype in ['integer', 'number'] else ""
                    test_cases.append({
                        "case_id": f"BOU{case_num['boundary']:03d}",
                        "title": f"{param_name}设为边界值",
                        "category": "boundary",
                        "request": {"method": http_method, "url": full_url, "headers": {"Content-Type": "application/json"}, "params": {param_name: value}},
                        "expected": {"status_code": 200, "response": {"data": "exists"}}
                    })
                    case_num['boundary'] += 1

                elif cat == 'normal':
                    test_cases.append({
                        "case_id": f"NOR{case_num['normal']:03d}",
                        "title": "正常使用所有参数",
                        "category": "normal",
                        "request": {"method": http_method, "url": full_url, "headers": {"Content-Type": "application/json"}, "params": {pn: pv for pn, pv in list(path_params.items())[:2]}},
                        "expected": {"status_code": 200, "response": {"data": "exists"}}
                    })
                    case_num['normal'] += 1

                elif cat == 'abnormal':
                    test_cases.append({
                        "case_id": f"ABN{case_num['abnormal']:03d}",
                        "title": f"{param_name}无效值",
                        "category": "abnormal",
                        "request": {"method": http_method, "url": full_url, "headers": {"Content-Type": "application/json"}, "params": {param_name: "invalid"}},
                        "expected": {"status_code": 400, "response": {"message": "参数错误"}}
                    })
                    case_num['abnormal'] += 1

        return test_cases

    def _generate_fallback(
        self,
        api_data: Dict[str, Any],
        counts: Dict[str, int]
    ) -> List[Dict[str, Any]]:
        """备用生成方法：基于规则生成简单用例"""
        endpoint_path = api_data.get('endpoint_path', '')
        http_method = api_data.get('http_method', '').upper()
        request_params = api_data.get('request_parameters', {})
        params_info = self._extract_params_for_templates(request_params)

        base_url = self.base_url.rstrip('/')
        config_base_path = self.config.get('llm', {}).get('base_path', '')
        if config_base_path:
            full_path = config_base_path.rstrip('/') + '/' + endpoint_path.lstrip('/')
        else:
            full_path = endpoint_path
        full_url = f"{base_url}{full_path}"

        test_cases = []
        case_num = 1

        # 提取路径参数
        import re
        path_params = {}
        param_matches = re.findall(r'\{(\w+)\}', endpoint_path)
        for pn in param_matches:
            if 'Id' in pn or 'id' in pn:
                path_params[pn] = '123'
            else:
                path_params[pn] = 'value'

        # 替换URL中的路径参数
        for pn, pv in path_params.items():
            full_url = full_url.replace(f'{{{pn}}}', str(pv))

        # 生成等价类
        for i in range(counts.get('equivalence', 8)):
            param_name = list(params_info.keys())[i % len(params_info)] if params_info else 'param1'
            param_info = params_info.get(param_name, {})
            value = param_info.get('enum_values', [1, 2, 3])[0] if param_info.get('enum_values') else 123

            test_cases.append({
                "case_id": f"EQU{case_num:03d}",
                "title": f"{param_name}使用有效值",
                "category": "equivalence",
                "request": {
                    "method": http_method,
                    "url": full_url,
                    "headers": {"Content-Type": "application/json"},
                    "params": {param_name: value}
                },
                "expected": {
                    "status_code": 200,
                    "response": {"data": "exists"}
                }
            })
            case_num += 1

        # 生成边界值
        for i in range(counts.get('boundary', 8)):
            param_name = list(params_info.keys())[i % len(params_info)] if params_info else 'param1'
            param_info = params_info.get(param_name, {})
            ptype = param_info.get('type', 'string')

            if ptype in ['integer', 'number']:
                value = 0 if i % 2 == 0 else -1
            else:
                value = ""

            test_cases.append({
                "case_id": f"BOU{case_num:03d}",
                "title": f"{param_name}设为边界值",
                "category": "boundary",
                "request": {
                    "method": http_method,
                    "url": full_url,
                    "headers": {"Content-Type": "application/json"},
                    "params": {param_name: value}
                },
                "expected": {
                    "status_code": 200,
                    "response": {"data": "exists"}
                }
            })
            case_num += 1

        # 生成正常流
        for i in range(counts.get('normal', 6)):
            test_cases.append({
                "case_id": f"NOR{case_num:03d}",
                "title": "正常使用所有参数",
                "category": "normal",
                "request": {
                    "method": http_method,
                    "url": full_url,
                    "headers": {"Content-Type": "application/json"},
                    "params": {pn: pv for pn, pv in list(path_params.items())[:2]}
                },
                "expected": {
                    "status_code": 200,
                    "response": {"data": "exists"}
                }
            })
            case_num += 1

        # 生成异常流
        for i in range(counts.get('abnormal', 8)):
            param_name = list(params_info.keys())[i % len(params_info)] if params_info else 'param1'

            test_cases.append({
                "case_id": f"ABN{case_num:03d}",
                "title": f"{param_name}无效值",
                "category": "abnormal",
                "request": {
                    "method": http_method,
                    "url": full_url,
                    "headers": {"Content-Type": "application/json"},
                    "params": {param_name: "invalid_value"}
                },
                "expected": {
                    "status_code": 400,
                    "response": {"message": "参数错误"}
                }
            })
            case_num += 1

        return test_cases

    def generate(self, api_data: Dict[str, Any]) -> List[Dict[str, Any]]:
        """生成测试用例（每个接口只调用一次LLM）

        Args:
            api_data: 清洗后的 API 数据字典

        Returns:
            测试用例列表
        """
        # 分析API参数数量，动态调整用例数量
        param_count = self._count_api_params(api_data)
        base_count = max(8, min(12, param_count // 2 + 4))

        # 各类别用例数量
        counts = {
            'equivalence': base_count,
            'boundary': base_count,
            'normal': base_count - 2,
            'abnormal': base_count,
        }

        print(f"  -> 开始生成测试用例（目标: EQU{counts['equivalence']}/BOU{counts['boundary']}/NOR{counts['normal']}/ABN{counts['abnormal']}）")

        # 一次调用生成所有用例
        all_cases = self._generate_all_categories(api_data, counts)

        # 按类别重新编号
        category_cases = {}
        for case in all_cases:
            cat = case.get('category', 'unknown')
            if cat not in category_cases:
                category_cases[cat] = []
            category_cases[cat].append(case)

        # 重新编号每个类别
        unique_cases = []
        for cat in ['equivalence', 'boundary', 'normal', 'abnormal']:
            cases = category_cases.get(cat, [])
            for i, case in enumerate(cases):
                case['case_id'] = f"{cat[:3].upper()}{i+1:03d}"
                unique_cases.append(case)

        # 智能去重
        seen_cases = set()
        final_cases = []
        for case in unique_cases:
            cat = case.get('category', '')
            params = case.get('request', {}).get('params', {})
            case_key = f"{cat}:{json.dumps(params, sort_keys=True, default=str)}"
            if case_key not in seen_cases:
                seen_cases.add(case_key)
                final_cases.append(case)

        # 统计各类别数量
        stats = {}
        for case in final_cases:
            cat = case.get('category', 'unknown')
            stats[cat] = stats.get(cat, 0) + 1

        print(f"  -> 生成完成: EQU:{stats.get('equivalence', 0)}/BOU:{stats.get('boundary', 0)}/NOR:{stats.get('normal', 0)}/ABN:{stats.get('abnormal', 0)}")
        print(f"  -> 最终用例数: {len(final_cases)}")

        # 保存 API 信息到每个用例（用于响应分析时的状态码断言）
        for case in final_cases:
            case['api_info'] = {
                'tags': api_data.get('tags', []),
                'category': api_data.get('category', ''),
                'endpoint_path': api_data.get('endpoint_path', ''),
            }

        # 补充所有用例的必填参数
        supplemented_cases = []
        for case in final_cases:
            supplemented_case = self._supplement_required_params(case, api_data)
            supplemented_cases.append(supplemented_case)

        return supplemented_cases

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
                                required = field_name in schema.get('required', []) or field_schema.get('required', False)
                                required_str = '必填' if required else '可选'
                                if field_enum:
                                    enum_examples = ', '.join(str(e) for e in field_enum)
                                    all_params.append(f"      - {field_name} ({field_type}, 可选值: [{enum_examples}], {required_str}) - {field_desc}")
                                    if field_example:
                                        all_params.append(f"        示例值: {field_example}")
                                else:
                                    all_params.append(f"      - {field_name} ({field_type}, {required_str}) - {field_desc}")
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
- data 是对象
- 不要臆测字段名，使用通用验证规则

## 响应验证规则（必须严格遵守）
- success 时：status_code=200（不要预设 response.code）
- response.data 是对象，使用通用验证：
  * data 本身用 "exists"
  * data 中的数字用 ">0"
  * data 中的数组用 "array_length>=0"
- **绝对禁止**臆测字段名
"""
        else:
            # 列表查询接口
            response_hint = """
## 响应结构信息
这是一个列表查询接口：
- 返回 data 包含列表数据
## 响应验证规则（必须严格遵守）
- success 时：status_code=200（不要预设 response.code）
- response.data 使用通用验证：
  * 列表用 "array_length>=1" 或 "array_length>=0"
- **绝对禁止**臆测字段名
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
