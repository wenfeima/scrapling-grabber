# xchina01（小黄书新版）站点规则 · 对应「全能网页助手」v3.1.42

> 实测时间：2026-12-01 15:25–15:45（服务器时间 GMT+8）
> 结论先行：站点确实改版了，但**真正让软件抓不到的不是改版，是 Cloudflare**。
> 旧版用 `requests` 的 TLS 指纹，连首页都是 403 `Just a moment...`；换 `curl_cffi`（Chrome 指纹）后整站恢复 200。
> 改版本身另有三处硬变化：翻页改成路径式、详情页只渲染 24 张、原图不在 HTML 里。

---

## 0. 一页速查

| 项目 | 旧版（软件里写死的假设） | 新版实测 | 影响 |
|---|---|---|---|
| 反爬 | 无 | **Cloudflare 托管挑战**；`requests` 一律 403，`curl_cffi(impersonate=chrome)` 200 | 直连模式全挂 |
| 列表翻页 | `?page=N` | **路径式** `/photos/new/2`；`?page=2` 返回第 1 页（静默失效） | 只能抓到第一页 |
| 详情页图片 | 页面里就是全部 | 只渲染 **前 24 张**，其余只给 `66P` 徽标 | 大相册少 4~380 张 |
| 原图地址 | `img.xchina.io/photos2/<id>/0001_600x0.webp` | `img.xchina01.com/photos/<id>/0001_600x0.webp` → 原图 `<id>/0001.jpg` | 预览→原图推导需换域名/路径 |
| 目录前缀 | 只有 `photos` | **`photos` 和 `photos2` 并存**（同站不同相册，v3.1.42 修正） | 写死 `photos` 整批 404 |
| 编号位宽 | 固定 4 位 | **4 位和 5 位混用**（同站不同相册） | 写死 `%04d` 会 404 |
| 相册视频 | 无 | `data-inline-videos` JSON + `<album>/00001.mp4` | 视频全漏 |
| 站内影片 | `/video/<id>.html` 里找 mp4 | `/video/<id>` + `#video-player[data-src=/hls/<id>/master.m3u8]` | 需走 HLS |
| 看图页 | `/photoShow.html?id=` 直接出图 | 需先拿 `_xcs` cookie（首次 302 回详情页），且**每张图一个不可推导的 token** | 不能靠它枚举 |

一句话规则：**图片按「相册 ID + 序号 + 位宽 + 目录前缀」直接拼原图地址，不依赖 HTML 渲染数量。**

> **v3.1.42 补充：目录前缀不固定。**
> 实测 `684d64b2f37ca`（抱走莫子《琳妮特魔术师》71P+6V）整批落在 `photos2/`：
>
> ```
> 预览  https://img.xchina01.com/photos2/684d64b2f37ca/0001_600x0.webp
> 原图  https://img.xchina01.com/photos2/684d64b2f37ca/0001.jpg   → 200 · 1800×2700 · 649 KB
> ```
>
> 而 `001a0cb420728` 这类在 `photos/`。规则改为从同相册预览 URL 里取前缀，
> 推导原图时沿用；同时剔除「相关推荐」的预览（它们是别的相册，会把前缀和位宽都带偏）。
>
> **遇到全部图片 0 字节时先查这一条**：`photos` / `photos2` 用错，整批 404。

---

## 1. 站点地图（新版 URL 全表）

### 1.1 套图（照片）

| 页面 | URL | 分页 | 每页条目 |
|---|---|---|---|
| 套图首页（多板块） | `/photos` | 无（板块聚合） | — |
| 最新套图 | `/photos/new` | `/photos/new/2 … /photos/new/200` | 23 |
| 标签 | `/photos/tag/<slug>` | `/photos/tag/<slug>/2` | 23 |
| 工作室/系列 | `/photo-series/<id>` | `/photo-series/<id>/2` | 23 |
| 系列（只看新版） | `/photo-series/<id>?filter=1` | 同上 | 23 |
| 模特列表 | `/models` | 无（一页铺完） | 57 |
| 模特主页 | `/model/<id>` | 无 | 12 |
| 套图分类总览 | `/categories?type=photo` | 无 | 77 系列 |
| 相册详情 | `/photo/<24位hex>` | **无**（分页在 JS 里，页面不给） | — |
| 整包下载（VIP） | `/photo/<id>/download` | 弹窗，客户端拉 zip | — |

