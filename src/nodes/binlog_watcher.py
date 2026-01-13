"""
Binlog 监听器模块

通过监听 MySQL Binlog 实时捕获数据库变更操作（INSERT/UPDATE/DELETE），
并根据时间戳和连接信息关联到具体的测试用例。

依赖: pip install mysql-replication
"""

import json
import time
import threading
from datetime import datetime
from typing import Any, Dict, List, Optional, Set
from dataclasses import dataclass, field
from collections import defaultdict

try:
    from pymysqlreplication import BinLogStreamReader
    from pymysqlreplication.row_event import DeleteRowsEvent, UpdateRowsEvent, WriteRowsEvent
    BINLOG_AVAILABLE = True
except ImportError:
    BINLOG_AVAILABLE = False
    print("[WARN] mysql-replication 未安装，Binlog 功能不可用")
    print("[WARN] 安装命令: pip install mysql-replication")


def _convert_datetime_dict(data: Dict[str, Any]) -> Dict[str, Any]:
    """将字典中的 datetime 对象转换为字符串（用于 JSON 序列化）"""
    if not data:
        return data
    result = {}
    for key, value in data.items():
        if isinstance(value, datetime):
            result[key] = value.strftime('%Y-%m-%d %H:%M:%S')
        else:
            result[key] = value
    return result


@dataclass
class DBChange:
    """数据库变更记录"""
    timestamp: str
    table: str
    operation: str  # INSERT/UPDATE/DELETE
    before_values: Dict[str, Any] = None
    after_values: Dict[str, Any] = None
    affected_columns: List[str] = field(default_factory=list)
    case_id: str = ""  # 关联的用例ID
    source: str = "binlog"  # binlog/tracker


@dataclass
class BinlogConfig:
    """Binlog 监听配置"""
    host: str = "localhost"
    port: int = 3306
    user: str = "root"
    password: str = ""
    database: str = ""
    server_id: int = 100
    blocking: bool = True
    only_schemas: List[str] = None
    only_events: List[type] = None
    only_tables: List[str] = None
    ignore_tables: List[str] = None


class BinlogWatcher:
    """Binlog 变更监听器

    通过监听 MySQL Binlog 捕获数据库变更，支持：
    - 实时捕获 INSERT/UPDATE/DELETE
    - 根据时间窗口关联测试用例
    - 记录完整的变更前后数据
    """

    def __init__(self, config: BinlogConfig = None):
        """初始化 Binlog 监听器

        Args:
            config: Binlog 监听配置
        """
        if not BINLOG_AVAILABLE:
            raise RuntimeError("mysql-replication 库未安装，无法使用 Binlog 功能")

        self.config = config or BinlogConfig()
        self.stream = None
        self.changes: List[DBChange] = []
        self._running = False
        self._thread = None

        # 用例时间窗口跟踪
        self._case_timestamps: Dict[str, float] = {}  # case_id -> start_time
        self._pending_changes: List[DBChange] = []

        # 关注的表（从配置或自动学习）
        self._watched_tables: Set[str] = set()

    def start(self) -> bool:
        """启动 Binlog 监听

        Returns:
            是否启动成功
        """
        try:
            mysql_settings = {
                "host": self.config.host,
                "port": self.config.port,
                "user": self.config.user,
                "passwd": self.config.password
            }

            # 设置关注的事件类型
            events = [DeleteRowsEvent, UpdateRowsEvent, WriteRowsEvent]
            if self.config.only_events:
                events = self.config.only_events

            # 设置关注的数据库
            schemas = [self.config.database] if self.config.database else None
            if self.config.only_schemas:
                schemas = self.config.only_schemas

            self.stream = BinLogStreamReader(
                connection_settings=mysql_settings,
                server_id=self.config.server_id,
                blocking=self.config.blocking,
                only_schemas=schemas,
                only_events=events,
                only_tables=self.config.only_tables,
                ignore_tables=self.config.ignore_tables,
                slave_heartbeat=1.0  # 心跳间隔(秒)
            )

            # 启动后台监听线程
            self._running = True
            self._thread = threading.Thread(target=self._listen, daemon=True)
            self._thread.start()

            print(f"[Binlog] 监听已启动: {self.config.host}:{self.config.port}")
            return True

        except Exception as e:
            print(f"[Binlog] 启动失败: {e}")
            return False

    def stop(self):
        """停止 Binlog 监听"""
        self._running = False
        if self.stream:
            try:
                self.stream.close()
            except Exception:
                pass
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2)
        print("[Binlog] 监听已停止")

    def _listen(self):
        """监听循环（在后台线程执行）"""
        try:
            for binlogevent in self.stream:
                if not self._running:
                    break

                # 跳过心跳事件
                if binlogevent.event_type == 244:  # HEARTBEAT_LOG_EVENT
                    continue

                timestamp = datetime.fromtimestamp(binlogevent.timestamp)
                table = getattr(binlogevent, "table", "")

                if isinstance(binlogevent, DeleteRowsEvent):
                    for row in binlogevent.rows:
                        change = DBChange(
                            timestamp=timestamp.isoformat(),
                            table=table,
                            operation="DELETE",
                            before_values=row["values"],
                            after_values=None,
                            source="binlog"
                        )
                        self._record_change(change)

                elif isinstance(binlogevent, UpdateRowsEvent):
                    for row in binlogevent.rows:
                        change = DBChange(
                            timestamp=timestamp.isoformat(),
                            table=table,
                            operation="UPDATE",
                            before_values=row["before_values"],
                            after_values=row["after_values"],
                            source="binlog"
                        )
                        self._record_change(change)

                elif isinstance(binlogevent, WriteRowsEvent):
                    for row in binlogevent.rows:
                        change = DBChange(
                            timestamp=timestamp.isoformat(),
                            table=table,
                            operation="INSERT",
                            before_values=None,
                            after_values=row["values"],
                            source="binlog"
                        )
                        self._record_change(change)

        except Exception as e:
            if self._running:
                print(f"[Binlog] 监听异常: {e}")

    def _record_change(self, change: DBChange):
        """记录变更"""
        self.changes.append(change)
        # 检查是否匹配待关联的用例
        for case_id, start_time in self._case_timestamps.items():
            change_time = datetime.fromisoformat(change.timestamp).timestamp()
            if change_time >= start_time:
                change.case_id = case_id
                break

        print(f"[Binlog] {change.operation} @ {change.table}: {change.timestamp}")

    def start_case(self, case_id: str):
        """开始记录用例的数据库操作

        Args:
            case_id: 用例ID
        """
        self._case_timestamps[case_id] = time.time()
        print(f"[Binlog] 开始记录用例: {case_id}")

    def end_case(self, case_id: str) -> List[DBChange]:
        """结束记录用例的数据库操作

        Args:
            case_id: 用例ID

        Returns:
            该用例期间的所有数据库变更
        """
        start_time = self._case_timestamps.get(case_id, 0)
        case_changes = []

        # 收集该用例的变更
        for change in self.changes:
            if change.case_id == case_id:
                case_changes.append(change)

        # 清理
        if case_id in self._case_timestamps:
            del self._case_timestamps[case_id]

        print(f"[Binlog] 用例 {case_id} 完成: 捕获 {len(case_changes)} 个变更")
        return case_changes

    def get_changes_since(self, timestamp: float) -> List[DBChange]:
        """获取指定时间戳之后的所有变更

        Args:
            timestamp: Unix 时间戳

        Returns:
            变更列表
        """
        result = []
        for change in self.changes:
            change_time = datetime.fromisoformat(change.timestamp).timestamp()
            if change_time >= timestamp:
                result.append(change)
        return result

    def clear(self):
        """清空变更记录"""
        self.changes.clear()
        self._case_timestamps.clear()


