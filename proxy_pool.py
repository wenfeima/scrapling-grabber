# -*- coding: utf-8 -*-
"""本地多出口 IP 池（基于 v2rayN 节点库 + 本机 xray 核心）。

为什么这么做
------------
站点对来源 IP 做硬封禁时，返回的是

    Access from your IP address has been denied.

而不是 Cloudflare 的挑战页。这种情况只能换出口 IP。手动机场切节点做不到
"每请求自动轮换"，也做不到"被封立刻切下一个"，所以在这里把 v2rayN 已有的
节点直接变成一组本地 socks 端口：

    一个 xray 进程
      ├─ 入站 in1 127.0.0.1:21201  →  出站 out1（节点 A）
      ├─ 入站 in2 127.0.0.1:21202  →  出站 out2（节点 B）
      └─ ...

程序对 2120x 轮询即可换 IP，无需 v2rayN 运行、无需重启核心。

实测结论（2026-12-01）
----------------------
· 6 个节点里 2 个可用，可用节点出口 IP 各不相同（日本/新加坡）；
· 被封 IP 直连 → "denied"；换用池中节点 + curl_cffi(chrome 指纹) → 200 正常出图；
· 只用 curl 不带浏览器指纹 → 403 挑战页，所以代理和指纹必须同时到位。
"""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import tempfile
import threading
import time


# ---------------------------------------------------------------- 默认配置

# v2rayN 常见的两个安装位置；两个库都读，去重后合并
DEFAULT_DBS = [
    os.path.join(os.path.expanduser("~"), "AppData", "Roaming", "v2rayN", "guiConfigs", "guiNDB.db"),
    r"D:\v2rray\v2rayN-With-Core\guiConfigs\guiNDB.db",
    r"F:\TOOL\v2rayN-windows-64\guiConfigs\guiNDB.db",
]
DEFAULT_XRAY = [
    r"D:\v2rray\v2rayN-With-Core\bin\xray\xray.exe",
    r"F:\TOOL\v2rayN-windows-64\bin\xray\xray.exe",
]

# v2rayN 的 EConfigType：1 VMess / 2 SS / 3 Socks / 4 VLESS / 5 Trojan / 6 Hy2 / 7 TUIC
_CT_VMESS, _CT_SS, _CT_SOCKS, _CT_VLESS, _CT_TROJAN = 1, 2, 3, 4, 5
_CT_HY2, _CT_TUIC = 6, 7

DENY_MARKERS = (
    "access from your ip address has been denied",
    "your ip address has been denied",
    "ip address has been denied",
)


def looks_denied(text: str) -> bool:
    """响应体是否是站点的 IP 封禁页（不是 CF 挑战页）。"""
    if not text:
        return False
    low = text[:4000].lower()
    return any(m in low for m in DENY_MARKERS)


def _first_existing(paths):
    for p in paths:
        if p and os.path.isfile(p):
            return p
    return None


# ---------------------------------------------------------------- 节点读取

class Node(object):
    __slots__ = ("address", "port", "uid", "ctype", "network", "tls", "host",
                 "path", "sni", "flow", "alter_id", "security", "remarks", "subid")

    def __init__(self, **kw):
        for k in self.__slots__:
            setattr(self, k, kw.get(k))

    @property
    def key(self):
        return (self.address, int(self.port))

    def __repr__(self):
        return "<Node %s:%s %s %s>" % (self.address, self.port, self.host, self.remarks)


def _row_get(r, *names, default=None):
    for n in names:
        try:
            v = r[n]
        except (IndexError, KeyError):
            continue
        if v not in (None, ""):
            return v
    return default