### 1.2 影片（视频）

| 页面 | URL | 分页 |
|---|---|---|
| 影片首页 | `/videos` | 无（12 个板块聚合，96 条） |
| 最新影片 | `/videos/new` | `/videos/new/2 … /200` |
| 厂牌 | `/video-series/<数字>` | `/video-series/21/2`（共 116 页） |
| 分类 | `/video-category/<slug>` | `/video-category/cn/2`（共 285 页） |
| 影片详情 | `/video/<id>` | 无 |

### 1.3 其他
`/search?q=<kw>`（12 条/页，无分页器）、`/comments`、`/fictions`、`/collections`、`/vip`、`/app`。

---

## 2. 页面结构（可直接抄的选择器/正则）

### 2.1 列表页卡片

```html
<a href="/photo/6b0557e566a81" class="group block">
  <span class="ph aspect-[3/4] rounded-xl">
    <img src="https://img.xchina01.com/photos/6b0557e566a81/00018_600x0.webp"
         width="300" height="400" loading="lazy" alt="梨子 梨子">
  </span>
</a>
```

| 字段 | 取值 |
|---|---|
| 帖子链接 | `a[href^="/photo/"]`，路径 `/photo/<24位小写hex>` |
| 封面 | `img[src*="img.xchina01.com/photos/"]` |
| 视频卡片 | `a[href^="/video/"]`，封面 `r2.xchina01.com/cover/<id>.webp` |

翻页器（只在 `/photos/new`、`/photos/tag/*`、`/photo-series/*`、`/videos/new` 等列表页出现）：

```html
<nav aria-label="分页">
  <a href="/photos/new/2" rel="next" ...>下一页</a>
  <form data-page-jump data-total="200" data-current="1" data-tpl="987654321">
    <input name="page" value="1"> <span>/ 200</span>
  </form>
</nav>
```

- **总页数**：`form[data-page-jump]` 的 `data-total`
- **下一页**：`a[rel="next"]`（首选）→ 文本「下一页」→ 路径页码 +1
- **注意**：`?page=2` 不会报错，只是原样返回第 1 页内容 —— 这是"看着在翻页其实没翻"的根源

### 2.2 相册详情页

```html
<h1>香港97 Vol.458（包士莱出版 Vol.458）</h1>
<span class="tabular-nums">66P</span>            <!-- 张数；带视频时是 20P + 1V -->
<a href="/photoShow.html?id=<base64token>" class="btn-primary">从第 1 张开始看</a>
<div class="grid ...">
  <img src="https://img.xchina01.com/photos/001a0cb420728/0001_600x0.webp" alt="香港97 第 1 张">
  ... 最多 24 张 ...
</div>
```

| 字段 | 正则 |
|---|---|
| 相册 ID | `/photo/([0-9a-f]{6,})` |
| 张数/视频数 | `<span[^>]*tabular-nums[^>]*>\s*(\d+)\s*P(?:\s*\+\s*(\d+)\s*V)?\s*</span>` |
| 标题 | `<h1[^>]*>(.*?)</h1>` |
| 标签 | `<a href="/photos/tag/...">#标签</a>` |
| 预览图 | `img.xchina01.com/photos/<album>/(\d+)_(\d+)x(\d+)\.webp` |

**关键约束：预览图最多 24 张**（66P 相册也只有 24 个 `<img>` + 24 个 `photoShow` 链接）。数 24 当总数就错。

### 2.3 相册内嵌视频

```html
<div data-inline-videos="[{&quot;src&quot;:&quot;https://img.xchina01.com/photos/6aed71be3dcd5/00001.mp4&quot;,
     &quot;poster&quot;:&quot;.../video-posters/photos/6aed71be3dcd5/00001.webp&quot;}, ...]">
  <video src="https://img.xchina01.com/photos/6aed71be3dcd5/00001.mp4" poster="..."></video>
</div>
```

