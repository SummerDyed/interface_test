"""
测试用例生成器模块

并行执行四类测试用例生成器：等价类划分、边界值分析、正常流、异常流。
"""

import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

from src.nodes.generators.equivalence_generator import EquivalencePartitionGenerator
from src.nodes.generators.boundary_generator import BoundaryValueGenerator
from src.nodes.generators.normal_flow_generator import NormalFlowGenerator
from src.nodes.generators.abnormal_flow_generator import AbnormalFlowGenerator


class TestGenerator:
    """测试用例生成器

    并行执行四个生成器，生成四类测试用例。

    Attributes:
        config: 配置字典
        llm_client: LLM 客户端实例
        output_dir: 输出目录
        timestamp: 时间戳
        generators: 生成器字典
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

        # 初始化四个生成器
        self.generators = {
            'equivalence': EquivalencePartitionGenerator(config, llm_client),
            'boundary': BoundaryValueGenerator(config, llm_client),
            'normal': NormalFlowGenerator(config, llm_client),
            'abnormal': AbnormalFlowGenerator(config, llm_client),
        }

    def run_parallel(self, cleaned_data: List[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
        """并行执行四个生成器

        Args:
            cleaned_data: 清洗后的 API 数据列表

        Returns:
            各类型测试用例字典
        """
        print("开始并行生成测试用例...")

        # 确保输出目录存在
        self.output_dir.mkdir(parents=True, exist_ok=True)

        results = {
            'equivalence': [],
            'boundary': [],
            'normal': [],
            'abnormal': [],
        }

        # 并行执行四个生成器
        with ThreadPoolExecutor(max_workers=4) as executor:
            futures = {}
            for generator_name, generator in self.generators.items():
                for api_data in cleaned_data:
                    futures[
                        executor.submit(self._generate_for_api, generator, api_data)
                    ] = (generator_name, api_data.get('endpoint_path', 'unknown'))

            for future in as_completed(futures):
                generator_name, endpoint_path = futures[future]
                try:
                    test_cases = future.result()
                    results[generator_name].extend(test_cases)
                    print(f"  {generator_name}: {endpoint_path} -> {len(test_cases)} 个用例")
                except Exception as e:
                    print(f"  {generator_name}: {endpoint_path} -> 生成失败: {e}")

        # 保存结果
        self._save_results(results)

        print(f"\n测试用例生成完成:")
        print(f"  - 等价类: {len(results['equivalence'])} 个")
        print(f"  - 边界值: {len(results['boundary'])} 个")
        print(f"  - 正常流: {len(results['normal'])} 个")
        print(f"  - 异常流: {len(results['abnormal'])} 个")

        return results

    def _generate_for_api(
        self, generator: Any, api_data: Dict[str, Any]
    ) -> List[Dict[str, Any]]:
        """为单个 API 生成测试用例

        Args:
            generator: 生成器实例
            api_data: API 数据

        Returns:
            测试用例列表
        """
        try:
            return generator.generate(api_data)
        except Exception as e:
            print(f"生成用例失败: {api_data.get('endpoint_path', 'Unknown')} - {e}")
            return []

    def _save_results(self, results: Dict[str, List[Dict[str, Any]]]) -> None:
        """保存各类型用例到独立文件

        Args:
            results: 各类型测试用例字典
        """
        for case_type, cases in results.items():
            if cases:
                output_file = self.output_dir / f"{case_type}_{self.timestamp}.json"
                with open(output_file, 'w', encoding='utf-8') as f:
                    json.dump({
                        'test_cases': cases,
                        'generated_at': datetime.now(timezone.utc).isoformat(),
                        'total_count': len(cases)
                    }, f, ensure_ascii=False, indent=2)
                print(f"  已保存: {output_file.name}")

    def run(
        self, cleaned_data: List[Dict[str, Any]]
    ) -> Dict[str, List[Dict[str, Any]]]:
        """执行测试用例生成

        Args:
            cleaned_data: 清洗后的 API 数据列表

        Returns:
            各类型测试用例字典
        """
        return self.run_parallel(cleaned_data)
