---
name: 配置文件实现
status: closed
created: 2025-12-25T17:55:38Z
updated: 2025-12-25T12:05:43Z
github: "https://github.com/qianmai-healthy/Interface-test-script/issues/2"
depends_on: ["001"]
parallel: true
deprecated: false
documentation:
  analysis: .claude/epics/api-test-framework/issues/#2/analysis.md
  progress: .claude/epics/api-test-framework/issues/#2/progress.md
  tests: tests/test_config_loader.py
---

# 配置文件实现 (config.yaml)

## 功能特性

实现智能接口测试框架的配置文件，支持大模型、认证和测试参数配置。

### 核心功能
- 大模型提供商配置 (MiniMax/OpenAI/Claude)
- 模型名称和 API Key 配置
- API 认证令牌配置
- 测试参数和质量门禁阈值配置

### 用户价值
用户可以通过配置文件灵活配置框架行为，无需修改代码即可切换大模型或调整参数。

## 用户操作流程

1. 用户编辑 `config.yaml` 文件
2. 设置大模型 provider、model、api_key
3. 设置认证 token
4. 设置测试重试和质量门禁参数
5. 框架加载配置并应用

## 技术详情

### 实现计划

**Phase 1: 配置加载器**
1. 创建配置加载模块
2. 实现 YAML 解析
3. 支持环境变量替换

**Phase 2: 配置验证**
1. 验证必填字段
2. 验证配置有效性
3. 提供默认配置

**Phase 3: 配置使用**
1. 提供配置访问接口
2. 支持配置热重载（可选）

### 后端实现

#### 配置文件 (config.yaml)

```yaml
# 大模型配置
llm:
  provider: minimax  # 大模型厂商 (minimax/openai/claude)
  model: abab6.5-chat  # 模型名称
  api_key: "${MINIMAX_API_KEY}"  # API密钥（支持环境变量）

# 认证配置
auth:
  default_token: "${DEFAULT_TOKEN}"  # 默认认证令牌
  token_header: "Authorization"  # Token header 名称
  token_prefix: "Bearer "  # Token 前缀

# 测试配置
test:
  retry:
    max_attempts: 3  # 重试上限
    quality_threshold: 0.9  # 质量门禁阈值（清洗）
    case_quality_threshold: 0.8  # 测试用例质量阈值

# 执行入口配置
entry:
  default: api_documents  # 默认入口
  allowed:
    - api_documents   # 完整流程
    - cleaned_data    # 从清洗数据开始
    - test_cases      # 从测试用例开始
    - test_results    # 从测试结果开始

# 定时任务配置
scheduler:
  enabled: false                   # 是否启用定时任务（默认关闭）
  timezone: "Asia/Shanghai"        # 时区
  mode: daily                      # 预设模式
  schedule: "0 2 * * *"            # Cron 表达式
  notification:
    enabled: false                 # 是否启用通知
    webhook_url: ""                # Webhook 地址
```

#### 配置加载器 (config_loader.py)

```python
import os
import yaml
from typing import Any, Dict, Optional
from pathlib import Path


class ConfigLoader:
    """配置加载器"""

    def __init__(self, config_path: str = "config.yaml"):
        self.config_path = Path(config_path)
        self._config: Dict[str, Any] = {}

    def load(self) -> Dict[str, Any]:
        """加载配置文件"""
        if not self.config_path.exists():
            raise FileNotFoundError(f"配置文件不存在: {self.config_path}")

        with open(self.config_path, 'r', encoding='utf-8') as f:
            self._config = yaml.safe_load(f)

        # 处理环境变量替换
        self._config = self._resolve_env_vars(self._config)

        return self._config

    def _resolve_env_vars(self, obj: Any) -> Any:
        """递归解析环境变量"""
        if isinstance(obj, dict):
            return {k: self._resolve_env_vars(v) for k, v in obj.items()}
        elif isinstance(obj, list):
            return [self._resolve_env_vars(item) for item in obj]
        elif isinstance(obj, str) and obj.startswith("${") and obj.endswith("}"):
            env_key = obj[2:-1]
            return os.getenv(env_key, "")
        return obj

    def get(self, key: str, default: Any = None) -> Any:
        """获取配置值，支持点号分隔的路径"""
        keys = key.split('.')
        value = self._config
        for k in keys:
            if isinstance(value, dict):
                value = value.get(k)
            else:
                return default
        return value if value is not None else default

    @property
    def llm_config(self) -> Dict[str, Any]:
        """获取 LLM 配置"""
        return self._config.get('llm', {})

    @property
    def auth_config(self) -> Dict[str, Any]:
        """获取认证配置"""
        return self._config.get('auth', {})

    @property
    def test_config(self) -> Dict[str, Any]:
        """获取测试配置"""
        return self._config.get('test', {})

    @property
    def scheduler_config(self) -> Dict[str, Any]:
        """获取调度器配置"""
        return self._config.get('scheduler', {})
```

### 测试策略

#### 单元测试
- 测试配置加载
- 测试环境变量替换
- 测试配置验证
- 测试配置获取

## Task Metadata

- **File**: `config_loader.py`
- **Purpose**: 实现 YAML 配置文件加载和环境变量解析
- **Leverage**: 无（新建模块）
- **Requirements**: PRD 4.3 配置文件、验收标准 6.1

**Prompt**:
```
Role: Python 后端开发工程师
Task: 实现 config_loader.py 配置加载器，支持 YAML 格式解析和环境变量 ${VAR} 替换
Restrictions:
  - 配置文件路径默认为 config.yaml
  - 环境变量替换需支持 ${VAR} 格式
  - 配置访问需支持点号分隔的路径 (如 llm.provider)
  - 缺少配置文件时抛出明确错误
Success:
  - ConfigLoader.load() 正确解析 config.yaml
  - _resolve_env_vars() 正确替换 ${VAR} 为环境变量值
  - get() 方法支持路径访问，缺失时返回默认值
  - 单元测试覆盖加载、替换、访问三种场景
```

## 依赖关系

### 外部依赖
- PyYAML: YAML 解析
- python-dotenv: 环境变量支持

### 任务依赖
- 依赖 #001 项目初始化完成

## 工作量估算

- **Size**: S
- **Hours**: 4-6 小时
- **Risk**: Low

## 验收标准

### 功能验收
- [ ] config.yaml 配置文件格式正确
- [ ] 支持环境变量替换 `${VAR}` 格式
- [ ] LLM 配置 (provider/model/api_key) 可读取
- [ ] 认证配置 (token/header/prefix) 可读取
- [ ] 测试配置 (retry/quality) 可读取
- [ ] 调度器配置可读取
- [ ] 配置加载器返回正确值

### 质量验收
- [ ] 配置文件有详细注释
- [ ] 环境变量不存在时有友好提示
- [ ] 缺少必填字段时有明确错误

### 完成定义
- [ ] 代码已提交
- [ ] 单元测试通过
- [ ] 配置文件可被 main.py 加载
