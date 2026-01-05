# 接口测试框架重构 - 执行指南

## 新架构流程

```
api_documents/
    ↓
第一次 LLM 会话 → cleaned_data/接口.json (包含 test_prompt_entries)
    ↓
第二次 LLM 会话 (每接口一个会话):
  生成用例 → 本地执行 → 断言 → 逐条写入 test_results/
    ↓
报告生成
```

## 实施步骤

### 步骤 1: 创建数据库验证模块
**文件**: `src/nodes/db_validator.py`

```python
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

        sql = f"SELECT * FROM {table} WHERE {verify_field} = '{verify_value}'"
        return self.query(sql)

    def after_request(self, test_case: Dict) -> Optional[Dict]:
        """执行后查询"""
        db_check = test_case.get('database_check', {})
        if not db_check.get('enabled'):
            return None

        table = db_check.get('table', '')
        verify_field = db_check.get('verify_field', '')
        verify_value = db_check.get('verify_value', '')

        sql = f"SELECT * FROM {table} WHERE {verify_field} = '{verify_value}'"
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
```

### 步骤 2: 修改数据清洗器
**文件**: `src/nodes/data_cleaner.py`

关键修改：
- 读取接口文档后，调用 LLM 生成多个 `test_prompt_entries`
- 每个条目包含测试场景描述和数据库验证要求
- 输出格式包含 `interface` + `test_prompt_entries`

### 步骤 3: 创建用例处理器
**文件**: `src/nodes/test_case_processor.py` (新增)

```python
"""
用例处理器

功能:
- 逐接口处理
- 同一 LLM 会话内: 生成用例 → 执行 → 断言
- 逐条写入 test_results/
"""

import json
from datetime import datetime
from pathlib import Path
from typing import Dict, Any, List

from src.llm_client import LLMClient
from src.nodes.http_executor import HTTPExecutor
from src.nodes.db_validator import DBValidator


class TestCaseProcessor:
    def __init__(self, config: Dict[str, Any], llm_client: LLMClient) -> None:
        self.config = config
        self.llm_client = llm_client
        self.http_executor = HTTPExecutor(config)
        self.db_validator = DBValidator(config)
        self.results_dir = Path("test_results")
        self.results_dir.mkdir(parents=True, exist_ok=True)

    def process_interface(self, interface_data: Dict, interface_name: str) -> List[Dict]:
        """处理单个接口的所有测试用例"""
        prompt_entries = interface_data.get('test_prompt_entries', [])
        results = []

        # 开启新的 LLM 会话
        session = self.llm_client.new_session()

        for i, entry in enumerate(prompt_entries):
            # 1. LLM 生成测试用例
            test_case = self._generate_case(session, entry)

            if not test_case:
                print(f"  用例生成失败: {entry.get('type', 'unknown')}")
                continue

            # 2. 数据库执行前查询
            before_state = None
            if test_case.get('database_check', {}).get('enabled'):
                before_state = self.db_validator.before_request(test_case)

            # 3. 本地执行 HTTP 请求
            http_result = self.http_executor.execute(test_case['request'])

            # 4. 数据库执行后查询
            after_state = None
            if test_case.get('database_check', {}).get('enabled'):
                after_state = self.db_validator.after_request(test_case)

            # 5. 数据库对比
            db_validation = {}
            if test_case.get('database_check', {}).get('enabled'):
                db_validation = self.db_validator.compare(
                    before_state, after_state, test_case
                )

            # 6. LLM 断言 (同一会话)
            assertion = self._assert(session, test_case, http_result, db_validation)

            # 7. 构建结果
            result = self._build_result(
                test_case, http_result, db_validation, assertion
            )

            # 8. 逐条写入
            self._append_result(result, interface_name)
            results.append(result)

            print(f"  [{i+1}/{len(prompt_entries)}] {test_case.get('title', 'unknown')}: "
                  f"{'✓' if assertion.get('passed') else '✗'}")

        # 关闭数据库连接
        self.db_validator.close()

        return results

    def _generate_case(self, session, entry: Dict) -> Dict:
        """LLM 生成测试用例"""
        prompt = entry.get('prompt', '')
        case_type = entry.get('type', '')

        system_prompt = self.config.get('prompts', {}).get(
            'test_prompt',
            "根据测试场景生成测试用例JSON"
        )

        result = session.chat(system_prompt, prompt, "返回测试用例JSON")
        return self._parse_case(result)

    def _assert(self, session, test_case: Dict, http_result: Dict, db_validation: Dict) -> Dict:
        """LLM 断言"""
        prompt = f"""
测试用例: {json.dumps(test_case, ensure_ascii=False)}
HTTP响应: {json.dumps(http_result, ensure_ascii=False)}
数据库验证: {json.dumps(db_validation, ensure_ascii=False)}

请判断测试是否通过，只返回JSON:
{{"passed": true/false, "reason": "说明", "actual_result": "摘要"}}
"""

        result = session.chat(
            self.config.get('prompts', {}).get('analyze_prompt', '根据结果判断是否通过'),
            prompt,
            "返回断言结果JSON"
        )
        return self._parse_assertion(result)

    def _parse_case(self, content: str) -> Dict:
        """解析用例"""
        try:
            return json.loads(content)
        except:
            return {}

    def _parse_assertion(self, content: str) -> Dict:
        """解析断言结果"""
        try:
            return json.loads(content)
        except:
            return {"passed": False, "reason": "解析失败", "actual_result": content}

    def _build_result(self, test_case: Dict, http_result: Dict, db_validation: Dict, assertion: Dict) -> Dict:
        """构建结果对象"""
        return {
            "case_id": test_case.get('case_id', ''),
            "title": test_case.get('title', ''),
            "category": test_case.get('category', ''),
            "interface": test_case.get('interface_summary', ''),
            "request": test_case.get('request', {}),
            "http_result": http_result,
            "database_check": {
                **test_case.get('database_check', {}),
                "before_state": db_validation.get('before_state'),
                "after_state": db_validation.get('after_state'),
                "comparison": db_validation.get('comparison', {})
            },
            "assertion": assertion,
            "executed_at": datetime.utcnow().isoformat() + 'Z'
        }

    def _append_result(self, result: Dict, interface_name: str):
        """追加结果到文件"""
        output_file = self.results_dir / f"results_{interface_name}.json"
        existing = []

        if output_file.exists():
            with open(output_file, 'r', encoding='utf-8') as f:
                try:
                    existing = json.load(f)
                except:
                    existing = []

        existing.append(result)

        with open(output_file, 'w', encoding='utf-8') as f:
            json.dump(existing, f, ensure_ascii=False, indent=2)
```

