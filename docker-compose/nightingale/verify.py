"""仅用于新建的隔离实例，向本机写入一条合成指标并通过夜莺代理读取。"""
import base64
import json
from pathlib import Path
import secrets
import sys
import time
from urllib.error import HTTPError
from urllib.request import build_opener, HTTPRedirectHandler, ProxyHandler, Request


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def main():
    if len(sys.argv) != 3:
        sys.exit("用法：python3 verify.py 凭据目录 本机端口")
    directory = Path(sys.argv[1])
    base = f"http://127.0.0.1:{int(sys.argv[2])}"
    client = build_opener(ProxyHandler({}), NoRedirect())

    def request(path, data=None, auth=None, expected=200):
        headers = {"Content-Type": "application/json"}
        if auth:
            headers["Authorization"] = auth
        body = None if data is None else json.dumps(data).encode()
        try:
            with client.open(Request(base + path, body, headers), timeout=5) as response:
                code, content = response.status, response.read()
        except HTTPError as error:
            code, content = error.code, b""
        if code != expected:
            sys.exit(f"{path} 返回 HTTP {code}，期望 {expected}")
        return content

    if request("/ping") != b"pong":
        sys.exit("夜莺未就绪")
    query = "/api/n9e/proxy/1/api/v1/query?query=last_over_time(vvg_n9e_probe%5B10m%5D)"
    request(query, expected=401)
    request("/opentsdb/put", [], expected=401)
    result = json.loads(request("/api/n9e/auth/login", {
        "username": "root", "password": (directory / "admin").read_text()
    }))
    token = (result.get("dat") or {}).get("access_token")
    if not token:
        sys.exit("初始管理员登录失败，已改密的实例请使用页面验收")
    bearer = "Bearer " + token
    try:
        value = secrets.randbelow(1_000_000_000) + 1
        basic = base64.b64encode(b"collector:" + (directory / "collector").read_bytes())
        receipt = json.loads(request("/opentsdb/put", [{
            "metric": "vvg_n9e_probe", "timestamp": int(time.time()),
            "value": value, "tags": {"source": "synthetic"}
        }], "Basic " + basic.decode()))
        if receipt.get("succ") != 1 or receipt.get("fail") != 0:
            sys.exit("Pushgw 未接受本次样本")
        for _ in range(30):
            data = json.loads(request(query, auth=bearer))
            for row in data["data"]["result"]:
                if row["metric"].get("source") == "synthetic" and float(row["value"][1]) == value:
                    print("通过：匿名读写被拒绝，管理员登录、采集认证、写入和回查均成功")
                    return
            time.sleep(2)
        sys.exit("未读到本次写入值，请检查 Pushgw、数据源认证和时钟")
    finally:
        request("/api/n9e/auth/logout", {}, bearer)


if __name__ == "__main__":
    main()
