---
name: 测试执行引擎
status: in-progress
created: 2025-12-25T17:55:38Z
updated: 2025-12-26T08:21:09Z
github: "https://github.com/qianmai-healthy/Interface-test-script/issues/10"
depends_on: ["009"]
parallel: false
deprecated: false
documentation:
  analysis: .claude/epics/api-test-framework/issues/10/analysis.md
  progress: .claude/epics/api-test-framework/issues/10/progress.md
  tests: tests/nodes/
---

# 测试执行引擎

## 功能特性

实现测试执行引擎，使用真实 HTTP 请求执行测试用例，并调用 LLM 分析响应结果。

### 核心功能
- 读取 combined.json 中的测试用例
- 发起真实 HTTP 请求
- 使用配置的认证 Token
- 调用 LLM 分析响应是否符合预期
- 生成测试结果文件

### 用户价值
用户获得真实接口测试结果，不仅验证 HTTP 响应，还通过 LLM 智能分析响应内容的正确性。

## 技术详情

### 实现计划

**Phase 1: HTTP 请求执行器**
1. 实现 HTTP 请求构建
2. 实现请求发送
3. 实现响应记录

**Phase 2: LLM 响应分析**
1. 实现 LLM 分析提示词
2. 实现结果判断
3. 实现失败原因分析

**Phase 3: 结果汇总**
1. 汇总测试结果
2. 生成 results.json
3. 计算通过率

### 后端实现

#### HTTP 请求执行器 (http_executor.py)

```python
import requests
import time
from typing import Dict, Any, Tuple, Optional
from datetime import datetime


class HTTPExecutor:
    """HTTP 请求执行器"""

    def __init__(self, config):
        self.config = config
        self.auth_config = config.get('auth', {})
        self.default_token = self.auth_config.get('default_token', '')
        self.token_header = self.auth_config.get('token_header', 'Authorization')
        self.token_prefix = self.auth_config.get('token_prefix', 'Bearer ')

    def execute_request(self, test_step: Dict[str, Any],
                        base_url: str = "") -> Dict[str, Any]:
        """
        执行单个 HTTP 请求

        Args:
            test_step: 测试步骤
            base_url: 基础 URL（可选）

        Returns:
            执行结果
        """
        # 解析测试步骤中的 HTTP 请求信息
        action = test_step.get('action', '')

        # 从 action 中提取 HTTP 信息
        # 格式: "发送HTTP请求: GET /api/xxx Body: {...}"
        method, url, headers, body = self._parse_action(action)

        # 构建完整 URL
        if base_url and not url.startswith('http'):
            url = base_url.rstrip('/') + url

        # 构建请求头
        request_headers = self._build_headers(headers)

        # 发送请求
        start_time = time.time()
        try:
            response = self._send_request(method, url, request_headers, body)
            duration_ms = int((time.time() - start_time) * 1000)

            return {
                'success': True,
                'status_code': response.status_code,
                'headers': dict(response.headers),
                'body': response.text,
                'duration_ms': duration_ms,
                'error': None,
            }
        except requests.exceptions.Timeout:
            return {
                'success': False,
                'status_code': None,
                'headers': None,
                'body': None,
                'duration_ms': int((time.time() - start_time) * 1000),
                'error': 'Request timeout',
            }
        except requests.exceptions.ConnectionError as e:
            return {
                'success': False,
                'status_code': None,
                'headers': None,
                'body': None,
                'duration_ms': int((time.time() - start_time) * 1000),
                'error': f'Connection error: {str(e)}',
            }
        except Exception as e:
            return {
                'success': False,
                'status_code': None,
                'headers': None,
                'body': None,
                'duration_ms': int((time.time() - start_time) * 1000),
                'error': str(e),
            }

    def _parse_action(self, action: str) -> Tuple[str, str, Dict, Any]:
        """解析 action 中的 HTTP 请求信息"""
        # 默认值
        method = "GET"
        url = ""
        headers = {}
        body = None

        # 解析方法
        for m in ['GET', 'POST', 'PUT', 'DELETE', 'PATCH']:
            if action.upper().startswith(m):
                method = m
                break

        # 解析 URL
        url_pattern = r'(?:POST|GET|PUT|DELETE|PATCH)\s+(/[^\s]*)'
        import re
        url_match = re.search(url_pattern, action)
        if url_match:
            url = url_match.group(1)

        # 解析 Headers 和 Body
        if 'Headers:' in action:
            # 简化处理，实际应该更复杂
            pass

        if 'Body:' in action:
            body_match = re.search(r'Body:\s*(\{.*\})', action)
            if body_match:
                import json
                try:
                    body = json.loads(body_match.group(1))
                except:
                    pass

        return method, url, headers, body

    def _build_headers(self, custom_headers: Dict) -> Dict:
        """构建请求头"""
        headers = {
            'Content-Type': 'application/json',
            'Accept': 'application/json',
        }

        # 添加认证 Token
        if self.default_token:
            headers[self.token_header] = f"{self.token_prefix}{self.default_token}"

        # 合并自定义 Header
        headers.update(custom_headers)

        return headers

    def _send_request(self, method: str, url: str,
                      headers: Dict, body: Any) -> requests.Response:
        """发送 HTTP 请求"""
        if method == 'GET':
            return requests.get(url, headers=headers, timeout=30)
        elif method == 'POST':
            return requests.post(url, headers=headers, json=body, timeout=30)
        elif method == 'PUT':
            return requests.put(url, headers=headers, json=body, timeout=30)
        elif method == 'DELETE':
            return requests.delete(url, headers=headers, timeout=30)
        elif method == 'PATCH':
            return requests.patch(url, headers=headers, json=body, timeout=30)
        else:
            raise ValueError(f"不支持的 HTTP 方法: {method}")
```

