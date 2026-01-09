"""
数据库管理器模块

提供数据库连接池管理和事务控制功能，支持 MySQL、PostgreSQL、SQLite。
支持连接池模式，用于并行测试执行时的数据隔离。
"""

import logging
from contextlib import contextmanager
from typing import Any, Dict, Generator, List, Optional, Tuple

logger = logging.getLogger(__name__)


class DBManager:
    """数据库事务管理器

    负责数据库连接管理、事务控制和SQL执行。
    支持连接池模式，用于并行测试执行时的数据隔离。

    Attributes:
        config: 数据库配置字典
        db_type: 数据库类型
        _connection: 当前数据库连接（单连接模式）
        _pool: 连接池（连接池模式）
        _in_transaction: 是否在事务中
    """

    def __init__(self, config: Dict[str, Any]) -> None:
        """初始化数据库管理器

        Args:
            config: 数据库配置字典，包含 type, host, port, username, password, database 等
        """
        self.config = config
        self.db_type = config.get('type', 'mysql').lower()
        self._connection = None
        self._pool = None
        self._in_transaction = False
        self._pool_enabled = config.get('pool_enabled', False)

        # 如果启用连接池，初始化连接池
        if self._pool_enabled and self._pool is None:
            self._init_pool()

    def _init_pool(self) -> None:
        """初始化数据库连接池

        使用 DBUtils.PooledDB 实现连接池，支持并行测试执行时的数据隔离。
        每个用例从池中获取独立连接，用完后归还连接池。
        """
        try:
            import pymysql
            from dbutils.pooled_db import PooledDB

            pool_config = {
                'creator': pymysql,
                'maxconnections': self.config.get('pool_max', 10),
                'mincached': self.config.get('pool_min', 2),
                'maxcached': self.config.get('pool_max_cached', 5),
                'blocking': True,  # 等待可用连接
                'host': self.config.get('host', 'localhost'),
                'port': self.config.get('port', 3306),
                'user': self.config.get('username', 'root'),
                'password': self.config.get('password', ''),
                'database': self.config.get('database', ''),
                'charset': self.config.get('charset', 'utf8mb4'),
            }
            self._pool = PooledDB(**pool_config)
            logger.info("MySQL 连接池初始化成功")
        except ImportError:
            logger.warning("DBUtils 未安装，连接池功能不可用。请运行: pip install dbutils")
            self._pool_enabled = False
        except Exception as e:
            logger.error(f"连接池初始化失败: {e}")
            self._pool_enabled = False

    def get_connection(self):
        """从连接池获取数据库连接

        Returns:
            数据库连接对象

        Usage:
            conn = db_manager.get_connection()
            try:
                with conn.cursor() as cursor:
                    cursor.execute("SELECT ...")
            finally:
                conn.close()  # 归还连接池
        """
        if self._pool_enabled and self._pool:
            return self._pool.connection()
        elif self._connection:
            return self._connection
        else:
            # 降级到单连接模式
            self.connect()
            return self._connection

    def connect(self) -> bool:
        """建立数据库连接

        Returns:
            连接是否成功
        """
        if self.db_type == 'mysql':
            return self._connect_mysql()
        elif self.db_type == 'postgresql':
            return self._connect_postgresql()
        elif self.db_type == 'sqlite':
            return self._connect_sqlite()
        else:
            logger.error(f"不支持的数据库类型: {self.db_type}")
            return False

    def _connect_mysql(self) -> bool:
        """建立 MySQL 连接"""
        try:
            import pymysql
            self._connection = pymysql.connect(
                host=self.config.get('host', 'localhost'),
                port=self.config.get('port', 3306),
                user=self.config.get('username', 'root'),
                password=self.config.get('password', ''),
                database=self.config.get('database', ''),
                charset=self.config.get('charset', 'utf8mb4'),
                autocommit=False,
                cursorclass=pymysql.cursors.DictCursor
            )
            logger.info("MySQL 连接成功")
            return True
        except ImportError:
            # 尝试使用 mysql-connector-python
            try:
                import mysql.connector
                self._connection = mysql.connector.connect(
                    host=self.config.get('host', 'localhost'),
                    port=self.config.get('port', 3306),
                    user=self.config.get('username', 'root'),
                    password=self.config.get('password', ''),
                    database=self.config.get('database', ''),
                    charset=self.config.get('charset', 'utf8mb4')
                )
                self._connection.autocommit = False
                logger.info("MySQL (connector) 连接成功")
                return True
            except ImportError:
                logger.error("未安装 MySQL 驱动，请运行: pip install pymysql 或 pip install mysql-connector-python")
                return False
        except Exception as e:
            logger.error(f"MySQL 连接失败: {e}")
            return False

    def _connect_postgresql(self) -> bool:
        """建立 PostgreSQL 连接"""
        try:
            import psycopg2
            from psycopg2.extras import RealDictCursor
            self._connection = psycopg2.connect(
                host=self.config.get('host', 'localhost'),
                port=self.config.get('port', 5432),
                user=self.config.get('username', 'postgres'),
                password=self.config.get('password', ''),
                database=self.config.get('database', '')
            )
            self._connection.autocommit = False
            logger.info("PostgreSQL 连接成功")
            return True
        except ImportError:
            logger.error("未安装 PostgreSQL 驱动，请运行: pip install psycopg2-binary")
            return False
        except Exception as e:
            logger.error(f"PostgreSQL 连接失败: {e}")
            return False

    def _connect_sqlite(self) -> bool:
        """建立 SQLite 连接"""
        try:
            import sqlite3
            db_path = self.config.get('database', ':memory:')
            self._connection = sqlite3.connect(db_path)
            self._connection.isolation_level = None  # 手动管理事务
            logger.info(f"SQLite 连接成功: {db_path}")
            return True
        except Exception as e:
            logger.error(f"SQLite 连接失败: {e}")
            return False

    def begin_transaction(self) -> bool:
        """开启事务

        Returns:
            是否成功开启事务
        """
        if not self._connection:
            if not self.connect():
                return False

        if self._in_transaction:
            logger.warning("事务已在进行中，忽略重复开启")
            return True

        try:
            if self.db_type == 'sqlite':
                self._connection.execute("BEGIN TRANSACTION")
            else:
                self._connection.begin()
            self._in_transaction = True
            logger.debug("事务已开启")
            return True
        except Exception as e:
            logger.error(f"开启事务失败: {e}")
            return False

    def commit(self) -> bool:
        """提交事务

        Returns:
            是否成功提交
        """
        if not self._connection or not self._in_transaction:
            return False

        try:
            if self.db_type == 'sqlite':
                self._connection.execute("COMMIT")
            else:
                self._connection.commit()
            self._in_transaction = False
            logger.debug("事务已提交")
            return True
        except Exception as e:
            logger.error(f"提交事务失败: {e}")
            return False

    def rollback(self) -> bool:
        """回滚事务

        Returns:
            是否成功回滚
        """
        if not self._connection or not self._in_transaction:
            return False

        try:
            if self.db_type == 'sqlite':
                self._connection.execute("ROLLBACK")
            else:
                self._connection.rollback()
            self._in_transaction = False
            logger.debug("事务已回滚")
            return True
        except Exception as e:
            logger.error(f"回滚事务失败: {e}")
            return False

    def close(self) -> None:
        """关闭数据库连接"""
        if self._connection:
            try:
                if self._in_transaction:
                    self.rollback()
                self._connection.close()
                logger.info("数据库连接已关闭")
            except Exception as e:
                logger.error(f"关闭连接失败: {e}")
            finally:
                self._connection = None

    @contextmanager
    def transaction(self) -> Generator['DBManager', None, None]:
        """事务上下文管理器

        Usage:
            with db_manager.transaction():
                db_manager.execute("UPDATE ...")
                db_manager.execute("DELETE ...")
            # 自动提交或回滚
        """
        self.begin_transaction()
        try:
            yield self
            self.commit()
        except Exception as e:
            self.rollback()
            raise

    def execute_query(
        self, sql: str, params: Optional[Tuple] = None
    ) -> List[Dict[str, Any]]:
        """执行查询SQL

        Args:
            sql: SQL 语句
            params: 参数元组

        Returns:
            查询结果列表
        """
        if not self._connection:
            if not self.connect():
                return []

        try:
            with self._connection.cursor() as cursor:
                if params:
                    cursor.execute(sql, params)
                else:
                    cursor.execute(sql)
                return cursor.fetchall()
        except Exception as e:
            logger.error(f"查询失败: {e}\nSQL: {sql}")
            return []

    def execute_update(
        self, sql: str, params: Optional[Tuple] = None
    ) -> int:
        """执行更新SQL（INSERT/UPDATE/DELETE）

        Args:
            sql: SQL 语句
            params: 参数元组

        Returns:
            受影响的行数
        """
        if not self._connection:
            if not self.connect():
                return 0

        try:
            with self._connection.cursor() as cursor:
                if params:
                    cursor.execute(sql, params)
                else:
                    cursor.execute(sql)
                self._connection.commit()
                return cursor.rowcount
        except Exception as e:
            logger.error(f"更新失败: {e}\nSQL: {sql}")
            self._connection.rollback()
            return 0

    def execute_insert(
        self, sql: str, params: Optional[Tuple] = None
    ) -> Optional[int]:
        """执行插入SQL，返回自增ID

        Args:
            sql: SQL 语句
            params: 参数元组

        Returns:
            插入的自增ID，失败返回 None
        """
        if not self._connection:
            if not self.connect():
                return None

        try:
            with self._connection.cursor() as cursor:
                if params:
                    cursor.execute(sql, params)
                else:
                    cursor.execute(sql)
                self._connection.commit()
                return cursor.lastrowid
        except Exception as e:
            logger.error(f"插入失败: {e}\nSQL: {sql}")
            self._connection.rollback()
            return None

    def is_connected(self) -> bool:
        """检查连接是否有效"""
        if not self._connection:
            return False
        try:
            if self.db_type == 'mysql':
                self._connection.ping(reconnect=True)
            elif self.db_type == 'postgresql':
                with self._connection.cursor() as cursor:
                    cursor.execute("SELECT 1")
            return True
        except Exception:
            return False

    @property
    def in_transaction(self) -> bool:
        """是否在事务中"""
        return self._in_transaction
