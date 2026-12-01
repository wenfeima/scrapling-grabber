# IP 被封怎么办：自动换出口 IP

> 适用：全能网页助手 v3.1.42 及以上
> 记录时间：2026-12-01

## 一、先判断是不是 "IP 被封"

看日志里返回的内容，两种拒绝长得完全不一样，处理方式也完全不同：

| 现象 | 本质 | 换 IP 有用吗 |
|---|---|---|
| `Access from your IP address has been denied.` | 站点自己拉黑了来源 IP | **有用**，只能换 IP |
| `403` + 5000~6000 字节 HTML、`Just a moment...` | Cloudflare 人机挑战 / TLS 指纹不像浏览器 | **没用**，换 IP 一样 403 |

判断命令（有响应体时）：

```python
if "denied" in body.lower():
    print("站点级 IP 封禁 → 换出口 IP")
elif status == 403:
    print("CF 挑战 → 需要浏览器指纹，不是换 IP")
```

程序里这两个判断都在 `proxy_pool.looks_denied()` 和 `http_get` 的失败分支里，
不需要手工看。

## 二、为什么"换节点"本身不够

实测同一台机器、同一条链路：

```
被封 IP 直连              → Access from your IP address has been denied.
换节点出口 + curl 默认指纹 → 403  Just a moment...
换节点出口 + curl_cffi     → 200  83924 字节，71P+6V，正常出图
```

两个条件缺一不可：**新出口 IP** + **浏览器 TLS 指纹**。程序里早就用 `curl_cffi`
的 chrome 指纹了，所以只要 IP 换掉就能通。

## 三、程序里怎么自动做的

不用点任何按钮，也不需要 v2rayN 处于运行状态：

```
第一次请求被 denied
      ↓ 自动（后台，不阻塞）
读本机 v2rayN 的节点库 guiNDB.db（只读，不修改）
      ↓
生成一份 xray 配置：一个进程，N 个本地 socks 端口，每个端口绑一个节点
      ↓
逐端口探测出口 IP，能通的才进池（实测 12 个节点约 3~4 个可用）
      ↓ 约 20 秒
后续请求自动轮换 127.0.0.1:2120x  →  每个端口 = 一个出口 IP
      ↓
某出口被再次封 → 该端口冷却 5 分钟起（连续失败叠加到 30 分钟），自动换下一个
所有端口都冷却 → 后台重新体检，池不会就此废掉
```

关键实现位置：

| 文件 | 作用 |
|---|---|
| `proxy_pool.py` | 读节点库、生成 xray 配置、起进程、健康检查、轮换与冷却 |
| `scrapling_grabber_gui.py` → `PoolSessions` | 按端口缓存 curl_cffi 会话（一个端口一个会话才叫真换 IP） |
| `_pool_get()` | 请求优先走池，命中 denied/403/429 就换端口重试（最多 3 个） |
| `_maybe_bootstrap_pool()` | 检测到被封时后台拉起池，不阻塞当前请求 |

程序退出时会 `terminate` 掉自己拉起的 xray，不留孤儿进程占端口。

## 四、依赖与前提

1. **本机要有 v2rayN 的节点库**（默认找这几处，存在即用）：

```
%APPDATA%\v2rayN\guiConfigs\guiNDB.db
D:\v2rray\v2rayN-With-Core\guiConfigs\guiNDB.db
F:\TOOL\v2rayN-windows-64\guiConfigs\guiNDB.db
```

2. **本机要有 xray 核心**（v2rayN 自带）：

```
D:\v2rray\v2rayN-With-Core\bin\xray\xray.exe
F:\TOOL\v2rayN-windows-64\bin\xray\xray.exe
```

3. 节点协议目前覆盖 VMess / VLESS / Trojan / Shadowsocks / SOCKS
   （本机两个库都是 Trojan over ws+tls，实测正常）。

不满足时程序**不会报错崩掉**，只是池建不起来，行为回到原来的直连/系统代理。

## 五、实测数据（2026-12-01）

```
节点 12 个 → 可用 3~4 个，出口 IP 各自不同（104.28.156~167.x）
建池耗时：约 18~21 秒（含逐端口健康检查）
页面抓取：403 denied → 换池 → 200 / 83924 字节 / 71P+6V
原图批量：8 张 → 成功 8 / 失败 0，耗时 37.2 秒（并发 4）
原图规格：1800×2700 / 649 KB、1800×2400 / 584 KB
```

## 六、限制（必须知道）

1. **节点不稳是常态**。这类机场节点是 Cloudflare Workers 反代，同一批里
   可用率约 1/3，且随时会掉线。程序会换端口重试，但单张图偶尔仍要等 1~2 轮。
2. **换 IP 只是止损，不是免死金牌**。新 IP 继续高频抓取，一样会在几十分钟内再被拉黑。
   真要长时间抓，还得配合降低并发、加大间隔。
3. **出口 IP 可能落在同一段**（都是 104.28.x）。站点若按 /24 段封，换节点也救不回来——
   这种情况只能换家宽 IP（光猫重拨）或换订阅。
4. **不要关掉 v2rayN 的节点库**。删了 v2rayN 目录，池就没了来源。

## 七、想彻底稳定：光猫重拨

家宽公网 IP 是动态的，光猫/路由重拨一次就换一个，而且是**住宅 IP**，
比机房节点干净得多。代价是断网 10~30 秒，不能频繁做，适合"被封了手动拨一次"。

本机已有 `UNG220Z 光猫凭据提取.bat`，需要的话可以做成"检测到 denied 就自动
调用路由 API 重拨、等 PPPoE 重新拿到 IP 后继续"，但重拨期间任务必须暂停，
所以没默认启用。