- 取 `data-inline-videos` → `html.unescape()` → `json.loads()` → 每项 `src`
- 兜底：`<video src="...mp4">`
- 命名：`<album>/%0{width}d.mp4`，编号与照片**各自独立**（18P + 4V = 0001~0018.jpg + 0001~0004.mp4）

### 2.4 影片详情页

```html
<div id="video-player" data-src="/hls/66720410a4118/master.m3u8"
     data-poster="https://r2.xchina01.com/cover/66720410a4118.webp"
     data-vtt="https://r2.xchina01.com/thumbs/66720410a4118/thumbs.vtt"></div>
```

- 播放列表：`https://xchina01.com/hls/<id>/master.m3u8`（无 cookie 也能取，建议带 Referer）
- master 里是签名变体：`index.m3u8?n=<时间戳>.<hash>` —— **token 会过期，不能缓存播放列表，必须每次现取**
- 走软件已有的 HLS 通道（拉清单 → 密钥 → 分片 → 合并），不要当普通 mp4 下

### 2.5 看图页 `/photoShow.html?id=<token>`（不推荐用作枚举）

- 首访 302 → `/photo/<album>?go=...` 并下发 `_xcs` cookie，第二次才出图
- 一页只放 **1 张原图** + 邻近 9 个缩略图，翻页是「上一张/下一张」的另一个 token
- token = `base64("this_is_a_fixed" + 32字节密文)`，**含相册与序号但不可逆推**
- 结论：要 66 张就得请求 66 次；而拼地址只要 1 次详情页 + 66 次 CDN 取图（还可并发）→ 不用它

---

## 3. 原图推导规则（核心）

```
预览：https://img.xchina01.com/photos/<album>/<num>_600x0.webp
原图：https://img.xchina01.com/photos/<album>/<num>.jpg
      num 位宽 = 预览文件名数字的位数（4 位 or 5 位，逐相册继承）
      num 取值 = 1 … P（P 来自 "NNP" 徽标）
```

实测样本（2026-12-01）：

| 相册 | 徽标 | 位宽 | 抽样校验 | 越界 P+1 |
|---|---|---|---|---|
| `001a0cb420728` | 66P | 4 | 1/7/25/40/50/66 全 200 image/jpeg | 0067.jpg → 200 **text/html** |
| `6b0557e566a81` | 20P+1V | 5 | 00001/00020 全 200 image/jpeg | — |
| `6aed71be3dcd5` | 18P+4V | 5 | 图 18 张 + mp4 4 个 | — |
| `6aed7192af7b9` | 293P | 5 | 1/146/293 全 200 | 0294 → html |
| `6aeca5cf8a535` | 405P | 5 | 1/202/405 全 200 | 0406 → html |
| `6aeca41775556` | 271P+2V | 5 | 1/135/271 全 200 | 0272 → html |

**两个必须做的防护**

1. **越界不是 404，是 200 + HTML**（约 0.4 KB）。只看状态码会把网页存成 `.jpg`；必须验文件头（`FFD8` / `RIFF....WEBP` / `ftyp`）。
2. **位宽不能写死**。同一天的不同相册一个 4 位一个 5 位，写 `%05d` 在 4 位相册上整批 404。

**镜像域名**：`img.xchina.io`（旧 CDN）仍在服务同一批文件（同一张图字节数完全一致：510919），可作为备用；`xchina.co` 主站已不可直连。

---

## 4. 反爬 / 限速（实测）

| 现象 | 触发条件 | 对策 |
|---|---|---|
| `403 Just a moment...` | `requests`（OpenSSL 指纹）访问任意页面；或 `curl_cffi` 里把 UA 改成 Chrome/120（与 Chrome/152 指纹不匹配） | 用 `curl_cffi impersonate="chrome"` 且**不要覆盖 UA/Accept-Encoding** |
| `429 Access denied` | 短时间高频（≈1 秒内十余次） | 列表页 1.0~1.5 s/次；实测 11 页连续 1.2 s 间隔全 200 |
| 图片 CDN | 8 线程并发 16 张：8.6 s 全成功，平均 493 KB | 可并发；建议每任务 6~8 线程 |
| `_xcs` cookie | 只有 `/photoShow.html` 需要 | 需要看图页时先 GET 一次拿 cookie |

