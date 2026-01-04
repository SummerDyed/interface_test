"""
获取认证Token脚本

在执行测试任务前，调用登录接口获取Token并更新配置文件。

使用方式:
    python scripts/refresh_token.py
    python scripts/refresh_token.py --url http://120.79.173.8:8201/v1/oauth/devLogin
    python scripts/refresh_token.py --config config.yaml
"""

import requests
import yaml
import sys
import argparse
from pathlib import Path


# 默认配置
DEFAULT_API_URL = "http://120.79.173.8:8201/maiban-user/api/v1/user/auth/dev-login/9"
DEFAULT_DEV_ID = "9"


def get_token(api_url: str, dev_id: str) -> str:
    """调用登录接口获取Token

    Args:
        api_url: 登录API地址（支持 {userId} 或 {devId} 占位符）
        dev_id: 设备ID

    Returns:
        获取的Token字符串，失败返回空字符串
    """
    try:
        # 判断是否为路径参数格式 (包含 {userId} 或 {devId})
        has_placeholder = "{userId}" in api_url or "{devId}" in api_url

        if has_placeholder:
            # GET请求，参数在路径中
            url = api_url.replace("{userId}", str(dev_id)).replace("{devId}", str(dev_id))
            response = requests.get(url, timeout=30)
        elif "/" + str(dev_id) in api_url or api_url.endswith("/" + str(dev_id)):
            # ID已在URL路径中，使用GET
            response = requests.get(api_url, timeout=30)
        else:
            # 默认使用GET（大多数登录接口都是GET）
            response = requests.get(api_url, timeout=30)

        response.raise_for_status()

        data = response.json()
        # 根据实际API响应格式调整 (code=200 表示成功)
        if (data.get("code") == 200 or data.get("code") == 0) and data.get("data"):
            token = data["data"]
            # data可能是字符串(Token直接返回)或字典
            if isinstance(token, str):
                return token
            return token.get("token", "")
        elif data.get("success") and data.get("data"):
            return data["data"].get("token", data["data"].get("accessToken", ""))
        elif "token" in str(data.get("data", "")):
            return str(data["data"])
        else:
            print(f"获取Token失败: {data}")
            return ""
    except requests.exceptions.JSONDecodeError:
        # 尝试直接返回文本
        if response.status_code == 200:
            return response.text.strip('"')
        print(f"响应格式错误: {response.text[:200]}")
        return ""
    except requests.RequestException as e:
        print(f"请求失败: {e}")
        return ""


def update_config_token(config_path: str, token: str) -> bool:
    """更新配置文件中的Token

    Args:
        config_path: 配置文件路径
        token: 要写入的Token字符串

    Returns:
        是否更新成功
    """
    config_path = Path(config_path)

    try:
        with open(config_path, 'r', encoding='utf-8') as f:
            config = yaml.safe_load(f)

        if config.get('auth') is None:
            config['auth'] = {}

        config['auth']['default_token'] = token

        with open(config_path, 'w', encoding='utf-8') as f:
            yaml.dump(config, f, allow_unicode=True, sort_keys=False)

        print(f"Token已更新到 {config_path}")
        return True
    except Exception as e:
        print(f"更新配置失败: {e}")
        return False


def main():
    """主函数"""
    parser = argparse.ArgumentParser(description="获取认证Token并更新配置文件")
    parser.add_argument("--url", type=str, default=DEFAULT_API_URL,
                        help=f"登录API地址 (默认: {DEFAULT_API_URL})")
    parser.add_argument("--dev-id", type=str, default=DEFAULT_DEV_ID,
                        help=f"设备ID (默认: {DEFAULT_DEV_ID})")
    parser.add_argument("--config", type=str, default="config.yaml",
                        help="配置文件路径 (默认: config.yaml)")

    args = parser.parse_args()

    print(f"API URL: {args.url}")
    print(f"Dev ID: {args.dev_id}")
    print("正在获取认证Token...")

    # 获取Token
    token = get_token(args.url, args.dev_id)

    if not token:
        print("获取Token失败，退出")
        sys.exit(1)

    print(f"获取成功，Token长度: {len(token)}")

    # 更新配置文件
    if update_config_token(args.config, token):
        print("配置更新完成")
    else:
        print("配置更新失败")
        sys.exit(1)


if __name__ == "__main__":
    main()
