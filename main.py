#!/usr/bin/env python3
"""
智能接口测试框架 CLI

支持从任意节点开始执行测试流程，实现灵活的测试执行入口选择。
"""

import argparse
import sys

from src.config_loader import ConfigLoader
from src.entry_validator import EntryValidator


def main():
    """主函数，处理命令行参数并执行相应入口"""
    parser = argparse.ArgumentParser(
        description='智能接口测试框架',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
入口模式:
  api_documents   从接口文档开始完整流程
  cleaned_data    从清洗数据开始（需 --input）
  test_cases      从测试用例开始（需 --input）
  test_results    从测试结果开始（需 --input）

示例:
  python main.py --entry api_documents
  python main.py --entry cleaned_data --input cleaned_data.json
  python main.py --entry test_cases --input test_cases/test_cases.json
  python main.py --entry test_results --input results.json

定时任务:
  python main.py scheduler start --mode daily
  python main.py scheduler stop
  python main.py scheduler status
  python main.py scheduler run-now
        """
    )

    # 添加子命令解析器
    subparsers = parser.add_subparsers(
        dest='command',
        description='可用命令'
    )

    # --entry 选项用于普通入口模式
    parser.add_argument(
        '--entry',
        type=str,
        choices=['api_documents', 'cleaned_data', 'test_cases', 'test_results'],
        help='指定执行入口'
    )

    parser.add_argument(
        '--input',
        type=str,
        help='指定输入文件（cleaned_data/test_cases/test_results 入口需要）'
    )

    parser.add_argument(
        '--output',
        type=str,
        help='指定输出目录（可选）'
    )

    # 添加 scheduler 子命令
    add_scheduler_parser(subparsers)

    args = parser.parse_args()

    if args.command == 'scheduler':
        handle_scheduler(args)
    elif args.entry:
        handle_entry(args)
    else:
        parser.print_help()


def add_scheduler_parser(subparsers):
    """添加调度器子命令解析器

    Args:
        subparsers: 子命令解析器
    """
    scheduler_parser = subparsers.add_parser(
        'scheduler',
        help='定时任务调度器命令'
    )

    scheduler_subparsers = scheduler_parser.add_subparsers(
        dest='subcommand',
        help='调度器子命令'
    )

    # start 命令
    start_parser = scheduler_subparsers.add_parser(
        'start',
        help='启动调度器'
    )
    start_parser.add_argument(
        '--mode',
        choices=['daily', 'weekly', 'custom'],
        help='调度模式'
    )
    start_parser.add_argument(
        '--schedule',
        help='Cron 表达式（如 "0 2 * * *"）'
    )

    # stop 命令
    scheduler_subparsers.add_parser('stop', help='停止调度器')

    # status 命令
    scheduler_subparsers.add_parser('status', help='查看调度器状态')

    # run-now 命令
    scheduler_subparsers.add_parser('run-now', help='立即执行一次任务')


def handle_entry(args):
    """处理执行入口

    Args:
        args: 解析后的命令行参数
    """
    # 验证入口参数
    validator = EntryValidator()
    is_valid, error_msg = validator.validate(args.entry, args.input)

    if not is_valid:
        print(f"错误: {error_msg}")
        sys.exit(1)

    # 加载配置
    try:
        config = ConfigLoader()
        config.load()
    except FileNotFoundError as e:
        print(f"错误: {e}")
        sys.exit(1)
    except Exception as e:
        print(f"错误: 加载配置文件失败: {e}")
        sys.exit(1)

    # 初始化 LLM 客户端
    from src.llm_client import LLMClient
    llm_client = LLMClient(config)

    # 获取跳过节点列表
    skip_nodes = validator.get_skip_nodes(args.entry)

    # 执行入口逻辑
    execute_from_entry(args.entry, args.input, args.output, config, llm_client, skip_nodes)


def execute_from_entry(entry_point: str, input_file: str, output_dir: str, config, llm_client, skip_nodes: list):
    """从指定入口开始执行

    Args:
        entry_point: 入口模式
        input_file: 输入文件路径
        output_dir: 输出目录
        config: 配置加载器实例
        llm_client: LLM 客户端实例
        skip_nodes: 需要跳过的节点列表
    """
    if entry_point == 'api_documents':
        # 完整流程
        execute_full_pipeline(config, llm_client, skip_nodes)

    elif entry_point == 'cleaned_data':
        # 从清洗数据开始，跳过数据清洗和质量门禁
        print(f"从清洗数据开始: {input_file}")
        print(f"跳过节点: {', '.join(skip_nodes) if skip_nodes else '无'}")

        # 加载清洗数据
        cleaned_data = load_cleaned_data(input_file)
        if cleaned_data is None:
            sys.exit(1)

        # 继续后续流程（测试用例生成、执行、报告）
        execute_from_cleaned_data(cleaned_data, config, llm_client, skip_nodes, input_file)

    elif entry_point == 'test_cases':
        # 从测试用例开始，跳过数据清洗到测试用例生成
        print(f"从测试用例开始: {input_file}")
        print(f"跳过节点: {', '.join(skip_nodes) if skip_nodes else '无'}")

        # 加载测试用例
        test_cases = load_test_cases(input_file)
        if test_cases is None:
            sys.exit(1)

        # 继续后续流程（测试执行、报告）
        execute_from_test_cases(test_cases, config, llm_client, skip_nodes, input_file)

    elif entry_point == 'test_results':
        # 从测试结果开始，仅生成报告
        print(f"从测试结果开始: {input_file}")
        print(f"跳过节点: {', '.join(skip_nodes) if skip_nodes else '无'}")

        # 加载测试结果
        results = load_test_results(input_file)
        if results is None:
            sys.exit(1)

        # 仅生成报告
        generate_report(results, config, output_dir)


def execute_full_pipeline(config, llm_client, skip_nodes: list):
    """执行完整测试流程

    Args:
        config: 配置加载器实例
        llm_client: LLM 客户端实例
        skip_nodes: 需要跳过的节点列表
    """
    from src.logger import get_logger, reset_logger
    reset_logger()  # 重置日志实例，创建新的日志文件
    logger = get_logger()

    print("开始执行完整测试流程")
    logger.log_phase("初始化", "开始执行完整测试流程")

    # 节点1-2: 数据清洗 + 质量门禁
    if 'data_cleaner' not in skip_nodes:
        print("执行数据清洗...")
        logger.log_phase("数据清洗", "开始数据清洗阶段")
        from src.nodes.data_cleaner import DataCleaner
        cleaned_data = DataCleaner(config, llm_client).run()
        logger.log_data_operation(
            operation="write",
            data_type="cleaned_data",
            count=len(cleaned_data) if cleaned_data else 0,
            details={"output_count": len(cleaned_data) if cleaned_data else 0}
        )
    else:
        print("跳过数据清洗")
        logger.log_phase("数据清洗", "跳过数据清洗阶段")
        cleaned_data = None

    if 'quality_gate' not in skip_nodes and cleaned_data is not None:
        print("执行质量门禁检查...")
        logger.log_phase("质量门禁", "开始数据清洗质量门禁检查")
        from src.nodes.quality_gate import QualityGate
        if not QualityGate(config, llm_client).check(cleaned_data):
            print("错误: 数据清洗质量门禁未通过")
            logger.log_error("质量门禁", "数据清洗质量门禁未通过")
            sys.exit(1)
        logger.log_phase("质量门禁", "数据清洗质量门禁通过")

    # 节点3: 测试用例生成（综合生成器，自动去重）
    if 'test_generator' not in skip_nodes:
        print("执行测试用例生成（综合生成器）...")
        logger.log_phase("测试用例生成", "开始生成测试用例")
        from src.nodes.test_generator import TestGenerator
        test_cases_result = TestGenerator(config, llm_client).run(cleaned_data or [])
        # test_cases_result 是 {'test_cases': [...], 'source_file': 'xxx', 'result_files': ['cases_a.json', 'cases_b.json']}
        test_cases = test_cases_result.get('test_cases', [])
        test_source_file = test_cases_result.get('source_file', '')
        test_result_files = test_cases_result.get('result_files', [])
        logger.log_data_operation(
            operation="write",
            data_type="test_cases",
            count=len(test_cases),
            details={"result_files": test_result_files}
        )
    else:
        print("跳过测试用例生成")
        logger.log_phase("测试用例生成", "跳过测试用例生成阶段")
        test_cases = []
        test_source_file = ''
        test_result_files = []

    # 节点3.5: 测试用例质量门禁
    if 'case_quality_gate' not in skip_nodes and test_cases is not None:
        print("执行测试用例质量门禁检查...")
        logger.log_phase("测试用例质量门禁", "开始测试用例质量门禁检查")
        from src.nodes.quality_gate import QualityGate
        if not QualityGate(config, llm_client).check_test_cases(test_cases):
            print("错误: 测试用例质量门禁未通过")
            logger.log_error("质量门禁", "测试用例质量门禁未通过")
            sys.exit(1)
        logger.log_phase("测试用例质量门禁", "测试用例质量门禁通过")

    # 节点4: 测试执行
    if 'test_executor' not in skip_nodes:
        print("执行测试用例...")
        logger.log_phase("测试执行", "开始执行测试用例")
        from src.nodes.test_executor import TestExecutor
        # 传递 result_files 以便为每个用例文件生成对应的结果文件
        results = TestExecutor(config, llm_client).run(test_cases or [], test_source_file, test_result_files)

        # 记录测试结果统计
        if results and isinstance(results, dict) and 'results' in results:
            test_results = results['results']
            total = len(test_results)
            passed = sum(1 for r in test_results if r.get('passed', False))
            failed = total - passed
            pass_rate = passed / total if total > 0 else 0
            logger.log_test_result(
                test_file=test_source_file or "combined",
                total=total,
                passed=passed,
                failed=failed,
                pass_rate=pass_rate
            )
    else:
        print("跳过测试执行")
        logger.log_phase("测试执行", "跳过测试执行阶段")
        results = None

    # 节点5: 报告生成
    print("生成测试报告...")
    logger.log_phase("报告生成", "开始生成测试报告")
    from src.nodes.report_generator import ReportGenerator
    # 从配置中获取默认 token 用于报告展示
    default_token = config.auth_config.get('default_token') if hasattr(config, 'auth_config') else None
    ReportGenerator(default_token=default_token).run(results or [])

    print("测试流程执行完成")
    logger.log_phase("完成", "测试流程执行完成")
    logger.log_summary()


def execute_from_cleaned_data(cleaned_data, config, llm_client, skip_nodes: list, source_file: str = ''):
    """从清洗数据开始执行后续流程

    Args:
        cleaned_data: 清洗后的数据
        config: 配置加载器实例
        llm_client: LLM 客户端实例
        skip_nodes: 需要跳过的节点列表
        source_file: 源数据文件路径（用于生成输出文件名）
    """
    print("继续执行后续流程...")

    # 质量门禁检查
    if 'quality_gate' not in skip_nodes:
        print("执行质量门禁检查...")
        from src.nodes.quality_gate import QualityGate
        if not QualityGate(config, llm_client).check(cleaned_data):
            print("错误: 数据清洗质量门禁未通过")
            sys.exit(1)

    # 测试用例生成
    if 'test_generator' not in skip_nodes:
        print("执行测试用例生成（综合生成器）...")
        from src.nodes.test_generator import TestGenerator
        test_cases_result = TestGenerator(config, llm_client).run(cleaned_data, source_file)
        # test_cases_result 是 {'test_cases': [...], 'source_file': 'xxx', 'result_files': ['cases_a.json', 'cases_b.json']}
        test_cases = test_cases_result.get('test_cases', []) if isinstance(test_cases_result, dict) else test_cases_result
        test_result_files = test_cases_result.get('result_files', []) if isinstance(test_cases_result, dict) else []
    else:
        test_cases = None
        test_result_files = []

    # 测试用例质量门禁
    if 'case_quality_gate' not in skip_nodes and test_cases is not None:
        print("执行测试用例质量门禁检查...")
        from src.nodes.quality_gate import QualityGate
        if not QualityGate(config, llm_client).check_test_cases(test_cases):
            print("错误: 测试用例质量门禁未通过")
            sys.exit(1)

    # 测试执行
    if 'test_executor' not in skip_nodes:
        print("执行测试用例...")
        from src.nodes.test_executor import TestExecutor
        results = TestExecutor(config, llm_client).run(test_cases or [], '', test_result_files)
    else:
        results = None

    # 报告生成
    if 'report_generator' not in skip_nodes:
        print("生成测试报告...")
        from src.nodes.report_generator import ReportGenerator
        # 从配置中获取默认 token 用于报告展示
        default_token = config.auth_config.get('default_token') if hasattr(config, 'auth_config') else None
        ReportGenerator(default_token=default_token).run(results or [])

    print("测试流程执行完成")


def execute_from_test_cases(test_cases, config, llm_client, skip_nodes: list, test_source_file: str = ''):
    """从测试用例开始执行后续流程

    Args:
        test_cases: 测试用例列表
        config: 配置加载器实例
        llm_client: LLM 客户端实例
        skip_nodes: 需要跳过的节点列表
        test_source_file: 测试用例源文件路径
    """
    print("继续执行后续流程...")

    # 测试执行
    if 'test_executor' not in skip_nodes:
        print("执行测试用例...")
        from src.nodes.test_executor import TestExecutor
        results = TestExecutor(config, llm_client).run(test_cases, test_source_file, [])
    else:
        results = None

    # 报告生成
    if 'report_generator' not in skip_nodes:
        print("生成测试报告...")
        from src.nodes.report_generator import ReportGenerator
        # 从配置中获取默认 token 用于报告展示
        default_token = config.auth_config.get('default_token') if hasattr(config, 'auth_config') else None
        ReportGenerator(default_token=default_token).run(results or [])

    print("测试流程执行完成")


def load_cleaned_data(input_file: str):
    """加载清洗数据

    Args:
        input_file: 清洗数据文件路径

    Returns:
        清洗后的数据，失败返回 None
    """
    import json
    try:
        with open(input_file, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception as e:
        print(f"错误: 加载清洗数据失败: {e}")
        return None


def load_test_cases(input_file: str):
    """加载测试用例

    Args:
        input_file: 测试用例文件路径

    Returns:
        测试用例列表，失败返回 None
    """
    import json
    try:
        with open(input_file, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception as e:
        print(f"错误: 加载测试用例失败: {e}")
        return None


def load_test_results(input_file: str):
    """加载测试结果

    Args:
        input_file: 测试结果文件路径

    Returns:
        测试结果列表，失败返回 None
    """
    import json
    try:
        with open(input_file, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception as e:
        print(f"错误: 加载测试结果失败: {e}")
        return None


def generate_report(results, config, output_dir: str):
    """生成测试报告

    Args:
        results: 测试结果
        config: 配置加载器实例
        output_dir: 输出目录
    """
    from src.nodes.report_generator import ReportGenerator
    # 从配置中获取默认 token 用于报告展示
    default_token = config.auth_config.get('default_token') if hasattr(config, 'auth_config') else None
    ReportGenerator(default_token=default_token).run(results or [])


def handle_scheduler(args):
    """处理调度器命令

    Args:
        args: 解析后的命令行参数
    """
    # 调度器命令由 scheduler 子模块处理
    try:
        from scheduler.cli import handle_scheduler_command
        handle_scheduler_command(args)
    except ImportError as e:
        print(f"错误: 调度器模块导入失败: {e}")
        sys.exit(1)
    except Exception as e:
        print(f"错误: 调度器执行失败: {e}")
        sys.exit(1)


if __name__ == '__main__':
    main()
