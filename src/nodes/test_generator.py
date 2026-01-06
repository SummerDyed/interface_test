"""
测试用例生成器模块

为每个接口单独生成测试用例文件，一对一关系：
- 一个接口文档 → 一个清洗数据文件 → 一个测试用例文件 → 一个测试结果文件
"""

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.nodes.generators.comprehensive_generator import ComprehensiveTestGenerator


class TestGenerator:
    """测试用例生成器

    为每个接口单独生成测试用例文件。

    Attributes:
        config: 配置字典
        llm_client: LLM 客户端实例
        output_dir: 输出目录
        generator: 综合生成器实例
    """

    def __init__(self, config: Dict[str, Any], llm_client: Any) -> None:
        """初始化测试用例生成器

        Args:
            config: 配置字典
            llm_client: LLM 客户端实例
        """
        self.config = config
        self.llm_client = llm_client
        self.output_dir = Path("test_cases")
        self.timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")

        # 初始化综合生成器
        self.generator = ComprehensiveTestGenerator(config, llm_client)

    def run(self, cleaned_data: List[Dict[str, Any]], source_file: Optional[str] = None) -> Dict[str, Any]:
        """执行测试用例生成

        为每个接口单独生成测试用例文件。

        Args:
            cleaned_data: 清洗后的 API 数据列表
            source_file: 源数据文件名（用于生成输出文件名）

        Returns:
            包含 test_cases 列表和 source_file 的字典
        """
        print("开始生成测试用例...")

        # 确保输出目录存在
        self.output_dir.mkdir(parents=True, exist_ok=True)

        all_cases = []
        result_files = []

        # 为每个 API 数据单独生成测试用例文件
        for api_data in cleaned_data:
            endpoint_path = api_data.get('endpoint_path', 'unknown')
            print(f"  处理接口: {endpoint_path}")

            try:
                cases = self.generator.generate(api_data, source_file)
                if cases:
                    print(f"    -> 生成 {len(cases)} 个用例")

                    # 为每个接口单独保存文件
                    output_file = self._get_output_filename(api_data)
                    self._save_single_results(cases, output_file, api_data)

                    all_cases.extend(cases)
                    result_files.append(output_file)
                else:
                    print(f"    -> 生成失败或无用例")
            except Exception as e:
                print(f"    -> 生成失败: {e}")

        if not all_cases:
            print("警告: 没有生成任何测试用例")
            return {'test_cases': [], 'source_file': source_file or '', 'result_files': []}

        # 打印统计信息
        self._print_statistics(all_cases)

        # 返回包含所有用例和文件列表的字典
        return {
            'test_cases': all_cases,
            'source_file': source_file,
            'result_files': result_files,
        }

    def _get_output_filename(self, api_data: Dict[str, Any]) -> str:
        """根据 API 数据生成输出文件名

        命名规则: cases_接口核心名称.json
        使用原始文件名，不做额外简化

        Args:
            api_data: API 数据字典

        Returns:
            输出文件名
        """
        # 优先级: endpoint_summary > test_hints.summary > filename > 路径
        summary = api_data.get('endpoint_summary', '')
        if not summary and 'test_hints' in api_data:
            summary = api_data.get('test_hints', {}).get('summary', '')

        # 如果没有 endpoint_summary，从 filename 提取
        if not summary:
            filename = api_data.get('filename', '')
            if filename:
                summary = Path(filename).stem.replace('_OpenAPI', '')

        if summary:
            # 清理文件名：移除特殊字符，只保留中文、英文、数字
            import re
            name = re.sub(r'[^\w\u4e00-\u9fff]', '', summary)
            name = name.replace(' ', '') if name else ''
            return f"cases_{name}.json"

        # 回退到从路径生成
        endpoint = api_data.get('endpoint_path', '')
        if endpoint:
            name = endpoint.strip('/').replace('/', '_')
            # 移除开头的 api_v1_ 前缀
            if name.startswith('api_v1_'):
                name = name[7:]
            elif name.startswith('v1_'):
                name = name[3:]
            # 移除路径参数 {xxx}
            import re
            name = re.sub(r'\{[^}]+\}', '', name)
            # 清理多余的下划线
            name = name.strip('_').replace('__', '_')
            return f"cases_{name}.json"

        # 回退到时间戳命名
        return f"cases_{self.timestamp}.json"

    def _save_single_results(
        self,
        cases: List[Dict[str, Any]],
        output_file: str,
        api_data: Dict[str, Any]
    ) -> Path:
        """保存单个接口的测试用例到文件

        Args:
            cases: 测试用例列表
            output_file: 输出文件名
            api_data: API 数据字典（用于提取元信息）

        Returns:
            保存的文件路径
        """
        output_data = {
            'test_cases': cases,
            'generated_at': datetime.now(timezone.utc).isoformat(),
            'total_count': len(cases),
            'statistics': self._generate_statistics(cases),
            'endpoint': {
                'path': api_data.get('endpoint_path', ''),
                'method': api_data.get('http_method', ''),
                'summary': api_data.get('endpoint_summary', ''),
                'description': api_data.get('endpoint_description', ''),
            },
            'source_file': api_data.get('filename', ''),
        }

        output_path = self.output_dir / output_file
        with open(output_path, 'w', encoding='utf-8') as f:
            json.dump(output_data, f, ensure_ascii=False, indent=2)

        print(f"    -> 保存到: {output_path}")
        return output_path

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

    def _print_statistics(self, cases: List[Dict[str, Any]]) -> None:
        """打印用例统计信息

        Args:
            cases: 测试用例列表
        """
        print(f"\n测试用例生成完成:")
        print(f"  - 总用例数: {len(cases)}")

        # 按类别统计
        categories = {}
        for case in cases:
            category = case.get('category', 'unknown')
            categories[category] = categories.get(category, 0) + 1

        for category, count in sorted(categories.items()):
            print(f"  - {category}: {count} 个")
