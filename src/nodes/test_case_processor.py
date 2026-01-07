"""
用例处理器

功能:
- 逐接口处理
- 生成测试用例 → 执行 → 断言
- 逐条写入 test_results/
"""

import json
from datetime import datetime
from pathlib import Path
from typing import Dict, Any, List

from src.llm_client import LLMClient
from src.nodes.http_executor import HTTPExecutor
from src.nodes.db_validator import DBValidator


class TestCaseProcessor:
    def __init__(self, config: Dict[str, Any], llm_client: LLMClient) -> None:
        self.config = config
        self.llm_client = llm_client
        self.http_executor = HTTPExecutor(config)
        self.db_validator = DBValidator(config)
        self.results_dir = Path("test_results")
        self.results_dir.mkdir(parents=True, exist_ok=True)

    def process_interface(self, interface_data: Dict, interface_name: str) -> List[Dict]:
        """处理单个接口的所有测试用例"""
        prompt_entries = interface_data.get('test_prompt_entries', [])
        results = []

        for i, entry in enumerate(prompt_entries):
            # 1. LLM 生成测试用例（从提示词生成）
            test_cases = self._generate_cases(entry)

            if not test_cases:
                print(f"  用例生成失败: {entry.get('type', 'unknown')}")
                continue

            # 处理每个测试用例
            for test_case in test_cases:
                # 2. 数据库执行前查询
                before_state = None
                if test_case.get('database_check', {}).get('enabled'):
                    before_state = self.db_validator.before_request(test_case)

                # 3. 本地执行 HTTP 请求
                http_result = self._execute_request(test_case)

                # 4. 数据库执行后查询
                after_state = None
                if test_case.get('database_check', {}).get('enabled'):
                    after_state = self.db_validator.after_request(test_case)

                # 5. 数据库对比
                db_validation = {}
                if test_case.get('database_check', {}).get('enabled'):
                    db_validation = self.db_validator.compare(
                        before_state, after_state, test_case
                    )

                # 6. LLM 断言
                assertion = self._assert(test_case, http_result, db_validation)

                # 7. 构建结果
                result = self._build_result(
                    test_case, http_result, db_validation, assertion
                )

                # 8. 逐条写入
                self._append_result(result, interface_name)
                results.append(result)

                passed = assertion.get('passed', False)
                status = "PASS" if passed else "FAIL"
                print(f"  [{len(results)}] {test_case.get('title', 'unknown')}: {status}")

        # 关闭数据库连接
        self.db_validator.close()

        return results

    def _generate_cases(self, entry: Dict) -> List[Dict]:
        """从提示词生成测试用例"""
        prompt = entry.get('prompt', '')
        case_type = entry.get('type', '')

        try:
            response = self.llm_client.chat(
                messages=[
                    {"role": "system", "content": "你必须返回严格合法的JSON格式。所有键必须用双引号包裹，值必须是字符串（用双引号）、数字、布尔值或null。绝对不要使用单引号。不要在JSON前后添加任何解释文字。直接返回JSON数组。"},
                    {"role": "user", "content": prompt}
                ],
                temperature=0.1,
                max_tokens=8192,
                phase=f"生成{case_type}测试用例"
            )
            json_content = self.llm_client._extract_json(response)

            # 尝试直接解析
            try:
                cases = json.loads(json_content)
            except json.JSONDecodeError:
                # 如果失败，尝试修复未加引号的键
                json_content = self._fix_unquoted_keys(json_content)
                cases = json.loads(json_content)

            if not isinstance(cases, list):
                cases = [cases] if isinstance(cases, dict) else []

            # 验证并修复每个测试用例
            for case in cases:
                self._repair_case(case, entry)

            print(f"    [{case_type}] 生成 {len(cases)} 个用例")
            return cases

        except Exception as e:
            print(f"    [{case_type}] 生成失败: {e}")
            return []

    def _repair_case(self, case: Dict, entry: Dict) -> None:
        """修复不完整的测试用例，补充缺失的必填字段"""
        import re

        # 必填字段列表
        required_fields = ['case_id', 'title', 'category', 'request', 'assertion']

        # 从 case_id 推断 category
        case_id = case.get('case_id', '')
        if case_id:
            prefix = case_id.split('_')[0] if '_' in case_id else ''
            category_map = {
                'VEL': 'valid_eq',
                'INV': 'invalid_eq',
                'ABN': 'abnormal',
                'BND': 'boundary',
                'NOR': 'normal'
            }
            if prefix in category_map:
                case['category'] = category_map[prefix]

        # 补充缺失的必填字段
        for field in required_fields:
            if field not in case or not case[field]:
                # 尝试从 entry 获取
                if field == 'category':
                    # 从 case_id 前缀推断
                    pass  # 已经在上面处理了
                elif field == 'request':
                    # 如果 request 为空，创建一个基本的 request
                    if not case.get('request'):
                        # 尝试从 entry.prompt 中解析 URL 和 method
                        prompt = entry.get('prompt', '')
                        url_match = re.search(r'URL: (http[^\s]+)', prompt)
                        method_match = re.search(r'方法: (GET|POST|PUT|DELETE|PATCH)', prompt)
                        url = url_match.group(1) if url_match else ''
                        method = method_match.group(1) if method_match else 'GET'

                        # 尝试从 prompt 中提取测试参数值
                        params = {}
                        test_val_match = re.search(r'测试值: ([^\n]+)', prompt)
                        boundary_val_match = re.search(r'边界值: (\d+)', prompt)
                        use_val_match = re.search(r'使用有效值: ([^\n]+)', prompt)
                        use_empty_match = re.search(r'使用空值: ("[^"]*"|\d+)', prompt)

                        # 获取参数名
                        param_match = re.search(r'测试参数: (\w+)', prompt)
                        param_name = param_match.group(1) if param_match else ''

                        # 提取测试值
                        if test_val_match:
                            test_val = test_val_match.group(1).strip()
                            if test_val.endswith('...(已截断)'):
                                test_val = test_val.replace('...(已截断)', '')
                            if param_name:
                                params[param_name] = test_val
                        elif boundary_val_match:
                            boundary_val = boundary_val_match.group(1)
                            if param_name:
                                params[param_name] = int(boundary_val)
                        elif use_val_match:
                            use_val = use_val_match.group(1).strip()
                            if param_name:
                                params[param_name] = use_val
                        elif use_empty_match:
                            use_val = use_empty_match.group(1)
                            if param_name:
                                params[param_name] = use_val

                        case['request'] = {
                            'method': method,
                            'url': url,
                            'params': params,
                            'headers': {}
                        }
                elif field == 'assertion':
                    case['assertion'] = {
                        'expect_status': 200,
                        'expect_data_exists': True
                    }
                elif field in entry:
                    case[field] = entry.get(field)

        # 补充 context（用于断言时的上下文判断）
        entry_context = entry.get('context', {})
        if entry_context:
            # 确保 context 中的关键字段被复制到 test_case
            for key in ['is_abnormal', 'is_boundary', 'is_required', 'param_name', 'attack_type', 'interface_summary', 'summary', 'path', 'description', 'method']:
                if key in entry_context and key not in case:
                    case[key] = entry_context[key]

    def _fix_unquoted_keys(self, json_str: str) -> str:
        """修复JSON中未加引号的键（仅修复键，不处理值）"""
        import re

        # 更精确的匹配：只匹配键名模式（在引号后、冒号前）
        # 匹配 "键名": 或 "键名" :
        key_pattern = r'"([\u4e00-\u9fa5_a-zA-Z][\u4e00-\u9fa5\w]*)"\s*:'

        def replace_key(match):
            key = match.group(1)
            # 如果键已经用引号括起来了，就不处理
            return f'"{key}":'

        fixed = re.sub(key_pattern, replace_key, json_str)
        return fixed

    def _execute_request(self, test_case: Dict) -> Dict:
        """执行 HTTP 请求"""
        request = test_case.get('request', {})
        method = request.get('method', 'GET')
        url = request.get('url', '')
        params = request.get('params', {})
        headers = request.get('headers', {})

        try:
            result = self.http_executor.execute_request({
                'method': method,
                'url': url,
                'params': params,
                'headers': headers
            })
            # 转换为 test_case_processor 使用的格式
            return {
                'status_code': result.get('status_code', 0),
                'response': result.get('body', {}),
                'elapsed_ms': result.get('duration_ms', 0),
                'success': result.get('success', False)
            }
        except Exception as e:
            return {
                'status_code': 0,
                'response': {'error': str(e)},
                'elapsed_ms': 0,
                'success': False
            }

    def _assert(self, test_case: Dict, http_result: Dict, db_validation: Dict) -> Dict:
        """LLM 断言"""
        prompt = f"""
测试用例: {json.dumps(test_case, ensure_ascii=False)}
HTTP响应: {json.dumps(http_result, ensure_ascii=False)}
数据库验证: {json.dumps(db_validation, ensure_ascii=False)}

判断测试是否通过，返回JSON:
{{"passed": true/false, "reason": "说明", "actual_result": "摘要"}}
"""

        try:
            response = self.llm_client.chat(
                messages=[
                    {"role": "system", "content": "根据测试结果判断是否通过，只返回JSON"},
                    {"role": "user", "content": prompt}
                ],
                temperature=0.1,
                max_tokens=512,
                phase="断言"
            )
            json_content = self.llm_client._extract_json(response)
            return json.loads(json_content)
        except Exception as e:
            return {"passed": False, "reason": f"断言失败: {e}", "actual_result": str(http_result)}

    def _build_result(self, test_case: Dict, http_result: Dict, db_validation: Dict, assertion: Dict) -> Dict:
        """构建结果对象"""
        return {
            "case_id": test_case.get('case_id', ''),
            "title": test_case.get('title', ''),
            "category": test_case.get('category', ''),
            "interface": test_case.get('interface_summary', ''),
            "request": test_case.get('request', {}),
            "http_result": http_result,
            "database_check": {
                **test_case.get('database_check', {}),
                "before_state": db_validation.get('before_state'),
                "after_state": db_validation.get('after_state'),
                "comparison": db_validation.get('comparison', {})
            },
            "assertion": assertion,
            "executed_at": datetime.utcnow().isoformat() + 'Z'
        }

    def _append_result(self, result: Dict, interface_name: str):
        """追加结果到文件"""
        output_file = self.results_dir / f"results_{interface_name}.json"
        existing_data = {"results": []}

        if output_file.exists():
            with open(output_file, 'r', encoding='utf-8') as f:
                try:
                    existing_data = json.load(f)
                    # 确保 results 字段存在
                    if not isinstance(existing_data, dict) or 'results' not in existing_data:
                        existing_data = {"results": existing_data if isinstance(existing_data, list) else []}
                except:
                    existing_data = {"results": []}

        # 确保 results 是列表
        if 'results' not in existing_data:
            existing_data['results'] = []
        if not isinstance(existing_data['results'], list):
            existing_data['results'] = []

        existing_data['results'].append(result)

        with open(output_file, 'w', encoding='utf-8') as f:
            json.dump(existing_data, f, ensure_ascii=False, indent=2)
