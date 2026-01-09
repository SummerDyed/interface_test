"""
综合测试用例生成器模块

根据清洗后的接口信息生成测试用例，直接输出到 JSON 文件。

核心功能：
1. 从配置文件读取测试提示词
2. 生成四大类测试用例（等价类、边界值、正常流、异常流）
3. 保存为 cases_接口名称.json
4. 每个接口使用独立 LLM 会话，避免干扰
5. 对写操作API生成增-查-改-查-删-查验证用例
"""

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.llm_client import LLMClient

logger = logging.getLogger(__name__)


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

        # 初始化数据库管理器
        self.db_manager = None
        self._init_db_manager()

    def _init_db_manager(self) -> None:
        """初始化数据库管理器"""
        db_config = self.config.get('database', {})
        if not db_config.get('enabled', False):
            logger.info("数据库功能未启用，跳过DBManager初始化")
            return

        try:
            from src.nodes.db_manager import DBManager
            self.db_manager = DBManager(db_config)
            if self.db_manager.connect():
                logger.info("数据库管理器初始化成功")
            else:
                logger.warning("数据库连接失败，将跳过数据库相关功能")
                self.db_manager = None
        except Exception as e:
            logger.warning(f"初始化数据库管理器失败: {e}")
            self.db_manager = None

    def __del__(self) -> None:
        """析构函数，关闭数据库连接"""
        if self.db_manager:
            try:
                self.db_manager.close()
            except Exception:
                pass

    def _load_test_prompt(self) -> str:
        """从配置文件加载测试提示词

        Returns:
            测试提示词文本
        """
        default_prompt = """生成API测试用例JSON数组，只包含指定类别。

## 重要规则
1. **参数填充规则**：除被测试字段外，其他字段必须默认填充正常值（以API文档中的example值为参考）
2. **使用文档中的示例值**：被测试以外参数使用文档提供的example值
3. **params是平铺结构**：直接包含所有参数名和值
4. **用例标题规范**：必须使用有业务含义的描述，禁止无意义格式

格式要求：
[{"case_id": "TC001", "title": "...", "category": "equivalence",
  "request": {"method": "GET", "url": "...", "params": {"参数1": "示例值1", "参数2": "示例值2", "目标测试参数": "测试值"}},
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

    def _detect_db_operations(self, api_data: Dict[str, Any]) -> Dict[str, Any]:
        """检测API是否涉及数据库增删改操作

        Args:
            api_data: API数据

        Returns:
            数据库操作检测结果
        """
        http_method = api_data.get('http_method', '').upper()
        endpoint_path = api_data.get('endpoint_path', '')

        # 判断是否为写操作
        write_methods = ['POST', 'PUT', 'PATCH', 'DELETE']
        is_write_operation = http_method in write_methods

        # 通过路径关键字推断可能涉及的表
        table_mapping = {
            'user': 'users',
            'family': 'family_members',
            'member': 'family_members',
            'order': 'orders',
            'coupon': 'coupons',
            'address': 'addresses',
            'auth': 'auth',
            'admin': 'admins',
            'nurse': 'nurses',
        }

        involved_tables = []
        for keyword, table in table_mapping.items():
            if keyword in endpoint_path.lower():
                involved_tables.append(table)

        # 尝试从数据库查询表结构
        table_schemas = {}
        if involved_tables and self.db_manager:
            for table in involved_tables:
                schema = self._get_table_schema(table)
                if schema:
                    table_schemas[table] = schema

        return {
            'is_write_operation': is_write_operation,
            'http_method': http_method,
            'involved_tables': involved_tables,
            'table_schemas': table_schemas,
            'has_db_support': bool(table_schemas)
        }

    def _get_table_schema(self, table_name: str) -> Optional[Dict[str, Any]]:
        """获取表结构信息

        Args:
            table_name: 表名

        Returns:
            表结构信息，包含字段列表
        """
        if not self.db_manager:
            return None

        try:
            # MySQL 查询表结构
            sql = f"DESCRIBE `{table_name}`"
            result = self.db_manager.execute_query(sql)

            if result:
                fields = []
                primary_key = None
                for row in result:
                    field_info = {
                        'name': row.get('Field', ''),
                        'type': row.get('Type', ''),
                        'null': row.get('Null', ''),
                        'key': row.get('Key', ''),
                        'default': row.get('Default'),
                    }
                    fields.append(field_info)
                    if row.get('Key') == 'PRI':
                        primary_key = field_info['name']

                return {
                    'table_name': table_name,
                    'fields': fields,
                    'primary_key': primary_key
                }
        except Exception as e:
            logger.debug(f"获取表结构失败 {table_name}: {e}")

        return None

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

## 等价类设计要求（以API文档中example值为参考基础）
等价类分为**有效等价类**和**无效等价类**：

### 有效等价类
- 使用API文档中定义的example值或有效枚举值
- 测试API在正常输入下的功能
- **必须期望成功**：expect_status 应为 200（业务成功）
- 标题格式：描述具体业务场景，如"默认筛选"、"有效类目"等

### 无效等价类（针对{param_name}）
根据example值推导无效值：
- 超出example数值范围的值（如example=1，测试0或2）
- 空字符串（当example非空时）
- 不在枚举范围内的值
- 超长字符串：example值重复100次
- 特殊字符：测试API的异常处理能力

## params 构建规则
params 必须包含 API 文档中的全部参数：
- 目标测试参数 {param_name}：根据上述规则设置有效或无效值
- 其他所有参数：使用API文档中该参数定义的 example 值（不要改变）

## 用例命名规则
用例标题应描述具体的业务场景或异常类型：
- 有效类："使用默认筛选条件"、"有效类目ID"
- 无效类："超出数值范围"、"超长字符串测试"、"特殊字符测试"

只返回 1 个用例的JSON对象，不要其他文字。
"""
        elif category == 'boundary':
            prompt_template = """{user_prompt}

# 任务：生成第 {idx} 个边界值测试用例

## 边界值设计要求（根据API文档中该参数的example值设计）
**重要**：必须根据 {param_name} 参数在API文档中定义的 example 值来设计边界值。

### 数值类型参数（integer/number类型，example为数字）
根据example值计算边界值：
- 如果 example > 0：测试 example-1（小于最小有效值）、example+1（大于最大有效值）
- 如果 example = 0：测试 -1（负数边界）
- 浮点边界：测试 0.01、-0.01 或 example的浮点精度
- 超出范围：测试 example*10（超大数）或 -example（负数）

### 字符串类型参数（string类型，example为字符串）
根据example值计算边界值：
- 长度边界：测试 1字符、example长度+100字符、example长度×2字符
- 超长字符串：测试 2000字符或更长（超过一般API限制）
- 特殊字符：测试换行符、Tab符、Unicode字符

### 枚举类型参数（enum类型）
- 测试第一个枚举值
- 测试最后一个枚举值

### 分页/翻页参数
- 测试 page=1（首页）
- 测试 pageSize=1（最小值）、pageSize=100（最大值）
- 测试 pageSize=0、pageSize=-1（无效边界）

## params 构建规则
params 必须包含 API 文档中的全部参数：
- 目标测试参数 {param_name}：根据上述规则和example值计算边界值
- 其他所有参数：使用API文档中该参数定义的 example 值（不要改变）

## 用例命名规则
用例标题应描述具体的业务场景和具体值：
- 数值类："[参数名]为example-1"（显示具体计算值）、"[参数名]为负数"、"[参数名]为超大数"
- 字符串类："[参数名]为超长字符串"、"[参数名]为2000字符"
- 分页类："pageSize为1"、"pageSize为100"

只返回 1 个用例的JSON对象，不要其他文字。
"""
        elif category == 'normal':
            # 检测数据库操作
            db_info = self._detect_db_operations(api_data)

            # 构建简化的数据库操作信息
            db_section = ""
            if db_info['is_write_operation']:
                operation_type = {
                    'POST': 'INSERT新增',
                    'PUT': 'UPDATE更新',
                    'DELETE': 'DELETE删除'
                }.get(db_info['http_method'], '数据操作')
                db_section = f"""

## 数据库操作类型

**API类型**: {operation_type}操作
**涉及表**: {', '.join(db_info['involved_tables']) or '未知'}

**说明**：正常流测试时，数据库验证将在断言阶段根据每个用例的database_check配置进行验证。
"""

            prompt_template = f"""{{user_prompt}}

# 任务：生成第 {{idx}} 个正常流测试用例

## 正常流设计要求
- **必须使用有效认证**：请求必须包含有效的Authorization头
- 验证API在**有效输入和有效认证**下能正常返回
- **必须期望成功状态码**：expect_status 应为 200（业务成功）
- 使用API文档中定义的example值作为参考基础
{db_section}
## params 构建规则
params 必须包含 API 文档中的全部参数：
- 目标测试参数 {{param_name}}：使用有效值进行正常场景测试
- 其他所有参数：使用API文档中该参数定义的 example 值（不要改变）
- **必须包含有效的Authorization头**

**重要**：
1. normal类别必须期望业务成功，expect_status=200
2. 无认证/无效token场景属于abnormal类别，不是normal

## 用例命名规则
用例标题应描述具体的业务场景，禁止使用"正常使用"或"测试参数有效值"这种无意义格式。
应使用有业务含义的描述，如："近距离开放技师"、"高级认证技师"、"完整事务验证"等。

只返回 1 个用例的JSON对象，不要其他文字。
"""
        else:  # abnormal
            prompt_template = """{user_prompt}

# 任务：生成第 {idx} 个异常流测试用例（安全测试 + 认证异常）

## 异常流设计要求（异常转码 + SQL注入 + 认证异常）

### 认证异常测试（必须归类为abnormal）
- 无认证请求（无Authorization头）：expect_status=401
- 无效Token：expect_status=401
- 过期Token：expect_status=401
- 错误格式Token：expect_status=401

### 1. 异常转码测试（XSS/HTML/URL/Unicode）
- XSS注入：<script>alert('xss')</script>、{{constructor.constructor('alert(1)')()}}
- HTML实体编码：&lt;script&gt;alert(1)&lt;/script&gt;
- URL编码：%3Cscript%3Ealert(1)%3C/script%3E
- Unicode转义：\\u003Cscript\\u003Ealert(1)\\u003C/script\\u003E

### 2. SQL注入测试
- 基础注入：' OR '1'='1、' UNION SELECT 1,2,3--
- 布尔盲注：' AND 1=1、' AND 1=2
- 时间盲注：' AND SLEEP(5)--

### 3. 特殊值测试
- null、undefined、NaN
- 空对象：{}、空数组：[]
- 深层嵌套结构

### 4. 参数值混乱/错位测试（跨类型赋值）
- 数值型参数传入字符串：将String类型参数的example值赋给Number类型参数
- 字符串型参数传入数值：将Integer类型参数的example值赋给String类型参数
- 枚举值错位：将枚举A的example值赋给枚举B类型的参数
- 目的：测试API是否正确校验参数类型和值的对应关系

## params 构建规则
params 必须包含 API 文档中的全部参数：
- 目标测试参数 {param_name}：设置为上述异常值之一
- 其他所有参数：使用API文档中该参数定义的 example 值（不要改变）

## 用例命名规则
用例标题应明确说明异常类型：
- 认证异常："无认证请求"、"无效Token"、"过期Token"
- 安全测试："XSS注入测试"、"SQL注入测试"、"HTML编码测试"
- 特殊值："null值测试"、"空对象测试"
- 参数错位："{参数名}参数接收{错误类型}值"、"类型不匹配测试"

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

        # 获取基础URL（使用服务特定的URL）
        base_url = getattr(self, 'current_base_url', self.base_url).rstrip('/')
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
            # 边界值 - 根据example值计算边界值
            numeric_params = [(i, params_info.get(i, {})) for i in param_names if params_info.get(i, {}).get('type') in ['integer', 'number']]
            string_params = [(i, params_info.get(i, {})) for i in param_names if params_info.get(i, {}).get('type') == 'string']

            # 边界值类型循环：example-1、example+1、负数、超大数、超长字符串
            boundary_types = ['example_minus_1', 'example_plus_1', 'negative', 'big', 'long']
            boundary_type = boundary_types[index % len(boundary_types)]

            if boundary_type in ['example_minus_1', 'example_plus_1', 'negative', 'big'] and numeric_params:
                # 数值类型边界值：根据example计算
                param_name, param_info = numeric_params[0]
                example = param_info.get('example')

                if example is not None:
                    try:
                        example_val = float(example)
                        if boundary_type == 'example_minus_1':
                            value = example_val - 1
                            title_suffix = f"为{example_val-1}"
                        elif boundary_type == 'example_plus_1':
                            value = example_val + 1
                            title_suffix = f"为{example_val+1}"
                        elif boundary_type == 'negative':
                            value = -1 if example_val >= 0 else example_val * 2
                            title_suffix = "为负数"
                        else:
                            value = example_val * 10 if example_val > 0 else 999999999
                            title_suffix = "为超大数"
                    except (ValueError, TypeError):
                        value = 0
                        title_suffix = "为零"
                else:
                    # 无example时使用默认值
                    if boundary_type == 'negative':
                        value = -1
                        title_suffix = "为负数"
                    elif boundary_type == 'big':
                        value = 999999999
                        title_suffix = "为超大数"
                    else:
                        value = 0
                        title_suffix = "为零"

                test_params = required_params.copy()
                test_params[param_name] = value
                return {
                    "case_id": case_id,
                    "title": f"{param_name}{title_suffix}",
                    "category": category,
                    "description": f"补充用例：{param_name}{title_suffix}",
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
            elif boundary_type == 'long' and string_params:
                # 字符串类型边界值：根据example长度计算
                param_name, param_info = string_params[0]
                example = param_info.get('example')

                if example and isinstance(example, str):
                    example_len = len(example)
                    long_len = max(example_len + 100, example_len * 2, 2000)
                else:
                    long_len = 2000

                long_string = "a" * long_len
                test_params = required_params.copy()
                test_params[param_name] = long_string
                return {
                    "case_id": case_id,
                    "title": f"{param_name}为{long_len}字符",
                    "category": category,
                    "description": f"补充用例：{param_name}为{long_len}字符",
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
        仅从API文档的request_parameters中提取参数，不再从响应结构中提取。

        重要：对于异常流(ABN)测试用例，不再自动补充参数！
        ABN用例的目的是测试参数异常场景（缺失、类型错误、无效值），
        如果补充了参数就失去了测试意义。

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

        # 检查是否为异常流测试用例
        category = case.get('category', '')

        # ABN用例不补充参数，保持测试异常场景的纯粹性
        if category == 'abnormal':
            # ABN用例保留原始params（可能缺失某些参数或包含无效值）
            return case

        # 对于EQU/BOU/NOR用例，补充API文档中定义的必填参数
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
            case['description'] = case.get('description', '') + ' [已补充参数]'

        # 为正常流用例添加数据库检查配置（仅对写操作API）
        if category == 'normal':
            case = self._add_database_check(case, api_data, params_info)

        return case

    def _add_database_check(
        self,
        case: Dict[str, Any],
        api_data: Dict[str, Any],
        params_info: Dict[str, Dict]
    ) -> Dict[str, Any]:
        """为测试用例添加数据库检查配置

        根据API的HTTP方法和端点路径，自动生成database_check配置。
        仅对写操作API（POST/PUT/DELETE）添加数据库验证。

        Args:
            case: 测试用例
            api_data: API 数据
            params_info: 参数信息字典

        Returns:
            添加数据库检查配置后的测试用例
        """
        http_method = api_data.get('http_method', '').upper()
        endpoint_path = api_data.get('endpoint_path', '')

        # 只对写操作API添加数据库检查
        if http_method not in ['POST', 'PUT', 'DELETE']:
            return case

        # 根据HTTP方法确定操作类型
        operation_map = {
            'POST': 'insert',
            'PUT': 'update',
            'DELETE': 'delete'
        }
        operation = operation_map.get(http_method, 'unknown')

        # 根据端点路径推断表名
        table_name = self._infer_table_name(endpoint_path)

        if not table_name:
            return case

        # 选择唯一标识字段（优先使用 phone, idCard, email 等唯一标识）
        unique_fields = ['phone', 'idCard', 'email', 'username', 'id']
        verify_field = None
        for field in unique_fields:
            if field in params_info:
                verify_field = field
                break

        if not verify_field:
            return case

        # 获取该字段的示例值，用于构建 verify_value
        field_info = params_info.get(verify_field, {})
        example_value = field_info.get('example', '')

        # 如果有示例值，使用动态值格式避免重复
        if example_value:
            if verify_field == 'phone':
                verify_value = '138${random_int:10000000,99999999}'
            elif verify_field == 'idCard':
                verify_value = '${random_idcard}'
            else:
                verify_value = '${request.params.' + verify_field + '}'
        else:
            verify_value = '${request.params.' + verify_field + '}'

        # 构建数据库检查配置
        database_check = {
            'enabled': True,
            'operation': operation,
            'table': table_name,
            'verify_field': verify_field,
            'verify_value': verify_value
        }

        case['database_check'] = database_check

        # 如果是POST请求，修改phone为动态值避免重复
        if http_method == 'POST' and verify_field == 'phone':
            if 'params' in case.get('request', {}):
                case['request']['params']['phone'] = '138${random_int:10000000,99999999}'

        return case

    def _infer_table_name(self, endpoint_path: str) -> Optional[str]:
        """根据API端点路径推断数据库表名

        Args:
            endpoint_path: API端点路径，如 /api/v1/user/family-member/add

        Returns:
            推断的表名，如果没有匹配返回None
        """
        if not endpoint_path:
            return None

        # 常见的路径到表名的映射
        path_mapping = {
            'family-member': 'ums_family_member',
            'family_member': 'ums_family_member',
            'user': 'ums_user',
            'admin': 'ums_admin',
            'nurse': 'ums_nurse',
            'order': 'oms_order',
            'coupon': 'sms_coupon',
            'address': 'ums_address',
            'product': 'pms_product',
            'auth': 'ums_auth',
        }

        endpoint_lower = endpoint_path.lower()

        for path_key, table_name in path_mapping.items():
            if path_key in endpoint_lower:
                return table_name

        return None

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

        # 检测是否为无参API（关键判断）
        # 优先使用 extract_params_for_templates 的结果
        has_request_params = len(params_info) > 0

        # 如果没有请求参数，这才是真正的无参API
        if not has_request_params:
            # 无参API：只生成基本查询和认证异常用例
            params_list = "（此接口无请求参数）"
        else:
            params_list = ", ".join(param_names)
        client = LLMClient(self.config)
        endpoint_path = api_data.get('endpoint_path', 'unknown')

        # ========== 第一批：等价类 + 边界值 ==========
        # 构建输出格式字符串（避免嵌套 f-string 语法错误）
        batch1_stats = f'"equivalence": {min(counts.get("equivalence", 5), 5)}, "boundary": {counts.get("boundary", 8)}'
        boundary_count = counts.get('boundary', 8)

        # 根据是否有请求参数选择不同的提示词
        if has_request_params:
            batch1_prompt = f"""{user_prompt}

