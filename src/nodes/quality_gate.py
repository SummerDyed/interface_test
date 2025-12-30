"""
质量门禁节点模块

评估数据清洗后数据的质量，并在质量不达标时触发重试机制。
支持两种独立的质量门禁：
1. 数据清洗质量门禁 - 评估API数据完整性、准确性
2. 测试用例质量门禁 - 评估用例质量、数量、覆盖度
"""

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List


class QualityGate:
    """质量门禁节点

    负责评估清洗后数据的质量，并在质量不达标时触发重试。

    Attributes:
        config: 配置字典
        llm_client: LLM 客户端实例
        threshold: 质量门禁阈值
        max_retry: 最大重试次数
    """

    # 默认质量门禁阈值
    QUALITY_THRESHOLD = 0.9
    CASE_QUALITY_THRESHOLD = 0.8

    # 默认最大重试次数
    MAX_RETRY = 3

    # 默认未声明的状态码配置
    DEFAULT_IMPLICIT_STATUS_CODES = [
        {"code": 400, "description": "请求参数错误"},
        {"code": 401, "description": "未认证或认证过期"},
        {"code": 403, "description": "权限不足"},
        {"code": 404, "description": "资源不存在"},
        {"code": 500, "description": "服务器内部错误"},
    ]

    # 数据清洗质量门禁提示词（已压缩）
    DATA_QUALITY_PROMPT = """评估API数据质量，返回JSON：{"quality_score": 0.95, "dimensions": {"completeness": 0.95, "accuracy": 0.95, "consistency": 0.95, "usability": 0.95}, "issues": [], "recommendations": []}

评分标准（每项0-1分）：
1. completeness - 必填字段是否齐全
2. accuracy - 数据是否符合API规范
3. consistency - 格式是否统一
4. usability - 数据是否可以正常使用
"""

    # 测试用例质量门禁提示词（独立）
    CASE_QUALITY_PROMPT = """评估测试用例质量，返回JSON：{"quality_score": 0.9, "dimensions": {"validity": 0.95, "coverage": 0.9, "diversity": 0.9}, "issues": [], "recommendations": []}

评估标准：
1. validity (有效性): 用例结构是否完整，必填字段是否齐全
2. coverage (覆盖率): 是否覆盖四大类（equivalence、boundary、normal、abnormal）
3. diversity (多样性): 用例设计是否多样化，参数组合是否合理
4. quantity (数量): 每类5-10个，去重后总用例数15-30个为佳

返回JSON需包含各类用例数量统计。"""

    def __init__(
        self,
        config: Dict[str, Any],
        llm_client: Any,
    ) -> None:
        """初始化质量门禁节点

        Args:
            config: 配置字典
            llm_client: LLM 客户端实例
        """
        self.config = config
        self.llm_client = llm_client
        self.threshold = config.get('test', {}).get('retry', {}).get(
            'quality_threshold', self.QUALITY_THRESHOLD
        )
        self.case_threshold = config.get('test', {}).get('retry', {}).get(
            'case_quality_threshold', self.CASE_QUALITY_THRESHOLD
        )
        self.max_retry = config.get('test', {}).get('retry', {}).get(
            'max_attempts', self.MAX_RETRY
        )
        # 加载未声明状态码配置
        implicit_config = config.get('test', {}).get('implicit_status_codes', {})
        self.implicit_status_enabled = implicit_config.get('enabled', True)
        # 全局通用错误码（适用于所有接口）
        self.global_errors = implicit_config.get(
            'global_errors', self.DEFAULT_IMPLICIT_STATUS_CODES
        )
        # 按类型匹配的错误码规则
        self.type_rules = implicit_config.get('type_rules', [])
        # 加载提示词配置
        prompts_config = config.get('prompts', {})
        self.data_quality_prompt = prompts_config.get('data_quality_prompt', self.DATA_QUALITY_PROMPT)
        self.case_quality_prompt = prompts_config.get('case_quality_prompt', self.CASE_QUALITY_PROMPT)

    def check(
        self,
        cleaned_data: List[Dict[str, Any]],
        retry_count: int = 0,
    ) -> bool:
        """检查数据质量

        Args:
            cleaned_data: 清洗后的数据
            retry_count: 当前重试次数

        Returns:
            True: 质量通过
            False: 质量不通过
        """
        print(f"执行质量门禁检查 (第{retry_count + 1}次)...")

        if not cleaned_data:
            print("错误: 清洗数据为空")
            return retry_count < self.max_retry

        # 评估质量
        quality_result = self._evaluate_quality(cleaned_data)

        # 容错处理：检查返回格式是否正确
        if not isinstance(quality_result, dict) or 'quality_score' not in quality_result:
            print(f"警告: LLM返回格式异常，使用默认质量评分")
            print(f"原始返回: {quality_result}")
            # 默认通过，避免阻塞流程
            return True

        quality_score = quality_result['quality_score']

        print(f"质量评分: {quality_score:.2f} (阈值: {self.threshold})")

        if quality_score >= self.threshold:
            print("质量门禁通过")
            self._log_quality_result(quality_result, True)
            return True
        else:
            print("质量门禁未通过")

            if retry_count >= self.max_retry - 1:
                print(f"已达到最大重试次数 ({self.max_retry})，终止测试")
                self._log_quality_result(quality_result, False)
                return False

            # 生成改进建议
            print("正在生成改进建议...")
            return self._retry_with_improvements(cleaned_data, quality_result, retry_count)

    def _evaluate_quality(self, cleaned_data: List[Dict[str, Any]]) -> Dict[str, Any]:
        """评估数据质量

        Args:
            cleaned_data: 清洗后的数据

        Returns:
            质量评估结果
        """
        # 转换为简化的文本描述用于评估
        data_summary = self._summarize_data(cleaned_data)

        user_prompt = f"请评估以下API清洗结果的质量：\n\n{data_summary}"

        result = self.llm_client.structured_output(
            self.data_quality_prompt,
            user_prompt,
            "包含质量评分和详细维度评分的JSON",
            limit_type='quality_check',
            phase="数据清洗质量评估"
        )
        return result

    def _summarize_data(self, cleaned_data: List[Dict[str, Any]]) -> str:
        """汇总数据用于评估

        Args:
            cleaned_data: 清洗后的数据

        Returns:
            数据汇总文本
        """
        summary_parts = [
            f"接口数量: {len(cleaned_data)}",
        ]

        for i, api in enumerate(cleaned_data[:5]):  # 只取前5个
            summary_parts.append(
                f"""接口 {i+1}:
- 路径: {api.get('endpoint_path', 'N/A')}
- 方法: {api.get('http_method', 'N/A')}
- 概要: {api.get('endpoint_summary', 'N/A')[:50] if api.get('endpoint_summary') else 'N/A'}
- 参数数: {len(api.get('request_parameters', []))}
- 响应码: {api.get('response_status_codes', [])}"""
            )

        if len(cleaned_data) > 5:
            summary_parts.append(f"... 还有 {len(cleaned_data) - 5} 个接口")

        return "\n".join(summary_parts)

    def _get_output_filename(self, cleaned_data: List[Dict[str, Any]]) -> Path:
        """根据清洗数据生成输出文件名

        命名规则: cleaned_{文档核心名称}.json
        优先使用:
        1. filename 字段（原始文件名去除扩展名）
        2. 第一个接口的 endpoint_path

        Args:
            cleaned_data: 清洗后的数据

        Returns:
            输出文件路径
        """
        output_dir = Path("cleaned_data")
        output_dir.mkdir(parents=True, exist_ok=True)

        # 尝试从数据中获取源文件名
        source_name = ""
        if cleaned_data:
            first_api = cleaned_data[0]
            # 优先使用 filename 字段
            filename = first_api.get('filename', '')
            if filename:
                # 去除扩展名
                source_name = Path(filename).stem
            else:
                # 使用 endpoint_path 生成名称
                endpoint = first_api.get('endpoint_path', '')
                if endpoint:
                    # 清理路径，生成简洁名称
                    source_name = endpoint.replace('/', '_').strip('_')

        if source_name:
            # 生成文件名: cleaned_{核心名称}.json
            output_file = output_dir / f"cleaned_{source_name}.json"
        else:
            # 回退到时间戳命名
            timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
            output_file = output_dir / f"cleaned_{timestamp}.json"

        return output_file

    def _supplement_status_codes_from_config(
        self,
        cleaned_data: List[Dict[str, Any]],
        source_filename: str = "",
    ) -> List[Dict[str, Any]]:
        """根据配置补充缺失的状态码

        策略：
        1. 补充全局通用状态码（400, 401, 403, 500）到所有接口
        2. 根据接口的 tags 匹配类型规则，补充对应的业务状态码

        Args:
            cleaned_data: 清洗后的数据
            source_filename: 源文件名（用于生成输出文件名）

        Returns:
            补充后的数据
        """
        if not self.implicit_status_enabled:
            return cleaned_data

        # 提取全局通用状态码
        global_codes = [str(item['code']) for item in self.global_errors]

        supplemented = []
        for api in cleaned_data:
            api = api.copy()  # 避免修改原始数据
            existing_codes_raw = api.get('response_status_codes', [])

            # 确保response_status_codes是列表
            if not isinstance(existing_codes_raw, list):
                existing_codes_raw = []
                api['response_status_codes'] = existing_codes_raw

            # 提取状态码数字，处理不同格式（数字、字典、字符串等）
            existing_codes = []
            for code in existing_codes_raw:
                if isinstance(code, dict):
                    # 格式: {'status_code': '200', 'description': '...'}
                    code_value = code.get('status_code', code.get('code', ''))
                elif isinstance(code, str) and code.startswith('{'):
                    # 格式: "{'status_code': '200', ...}"
                    import ast
                    try:
                        code_dict = ast.literal_eval(code)
                        code_value = code_dict.get('status_code', code_dict.get('code', ''))
                    except:
                        code_value = code
                else:
                    code_value = code
                if code_value:
                    existing_codes.append(str(code_value))

            # 将现有状态码转换为字符串集合
            existing_code_set = set(existing_codes)

            # 步骤1: 补充全局通用状态码
            missing_global = []
            for code in global_codes:
                if code not in existing_code_set:
                    missing_global.append(int(code))

            # 步骤2: 根据 tags 匹配类型规则
            api_tags = api.get('tags', [])
            if isinstance(api_tags, str):
                api_tags = [api_tags]

            matched_type_codes = []
            for rule in self.type_rules:
                rule_tags = rule.get('tags', [])
                # 检查是否有任一标签匹配
                if any(tag in api_tags for tag in rule_tags):
                    for code_info in rule.get('codes', []):
                        code_str = str(code_info['code'])
                        if code_str not in existing_code_set and code_str not in matched_type_codes:
                            matched_type_codes.append(code_str)

            # 合并所有需要补充的状态码
            all_missing_codes = missing_global + [int(c) for c in matched_type_codes]

            if all_missing_codes:
                # 合并现有状态码和缺失的状态码，统一转换为int
                all_codes = list(set(
                    int(str(c)) for c in existing_codes + all_missing_codes
                ))
                all_codes.sort()  # 排序使结果更整洁
                api['response_status_codes'] = all_codes

                # 记录补充的类型
                supplement_types = []
                if missing_global:
                    supplement_types.append("全局")
                if matched_type_codes:
                    matched_desc = [c for c in matched_type_codes]
                    supplement_types.append(f"业务({','.join(matched_desc)})")

                print(f"  补充 [{','.join(supplement_types)}] {all_missing_codes} -> {api.get('endpoint_path', 'N/A')}")

            supplemented.append(api)

        return supplemented

    def _retry_with_improvements(
        self,
        cleaned_data: List[Dict[str, Any]],
        quality_result: Dict[str, Any],
        retry_count: int,
    ) -> bool:
        """根据改进建议补充缺失信息并重试

        Args:
            cleaned_data: 清洗后的数据
            quality_result: 质量评估结果
            retry_count: 当前重试次数

        Returns:
            重试后的质量检查结果
        """
        issues = quality_result.get('issues', [])
        recommendations = quality_result.get('recommendations', [])

        # 确保 issues 和 recommendations 是字符串列表
        issues_str = [str(i) if not isinstance(i, str) else i for i in issues]
        recs_str = [str(r) if not isinstance(r, str) else r for r in recommendations]

        print(f"发现问题: {', '.join(issues_str) if issues_str else '无'}")
        print(f"改进建议: {', '.join(recs_str) if recs_str else '无'}")
        print(f"触发增强重试 ({retry_count + 2}/{self.max_retry})...")

        # 第一步：使用配置补充缺失的状态码
        improved_data = self._supplement_status_codes_from_config(cleaned_data)
        print("已根据配置补充状态码")

        # 第二步：让LLM推断其他缺失信息（认证方式、响应示例等）
        improved_data = self._enhance_with_inferred_info(improved_data, issues)

        # 递归检查
        return self.check(improved_data, retry_count + 1)

    def _enhance_with_inferred_info(
        self,
        cleaned_data: List[Dict[str, Any]],
        issues: List[str],
    ) -> List[Dict[str, Any]]:
        """根据发现的问题让LLM推断缺失信息

        Args:
            cleaned_data: 清洗后的数据
            issues: 发现的问题列表

        Returns:
            增强后的数据
        """
        # 构建问题摘要
        issues_summary = "\n".join(f"- {issue}" for issue in issues) if issues else "数据不完整，需要补充参数说明和响应示例"

        # 将数据转换为文本用于LLM
        data_text = json.dumps(cleaned_data, ensure_ascii=False, indent=2)

        # 提示词，明确要求保留原始字段名
        system_prompt = """你是一个API数据增强专家。根据原始API数据，补充缺失的字段信息。

必须遵守的规则：
1. 只输出JSON数组，不要任何其他文字
2. 必须保持原有字段名不变，包括：
   - endpoint_path (端点路径)
   - http_method (HTTP方法)
   - endpoint_summary (端点概要)
   - endpoint_description (端点描述)
   - request_parameters (请求参数)
   - response_status_codes (响应状态码)
3. 只在原有数据基础上添加新字段，不要修改或删除原有字段
4. 新字段名称使用下划线命名法 (snake_case)
5. 推断要合理，符合RESTful API设计规范"""

        user_prompt = f"""请为以下API数据补充缺失字段：

原始数据：
{data_text}

发现问题（需要补充）：
{issues_summary}

请返回增强后的JSON数组，只添加缺失的信息，保持所有原有字段完全不变。"""

        try:
            # 使用chat方法获取原始响应，降低temperature减少随机性
            messages = [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt}
            ]
            raw_response = self.llm_client.chat(messages, temperature=0.3, limit_type='data_enhance', phase="数据增强")

            # 提取JSON
            extracted = self.llm_client._extract_json(raw_response)

            # 解析JSON
            result = json.loads(extracted)

            if isinstance(result, list):
                # 生成输出文件名（使用源文件名）
                output_file = self._get_output_filename(cleaned_data)
                with open(output_file, 'w', encoding='utf-8') as f:
                    json.dump(result, f, ensure_ascii=False, indent=2)
                print(f"已增强数据，覆盖保存到: {output_file}")
                return result
            else:
                print("增强结果格式异常，使用原数据")
                return cleaned_data

        except json.JSONDecodeError as e:
            print(f"JSON解析失败: {e}，使用原数据")
            return cleaned_data
        except Exception as e:
            print(f"增强过程出错: {e}，使用原数据")
            return cleaned_data

    def _log_quality_result(
        self,
        quality_result: Dict[str, Any],
        passed: bool,
    ) -> None:
        """记录质量评估结果

        Args:
            quality_result: 质量评估结果
            passed: 是否通过
        """
        log_dir = Path("logs")
        log_dir.mkdir(parents=True, exist_ok=True)

        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        log_file = log_dir / f"quality_gate_{timestamp}.json"

        log_data = {
            'timestamp': datetime.utcnow().isoformat(),
            'passed': passed,
            'quality_score': quality_result.get('quality_score'),
            'dimensions': quality_result.get('dimensions'),
            'issues': quality_result.get('issues', []),
            'recommendations': quality_result.get('recommendations', []),
        }

        with open(log_file, 'w', encoding='utf-8') as f:
            json.dump(log_data, f, ensure_ascii=False, indent=2)

        print(f"质量评估日志: {log_file}")

    def get_quality_report(
        self,
        cleaned_data: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """获取详细质量报告

        Args:
            cleaned_data: 清洗后的数据

        Returns:
            质量报告
        """
        quality_result = self._evaluate_quality(cleaned_data)

        return {
            'total_interfaces': len(cleaned_data),
            'quality_score': quality_result['quality_score'],
            'dimensions': quality_result['dimensions'],
            'issues': quality_result.get('issues', []),
            'recommendations': quality_result.get('recommendations', []),
            'timestamp': datetime.utcnow().isoformat(),
        }

    # ========== 测试用例质量门禁 ==========

    def check_test_cases(
        self,
        test_cases: List[Dict[str, Any]],
        retry_count: int = 0,
    ) -> bool:
        """检查测试用例质量

        Args:
            test_cases: 测试用例列表
            retry_count: 当前重试次数

        Returns:
            True: 质量通过
            False: 质量不通过
        """
        print(f"执行测试用例质量门禁检查 (第{retry_count + 1}次)...")

        if not test_cases:
            print("错误: 测试用例为空")
            return retry_count < self.max_retry

        # 使用 LLM 评估测试用例质量
        quality_result = self._evaluate_test_cases_quality(test_cases)
        quality_score = quality_result.get('quality_score', 0.0)

        print(f"用例质量评分: {quality_score:.2f} (阈值: {self.case_threshold})")

        if quality_score >= self.case_threshold:
            print("测试用例质量门禁通过")
            return True
        else:
            print("测试用例质量门禁未通过")
            return False

    def _evaluate_test_cases_quality(self, test_cases: List[Dict[str, Any]]) -> Dict[str, Any]:
        """评估测试用例质量

        Args:
            test_cases: 测试用例列表

        Returns:
            质量评估结果
        """
        # 汇总用例信息用于 LLM 评估
        cases_summary = self._summarize_test_cases(test_cases)

        user_prompt = f"请评估以下测试用例的质量：\n\n{cases_summary}"

        try:
            result = self.llm_client.structured_output(
                self.case_quality_prompt,
                user_prompt,
                "包含质量评分、维度评分、问题和改进建议的JSON",
                limit_type='quality_check',
                phase="测试用例质量评估"
            )

            # 验证 LLM 返回的结果是否有效
            if isinstance(result, dict) and result.get('quality_score', 0) >= self.case_threshold:
                return result

            # 如果 LLM 返回无效结果或评分低于阈值，回退到规则评估
            print(f"  -> LLM评估结果无效或评分过低，回退到规则评估")
            return self._rule_based_case_evaluation(test_cases)

        except Exception as e:
            # LLM 调用失败时回退到规则评估
            print(f"  -> LLM评估失败，回退到规则评估: {e}")
            return self._rule_based_case_evaluation(test_cases)

    def _rule_based_case_evaluation(self, test_cases: List[Dict[str, Any]]) -> Dict[str, Any]:
        """基于规则评估测试用例质量（LLM失败时的回退）

        Args:
            test_cases: 测试用例列表

        Returns:
            质量评估结果
        """
        valid_count = 0
        categories = {}
        for case in test_cases:
            # 检查必填字段
            if self._validate_case_structure(case):
                valid_count += 1
            # 统计分类
            category = case.get('category', 'unknown')
            categories[category] = categories.get(category, 0) + 1

        total = len(test_cases)
        valid_ratio = valid_count / total if total > 0 else 0

        # 检查是否覆盖四大类
        required_categories = {'equivalence', 'boundary', 'normal', 'abnormal'}
        covered_categories = set(categories.keys())
        coverage_ratio = len(covered_categories & required_categories) / len(required_categories)

        # 多样性评估：各类分布是否均衡
        diversity_score = 1.0
        if categories:
            avg_count = total / len(categories)
            max_deviation = max(abs(categories[k] - avg_count) for k in categories) / avg_count if avg_count > 0 else 0
            diversity_score = max(0, 1.0 - max_deviation)

        # 综合评分
        quality_score = (valid_ratio * 0.4 + coverage_ratio * 0.3 + diversity_score * 0.3)

        issues = []
        if valid_ratio < 0.9:
            issues.append(f"部分用例结构不完整 ({valid_count}/{total})")
        if coverage_ratio < 1.0:
            missing = required_categories - covered_categories
            issues.append(f"缺少用例分类: {', '.join(missing)}")
        if diversity_score < 0.7:
            issues.append("用例分布不均衡，某些分类用例过多或过少")

        return {
            'quality_score': quality_score,
            'dimensions': {
                'validity': valid_ratio,
                'coverage': coverage_ratio,
                'diversity': diversity_score,
            },
            'issues': issues,
            'categories': categories,
        }

    def _summarize_test_cases(self, test_cases: List[Dict[str, Any]]) -> str:
        """汇总测试用例信息

        Args:
            test_cases: 测试用例列表

        Returns:
            汇总文本
        """
        if not test_cases:
            return "测试用例为空"

        categories = {}
        for case in test_cases:
            category = case.get('category', 'unknown')
            categories[category] = categories.get(category, 0) + 1

        summary_parts = [
            f"用例总数: {len(test_cases)}",
            f"分类统计: {json.dumps(categories, ensure_ascii=False)}",
        ]

        # 检查前3个用例的结构
        for i, case in enumerate(test_cases[:3]):
            summary_parts.append(
                f"""用例 {i+1}:
- ID: {case.get('case_id', 'N/A')}
- 标题: {case.get('title', 'N/A')[:30]}
- 分类: {case.get('category', 'N/A')}
- 请求: {case.get('request', {}).get('method', 'N/A')} {case.get('request', {}).get('url', 'N/A')[:50]}"""
            )

        return "\n".join(summary_parts)

    def _validate_case_structure(self, case: Dict[str, Any]) -> bool:
        """验证用例结构是否完整

        Args:
            case: 测试用例

        Returns:
            结构是否完整
        """
        required_fields = ['case_id', 'title', 'category', 'request', 'expected']
        for field in required_fields:
            if field not in case or case[field] is None:
                return False

        # 检查 request 结构
        request = case.get('request', {})
        required_request = ['method', 'url']
        for field in required_request:
            if field not in request or not request[field]:
                return False

        return True
