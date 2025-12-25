"""
节点定义模块

定义测试流程中的所有处理节点及其依赖关系，支持类型安全的节点跳过机制。
"""

from enum import Enum


class Node(Enum):
    """执行节点枚举

    定义测试流程中的所有处理节点。

    Attributes:
        DATA_CLEANER: 数据清洗节点
        QUALITY_GATE_1: 质量门禁（清洗结果）
        TEST_GENERATOR: 测试用例生成节点
        CASE_DEDUPLICATOR: 用例去重节点
        QUALITY_GATE_2: 质量门禁（测试用例）
        TEST_EXECUTOR: 测试执行节点
        REPORT_GENERATOR: 报告生成节点
    """
    DATA_CLEANER = 1
    QUALITY_GATE_1 = 2
    TEST_GENERATOR = 3
    CASE_DEDUPLICATOR = 4
    QUALITY_GATE_2 = 5
    TEST_EXECUTOR = 6
    REPORT_GENERATOR = 7


# 节点名称映射（用于日志显示）
NODE_NAMES = {
    Node.DATA_CLEANER: "data_cleaner",
    Node.QUALITY_GATE_1: "quality_gate",
    Node.TEST_GENERATOR: "test_generator",
    Node.CASE_DEDUPLICATOR: "case_deduplicator",
    Node.QUALITY_GATE_2: "quality_gate",
    Node.TEST_EXECUTOR: "test_executor",
    Node.REPORT_GENERATOR: "report_generator",
}

# 节点依赖关系
NODE_DEPENDENCIES = {
    Node.DATA_CLEANER: [],
    Node.QUALITY_GATE_1: [Node.DATA_CLEANER],
    Node.TEST_GENERATOR: [Node.QUALITY_GATE_1],
    Node.CASE_DEDUPLICATOR: [Node.TEST_GENERATOR],
    Node.QUALITY_GATE_2: [Node.CASE_DEDUPLICATOR],
    Node.TEST_EXECUTOR: [Node.QUALITY_GATE_2],
    Node.REPORT_GENERATOR: [Node.TEST_EXECUTOR],
}

# 入口对应的跳过节点（使用枚举）
ENTRY_SKIP_MAP = {
    'api_documents': [],
    'cleaned_data': [Node.DATA_CLEANER, Node.QUALITY_GATE_1],
    'test_cases': [
        Node.DATA_CLEANER,
        Node.QUALITY_GATE_1,
        Node.TEST_GENERATOR,
        Node.CASE_DEDUPLICATOR,
    ],
    'test_results': [
        Node.DATA_CLEANER,
        Node.QUALITY_GATE_1,
        Node.TEST_GENERATOR,
        Node.CASE_DEDUPLICATOR,
        Node.TEST_EXECUTOR,
    ],
}

# 入口对应的跳过节点名称（字符串，用于向后兼容）
ENTRY_SKIP_MAP_STR = {
    'api_documents': [],
    'cleaned_data': ['data_cleaner', 'quality_gate'],
    'test_cases': [
        'data_cleaner',
        'quality_gate',
        'test_generator',
        'case_deduplicator',
    ],
    'test_results': [
        'data_cleaner',
        'quality_gate',
        'test_generator',
        'case_deduplicator',
        'test_executor',
    ],
}