def load_nodes(dbs=None, limit=200):
    """从 v2rayN 的 guiNDB.db 读节点（只读，不影响 v2rayN 本身）。"""
    dbs = dbs or DEFAULT_DBS
    out, seen = [], set()
    for db in dbs:
        if not db or not os.path.isfile(db):
            continue
        try:
            con = sqlite3.connect("file:%s?mode=ro" % db.replace("\\", "/"), uri=True,
                                  timeout=5)
        except Exception:
            continue
        try:
            con.row_factory = sqlite3.Row
            cols = {c[1].lower(): c[1] for c in con.execute("PRAGMA table_info(ProfileItem)")}
            if not cols:
                continue
            want = ("address", "port", "id", "alterid", "security", "network", "requesthost",
                    "path", "streamsecurity", "sni", "flow", "remarks", "subid", "configtype")
            sel = [cols[k] for k in want if k in cols]
            order = cols.get("indexid") or "rowid"
            rows = con.execute("SELECT %s FROM ProfileItem ORDER BY %s"
                               % (",".join(sel), order)).fetchall()
        except Exception:
            rows = []
        finally:
            con.close()

        for r in rows:
            try:
                port = int(_row_get(r, "Port", "port", default=0))
            except Exception:
                continue
            addr = _row_get(r, "Address", "address")
            if not addr or not port:
                continue
            n = Node(
                address=addr, port=port,
                uid=_row_get(r, "Id", "id"),
                ctype=int(_row_get(r, "ConfigType", "configtype", default=_CT_VMESS) or 1),
                network=(_row_get(r, "Network", "network", default="tcp") or "tcp").lower(),
                tls=(_row_get(r, "StreamSecurity", "streamsecurity", default="") or "").lower(),
                host=_row_get(r, "RequestHost", "requesthost"),
                path=_row_get(r, "Path", "path"),
                sni=_row_get(r, "Sni", "sni"),
                flow=_row_get(r, "Flow", "flow", default="") or "",
                alter_id=int(_row_get(r, "AlterId", "alterid", default=0) or 0),
                security=_row_get(r, "Security", "security", default="auto") or "auto",
                remarks=_row_get(r, "Remarks", "remarks", default="") or "",
                subid=str(_row_get(r, "Subid", "subid", default="") or ""),
            )
            if n.key in seen:
                continue
            seen.add(n.key)
            out.append(n)
            if len(out) >= limit:
                return out
    return out


# ---------------------------------------------------------------- 配置生成

def _stream_settings(n: Node):
    host = n.host or n.sni or n.address
    ss = {"network": n.network, "security": n.tls or "none"}
    if n.tls in ("tls", "xtls", "reality"):
        ss["security"] = "tls"
        ss["tlsSettings"] = {"serverName": n.sni or host, "allowInsecure": False,
                             "fingerprint": "chrome"}
    if n.network == "ws":
        ss["wsSettings"] = {"path": n.path or "/", "headers": {"Host": host}}
    elif n.network in ("grpc", "gun"):
        ss["network"] = "grpc"
        ss["grpcSettings"] = {"serviceName": (n.path or "").lstrip("/")}
        ss.pop("wsSettings", None)
    return ss


def _outbound(n: Node, tag: str):
    if n.ctype == _CT_TROJAN:
        ob = {"tag": tag, "protocol": "trojan",
              "settings": {"servers": [{"address": n.address, "port": int(n.port),
                                        "password": n.uid or ""}]}}
    elif n.ctype == _CT_VLESS:
        user = {"id": n.uid or "", "encryption": "none"}
        if n.flow:
            user["flow"] = n.flow
        ob = {"tag": tag, "protocol": "vless",
              "settings": {"vnext": [{"address": n.address, "port": int(n.port),
                                      "users": [user]}]}}
    elif n.ctype == _CT_SS:
        method, _, pwd = (n.uid or "").partition(":")
        if not pwd:
            method, pwd = "aes-128-gcm", n.uid or ""
        ob = {"tag": tag, "protocol": "shadowsocks",
              "settings": {"servers": [{"address": n.address, "port": int(n.port),
                                        "method": method, "password": pwd}]}}
    elif n.ctype == _CT_SOCKS:
        ob = {"tag": tag, "protocol": "socks",
              "settings": {"servers": [{"address": n.address, "port": int(n.port),
                                        "users": []}]}}
    else:   # VMess 兜底
        ob = {"tag": tag, "protocol": "vmess",
              "settings": {"vnext": [{"address": n.address, "port": int(n.port),
                                      "users": [{"id": n.uid or "", "alterId": n.alter_id,
                                                 "security": n.security}]}]}}
    ob["streamSettings"] = _stream_settings(n)
    return ob


def build_config(nodes, port_base=21200, listen="127.0.0.1"):
    inb, outb, rules = [], [], []
    for i, n in enumerate(nodes, 1):
        tag = "in%d" % i
        inb.append({"tag": tag, "listen": listen, "port": port_base + i,
                    "protocol": "socks",
                    "settings": {"udp": False, "auth": "noauth"}})
        outb.append(_outbound(n, "out%d" % i))
        rules.append({"type": "field", "inboundTag": [tag], "outboundTag": "out%d" % i})
    # 兜底出站：没命中规则的流量直接放行（避免核心因缺 default 报错）
    outb.append({"tag": "direct", "protocol": "freedom", "settings": {}})
    return {"log": {"loglevel": "warning"},
            "inbounds": inb, "outbounds": outb,
            "routing": {"domainStrategy": "AsIs", "rules": rules}}