# 任务：生成等价类和边界值测试用例

## API参数列表
{params_list}

## 核心要求
**必须为每个参数生成对应的测试用例**，不要遗漏任何一个参数。

## 等价类用例设计
1. **有效等价类（1个）**：所有参数使用有效值，params包含所有参数。
   - 标题: "所有参数使用有效值"

2. **无效等价类（每个参数1个）**：仅改变1个参数为无效值，其他参数保持有效值。
   - 无效值类型：空字符串、超范围数值、非法类型、超长字符串
   - 标题: "[参数名]设置为[具体值]"

3. **超长字符串测试（字符串类型参数1个）**：使用2000字符超长字符串测试
   - 标题: "[参数名]设置为超长字符串"

## 边界值用例设计（每个参数1个）
**重要**：根据API文档中每个参数的example值计算边界值。

**必须生成 exactly {boundary_count} 个边界值用例**，不要少于或多于这个数量。

### 数值类型参数（integer/number，根据example值计算）
- 如果 example > 0：测试 example-1（小于最小）、example+1（大于最大）
- 如果 example = 0：测试 -1（负数边界）
- 浮点边界：测试 0.01、-0.01 或 example的精度
- 超大数：测试 example*10 或 999999999

### 字符串类型参数（string，根据example长度计算）
- 长度边界：测试 1字符、example长度+100字符、example长度×2字符
- 超长字符串：测试 2000字符或更长

