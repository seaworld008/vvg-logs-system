"""仅初始化全新实例。标准输入为 v9.4.0 官方 MySQL SQL 原始字节。"""
import hashlib
import os
from pathlib import Path
import re
import secrets
from string import Template
import sys

SHA256 = "d97e11a839b75fa6ace7648ab8679bb5fc005e0a60bf505fc1627ed7253bc52c"


def main():
    if len(sys.argv) != 2 or os.geteuid() != 0:
        sys.exit("用法：以 root 执行 python3 init.py /绝对路径/新目录 < a-n9e.sql")
    dest = Path(sys.argv[1])
    if not dest.is_absolute() or dest.exists() or dest.is_symlink():
        sys.exit("必须指定尚不存在的绝对路径，拒绝覆盖")
    raw = sys.stdin.buffer.read()
    if hashlib.sha256(raw).hexdigest() != SHA256:
        sys.exit("上游 SQL 摘要不符，停止初始化")
    # 官方 MySQL 入口已创建库并授予应用用户权限。
    sql = raw.decode().replace("create database n9e_v6;", "", 1)
    # v9.4.0 InitRoot 仅对长度小于 32 的初始密码执行加盐处理。
    admin = secrets.token_hex(15)
    sql, count = re.subn(r"(values\(1, 'root', 'Admin', ')[^']+'", rf"\g<1>{admin}'", sql)
    if count != 1:
        sys.exit("管理员种子记录异常")
    passwords = {key: secrets.token_hex(32) for key in ("mysql", "redis", "agent", "vm")}
    config = Template(Path(__file__).with_name("config.toml.in").read_text()).substitute(passwords)
    sql += f"""
INSERT INTO datasource
(id,name,identifier,category,plugin_id,plugin_type,plugin_type_name,cluster_name,
 settings,status,http,auth,is_default,created_at,created_by,updated_at,updated_by)
VALUES
(1,'VictoriaMetrics','vvg-vm','timeseries',1,'prometheus','Prometheus Like','default',
 '{{"prometheus.tsdb_type":"VictoriaMetrics"}}','enabled',
 '{{"url":"http://victoriametrics:8428","timeout":10000,"dial_timeout":3000,"max_idle_conns_per_host":100}}',
 '{{"basic_auth":true,"basic_auth_user":"n9e","basic_auth_password":"{passwords['vm']}"}}',
 TRUE,UNIX_TIMESTAMP(),'system',UNIX_TIMESTAMP(),'system');
"""
    os.umask(0o077)
    dest.mkdir(mode=0o700, parents=True)

    def write(name, body, uid=0):
        path = dest / name
        with path.open("x", encoding="utf-8") as output:
            output.write(body)
        os.chown(path, uid, -1)

    # Linux rootful Docker。MySQL 与 Redis 官方镜像均降权至 UID 999。
    write("mysql-root", secrets.token_hex(32), 999)
    write("mysql-app", passwords["mysql"], 999)
    write("init.sql", sql, 999)
    write("redis.conf", f"dir /data\nappendonly yes\nrequirepass {passwords['redis']}\n", 999)
    write("vm-password", passwords["vm"])
    write("config.toml", config)
    write("admin", admin)
    write("collector", passwords["agent"])
    print("已生成受限文件。启动前核对目录 0700、文件 0600 和容器读取 UID。")


if __name__ == "__main__":
    main()