# ---------------------------------------------------------------- 池本体

class ProxyPool(object):
    """一组本地 socks 端口，每个对应一个独立出口 IP。

    pick() 轮询取端口；report() 回报成败，失败的端口进冷却。
    """

    def __init__(self, node_limit=24, port_base=21200, xray_path=None,
                 dbs=None, probe_url="http://ip-api.com/json?fields=query,country",
                 log=None):
        self.node_limit = max(1, int(node_limit))
        self.port_base = int(port_base)
        self.xray = xray_path or _first_existing(DEFAULT_XRAY)
        self.dbs = dbs or DEFAULT_DBS
        self.probe_url = probe_url
        self._log = log or (lambda m: None)
        self._proc = None
        self._cfg_path = None
        self._lock = threading.Lock()
        self._ports = []          # 可用端口
        self._ip_of = {}          # port -> 出口 IP
        self._node_of = {}        # port -> Node
        self._bad_until = {}      # port -> 冷却到期时间戳
        self._fail_count = {}     # port -> 连续失败次数
        self._rr = 0
        self._started = False
        self._reviving = False
        self._last_health = 0.0
        self.last_error = ""

    # -- 生命周期 -------------------------------------------------
    def start(self, wait=True):
        if self._started:
            return True
        if not self.xray:
            self.last_error = "找不到 xray 核心（v2rayN 的 bin\\xray\\xray.exe）"
            return False
        nodes = load_nodes(self.dbs, limit=self.node_limit)
        if not nodes:
            self.last_error = "没有从 v2rayN 节点库读到可用节点"
            return False

        creation = 0
        if os.name == "nt":
            creation = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

        # 端口被上一轮残留占用时 xray 会立刻退出，换一段基址重试（最多 3 次）
        launched = False
        for attempt in range(3):
            cfg = build_config(nodes, self.port_base)
            fd, path = tempfile.mkstemp(prefix="imgscorer_pool_", suffix=".json")
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(cfg, f, ensure_ascii=False)
            self._cfg_path = path
            try:
                self._proc = subprocess.Popen(
                    [self.xray, "-c", path], cwd=os.path.dirname(self.xray) or ".",
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    creationflags=creation)
            except Exception as e:
                self.last_error = "启动 xray 失败：%s: %s" % (type(e).__name__, e)
                return False
            time.sleep(2.5)
            if self._proc.poll() is None:
                launched = True
                break
            self._log("[pool] xray 未启动（第 %d 次），端口基址 %d 可能被占用，改到 %d"
                      % (attempt + 1, self.port_base, self.port_base + 100))
            self.port_base += 100
            self._proc = None

        if not launched:
            self.last_error = "xray 启动后立即退出（换过 3 段端口仍冲突）"
            return False

        self._node_of = {self.port_base + i: n for i, n in enumerate(nodes, 1)}
        self._started = True
        if wait:
            self.health_check()
        return True

    def stop(self):
        p, self._proc = self._proc, None
        self._started = False
        if p is not None:
            try:
                p.terminate()
                p.wait(timeout=5)
            except Exception:
                try:
                    p.kill()
                    p.wait(timeout=3)
                except Exception:
                    pass
            # Windows 上 terminate 偶发不生效，按 PID 兜底强杀（只杀自己这个，不动 v2rayN）
            if p.pid:
                subprocess.run(["taskkill", "/F", "/PID", str(p.pid)],
                               capture_output=True,
                               creationflags=(getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
                                              if os.name == "nt" else 0))
        if self._cfg_path and os.path.isfile(self._cfg_path):
            try:
                os.remove(self._cfg_path)
            except Exception:
                pass
            self._cfg_path = None
        with self._lock:
            self._ports = []

    @property
    def alive(self):
        return bool(self._started and self._proc and self._proc.poll() is None)

    # -- 健康检查 -------------------------------------------------
    def health_check(self, concurrency=6, timeout=8):
        """逐个端口探测出口 IP，能通的进池。"""
        import concurrent.futures as cf
        ports = sorted(self._node_of)

        def one(port):
            ip = self._probe_ip(port, timeout)
            return port, ip

        good = {}
        with cf.ThreadPoolExecutor(max_workers=max(1, concurrency)) as ex:
            for port, ip in ex.map(one, ports):
                if ip:
                    good[port] = ip
        with self._lock:
            self._ports = sorted(good)
            self._ip_of = good
            self._bad_until.clear()
            self._fail_count.clear()
            self._last_health = time.time()
        self._log("[pool] 节点 %d 个，可用 %d 个" % (len(ports), len(good)))
        for p in self._ports:
            self._log("[pool]   127.0.0.1:%d -> %s" % (p, good[p]))
        if not good:
            self.last_error = "所有节点都连不通"
        return len(good)

    def _probe_ip(self, port, timeout=8):
        url = "http://127.0.0.1:%d" % port
        try:
            p = subprocess.run(
                ["curl", "-s", "-m", str(timeout), "--socks5-hostname", url, self.probe_url],
                capture_output=True, text=True, errors="ignore", timeout=timeout + 4,
                creationflags=(getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
                               if os.name == "nt" else 0))
            body = (p.stdout or "").strip()
            if not body.startswith("{"):
                return None
            info = json.loads(body)
            return info.get("query")
        except Exception:
            return None

    # -- 取用 -----------------------------------------------------
    def pick(self):
        """轮询取一个可用端口，没有则返回 None（调用方回落到直连）。"""
        now = time.time()
        with self._lock:
            live = [p for p in self._ports if self._bad_until.get(p, 0) <= now]
            if not live:
                self._rr = 0
            else:
                self._rr = (self._rr + 1) % len(live)
                return live[self._rr]
        # 端口全都冷却了：后台重新体检，别让池就此废掉
        self._revive_async()
        return None

    def _revive_async(self):
        with self._lock:
            if self._reviving:
                return
            if time.time() - self._last_health < 60:
                return
            self._reviving = True

        def run():
            try:
                self.health_check()
            except Exception:
                pass
            finally:
                with self._lock:
                    self._reviving = False

        threading.Thread(target=run, name="proxy-pool-revive", daemon=True).start()

    def report(self, port, ok, reason=""):
        """回报结果。封 IP / 403 / 连接失败都会让该出口冷却。"""
        if port is None:
            return
        now = time.time()
        with self._lock:
            if ok:
                self._bad_until.pop(port, None)
                self._fail_count.pop(port, None)
                return
            # 首次只冷却 1 分钟：机场节点掉线是常态，判太死会让池很快空掉。
            # 同一端口反复失败再叠加，最长 15 分钟。
            n = self._fail_count.get(port, 0) + 1
            self._fail_count[port] = n
            self._bad_until[port] = now + min(60 * n, 900)
        if reason:
            self._log("[pool] 端口 %d 暂停使用（%s）" % (port, reason))

    def status(self):
        with self._lock:
            return {"nodes": len(self._node_of), "alive": len(self._ports),
                    "ports": list(self._ports),
                    "ips": dict(self._ip_of)}

    def proxy_url(self, port):
        return "socks5h://127.0.0.1:%d" % port


