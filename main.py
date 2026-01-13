#!/usr/bin/env python3
"""
智能接口测试框架 CLI

支持从任意节点开始执行测试流程，实现灵活的测试执行入口选择。
"""

import argparse
import sys
import json
import re
from datetime import datetime, timezone
from pathlib import Path


def main():
    """主函数，处理命令行参数并执行相应入口"""
    parser = argparse.ArgumentParser(
        description='智能接口测试框架',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
入口模式:
  api_documents   从接口文档开始完整流程
  cleaned_data    从清洗数据开始（需 --input）

示例:
  python main.py --entry api_documents
  python main.py --entry cleaned_data --input cleaned_data/接口.json
        """
    )

    parser.add_argument(
        '--entry',
        type=str,
        choices=['api_documents', 'cleaned_data'],
        help='指定执行入口'
    )

    parser.add_argument(
        '--input',
        type=str,
        help='指定输入文件（cleaned_data 入口需要）'
    )

    parser.add_argument(
        '--output',
        type=str,
        help='指定输出目录（可选）'
    )

    parser.add_argument(
        '--force',
        action='store_true',
        help='强制重新测试所有接口（跳过增量检查）'
    )

    args = parser.parse_args()

    if args.entry:
        handle_entry(args)
    else:
        parser.print_help()


def handle_entry(args):
    """处理执行入口

    Args:
        args: 解析后的命令行参数
    """
    # 验证入口参数
    if args.entry == 'cleaned_data' and not args.input:
        print("错误: cleaned_data 入口需要指定 --input 参数")
        sys.exit(1)

    # 加载配置
    try:
        from src.config_loader import ConfigLoader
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

    # 执行入口逻辑
    execute_from_entry(args.entry, args.input, args.output, config, llm_client, force=args.force)


def execute_from_entry(entry_point: str, input_file: str, output_dir: str, config, llm_client, force: bool = False):
    """从指定入口开始执行

    Args:
        entry_point: 入口模式
        input_file: 输入文件路径
        output_dir: 输出目录
        config: 配置加载器实例
        llm_client: LLM 客户端实例
        force: 是否强制重新测试所有接口
    """
    if entry_point == 'api_documents':
        execute_full_pipeline(config, llm_client, force=force)

    elif entry_point == 'cleaned_data':
        print(f"从清洗数据开始: {input_file}")
        cleaned_data = load_cleaned_data(input_file)
        if cleaned_data is None:
            sys.exit(1)
        execute_from_cleaned_data(cleaned_data, config, llm_client, input_file)


def execute_full_pipeline(config, llm_client, force: bool = False):
    """执行完整测试流程

    Args:
        config: 配置加载器实例
        llm_client: LLM 客户端实例
        force: 是否强制重新测试所有接口
    """
    from src.logger import get_logger, reset_logger
    reset_logger()
    logger = get_logger()

    print("开始执行完整测试流程")
    logger.log_phase("初始化", "开始执行完整测试流程")

    # 获取已测试的接口列表（增量执行）
    tested_interfaces = get_tested_interfaces() if not force else set()
    print(f"已测试接口数量: {len(tested_interfaces)}")

    # 节点1: 数据清洗（生成包含 test_prompt_entries 的数据）
    print("执行数据清洗...")
    logger.log_phase("数据清洗", "开始数据清洗阶段")
    from src.nodes.data_cleaner import DataCleaner
    cleaned_interfaces = DataCleaner(config, llm_client).run()

    if not cleaned_interfaces:
        print("错误: 数据清洗失败")
        logger.log_error("数据清洗", "数据清洗失败")
        sys.exit(1)

    logger.log_data_operation(
        operation="write",
        data_type="cleaned_data",
        count=len(cleaned_interfaces),
        details={"output_count": len(cleaned_interfaces)}
    )

    # 为每个接口构建完整数据并继续流程
    all_results = []
    result_files = []  # 记录每个接口的结果文件
    new_count = 0
    skip_count = 0

    for interface in cleaned_interfaces:
        # 构建完整数据（包含 interface 和 test_prompt_entries）
        # test_prompt_entries 已在 data_cleaner 中生成，现在需要读取文件获取
        endpoint_summary = interface.get('endpoint_summary', 'unknown')
        summary_name = re.sub(r'[^\w\u4e00-\u9fff]', '', endpoint_summary)
        summary_name = summary_name.replace(' ', '') if summary_name else 'unknown'

        # 增量执行：检查接口是否已测试
        if summary_name in tested_interfaces:
            print(f"\n跳过已测试接口: {endpoint_summary}")
            skip_count += 1
            continue

        new_count += 1
        print(f"\n[{new_count}] 发现新接口: {endpoint_summary}")
        file_path = f"cleaned_data/cleaned_{summary_name}.json"

        # 读取文件获取完整的 test_prompt_entries
        with open(file_path, 'r', encoding='utf-8') as f:
            data = json.load(f)

        if isinstance(data, list) and len(data) > 0:
            data = data[0]

        if data:
            file_results = execute_from_cleaned_data(data, config, llm_client, file_path)
            if file_results:
                all_results.extend(file_results)
                # 保存每个接口的单独结果文件
                results_file_path = save_interface_results(file_results, summary_name)
                if results_file_path:
                    result_files.append(results_file_path)

    # 生成报告（每个接口单独报告）
    print("生成测试报告...")
    logger.log_phase("报告生成", "开始生成测试报告")
    from src.nodes.report_generator import ReportGenerator
    from datetime import datetime, timezone
    default_token = config.auth_config.get('default_token') if hasattr(config, 'auth_config') else None

    # 生成统一的时间戳，确保一次测试只生成一个报告文件夹
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")

    # 调用报告生成器，传入时间戳确保只生成一个报告
    ReportGenerator(default_token=default_token).run(timestamp=timestamp)

    print("测试流程执行完成")
    logger.log_phase("完成", "测试流程执行完成")
    logger.log_summary()

    # 打印增量执行统计
    print(f"\n增量执行统计:")
    print(f"  新测试接口: {new_count}")
    print(f"  跳过接口: {skip_count}")
    print(f"  已测试接口: {len(tested_interfaces)}")


def execute_from_cleaned_data(cleaned_data, config, llm_client, source_file: str = ''):
    """从清洗数据开始执行后续流程（新架构）

    流程：
    1. 从cleaned_data获取接口信息和用例要求队列
    2. 对每个用例要求：
       - 开启新会话 → LLM生成测试用例 → 写入test_cases/
       - 本地执行HTTP请求
       - 同一会话继续 → LLM断言 → 写入test_results/
    3. 返回所有测试结果

    Args:
        cleaned_data: 清洗后的数据（包含 interface 和 test_prompt_entries）
        config: 配置加载器实例
        llm_client: LLM客户端实例
        source_file: 源数据文件路径

    Returns:
        测试结果列表
    """
    from src.logger import get_logger
    logger = get_logger()

    if not cleaned_data:
        print("错误: 无法加载清洗数据")
        return []

    # 获取接口信息
    interface = cleaned_data.get('interface', {})
    interface_summary = interface.get('endpoint_summary', 'unknown')
    interface_name = interface_summary

    # 清理文件名
    import re
    safe_name = re.sub(r'[^\w\u4e00-\u9fff]', '', interface_summary)
    safe_name = safe_name.replace(' ', '') if safe_name else 'unknown'

    # 优先使用 cleaned_data 中的 source_file（原始API文档路径）
    # source_file 可能在顶层（LLM处理路径）或 interface 中（直接解析路径）
    doc_source_file = cleaned_data.get('source_file', '')
    if not doc_source_file:
        # 尝试从 interface 中获取
        interface_source_file = interface.get('source_file', '')
        if interface_source_file:
            doc_source_file = interface_source_file
    if doc_source_file:
        source_file = doc_source_file

    print(f"\n处理接口: {interface_name}")
    print(f"  文件: {source_file}")

    # 获取用例要求队列
    test_prompt_entries = cleaned_data.get('test_prompt_entries', [])
    if not test_prompt_entries:
        print(f"警告: {interface_name} 没有测试提示词条目")
        return []

    print(f"  共有 {len(test_prompt_entries)} 个用例要求")

    # 清理旧的测试用例和结果文件
    cases_file = Path(f"test_cases/cases_{safe_name}.json")
    results_file = Path(f"test_results/results_{safe_name}.json")
    if cases_file.exists():
        cases_file.unlink()
        print(f"  已清除旧测试用例文件: {cases_file.name}")
    if results_file.exists():
        results_file.unlink()
        print(f"  已清除旧测试结果文件: {results_file.name}")

    # 使用新的测试用例生成器（支持并行）
    from src.nodes.test_case_generator import TestCaseGenerator
    generator = TestCaseGenerator(config, llm_client)

    all_results = []

    # 逐条处理用例要求（每个接口一个LLM会话，生成→执行→断言在同一会话中）
    print(f"  开始逐条执行 {len(test_prompt_entries)} 个测试...")
    for i, entry in enumerate(test_prompt_entries, 1):
        print(f"\n  [{i}/{len(test_prompt_entries)}] 处理用例...")
        result = generator.process_entry(entry, safe_name, interface, source_file)
        if result:
            all_results.append(result)
        else:
            # 生成失败，加入失败标记
            failed_result = {
                'case_id': entry.get('case_id', f'FAILED_{i}'),
                'title': entry.get('title', '未知'),
                'category': entry.get('category', ''),
                'description': entry.get('description', ''),
                'request': {},
                'http_result': {
                    'status_code': None,
                    'response': None,
                    'elapsed_ms': 0,
                    'success': False
                },
                'assertion': {
                    'passed': False,
                    'reason': '测试用例生成失败',
                    'actual_result': '未能生成测试用例'
                },
                'executed_at': datetime.now(timezone.utc).isoformat() + 'Z'
            }
            all_results.append(failed_result)
            print(f"    [FAIL] 用例生成失败: {entry.get('case_id')}")

    # 重试生成失败的用例（最多1次重试）
    retry_count = 0
    for i, entry in enumerate(test_prompt_entries):
        if all_results[i].get('assertion', {}).get('reason') == '测试用例生成失败':
            retry_count += 1
            print(f"\n  [重试 {retry_count}] 重新生成: {entry.get('case_id')}")
            retry_result = generator.process_entry(entry, safe_name, interface, source_file)
            if retry_result:
                all_results[i] = retry_result
                print(f"    [OK] 重试成功: {retry_result.get('title', 'unknown')}")
            else:
                print(f"    [FAIL] 重试仍然失败")

    # 打印统计
    total = len(all_results)
    passed = sum(1 for r in all_results if r.get('assertion', {}).get('passed', False))
    failed = total - passed
    pass_rate = passed / total if total > 0 else 0

    print(f"\n  接口[{interface_name}]测试完成:")
    print(f"    总数: {total}")
    print(f"    通过: {passed}")
    print(f"    失败: {failed}")
    print(f"    通过率: {pass_rate*100:.1f}%")

    return all_results


def save_interface_results(results: list, interface_name: str) -> str:
    """保存单个接口的测试结果到文件

    Args:
        results: 测试结果列表
        interface_name: 接口名称（用于文件名）

    Returns:
        结果文件路径，失败返回 None
    """
    from datetime import datetime, timezone
    try:
        # 生成摘要
        total = len(results)
        passed = sum(1 for r in results if r.get('assertion', {}).get('passed', False))
        failed = total - passed
        pass_rate = round(passed / total * 100, 2) if total > 0 else 0

        summary = {
            'total': total,
            'passed': passed,
            'failed': failed,
            'pass_rate': pass_rate
        }

        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")

        output_data = {
            'results': results,
            'summary': summary,
            'generated_at': datetime.now(timezone.utc).isoformat() + 'Z',
            'timestamp': timestamp,
        }

        output_file = Path(f"test_results/results_{interface_name}.json")
        with open(output_file, 'w', encoding='utf-8') as f:
            json.dump(output_data, f, ensure_ascii=False, indent=2)

        print(f"  结果保存: {output_file}")
        return str(output_file)
    except Exception as e:
        print(f"  保存结果失败: {e}")
        return None


def load_cleaned_data(input_file: str):
    """加载清洗数据

    Args:
        input_file: 清洗数据文件路径

    Returns:
        清洗后的数据，失败返回 None
    """
    try:
        with open(input_file, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception as e:
        print(f"错误: 加载清洗数据失败: {e}")
        return None


def load_cleaned_data_file(file_path: str) -> dict:
    """加载单个清洗数据文件

    Args:
        file_path: 文件路径

    Returns:
        包含 interface 和 test_prompt_entries 的数据
    """
    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
            # 如果是数组，取第一个元素
            if isinstance(data, list) and len(data) > 0:
                return data[0]
            return data
    except Exception as e:
        print(f"错误: 加载清洗数据文件失败: {e}")
        return None


def get_tested_interfaces() -> set:
    """获取已测试的接口列表

    通过检查 test_results 目录下的结果文件来确定哪些接口已经测试过

    Returns:
        已测试的接口名称集合
    """
    tested = set()
    results_dir = Path("test_results")

    if not results_dir.exists():
        return tested

    # 遍历结果文件
    for file_path in results_dir.glob("results_*.json"):
        # 提取接口名称（去掉 "results_" 前缀和 ".json" 后缀）
        interface_name = file_path.stem  # results_xxx -> xxx
        if interface_name.startswith("results_"):
            name = interface_name[8:]  # 去掉 "results_"
            tested.add(name)

    return tested


if __name__ == '__main__':
    main()