#### LLM 响应分析器 (response_analyzer.py)

```python
from typing import Dict, Any
from llm_client import LLMClient


class ResponseAnalyzer:
    """LLM 响应分析器"""

    SYSTEM_PROMPT = """你是一个测试结果分析专家，请根据以下测试执行结果，判断测试是否通过。

测试用例信息：
- 用例ID：{case_id}
- 预期结果：{expected_result}
- 预期状态码：{expected_status_code}

实际执行结果：
- 实际状态码：{actual_status_code}
- 实际响应：{actual_response}
- 执行时长：{duration}ms

请判断测试是否通过：
1. 状态码是否匹配
2. 响应体是否包含预期内容或符合预期格式
3. 响应时间是否在合理范围内（< 5s）

请返回JSON格式：
{
  "passed": true/false,
  "reason": "通过/失败的原因说明",
  "actual_result": "实际响应摘要"
}
"""

    def __init__(self, config):
        self.config = config
        self.llm_client = LLMClient(config)

    def analyze(self, case_info: Dict[str, Any],
                execution_result: Dict[str, Any]) -> Dict[str, Any]:
        """
        分析测试执行结果

        Args:
            case_info: 测试用例信息
            execution_result: 执行结果

        Returns:
            分析结果
        """
        # 提取信息
        case_id = case_info.get('case_id', 'Unknown')
        expected_result = case_info.get('expected_result', '')
        actual_status = execution_result.get('status_code')
        actual_response = execution_result.get('body', '')
        duration = execution_result.get('duration_ms', 0)

        # 如果执行失败，直接返回失败
        if not execution_result.get('success', False):
            return {
                'passed': False,
                'reason': f"执行失败: {execution_result.get('error', 'Unknown error')}",
                'actual_result': f"状态码: {actual_status}, 响应: {actual_response[:200] if actual_response else 'N/A'}"
            }

        # 构建提示词
        user_prompt = self.SYSTEM_PROMPT.format(
            case_id=case_id,
            expected_result=expected_result,
            expected_status_code=case_info.get('expected_status_code', '200'),
            actual_status_code=actual_status,
            actual_response=actual_response[:2000],  # 限制长度
            duration=duration,
        )

        # 调用 LLM 分析
        try:
            result = self.llm_client.structured_output(
                self.SYSTEM_PROMPT,
                user_prompt,
                "包含通过/失败判断和原因的JSON"
            )
            return result
        except Exception as e:
            # LLM 调用失败时回退到简单判断
            return self._simple_analysis(actual_status, expected_result, duration)

    def _simple_analysis(self, actual_status: int,
                         expected_result: str, duration: int) -> Dict[str, Any]:
        """简单分析（LLM 失败时的回退）"""
        # 简单判断状态码
        passed = actual_status is not None and actual_status < 500
        reason = "状态码正常" if passed else f"状态码异常: {actual_status}"

        return {
            'passed': passed,
            'reason': reason,
            'actual_result': f"状态码: {actual_status}, 耗时: {duration}ms"
        }
```