class BinlogTracker:
    """数据库变更追踪器（轻量级方案）

    不依赖 Binlog，通过在测试会话期间记录所有变更。
    适用于无法启用 Binlog 的环境。

    工作原理：
    1. 测试开始前记录所有表的记录数
    2. 测试执行后查询变化的表
    3. 通过主键定位变更的记录
    """

    def __init__(self, db_manager):
        """初始化追踪器

        Args:
            db_manager: 数据库管理器
        """
        self.db_manager = db_manager
        self._table_states: Dict[str, Dict] = {}  # table -> {primary_key, count, sample_ids}

    def snapshot(self, tables: List[str]) -> Dict[str, Dict]:
        """对指定表进行快照

        Args:
            tables: 表名列表

        Returns:
            快照数据
        """
        snapshot = {}
        for table in tables:
            try:
                # 获取主键和样本 - execute_query 返回列表
                sample = self.db_manager.execute_query(f"SELECT * FROM {table} LIMIT 10")
                count_result = self.db_manager.execute_query(f"SELECT COUNT(*) as cnt FROM {table}")

                # 提取主键值
                primary_ids = []
                for row in sample or []:
                    if isinstance(row, dict):
                        row_id = row.get('id') or row.get(f'{table}_id')
                        if row_id:
                            primary_ids.append(row_id)

                # 提取计数
                count = 0
                if count_result and isinstance(count_result, list) and len(count_result) > 0:
                    count = count_result[0].get('cnt', 0) if isinstance(count_result[0], dict) else 0

                snapshot[table] = {
                    'count': count,
                    'sample_ids': primary_ids[:5],  # 保存前5个ID用于对比
                    'timestamp': time.time()
                }
                print(f"[Tracker] 快照表 {table}: {count} 条记录")
            except Exception as e:
                print(f"[Tracker] 快照表 {table} 失败: {e}")

        self._table_states = snapshot
        print(f"[Tracker] 快照完成: {len(snapshot)} 个表")
        for table, state in snapshot.items():
            print(f"[Tracker]   - {table}: {state.get('count', 0)} 条记录, IDs={state.get('sample_ids', [])}")
        return snapshot

    def detect_changes(self, tables: List[str] = None) -> List[DBChange]:
        """检测变更

        Args:
            tables: 关注的表列表（默认使用快照的表）

        Returns:
            变更列表
        """
        changes = []

        target_tables = tables or list(self._table_states.keys())
        print(f"[Tracker] 检测变更: 目标表={target_tables}")
        print(f"[Tracker] 快照状态: {self._table_states}")

        for table in target_tables:
            try:
                # 获取当前状态 - execute_query 返回列表
                current_result = self.db_manager.execute_query(f"SELECT COUNT(*) as cnt FROM {table}")
                current_count = 0
                if current_result and isinstance(current_result, list) and len(current_result) > 0:
                    current_count = current_result[0].get('cnt', 0) if isinstance(current_result[0], dict) else 0

                old_state = self._table_states.get(table, {})
                old_count = old_state.get('count', 0)

                if current_count > old_count:
                    # INSERT 操作
                    old_ids = set(old_state.get('sample_ids', []))
                    new_sample = self.db_manager.execute_query(f"SELECT * FROM {table} ORDER BY id DESC LIMIT 20")

                    # 找出新增的记录
                    for row in new_sample or []:
                        if isinstance(row, dict):
                            row_id = row.get('id') or row.get(f'{table}_id')
                            if row_id and row_id not in old_ids:
                                changes.append(DBChange(
                                    timestamp=datetime.now().isoformat(),
                                    table=table,
                                    operation="INSERT",
                                    before_values=None,
                                    after_values=row,
                                    source="tracker"
                                ))
                                print(f"[Tracker] 检测到INSERT: 表{table}, ID={row_id}")
                                break  # 简化：只记录一条

                elif current_count < old_count:
                    # DELETE 操作 - 通过快照的ID检测
                    old_ids = set(old_state.get('sample_ids', []))
                    for old_id in old_ids:
                        check = self.db_manager.execute_query(
                            f"SELECT * FROM {table} WHERE id = %s", (old_id,)
                        )
                        # check 返回列表
                        if not check or (isinstance(check, list) and len(check) == 0):
                            changes.append(DBChange(
                                timestamp=datetime.now().isoformat(),
                                table=table,
                                operation="DELETE",
                                before_values={'id': old_id},
                                after_values=None,
                                source="tracker"
                            ))
                            print(f"[Tracker] 检测到DELETE: 表{table}, ID={old_id}")
                            break  # 简化：只记录一条

                else:
                    # 数量相同，检查是否有 UPDATE
                    if old_state.get('sample_ids'):
                        for sample_id in old_state['sample_ids'][:3]:
                            old_row = self._find_row_in_snapshot(table, sample_id)
                            if old_row:
                                current_result = self.db_manager.execute_query(
                                    f"SELECT * FROM {table} WHERE id = %s", (sample_id,)
                                )
                                # current_result 返回列表
                                current_row = current_result[0] if current_result and len(current_result) > 0 else None
                                if current_row and old_row != current_row:
                                    changes.append(DBChange(
                                        timestamp=datetime.now().isoformat(),
                                        table=table,
                                        operation="UPDATE",
                                        before_values=old_row,
                                        after_values=current_row,
                                        source="tracker"
                                    ))
                                    print(f"[Tracker] 检测到UPDATE: 表{table}, ID={sample_id}")
                                    break  # 简化：只记录一条

            except Exception as e:
                print(f"[Tracker] 检测表 {table} 变更失败: {e}")

        return changes

    def _find_row_in_snapshot(self, table: str, row_id) -> Optional[Dict]:
        """在快照中查找记录"""
        # 这里简化处理，实际应该保存完整的快照数据
        return None

    def get_change_summary(self, changes: List[DBChange]) -> Dict[str, Any]:
        """生成变更摘要

        Args:
            changes: 变更列表

        Returns:
            变更摘要
        """
        if not changes:
            return {
                'operation': 'unknown',
                'change_type': 'no_change',
                'tables': [],
                'summary': '未检测到数据库变更'
            }

        # 统计各类操作
        ops = {}
        tables = set()
        for change in changes:
            op = change.operation.lower()
            ops[op] = ops.get(op, 0) + 1
            tables.add(change.table)

        # 确定变化类型
        if 'insert' in ops and 'delete' not in ops and 'update' not in ops:
            change_type = 'insert'
        elif 'delete' in ops and 'insert' not in ops and 'update' not in ops:
            change_type = 'delete'
        elif 'update' in ops:
            change_type = 'update'
        else:
            change_type = 'complex'

        # 合并为一个操作类型
        if len(ops) == 1:
            operation = list(ops.keys())[0]
        else:
            operation = 'mixed'

        return {
            'operation': operation,
            'change_type': change_type,
            'tables': list(tables),
            'summary': f"{operation.upper()} {sum(ops.values())} 条记录",
            'details': [
                {
                    'table': c.table,
                    'operation': c.operation,
                    'before': _convert_datetime_dict(c.before_values) if c.before_values else None,
                    'after': _convert_datetime_dict(c.after_values) if c.after_values else None
                }
                for c in changes[:10]  # 只保留前10条
            ]
        }


def create_binlog_tracker(config: Dict, db_manager) -> BinlogTracker:
    """创建数据库变更追踪器

    Args:
        config: 配置字典
        db_manager: 数据库管理器

    Returns:
        追踪器实例
    """
    return BinlogTracker(db_manager)
