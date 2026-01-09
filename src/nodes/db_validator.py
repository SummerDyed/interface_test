"""
数据库验证模块

功能:
- 连接数据库
- 执行前查询 / 执行后查询
- 对比数据变化
"""

import pymysql
from datetime import datetime, date
from decimal import Decimal
from typing import Dict, Any, Optional


def _convert_datetime(obj: Any) -> Any:
    """将 datetime/date/Decimal 对象转换为字符串以便 JSON 序列化"""
    if isinstance(obj, datetime):
        return obj.strftime('%Y-%m-%d %H:%M:%S')
    elif isinstance(obj, date):
        return obj.strftime('%Y-%m-%d')
    elif isinstance(obj, Decimal):
        return str(obj)
    elif isinstance(obj, dict):
        return {k: _convert_datetime(v) for k, v in obj.items()}
    elif isinstance(obj, list):
        return [_convert_datetime(item) for item in obj]
    return obj


class DBValidator:
    def __init__(self, config: Dict[str, Any]) -> None:
        self.config = config
        self.connection = None

    def connect(self) -> bool:
        """连接数据库"""
        db_config = self.config.get('database', {})
        try:
            self.connection = pymysql.connect(
                host=db_config.get('host', 'localhost'),
                port=db_config.get('port', 3306),
                user=db_config.get('username', 'root'),
                password=db_config.get('password', ''),
                database=db_config.get('database', ''),
                charset=db_config.get('charset', 'utf8mb4'),
                cursorclass=pymysql.cursors.DictCursor
            )
            return True
        except Exception as e:
            print(f"数据库连接失败: {e}")
            return False

    def query(self, sql: str) -> Optional[Dict]:
        """执行查询"""
        if not self.connection:
            self.connect()
        try:
            with self.connection.cursor() as cursor:
                cursor.execute(sql)
                result = cursor.fetchone()
                if result is None:
                    return None
                # 转换 datetime 对象为字符串
                converted = _convert_datetime(result)
                # 验证转换结果
                if converted is None:
                    print(f"  [DB] 警告: query结果转换后为None, 原始result: {result}")
                return converted
        except Exception as e:
            print(f"查询失败: {e}")
            return None

    def before_request(self, test_case: Dict) -> Optional[Dict]:
        """执行前查询

        支持 INSERT/UPDATE/DELETE 操作的数据库验证
        - INSERT: 查询要验证的字段值（通常是唯一标识）
        - UPDATE: 查询更新前的数据状态
        - DELETE: 查询删除前的数据状态
        """
        db_check = test_case.get('database_check', {})
        if not db_check.get('enabled'):
            return None

        operation = db_check.get('operation', '')
        # 支持 insert/update/delete 三种操作
        if operation not in ['insert', 'update', 'delete']:
            return None

        table = db_check.get('table', '')
        verify_field = db_check.get('verify_field', '')
        verify_value = db_check.get('verify_value', '')

        # 动态值解析：支持 ${setup.xxx} 格式
        verify_value = self._resolve_dynamic_value(verify_value, test_case)

        if not table or not verify_field or not verify_value:
            return None

        sql = f"SELECT * FROM `{table}` WHERE `{verify_field}` = '{verify_value}'"
        return self.query(sql)

    def _resolve_dynamic_value(self, value: str, test_case: Dict) -> str:
        """解析动态值，支持 ${setup.xxx} 格式"""
        if not isinstance(value, str):
            return str(value)

        import re
        # 匹配 ${setup.table.field} 或 ${setup.field} 格式
        match = re.match(r'\$\{setup\.(\w+)(?:\.(\w+))?\}', value)
        if match:
            setup_config = test_case.get('setup', {})
            table = match.group(1)
            field = match.group(2) or 'id'

            # 从 setup 结果中获取值
            setup_result = setup_config.get('result', {})
            if table in setup_result:
                setup_data = setup_result[table]
                if isinstance(setup_data, dict):
                    resolved = setup_data.get(field)
                    if resolved is not None:
                        return str(resolved)

        return value

    def after_request(self, test_case: Dict) -> Optional[Dict]:
        """执行后查询"""
        db_check = test_case.get('database_check', {})
        if not db_check.get('enabled'):
            return None

        table = db_check.get('table', '')
        verify_field = db_check.get('verify_field', '')
        verify_value = db_check.get('verify_value', '')

        # 动态值解析
        verify_value = self._resolve_dynamic_value(verify_value, test_case)

        if not table or not verify_field or not verify_value:
            return None

        sql = f"SELECT * FROM `{table}` WHERE `{verify_field}` = '{verify_value}'"
        return self.query(sql)

    def get_operation_type(self, test_case: Dict) -> str:
        """获取操作类型"""
        db_check = test_case.get('database_check', {})
        return db_check.get('operation', 'unknown')

    def compare(self, before: Optional[Dict], after: Optional[Dict], test_case: Dict) -> Dict:
        """对比前后状态，返回数据库变化信息

        用于 LLM 断言的数据库变化参考：
        - INSERT: before=None, after=新记录
        - UPDATE: before和after都存在，compare_fields有变化
        - DELETE: before=记录, after=None
        """
        db_check = test_case.get('database_check', {})
        compare_fields = db_check.get('compare_fields', [])
        operation = db_check.get('operation', 'unknown')

        comparison = {}
        for field in compare_fields:
            before_val = before.get(field) if before else None
            after_val = after.get(field) if after else None
            comparison[field] = {"before": before_val, "after": after_val}

        # 分析变化类型
        if before is None and after is not None:
            change_type = "insert"
        elif before is not None and after is None:
            change_type = "delete"
        elif before is not None and after is not None:
            change_type = "update"
        else:
            change_type = "no_change"

        return {
            "operation": operation,
            "change_type": change_type,
            "before_state": before,
            "after_state": after,
            "comparison": comparison
        }

    def close(self):
        """关闭连接"""
        if self.connection:
            self.connection.close()
            self.connection = None