### 枚举类型参数（enum）
- 测试第一个枚举值
- 测试最后一个枚举值

### 分页参数（page/pageSize）
- page：测试 page=1、page=最大页码+1
- pageSize：测试 pageSize=1（最小）、pageSize=100（最大）、pageSize=0、pageSize=-1

## 重要规则
1. **每个用例的params必须包含所有参数**
2. **无效/边界测试只改变目标参数的值，其他参数保持有效值**
3. **必须为每个参数生成至少1个等价类用例和1个边界值用例**
4. **边界值必须基于API文档中的example值计算，不是硬编码**

## 输出格式
{{"test_cases": [所有用例], "statistics": {{{batch1_stats}}}}}

只返回JSON。"""
        else:
            # 无参API：只生成基本查询用例
            batch1_prompt = f"""{user_prompt}

# 任务：生成无参查询接口的测试用例

## 重要说明
这是一个无参查询接口，API没有定义任何请求参数。
**所有测试用例的 params 必须使用空对象 {{}}**

## 等价类用例要求 (1个)
- 测试API基本查询功能
- params使用空对象 {{}}
- 标题格式: "基本查询"

## 边界值用例要求 (0个)
无参接口无需边界值测试（无可测试参数）

## 输出格式
{{"test_cases": [所有用例], "statistics": {{"equivalence": 1, "boundary": 0}}}}

每个用例必须包含：case_id(EQU001或BOU001), title, category, request(method/url/params), expected(status_code/response)

只返回JSON。"""

        # ========== 第二批：正常流 + 异常流 ==========
        batch2_stats = f'"normal": {min(counts.get("normal", 2), 2)}, "abnormal": {counts.get("abnormal", 8)}'

        # 根据是否有请求参数选择不同的提示词
        if has_request_params:
            batch2_prompt = f"""{user_prompt}

# 任务：生成正常流和异常流测试用例（共 {min(counts.get("normal", 2), 2) + counts.get("abnormal", 8)} 个）

## API参数列表
{params_list}

## 正常流用例要求
所有必填参数使用有效值，测试API正常功能。
标题格式: "使用所有必填参数"
Expected: status_code=200, response.data 存在即可

## 异常流用例要求
- 必填参数缺失: 省略该参数（不要传null），标题"[参数名]缺失"
- 类型错误: 数值参数传入非数字类型，标题"[参数名]设置为非数字类型"
- **参数错位/混乱**: 将String类型参数的example值赋给Number类型参数，或将Number类型参数的example值赋给String类型参数，测试API是否正确校验参数类型对应关系，标题"[参数名]参数接收[错误类型]值"

## 输出格式
{{"test_cases": [所有用例], "statistics": {{{batch2_stats}}}}}

每个用例必须包含：case_id(NOR001/ABN001开始), title, category, request(只包含需要的参数), expected

只返回JSON。"""
        else:
            # 无参API：只生成认证异常用例
            batch2_prompt = f"""{user_prompt}

# 任务：生成无参查询接口的正常流和异常流用例

## 重要说明
这是一个无参查询接口，API没有定义任何请求参数。
**所有测试用例的 params 必须使用空对象 {{}}**

## 正常流用例要求 (1个)
- 测试API基本查询功能
- params使用空对象 {{}}
- 标题格式: "正常使用"
- Expected: status_code=200, response.data 存在即可

