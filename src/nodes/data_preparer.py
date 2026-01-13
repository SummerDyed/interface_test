"""
数据准备器模块

负责测试用例执行前的数据准备工作，支持创建/更新/删除测试数据。
"""

import logging
import re
import uuid
from typing import Any, Dict, List, Optional

from src.nodes.db_manager import DBManager

logger = logging.getLogger(__name__)


class DataPreparer:
    """测试数据准备器

    在测试执行前准备测试数据，支持动态数据生成和清理。

    Attributes:
        db_manager: 数据库管理器实例
    """

    def __init__(self, db_manager: DBManager) -> None:
        """初始化数据准备器

        Args:
            db_manager: 数据库管理器实例
        """
        self.db_manager = db_manager

    def setup(self, setup_config: Dict[str, Any]) -> Dict[str, Any]:
        """执行数据准备

        Args:
            setup_config: 数据准备配置

        Returns:
            准备结果，包含生成的数据ID等信息
        """
        if not setup_config:
            return {}

        action = setup_config.get('action', 'create')
        table = setup_config.get('table', '')
        data = setup_config.get('data', {})

        if not table:
            logger.warning("数据准备缺少 table 配置")
            return {}

        # 生成动态数据
        prepared_data = self._prepare_dynamic_data(data)

        if action == 'create':
            return self._create_record(table, prepared_data)
        elif action == 'update':
            condition = setup_config.get('condition', '')
            return self._update_record(table, prepared_data, condition)
        elif action == 'delete':
            condition = setup_config.get('condition', '')
            return self._delete_record(table, condition)
        else:
            logger.warning(f"不支持的数据操作: {action}")
            return {}

    def _prepare_dynamic_data(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """准备动态数据

        将模板变量替换为实际值:
        - ${uuid} -> 唯一ID
        - ${timestamp} -> 时间戳
        - ${random} -> 随机字符串
        - ${random_int:min,max} -> 随机整数

        Args:
            data: 原始数据字典

        Returns:
            处理后的数据字典
        """
        result = {}
        for key, value in data.items():
            if isinstance(value, str):
                result[key] = self._resolve_template(value)
            elif isinstance(value, dict):
                result[key] = self._prepare_dynamic_data(value)
            elif isinstance(value, list):
                result[key] = [
                    self._prepare_dynamic_data(item) if isinstance(item, dict) else item
                    for item in value
                ]
            else:
                result[key] = value
        return result

    def _resolve_template(self, template: str) -> Any:
        """解析模板变量

        Args:
            template: 模板字符串

        Returns:
            解析后的值
        """
        if not isinstance(template, str):
            return template

        # ${uuid} -> 唯一ID
        if template == '${uuid}':
            return str(uuid.uuid4())[:8]

        # ${timestamp} -> 时间戳
        if template == '${timestamp}':
            import time
            return int(time.time())

        # ${random} -> 随机字符串
        if template == '${random}':
            return str(uuid.uuid4())[:8]

        # ${random_int:min,max} -> 随机整数
        match = re.match(r'\$\{random_int:(\d+),(\d+)\}', template)
        if match:
            import random
            min_val, max_val = int(match.group(1)), int(match.group(2))
            return random.randint(min_val, max_val)

        # ${now} -> ISO 格式时间
        if template == '${now}':
            from datetime import datetime
            return datetime.now().isoformat()

        # ${date} -> 日期
        if template == '${date}':
            from datetime import datetime
            return datetime.now().strftime('%Y-%m-%d')

        return template

    def _create_record(self, table: str, data: Dict[str, Any]) -> Dict[str, Any]:
        """创建记录

        Args:
            table: 表名
            data: 要插入的数据

        Returns:
            创建结果，包含插入的ID
        """
        if not data:
            return {}

        columns = list(data.keys())
        placeholders = ['%s'] * len(columns)
        values = list(data.values())

        sql = f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({', '.join(placeholders)})"

        insert_id = self.db_manager.execute_insert(sql, tuple(values))

        if insert_id:
            logger.info(f"创建记录成功: {table}, id={insert_id}")
            return {
                'success': True,
                'table': table,
                'id': insert_id,
                'data': data
            }
        else:
            logger.error(f"创建记录失败: {table}")
            return {
                'success': False,
                'table': table,
                'error': '插入失败'
            }

    def _update_record(
        self, table: str, data: Dict[str, Any], condition: str = ''
    ) -> Dict[str, Any]:
        """更新记录

        Args:
            table: 表名
            data: 要更新的数据
            condition: 更新条件（SQL WHERE 子句）

        Returns:
            更新结果
        """
        if not data:
            return {'success': True, 'affected': 0}

        set_clauses = [f"{k} = %s" for k in data.keys()]
        values = list(data.values())

        sql = f"UPDATE {table} SET {', '.join(set_clauses)}"
        if condition:
            sql += f" WHERE {condition}"

        affected = self.db_manager.execute_update(sql, tuple(values))

        logger.info(f"更新记录: {table}, 影响行数={affected}")
        return {
            'success': True,
            'table': table,
            'affected': affected
        }

    def _delete_record(self, table: str, condition: str = '') -> Dict[str, Any]:
        """删除记录

        Args:
            table: 表名
            condition: 删除条件

        Returns:
            删除结果
        """
        sql = f"DELETE FROM {table}"
        if condition:
            sql += f" WHERE {condition}"

        affected = self.db_manager.execute_update(sql)

        logger.info(f"删除记录: {table}, 影响行数={affected}")
        return {
            'success': True,
            'table': table,
            'affected': affected
        }

    def query_record(
        self, table: str, condition: str = '', params: tuple = None
    ) -> List[Dict[str, Any]]:
        """查询记录

        Args:
            table: 表名
            condition: 查询条件
            params: 参数

        Returns:
            查询结果列表
        """
        sql = f"SELECT * FROM {table}"
        if condition:
            sql += f" WHERE {condition}"

        return self.db_manager.execute_query(sql, params)

    def cleanup_by_marker(self, table: str, marker: str) -> Dict[str, Any]:
        """清理指定标记的测试数据

        Args:
            table: 表名
            marker: 数据标记字段名

        Returns:
            清理结果
        """
        return self._delete_record(table, f"{marker} LIKE 'test_%'")


class DynamicValueResolver:
    """动态值解析器

    用于在请求中解析 ${setup.table.field} 格式的动态值，以及内置动态值。
    支持并行测试的唯一数据生成。
    """

    def __init__(self, setup_result: Dict[str, Any], case_id: str = '') -> None:
        """初始化解析器

        Args:
            setup_result: 数据准备结果
            case_id: 测试用例ID（用于并行测试的唯一数据生成）
        """
        self.setup_result = setup_result
        self.case_id = case_id

    def resolve(self, value: Any) -> Any:
        """解析值中的动态引用

        Args:
            value: 原始值

        Returns:
            解析后的值
        """
        if isinstance(value, str):
            # 首先解析内置动态值
            resolved = self._resolve_template(value)
            if resolved != value:
                return resolved
            # 然后解析引用
            return self._resolve_reference(value)
        elif isinstance(value, dict):
            return {k: self.resolve(v) for k, v in value.items()}
        elif isinstance(value, list):
            return [self.resolve(item) for item in value]
        return value

    def _resolve_template(self, template: str) -> Any:
        """解析内置模板变量

        Args:
            template: 模板字符串

        Returns:
            解析后的值
        """
        if not isinstance(template, str):
            return template

        result = template

        # ${case_id} -> 测试用例ID（用于并行测试唯一数据）
        if '${case_id}' in result:
            result = result.replace('${case_id}', self.case_id)

        # ${uuid} -> 唯一ID
        if '${uuid}' in result:
            result = result.replace('${uuid}', str(uuid.uuid4())[:8])

        # ${timestamp} -> 时间戳
        if '${timestamp}' in result:
            import time
            result = result.replace('${timestamp}', str(int(time.time())))

        # ${random} -> 随机字符串
        if '${random}' in result:
            result = result.replace('${random}', str(uuid.uuid4())[:8])

        # ${now} -> ISO 格式时间
        if '${now}' in result:
            from datetime import datetime
            result = result.replace('${now}', datetime.now().isoformat())

        # ${date} -> 日期
        if '${date}' in result:
            from datetime import datetime
            result = result.replace('${date}', datetime.now().strftime('%Y-%m-%d'))

        # ${random_int:min,max} -> 随机整数
        def replace_random_int(match):
            import random
            min_val = int(match.group(1))
            max_val = int(match.group(2))
            return str(random.randint(min_val, max_val))

        result = re.sub(r'\$\{random_int:(\d+),(\d+)\}', replace_random_int, result)

        return result

    def _resolve_reference(self, value: str) -> Any:
        """解析引用

        格式: ${setup.table.field}
        示例: ${setup.orders.id} -> 123

        Args:
            value: 包含引用的字符串

        Returns:
            解析后的值
        """
        if not isinstance(value, str):
            return value

        # 匹配 ${setup.table.field} 格式
        match = re.match(r'\$\{setup\.(\w+)\.(\w+)\}', value)
        if match:
            table = match.group(1)
            field = match.group(2)

            # 查找对应的 setup 结果
            for key, setup_data in self.setup_result.items():
                if isinstance(setup_data, dict) and setup_data.get('table') == table:
                    return setup_data.get(field)

            logger.warning(f"未找到引用的数据: {value}")
            return value

        # 匹配 ${setup.id} 格式（取第一个）
        if value == '${setup.id}':
            for setup_data in self.setup_result.values():
                if isinstance(setup_data, dict) and 'id' in setup_data:
                    return setup_data['id']

        return value