UA 实测对照（同 IP、同 TLS）：

```
Chrome/120 UA → 403     Chrome/131 UA → 200     不传 UA（库自带 152）→ 200
```

---

## 5. 软件里改了什么（v3.1.41）

| 文件 | 改动 | 作用 |
|---|---|---|
| `site_rules.py`（新增） | 站点规则库：`site_of / album_info / expand_images / inline_videos / next_page_url / normalize_asset` | 站点专属推导独立成一层，不污染通用逻辑 |
| `scrapling_grabber_gui.py` → `HttpSessions._build` | 会话优先 `curl_cffi.Session(impersonate='chrome')`，无则回落 `requests` | **过 Cloudflare**（本次最关键的一处） |
| `http_get()` | curl_cffi 会话下剔除调用方的 `User-Agent` / `Accept-Encoding`；网络异常类型合并 curl_cffi 的 | 避免 UA 与指纹不同代 → 403 |
| `BROWSER_HEADERS` | UA `Chrome/120` → `Chrome/131` | 与主流指纹同代，浏览器/CDP 通道也受益 |
| `_extract_images_from_page()` | 末尾调用 `site_rules.expand_images()`，补全 1…P 张原图 + N 个视频；再剔除「相关推荐/头像/已被原图覆盖的预览」 | 24 张 → 全量 |
| `_extract_next_page()` | 新增第 0 步：`rel="next"` / 站点规则 | 路径式翻页能跟上 |
| `download_image()` | 增加文件头校验 | 越界地址不再存成 .jpg |
| `download_one()` | 旧域名映射 `xchina.co → img.xchina01.com`，再走 `normalize_asset` | 页面里残留的旧路径也能下 |

日志（真实输出）：

```
站点规则[xchina]: 相册 001a0cb420728 共 66P（编号 4 位），页面只给了一部分，按命名规律补出 57 个直链，最终 66 张
站点规则[xchina]: 相册 6aed71be3dcd5 共 18P+4V（编号 5 位），... 补出 21 个直链，最终 22 张
站点规则[xchina]: 剔除相关推荐/头像/已被原图覆盖的预览 27 条
```

---

## 6. 自检 / 复现

```bash
cd "F:\工作流\小工具\全能网页助手"
python xchina_rule_check.py          # 16 项规则全量对线上验（约 20 秒）
python xchina_rule_check.py --quick  # 只验推导，不下载
python _test_integration.py          # 直接调软件函数，验「规则真的接上了」
```

本次结果：

```
16/16 PASS   —— 规则与线上站点一致
5/5  PASS    —— 集成验收（66P→66 张、18P+4V→22 张、翻页→/photos/new/2、http_get→200）
```

`xchina01.rules.json` 是 `site_rules.describe()` 导出的机器可读版，给别的工具复用。

---

## 7. 日常使用建议

1. 模式选 **直连**即可（v3.1.41 已能过 CF）；遇到偶发 403 再切「浏览器渲染」或 CDP。
2. 起始网址填**列表页**：`https://xchina01.com/photos/new`、`/photos/tag/<tag>`、`/photo-series/<id>`、`/videos/new`。
3. 页码框填 `1` — `N`；终止留空 = 一直翻到底（站点最多 200 页）。
4. 想抓相册里的视频，勾「下载视频」；HLS 影片建议装 ffmpeg，否则存 `.ts`。
5. 单相册 400 张的套图约 200 MB，注意磁盘；软件自带重复图像素级去重（同一张预览/原图只会留一份）。

---

## 8. 已知边界（别当 bug）

| 情况 | 说明 |
|---|---|
| VIP 专属相册 | 详情页无预览、徽标缺失 → 规则不补全，只能拿到页面给的少量图 |
| 编号不连续 | 极少见（删图会留空号），表现为个别张下载失败「非图片内容」，跳过即可 |
| 站内搜索 | 12 条/页且无分页器，翻不动是站点本身没做 |
| `/photoShow.html` 枚举 | token 不可推导，不做 |
| 图片 200 + HTML | CDN 的固定行为，靠文件头校验拦，不计失败重试 |