#### 测试执行节点 (test_executor.py)

```python
import json
from typing import Dict, Any, List
from datetime import datetime
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed


class TestExecutor:
    """测试执行节点"""

    def __init__(self, config):
        self.config = config
        self.http_executor = HTTPExecutor(config)
        self.response_analyzer = ResponseAnalyzer(config)
        self.results_dir = Path("test_results")
        self.timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    def run(self, combined_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        执行测试用例

        Args:
            combined_data: 合并后的测试用例数据

        Returns:
            测试结果
        """
        print("开始测试执行...")

        self.results_dir.mkdir(parents=True, exist_ok=True)

        test_cases = combined_data.get('test_cases', [])
        if not test_cases:
            print("警告: 测试用例为空")
            return {'results': [], 'summary': {'total': 0, 'passed': 0, 'failed': 0}}

        results = []
        passed_count = 0
        failed_count = 0

        # 并行执行测试（限制并发数）
        with ThreadPoolExecutor(max_workers=5) as executor:
            futures = {
                executor.submit(self._execute_case, case): case
                for case in test_cases
            }

            for future in as_completed(futures):
                case = futures[future]
                try:
                    result = future.result()
                    results.append(result)

                    if result['passed']:
                        passed_count += 1
                    else:
                        failed_count += 1

                    print(f"  [{'✓' if result['passed'] else '✗'}] {result['case_id']}")
                except Exception as e:
                    print(f"  [✗] {case.get('case_id', 'Unknown')} - 执行异常: {e}")
                    failed_count += 1

        # 生成结果摘要
        summary = {
            'total': len(test_cases),
            'passed': passed_count,
            'failed': failed_count,
            'pass_rate': round(passed_count / len(test_cases) * 100, 2) if test_cases else 0,
            'duration_ms': 0,  # 可以添加总耗时
        }

        # 组装结果
        output_data = {
            'results': results,
            'summary': summary,
            'generated_at': datetime.utcnow().isoformat(),
            'test_cases_file': 'combined.json',
        }

        # 保存结果
        self._save_results(output_data)

        print(f"\n测试执行完成:")
        print(f"  总数: {summary['total']}")
        print(f"  通过: {summary['passed']}")
        print(f"  失败: {summary['failed']}")
        print(f"  通过率: {summary['pass_rate']}%")

        return output_data

    def _execute_case(self, test_case: Dict[str, Any]) -> Dict[str, Any]:
        """执行单个测试用例"""
        case_id = test_case.get('case_id', 'Unknown')
        test_steps = test_case.get('test_steps', [])

        step_results = []
        all_passed = True
        first_failure_reason = None

        for step in test_steps:
            # 执行 HTTP 请求
            execution_result = self.http_executor.execute_request(step)

            # 调用 LLM 分析响应
            if execution_result.get('success'):
                analysis = self.response_analyzer.analyze(test_case, execution_result)
            else:
                analysis = {
                    'passed': False,
                    'reason': execution_result.get('error', 'Unknown error'),
                    'actual_result': '',
                }

            step_result = {
                'step': step.get('step'),
                'execution': execution_result,
                'analysis': analysis,
            }
            step_results.append(step_result)

            if not analysis.get('passed', False):
                all_passed = False
                if first_failure_reason is None:
                    first_failure_reason = analysis.get('reason', '')

        return {
            'case_id': case_id,
            'title': test_case.get('title', ''),
            'passed': all_passed,
            'failure_reason': first_failure_reason,
            'step_results': step_results,
            'executed_at': datetime.utcnow().isoformat(),
        }

    def _save_results(self, output_data: Dict[str, Any]):
        """保存测试结果"""
        output_file = self.results_dir / f"results_{self.timestamp}.json"

        with open(output_file, 'w', encoding='utf-8') as f:
            json.dump(output_data, f, ensure_ascii=False, indent=2)

        # 同时保存为 latest.json
        latest_file = self.results_dir / "results.json"
        with open(latest_file, 'w', encoding='utf-8') as f:
            json.dump(output_data, f, ensure_ascii=False, indent=2)

        print(f"测试结果已保存: {output_file}")
```