# ---------------------------------------------------------------- 单例

_pool = None
_pool_lock = threading.Lock()

# 界面日志出口：GUI 启动时调用 set_log_sink(self._log)，池的状态就能打进日志面板
_LOG_SINK = None


def set_log_sink(fn):
    global _LOG_SINK
    _LOG_SINK = fn


def pool_log(msg):
    fn = _LOG_SINK
    if fn is not None:
        try:
            fn(msg)
        except Exception:
            pass


def get_pool(**kw):
    global _pool
    with _pool_lock:
        if _pool is None:
            _pool = ProxyPool(**kw)
        return _pool


def peek_pool():
    """拿已经存在的池，不存在就返回 None（不触发创建，供请求路径热路径用）。"""
    return _pool


def bootstrap_async(limit=24, log=None):
    """后台拉起代理池。第一次请求被站点封 IP 时调用，不阻塞当前请求。"""
    global _pool
    with _pool_lock:
        if _pool is not None:
            return _pool
        pool = ProxyPool(node_limit=limit, log=log or pool_log)
        _pool = pool
    pool_log("[IP池] 检测到本站封 IP，正在用 v2rayN 节点建立出口池…")
    t = threading.Thread(target=pool.start, name="proxy-pool-boot", daemon=True)
    t.start()
    return pool


def reset_pool():
    global _pool
    with _pool_lock:
        if _pool is not None:
            try:
                _pool.stop()
            except Exception:
                pass
        _pool = None