### 步骤 4: 修改数据清洗器
**文件**: `src/nodes/data_cleaner.py`

修改 `run()` 方法，添加 `test_prompt_entries` 生成逻辑：

```python
def run(self):
    # 读取接口文档
    documents = self._load_documents()

    # 清理输出目录
    Path("cleaned_data").mkdir(exist_ok=True)

    for doc in documents:
        # 提取接口信息
        interface_info = self._extract_interface(doc)

        # 生成测试提示词条目
        prompt_entries = self._generate_prompt_entries(interface_info)

        # 保存
        output_data = {
            "interface": interface_info,
            "test_prompt_entries": prompt_entries
        }

        filename = self._get_filename(interface_info)
        self._save(output_data, filename)

    return cleaned_data
```

### 步骤 5: 精简配置文件
**文件**: `config.yaml`

删除:
- `test.retry.*`
- `test.quality_threshold`
- `test.case_quality_threshold`
- `test.implicit_status_codes`
- `database.pool_size`
- `database.pool_recycle`
- `scheduler` 整个配置段

### 步骤 6: 删除无用文件
```bash
rm src/entry_validator.py
rm src/nodes/quality_gate.py
rm -rf scheduler/
```

### 步骤 7: 更新 main.py
简化入口逻辑，只保留:
- `api_documents` 入口 (完整流程)
- `cleaned_data` 入口 (从清洗数据开始)

## 运行命令

```bash
# 完整流程
python main.py --entry api_documents

# 从清洗数据开始
python main.py --entry cleaned_data --input cleaned_data/接口.json
```

## 输出文件

| 目录 | 文件 | 说明 |
|-----|------|-----|
| `cleaned_data/` | `接口.json` | 包含 `interface` + `test_prompt_entries` |
| `test_results/` | `results_接口.json` | 逐条追加测试结果 |
| `test_reports/` | `report_xxx.html` | HTML 报告 |