## 异常流用例要求 ({counts.get('abnormal', 8)} 个)
无参接口无法测试参数异常，但可以测试认证/权限异常：
- 认证异常: token无效
- 认证异常: token过期
- Header异常: 缺少必要Header

标题格式: "认证异常 - token无效", "认证异常 - token过期"

## 输出格式
{{"test_cases": [所有用例], "statistics": {{"normal": 1, "abnormal": {counts.get('abnormal', 8)}}}}}

每个用例必须包含：case_id(NOR001/ABN001开始), title, category, request(method/url/params), expected

只返回JSON。"""

        all_cases = []

        try:
            # 第一批：等价类 + 边界值
            # 格式化提示词，替换边界值数量
            batch1_prompt_formatted = batch1_prompt.format(boundary_count=boundary_count)
            result1 = client.structured_output(
                self.system_prompt,
                batch1_prompt_formatted,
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
                # 验证边界值用例数量
                batch1_boundary = [c for c in batch1_cases if c.get('category') == 'boundary']
                print(f"    其中边界值用例: {len(batch1_boundary)} 个")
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
        # 重新生成无效用例
        all_cases = self._regenerate_invalid_cases(all_cases, api_data)
        # 补充缺失的边界值用例（负数、浮点、超长字符串）
        all_cases = self._supplement_boundary_cases(all_cases, api_data)
        return all_cases

    def _supplement_boundary_cases(self, test_cases: List[Dict[str, Any]], api_data: Dict[str, Any]) -> List[Dict[str, Any]]:
        """补充缺失的边界值用例

        确保边界值用例包含：
        - 负数边界
        - 浮点边界
        - 超长字符串边界

        Args:
            test_cases: 已有测试用例列表
            api_data: API 数据字典

        Returns:
            补充后的测试用例列表
        """
        print(f"    DEBUG: _supplement_boundary_cases 被调用，测试用例总数: {len(test_cases)}")

        # 统计已有的边界值用例类型
        boundary_cases = [c for c in test_cases if c.get('category') == 'boundary']
        existing_titles = [c.get('title', '') for c in boundary_cases]

        # DEBUG: 打印现有边界值用例
        if boundary_cases:
            print(f"    DEBUG: 现有边界值用例: {len(boundary_cases)}个")
            for t in existing_titles[:5]:
                print(f"      - {t}")

        # 需要补充的边界值类型
        needed_types = []
        if not any('负数' in t or t.endswith('-1') for t in existing_titles):
            needed_types.append('negative')
        if not any('浮点' in t or '0.01' in t for t in existing_titles):
            needed_types.append('float')
        if not any('超长' in t or '2000' in t for t in existing_titles):
            needed_types.append('long')

        print(f"    DEBUG: 需要补充的边界值类型: {needed_types}")

        if not needed_types:
            return test_cases

        # 获取API信息
        endpoint_path = api_data.get('endpoint_path', '')
        http_method = api_data.get('http_method', '').upper()
        request_params = api_data.get('request_parameters', {})
        params_info = self._extract_params_for_templates(request_params)
        param_names = list(params_info.keys())

        # 获取基础URL
        base_url = getattr(self, 'current_base_url', self.base_url).rstrip('/')
        config_base_path = self.config.get('llm', {}).get('base_path', '')
        full_path = config_base_path.rstrip('/') + '/' + endpoint_path.lstrip('/') if config_base_path else endpoint_path
        full_url = f"{base_url}{full_path}"

        # 获取有效的必填参数
        required_params = self._get_required_params_with_examples(params_info)

        # 生成补充用例
        supplemented = []
        case_num = len(boundary_cases) + 1

        for needed in needed_types:
            if needed == 'negative' and param_names:
                # 负数边界：找数值类型参数
                for pn in param_names:
                    ptype = params_info.get(pn, {}).get('type', '')
                    if ptype in ['integer', 'number']:
                        test_params = required_params.copy()
                        test_params[pn] = -1
                        supplemented.append({
                            "case_id": f"BOU{case_num:03d}",
                            "title": f"{pn}为负数",
                            "category": "boundary",
                            "request": {
                                "method": http_method,
                                "url": full_url,
                                "headers": {"Content-Type": "application/json"},
                                "params": test_params
                            },
                            "expected": {
                                "status_code": 400,
                                "response": {"message": "参数错误"}
                            }
                        })
                        case_num += 1
                        break

            elif needed == 'float' and param_names:
                # 浮点边界：找数值类型参数
                for pn in param_names:
                    ptype = params_info.get(pn, {}).get('type', '')
                    if ptype in ['integer', 'number']:
                        test_params = required_params.copy()
                        test_params[pn] = 0.01
                        supplemented.append({
                            "case_id": f"BOU{case_num:03d}",
                            "title": f"{pn}为浮点数0.01",
                            "category": "boundary",
                            "request": {
                                "method": http_method,
                                "url": full_url,
                                "headers": {"Content-Type": "application/json"},
                                "params": test_params
                            },
                            "expected": {
                                "status_code": 400,
                                "response": {"message": "参数错误"}
                            }
                        })
                        case_num += 1
                        break

            elif needed == 'long' and param_names:
                # 超长字符串边界：找字符串类型参数
                for pn in param_names:
                    ptype = params_info.get(pn, {}).get('type', '')
                    if ptype == 'string':
                        test_params = required_params.copy()
                        test_params[pn] = "a" * 2000
                        supplemented.append({
                            "case_id": f"BOU{case_num:03d}",
                            "title": f"{pn}为2000字符",
                            "category": "boundary",
                            "request": {
                                "method": http_method,
                                "url": full_url,
                                "headers": {"Content-Type": "application/json"},
                                "params": test_params
                            },
                            "expected": {
                                "status_code": 400,
                                "response": {"message": "参数错误"}
                            }
                        })
                        case_num += 1
                        break

        if supplemented:
            print(f"  -> 补充边界值用例: {len(supplemented)}个 ({', '.join(needed_types)})")
            test_cases.extend(supplemented)

        return test_cases

    def _generate_fallback_batch(
        self,
        api_data: Dict[str, Any],
        counts: Dict[str, int],
        categories: list
    ) -> List[Dict[str, Any]]:
        """备用生成：只生成指定类别

        对于无参API，正确生成空params的用例。
        """
        endpoint_path = api_data.get('endpoint_path', '')
        http_method = api_data.get('http_method', '').upper()
        request_params = api_data.get('request_parameters', {})
        params_info = self._extract_params_for_templates(request_params)

        # 获取基础URL（使用服务特定的URL）
        base_url = getattr(self, 'current_base_url', self.base_url).rstrip('/')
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

        # 检测是否为无参API
        has_request_params = len(params_info) > 0

        test_cases = []
        case_num = {'equivalence': 1, 'boundary': 1, 'normal': 1, 'abnormal': 1}

        for cat in categories:
            # 无参API的特殊处理
            if not has_request_params:
                if cat == 'equivalence':
                    test_cases.append({
                        "case_id": f"EQU{case_num['equivalence']:03d}",
                        "title": "基本查询",
                        "category": "equivalence",
                        "request": {"method": http_method, "url": full_url, "headers": {"Content-Type": "application/json"}, "params": {}},
                        "expected": {"status_code": 200, "response": {"data": "exists"}}
                    })
                    case_num['equivalence'] += 1
                elif cat == 'normal':
                    test_cases.append({
                        "case_id": f"NOR{case_num['normal']:03d}",
                        "title": "正常使用",
                        "category": "normal",
                        "request": {"method": http_method, "url": full_url, "headers": {"Content-Type": "application/json"}, "params": {}},
                        "expected": {"status_code": 200, "response": {"data": "exists"}}
                    })
                    case_num['normal'] += 1
                elif cat == 'abnormal':
                    test_cases.append({
                        "case_id": f"ABN{case_num['abnormal']:03d}",
                        "title": "认证异常 - token无效",
                        "category": "abnormal",
                        "request": {"method": http_method, "url": full_url, "headers": {"Content-Type": "application/json", "Authorization": "Bearer invalid_token"}, "params": {}},
                        "expected": {"status_code": 401, "response": {"message": "exists"}}
                    })
                    case_num['abnormal'] += 1
                # 无参API不生成边界值用例
                continue

            # 有参API的生成逻辑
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
                    example = param_info.get('example')
                    # 根据类型和example值计算边界值
                    if ptype in ['integer', 'number']:
                        # 数值类型：根据example值计算边界值
                        if example is not None:
                            try:
                                example_val = float(example)
                                if example_val > 0:
                                    # example > 0：测试 example-1, example+1
                                    boundary_modes = ['example_minus_1', 'example_plus_1', 'negative', 'big']
                                    mode = boundary_modes[idx % len(boundary_modes)]
                                    if mode == 'example_minus_1':
                                        value = example_val - 1
                                        title = f"{param_name}为{example_val-1}"
                                    elif mode == 'example_plus_1':
                                        value = example_val + 1
                                        title = f"{param_name}为{example_val+1}"
                                    elif mode == 'negative':
                                        value = -1
                                        title = f"{param_name}为负数"
                                    else:
                                        value = example_val * 10 if example_val > 0 else 999999999
                                        title = f"{param_name}为超大数"
                                elif example_val == 0:
                                    # example = 0：测试负数
                                    value = -1
                                    title = f"{param_name}为负数"
                                else:
                                    # example < 0：测试正数边界
                                    value = abs(example_val) + 1
                                    title = f"{param_name}为{value}"
                            except (ValueError, TypeError):
                                value = 0
                                title = f"{param_name}为零"
                        else:
                            # 无example时使用默认值
                            boundary_modes = ['negative', 'zero', 'float', 'big']
                            mode = boundary_modes[idx % len(boundary_modes)]
                            if mode == 'negative':
                                value = -1
                                title = f"{param_name}为负数"
                            elif mode == 'zero':
                                value = 0
                                title = f"{param_name}为零"
                            elif mode == 'float':
                                value = 0.01
                                title = f"{param_name}为浮点数"
                            else:
                                value = 999999999
                                title = f"{param_name}为超大数"
                    else:
                        # 字符串类型：根据example长度计算
                        if example and isinstance(example, str):
                            example_len = len(example)
                            if example_len > 0:
                                # example长度+100 或 example长度×2
                                long_len = max(example_len + 100, example_len * 2)
                            else:
                                long_len = 2000
                            value = "a" * long_len
                            title = f"{param_name}为{long_len}字符"
                        else:
                            value = "a" * 2000
                            title = f"{param_name}为2000字符"
                    test_cases.append({
                        "case_id": f"BOU{case_num['boundary']:03d}",
                        "title": title,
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
        """备用生成方法：基于规则生成完整用例

        对于有请求参数的API，生成更完整的测试用例覆盖所有参数。
        对于无参API，只生成基本查询和认证异常用例。
        """
        endpoint_path = api_data.get('endpoint_path', '')
        http_method = api_data.get('http_method', '').upper()
        request_params = api_data.get('request_parameters', {})
        params_info = self._extract_params_for_templates(request_params)

        # 获取基础URL（使用服务特定的URL）
        base_url = getattr(self, 'current_base_url', self.base_url).rstrip('/')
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

        # 检测是否为无参API
        has_request_params = len(params_info) > 0

        if not has_request_params:
            # 无参API：只生成基本查询和认证异常
            # 等价类 - 基本查询
            test_cases.append({
                "case_id": f"EQU{case_num:03d}",
                "title": "基本查询",
                "category": "equivalence",
                "request": {
                    "method": http_method,
                    "url": full_url,
                    "headers": {"Content-Type": "application/json"},
                    "params": {}
                },
                "expected": {
                    "status_code": 200,
                    "response": {"data": "exists"}
                }
            })
            case_num += 1

            # 正常流
            test_cases.append({
                "case_id": f"NOR{case_num:03d}",
                "title": "正常使用",
                "category": "normal",
                "request": {
                    "method": http_method,
                    "url": full_url,
                    "headers": {"Content-Type": "application/json"},
                    "params": {}
                },
                "expected": {
                    "status_code": 200,
                    "response": {"data": "exists"}
                }
            })
            case_num += 1

            # 异常流 - 认证异常
            test_cases.append({
                "case_id": f"ABN{case_num:03d}",
                "title": "认证异常 - token无效",
                "category": "abnormal",
                "request": {
                    "method": http_method,
                    "url": full_url,
                    "headers": {"Content-Type": "application/json", "Authorization": "Bearer invalid_token"},
                    "params": {}
                },
                "expected": {
                    "status_code": 401,
                    "response": {"message": "exists"}
                }
            })
            case_num += 1

            return test_cases

        # 有参API：生成完整的测试用例
        param_names = list(params_info.keys())

        # ========== 1. 有效等价类（1个）：所有参数使用有效值 ==========
        # 有效等价类只生成1个用例，一次覆盖所有参数的有效值组合
        valid_params = {}
        for param_name, info in params_info.items():
            enum_values = info.get('enum_values', [])
            example = info.get('example', '')
            if enum_values:
                valid_params[param_name] = enum_values[0]
            elif example:
                valid_params[param_name] = example
            else:
                # 根据类型生成默认值
                ptype = info.get('type', 'string')
                if ptype == 'boolean':
                    valid_params[param_name] = True
                elif ptype in ['integer', 'number']:
                    valid_params[param_name] = 1
                else:
                    valid_params[param_name] = "test"

        test_cases.append({
            "case_id": f"EQU{case_num:03d}",
            "title": "所有参数使用有效值",
            "category": "equivalence",
            "request": {
                "method": http_method,
                "url": full_url,
                "headers": {"Content-Type": "application/json"},
                "params": valid_params
            },
            "expected": {
                "status_code": 200,
                "response": {"data": "exists"}
            }
        })
        case_num += 1

        # ========== 2. 无效等价类：每个参数使用无效值 ==========
        # 无效等价类每个参数单独测试，验证参数校验
        # 每个用例包含所有参数，只修改目标参数为无效值
        invalid_values_by_type = {
            'string': '',                       # 空字符串
            'integer': -999999,                 # 超大负数
            'number': -999999.99,               # 浮点负数
            'boolean': 'invalid',               # 非布尔值
        }
        for param_name in param_names:
            param_info = params_info.get(param_name, {})
            ptype = param_info.get('type', 'string')
            invalid_value = invalid_values_by_type.get(ptype, 'invalid_value')

            # 构建包含所有参数的请求，只修改目标参数为无效值
            test_params = valid_params.copy()
            test_params[param_name] = invalid_value

            test_cases.append({
                "case_id": f"EQU{case_num:03d}",
                "title": f"{param_name}设置为{invalid_value}",
                "category": "equivalence",
                "request": {
                    "method": http_method,
                    "url": full_url,
                    "headers": {"Content-Type": "application/json"},
                    "params": test_params
                },
                "expected": {
                    "status_code": 400,
                    "response": {"data": "exists"}
                }
            })
            case_num += 1

        # ========== 3. 超长字符串测试 ==========
        # 字符串类型参数测试超长值（超过正常业务长度）
        long_string = "a" * 2000  # 2000字符超长字符串
        for param_name in param_names:
            param_info = params_info.get(param_name, {})
            ptype = param_info.get('type', '')

            if ptype == 'string':
                test_params = valid_params.copy()
                test_params[param_name] = long_string

                test_cases.append({
                    "case_id": f"EQU{case_num:03d}",
                    "title": f"{param_name}设置为超长字符串",
                    "category": "equivalence",
                    "request": {
                        "method": http_method,
                        "url": full_url,
                        "headers": {"Content-Type": "application/json"},
                        "params": test_params
                    },
                    "expected": {
                        "status_code": 400,
                        "response": {"data": "exists"}
                    }
                })
                case_num += 1

        # ========== 4. 边界值测试 ==========
        # 根据参数类型设计边界值测试
        # 每个用例包含所有参数，只修改目标参数的边界值
        for param_name in param_names:
            param_info = params_info.get(param_name, {})
            ptype = param_info.get('type', '')
            enum_values = param_info.get('enum_values', [])

            if enum_values:
                # 枚举类型：测试枚举值
                for enum_val in enum_values[:2]:  # 最多测试前两个枚举值
                    test_params = valid_params.copy()
                    test_params[param_name] = enum_val

                    test_cases.append({
                        "case_id": f"BOU{case_num:03d}",
                        "title": f"{param_name}设置为{enum_val}",
                        "category": "boundary",
                        "request": {
                            "method": http_method,
                            "url": full_url,
                            "headers": {"Content-Type": "application/json"},
                            "params": test_params
                        },
                        "expected": {
                            "status_code": 200,
                            "response": {"data": "exists"}
                        }
                    })
                    case_num += 1

            elif ptype in ['integer', 'number']:
                # 数值类型：测试0、1
                for value in [0, 1]:
                    test_params = valid_params.copy()
                    test_params[param_name] = value

                    test_cases.append({
                        "case_id": f"BOU{case_num:03d}",
                        "title": f"{param_name}设置为{value}",
                        "category": "boundary",
                        "request": {
                            "method": http_method,
                            "url": full_url,
                            "headers": {"Content-Type": "application/json"},
                            "params": test_params
                        },
                        "expected": {
                            "status_code": 200,
                            "response": {"data": "exists"}
                        }
                    })
                    case_num += 1

            elif ptype == 'string':
                # 字符串类型：测试空字符串
                test_params = valid_params.copy()
                test_params[param_name] = ''

                test_cases.append({
                    "case_id": f"BOU{case_num:03d}",
                    "title": f"{param_name}设置为空字符串",
                    "category": "boundary",
                    "request": {
                        "method": http_method,
                        "url": full_url,
                        "headers": {"Content-Type": "application/json"},
                        "params": test_params
                    },
                    "expected": {
                        "status_code": 200,
                        "response": {"data": "exists"}
                    }
                })
                case_num += 1

        # ========== 5. 正常流（1个）：使用所有必填参数 ==========
        required_params = {}
        for param_name, info in params_info.items():
            if info.get('required'):
                enum_values = info.get('enum_values', [])
                example = info.get('example', '')
                if enum_values:
                    required_params[param_name] = enum_values[0]
                elif example:
                    required_params[param_name] = example
                else:
                    ptype = info.get('type', 'string')
                    if ptype == 'boolean':
                        required_params[param_name] = True
                    elif ptype in ['integer', 'number']:
                        required_params[param_name] = 1
                    else:
                        required_params[param_name] = "test"

        test_cases.append({
            "case_id": f"NOR{case_num:03d}",
            "title": "使用所有必填参数",
            "category": "normal",
            "request": {
                "method": http_method,
                "url": full_url,
                "headers": {"Content-Type": "application/json"},
                "params": required_params
            },
            "expected": {
                "status_code": 200,
                "response": {"data": "exists"}
            }
        })
        case_num += 1

        # ========== 6. 异常流测试 ==========
        for param_name in param_names:
            param_info = params_info.get(param_name, {})
            ptype = param_info.get('type', '')

            # 类型错误测试
            if ptype in ['integer', 'number']:
                test_cases.append({
                    "case_id": f"ABN{case_num:03d}",
                    "title": f"{param_name}设置为非数字类型",
                    "category": "abnormal",
                    "request": {
                        "method": http_method,
                        "url": full_url,
                        "headers": {"Content-Type": "application/json"},
                        "params": {param_name: "abc"}
                    },
                    "expected": {
                        "status_code": 400,
                        "response": {"message": "参数错误"}
                    }
                })
                case_num += 1

            # 必填参数缺失测试
            if param_info.get('required'):
                test_cases.append({
                    "case_id": f"ABN{case_num:03d}",
                    "title": f"{param_name}缺失",
                    "category": "abnormal",
                    "request": {
                        "method": http_method,
                        "url": full_url,
                        "headers": {"Content-Type": "application/json"},
                        "params": {}  # 缺失该参数
                    },
                    "expected": {
                        "status_code": 400,
                        "response": {"message": "参数错误"}
                    }
                })
                case_num += 1

        return test_cases

    def _supplement_missing_tests(
        self,
        test_cases: List[Dict[str, Any]],
        api_data: Dict[str, Any]
    ) -> List[Dict[str, Any]]:
        """补充缺失的测试类型

        检查当前用例是否覆盖了所有五种参数测试类型，
        如果缺少则为所有相关参数生成完整的测试用例。

        五种参数测试类型：
        1. 空参 (empty) - 必填参数缺失
        2. 非法参 (illegal) - 无效值测试
        3. 边界参 (boundary) - 边界值测试
        4. 超长参 (long_string) - 超长字符串测试
        5. 错误参 (error) - 类型错误测试

        Args:
            test_cases: 已生成的测试用例列表
            api_data: API数据

        Returns:
            补充后的测试用例列表
        """
        request_params = api_data.get('request_parameters', {})
        params_info = self._extract_params_for_templates(request_params)
        param_names = list(params_info.keys())

        if not param_names:
            return test_cases

        # 检测请求类型：body还是params
        has_body = any(p.get('in') == 'body' for p in request_params) if isinstance(request_params, list) else False
        request_key = 'body' if has_body else 'params'

        # 统计当前已有的测试类型覆盖情况（按参数名）
        covered_long_string_params = set()
        covered_boundary_params = set()
        covered_type_error_params = set()
        covered_missing_params = set()
        covered_illegal_params = set()

        for case in test_cases:
            title = case.get('title', '')
            category = case.get('category', '')

            # 提取参数名
            import re
            param_match = re.search(r'(\w+)设置为', title) or re.search(r'(\w+)缺失', title) or re.search(r'(\w+)使用', title)

            # 检测超长字符串测试
            if '超长' in title and param_match:
                covered_long_string_params.add(param_match.group(1))

            # 检测边界值测试
            if category == 'boundary' and param_match:
                covered_boundary_params.add(param_match.group(1))

            # 检测类型错误测试
            if ('非数字' in title or '类型错误' in title or '非法类型' in title) and param_match:
                covered_type_error_params.add(param_match.group(1))

            # 检测必填参数缺失测试
            if ('缺失' in title or '缺少' in title) and param_match:
                covered_missing_params.add(param_match.group(1))

            # 检测无效值测试（空字符串、超范围数值等）- 属于等价类但不是超长和边界
            if category == 'equivalence':
                # 空字符串测试（属于边界值，不是无效等价类）
                if '空字符串' not in title:
                    # 超长字符串测试已单独处理
                    if '超长' not in title and param_match:
                        covered_illegal_params.add(param_match.group(1))

        # 生成需要补充的用例
        supplemented_cases = list(test_cases)
        case_num = len(test_cases) + 1

        endpoint_path = api_data.get('endpoint_path', '')
        http_method = api_data.get('http_method', '').upper()

        # 获取基础URL（使用服务特定的URL）
        base_url = getattr(self, 'current_base_url', self.base_url).rstrip('/')
        config_base_path = self.config.get('llm', {}).get('base_path', '')
        full_path = config_base_path.rstrip('/') + '/' + endpoint_path.lstrip('/') if config_base_path else endpoint_path
        full_url = f"{base_url}{full_path}"

        # 替换路径参数
        for pn in re.findall(r'\{(\w+)\}', endpoint_path):
            full_url = full_url.replace(f'{{{pn}}}', '123')

        # 构建有效参数值
        valid_params = {}
        for param_name, info in params_info.items():
            enum_values = info.get('enum_values', [])
            example = info.get('example', '')
            if enum_values:
                valid_params[param_name] = enum_values[0]
            elif example:
                valid_params[param_name] = example
            else:
                ptype = info.get('type', 'string')
                if ptype == 'boolean':
                    valid_params[param_name] = True
                elif ptype in ['integer', 'number']:
                    valid_params[param_name] = 1
                else:
                    valid_params[param_name] = "test"

        long_string = "a" * 2000

        # 为每个字符串类型参数补充超长字符串测试
        for param_name in param_names:
            if param_name in covered_long_string_params:
                continue
            param_info = params_info.get(param_name, {})
            if param_info.get('type') == 'string':
                test_params = valid_params.copy()
                test_params[param_name] = long_string

                supplemented_cases.append({
                    "case_id": f"EQU{case_num:03d}",
                    "title": f"{param_name}设置为超长字符串",
                    "category": "equivalence",
                    "request": {
                        "method": http_method,
                        "url": full_url,
                        "headers": {"Content-Type": "application/json"},
                        request_key: test_params
                    },
                    "expected": {
                        "status_code": 400,
                        "response": {"data": "exists"}
                    }
                })
                case_num += 1

        # 为每个参数补充边界值测试
        for param_name in param_names:
            if param_name in covered_boundary_params:
                continue
            param_info = params_info.get(param_name, {})
            ptype = param_info.get('type', '')
            enum_values = param_info.get('enum_values', [])

            if enum_values:
                # 枚举类型：测试枚举值
                for enum_val in enum_values[:2]:
                    test_params = valid_params.copy()
                    test_params[param_name] = enum_val

                    supplemented_cases.append({
                        "case_id": f"BOU{case_num:03d}",
                        "title": f"{param_name}设置为{enum_val}",
                        "category": "boundary",
                        "request": {
                            "method": http_method,
                            "url": full_url,
                            "headers": {"Content-Type": "application/json"},
                            request_key: test_params
                        },
                        "expected": {
                            "status_code": 200,
                            "response": {"data": "exists"}
                        }
                    })
                    case_num += 1
            elif ptype in ['integer', 'number']:
                # 数值类型：测试0、1
                for value in [0, 1]:
                    test_params = valid_params.copy()
                    test_params[param_name] = value

                    supplemented_cases.append({
                        "case_id": f"BOU{case_num:03d}",
                        "title": f"{param_name}设置为{value}",
                        "category": "boundary",
                        "request": {
                            "method": http_method,
                            "url": full_url,
                            "headers": {"Content-Type": "application/json"},
                            request_key: test_params
                        },
                        "expected": {
                            "status_code": 200,
                            "response": {"data": "exists"}
                        }
                    })
                    case_num += 1
            elif ptype == 'string':
                # 字符串类型：测试空字符串
                test_params = valid_params.copy()
                test_params[param_name] = ''

                supplemented_cases.append({
                    "case_id": f"BOU{case_num:03d}",
                    "title": f"{param_name}设置为空字符串",
                    "category": "boundary",
                    "request": {
                        "method": http_method,
                        "url": full_url,
                        "headers": {"Content-Type": "application/json"},
                        request_key: test_params
                    },
                    "expected": {
                        "status_code": 200,
                        "response": {"data": "exists"}
                    }
                })
                case_num += 1

        # 为每个数值类型参数补充类型错误测试
        for param_name in param_names:
            if param_name in covered_type_error_params:
                continue
            param_info = params_info.get(param_name, {})
            if param_info.get('type') in ['integer', 'number']:
                test_params = {param_name: "abc"}

                supplemented_cases.append({
                    "case_id": f"ABN{case_num:03d}",
                    "title": f"{param_name}设置为非数字类型",
                    "category": "abnormal",
                    "request": {
                        "method": http_method,
                        "url": full_url,
                        "headers": {"Content-Type": "application/json"},
                        request_key: test_params
                    },
                    "expected": {
                        "status_code": 400,
                        "response": {"data": "exists"}
                    }
                })
                case_num += 1

        # 为每个必填参数补充缺失测试
        for param_name, info in params_info.items():
            if param_name in covered_missing_params:
                continue
            if info.get('required'):
                supplemented_cases.append({
                    "case_id": f"ABN{case_num:03d}",
                    "title": f"{param_name}缺失",
                    "category": "abnormal",
                    "request": {
                        "method": http_method,
                        "url": full_url,
                        "headers": {"Content-Type": "application/json"},
                        request_key: {}
                    },
                    "expected": {
                        "status_code": 400,
                        "response": {"data": "exists"}
                    }
                })
                case_num += 1

        # 为每个参数补充无效等价类测试（空字符串、超范围数值等）
        invalid_values_by_type = {
            'string': '',                       # 空字符串
            'integer': -999999,                 # 超大负数
            'number': -999999.99,               # 浮点负数
            'boolean': 'invalid',               # 非布尔值
        }
        for param_name in param_names:
            if param_name in covered_illegal_params:
                continue
            param_info = params_info.get(param_name, {})
            ptype = param_info.get('type', 'string')
            invalid_value = invalid_values_by_type.get(ptype, 'invalid_value')

            test_params = valid_params.copy()
            test_params[param_name] = invalid_value

            supplemented_cases.append({
                "case_id": f"EQU{case_num:03d}",
                "title": f"{param_name}设置为{invalid_value}",
                "category": "equivalence",
                "request": {
                    "method": http_method,
                    "url": full_url,
                    "headers": {"Content-Type": "application/json"},
                    request_key: test_params
                },
                "expected": {
                    "status_code": 400,
                    "response": {"data": "exists"}
                }
            })
            case_num += 1

        return supplemented_cases

    def generate(self, api_data: Dict[str, Any], doc_path: str = '') -> List[Dict[str, Any]]:
        """生成测试用例（每个接口只调用一次LLM）

        Args:
            api_data: 清洗后的 API 数据字典
            doc_path: 源文档路径（用于获取正确的服务URL）

        Returns:
            测试用例列表
        """
        # 根据文档路径获取正确的服务URL
        if hasattr(self.config, 'get_server_url'):
            self.current_base_url = self.config.get_server_url(doc_path)
        else:
            self.current_base_url = self.config.get('test_server', {}).get('url', 'http://120.79.173.8:8201')
        # 分析API参数数量，动态调整用例数量
        param_count = self._count_api_params(api_data)

        # 各类别用例数量
        # 等价类：最多5个（1个有效+2-4个无效）
        # 边界值：根据参数数量
        # 正常流：最多2个
        # 异常流：根据参数数量
        counts = {
            'equivalence': min(5, max(3, param_count)),
            'boundary': min(8, max(4, param_count)),
            'normal': 2,
            'abnormal': min(8, max(4, param_count)),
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
        final_cases = []
        seen_cases = set()

        def _extract_case_key(title: str, category: str) -> str:
            """提取用例的核心key，用于去重

            规则：
            - "[参数名]缺失" / "缺少必填参数[参数名]" -> "{category}:{param}:缺失"
            - "[参数名]设置为空字符串" -> "{category}:{param}:空字符串"
            - "[参数名]设置为[值]" -> "{category}:{param}:设置值"
            - "所有参数使用有效值" -> "{category}:所有参数有效"
            - "使用所有必填参数" -> "{category}:必填参数有效"
            - 其他情况使用原标题
            """
            import re

            # 提取参数名的模式
            param_patterns = [
                (r'缺少必填参数(\w+)', 1),      # "缺少必填参数name"
                (r'(\w+)缺失', 1),               # "name缺失"
                (r'(\w+)设置为(.+)', 1),         # "name设置为空字符串"
                (r'(\w+)使用(.+)', 1),           # "name使用有效值"
            ]

            for pattern, group_idx in param_patterns:
                match = re.search(pattern, title)
                if match:
                    param = match.group(group_idx)
                    # 判断测试类型
                    if '缺失' in title or '缺少' in title:
                        test_type = '缺失'
                    elif '空字符串' in title:
                        test_type = '空字符串'
                    elif '无效' in title:
                        test_type = '无效'
                    elif '非数字' in title:
                        test_type = '类型错误'
                    else:
                        test_type = '设置值'
                    return f"{category}:{param}:{test_type}"

            # 特殊标题
            if '所有参数使用有效值' in title:
                return f"{category}:所有参数有效"
            if '使用所有必填参数' in title:
                return f"{category}:必填参数有效"
            if '基本查询' in title or '正常使用' in title:
                return f"{category}:正常查询"

            # 默认使用原标题
            return f"{category}:{title}"

        for case in unique_cases:
            cat = case.get('category', '')
            title = case.get('title', '')

            case_key = _extract_case_key(title, cat)

            if case_key not in seen_cases:
                seen_cases.add(case_key)
                final_cases.append(case)

        # 补充缺失的测试类型（超长字符串、类型错误、必填参数缺失、边界值等）
        final_cases = self._supplement_missing_tests(final_cases, api_data)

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
        base_url = getattr(self, 'current_base_url', self.base_url).rstrip('/')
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

    def _regenerate_invalid_cases(self, test_cases: List[Dict[str, Any]], api_data: Dict[str, Any]) -> List[Dict[str, Any]]:
        """重新生成无效的测试用例

        识别无效用例并重新生成有效的替换用例：
        - request.url 为空或 "None"
        - request.params 为 None
        - request 字段缺失或不完整

        Args:
            test_cases: 测试用例列表
            api_data: API 数据字典

        Returns:
            包含有效用例的列表（无效用例已被重新生成）
        """
        import re

        endpoint_path = api_data.get('endpoint_path', '')
        http_method = api_data.get('http_method', '').upper()
        request_params = api_data.get('request_parameters', {})
        params_info = self._extract_params_for_templates(request_params)
        param_names = list(params_info.keys())

        # 获取基础URL
        base_url = getattr(self, 'current_base_url', self.base_url).rstrip('/')
        config_base_path = self.config.get('llm', {}).get('base_path', '')
        full_path = config_base_path.rstrip('/') + '/' + endpoint_path.lstrip('/') if config_base_path else endpoint_path
        full_url = f"{base_url}{full_path}"

        # 提取路径参数
        path_params = {}
        for pn in re.findall(r'\{(\w+)\}', endpoint_path):
            path_params[pn] = '123' if 'Id' in pn or 'id' in pn else 'value'
        for pn, pv in path_params.items():
            full_url = full_url.replace(f'{{{pn}}}', str(pv))

        valid_cases = []
        invalid_count = {'url_empty': 0, 'url_none': 0, 'params_none': 0, 'missing_request': 0}
        regenerated_cases = []

        for idx, case in enumerate(test_cases):
            case = dict(case)
            request = case.get('request', {})
            case_id = case.get('case_id', f'UNK{idx:03d}')
            title = case.get('title', '')
            category = case.get('category', '')

            is_invalid = False

            # 检查 request 是否存在
            if not request or not isinstance(request, dict):
                invalid_count['missing_request'] += 1
                is_invalid = True
            else:
                url = request.get('url', '')
                params = request.get('params')

                # 检查 URL 是否为空
                if not url or url == '':
                    invalid_count['url_empty'] += 1
                    is_invalid = True
                # 检查 URL 是否为 "None" 字符串
                elif url == 'None':
                    invalid_count['url_none'] += 1
                    is_invalid = True
                # 检查 params 是否为 None
                elif params is None:
                    invalid_count['params_none'] += 1
                    is_invalid = True

            if is_invalid:
                # 重新生成有效用例
                regenerated = self._regenerate_single_case(
                    case_id=case_id,
                    title=title,
                    category=category,
                    full_url=full_url,
                    params_info=params_info,
                    param_names=param_names,
                    idx=idx,
                    invalid_count=invalid_count
                )
                if regenerated:
                    regenerated_cases.append(regenerated)
            else:
                # 用例有效，直接添加
                valid_cases.append(case)

        # 打印统计
        total_invalid = sum(invalid_count.values())
        if total_invalid > 0:
            print(f"  -> 重新生成 {total_invalid} 个无效用例 (URL空:{invalid_count['url_empty']}, URL='None':{invalid_count['url_none']}, params=None:{invalid_count['params_none']}, 缺失request:{invalid_count['missing_request']})")

        # 合并有效用例和重新生成的用例
        all_valid = valid_cases + regenerated_cases
        return all_valid

    def _regenerate_single_case(
        self,
        case_id: str,
        title: str,
        category: str,
        full_url: str,
        params_info: Dict[str, Dict],
        param_names: List[str],
        idx: int,
        invalid_count: Dict[str, int]
    ) -> Optional[Dict[str, Any]]:
        """重新生成单个测试用例

        Args:
            case_id: 原用例ID
            title: 原用例标题
            category: 用例类别
            full_url: 完整的API URL
            params_info: 参数信息字典
            param_names: 参数名列表
            idx: 用例索引
            invalid_count: 无效用例计数字典

        Returns:
            重新生成的用例，或None（如果无法生成）
        """
        # 从标题中提取被测试的参数名
        param_name = self._extract_param_from_title(title, param_names)

        # 如果无法从标题提取，从ID提取
        if not param_name and param_names:
            param_name = param_names[idx % len(param_names)]

        if not param_name or not param_names:
            # 无法确定测试参数，生成通用异常用例
            return {
                "case_id": case_id,
                "title": title if title else f"认证异常测试",
                "category": category or "abnormal",
                "request": {
                    "method": "GET",
                    "url": full_url,
                    "headers": {"Content-Type": "application/json", "Authorization": "Bearer invalid_token"},
                    "params": {}
                },
                "expected": {
                    "status_code": 401,
                    "response": {"message": "exists"}
                }
            }

        param_info = params_info.get(param_name, {})
        ptype = param_info.get('type', '')

        # 根据category生成对应的异常值
        if category == 'abnormal':
            # 异常流测试：使用无效值
            if ptype in ['integer', 'number']:
                test_value = "abc"  # 类型错误
            elif ptype == 'string':
                test_value = "<script>alert('xss')</script>"  # XSS测试
            else:
                test_value = "invalid_value"

            return {
                "case_id": case_id,
                "title": title if title else f"{param_name}异常值测试",
                "category": "abnormal",
                "request": {
                    "method": "GET",
                    "url": full_url,
                    "headers": {"Content-Type": "application/json"},
                    "params": {param_name: test_value}
                },
                "expected": {
                    "status_code": 400,
                    "response": {"message": "参数错误"}
                }
            }
        else:
            # 其他类别：生成有效用例
            example_value = param_info.get('example')
            if example_value is None:
                example_value = param_info.get('default', 1 if ptype in ['integer', 'number'] else "test")

            return {
                "case_id": case_id,
                "title": title if title else f"{param_name}有效值测试",
                "category": category or "equivalence",
                "request": {
                    "method": "GET",
                    "url": full_url,
                    "headers": {"Content-Type": "application/json"},
                    "params": {param_name: example_value}
                },
                "expected": {
                    "status_code": 200,
                    "response": {"data": "exists"}
                }
            }

    def _extract_param_from_title(self, title: str, param_names: List[str]) -> str:
        """从用例标题中提取参数名

        Args:
            title: 用例标题
            param_names: 参数名列表

        Returns:
            提取的参数名，如果未找到则返回空字符串
        """
        if not title or not param_names:
            return ""

        # 尝试从标题开头提取（如 "nurseNameXSS注入测试" -> "nurseName"）
        for param_name in param_names:
            if title.startswith(param_name):
                return param_name

        # 尝试匹配 "XXX异常" 模式
        for param_name in param_names:
            if param_name in title:
                return param_name

        return ""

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

        # 检测是否有请求参数
        has_request_params = bool(params_text.strip()) and params_text.strip() != '[]' and 'request_parameters' not in str(request_params)

        # 构建接口类型提示
        interface_type_hint = ""

        # 如果没有请求参数，添加特殊提示
        if not has_request_params:
            interface_type_hint = "\n## 接口类型：无参查询接口\n此接口没有定义请求参数：\n- 测试用例的 params 使用空对象 {{}}\n- 只需验证 API 能正常返回数据\n- 异常测试可验证认证/权限异常"

        elif is_query:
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
这是一个列表查询接口，返回 data 包含列表数据。

## 响应验证规则（必须严格遵守）
- success 时：status_code=200（不要预设 response.code）
- response.data 是列表，使用通用验证：
  * **必须使用 "array_length>=0"**（允许空数组，因为查询可能无结果）
  * 不要预设数据一定存在或数量
- **绝对禁止**臆测具体字段名或数据内容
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
