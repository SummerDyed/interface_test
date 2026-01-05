"""
数据库验证模块

功能:
- 连接数据库
- 执行前查询 / 执行后查询
- 对比数据变化
"""

import pymysql
from typing import Dict, Any, Optional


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
                return cursor.fetchone()
        except Exception as e:
            print(f"查询失败: {e}")
            return None

    def before_request(self, test_case: Dict) -> Optional[Dict]:
        """执行前查询"""
        db_check = test_case.get('database_check', {})
        if not db_check.get('enabled'):
            return None

        operation = db_check.get('operation', '')
        if operation not in ['update', 'delete']:
            return None

        table = db_check.get('table', '')
        verify_field = db_check.get('verify_field', '')
        verify_value = db_check.get('verify_value', '')

        if not table or not verify_field or not verify_value:
            return None

        sql = f"SELECT * FROM `{table}` WHERE `{verify_field}` = '{verify_value}'"
        return self.query(sql)

    def after_request(self, test_case: Dict) -> Optional[Dict]:
        """执行后查询"""
        db_check = test_case.get('database_check', {})
        if not db_check.get('enabled'):
            return None

        table = db_check.get('table', '')
        verify_field = db_check.get('verify_field', '')
        verify_value = db_check.get('verify_value', '')

        if not table or not verify_field or not verify_value:
            return None

        sql = f"SELECT * FROM `{table}` WHERE `{verify_field}` = '{verify_value}'"
        return self.query(sql)

    def compare(self, before: Optional[Dict], after: Optional[Dict], test_case: Dict) -> Dict:
        """对比前后状态"""
        db_check = test_case.get('database_check', {})
        compare_fields = db_check.get('compare_fields', [])

        comparison = {}
        for field in compare_fields:
            before_val = before.get(field) if before else None
            after_val = after.get(field) if after else None
            comparison[field] = {"before": before_val, "after": after_val}

        return {
            "before_state": before,
            "after_state": after,
            "comparison": comparison
        }

    def close(self):
        """关闭连接"""
        if self.connection:
            self.connection.close()
            self.connection = None