### 测试策略

#### 单元测试
- 测试 HTTP 请求构建
- 测试 HTTP 请求发送
- 测试 LLM 响应分析
- 测试结果汇总

#### 集成测试
- 测试完整测试执行流程
- 测试并发执行
- 测试结果文件格式

## Task Metadata

- **File**: `nodes/http_executor.py`, `nodes/response_analyzer.py`, `nodes/test_executor.py`
- **Purpose**: 实现测试执行引擎，使用真实 HTTP 请求执行测试用例并调用 LLM 分析响应
- **Leverage**: config_loader.py 配置加载、auth_config 认证配置
- **Requirements**: PRD 4.8 测试执行节点、验收标准 6.1

**Prompt**:
```
Role: Python 后端开发工程师
Task: 实现测试执行引擎，包含 HTTP 请求执行器、LLM 响应分析器和测试执行节点
Restrictions:
  - HTTPExecutor 使用 requests 库发起真实请求
  - 支持 GET/POST/PUT/DELETE/PATCH 方法
  - 使用 config 中的 auth 配置添加认证 Token
  - ResponseAnalyzer 调用 LLM 分析响应是否符合预期
  - 使用 ThreadPoolExecutor(max_workers=5) 并行执行用例
  - 输出到 test_results/results.json
Success:
  - HTTPExecutor 能正确发起请求并记录状态码、时长、响应体
  - ResponseAnalyzer 调用 LLM 判断测试是否通过
  - TestExecutor 并行执行所有用例并汇总结果
  - 结果包含通过率统计和每个用例的详细执行信息
```

## 依赖关系

### 外部依赖
- requests: HTTP 客户端
- openai: LLM 调用
- concurrent.futures: 并行执行

### 任务依赖
- 依赖 #009 用例去重合并完成

## 工作量估算

- **Size**: XL
- **Hours**: 12-16 小时
- **Risk**: High

## 验收标准

### 功能验收
- [ ] 能读取 combined.json 中的测试用例
- [ ] 能发起真实 HTTP 请求（GET/POST/PUT/DELETE/PATCH）
- [ ] 能使用配置的认证 Token
- [ ] 能记录实际响应（状态码、时长、响应体）
- [ ] 能调用 LLM 分析响应是否符合预期
- [ ] 能生成 test_results/results.json

### 质量验收
- [ ] HTTP 请求信息完整正确
- [ ] LLM 分析结果准确
- [ ] 测试结果包含详细步骤信息

### 完成定义
- [ ] 代码已提交
- [ ] 单元测试通过
- [ ] 集成测试通过
- [ ] 能正确执行示例测试用例
