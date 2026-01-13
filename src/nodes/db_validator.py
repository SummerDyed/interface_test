"""
数据库验证模块

功能:
- 连接数据库
- 执行前查询 / 执行后查询
- 动态查找变化的表
- 对比数据变化
- 支持 Binlog 追踪器精确检测数据库变更
"""

import pymysql
import re
import time
from typing import Dict, Any, Optional, List

from src.nodes.binlog_watcher import BinlogTracker


def _camel_to_snake(name: str) -> str:
    """将驼峰命名转换为下划线命名"""
    s1 = re.sub('(.)([A-Z][a-z]+)', r'\1_\2', name)
    return re.sub('([a-z0-9])([A-Z])', r'\1_\2', s1).lower()


def _convert_datetime(obj: Any) -> Any:
    """将 datetime/date/Decimal 对象转换为字符串以便 JSON 序列化"""
    from datetime import datetime, date
    from decimal import Decimal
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
        self.tracker = None  # BinlogTracker 实例
        self._tracker_snapshot_time = None  # 快照时间戳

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
                return _convert_datetime(result)
        except Exception as e:
            return None

    def query_all(self, sql: str) -> List[Dict]:
        """执行查询，返回所有结果"""
        if not self.connection:
            self.connect()
        try:
            with self.connection.cursor() as cursor:
                cursor.execute(sql)
                results = cursor.fetchall()
                return [_convert_datetime(r) for r in results]
        except Exception as e:
            return []

    def execute_query(self, sql: str) -> List[Dict]:
        """执行查询，返回结果列表（供BinlogTracker使用）"""
        return self.query_all(sql)

    def get_all_tables(self) -> List[str]:
        """获取数据库中所有表名"""
        sql = "SHOW TABLES"
        try:
            results = self.query_all(sql)
            if results and results:
                return [list(r.values())[0] for r in results]
        except Exception as e:
            pass
        return []

    def _infer_table_names(self, url_path: str) -> List[str]:
        """根据URL路径智能推测可能的表名列表

        支持多种URL格式：
        - /maiban-user/api/v1/user/family-member/add -> family-member
        - /maiban-user/api/v1/user/family/add -> family
        - /maiban-nurse/api/v1/coupon/exchange -> coupon
        """
        path_match = re.search(r'https?://[^/]+(.*)', url_path)
        if path_match:
            api_path = path_match.group(1)
        else:
            api_path = url_path

        parts = api_path.strip('/').split('/')

        # 常见操作后缀（需要跳过）
        verb_suffixes = ['add', 'update', 'delete', 'detail', 'info', 'list',
                         '-add', '-update', '-delete', '-detail', '-info', '-list',
                         'exchange', 'redeem', 'cancel', 'activate', 'use', 'query',
                         'create', 'modify', 'remove', 'get', 'fetch']

        # 从路径末尾往前找资源名
        resource = ''
        for i in range(len(parts) - 1, -1, -1):
            candidate = parts[i]
            # 跳过纯数字（通常是ID）
            if candidate.isdigit():
                continue
            # 跳过操作后缀
            if candidate in verb_suffixes:
                continue
            if any(candidate.startswith(suffix) or candidate.endswith(suffix) for suffix in verb_suffixes):
                continue
            # 跳过版本和API前缀
            if candidate in ['api', 'v1', 'v2', 'v3', 'rest']:
                continue
            # 跳过服务前缀
            if candidate in ['maiban-user', 'maiban-nurse', 'maiban-admin', 'maiban-auth']:
                continue
            resource = candidate
            break

        if not resource:
            return []

        # 资源名可能是连字符格式（如 family-member）或下划线格式
        resource_underscore = resource.replace('-', '_')

        # 智能生成表名变体（支持多种表前缀）
        table_variants = []

        # 常见表前缀模式
        prefixes = ['ums_', 'mbn_', 'cms_', 'sms_', 'bas_', 'biz_', '']

        for prefix in prefixes:
            # 原始形式（如 family_member 或 family-member）
            table_variants.append(f'{prefix}{resource_underscore}')
            # 连字符形式（部分项目使用连字符）
            table_variants.append(f'{prefix}{resource}')
            # 复数形式
            table_variants.append(f'{prefix}{resource_underscore}s')
            table_variants.append(f'{prefix}{resource}s')
            # 常见的 "_t" 后缀
            table_variants.append(f'{prefix}{resource_underscore}_t')
            table_variants.append(f'{prefix}{resource}_t')

        # 去重保持顺序
        seen = set()
        unique_variants = []
        for t in table_variants:
            if t not in seen:
                seen.add(t)
                unique_variants.append(t)

        print(f"    [DB] 推断的表名列表: {unique_variants}")
        return unique_variants

    def _build_conditions(self, request_data: Dict) -> List[str]:
        """根据请求数据构建查询条件（支持驼峰转下划线）"""
        if not request_data:
            return []

        conditions = []
        for field, value in request_data.items():
            if value is not None and str(value).strip():
                db_field = _camel_to_snake(field)
                if isinstance(value, str):
                    escaped = self.connection.escape_string(str(value)) if self.connection else str(value)
                    conditions.append(f"`{db_field}` = '{escaped}'")
                else:
                    conditions.append(f"`{db_field}` = {value}")
        return conditions

    def _find_matching_record(self, table: str, conditions: List[str]) -> Optional[Dict]:
        """在指定表中查找匹配的记录"""
        if not conditions:
            return None

        sql = f"SELECT * FROM `{table}` WHERE {' AND '.join(conditions)} LIMIT 1"
        return self.query(sql)

    def _get_request_data(self, db_check: Dict, test_case: Dict) -> Dict:
        """从database_check配置中提取请求数据"""
        request_data = db_check.get('request_data') or db_check.get('request_body') or db_check.get('requestData')
        if request_data:
            return request_data

        request = test_case.get('request', {})
        return request.get('body', request.get('params', {}))

    def _get_url_path(self, db_check: Dict, test_case: Dict) -> str:
        """从database_check配置中提取URL路径"""
        url_path = db_check.get('url_path') or db_check.get('urlPath')
        if url_path:
            return url_path

        request = test_case.get('request', {})
        url = request.get('url', '')
        if url:
            path_match = re.search(r'https?://[^/]+(.*)', url)
            if path_match:
                return path_match.group(1)
        return ''

    def _find_changed_table(self, request_data: Dict, url_path: str) -> Optional[Dict]:
        """动态查找包含变化的表

        对于 INSERT 操作：
        - 首先尝试用请求数据作为条件查询
        - 如果找不到，尝试查找最新插入的记录（按主键ID倒序）

        对于 UPDATE/DELETE 操作：
        - 用请求数据作为条件查询匹配记录
        """
        if not request_data:
            return None

        conditions = self._build_conditions(request_data)
        operation = self._infer_operation_from_url(url_path)

        # 优先尝试推测的表名
        inferred_tables = self._infer_table_names(url_path)

        for table in inferred_tables:
            # 1. 先尝试用请求条件查询
            if conditions:
                record = self._find_matching_record(table, conditions)
                if record:
                    print(f"    [DB] 在表 {table} 中找到匹配记录（条件查询）")
                    return record

            # 2. INSERT 操作：尝试查找最新记录
            if operation == 'insert':
                # 查找最新插入的记录（按id倒序）
                latest_record = self._find_latest_record(table)
                if latest_record:
                    print(f"    [DB] 在表 {table} 找到最新记录（最新插入）")
                    return latest_record

        # 推测失败，遍历所有表
        all_tables = self.get_all_tables()
        for table in all_tables:
            if not any(table.startswith(prefix) for prefix in ['ums_', 'mbn_', 'cms_', 'sms_', 'bas_', 'biz_']):
                continue

            if conditions:
                record = self._find_matching_record(table, conditions)
                if record:
                    print(f"    [DB] 在表 {table} 中找到匹配记录（遍历）")
                    return record

            if operation == 'insert':
                latest_record = self._find_latest_record(table)
                if latest_record:
                    print(f"    [DB] 在表 {table} 找到最新记录（遍历）")
                    return latest_record

        print(f"    [DB] 未找到任何匹配记录，尝试的表: {inferred_tables}")
        return None

    def _infer_operation_from_url(self, url_path: str) -> str:
        """从URL路径推断操作类型"""
        if not url_path:
            return 'unknown'

        path_lower = url_path.lower()
        if any(op in path_lower for op in ['/add', '/create', '/insert', '/save']):
            return 'insert'
        elif any(op in path_lower for op in ['/update', '/modify', '/edit']):
            return 'update'
        elif any(op in path_lower for op in ['/delete', '/remove', '/cancel']):
            return 'delete'
        elif '/list' in path_lower or '/query' in path_lower:
            return 'select'
        return 'unknown'

    def _find_latest_record(self, table: str) -> Optional[Dict]:
        """查找表中最新插入的记录（按id倒序）"""
        try:
            sql = f"SELECT * FROM `{table}` ORDER BY id DESC LIMIT 1"
            result = self.query(sql)
            if result:
                print(f"    [DB] 查询表 {table} 最新记录: id={result.get('id')}")
            return result
        except Exception as e:
            print(f"    [DB] 查询表 {table} 最新记录失败: {e}")
            return None

    def before_request(self, test_case: Dict, context: Dict = None) -> Optional[Dict]:
        """执行前查询

        对于 UPDATE/DELETE 操作，查询现有数据用于后续对比。
        INSERT 操作不需要 before 查询。
        """
        db_check = test_case.get('database_check', {}) if test_case else {}

        if not db_check or not db_check.get('enabled'):
            return None

        # 动态模式
        if db_check.get('dynamic', False):
            operation = db_check.get('operation', '')
            # INSERT 操作跳过
            if operation == 'insert':
                return None

            request_data = self._get_request_data(db_check, test_case)
            url_path = self._get_url_path(db_check, test_case)

            # UPDATE/DELETE 需要 before 查询
            record = self._find_changed_table(request_data, url_path)
            if record:
                return record

            print(f"    [DB] 未找到匹配的记录（可能是新数据）")

        return None

    def after_request(self, test_case: Dict, context: Dict = None) -> Optional[Dict]:
        """执行后查询"""
        db_check = test_case.get('database_check', {}) if test_case else {}

        if not db_check or not db_check.get('enabled'):
            return None

        # 动态模式：查找变化的记录
        if db_check.get('dynamic', False):
            request_data = self._get_request_data(db_check, test_case)
            url_path = self._get_url_path(db_check, test_case)
            return self._find_changed_table(request_data, url_path)

        return None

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

    # ==================== Binlog Tracker 支持 ====================

    def enable_tracker(self, db_manager) -> bool:
        """启用数据库变更追踪器

        Args:
            db_manager: 数据库管理器实例

        Returns:
            是否启用成功
        """
        try:
            self.tracker = BinlogTracker(db_manager)
            print(f"[DB] 变更追踪器已启用: tracker={type(self.tracker).__name__}")
            return True
        except Exception as e:
            print(f"[DB] 启用追踪器失败: {e}")
            import traceback
            traceback.print_exc()
            return False

    def disable_tracker(self):
        """禁用变更追踪器"""
        self.tracker = None
        print("[DB] 变更追踪器已禁用")

    def snapshot_for_tracker(self, url_path: str) -> Optional[Dict[str, Dict]]:
        """为追踪器创建数据库快照

        Args:
            url_path: API 路径，用于推断相关表

        Returns:
            快照数据
        """
        if not self.tracker:
            return None

        # 推断可能相关的表
        tables = self._infer_tables_for_tracker(url_path)

        # 过滤出实际存在的表
        print(f"[DB] debug: tables={bool(tables)}, tracker={bool(self.tracker)}, conn={getattr(self, 'connection', None) is not None}")
        if tables and self.tracker and getattr(self, 'connection', None):
            existing_tables = self.get_all_tables()
            tables = [t for t in tables if t in existing_tables]
            print(f"[DB] 过滤后的表: {tables}")

        if not tables:
            # 获取所有用户表
            all_tables = self.get_all_tables()
            tables = [t for t in all_tables if any(t.startswith(p) for p in
                          ['ums_', 'mbn_', 'cms_', 'sms_', 'bas_', 'biz_'])]

        snapshot = self.tracker.snapshot(tables)
        self._tracker_snapshot_time = time.time()

        print(f"[DB] 快照已创建: {len(tables)} 个表")
        return snapshot

    def _infer_tables_for_tracker(self, url_path: str) -> List[str]:
        """推断追踪器需要的表列表

        支持多种URL格式：
        - /maiban-user/api/v1/user/family-member/add -> family-member
        - /maiban-user/api/v1/user/family/add -> family
        - /maiban-user/api/v1/user/settlements -> settlement / merchant_settlement
        """
        # 从 URL 推断资源名
        path_match = re.search(r'https?://[^/]+(.*)', url_path)
        api_path = path_match.group(1) if path_match else url_path

        parts = api_path.strip('/').split('/')
        resource = ''

        verb_suffixes = ['add', 'update', 'delete', 'detail', 'info', 'list',
                         '-add', '-update', '-delete', '-detail', '-info', '-list',
                         'exchange', 'redeem', 'cancel', 'activate', 'use', 'query',
                         'create', 'modify', 'remove', 'get', 'fetch']

        for i in range(len(parts) - 1, -1, -1):
            candidate = parts[i]
            if candidate.isdigit():
                continue
            if candidate in verb_suffixes:
                continue
            if any(candidate.startswith(s) or candidate.endswith(s) for s in verb_suffixes):
                continue
            if candidate in ['api', 'v1', 'v2', 'v3', 'rest']:
                continue
            # 跳过服务前缀
            if candidate in ['maiban-user', 'maiban-nurse', 'maiban-admin', 'maiban-auth']:
                continue
            resource = candidate
            break

        if not resource:
            return []

        # 资源名可能是连字符格式（如 family-member）或下划线格式
        resource_underscore = resource.replace('-', '_')

        # 处理复数形式 -> 单数 (settlements -> settlement)
        def to_singular(word):
            if word.endswith('ies'):
                return word[:-3] + 'y'
            elif word.endswith('es') and len(word) > 3:
                return word[:-2]
            elif word.endswith('s') and len(word) > 1:
                return word[:-1]
            return word

        resource_singular = to_singular(resource)
        resource_underscore_singular = to_singular(resource_underscore)

        # 生成表名变体
        prefixes = ['ums_', 'mbn_', 'cms_', 'sms_', 'bas_', 'biz_', '']
        # 业务前缀（用于复杂表名如 mbn_merchant_settlement）
        biz_prefixes = ['merchant_', 'user_', 'order_', 'product_', 'account_', 'admin_']
        tables = []
        for prefix in prefixes:
            # 原始形式（如 family_member 或 family-member）
            tables.append(f'{prefix}{resource_underscore}')
            # 连字符形式
            tables.append(f'{prefix}{resource}')
            # 单数形式（处理复数 URL）
            tables.append(f'{prefix}{resource_underscore_singular}')
            tables.append(f'{prefix}{resource_singular}')
            # 复数形式
            tables.append(f'{prefix}{resource_underscore}s')
            tables.append(f'{prefix}{resource}s')
            # _t 后缀
            tables.append(f'{prefix}{resource_underscore}_t')
            tables.append(f'{prefix}{resource}_t')
            # 单数 + _t 后缀
            tables.append(f'{prefix}{resource_underscore_singular}_t')
            tables.append(f'{prefix}{resource_singular}_t')

            # 业务前缀 + 资源名（如 mbn_merchant_settlement）
            for biz_prefix in biz_prefixes:
                tables.append(f'{prefix}{biz_prefix}{resource_underscore_singular}')  # 单数形式
                tables.append(f'{prefix}{biz_prefix}{resource_singular}')
                tables.append(f'{prefix}{biz_prefix}{resource_underscore_singular}_t')
                tables.append(f'{prefix}{biz_prefix}{resource_singular}_t')

        return tables

    def detect_changes_with_tracker(self, url_path: str = None) -> Dict[str, Any]:
        """使用追踪器检测数据库变更

        Args:
            url_path: API 路径（用于推断表）

        Returns:
            变更信息字典
        """
        if not self.tracker:
            return {
                'operation': 'unknown',
                'change_type': 'no_change',
                'before_state': None,
                'after_state': None,
                'comparison': {},
                'source': 'none'
            }

        # 检测变更 - 使用快照中的表列表（已过滤的）
        changes = self.tracker.detect_changes(None)  # None means use snapshot's table list

        # 生成摘要
        summary = self.tracker.get_change_summary(changes)

        # 构建返回值（兼容现有 compare 方法的格式）
        result = {
            'operation': summary.get('operation', 'unknown'),
            'change_type': summary.get('change_type', 'no_change'),
            'before_state': None,
            'after_state': None,
            'comparison': {},
            'source': 'tracker',
            'tracker_details': summary.get('details', []),
            'tables': summary.get('tables', [])
        }

        # 从 changes 中提取 before/after state
        if changes:
            latest_change = changes[-1]
            result['before_state'] = _convert_datetime(latest_change.before_values) if latest_change.before_values else None
            result['after_state'] = _convert_datetime(latest_change.after_values) if latest_change.after_values else None

        return result

    # ==================== 原有方法保持兼容 ====================

    def close(self):
        """关闭连接"""
        if self.connection:
            self.connection.close()
            self.connection = None
        self.tracker = None
