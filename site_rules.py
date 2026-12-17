# -*- coding: utf-8 -*-
"""站点规则库（site_rules）—— 把「站点结构」和「抓取逻辑」解耦的一层

用途
----
`scrapling_grabber_gui.py` 里的通用规则（卡片识别 / 下一页文本 / 缩略图转原图）
只能覆盖「页面里写了什么」。有些站点把内容**只写一部分**，剩下的靠命名规律拼：

  xchina01（小黄书新版，2026-12 改版）
    · 相册详情页只渲染前 24 张预览，剩下的张数只给一个「66P」徽标
    · 原图不在 HTML 里，只能由预览名推导：<album>/00001_600x0.webp → <album>/00001.jpg
    · 相册内嵌视频走 data-inline-videos（JSON），编号独立于图片
    · 列表页翻页改成路径式 /photos/new/2（?page=2 会被忽略）
    · 整站压 Cloudflare 托管挑战，普通 requests 的 TLS 指纹直接 403

所以这里放「站点专属推导规则」，GUI 只在通用逻辑跑完后调一次 expand_images()，
不认识的站点原样返回空列表，行为完全不变。

对外接口
--------
    site_of(url)                       -> 'xchina' | None
    album_info(html, url)              -> dict（album/photos/videos/width/title/tags…）
    expand_images(html, url, want_video=True) -> [原图 URL…]
    next_page_url(html, url)           -> '下一页' 的绝对 URL | None
    normalize_asset(url)               -> 归一化 CDN 域名后的 URL
    describe()                         -> 规则表（给文档/自检脚本用）
"""
import html as _html
import json
import os
import re
import threading
import unicodedata
from urllib.parse import urljoin, urlsplit, urlunsplit, unquote

# ===== CDN 域名 =====
# 新版：img.xchina01.com（主）、r2.xchina01.com（封面/海报）
# 旧版：img.xchina.io 仍然服务同一批文件（实测同一张图字节数一致），保留兼容
XC_IMG_HOSTS = ('img.xchina01.com', 'img.xchina.io', 'r2.xchina01.com')
XC_SITE_HOSTS = ('xchina01.com', 'www.xchina01.com', 'xchina.co', 'www.xchina.co', 'xchina01.net')

# 预览图：/photos/<album>/00001_600x0.webp 或 /photos2/<album>/0001_600x0.webp
# 站点同时存在 photos 与 photos2 两套目录，同一天的不同相册会落在不同前缀下，
# 写死其中任何一个都会让整批原图 404。
_RE_PREVIEW = re.compile(
    r'https?://(?:img\.xchina01\.com|img\.xchina\.io|r2\.xchina01\.com)'
    r'/(?P<dir>photos2?)/(?P<album>[0-9a-f]{6,})/(?P<num>\d+)_(?P<w>\d+)x(?P<h>\d+)'
    r'\.(?P<ext>webp|jpe?g|png|avif)', re.I)

# 张数徽标：<span class="tabular-nums">66P</span> / <span class="tabular-nums">20P + 1V</span>
_RE_BADGE = re.compile(
    r'<span[^>]*class="[^"]*tabular-nums[^"]*"[^>]*>\s*(\d+)\s*P'
    r'(?:\s*\+\s*(\d+)\s*V)?\s*</span>', re.I)
# 兜底：整页找「NNP」/「NNP + NNV」（要求前后是标签或空白，避免命中 384P 这类误匹配）
_RE_BADGE_LOOSE = re.compile(r'>\s*(\d{1,4})\s*P(?:\s*\+\s*(\d{1,4})\s*V)?\s*<')

# 看图页标题：梨子 (1/20) - 小黄书 xChina
_RE_VIEWER_TITLE = re.compile(r'<title>[^<]*\((\d+)\s*/\s*(\d+)\)')

# 内嵌视频：data-inline-videos="[{&quot;src&quot;:...}]"
_RE_INLINE_VIDEOS = re.compile(r'data-inline-videos="([^"]+)"', re.I)
_RE_VIDEO_TAG = re.compile(r'<video[^>]*\bsrc="(https?://[^"]+\.mp4)"', re.I)
_RE_MP4_IN_HTML = re.compile(
    r'https?://(?:img\.xchina01\.com|img\.xchina\.io)/photos/([0-9a-f]{6,})/(\d+)\.mp4', re.I)

# 站内 ID
_RE_ALBUM_ID = re.compile(r'/photo/([0-9a-f]{6,})')
_RE_VIDEO_ID = re.compile(r'/video/([0-9a-z]{6,})')

# 路径式翻页：/photos/new/2、/photos/tag/x/3、/photo-series/<id>/2、/videos/new/2 …
_RE_PATH_PAGER = re.compile(
    r'^(?P<base>/(?:photos/(?:new|tag/[^/]+)|photo-series/[0-9a-f]+|videos/(?:new|[^/]+)|'
    r'video-series/\d+|video-category/[^/]+))/(?P<n>\d+)/?$', re.I)

# 分页器解析：<a href=...>文本</a>，只认文本是纯数字的（1 2 3 4 下一页）
_RE_A_TAG = re.compile(r'<a\b[^>]*?href\s*=\s*["\']([^"\']+)["\'][^>]*>(.*?)</a\s*>', re.I | re.S)
_RE_TAG_STRIP = re.compile(r'<[^>]+>')

MAX_PHOTOS = 2000      # 单个相册最多推导张数（防脏数据炸内存）
MAX_VIDEOS = 200

# ===== lovecutes（爱妹子，www.lovecutes.com）=====
# 结构（2026-12 实测）：
#   列表页  /type/9/            → 每页 16 张卡片（article[data-track-content-id]）
#          翻页 /type/9/page/2/  ← ?page=2 会被忽略，必须路径式；首页无页码
#   详情页  /article/<id>/       → 每页 10 张原图，共 N 页（页面内 JSON pagination.total_pages）
#          翻页 /article/<id>/page/2/
#   图片    src/data-src 指向 /static/images/<年>/<月>/<日>/<slug>/xxx-001.jpg
#           每张图在 HTML 里出现两次（size-medium 缩略 + 原图），另有 /static/zde/timg.gif 占位
#   干扰    页脚推荐位有 20+ 张别人的 __cover.jpg，必须只取 article#image-gallery 内的图
LC_SITE_HOSTS = ('lovecutes.com', 'www.lovecutes.com')
_RE_LC_PAGER = re.compile(
    r'^(?P<base>/[A-Za-z0-9_-]+/[^/]+?)/page/(?P<n>\d+)/?$')
_RE_LC_TOTAL = re.compile(
    r'"pagination"\s*:\s*\{[^{}]*?"total_pages"\s*:\s*(\d+)', re.S)
_RE_LC_DATA_PAGE = re.compile(r'data-page="(\d+)"')
_RE_LC_GALLERY = re.compile(
    r'<article[^>]*\bid="image-gallery"[^>]*>(.*?)</article\s*>', re.S | re.I)
_RE_LC_IMG = re.compile(
    r'(?:data-src|data-original-src|src)="([^"]+?\.(?:jpe?g|png|webp|gif))(?:[?#][^"]*)?"',
    re.I)
_RE_LC_IMG_JUNK = re.compile(r'/static/zde/|timg\.gif|/favicon\.|/static/img/', re.I)
_RE_LC_BADGE = re.compile(r'(\d{1,4})\s*P(?:\s*\+?\s*(\d{1,4})\s*V)?')


def _is_lc_host(host):
    h = (host or '').lower()
    return h in LC_SITE_HOSTS or h.endswith('.lovecutes.com')


# ===== mfsft（免费私房图，www.mfsft.com）=====
# 结构（2026-12 实测）：
#   首页/图墙  /                        → 100 张卡片（a 用单引号，title 有时被站点写坏成 UTF-8 替换符）
#   列表页     /gaoqing/tulie/<cat>_1.html → 每页 20 条，翻页 <cat>_2.html
#   详情页     /gaoqing/photo/<日期>/<id>.html → 每页只渲染 5 张，翻页 <id>_2.html
#   图片       http://pic.mfsft.com/photo/zwebp/<号>/<hash>.jpg
#              ⚠️ **必须带 Referer**：不带时要么 404，要么回 9KB 占位图（看着像抓到了，其实是废图）
#   编码       GBK（meta 声明 gb2312）
#   坑         详情页底部有 <link rel='prefetch'> 指向「下一页的图」，
#              通用提取会把它们当本页图收进来（第 1 页 5 张变 10 张），所以正文必须按 #picg 圈定
MFSFT_SITE_HOSTS = ('mfsft.com', 'www.mfsft.com')
_RE_MFSFT_PAGER = re.compile(
    r'^(?P<base>/gaoqing/(?:tulie/\d+|photo/\d+/\d+))(?:_(?P<n>\d{1,3}))?\.html$')
_RE_MFSFT_PICG = re.compile(r"<div[^>]*\bid\s*=\s*['\"]picg['\"][^>]*>", re.I)
_RE_MFSFT_IMG = re.compile(
    r"""src\s*=\s*['"]([^'"]+?\.(?:jpe?g|png|webp|gif))(?:[?#][^'"]*)?['"]""", re.I)

# ===== xiaojiejie.me（小姐姐么，WordPress）=====
# 结构（2026-12 实测）：
#   列表页  /  与 /page/N/            → 每页 14 条，标准 WP 分页
#   详情页  /<post_id>/<中文slug>/     → 45P 之类全写在正文里
#   图片    https://xiaojiejie.me/wp-content/uploads/YYYY/MM/xxx.webp（原图，不需要 Referer）
#   ⚠️ 致命坑：中文 slug 的 permalink 让 WP 的 redirect_canonical 自己 301 到自己，
#      任何客户端（含浏览器）都是「301 死循环」——详情页 HTML 根本拿不到。
#      唯一出口是 REST API：/wp-json/wp/v2/posts/<id>（返回 content.rendered，图全是原图）
XJJ_SITE_HOSTS = ('xiaojiejie.me', 'www.xiaojiejie.me')
_RE_XJJ_POST = re.compile(r'^/(\d{3,})/')
_RE_XJJ_PLIST = re.compile(r'^/page/(\d+)/?$')

# ===== wnacg（紳士漫畫，www.wnacg.com）=====
# 结构（2026-12 实测）：
#   列表页  /albums-index-cate-3.html        → 每页 20 本，翻页 /albums-index-page-2-cate-3.html
#   相册页  /photos-index-aid-<aid>.html      → 每页 10 张**缩略图**（//t4.qy0.ru/data/t/...，约 9KB）
#          翻页 /photos-index-page-<n>-aid-<aid>.html（第 1 页没有 -page-1）
#   看图页  /photos-view-id-<vid>.html        → <img id="picarea" src="//img5.qy0.ru/data/<a>/<b>/0001.webp?verify=...">
#   ⚠️ 两个致命点：
#      ① 相册页只有缩略图，9KB 对原图 200~300KB；
#      ② 原图直链带**按文件签名的 verify 令牌**，不能复用（同一相册的第 2 张换 0001 的令牌 → 403），
#         所以「抓全」只能：相册页收集看图页链接 → 逐张打开看图页 → 取 #picarea 的 src。
WN_SITE_HOSTS = ('wnacg.com', 'www.wnacg.com')
_RE_WN_PAGER = re.compile(r'^/photos-index(?:-page-(?P<n>\d+))?-aid-(?P<aid>\d+)\.html$')
_RE_WN_LIST_PAGER = re.compile(
    r'^/albums-index(?:-page-(?P<n>\d+))?-cate-(?P<cid>\d+)\.html$')
_RE_WN_VIEW = re.compile(r'href=["\'](/photos-view-id-\d+\.html)["\']')
_RE_WN_PICAREA = re.compile(
    r"""<img[^>]*\bid\s*=\s*["']picarea["'][^>]*?\bsrc\s*=\s*["']([^"']+)["']""", re.I)
_RE_WN_PICAREA_ALT = re.compile(
    r"""<img[^>]*?\bsrc\s*=\s*["']([^"']+?)["'][^>]*?\bid\s*=\s*["']picarea["']""", re.I)


# ===== lesmao（蕾丝猫，www.lesmao.co）=====
# 结构（2026-12 实测）：
#   列表页  /                     → 每页 40 张卡片，翻页 /?page=2（共 700+ 页）
#   帖子页  /thread-<tid>-<page>-1.html
#           ← Discuz 三段式：第 3 段才是页码，第 4 段是「从第几楼来」
#           每页 10 张正文图，第 2 页是 011~020
#   ⚠️ 页面明写「本套图片共 125 P 可免费浏览 20 P」——免费只有 20 张（2 页）。
#      第 3 页会把第 2 页内容原样再发一遍（软 404），所以「到没到头」只能靠
#      「这页没有新图」判定，不能信分页器（分页器最多只到 2）。
#   图片    https://img.leisimao.me/1178/T/<系列>/<套号>/<套号>_001_xxx_5760_8640.webp
#          /1178/ 只有这一档：去掉 /T/、换 B/L/O/orig/1920/2000 全部 404（实测）。
#          单张 40~100KB 属正常（1178px 宽），**它不是缩略图**——
#          拿「最小尺寸 100KB」去筛会把整帖筛空，这是「抓不全」的头号原因。
#   干扰    正文之外还有站标 /logo.png、列表封面 img.leisimao.me/500/H/<系列>/<套号>.webp，
#          以及侧栏别人的封面。正文只认 div.thread-gallery 段（10 张）。
LS_SITE_HOSTS = ('lesmao.co', 'www.lesmao.co')
_RE_LS_THREAD = re.compile(r'^/thread-(?P<tid>\d+)-(?P<n>\d+)-(?P<from>\d+)\.html$')
# totalImages 在 Next.js 的 flight 数据里是转义过的（\"totalImages\":125）
_RE_LS_TOTAL = re.compile(r'\\?"totalImages\\?"\s*:\s*(\d+)')
# 本套图片共 125 P 可免费浏览 <!-- -->20<!-- --> P
_RE_LS_FREE = re.compile(r'可免费浏览\s*(?:<!--\s*-->)?\s*(\d+)')
_RE_LS_IMG = re.compile(
    r"""(?:src|data-src|data-original)\s*=\s*["']"""
    r"""(https?://img\.leisimao\.me/1178/[^"']+?\.(?:webp|jpe?g|png|avif))["']""", re.I)


def _is_ls_host(host):
    h = (host or '').lower()
    return h in LS_SITE_HOSTS or h.endswith('.lesmao.co')


# ===== 4khd（4KHD，www.4khd.com）=====
# 结构（2026-12 实测）：
#   入口     / → 200/102KB 的 WordPress 首页，12 张卡片，翻页 /page/2
#   ⚠️ 按出口 IP 分流：直连或多数机场出口会 **302 到 ydf5yx.uuss.uk/4khd.php**，
#      那是个 2.9KB 的广告跳转壳（再 JS 跳 vafpd.uuss.uk 的 SW 套壳页，正文 0 张图）。
#      只有走系统代理（本机 127.0.0.1:10808）才拿到真站。壳页特征：含 4khd.php / scss.js。
#   详情     /content/<两位分类>/<slug>.html → **一页给完全部图**，没有帖内分页
#   图片     https://i0.wp.com/pic.4khd.com/.../w1300-rw/<名>-001.webp
#            Jetpack 代理，**可直连**；pic.4khd.com 原域 301 → yt4.googleusercontent.com，
#            直连会撞广告壳，所以统一用 i0.wp.com 这一路。
#   干扰     正文末尾另有 9 张 w1090-h1500-p-k-no-rw 的「相关推荐」，不是本套，
#            按「文件名末三位编号」筛掉它们（18 张会被数成 27 张）。
FOURKHD_SITE_HOSTS = ('4khd.com', 'www.4khd.com')
_RE_4K_POST = re.compile(r'^/content/[^/]+/[^/]+\.html$')
_RE_4K_IMG = re.compile(
    r'''(?:src|data-src|data-lazy-src)\s*=\s*["']'''
    r'''(https://i0\.wp\.com/pic\.4khd\.com/[^"']+?)["']''', re.I)
_RE_4K_COUNT = re.compile(r'[\[]([^\[\]]*?)(\d{1,4})\s*photos?[\]]', re.I)
_RE_4K_NUM = re.compile(r'-\d{3}\.(?:webp|jpe?g|png|avif)(?:\?|$)', re.I)
_RE_4K_RELATED = re.compile(r'w1090-h1500-p-k-no-rw', re.I)


def _is_4k_host(host):
    h = (host or '').lower()
    return h in FOURKHD_SITE_HOSTS or h.endswith('.4khd.com')


# ===== 2026-12-06 mzitu.click「颜值即正义」=====
# 这个站是 Next.js(App Router) 纯前端壳，**页面里没有任何套图链接**：
#   首页只渲染 <article class="group-card" data-group-id="283"> + 一个 <button>，
#   点开是弹窗，图从 XHR 拿 —— 所以「翻列表页找 <a href>」那套在这里恒为 0 条。
# 真实数据全在这两个 JSON 接口上（实测 2026-12-06）：
#   列表 GET /api/groups?sort=latest&limit=50[&cursor=<next_cursor>][&period=1y|all]
#        → {"data":{"items":[{id,blogger:{nickname},image_count,published_at,cover}],
#                   "has_more":true,"next_cursor":"<base64>"}}
#   详情 GET /api/groups/<id>
#        → {"data":{blogger:{nickname},image_count,id,images:[{url,sort_order}]}}
# 图片直链 https://x.mzitu.click/images/originals/<id>/<0000>-<md5>.jpg，**无防盗链**
# （带不带 Referer 都是 200/165KB），原图 900x1200 约 100~200KB。
# 注意：limit 上限 **48**（实测 48 正常、49/50 直接 400「分页大小无效」）；
# sort 只认 latest / popular，period 只认 1y / all，其它值一律 400。
MZ_SITE_HOSTS = {'mzitu.click', 'www.mzitu.click'}
MZ_API_HOST = 'https://mzitu.click'
MZ_LIMIT_MAX = 48


def _is_mz_host(host):
    h = (host or '').lower().split(':')[0]
    # 只认站点主域；x.mzitu.click 是图片 CDN，不能被当成「帖子地址」
    return h in MZ_SITE_HOSTS


def mz_list_url(base_url='', sort=None, period=None, limit=MZ_LIMIT_MAX, cursor=None):
    """拼列表接口地址。

    base_url 是用户在界面上填的那个 mzitu 地址：允许 `https://mzitu.click/?sort=popular&period=1y`
    这种写法把排序带进来（和网页上三个按钮一致），没带就默认 latest。
    """
    from urllib.parse import urlsplit, parse_qsl
    q = {}
    try:
        for k, v in parse_qsl(urlsplit(base_url or '').query, keep_blank_values=False):
            q[k.lower()] = v
    except Exception:
        pass
    s = (sort or q.get('sort') or 'latest').lower()
    if s not in ('latest', 'popular'):
        s = 'latest'
    p = (period or q.get('period') or '').lower()
    if p not in ('1y', 'all'):
        p = ''
    parts = ['sort=%s' % s, 'limit=%d' % max(1, min(int(limit or MZ_LIMIT_MAX), MZ_LIMIT_MAX))]
    if p:
        parts.append('period=%s' % p)
    if cursor:
        from urllib.parse import quote
        parts.append('cursor=%s' % quote(str(cursor), safe=''))
    return '%s/api/groups?%s' % (MZ_API_HOST, '&'.join(parts))


def mz_group_api(gid):
    return '%s/api/groups/%s' % (MZ_API_HOST, str(gid).strip())


def mz_parse_list(text):
    """列表 JSON → {'items': [...], 'has_more': bool, 'next_cursor': str}

    items 里每一项都归一成：
      {id, nickname, image_count, published_at, cover}
    """
    import json as _json
    out = {'items': [], 'has_more': False, 'next_cursor': ''}
    try:
        d = _json.loads(text or '{}')
    except Exception:
        return out
    data = (d or {}).get('data') or {}
    for it in (data.get('items') or []):
        if not isinstance(it, dict):
            continue
        b = it.get('blogger') or {}
        out['items'].append({
            'id': str(it.get('id') or '').strip(),
            'nickname': str(b.get('nickname') or '').strip(),
            'image_count': int(it.get('image_count') or 0),
            'published_at': str(it.get('published_at') or ''),
            'cover': ((it.get('cover') or {}).get('url') or ''),
        })
    out['has_more'] = bool(data.get('has_more'))
    out['next_cursor'] = str(data.get('next_cursor') or '')
    return out


def mz_parse_group(text):
    """详情 JSON → {'id','nickname','image_count','published_at','images':[url,...]}

    images 按 sort_order 排序；顺手把 `?` 后面的 query 去掉（CDN 直链用不上）。
    """
    import json as _json
    out = {'id': '', 'nickname': '', 'image_count': 0, 'published_at': '', 'images': []}
    try:
        d = _json.loads(text or '{}')
    except Exception:
        return out
    data = (d or {}).get('data') or {}
    if not isinstance(data, dict):
        return out
    b = data.get('blogger') or {}
    out['id'] = str(data.get('id') or '').strip()
    out['nickname'] = str(b.get('nickname') or '').strip()
    out['image_count'] = int(data.get('image_count') or 0)
    out['published_at'] = str(data.get('published_at') or '')
    rows = []
    for im in (data.get('images') or []):
        if not isinstance(im, dict):
            continue
        u = str(im.get('url') or '').strip()
        if not u:
            continue
        rows.append((int(im.get('sort_order') or 0), u.split('?')[0]))
    rows.sort(key=lambda x: x[0])
    out['images'] = [u for _o, u in rows]
    return out


def mz_folder_name(gid, nickname='', photos=0, published_at=''):
    """套图文件夹名：`2026-12-06 8P 283`

    这个站没有标题，只有「谁 + 哪天 + 几张」。日期在前是为了目录按时间自然排序；
    末尾带组号，是因为同一个模特一天可能发好几组（光靠日期会互相覆盖）。
    """
    day = ''
    p = str(published_at or '')
    if len(p) >= 10 and p[4] == '-' and p[7] == '-':
        day = p[:10]
    if not day:
        import time as _t
        day = _t.strftime('%Y-%m-%d')
    n = int(photos or 0)
    bits = [day]
    if n > 0:
        bits.append('%dP' % n)
    if str(gid or '').strip():
        bits.append(str(gid).strip())
    return ' '.join(bits)


def mz_post_key(gid):
    """进度库里的「帖子地址」用 API 地址，这样 _is_post_url 认得出、也不会跟网页混"""
    return mz_group_api(gid)


def mz_album_info(text, url=''):
    """给 album_info() 用的分支：把详情 JSON 说成相册信息"""
    g = mz_parse_group(text)
    info = {'site': 'mzitu', 'album': g['id'], 'photos': g['image_count'],
            'videos': 0, 'width': 4, 'dir': 'photos',
            'title': mz_folder_name(g['id'], g['nickname'], g['image_count'], g['published_at']),
            'tags': [g['nickname']] if g['nickname'] else [],
            'kind': 'album',
            'evidence': 'api image_count=%s' % g['image_count']}
    return info


# ===== 2026-12-07 亚色图库 yase.im =====
# Laravel 站，结构很规矩，但有两个坑（用户原话「好多都不是的」就是第一个）：
#   1) 详情页里的 <img> 分两类：
#        <img class="block my-1" ... title="标题(1)">   ← 本套正图，一页 10 张
#        <img class="rounded-lg shadow-sm w-full" ...>  ← 底部「相关推荐」缩略图，
#                                                        12 张全是别的套的封面
#      通用提取会把推荐位一起抓下来 → 目录里一半是别的模特。
#      必须只认 class="block my-1" 且 title 尾部有 (数字) 的。
#   2) 一套图能到 160+ 张（17 页 × 10 张）。2026-12-07 用户确认：要全部，不截断。
# 另外：站点没有 /models/ 页，标题里的模特名位置不固定（"日本寫真集 田野憂 我的房間"），
#      没法可靠切出模特层，所以默认目录是两层「亚色图库\<套图标题>」。
YASE_SITE_HOSTS = {'yase.im', 'www.yase.im'}
YASE_MAX_PHOTOS = 0           # 每套最多抓多少张（0 = 不限，默认整套全抓）
YASE_PER_PAGE = 10            # 详情页每页正图数（实测），仅用于估算页数


def _is_yase_host(host):
    h = (host or '').lower()
    return h in YASE_SITE_HOSTS or h.endswith('.yase.im')


_RE_YS_ALBUM = re.compile(r'/albums/([0-9a-fA-F]{16,})')
_RE_YS_TAG = re.compile(r'<img\b[^>]*>', re.S)
_RE_YS_ATTR = re.compile(r'([a-zA-Z_:][-a-zA-Z0-9_:.]*)\s*=\s*"([^"]*)"', re.S)
_RE_YS_TITLE_N = re.compile(r'\(\s*(\d+)\s*\)\s*$')


def yase_album_id(url):
    """从 /albums/<md5> 里取套图 ID；不是详情页返回 ''"""
    m = _RE_YS_ALBUM.search(str(url or ''))
    return m.group(1).lower() if m else ''


def yase_list_url(base_url='', page=1):
    """列表页翻页：https://yase.im?page=N（分类页保留路径：/categories/xxx?page=N）"""
    from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
    try:
        sp = urlsplit(str(base_url or YASE_API_HOST))
    except Exception:
        sp = urlsplit(YASE_API_HOST)
    q = [(k, v) for k, v in parse_qsl(sp.query, keep_blank_values=True) if k != 'page']
    if page and int(page) > 1:
        q.append(('page', str(int(page))))
    return urlunsplit((sp.scheme or 'https', sp.netloc or 'yase.im',
                       sp.path or '/', urlencode(q), ''))


def yase_page_url(base_url, page):
    """详情页翻页：/albums/<id>?page=N"""
    from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
    try:
        sp = urlsplit(str(base_url or ''))
    except Exception:
        return base_url
    q = [(k, v) for k, v in parse_qsl(sp.query, keep_blank_values=True) if k != 'page']
    if page and int(page) > 1:
        q.append(('page', str(int(page))))
    return urlunsplit((sp.scheme or 'https', sp.netloc, sp.path, urlencode(q), ''))


YASE_API_HOST = 'https://yase.im'


def _ys_attrs(tag):
    return {k.lower(): _html.unescape(v) for k, v in _RE_YS_ATTR.findall(tag or '')}


def _ys_max_page(html):
    """从分页条取最大页码：aria-label="Go to page 17" 或 ?page=17"""
    mx = 0
    for m in re.finditer(r'Go to page (\d+)', html or ''):
        try:
            mx = max(mx, int(m.group(1)))
        except Exception:
            pass
    for m in re.finditer(r'[?&]page=(\d+)', html or ''):
        try:
            mx = max(mx, int(m.group(1)))
        except Exception:
            pass
    return mx


def yase_parse_list(html):
    """列表页 → {'items': [{url, id, title, cover, date}], 'max_page': N}

    卡片结构（实测）：
        <a href="https://yase.im/albums/<md5>" target="_blank">
            <img src="..." alt="标题" class="rounded-lg shadow-sm w-full ...">
        </a>
        <time datetime="2026-10-31" ...>2026-10-31</time>
        <h2 class="font-semibold">标题</h2>
    """
    items, seen = [], set()
    # 以 <a href=".../albums/xxx"> 为锚点切块，块内找 alt / h2 / time
    for m in re.finditer(r'<a[^>]+href="(https?://[^"]*/albums/[0-9a-fA-F]{16,})"[^>]*>(.*?)</a>',
                         html or '', re.S):
        url, inner = m.group(1), m.group(2)
        aid = yase_album_id(url)
        if not aid or aid in seen:
            continue
        title, cover = '', ''
        for tag in _RE_YS_TAG.findall(inner):
            a = _ys_attrs(tag)
            if not cover and a.get('src'):
                cover = a['src']
            if not title and a.get('alt'):
                title = a['alt'].strip()
        if not title:
            mh = re.search(r'<h2[^>]*>(.*?)</h2>', inner, re.S)
            if mh:
                title = _html.unescape(_RE_TAG_STRIP.sub(' ', mh.group(1))).strip()
        if not title:
            continue
        seen.add(aid)
        items.append({'url': url, 'id': aid, 'title': title, 'cover': cover, 'date': ''})
    # 日期：卡片紧跟一个 <time datetime="...">，按顺序补
    dates = re.findall(r'<time[^>]*datetime="([^"]*)"', html or '')
    for i, d in enumerate(dates[:len(items)]):
        items[i]['date'] = d.strip()
    return {'items': items, 'max_page': _ys_max_page(html)}


def yase_parse_album(html, page=1):
    """详情页 → {'title':..., 'images': [url], 'max_page': N, 'count': n}

    只收正图：class 含 `block my-1`，且 title/alt 尾部是 `(数字)`。
    推荐位（class="rounded-lg shadow-sm w-full"、无 title）一律不要 —— 那是别的套的封面。
    """
    imgs, seen = [], set()
    for tag in _RE_YS_TAG.findall(html or ''):
        a = _ys_attrs(tag)
        cls = a.get('class', '')
        if 'block my-1' not in cls:
            continue
        src = (a.get('src') or '').strip()
        if not src or src.startswith(('data:', 'about:', 'blob:')):
            continue
        # 统计像素 / 站点图标之类混进来的
        low = src.lower()
        if 'histats.com' in low or low.endswith(('.gif', '.svg')) and 'imgbox' not in low:
            continue
        if src in seen:
            continue
        seen.add(src)
        imgs.append(src)
    # 标题
    title = ''
    mh = re.search(r'<h1[^>]*>(.*?)</h1>', html or '', re.S)
    if mh:
        title = _html.unescape(_RE_TAG_STRIP.sub(' ', mh.group(1))).strip()
    if not title:
        mt = re.search(r'<title>(.*?)</title>', html or '', re.S)
        if mt:
            title = _html.unescape(mt.group(1)).strip()
    return {'title': title, 'images': imgs, 'max_page': _ys_max_page(html), 'count': len(imgs)}


def yase_folder_name(title):
    """套图目录名：标题去掉站点后缀"""
    t = clean_title(title or '', '')
    return safe_dirname(t, fallback='未命名套图', limit=80)


def yase_post_key(aid):
    """进度库里的帖子地址（用详情页地址，_is_post_url 认得出）"""
    return '%s/albums/%s' % (YASE_API_HOST, aid)


def yase_album_info(html, url=''):
    """给 album_info() 用的分支。photos 报「本次会抓的张数」，不是站点总数 ——
    用户若给这个站配了张数上限（_limits.yase），按总数核对会永远判「不完整」
    并反复重抓，所以这里要按上限收敛。默认不限 → 就是总数。"""
    a = yase_parse_album(html or '')
    n = a['count'] or 0
    cap = site_photo_cap('yase', YASE_MAX_PHOTOS)
    # 总张数：前 (max_page-1) 页满页 + 本页张数。单看本页会报 10 张，
    # 实际抓整套 → 核对逻辑当场判「超收」，所以必须按总数算。
    total = n
    if a['max_page'] >= 2 and n:
        total = (a['max_page'] - 1) * YASE_PER_PAGE + n
    return {'site': 'yase', 'album': yase_album_id(url) or '',
            'photos': (min(total, cap) if cap else total),
            'videos': 0, 'width': 4, 'dir': 'photos',
            'title': yase_folder_name(a['title']),
            'tags': [], 'kind': 'album',
            'evidence': '本页 %d 张 / 共 %d 页 ≈ %d 张（上限 %s）'
                        % (n, a['max_page'], total, cap or '不限')}


# ===== v4.2.3 e-hentai / exhentai =====
# 画廊页里**一张图都没有**：缩略图是 CSS 雪碧图
#   <div id="gdt" class="gt200"><a href=".../s/<key>/<gid>-1">
#       <div title="Page 1: IMG_0674.jpg" style="background:url(....webp) -0px 0 no-repeat"></div></a>
# 一个 <img> 都不出现，通用提取拿到 0 张 → 「标题抓到了、图 0/0」。
# 真正的图在每张的 image page（/s/<key>/<gid>-<n>）里，只能逐页取。
_EH_HOSTS = ('e-hentai.org', 'exhentai.org')


def _is_eh_host(host):
    h = (host or '').lower()
    if h in ('forums.e-hentai.org', 'ehwiki.org'):
        return False
    return h in _EH_HOSTS or h.endswith('.e-hentai.org') or h.endswith('.exhentai.org')


_RE_EH_G_PATH = re.compile(r'^/g/(\d+)/([0-9a-f]{10})', re.I)
_RE_EH_LEN = re.compile(r'Length:\s*</td>\s*<td[^>]*>\s*([\d,]+)\s*(?:pages?|images?)', re.I)
_RE_EH_GTD = re.compile(r'<div[^>]+id="gdt"', re.I)


def eh_gallery_info(page_html, url=''):
    """画廊页 → {gid, token, total, norm, title}

    total 来自详情表 `Length: 6 pages`（e-hentai 一张图算一「页」）。
    norm 是去掉 `?torrents=1` 之类参数的规范画廊地址 —— 用户从收藏夹/种子页点进来的
    常常是 `?torrents=1` 变体，那种页面没有缩略图区，必须回到 norm 再抓。
    """
    h = page_html or ''
    info = {'gid': '', 'token': '', 'total': 0, 'norm': '', 'title': '', 'host': ''}
    try:
        sp = urlsplit(url or '')
        info['host'] = (sp.netloc or 'e-hentai.org').lower()
        m = _RE_EH_G_PATH.match(sp.path or '')
        if m:
            info['gid'], info['token'] = m.group(1), m.group(2)
    except Exception:
        pass
    if not info['gid']:
        m = re.search(r'var\s+gid\s*=\s*(\d+)', h)
        if m:
            info['gid'] = m.group(1)
    if not info['token']:
        m = re.search(r'var\s+token\s*=\s*"([0-9a-f]{10})"', h, re.I)
        if m:
            info['token'] = m.group(1)
    m = _RE_EH_LEN.search(h)
    if m:
        try:
            info['total'] = int(m.group(1).replace(',', ''))
        except Exception:
            info['total'] = 0
    if info['gid'] and info['token']:
        info['norm'] = 'https://%s/g/%s/%s/' % (info['host'], info['gid'], info['token'])
    m = re.search(r'<h1[^>]*id="gn"[^>]*>(.*?)</h1>', h, re.S)
    if not m:
        m = re.search(r'<title>(.*?)</title>', h, re.S)
    if m:
        info['title'] = _html.unescape(_RE_TAG_STRIP.sub(' ', m.group(1))).strip()
    return info


def eh_image_pages(page_html, base_url=''):
    """画廊页（某一页 20 张）→ 该页所有 image page 的绝对 URL（顺序保持页面顺序）"""
    h = page_html or ''
    m = _RE_EH_GTD.search(h)
    if not m:
        return []
    i = m.start()
    end = h.find('<div class="gtb"', i)
    if end < 0:
        end = h.find('id="cdiv"', i)
    seg = h[i:end] if end > i else h[i:i + 200000]
    host = ''
    try:
        host = (urlsplit(base_url or '').netloc or '').lower()
    except Exception:
        pass
    if not host:
        host = 'e-hentai.org'
    out = []
    for x in re.findall(r'href="([^"]*?/s/[0-9a-f]{10}/\d+-\d+)"', seg, re.I):
        x = _html.unescape(x)
        if x.startswith('//'):
            x = 'https:' + x
        elif x.startswith('/'):
            x = 'https://%s%s' % (host, x)
        if x not in out:
            out.append(x)
    return out


_RE_EH_TORRENT = re.compile(r'href="(https?://[^"]+\.torrent[^"]*)"', re.I)


def eh_torrent_page_url(gid, token, host='e-hentai.org'):
    """右栏「种子下载 (N)」点开的是这个弹窗页（不是 ?torrents=1）"""
    if not gid or not token:
        return ''
    return 'https://%s/gallerytorrents.php?gid=%s&t=%s' % (host, gid, token)


def eh_torrents(page_html, base_url=''):
    """gallerytorrents.php 弹窗页 → 种子直链列表

    实测链接形如
        https://ehtracker.org/get/4376984/er153wyoeictz6fgdq/5e63....torrent
    中间那段 key 是访问弹窗页时现给的，所以必须「先抓弹窗页、再取链接」，不能自己拼。
    """
    out = []
    for x in _RE_EH_TORRENT.findall(page_html or ''):
        x = _html.unescape(x)
        if x not in out:
            out.append(x)
    return out


def eh_image_url(page_html, url=''):
    """image page → (图片直链, 文件名)

    优先页面里显示的那张（`<img id="img" src=...>`，hath.network 的 webp，免登录就能下）。
    `Download original`（/fullimg/...）是原始尺寸，但**必须登录**，未登录会被重定向到登录页，
    所以只在没有 #img 时才退回它。
    """
    h = page_html or ''
    m = re.search(r'<img[^>]*\bid="img"[^>]*\bsrc="([^"]+)"', h, re.I)
    if not m:
        m = re.search(r'<img[^>]*\bsrc="([^"]+)"[^>]*\bid="img"', h, re.I)
    if m:
        u = _html.unescape(m.group(1)).strip()
        if u:
            fn = unquote(u.split('?')[0].rsplit('/', 1)[-1]) or ''
            return u, fn
    m = re.search(r'href="(https?://[^"]+/fullimg/[^"]+)"[^>]*>\s*Download original', h, re.I)
    if m:
        u = _html.unescape(m.group(1)).strip()
        fn = unquote(u.split('?')[0].rsplit('/', 1)[-1]) or ''
        return u, fn
    return '', ''


def is_gateway_shell(page_html):
    """4khd 的「广告跳转壳」判定

    真站是 WordPress：首页 100KB+、详情页 80KB+，正文有 entry-content。
    壳页只有 2.7~3KB，特征是 4khd.php / scss.js / uuss.uk，且绝无 entry-content。
    命中时调用方应改用系统代理重取，而不是继续解析。
    """
    h = page_html or ''
    if not h:
        return False
    if '4khd.php' in h or 'uuss.uk' in h:
        return True
    if len(h) < 6000 and 'entry-content' not in h:
        # 只对 4khd 域名调用，这里再兜一层大小判据
        return '4KHD' in h or '4khd' in h.lower()
    return False


def _4k_album_info(page_html, url=''):
    """4khd 详情页：标题 / 声明张数（标题里的 [874MB-18photos]）"""
    info = {'site': '4khd', 'album': '', 'photos': 0, 'videos': 0, 'width': 0,
            'dir': '', 'title': '', 'tags': [], 'kind': 'album', 'evidence': ''}
    h = page_html or ''
    mt = re.search(r'<title[^>]*>(.*?)</title>', h, re.S | re.I)
    raw = re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', '', mt.group(1))).strip() if mt else ''
    raw = re.sub(r'\s*[-–|]\s*4KHD\s*$', '', raw, flags=re.I).strip()
    info['title'] = _html.unescape(raw)[:120]
    m = _RE_4K_COUNT.search(info['title'])
    if m:
        info['photos'] = int(m.group(2))
        info['evidence'] = 'title-count=%sphotos' % m.group(2)
    try:
        path = urlsplit(url or '').path
    except Exception:
        path = ''
    ms = re.match(r'^/content/[^/]+/([^/]+)\.html$', path)
    if ms:
        info['album'] = ms.group(1)
    return info


def fourkhd_gallery_images(page_html, url=''):
    """4khd 正文图：只取 entry-content 里带 `-001` 这种编号的 i0.wp.com 图

    正文末尾的 9 张相关推荐没有编号（w1090-h1500-p-k-no-rw），
    直接按 img 全收会把 18 张数成 27 张，还会把别人的套图下进来。
    """
    out = []
    if not page_html:
        return out
    m = re.search(r'class="[^"]*entry-content[^"]*"', page_html)
    if not m:
        return out
    seg = page_html[m.end():]
    cut = len(seg)
    for marker in ('<footer', '</article', 'id="comments"'):
        i = seg.find(marker)
        if 0 < i < cut:
            cut = i
    seg = seg[:cut]
    seen = set()
    for raw in _RE_4K_IMG.findall(seg):
        u = _html.unescape(raw).strip()
        if not u:
            continue
        if _RE_4K_RELATED.search(u):
            continue
        if not _RE_4K_NUM.search(u):
            continue
        key = u.split('?', 1)[0]
        if key in seen:
            continue
        seen.add(key)
        out.append(u)
    return out


def _ls_album_info(page_html, url=''):
    """lesmao 帖子页信息：标题 / tid / 声明总张数 / 免费可看张数

    张数页面上写了两层：
      「本套图片共 125 P 可免费浏览 20 P」→ photos=125（真实总数），free=20（免费上限）
    免费上限决定能翻到第几页（20 张 = 2 页 × 10），日志要同时给出，
    否则用户会以为工具少抓了 105 张。
    """
    info = {'site': 'lesmao', 'album': '', 'photos': 0, 'videos': 0, 'width': 0,
            'dir': '', 'title': '', 'tags': [], 'kind': 'album', 'evidence': '', 'free': 0}
    h = page_html or ''
    try:
        m = _RE_LS_THREAD.match(urlsplit(url or '').path or '')
    except Exception:
        m = None
    if m:
        info['album'] = 'thread-%s' % m.group('tid')
    mt = re.search(r'<h1[^>]*>(.*?)</h1>', h, re.S | re.I)
    if not mt:
        mt = re.search(r'<title[^>]*>(.*?)</title>', h, re.S | re.I)
    raw = re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', '', mt.group(1))).strip() if mt else ''
    raw = re.sub(r'\s*[-–|]\s*蕾丝猫\s*$', '', raw)
    raw = re.sub(r'\s*-\s*第\s*\d+\s*页\s*$', '', raw)
    info['title'] = _html.unescape(raw)[:120]
    t = _RE_LS_TOTAL.search(h)
    if t:
        info['photos'] = int(t.group(1))
        info['evidence'] = 'declared=%sP' % t.group(1)
    f = _RE_LS_FREE.search(h)
    if f:
        info['free'] = int(f.group(1))
        info['evidence'] += ('/' if info['evidence'] else '') + 'free=%sP' % f.group(1)
    return info


def ls_gallery_images(page_html, url=''):
    """lesmao 帖子页「正文图区」里的图（只认 div.thread-gallery 段）

    通用提取会把站标 /logo.png、列表封面 500/H/<系列>/<套号>.webp 一起收进来
    （每帖 10 张正文 → 被数成 12 张），封面还会白占下载线程。这里按段落圈定。
    """
    out = []
    if not page_html:
        return out
    m = re.search(r'class\s*=\s*["\'][^"\']*thread-gallery[^"\']*["\']', page_html)
    if not m:
        return out
    seg = page_html[m.end():]
    cut = len(seg)
    for marker in ('classic-picvip', 'pager-section', '<script'):
        i = seg.find(marker)
        if 0 < i < cut:
            cut = i
    seg = seg[:cut]
    for raw in _RE_LS_IMG.findall(seg):
        u = _html.unescape(raw).strip()
        if not u or '/1178/T/' not in u:
            continue
        full = urljoin(url or '', u)
        if full not in out:
            out.append(full)
    return out


def _is_xjj_host(host):
    h = (host or '').lower()
    return h in XJJ_SITE_HOSTS or h.endswith('.xiaojiejie.me')


def _is_mfsft_host(host):
    h = (host or '').lower()
    return h in MFSFT_SITE_HOSTS or h.endswith('.mfsft.com')


def _is_wn_host(host):
    h = (host or '').lower()
    return h in WN_SITE_HOSTS or h.endswith('.wnacg.com')


def site_of(url):
    """判定 URL 属于哪个站点规则；不认识返回 None"""
    try:
        host = (urlsplit(url).netloc or '').lower().split(':')[0]
    except Exception:
        return None
    if 'xchina01' in host or host in XC_SITE_HOSTS:
        return 'xchina'
    if _is_lc_host(host):
        return 'lovecutes'
    if _is_mfsft_host(host):
        return 'mfsft'
    if _is_xjj_host(host):
        return 'xiaojiejie'
    if _is_wn_host(host):
        return 'wnacg'
    if _is_ls_host(host):
        return 'lesmao'
    if _is_4k_host(host):
        return '4khd'
    if _is_eh_host(host):
        return 'ehentai'
    if _is_mz_host(host):
        return 'mzitu'
    if _is_yase_host(host):
        return 'yase'
    return None


# ===== 保存目录：站点名 / 模特名 / 套图 =====
# v4.1.4：目录从「域名/整条网页标题」改成固定三层
#   <保存根>/<站名>/<模特名>/<套图标题>/
# 用站名而不是域名：域名带着 www. 和一堆镜像子域（en./tw./es./kr.），
# 同一个站建出七八个目录；而整条 <title> 又长又重复（" - 私购流出 - 小黄书 xChina"），
# 在同一目录下平铺上千个。
SITE_DISPLAY = {
    'xchina': '小黄书xChina',
    'lovecutes': '爱妹子',
    'mfsft': '免费私房图',
    'xiaojiejie': '小姐姐么',
    'wnacg': '绅士漫画',
    'lesmao': '蕾丝猫',
    '4khd': '4KHD',
    'ehentai': 'E-Hentai',
    'mzitu': '颜值即正义',
    'yase': '亚色图库',
}

_NO_MODEL_DIR = '未识别模特'

_WIN_BAD_CHARS = re.compile(r'[\\/:*?"<>|\r\n\t]+')
_WIN_RESERVED = {'CON', 'PRN', 'AUX', 'NUL'} | {'COM%d' % i for i in range(1, 10)} \
    | {'LPT%d' % i for i in range(1, 10)}


def safe_dirname(name, fallback='未命名', limit=60):
    """把任意文本变成能落盘的目录名（Windows 非法字符 / 保留名 / 超长 / 结尾点空格）"""
    s = _html.unescape(str(name or '')).strip()
    s = _WIN_BAD_CHARS.sub('_', s)
    s = re.sub(r'\s+', ' ', s).strip(' .')
    if not s:
        return fallback
    if s.split('.')[0].upper() in _WIN_RESERVED:
        s = '_' + s
    s = s[:limit].strip(' .')
    return s or fallback


def site_name(url):
    """站点显示名：认识的站给中文/品牌名，不认识的退回主域（去掉 www.）"""
    key = site_of(url)
    if key and key in SITE_DISPLAY:
        return SITE_DISPLAY[key]
    try:
        host = (urlsplit(url or '').netloc or '').lower().split(':')[0]
    except Exception:
        return '未知站点'
    host = host[4:] if host.startswith('www.') else host
    return host or '未知站点'


# ===== 模特名归并 =====
# 同一个人在不同页面写法会变，直接落盘就会并排长出两个目录，图被拆成两半：
#     心上可Flora / 心上可   ·   杨晨晨Yome / 杨晨晨   ·   xiuren白露 / 白露
# 所以先把名字压成「身份指纹」（剥掉英文/罗马字注音），再用持久化表把同一指纹
# 钉到同一个目录名上，首次见到的写法为准。
_CJK_CH = re.compile(r'[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u3040-\u30ff\uac00-\ud7af]')
_LAT_CH = re.compile(r'[A-Za-z]')
_SEP_CHARS = ' \t\u3000-–—_·.．・/／'
_RE_BRACKET = re.compile(r'[（(][^）)]{0,24}[）)]')
# 书名号/方头括号里是「套图名」，不是人名：`金允希Yuki《私购流出》`
_RE_BOOK_TAG = re.compile(r'《[^》]{0,40}》|〈[^〉]{0,40}〉|【[^】]{0,40}】|〖[^〗]{0,40}〗')
# 双人/多人合集的连接符（ NFKC 之后全角 ＆ ＋ 已归一成半角）
_MULTI_SEP = re.compile(r'[&+、]')


def _char_runs(s):
    """按「汉字·假名·谚文 | 拉丁 | 数字 | 分隔符 | 其它」切成段"""
    runs, cur, kind = [], '', ''
    for ch in s:
        if _CJK_CH.match(ch):
            k = 'cjk'
        elif _LAT_CH.match(ch):
            k = 'lat'
        elif ch.isdigit():
            k = 'num'
        elif ch in _SEP_CHARS:
            k = 'sep'
        else:
            k = 'oth'
        if k == kind:
            cur += ch
        else:
            if cur:
                runs.append((kind, cur))
            cur, kind = ch, k
    if cur:
        runs.append((kind, cur))
    return runs


def model_core(name):
    """模特名的「身份指纹」——剥掉可有可无的拼音/罗马字注音，只留主体

        心上可Flora → 心上可        杨晨晨Yome → 杨晨晨
        xiuren白露  → 白露          Yeha (예하) → yeha
        金允希Yuki《私购流出》 → 金允希      （书名号里是套图名，不是人名）
        金允希Yuki&梨霜儿 → 梨霜儿&金允希   （双人：按人排序后拼，写法顺序不影响）

    带数字的不并（`陈小花` 与 `陈小花2` 可能是两个人），纯拉丁名整体小写当指纹。
    """
    s = unicodedata.normalize('NFKC', _html.unescape(str(name or '')))
    s = _RE_BOOK_TAG.sub(' ', s)                       # 《套图名》不属于人名
    s = _RE_BRACKET.sub(' ', s)                        # 括号里的补充说明不算身份
    parts = [p for p in _MULTI_SEP.split(s) if p.strip()]
    if len(parts) > 1:                                 # 双人/多人合集
        cores = sorted(c for c in (_single_core(p) for p in parts) if c)
        return '&'.join(cores)
    return _single_core(s)


def _single_core(s):
    runs = _char_runs(s)
    cjk = ''.join(t for k, t in runs if k == 'cjk')
    lat = ''.join(t for k, t in runs if k == 'lat')
    if any(k == 'num' for k, _t in runs):
        return ''.join(t for k, t in runs if k != 'sep').lower()
    if len(cjk) >= 2:
        return cjk
    if len(lat) >= 2:
        return lat.lower()
    return ''.join(t for k, t in runs if k != 'sep').lower()


def clean_model(name):
    """模特名洗掉「套图名 / 期号 / 张数」这类非人名词，能直接当目录名用

        金允希Yuki《私购流出》   → 金允希Yuki
        金允希Yuki&梨霜儿《私购流出》 → 金允希Yuki&梨霜儿
        杨晨晨Yome（Vol. 08996）  → 杨晨晨Yome
        Yeha (예하)              → 保留（括号里是另一个名字，不是噪声）
    """
    s = str(name or '')
    s = _RE_BOOK_TAG.sub(' ', s)
    s = _RE_VOL_PAREN.sub(' ', s)
    s = re.sub(r'[（(]\s*\d{1,4}\s*(?:P|张|photos?)\s*[）)]', ' ', s, flags=re.I)
    s = re.sub(r'\s+', ' ', s).strip(' -–—_·,，')
    return s


_ALIAS_LOCK = threading.Lock()


class ModelRegistry:
    """把「同一模特的不同写法」钉到同一个目录名上（首次见到的写法为准）

    存储：%LOCALAPPDATA%\\WebGrabber\\model_alias.json
          {"xchina||心上可": "心上可Flora"}

    三条规则：
      1. 新写法与已登记的名字指纹相同 → 直接用已登记目录（只打一行提示，不新建）
      2. 已登记目录还是**空的**，而新写法更完整（前缀相同且更长）→ 改名为更全的名字
      3. 首次登记时先看磁盘上有没有「同一人的既有目录」（老版本已下的），有就沿用，
         免得同一批图被拆到新旧两个目录；多个候选时取文件最多的那个
    """

    def __init__(self, log=None):
        self.log = log
        self._dirty = False
        base = os.environ.get('LOCALAPPDATA') or os.path.expanduser('~')
        self.path = os.path.join(base, 'WebGrabber', 'model_alias.json')
        self.data = {}
        try:
            with open(self.path, encoding='utf-8') as f:
                obj = json.load(f)
            if isinstance(obj, dict):
                self.data = {str(k): str(v) for k, v in obj.items() if v}
        except Exception:
            self.data = {}

    # --- 输出 ---
    def _msg(self, text):
        if self.log:
            try:
                self.log(text)
            except Exception:
                pass

    def _save(self):
        if not self._dirty:
            return
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = self.path + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump(self.data, f, ensure_ascii=False, indent=1, sort_keys=True)
            os.replace(tmp, self.path)
            self._dirty = False
        except Exception:
            pass

    # --- 磁盘探查 ---
    def _site_dirs(self, site_path):
        try:
            return [n for n in os.listdir(site_path)
                    if os.path.isdir(os.path.join(site_path, n))]
        except Exception:
            return []

    def _img_count(self, site_path, name):
        """该模特目录下的实际文件数（含一层套图子目录）——判断哪边已经下过东西。
        返回 -1 表示目录不存在；返回 0 表示建了目录但一张都没下（可以安全改名）。"""
        p = os.path.join(site_path, name)
        if not os.path.isdir(p):
            return -1
        n = 0
        try:
            for child in os.listdir(p):
                cp = os.path.join(p, child)
                if os.path.isfile(cp):
                    n += 1
                elif os.path.isdir(cp):
                    try:
                        n += sum(1 for c2 in os.listdir(cp)
                                 if os.path.isfile(os.path.join(cp, c2)))
                    except Exception:
                        pass
        except Exception:
            return -1
        return n

    def _find_existing(self, site_path, core, exclude=()):
        """在站点目录下找「同一指纹」的既有目录，文件多的优先，其次名字更全的"""
        cands = []
        for name in self._site_dirs(site_path):
            if name in exclude or name == _NO_MODEL_DIR:
                continue
            if model_core(name) != core:
                continue
            cands.append((self._img_count(site_path, name), len(name), name))
        if not cands:
            return ''
        cands.sort(reverse=True)
        return cands[0][2]

    # --- 主入口 ---
    def resolve(self, site_dir, model_dir, site_path=''):
        core = model_core(model_dir)
        if not core or not model_dir or model_dir == _NO_MODEL_DIR:
            return model_dir
        key = '%s||%s' % (site_dir, core)

        with _ALIAS_LOCK:
            cur = self.data.get(key)

            if cur == model_dir:
                return cur

            if cur:
                # 规则 3 补：上次登记的目录已不存在（换了保存根/被删）→ 重扫
                if site_path and os.path.isdir(site_path) \
                        and not os.path.isdir(os.path.join(site_path, cur)):
                    alt = self._find_existing(site_path, core, exclude=(cur,))
                    if alt and alt != model_dir:
                        self.data[key] = alt
                        self._dirty = True
                        self._save()
                        self._msg('  模特归并: 「%s」→「%s」（磁盘既有目录）' % (model_dir, alt))
                        return alt
                # 规则 2：旧目录还是空的，新写法更完整 → 升级成更全的名字
                if (len(model_dir) > len(cur) and model_dir.startswith(cur)
                        and self._img_count(site_path, cur) == 0):
                    old_p = os.path.join(site_path, cur)
                    new_p = os.path.join(site_path, model_dir)
                    try:
                        if os.path.isdir(old_p) and not os.path.isdir(new_p):
                            os.rename(old_p, new_p)
                        self.data[key] = model_dir
                        self._dirty = True
                        self._save()
                        self._msg('  模特归并: 「%s」补全为「%s」（旧目录为空，已改名）'
                                  % (cur, model_dir))
                        return model_dir
                    except Exception:
                        pass
                # 规则 1：归并到已登记的名字
                self._msg('  模特归并: 「%s」→「%s」（同一人，按已建目录落盘）'
                          % (model_dir, cur))
                return cur

            # 首次登记：先找老目录
            alt = self._find_existing(site_path, core) if site_path else ''
            if alt and alt != model_dir:
                self.data[key] = alt
                self._dirty = True
                self._save()
                self._msg('  模特归并: 「%s」→「%s」（磁盘已有同人目录）' % (model_dir, alt))
                return alt

            self.data[key] = model_dir
            self._dirty = True
            self._save()
            return model_dir


class ModelIdRegistry(ModelRegistry):
    """模特身份主键表：`站名||模特ID` → 目录名

    存储：%LOCALAPPDATA%\\WebGrabber\\model_id.json
          {"小黄书xChina||5f21a825c4812": "朱可儿Flora"}

    为什么还要这张表
    ----------------
    `ModelRegistry` 靠「名字指纹」归并，前提是名字里还能看出是同一个人
    （`心上可` / `心上可Flora` 能对上）。但站的显示名会变得面目全非：
        相册标题「心上可Flora（Vol. 10934）」
        相册标题「心上可Flora（Vol. 1197）」
        模特页标题「朱可儿」
        另一些页「朱可儿Flora」「Barbie可儿」「Zhu Ke Er（朱可儿Flower）」
    这四种写法的汉字主体完全不同，指纹对不上 → 一个人被拆成四个目录。

    实测这些相册页的**模特胶囊**是同一份数据：
        <a href="/model/5f21a825c4812">朱可儿</a>   ← 同一个人所有套图都挂这个 ID
    所以用 ID 当身份主键：第一次见到这个 ID 时决定目录名，之后无论显示名变成什么，
    一律回到同一个目录。这是「按名字猜」升级成「按站点主键认人」。
    """

    def __init__(self, log=None):
        super().__init__(log=log)
        base = os.environ.get('LOCALAPPDATA') or os.path.expanduser('~')
        self.path = os.path.join(base, 'WebGrabber', 'model_id.json')
        self.data = {}
        try:
            with open(self.path, encoding='utf-8') as f:
                obj = json.load(f)
            if isinstance(obj, dict):
                self.data = {str(k): str(v) for k, v in obj.items() if v}
        except Exception:
            self.data = {}

    def resolve_id(self, site_dir, mid, canon_name, raw_name='', site_path=''):
        """返回该模特 ID 应落盘的目录名

        - 表里已有且目录还在 → 直接用它（显示名再怎么变都不新建目录）
        - 没有 → 先把「胶囊规范名」和「标题里的名」都交给名字级归并表，
          取已下过图最多的那个；然后把两个名字的指纹都钉到它上面
        """
        if not mid:
            return _registry(self.log).resolve(site_dir, canon_name or raw_name, site_path)
        key = '%s||%s' % (site_dir, mid)

        # 注意：这一段**不能**包在 `_ALIAS_LOCK` 里 —— 下面的 reg.resolve() 内部也要拿
        # 同一把 threading.Lock（不可重入），包进去会直接死锁：抓取线程挂住、
        # 整个任务像卡死一样不报错（本项目实测踩过）。
        cur = self.data.get(key)
        if cur and (not site_path or os.path.isdir(os.path.join(site_path, cur))):
            if cur not in (canon_name, raw_name):
                self._msg('  模特ID归并: %s「%s」→「%s」（同一模特页，不再新建目录）'
                          % (mid, raw_name or canon_name, cur))
            return cur

        reg = _registry(self.log)
        picks = []
        for nm in (canon_name, raw_name):
            nm = (nm or '').strip()
            if not nm or nm == _NO_MODEL_DIR:
                continue
            try:
                picks.append(reg.resolve(site_dir, nm, site_path))
            except Exception:
                continue
        picks = list(dict.fromkeys(picks))
        if not picks:
            return _NO_MODEL_DIR
        best = max(picks, key=lambda n: self._img_count(site_path, n))

        # 两个写法都钉到 best，下次不管标题写哪个都不会分叉
        with _ALIAS_LOCK:
            for nm in (canon_name, raw_name):
                nm = (nm or '').strip()
                if nm and nm != _NO_MODEL_DIR:
                    c = model_core(nm)
                    if c:
                        reg.data['%s||%s' % (site_dir, c)] = best
            reg._dirty = True
            reg._save()

            self.data[key] = best
            self._dirty = True
            self._save()
        if raw_name and raw_name != best:
            self._msg('  模特ID归并: %s「%s」→「%s」（首次登记，之后按 ID 落盘）'
                      % (mid, raw_name, best))
        return best


_REGISTRY_CACHE = {}


def _registry(log=None):
    base = os.environ.get('LOCALAPPDATA') or os.path.expanduser('~')
    path = os.path.join(base, 'WebGrabber', 'model_alias.json')
    reg = _REGISTRY_CACHE.get(path)
    if reg is None:
        reg = ModelRegistry(log=log)
        _REGISTRY_CACHE[path] = reg
    elif log is not None:
        reg.log = log
    return reg


def _id_registry(log=None):
    """模特 ID 表（独立缓存，和名字表互不干扰）"""
    base = os.environ.get('LOCALAPPDATA') or os.path.expanduser('~')
    path = os.path.join(base, 'WebGrabber', 'model_id.json')
    reg = _REGISTRY_CACHE.get(path)
    if reg is None:
        reg = ModelIdRegistry(log=log)
        _REGISTRY_CACHE[path] = reg
    elif log is not None:
        reg.log = log
    return reg


def _xc_team_account(page_html, canon):
    """胶囊名不在标题里 → 这个 /model/<id> 是摄影团队/系列号，不是模特本人

    实测：`会员花絮 八木芽子 战术套装` 挂在 `/model/6aa113355c01b`「铁手叫兽」下，
    而铁手叫兽是出这套图的摄影团队。按 ID 归并会把**不同模特**的帖全塞进一个目录
    （实测 305 个文件混在一起），所以这种情况必须放弃 ID 主键、退回按模特名归并。
    """
    if not canon:
        return False
    mt = re.search(r'<title[^>]*>(.*?)</title>', page_html or '', re.S | re.I)
    if not mt:
        return False
    t = _html.unescape(_RE_TAG_STRIP.sub('', mt.group(1)))
    return bool(t.strip()) and canon not in t


def resolve_model_dir(root, site_dir, model_dir, log=None, page_html='', url=''):
    """主程序入口：返回该模特最终应落盘的那一层目录名（已做的都是目录名的等值替换）

    xchina 优先按「模特 ID」认人（同一个人所有套图都挂同一个 /model/<id>），
    取不到 ID 才退回名字指纹归并。
    """
    site_path = os.path.join(root or '', site_dir) if root else ''
    try:
        # e-hentai 的「第二层」是画廊名，不是模特名 —— 别往别名表里塞
        if url and site_of(url) == 'ehentai':
            return model_dir
        if page_html and site_of(url) == 'xchina':
            mid, canon = xc_model_id(page_html, model_dir)
            if mid and not _xc_team_account(page_html, canon):
                return _id_registry(log).resolve_id(site_dir, mid, canon or model_dir,
                                                    model_dir, site_path)
            if mid and _xc_team_account(page_html, canon):
                if log:
                    try:
                        log('  模特「%s」是团队/系列号（ID %s），改按模特名归并' % (canon, mid))
                    except Exception:
                        pass
        return _registry(log).resolve(site_dir, model_dir, site_path)
    except Exception:
        return model_dir


_RE_TITLE_SITE_SUFFIX = re.compile(
    r'\s*[-–—|]\s*(?:小黄书\s*xChina|xChina|蕾丝猫|爱妹子|4KHD|小姐姐么|绅士漫画|颜值即正义|E-?Hentai(?:\s+Galleries)?)\s*$', re.I)
_RE_TITLE_PAGE_SUFFIX = re.compile(r'\s*[-_—]\s*第\s*\d+\s*页\s*$')
_RE_TITLE_VIEWER_IDX = re.compile(r'\s*\(\s*\d+\s*/\s*\d+\s*\)\s*$')


def clean_title(title, url=''):
    """去掉标题里的站名/页码后缀——站名已经占了一层目录，标题里再挂一遍纯属重复"""
    t = str(title or '').strip()
    t = _RE_TITLE_SITE_SUFFIX.sub('', t)
    t = _RE_TITLE_PAGE_SUFFIX.sub('', t)
    t = _RE_TITLE_VIEWER_IDX.sub('', t)
    return t.strip()


# --- 模特名提取 ---
# xchina 相册页的模特是一颗头像胶囊：<a href="/model/<id>" …>…xiuren白露</a>
_RE_XC_MODEL_LINK = re.compile(
    r'<a[^>]+href="[^"]*/model/[0-9a-zA-Z]{6,}"[^>]*>(.*?)</a\s*>', re.I | re.S)
# 「模特：xxx」/「Model: xxx」（xchina 模特主页标题就是这么写的）
_RE_MODEL_LABEL = re.compile(
    r'(?:模特|女优|Model|model)\s*[:：]\s*([^\s<>|/\\\-–—]{1,24})')

# 系列前缀（秀人系套图的标题格式：XiuRen 秀人 Vol.n560 <模特><服装描述>）
_RE_SERIES_LATIN = re.compile(r'^(?:[A-Za-z][A-Za-z0-9&.\-]{1,14})\s+')
_RE_SERIES_CJK = re.compile(
    r'^(?:秀人网|秀人|语画界|尤物馆|星颜社|嗲囡囡|克拉女神|魅妍社|兔几盟|爱蜜社|尤美|萌缚|'
    r'美媛馆|花漾|摄乐园)\s*')
_RE_SERIES_VOL = re.compile(r'^(?:Vol|No)\.?\s*[Nn]?\s*\d{1,5}\s*', re.I)
_RE_LEAD_BRACKET = re.compile(r'^[\[【（(][^\]】）)]{1,16}[\]】）)]\s*')

# 标题里「服装/场景/姿态」词：模特名和描述是粘连的，靠这些词的首次出现位置切开
_DESC_WORDS = (
    '蕾丝', '文胸', '内衣', '内裤', '吊袜', '长袜', '丝袜', '黑丝', '白丝', '肉丝', '网袜',
    '长裙', '短裙', '连衣裙', '半身裙', '包臀', '百褶', '纱裙', '旗袍', '制服', '衬衫',
    '西装', '吊带', '背心', '短裤', '热裤', '泳装', '比基尼', '睡衣', '睡裙', '浴袍',
    '外套', '风衣', '毛衣', '针织', '牛仔', '皮衣', '透视', '薄纱', '裸足', '高跟', '凉鞋',
    '木饰', '墙面', '暖光', '倒影', '窗边', '床上', '沙发', '浴室', '泳池', '海边', '沙滩',
    '卧室', '酒店', '室内', '室外', '光影', '写真', '套图', '摄影', '私购', '纯欲', '性感',
    '轻熟', '御姐', '甜妹', '少女', '纯白', '黑色', '红色', '蓝色', '粉色', '紫色',
)


def _strip_series_prefix(t):
    """剥掉 XiuRen / 秀人 / Vol.n560 这类系列前缀，留下「模特名+描述」"""
    s = t or ''
    for _ in range(4):
        before = s
        s = _RE_LEAD_BRACKET.sub('', s)
        s = _RE_SERIES_LATIN.sub('', s)
        s = _RE_SERIES_CJK.sub('', s)
        s = _RE_SERIES_VOL.sub('', s)
        if s == before:
            break
    return s.strip(' -–—_')


def _model_from_title(t):
    """从「模特名+服装描述」粘连的标题里切出模特名；切不准就返回空（不硬猜）"""
    s = _strip_series_prefix(t)
    if not s:
        return ''
    cut = len(s)
    for w in _DESC_WORDS:
        i = s.find(w)
        if 1 < i < cut:
            cut = i
    cand = s[:cut].strip(' -–—_·')
    if 2 <= len(cand) <= 10:
        return cand
    # 整串都很短（就是个人名）才会走到这
    if 2 <= len(s) <= 6:
        return s
    return ''


def _4k_model_from_title(t):
    """4KHD：标题 = 「模特名(罗马音+韩文) + 作品名」，如 `Yeha (예하) patreon订阅`"""
    m = re.match(r"^([A-Za-z][A-Za-z0-9 .'\-]{0,18}?)(?:\s*\(([^)]{1,16})\))?\s+\S", t or '')
    if not m:
        return ''
    base = (m.group(1) or '').strip(' .-')
    if len(base) < 2:
        return ''
    return ('%s (%s)' % (base, m.group(2).strip())) if m.group(2) else base


# 面包屑：`首页 › 套图 › 秀人网旗下 › 私购流出 › 杨晨晨Yome`
# 最后一项是模特，倒数第二项是合集（photo-series）。这是 xchina 最可靠的来源——
# 页面上的 /model/<id> 胶囊有时是推荐位的别的模特，取第一个会把「心上可Flora」
# 的套图塞进「朱可儿」目录。
_RE_XC_CRUMB_NAV = re.compile(r'aria-label="[^"]*面包屑[^"]*"[^>]*>(.*?)</nav>', re.S | re.I)
_RE_XC_CRUMB_ITEM = re.compile(r'<(a|span)\b([^>]*)>(.*?)</\1\s*>', re.S | re.I)
_RE_XC_H1 = re.compile(r'<h1[^>]*>(.*?)</h1>', re.S | re.I)
_RE_VOL_PAREN = re.compile(r'[（(]\s*(Vol|No)\.?\s*[Nn]?\s*(\d{1,5})\s*[)）]', re.I)
_XC_NON_SERIES = {'首页', '套图', '模特', '模特/女优', '全部作品', '相册', '视频'}
# 面包屑最后一项「像套图标题而不是模特名」的特征：
#   `醉美龙亚湾 第二篇：盛夏 飞雀`   `xxx Vol.123`
_RE_ALBUM_HINT = re.compile(r'[：:]|第\s*[一二三四五六七八九十百零〇\d]{1,4}\s*[篇期章]|(?:Vol|No)\.', re.I)

# 标题开头的「系列/花絮」类修饰词——不是模特名，取模特时要先剥掉
# 例：`会员花絮 八木芽子 战术套装` → 八木芽子
_XC_LEAD_NOISE = (
    '会员花絮', '会员', '花絮', '正片', '福利', '私拍', '私购', '流出', '原图',
    '无修', '套图', '写真', '独家', '首发', '高清', '合集', '新作', '附赠',
)


def _xc_pick_model(last, page_html=''):
    """面包屑最后一项 → 模特名

    xchina 的面包屑末项有两种：真的模特名（`娜比`），或者**整条套图标题**
    （`会员花絮 八木芽子 战术套装`）。团队/摄影号（如「铁手叫兽」）发的系列帖，
    末项永远是标题，胶囊却是团队 —— 这种要从标题里把真人挖出来。

    判定顺序：
      1) 胶囊名出现在末项里 → 胶囊就是模特，直接用（最稳）
      2) 末项有多个词、胶囊名不在其中 → 胶囊是团队/系列号，剥掉噪音词取第一个词
      3) 其它情况 → 原样返回（保持老行为，避免误伤单词模特名）
    """
    s = re.sub(r'\s+', ' ', last or '').strip()
    if not s:
        return ''
    cap = ''
    for _mid, txt in _xc_model_links(page_html or '')[:1]:
        cap = txt or ''
    if cap and cap in s:
        return cap
    tokens = s.split()
    if len(tokens) >= 2:
        while tokens and tokens[0] in _XC_LEAD_NOISE:
            tokens.pop(0)
        cand = tokens[0].strip(' -–—_·:：')
        if 1 < len(cand) <= 20:
            return cand
    return s


def _xc_album_split(txt):
    """`醉美龙亚湾 第二篇：盛夏 飞雀` -> ('醉美龙亚湾 第二篇', '盛夏', '飞雀')"""
    t = re.sub(r'\s+', ' ', str(txt or '')).strip()
    m = re.match(r'^(.*?)\s*[：:]\s*(.+)$', t)
    if not m:
        return None
    head, tail = m.group(1).strip(), m.group(2).strip()
    if not head or not tail:
        return None
    toks = [x for x in tail.split(' ') if x]
    if not toks:
        return None
    return head, toks[0], ' '.join(toks[1:]).strip()



def _xc_ld_items(h):
    """从 JSON-LD BreadcrumbList 取面包屑名列表

    2026-12 新版 xchina（xchina01.com / xchina.co）**整站不再渲染 HTML 面包屑**，
    只在 `<script type="application/ld+json">` 里给一份 BreadcrumbList，且结构固定 5 段：

        首页 / 套图 / <大类> / <分类> / <套图标题>
        例：首页 / 套图 / 台湾工作室 / JVID / 三上悠亚《书房内性感狂撩》

    这是新版唯一权威的层级来源，比从标题猜可靠得多。
    """
    out = []
    for m in re.finditer(r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>',
                         h or '', re.S | re.I):
        blob = m.group(1).strip()
        if 'BreadcrumbList' not in blob:
            continue
        try:
            data = json.loads(blob)
        except Exception:
            continue
        stack = [data]
        while stack:
            x = stack.pop()
            if isinstance(x, dict):
                if x.get('@type') == 'BreadcrumbList':
                    for it in (x.get('itemListElement') or []):
                        if not isinstance(it, dict):
                            continue
                        nm = it.get('name')
                        if not nm:
                            item = it.get('item')
                            if isinstance(item, dict):
                                nm = item.get('name')
                        if nm:
                            out.append(re.sub(r'\s+', ' ', str(nm)).strip())
                stack.extend(x.values())
            elif isinstance(x, list):
                stack.extend(x)
        if out:
            break
    return out


def _xc_title_split(t):
    """套图标题 → (模特名, 书名)

    实测形态（2026-12 新版，h1 = 面包屑第 5 段）：
        三上悠亚《书房内性感狂撩》          -> (三上悠亚, 书房内性感狂撩)
        高桥圣子＆三上悠亚《メガネっ娘…》    -> (高桥圣子＆三上悠亚, メガネっ娘…)
        加纳典明x三上悠亚（FANZA）          -> (加纳典明x三上悠亚, FANZA)
        铃铃（Vol. 1578）                  -> (铃铃, Vol.1578)
        香港97 Vol.458（包士莱出版 Vol.458） -> (香港97, Vol.458)
        周刊大衆 2023.3.6（週刊大衆）       -> (周刊大衆 2023.3.6, 正片)
        摄影师FX作品集                      -> (摄影师FX作品集, 正片)
    """
    s = re.sub(r'\s+', ' ', str(t or '')).strip()
    if not s:
        return '', ''
    # 1) 有《》→ 书名号前是署名（模特/摄影师），号内是书名
    mb = _RE_BOOK_TITLE.search(s)
    if mb:
        head = s[:mb.start()].strip(' -–—_·:：')
        book = mb.group(1).strip()
        if head and len(head) <= 30 and re.search(r'[\u4e00-\u9fffA-Za-z]', head):
            return clean_model(head), book
        return '', book
    # 2) 无《》→ 剥掉尾部括号（杂志名/期号冗余）
    base = re.sub(r'\s*[（(][^（()）]{0,30}[)）]\s*$', '', s).strip()
    paren = s[len(base):].strip(' （）()')
    # 2a) 主体尾部带期号：`香港97 Vol.458` -> (香港97, Vol.458)
    mc = re.match(r'^(.*?)\s*,?\s*((?:Vol|No|VOL|NO)\.?\s*\d{1,5})\s*$', base, re.I)
    if mc and mc.group(1).strip():
        return clean_model(mc.group(1).strip()), _norm_vol(mc.group(2))
    # 2b) 期号只在括号里：`铃铃（Vol. 1578）` -> (铃铃, Vol.1578)
    if paren:
        mpar = _RE_VOL_NO.search(paren)
        if mpar:
            return clean_model(base), _norm_vol(mpar.group(0))
    # 2c) 主体中部带期号：`香港97 Vol.458 写真` -> (香港97, Vol.458)
    mv = _RE_VOL_NO.search(base)
    if mv and base[:mv.start()].strip(' -–—_·:：'):
        return (clean_model(base[:mv.start()].strip(' -–—_·:：')),
                _norm_vol(mv.group(0)))
    # 3) 全无期号：括号内容当书名；括号只是杂志名重复时判为噪音
    head = base.strip(' -–—_·:：')
    if paren and len(paren) <= 30:
        # 繁体/异体字（週/刊/衆/眾/雜…）会绕过逐字比较，这里按「重合比例」判
        core = [ch for ch in paren if not ch.isspace() and not ch.isascii()]
        hit = sum(1 for ch in core if ch in head)
        noise = bool(core) and hit * 2 >= len(core)
        if not noise:
            return clean_model(head), clean_title(paren)
    return clean_model(head), ''


def _norm_vol(v):
    """`Vol. 1578` / `VOL1578` -> `Vol.1578`"""
    m = _RE_VOL_NO.search(v or '')
    return 'Vol.%s' % m.group(2) if m else str(v or '').strip()


def _join_album_vol(album, vol):
    """书名 + 期号 → 目录名；书名本身就是期号时不再重复拼（`Vol.348` 不是 `Vol.348 Vol.348`）"""
    if not vol:
        return album
    if re.match(r'^\s*Vol\.\d+\s*$', album or '', re.I):
        return album
    return '%s Vol.%s' % (album, vol)


def _xc_guard_name(name, model, series, url='', title='', vol=''):
    """末层目录名防撞：不许等于模特层或分类层

    实测 `小薯条nienie《私购流出》（Vol. 8181）` 这类帖：面包屑第 4 段（分类）是
    「私购流出」，标题书名号里也是「私购流出」，于是拼出
    `小薯条nienie/私购流出/私购流出` —— 分类名被当成了套图名，套了两层。
    危害和「全部」一样：该分类下多本同龄套图书共用 img_001.jpg 互相覆盖。

    防撞顺序：期号 → 标题剥出的书名 → photo id 后缀（保证唯一）。
    """
    def _n(x):
        return re.sub(r'[\s\-–—_·:：]+', '', str(x or '')).lower()

    n = (name or '').strip()
    if not n:
        return n
    clash = {_n(series), _n(model)} - {''}
    if _n(n) not in clash:
        return n
    if vol:
        cand = _join_album_vol(n, vol)
        if _n(cand) not in clash:
            return cand
    body = _xc_title_body(clean_title(title, url), series, model)
    if body and _n(body) not in clash:
        return _join_album_vol(body, vol) if vol else body
    m = re.search(r'/(?:photo|photos)/(?:id-)?([0-9a-fA-F]{6,})', url or '')
    if m:
        return '%s_%s' % (n, m.group(1)[:6])
    return n


def _xc_fallback_album(url, title='', model=''):
    """书名层兜底：**必须唯一**，绝不能是固定串

    v4.2.6 第一版这里返回常量 `正片`，结果同一个模特同一个分类下的多本套图
    又全撞进 `模特/分类/正片` —— 和原来的 `全部` 是同一个病，只是换了个名字。
    实测重下后现场长出 117 个 `正片` 目录。

    正确做法：拿标题本身当书名（它天然唯一），剥掉期号括号和尾部
    `- 分类` 段，其余原样保留；连标题都没有才退回 photo id。
    """
    t = clean_title(title, url) or ''
    t = _RE_VOL_PAREN.sub('', t).strip(' -–—_')
    # 尾部括号里的杂志名/期号冗余（`周刊大衆 2023.3.6（週刊大衆）`）
    t = re.sub(r'\s*[（(][^（()）]{0,30}[)）]\s*$', '', t).strip(' -–—_')
    seg = re.split(r'\s+[-–—]\s+', t)
    if len(seg) >= 2 and len(seg[-1]) <= 16:
        t = ' - '.join(seg[:-1])
    t = t.strip(' -–—_·:：')
    if t:
        return t
    m = re.search(r'/(?:photo|photos)/([0-9a-fA-F]{6,})', url or '')
    if m:
        return m.group(1)[:8]
    return 'untitled' 


# v4.2.8 三层结构：这些通用串绝不能单独当「套图文件夹」名。
# 同模特下多本套图一旦共用一个固定名，img_001.jpg 就会从 1 重新编号互相覆盖
# —— v4.2.5「全部」事故、v4.2.6「正片」事故都是同一个病。
_XC_GENERIC_FOLDER = {
    '全部', '全部套图', '正片', '全部作品', '套图', '写真', '合集', '作品', '作品集',
    '图片', '照片', '默认', '未命名', 'untitled', '未识别模特', '未命名画廊',
    '国模套图', '日模套图', '街拍', '秀人网', '私购流出', '书籍扫描',
}


def _xc_flat_folder(raw, model, series, url='', title='', vol=''):
    """v4.2.8 三层结构的末层（套图文件夹）名

    用户定稿：沿用「原来的整条标题」命名，只把**站名后缀**、**模特名**、
    尾部 `- 分类` 段去掉；书名号原样保留。用户给的对照：

        慕慕Momo《蛙吹梅雨 学生服 Asui Tsuyu》 - 国模套图 - 小黄书 xChina
        → 小黄书xChina\\慕慕Momo\\《蛙吹梅雨 学生服 Asui Tsuyu》

    退化路径：标题剥完只剩空 / 纯通用串 / 模特名时，改用「合集 + 期号」
    或标题派生名，保证同模特下多本套图不会撞进同一目录互相覆盖
    （img_001.jpg 从 1 重新编号 —— v4.2.5「全部」、v4.2.6「正片」事故同源）。
    """
    def _n(x):
        return re.sub(r'[\s\-–—_·:：]+', '', str(x or '')).lower()

    s = clean_title(str(raw or '').strip(), url).strip(' -–—_·:：')
    # 1) 去掉模特名：完整写法（含英文注音）与纯汉字主体，出现一次就删一次
    han = re.sub(r'[A-Za-z]+$', '', str(model or '')).strip()
    for cand in (model, han):
        cand = (cand or '').strip()
        if not cand or cand == _NO_MODEL_DIR or len(cand) < 2:
            continue
        i = s.lower().find(cand.lower())
        if i >= 0:
            s = (s[:i] + s[i + len(cand):]).strip(' -–—_·:：')
            break
    # 2) 去掉尾部 `- <分类>` 段（只有短末段才算分类，长末段是书名的一部分）
    seg = re.split(r'\s+[-–—]\s+', s)
    if len(seg) >= 2 and len(seg[-1]) <= 16:
        s = ' - '.join(seg[:-1]).strip(' -–—_·:：')
    # 3) 尾部括号里是杂志名冗余才剥；期号括号（Vol.8181）原样留着 —— 它保证唯一
    mp = re.search(r'[（(][^（()）]{0,30}[)）]\s*$', s)
    if mp and not _RE_VOL_PAREN.search(mp.group(0)):
        s = s[:mp.start()].strip(' -–—_·:：')
    # 4) 剥完只剩期号括号 → 规范成 Vol.xxxx；街拍标题里的「：」规整成空格
    if re.match(r'^\s*[（(]\s*(?:Vol|No)\.?\s*[Nn]?\s*\d{1,5}\s*[)）]\s*$', s, re.I):
        mv = _RE_VOL_PAREN.search(s)
        if mv:
            s = 'Vol.%s' % mv.group(2)
    s = re.sub(r'\s*[：:]\s*', ' ', s)
    s = re.sub(r'\s{2,}', ' ', s).strip(' -–—_·:：')

    generic = {_n(x) for x in _XC_GENERIC_FOLDER}
    if (not s) or _n(s) in generic or _n(s) == _n(model):
        # 先试「合集 + 期号」这个原来的命名方式，再退到标题派生名
        if vol:
            s = ('%s Vol.%s' % (series, vol)).strip() if series else 'Vol.%s' % vol
        else:
            s = _xc_fallback_album(url, title, model) or 'untitled'
            for cand in (model, han):
                cand = (cand or '').strip()
                if cand and cand != _NO_MODEL_DIR and len(cand) >= 2 \
                        and s.lower().startswith(cand.lower()):
                    rest = s[len(cand):].strip(' -–—_·:：')
                    if rest:
                        s = rest
                    break
    # 最后再防一次「文件夹名 == 模特名」（分类层取消后 clash 只剩模特层）
    return _xc_guard_name(s, model, '', url, title, vol) or s


def _xc_crumb_items(h):
    """解析面包屑成 [名称…]（去掉纯图标/空项）

    新版优先 JSON-LD（唯一来源），旧版回退 HTML nav。
    """
    ld = _xc_ld_items(h)
    if ld:
        return ld
    m = _RE_XC_CRUMB_NAV.search(h or '')
    if not m:
        return []
    out = []
    for _tag, _attrs, body in _RE_XC_CRUMB_ITEM.findall(m.group(1)):
        txt = re.sub(r'\s+', ' ', _RE_TAG_STRIP.sub(' ', body)).strip()
        if txt and txt not in out:
            out.append(txt)
    return out


def _xc_meta(page_html, url='', title=''):
    """xchina 相册页 -> (模特, 合集, 期号, 套图名)

    实测标题形态（2026-12）：
        杨晨晨Yome（Vol. 08996） - 私购流出 - 小黄书 xChina
        娜比 - 秀人网 - 小黄书 xChina
        Evelyn艾莉《私购流出》 - 私购流出 - 小黄书 xChina
        醉美龙亚湾 第二篇：盛夏 飞雀（魔镜街拍：魂魄） - 街拍 - 小黄书 xChina

    前三种：面包屑「最后一项=模特、倒数第二项=合集」。
    最后一种（街拍类合集）面包屑最后一项是**套图标题**，模特藏在 `：` 后面，
    这时返回第 4 项 album，供 set_title 直接当第三层目录名。
    """
    h = page_html or ''
    items = _xc_crumb_items(h)
    model = series = album = ''
    if len(items) >= 5:
        # ===== 新版（JSON-LD 固定 5 段）=====
        # 首页 / 套图 / <大类> / <分类> / <套图标题>
        # 大类：台湾工作室 / 日本工作室 / 各国其他套图 / 中国工作室
        # 分类：JVID / FRIDAY / PANS / 国模套图 / 日模套图 / 街拍 …
        series = items[-2] if items[-2] not in _XC_NON_SERIES else ''
        last = items[-1]
        # v4.2.8：街拍类末项是整条套图标题（`醉美龙亚湾 第六篇：朱可儿 绿色瑜伽裤`），
        # 走 _xc_title_split 会把整条标题当成模特名 → 模特层变成套图名。
        # 和旧版 HTML 面包屑分支保持一致：按「：」拆出真人模特 + 书名。
        split = _xc_album_split(last) if _RE_ALBUM_HINT.search(last) else None
        if split:
            head, mm, desc = split
            model = clean_model(mm)
            album = ' '.join(x for x in (head, desc) if x).strip()
        else:
            model, album = _xc_title_split(last)
    elif len(items) >= 2:
        last = items[-1]
        split = _xc_album_split(last) if _RE_ALBUM_HINT.search(last) else None
        if split:
            head, mm, desc = split
            model = clean_model(mm)
            series = items[-2] if items[-2] not in _XC_NON_SERIES else ''
            album = ' '.join(x for x in (head, desc) if x).strip()
        else:
            # 末项可能不是模特名而是整条套图标题（团队号发的系列帖），交给 _xc_pick_model 判
            model = _xc_pick_model(last, h)
            series = items[-2]
            if series in _XC_NON_SERIES:
                series = ''
    # 期号：标题/正文里的 `（Vol. 08996）`
    mt = re.search(r'<title[^>]*>(.*?)</title>', h, re.S | re.I)
    raw = _html.unescape(_RE_TAG_STRIP.sub('', mt.group(1))) if mt else (title or '')
    raw = clean_title(raw, url)
    vol = ''
    mv = _RE_VOL_PAREN.search(raw) or _RE_VOL_NO.search(raw)
    if mv:
        vol = mv.group(2)
    if not model:
        # 面包屑缺失：退到 h1（`杨晨晨Yome（Vol. 08996）`）
        mh = _RE_XC_H1.search(h)
        cand = re.sub(r'\s+', ' ', _RE_TAG_STRIP.sub(' ', mh.group(1))).strip() if mh else ''
        if not cand:
            cand = re.split(r'\s+[-–—]\s+', raw)[0] if raw else ''
        cand = clean_model(cand)
        model = cand if 1 < len(cand) <= 30 else ''
    if not series:
        # 面包屑残缺：标题是「模特 - 合集 - 站名」，取中间段
        seg = [s.strip() for s in re.split(r'\s+[-–—]\s+', raw) if s.strip()]
        if len(seg) >= 2:
            series = _RE_VOL_PAREN.sub('', seg[1]).strip()
    # 面包屑项本身也可能写成「模特《套图》」，统一洗一遍
    return (clean_model(model), series.strip('《》〈〉【】〖〗 '), vol,
            clean_title(album).strip(' -–—_'))



def _xc_model(h, url, title=''):
    return _xc_meta(h, url, title)[0]


_RE_XC_MODEL_LINK = re.compile(
    r'<a[^>]+href="[^"]*?/model/([0-9a-zA-Z]{8,})"[^>]*>(.*?)</a>', re.S | re.I)


def _xc_model_links(page_html):
    """页面上所有「模特胶囊」链接 → [(ID, 链接文字)]，去掉功能性文字"""
    out = []
    for m in _RE_XC_MODEL_LINK.finditer(page_html or ''):
        mid = m.group(1)
        txt = re.sub(r'\s+', ' ', _RE_TAG_STRIP.sub(' ', m.group(2))).strip()
        if any(k in txt for k in ('查看', '全部作品', '套图', '更多', '所有')):
            txt = ''
        out.append((mid, txt))
    return out


def xc_model_id(page_html, expect=''):
    """相册页 → (模特ID, 胶囊上的规范名)

    同一个人所有套图都挂在同一个 `/model/<id>` 上，即使标题里的显示名一直在变
    （`朱可儿Flora` / `心上可Flora` / `Barbie可儿` / `Zhu Ke Er（朱可儿Flower）`）。
    所以拿 ID 当身份主键，比拿名字猜可靠得多。

    `expect` 给「标题里猜出来的模特名」时，优先挑汉字有交集的胶囊
    （页面侧栏还会列一串「热门模特」，光取第一个容易抓到别人）。
    """
    links = _xc_model_links(page_html)
    if not links:
        return '', ''
    # 有 expect（标题/面包屑里猜出来的名字）→ 找汉字有交集的那个胶囊
    if expect:
        eh = set(re.findall(r'[\u4e00-\u9fff]', expect))
        if eh:
            for mid, txt in links:
                if txt and eh & set(re.findall(r'[\u4e00-\u9fff]', txt)):
                    return mid, txt
    # 没有 expect 或对不上 → 取**页面里最先出现**的那个胶囊。
    # 正文胶囊在标题区（前面），侧栏「热门模特」在页面底部（后面）；
    # 按出现次数取反而可能被侧栏抢走（同一模特在侧栏出现两三次很正常）。
    return links[0][0], links[0][1]


# ===== v4.2.9：列表页卡片第二行 = xchina 唯一高覆盖率的结构化模特名 =====
#
# 卡片 DOM（2026-12-04 用户截图确认）：
#   <a href="/photo/<id>" class="group block">
#     <span class="mt-2 ... truncate">小薯条nienie</span>        ← 第一行是标题
#     <span class="mt-1 flex ... text-subtle">
#       <span class="min-w-0 flex-1 truncate">小薯条</span>      ← 第二行是模特名
#       <span class="shrink-0 tabular-nums">2026-01-30</span>
#     </span>
#   </a>
# 详情页 /model/<id> 胶囊只有约 10/29 覆盖率；靠标题首段猜会把作品名
# （jk人前露出1 / 皮草露出 / 2B白花嫁）当成人名，落出 `X\X_6位hex` 套娃目录。
# 抓列表页时把 `<photo id> -> 模特名` 持久化，详情页落盘时优先查这张表。
# ===========================================================================
_XC_CARD_JSON = 'xc_card_models.json'
_XC_CARD_LOCK = threading.Lock()
_XC_CARD_CACHE = None           # dict: photo_id(lower) -> 模特名
_XC_CARD_MAX = 200000           # 上限，防止无限增长

_RE_XC_CARD_A = re.compile(
    r'<a\b[^>]*\bhref\s*=\s*["\'][^"\']*/(?:photo|photos)/(?:id-)?'
    r'([0-9a-fA-F]{6,})[^"\']*["\'][^>]*>(.*?)</a\s*>', re.S | re.I)
_RE_XC_CARD_MODEL = re.compile(
    r'<span\b[^>]*class=["\'][^"\']*(?:mt-1|text-subtle)[^"\']*["\'][^>]*>\s*'
    r'<span\b[^>]*class=["\'][^"\']*(?:min-w-0|flex-1|truncate)[^"\']*["\'][^>]*>\s*'
    r'([^<]{1,60}?)\s*</span>', re.S | re.I)
# 兜底：容器里先出现的是图标/别的标签时，直接取容器内第一段文本
_RE_XC_CARD_MODEL_LOOSE = re.compile(
    r'<span\b[^>]*class=["\'][^"\']*(?:mt-1|text-subtle)[^"\']*["\'][^>]*>(.*?)</span>',
    re.S | re.I)
_RE_XC_CARD_DATE = re.compile(
    r'^\s*(?:\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|\d{1,4}\s*(?:P|V|张|图|photos?))\s*$', re.I)


def _xc_card_path():
    base = os.environ.get('LOCALAPPDATA') or os.path.expanduser('~')
    return os.path.join(base, 'WebGrabber', _XC_CARD_JSON)


def _xc_card_load():
    global _XC_CARD_CACHE
    if _XC_CARD_CACHE is not None:
        return _XC_CARD_CACHE
    d = {}
    try:
        with open(_xc_card_path(), 'r', encoding='utf-8') as f:
            obj = json.load(f)
        if isinstance(obj, dict):
            d = {str(k).lower(): str(v) for k, v in obj.items() if k and v}
    except Exception:
        pass
    _XC_CARD_CACHE = d
    return d


def register_xc_card_models(html, log=None):
    """列表页 HTML → 登记 `<photo id> -> 模特名`，返回本次新增/更新条数

    只认「卡片第二行」这个结构化位置，绝不用第一行标题去猜，避免把作品名当人名。
    """
    if not html or '/photo/' not in html:
        return 0
    found = {}
    for m in _RE_XC_CARD_A.finditer(html):
        pid, inner = m.group(1).lower(), m.group(2)
        mm = _RE_XC_CARD_MODEL.search(inner) or _RE_XC_CARD_MODEL_LOOSE.search(inner)
        if not mm:
            continue
        name = _html.unescape(_RE_TAG_STRIP.sub(' ', mm.group(1))).strip()
        name = re.sub(r'\s+', ' ', name).strip(' -–—_·:：,，')
        if not name or len(name) > 40 or _RE_XC_CARD_DATE.match(name):
            continue
        found[pid] = name
    if not found:
        return 0
    with _XC_CARD_LOCK:
        d = _xc_card_load()
        changed = 0
        for k, v in found.items():
            if d.get(k) != v:
                d[k] = v
                changed += 1
        if len(d) > _XC_CARD_MAX:
            keep = list(d.items())[-_XC_CARD_MAX:]
            d.clear()
            d.update(keep)
        if changed:
            try:
                p = _xc_card_path()
                os.makedirs(os.path.dirname(p), exist_ok=True)
                tmp = p + '.tmp'
                with open(tmp, 'w', encoding='utf-8', newline='') as f:
                    json.dump(d, f, ensure_ascii=False, sort_keys=True)
                os.replace(tmp, p)
            except Exception:
                pass
    if log and changed:
        try:
            log('  列表页模特名: 登记 %d 条（累计 %d）' % (changed, len(_xc_card_load())))
        except Exception:
            pass
    return changed


def card_model(url):
    """按详情页 url 的 photo id 查列表页登记的模特名；没有返回 ''"""
    if not url:
        return ''
    m = re.search(r'/(?:photo|photos)/(?:id-)?([0-9a-fA-F]{6,})', url)
    if not m:
        return ''
    try:
        return _xc_card_load().get(m.group(1).lower(), '') or ''
    except Exception:
        return ''


def model_name(page_html, url=''):
    """取「模特名」——只认真凭实据，取不到返回 ''（调用方回落到「未识别模特」）"""
    h = page_html or ''
    key = site_of(url)

    if key == 'xchina':
        # 1) 模特主页标题直接写着「模特：xiuren白露」
        mt = re.search(r'<title[^>]*>(.*?)</title>', h, re.S | re.I)
        if mt:
            mm = _RE_MODEL_LABEL.search(_RE_TAG_STRIP.sub(' ', mt.group(1)))
            if mm:
                return mm.group(1)
        # 2) 面包屑最后一项（相册页最准）
        name = _xc_model(h, url)
        if name:
            return name
        # 3) 相册页的模特胶囊链接（面包屑都没有时才用，可能是推荐位）
        for seg in _RE_XC_MODEL_LINK.findall(h):
            name = re.sub(r'\s+', ' ', _RE_TAG_STRIP.sub(' ', seg)).strip()
            if 2 <= len(name) <= 30 and name not in ('模特', '查看模特全部作品'):
                return name
        return ''

    mt = re.search(r'<title[^>]*>(.*?)</title>', h, re.S | re.I)
    title = clean_title(_RE_TAG_STRIP.sub('', mt.group(1)) if mt else '', url)

    if key == '4khd':
        return _4k_model_from_title(title)

    # 显式标签优先（部分站详情页会写「模特：xxx」）
    mm = _RE_MODEL_LABEL.search(_RE_TAG_STRIP.sub(' ', h)[:30000])
    if mm:
        return mm.group(1)

    if key == 'lesmao':
        return _model_from_title(title)

    # 不认识的站：标题没有任何可信的模特线索，不猜
    return ''


# 套图名：标题里常写成 `<模特>《私购流出》（Vol. 0332） - 私购流出 - 小黄书`，
# 第三层目录只要「系列 + 期号」，别把模特名和重复的分类名再抄一遍。
_RE_BOOK_TITLE = re.compile(r'《([^》]{1,120})》')
_RE_VOL_NO = re.compile(r'(Vol|No|NO|VOL)\.?\s*[Nn]?\s*(\d{1,5})', re.I)


def _xc_title_body(t, series='', model=''):
    """标题 → 第 4 层（套图层）名

    例：`会员花絮 八木芽子 战术套装 - 国模套图` → `战术套装`
        `杨晨晨Yome 白裙 - 秀人网`             → `白裙`
        `娜比 - 秀人网`                        → ''（剥完只剩模特名，回退合集名）
    """
    s = _RE_VOL_PAREN.sub('', str(t or '')).strip(' -–—_')
    seg = re.split(r'\s+[-–—]\s+', s)
    if len(seg) >= 2:
        s = ' - '.join(seg[:-1])
    s = s.strip(' -–—_')
    if model and s.lower().startswith(model.lower()):
        s = s[len(model):].strip(' -–—_·:：')
    toks = [x for x in s.split() if x and x != model]
    while toks and toks[0] in _XC_LEAD_NOISE:
        toks.pop(0)
    s = ' '.join(toks).strip(' -–—_·:：')
    # `蠢沫沫《学妹的兼职》` → `学妹的兼职`，书名号不进目录名
    if s.startswith('《') and s.endswith('》') and len(s) > 2:
        s = s[1:-1].strip()
    if not s or s in (series, model):
        return ''
    return s


def set_title(title, url='', model='', page_html=''):
    """第三层目录名：优先「系列名 + 期号」，否则用清理后的整条标题"""
    t = clean_title(title, url)
    if not t:
        # 列表页没给标题时，详情页的 h1 就是书名（JSON-LD 页面常走这条）
        mh = _RE_XC_H1.search(page_html or '')
        if mh:
            t = clean_title(_html.unescape(_RE_TAG_STRIP.sub(' ', mh.group(1))), url)
    if not t:
        return _xc_fallback_album(url, title, model)
    if model and (t == model or re.sub(r'^(?:模特|Model)\s*[:：]\s*', '', t) == model):
        return _xc_fallback_album(url, title, model)
    if site_of(url) == 'xchina':
        # 合集名 + 期号：`私购流出 Vol.08996` / `秀人网`
        _, series, vol, album = _xc_meta(page_html, url, title)
        if album:
            # 街拍类合集 / 书名号内的套图名
            return _join_album_vol(album, vol)
        if vol:
            return 'Vol.%s' % vol
        if album:
            return album
        if series:
            if vol:
                return '%s Vol.%s' % (series, vol)
            # v4.2.5：没有期号时**别直接拿合集名当套图名** —— 那会让第 4 层退化成
            # 「全部」，同一个模特同一个合集下的多本套图全撞进一个目录（实测 305 个
            # 文件混在一起）。改成从标题里剥出真正的套图名，剥不出来才回退合集名。
            body = _xc_title_body(t, series, model)
            return body or series
        body = _RE_VOL_PAREN.sub('', t).strip(' -–—_')
        if model and body.lower().startswith(model.lower()):
            body = body[len(model):].strip(' -–—_')
        body = re.split(r'\s+[-–—]\s+', body)[0].strip() if body else ''
        if body:
            return body
        # 只剩一个期号可用（`杨晨晨Yome（Vol. 08996）` 摘掉模特名后为空）
        if vol:
            return 'Vol.%s' % vol
    m_series = _RE_BOOK_TITLE.search(t)
    series = (m_series.group(1) or '').strip() if m_series else ''
    m_vol = _RE_VOL_NO.search(t)
    if series:
        # 去掉尾部重复的分类名：`SM白い縄《书籍扫描》 - 书籍扫描`
        t = re.sub(r'\s*[-–—]\s*%s\s*$' % re.escape(series), '', t)
        if m_vol:
            tag = 'Vol' if m_vol.group(1).lower().startswith('vol') else 'No'
            return '%s %s.%s' % (series, tag, m_vol.group(2))
        return series
    # 没有《》系列名：把开头重复的模特名摘掉（4KHD 标题是「模特名 + 作品名」）
    if model:
        base = re.sub(r'\s*\(.*?\)\s*$', '', model).strip()
        for cand in (model, base):
            if cand and t.lower().startswith(cand.lower()):
                t = t[len(cand):].lstrip(' -–—_·:：')
                break
        if not t.strip():
            return _xc_fallback_album(url, title, model)
    # xchina 把 photo-series 分类挂在标题最后：`SM白い縄 - 书籍扫描`
    seg = re.split(r'\s+[-–—]\s+', t)
    if len(seg) >= 2 and len(seg[-1]) <= 16:
        t = ' - '.join(seg[:-1])
    return t or 'untitled'


_RE_SERIES_VOL = re.compile(
    r'^\s*([^\[\]（）()]{1,24}?)\s+((?:Vol|No)\.?\s*[Nn]?\s*\d{1,5}.*)$', re.I)


def split_series(name):
    """把 `私购流出 Vol.11185` 拆成 ('私购流出', 'Vol.11185')；拆不开返回 ('', 原名)"""
    s = re.sub(r'\s+', ' ', str(name or '')).strip()
    m = _RE_SERIES_VOL.match(s)
    if not m:
        return '', s
    return m.group(1).strip(), m.group(2).strip()


# ===== 2026-12-06 站点自定义目录规则（layout templates）=====
# 需求：「能单独针对这网站制定储存规则吗」。
# 硬编码的三层结构改一次就得重新打包，所以把「目录结构」抽成配置：
#
#   %USERPROFILE%\.scrapling_grabber_layouts.json
#   {
#     "_doc": "...",
#     "mzitu":  "{site}/{model}/{date} {photos_p} {id}",
#     "xchina": "{site}/{model}/{title}"
#   }
#
# 没配的站点完全走原来的逻辑，行为零变化；配了就用模板渲染，`/` 或 `\` 都当分层。
LAYOUT_CONFIG_PATH = os.path.join(os.path.expanduser('~'), '.scrapling_grabber_layouts.json')

_LAYOUT_LOCK = threading.Lock()
_LAYOUT_CACHE = {'mtime': None, 'data': {}}


def layout_config(reload=False):
    """读目录规则配置（按 mtime 自动失效，改完 JSON 不用重启程序）"""
    p = LAYOUT_CONFIG_PATH
    try:
        mt = os.path.getmtime(p)
    except Exception:
        return {}
    with _LAYOUT_LOCK:
        if not reload and _LAYOUT_CACHE.get('mtime') == mt:
            return _LAYOUT_CACHE.get('data') or {}
    data = {}
    try:
        with open(p, 'r', encoding='utf-8-sig') as f:
            raw = json.load(f)
        if isinstance(raw, dict):
            for k, v in raw.items():
                k = str(k or '').strip().lower()
                if not k or k.startswith('_'):
                    continue          # `_doc` 这类是注释，不是站点
                if isinstance(v, str) and v.strip():
                    data[k] = v.strip()
    except Exception:
        data = {}
    with _LAYOUT_LOCK:
        _LAYOUT_CACHE['mtime'] = mt
        _LAYOUT_CACHE['data'] = data
    return data


def site_photo_cap(site_key, default=0):
    """该站点每套最多抓多少张（0 = 不限）。

    配置在目录规则文件（~/.scrapling_grabber_layouts.json）的 `_limits` 段：
        { "_doc": "...", "_limits": { "yase": 0 }, "mzitu": "{site}/{model}" }
    这样用户想给某个站限张数不用重新打包，界面上也能改。
    """
    key = str(site_key or '').strip().lower()
    if not key:
        return default
    try:
        with open(LAYOUT_CONFIG_PATH, 'r', encoding='utf-8-sig') as f:
            raw = json.load(f)
    except Exception:
        return default
    lim = (raw or {}).get('_limits') if isinstance(raw, dict) else None
    if not isinstance(lim, dict):
        return default
    for k, v in lim.items():
        if str(k or '').strip().lower() != key:
            continue
        try:
            n = int(v)
        except Exception:
            return default
        return max(0, n)
    return default


def site_cap_default(site_key):
    """站点在「配置里没写 _limits」时的默认张数上限（0 = 不限）。

    为什么单独一个函数：yase 的上限以前只硬编码在抓取函数里，界面那边用
    site_photo_cap(key, 0) 显示 → 输入框和实际抓取用两套值。
    现在界面和抓取共用这张表，显示值 = 生效值。
    yase 默认 0（整套全抓），要截断就自己在界面上填数字。
    """
    return {'yase': YASE_MAX_PHOTOS}.get(str(site_key or '').strip().lower(), 0)


def layout_template(url='', site_key=''):
    """该站点生效的模板；先按站点 key 找，再按域名找，都没有返回 ''"""
    try:
        cfg = layout_config()
    except Exception:
        return ''
    key = (site_key or site_of(url) or '').strip().lower()
    if key and key in cfg:
        return cfg[key]
    try:
        host = (urlsplit(url or '').netloc or '').lower().split(':')[0]
    except Exception:
        return ''
    if host.startswith('www.'):
        host = host[4:]
    return cfg.get(host, '')


class _LayoutDict(dict):
    """模板变量查不到时**原样保留** `{xxx}`

    故意不替换成空串：写错变量名（`{modle}`）会在目录名里明晃晃留一个
    `{modle}`，用户一眼就看见；替换成空串则是目录悄悄塌一层，最难查。
    """

    def __missing__(self, key):
        return '{%s}' % key


_LAYOUT_LAYER_SPLIT = re.compile(r'[\\/]+')


def render_layout(tpl, ctx):
    """`{site}/{model}/{date}` → ['颜值即正义', '文子oil', '2026-12-06 8P 283']

    - `\\` 与 `/` 都当分层符（Windows 用户习惯反斜杠）
    - 渲染后为空的层直接丢掉（模特名没取到时不留一层空目录）
    - 层内连续空白压成一个空格；不做非法字符替换，交给调用方 safe_dirname
    """
    t = str(tpl or '').strip()
    if not t:
        return []
    try:
        s = t.format_map(_LayoutDict(ctx or {}))
    except Exception:
        return []
    out = []
    for seg in _LAYOUT_LAYER_SPLIT.split(s):
        seg = re.sub(r'\s+', ' ', seg).strip(' .')
        if seg:
            out.append(seg)
    return out


def layout_ctx_for(site_key, parts, page_html='', url='', title=''):
    """给模板准备变量。

    思路：先用「默认逻辑」算出 parts（站名/模特/套图），把它映射成
    site/model/title，再补站点特有的 date/photos/id —— 模板与默认逻辑
    共用同一套解析，不重复实现一遍。

    可用变量：
        {site}     站名（显示名，如 颜值即正义）
        {model}    模特名（取不到为空 → 该层自动消失）
        {title}    默认逻辑算出来的套图文件夹名
        {date}     YYYY-MM-DD      {ymd} YYYYMMDD
        {year} {month} {day}
        {photos}   张数（数字）    {photos_p} 8P（0 张时为空）
        {id}       组号/相册 ID
        {host}     域名（不含 www.）
        {site_key} 站点标识（mzitu / xchina …）
    """
    parts = [str(p) for p in (parts or []) if str(p or '').strip()]
    site = parts[0] if parts else ''
    # v4.2.20：默认只有两层（站名/套图，如亚色图库、e-hentai）时，第二层就是套图名。
    # 以前这里留空，导致用户给这类站点配 {site}/{model} 会渲染成一层 → 所有套图挤一起。
    if len(parts) >= 3:
        model, folder = parts[1], parts[-1]
    elif len(parts) == 2:
        model, folder = parts[1], parts[1]
    else:
        model, folder = '', (parts[-1] if parts else '')
    ctx = {'site': site, 'model': model, 'title': folder, 'folder': folder,
           'date': '', 'ymd': '', 'year': '', 'month': '', 'day': '',
           'photos': '', 'photos_p': '', 'id': '',
           'host': '', 'site_key': site_key or ''}
    try:
        host = (urlsplit(url or '').netloc or '').lower().split(':')[0]
        ctx['host'] = host[4:] if host.startswith('www.') else host
    except Exception:
        pass

    if site_key == 'mzitu':
        g = mz_parse_group(page_html or '')
        day = str(g.get('published_at') or '')[:10]
        if len(day) == 10 and day[4] == '-' and day[7] == '-':
            ctx['date'] = day
            ctx['ymd'] = day.replace('-', '')
            ctx['year'], ctx['month'], ctx['day'] = day[:4], day[5:7], day[8:10]
        n = int(g.get('image_count') or 0)
        if n > 0:
            ctx['photos'] = str(n)
            ctx['photos_p'] = '%dP' % n
        ctx['id'] = str(g.get('id') or '')
        if not ctx['model'] and g.get('nickname'):
            ctx['model'] = clean_model(g['nickname'])
    else:
        m = re.search(r'/(?:album|photos?|post|thread|gallery|model)[/_\-]?(\d{3,})',
                      url or '', re.I)
        if m:
            ctx['id'] = m.group(1)
    return ctx


def flat_name_prefix(url, parts, page_html='', title=''):
    """两层目录（没有独立的「套图」层）时，给图片文件名加的前缀。

    v4.2.19：用户要「网站 / 模特」两层。但文件名固定是 `img_001.jpg`，
    同一个模特的两套图落进同一个目录 → 后一套直接覆盖前一套（静默丢图）。
    所以层数不足 3 时给文件名加套图标识：`283_img_001.jpg`。

    返回 `''` 表示不需要前缀（正常三层 / 没配模板），行为完全不变。
    """
    try:
        tpl = layout_template(url or '')
        if not tpl:
            return ''
        if len([p for p in (parts or []) if str(p or '').strip()]) >= 3:
            return ''
        ctx = layout_ctx_for(site_of(url or ''), parts,
                             page_html or '', url or '', title or '')
    except Exception:
        return ''
    # 组号最好认；没有组号就用日期，最后才退回标题
    for k in ('id', 'ymd', 'date'):
        v = str(ctx.get(k) or '').strip()
        if v:
            v = safe_dirname(v, fallback='', limit=24)
            if v:
                return v + '_'
    v = safe_dirname(str(title or ctx.get('title') or ''), fallback='', limit=24)
    return (v + '_') if v else ''


def save_subpath(page_html, url, title=''):
    """拼保存路径（尚未 sanitize，调用方再走 safe_dirname）

    v4.2.17：先算默认 parts，再让「站点目录模板」接管（配置见 layout_config）。
    """
    parts = _save_subpath_default(page_html, url, title)
    try:
        tpl = layout_template(url)
        if tpl:
            got = render_layout(tpl, layout_ctx_for(site_of(url), parts,
                                                    page_html, url, title))
            # 至少两层（站名 + 一层内容）：渲染成一层说明模板里全是取不到的变量，
            # 所有套图会挤进同一个目录 → 宁可回退默认
            if got and len(got) >= 2:
                return got
    except Exception:
        pass
    return parts


def _save_subpath_default(page_html, url, title=''):
    """拼保存路径（尚未 sanitize，调用方再走 safe_dirname）

    v4.2.8：固定**三层** `站名 / 模特名 / 套图文件夹`
        小黄书xChina\\朱可儿\\私购流出 Vol.10934
        小黄书xChina\\八木芽子\\国模套图 战术套装
        蕾丝猫\\鱼子酱\\XiuRen 秀人 Vol.n560 鱼子酱蕾丝文胸开衩长裙

    用户 2026-12-04 定稿：四层（中间多一个「合集/分类」层）太深太乱，压回三层。
    第三层沿用 `set_title()` 这套「原来的命名方式」（合集+期号 / 书名 / 标题派生），
    但把站名后缀与模特名前缀剥掉 —— 这两样已经各自占了一层路径，名字里再带一遍纯属重复。
    合集不再单独占层，能带上就并进文件夹名；固定串一律不许当文件夹名（会覆盖图）。
    e-hentai 没有模特概念，仍是两层 `E-Hentai\\<画廊名>`。
    """
    site = site_name(url)
    # v4.2.3：e-hentai 没有「模特」概念，一个画廊就是一个目录：E-Hentai\<画廊名>
    if site_of(url) == 'ehentai':
        return [site, clean_title(title, url) or '未命名画廊']
    # 2026-12-06：mzitu 的「模特」来自接口字段 blogger.nickname，页面本身没有 <h1>
    if site_of(url) == 'mzitu':
        g = mz_parse_group(page_html or '')
        model = clean_model(g['nickname']) or _NO_MODEL_DIR
        folder = (title or '').strip() or mz_folder_name(g['id'], g['nickname'],
                                                         g['image_count'], g['published_at'])
        return [site, model, folder]
    # 2026-12-07：亚色图库没有模特页，标题里的模特名位置不固定，硬切会把
    # 「日本寫真集」当人名。这里只给两层「站名 / 套图标题」，一套一个目录，不冲突。
    if site_of(url) == 'yase':
        a = yase_parse_album(page_html or '')
        folder = yase_folder_name((title or '').strip() or a['title'])
        return [site, folder]
    # v4.2.9：列表页卡片第二行（结构化、覆盖率最高）优先，
    # 详情页 /model/ 胶囊与标题猜测依次降为兜底。
    model = clean_model(card_model(url) or model_name(page_html, url)) or _NO_MODEL_DIR
    # v4.2.8：文件夹名直接由「原来的整条标题」派生，只去掉站名后缀 / 模特名 / 尾部分类。
    # 用户对照：慕慕Momo《蛙吹梅雨 学生服 Asui Tsuyu》 - 国模套图 - 小黄书 xChina
    #        → 小黄书xChina\慕慕Momo\《蛙吹梅雨 学生服 Asui Tsuyu》
    raw = title or ''
    if not raw:
        mh = _RE_XC_H1.search(page_html or '')
        if mh:
            raw = _html.unescape(_RE_TAG_STRIP.sub(' ', mh.group(1))).strip()

    if site_of(url) == 'xchina':
        _m, series, vol, album = _xc_meta(page_html, url, title)
        series = (series or '').strip('《》〈〉【】〖〗 ')
        if not series and not album:
            # 页面没给面包屑（详情页抓失败 / 只给了标题）：退回标题解析，
            # 把「模特《书名》」里的模特补出来，别让第二层落成「未识别模特」。
            _tm, _tb = _xc_title_split(clean_title(title, url))
            if _tm and model == _NO_MODEL_DIR:
                model = _tm
        return [site, model, _xc_flat_folder(raw, model, series, url, title, vol)]

    return [site, model, _xc_flat_folder(raw, model, '', url, title, '')]



def normalize_asset(url):
    """把「站点主域下的资源路径」换到图片 CDN 上（老 HTML 里会写 xchina.co/photos/…）"""
    try:
        sp = urlsplit(url)
    except Exception:
        return url
    host = (sp.netloc or '').lower()
    if host in XC_SITE_HOSTS and re.match(r'^/(?:photos|video-posters|hls|cover)/', sp.path):
        return urlunsplit((sp.scheme or 'https', 'img.xchina01.com', sp.path, sp.query, ''))
    return url


def album_info(page_html, url=''):
    """解析相册页：相册 ID / 图片张数 / 视频个数 / 编号位宽 / 标题 / 标签"""
    info = {'site': 'xchina', 'album': '', 'photos': 0, 'videos': 0, 'width': 0,
            'dir': 'photos', 'title': '', 'tags': [], 'kind': 'album', 'evidence': ''}
    if not page_html:
        return info
    h = page_html
    if site_of(url) == 'lovecutes':
        return _lc_album_info(h, url)
    if site_of(url) == 'mfsft':
        return _mfsft_album_info(h, url)
    if site_of(url) == 'xiaojiejie':
        return _xjj_album_info(h, url)
    if site_of(url) == 'wnacg':
        return _wn_album_info(h, url)
    if site_of(url) == 'lesmao':
        return _ls_album_info(h, url)
    if site_of(url) == '4khd':
        return _4k_album_info(h, url)
    if site_of(url) == 'mzitu':
        # 这个站的「页面」其实是 /api/groups/<id> 的 JSON，直接读里面的 image_count
        return mz_album_info(h, url)
    if site_of(url) == 'yase':
        return yase_album_info(h, url)

    m = _RE_ALBUM_ID.search(url or '')
    if m:
        info['album'] = m.group(1)

    # 张数：先看徽标（准），再看看图页标题（(1/66)），最后数预览条数
    b = _RE_BADGE.search(h) or _RE_BADGE_LOOSE.search(h)
    if b:
        info['photos'] = int(b.group(1))
        info['videos'] = int(b.group(2) or 0)
        info['evidence'] = 'badge=%sP%s' % (b.group(1), ('+%sV' % b.group(2)) if b.group(2) else '')
    else:
        vt = _RE_VIEWER_TITLE.search(h)
        if vt:
            info['photos'] = int(vt.group(2))
            info['evidence'] = 'viewer-title=%s/%s' % (vt.group(1), vt.group(2))

    # 预览图：只用「属于本相册」的那批。详情页底部会混入相关推荐的预览，
    # 直接取 prevs[0] 会拿到别人的重名（进而把位宽和目录前缀都推错）。
    prevs = _RE_PREVIEW.findall(h)
    mine = [p for p in prevs if info['album'] and p[1] == info['album']]
    if not mine and prevs and not info['album']:
        mine = prevs
    if mine:
        info['dir'] = mine[0][0]           # photos / photos2，原图必须跟着这个前缀
        info['width'] = len(mine[0][2])    # 编号位宽
        if not info['album']:
            info['album'] = mine[0][1]
        if not info['photos']:
            info['photos'] = len(mine)
            info['evidence'] = 'preview-count=%d' % len(mine)
    if not info['width']:
        info['width'] = 5

    # 视频：data-inline-videos 最准
    vids = inline_videos(h)
    if vids:
        info['videos'] = max(info['videos'], len(vids))

    # 标题 / 标签（只用于文件夹命名和日志，取不到不影响抓图）
    mt = re.search(r'<h1[^>]*>(.*?)</h1>', h, re.S)
    if mt:
        info['title'] = re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', '', mt.group(1))).strip()[:120]
    info['tags'] = [re.sub(r'<[^>]+>', '', x).strip()
                    for x in re.findall(r'<a[^>]+href="/photos/tag/[^"]+"[^>]*>([^<]+)</a>', h)][:20]
    return info


def inline_videos(page_html):
    """相册内嵌视频直链（data-inline-videos 里是 JSON，HTML 实体转义过）"""
    out = []
    if not page_html:
        return out
    for raw in _RE_INLINE_VIDEOS.findall(page_html):
        try:
            arr = json.loads(_html.unescape(raw))
        except Exception:
            continue
        if isinstance(arr, list):
            for it in arr:
                src = it.get('src') if isinstance(it, dict) else None
                if src and src not in out:
                    out.append(src)
    for src in _RE_VIDEO_TAG.findall(page_html):
        if src not in out:
            out.append(src)
    return out


def _lc_album_info(page_html, url=''):
    """lovecutes 详情页信息：标题 / 声明张数 / 声明视频数（只做展示，不参与拼地址）"""
    info = {'site': 'lovecutes', 'album': '', 'photos': 0, 'videos': 0, 'width': 0,
            'dir': '', 'title': '', 'tags': [], 'kind': 'album', 'evidence': ''}
    h = page_html or ''
    mt = re.search(r'<title[^>]*>(.*?)</title>', h, re.S | re.I)
    raw = re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', '', mt.group(1))).strip() if mt else ''
    title = re.sub(r'\s*[-–|]\s*爱妹子\s*$', '', raw).strip()
    title = re.sub(r'^第\s*\d+\s*页\s*[-–]\s*', '', title)
    info['title'] = title[:120]
    m = _RE_LC_BADGE.search(info['title'])
    if m:
        info['photos'] = int(m.group(1))
        info['videos'] = int(m.group(2) or 0)
        info['evidence'] = 'title-badge=%sP%s' % (
            m.group(1), ('+%sV' % m.group(2)) if m.group(2) else '')
    ma = re.search(r'/article/(\d+)', url or '')
    if ma:
        info['album'] = 'article-%s' % ma.group(1)
    return info


def lc_gallery_images(page_html, url=''):
    """lovecutes 详情页「正文图库」里的原图（只认 article#image-gallery 段）

    详情页页脚有 20 多张推荐位 __cover.jpg，通用提取会把它们一起收进来
    （实测 192P 的帖子第 1 页只该有 10 张，通用逻辑给了 38 张）。这里按段落圈定。
    """
    out = []
    if not page_html:
        return out
    m = _RE_LC_GALLERY.search(page_html)
    if not m:
        return out
    for raw in _RE_LC_IMG.findall(m.group(1)):
        u = _html.unescape(raw).strip()
        if not u or _RE_LC_IMG_JUNK.search(u):
            continue
        full = urljoin(url or '', u)
        if full not in out:
            out.append(full)
    return out


def _mfsft_album_info(page_html, url=''):
    """mfsft 详情页信息：标题 / 编号（张数不写在页面上，只能靠翻页数出来）"""
    info = {'site': 'mfsft', 'album': '', 'photos': 0, 'videos': 0, 'width': 0,
            'dir': '', 'title': '', 'tags': [], 'kind': 'album', 'evidence': ''}
    h = page_html or ''
    mt = re.search(r'<h1[^>]*>(.*?)</h1>', h, re.S | re.I)
    raw = re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', '', mt.group(1))).strip() if mt else ''
    info['title'] = re.sub(r',?\s*P\.?\s*\d+\s*$', '', raw).strip()[:120]
    try:
        path = urlsplit(url or '').path
    except Exception:
        path = ''
    m = _RE_MFSFT_PAGER.match(path)
    if m:
        info['album'] = m.group('base').rsplit('/', 1)[-1]
    return info


def mfsft_gallery_images(page_html, url=''):
    """mfsft 详情页「正文图区」(#picg) 里的 5 张原图

    详情页在 #picg 之后紧跟一批 <link rel='prefetch' href='...jpg'>，那是**下一页**的图；
    通用提取（img 标签 + 引号内 .jpg 正则）会把它们一起算成本页内容，
    于是第 1 页变 10 张、第 2 页的图被提前下一遍。这里按段落圈定，只留 #picg 内的 img。
    """
    out = []
    if not page_html:
        return out
    m = _RE_MFSFT_PICG.search(page_html)
    if not m:
        return out
    tail = page_html[m.end():]
    # 图区到下一个 <script> 为止（picg 里只有 slide/a/img，不含 script）
    cut = tail.lower().find('<script')
    seg = tail[:cut] if cut > 0 else tail[:8000]
    for raw in _RE_MFSFT_IMG.findall(seg):
        u = _html.unescape(raw).strip()
        if not u or u.startswith('data:'):
            continue
        if '/themes/' in u or 'timg.gif' in u.lower():
            continue
        full = urljoin(url or '', u)
        if full not in out:
            out.append(full)
    return out


def _xjj_album_info(page_html, url=''):
    """xiaojiejie 详情页信息（页面是 REST API 拼出来的，标题在 h1/title 里）"""
    info = {'site': 'xiaojiejie', 'album': '', 'photos': 0, 'videos': 0, 'width': 0,
            'dir': '', 'title': '', 'tags': [], 'kind': 'album', 'evidence': ''}
    h = page_html or ''
    mt = re.search(r'<h1[^>]*>(.*?)</h1>', h, re.S | re.I) or re.search(
        r'<title[^>]*>(.*?)</title>', h, re.S | re.I)
    raw = re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', '', mt.group(1))).strip() if mt else ''
    info['title'] = _html.unescape(raw)[:120]
    m = _RE_XJJ_POST.match((urlsplit(url or '').path) if url else '')
    if m:
        info['album'] = 'post-%s' % m.group(1)
    return info


def _wn_album_info(page_html, url=''):
    """wnacg 相册页信息：标题 / aid（张数只能数看图页链接）"""
    info = {'site': 'wnacg', 'album': '', 'photos': 0, 'videos': 0, 'width': 0,
            'dir': '', 'title': '', 'tags': [], 'kind': 'album', 'evidence': ''}
    h = page_html or ''
    mt = re.search(r'<title[^>]*>(.*?)</title>', h, re.S | re.I)
    raw = re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', '', mt.group(1))).strip() if mt else ''
    raw = re.sub(r'\s*-\s*紳士漫畫.*$', '', raw).strip()
    info['title'] = _html.unescape(raw)[:120]
    m = _RE_WN_PAGER.match(urlsplit(url or '').path)
    if m:
        info['album'] = m.group('aid')
    views = view_pages(h, url)
    if views:
        info['photos'] = len(views)
        info['evidence'] = 'view-links=%d' % len(views)
    return info


def view_pages(page_html, url=''):
    """wnacg 相册页上的「看图页」链接（每个链接 = 一张原图）

    相册页本身只有 ~9KB 的缩略图，原图必须进看图页取带签名的直链。
    """
    out = []
    if not page_html:
        return out
    for href in _RE_WN_VIEW.findall(page_html):
        full = urljoin(url or '', _html.unescape(href))
        if full not in out:
            out.append(full)
    return out


def full_from_view(page_html, url=''):
    """wnacg 看图页 → 原图直链（#picarea 的 src，可能是 //img5.qy0.ru/... 协议相对）"""
    if not page_html:
        return ''
    m = _RE_WN_PICAREA.search(page_html) or _RE_WN_PICAREA_ALT.search(page_html)
    if not m:
        return ''
    u = _html.unescape(m.group(1)).strip()
    if not u or u.startswith('data:'):
        return ''
    if u.startswith('//'):
        u = 'https:' + u
    return urljoin(url or '', u)


def wp_post_api(url):
    """WordPress 详情页 → REST API 地址（xiaojiejie 的详情页会 301 死循环，只能走 API）

    返回 (api_url, post_id)；不是本站/不是详情页返回 (None, '')。
    """
    if site_of(url) != 'xiaojiejie':
        return None, ''
    try:
        sp = urlsplit(url)
    except Exception:
        return None, ''
    m = _RE_XJJ_POST.match(sp.path or '')
    if not m:
        return None, ''
    pid = m.group(1)
    return '%s://%s/wp-json/wp/v2/posts/%s' % (sp.scheme or 'https', sp.netloc, pid), pid


def wp_post_html(payload, url=''):
    """把 REST API 的 post JSON 拼成「抓取器认得的详情页 HTML」

    只需要三件事：<h1> 标题（文件夹命名）、正文 <div id='content'>（图片全在里面）。
    正文里的 <img src> 已经是 /wp-content/uploads/ 原图，通用提取直接就能吃。
    """
    if not isinstance(payload, dict):
        return ''
    title = _html.unescape(re.sub(r'<[^>]+>', '',
                                  (payload.get('title') or {}).get('rendered', '') or '')).strip()
    body = (payload.get('content') or {}).get('rendered', '') or ''
    if not body:
        return ''
    return ('<html><head><meta charset="utf-8"><title>%s</title></head><body>'
            '<div class="b"><h1>%s</h1></div><div id="content">%s</div>'
            '</body></html>' % (_html.escape(title), _html.escape(title), body))


def page_url(base, n):
    """把 pager_state 给的 base 拼成第 n 页的**路径**；不适用返回 None（交回调用方默认规则）

    mfsft 两种分页都是 `<base>_<n>.html`：列表 /gaoqing/tulie/2 → 2_2.html，
    详情 /gaoqing/photo/<日期>/<id> → <id>_2.html。其它站点一律返回 None。
    """
    b = (base or '').rstrip('/')
    if not b:
        return None
    if re.match(r'^/gaoqing/(?:tulie/\d+|photo/\d+/\d+)$', b):
        return '%s_%d.html' % (b, int(n))
    m = re.match(r'^/photos-index-aid-(\d+)$', b)
    if m:
        return '/photos-index-page-%d-aid-%s.html' % (int(n), m.group(1))
    m = re.match(r'^/albums-index-cate-(\d+)$', b)
    if m:
        return '/albums-index-page-%d-cate-%s.html' % (int(n), m.group(1))
    # lesmao：/thread-<tid>-<page>-1.html —— 页码在第三段，第四段固定 1
    m = re.match(r'^/thread-(\d+)$', b)
    if m:
        return '/thread-%s-%d-1.html' % (m.group(1), int(n))
    # 4khd：列表 /page/2（首页本身不带 /page/1）
    if b == '/page' or b.endswith('/page'):
        return '%s/%d' % (b.rstrip('/'), int(n))
    return None





def strict_images(page_html, url=''):
    """「只要正文图」的严格提取入口；不适用返回 None（调用方保留通用结果）

    · lovecutes：只取 article#image-gallery 里的 10 张原图（页脚塞满推荐位）
    · mfsft    ：只取 #picg 里的 5 张（后面紧跟的 prefetch 是下一页的图）
    """
    site = site_of(url)
    if site == 'lovecutes':
        if '/article/' not in (url or ''):
            return None
        return lc_gallery_images(page_html, url) or None
    if site == 'mfsft':
        if not _RE_MFSFT_PAGER.match(urlsplit(url or '').path):
            return None
        return mfsft_gallery_images(page_html, url) or None
    if site == 'lesmao':
        if not _RE_LS_THREAD.match(urlsplit(url or '').path or ''):
            return None
        return ls_gallery_images(page_html, url) or None
    if site == '4khd':
        if not _RE_4K_POST.match(urlsplit(url or '').path or ''):
            return None
        return fourkhd_gallery_images(page_html, url) or None
    return None


def expand_images(page_html, url='', want_video=True):
    """按站点命名规律，把「页面只给了一部分」的图补全

    只在识别为 xchina 且拿得到相册 ID / 张数时生效；正常站点返回 []。
    返回的是**原图**直链，调用方仍需自行校验文件头（越界编号会回 200 + HTML）。
    """
    # lovecutes 每页 10 张原图全都写在 HTML 里，不需要按命名推导；
    # 它的图片走 /static/images/<日期>/<slug>/xxx-001.jpg，套 xchina 的 CDN 规律只会造出假地址
    # mfsft / xiaojiejie 同理：图片地址毫无规律（hash 文件名），只能逐页翻、逐帖取
    if site_of(url) in ('lovecutes', 'mfsft', 'xiaojiejie', 'lesmao'):
        return []
    info = album_info(page_html, url)
    album = info['album']
    if not album or not info['photos']:
        return []
    total = min(int(info['photos']), MAX_PHOTOS)
    if total <= 0:
        return []
    w = max(1, int(info['width'] or 5))
    d = info.get('dir') or 'photos'      # photos / photos2 两种目录都存在，必须跟着页面走
    out = []
    for i in range(1, total + 1):
        out.append('https://img.xchina01.com/%s/%s/%0*d.jpg' % (d, album, w, i))
    if want_video:
        vids = inline_videos(page_html)
        if vids:
            for v in vids:
                if v not in out:
                    out.append(v)
        elif info['videos']:
            for j in range(1, min(int(info['videos']), MAX_VIDEOS) + 1):
                out.append('https://img.xchina01.com/%s/%s/%0*d.mp4' % (d, album, w, j))
    return out


def next_page_url(page_html, url=''):
    """下一页：优先 rel=next（新版站点就是这条路），再退路径式页码 +1"""
    if not page_html:
        return None
    # lovecutes：分页按钮是 <a href="#" data-page="2">，href 里没有真地址，
    # 必须由页面内 JSON 的 total_pages 推出 /type/9/page/2/、/article/<id>/page/2/
    if site_of(url) == 'lovecutes':
        base, cur, mx = pager_state(page_html, url)
        if base and mx and cur < mx:
            return urljoin(url, '%s/%d/' % (base.rstrip('/'), cur + 1))
        return None
    # mfsft：列表 /gaoqing/tulie/2_1.html、详情 /gaoqing/photo/<日期>/<id>[_n].html
    if site_of(url) == 'mfsft':
        base, cur, mx = pager_state(page_html, url)
        nxt = page_url(base, cur + 1) if base else None
        if nxt and mx and cur < mx:
            return urljoin(url, nxt)
        return None
    # wnacg：/photos-index-aid-<aid>.html ↔ /photos-index-page-<n>-aid-<aid>.html
    #         /albums-index-cate-3.html ↔ /albums-index-page-<n>-cate-3.html
    if site_of(url) == 'wnacg':
        base, cur, mx = pager_state(page_html, url)
        nxt = page_url(base, cur + 1) if base else None
        if nxt and mx and cur < mx:
            return urljoin(url, nxt)
        return None
    # lesmao 帖子页：/thread-<tid>-<n>-1.html；列表页仍交给通用逻辑（?page=N）
    if site_of(url) == 'lesmao':
        try:
            _p = urlsplit(url or '').path or ''
        except Exception:
            _p = ''
        if _RE_LS_THREAD.match(_p):
            base, cur, mx = pager_state(page_html, url)
            nxt = page_url(base, cur + 1) if base else None
            if nxt and mx and cur < mx:
                return urljoin(url, nxt)
            return None
    m = re.search(r'<a[^>]+href="([^"]+)"[^>]*\brel="next"', page_html, re.I)
    if m:
        return urljoin(url, _html.unescape(m.group(1)))
    # 没写 rel=next 时，从分页器里挑「当前页 +1」
    cur = 1
    mp = _RE_PATH_PAGER.match(urlsplit(url).path)
    base = None
    if mp:
        base, cur = mp.group('base'), int(mp.group('n'))
    else:
        base = (urlsplit(url).path or '').rstrip('/') or None
    if not base:
        return None
    for n in sorted({int(x) for x in re.findall(re.escape(base) + r'/(\d+)/?"', page_html)}):
        if n == cur + 1:
            return urljoin(url, '%s/%d' % (base, n))
    return None


def pager_state(page_html, url='', strict=True):
    """统一分页探针：返回 (base_path, cur_page, max_page)。

    一次调用同时解决三件事，GUI 的「列表翻页」和「帖内分页」共用，免得两套正则漂移：
      · cur_page  当前在第几页（?page=N / 路径式 /N / /N.html 三种形态都认）
      · max_page  分页器里出现过的最大页码（0 = 页面没给分页器）
      · base_path 去掉页码后的路径前缀，用于拼「第 N 页」地址

    strict=True（默认）时只统计**链接文字是 1~4 位纯数字**的链接 —— 分页器长这样：
        [加载所有缩略图] [1] [2] [3] [4] [下一页]
    这一条是必须的：页面上到处都有形如 /photos/<id>/43 的链接（推荐位、标签、计数），
    全页扫 href 会把 4 页的相册探成 43 页，然后一页页翻出站点的推荐/广告图。

    注意 max_page 必须取「最大值」而不是数链接个数：分页条通常只渲染首页/末页/当前页附近几页，
    数个数会把 12 页的列表误判成 5 页。
    """
    if not page_html:
        return '', 1, 0
    try:
        sp = urlsplit(url or '')
        path = sp.path or ''
    except Exception:
        return '', 1, 0
    cur = 1
    base = path.rstrip('/')
    try:
        m = re.search(r'[?&]page=(\d+)', sp.query or '', re.I)
        if m:
            cur = int(m.group(1))
    except Exception:
        pass
    # lovecutes：翻页是 /type/9/page/2/、/article/<id>/page/2/，
    # 且 ?page=N 会被忽略（实测返回同一页），只能按路径式拼
    if site_of(url) == 'lovecutes':
        m = _RE_LC_PAGER.match(path)
        if m:
            base, cur = m.group('base') + '/page', int(m.group('n'))
        else:
            base, cur = path.rstrip('/') + '/page', 1
        mx = 0
        mt = _RE_LC_TOTAL.search(page_html)
        if mt:
            try:
                mx = int(mt.group(1))
            except Exception:
                mx = 0
        if mx < 2:
            nums = [int(x) for x in _RE_LC_DATA_PAGE.findall(page_html)]
            mx = max(nums) if nums else 0
        return base, cur, mx
    # mfsft：列表 /gaoqing/tulie/2_1.html、详情 /gaoqing/photo/<日期>/<id>[_n].html
    # 两种都是 `<base>_<n>.html`，页码只存在于 `_N.html` 这种相对链接里，
    # 通用兜底会把 2_1.html 的 "2" 当成页码、把 <id> 当成页码，全错。
    if site_of(url) == 'mfsft':
        m = _RE_MFSFT_PAGER.match(path)
        if not m:
            return '', 1, 0
        base = m.group('base')
        cur = int(m.group('n') or 1)
        # 分页条里是 `<a href='<cat>_2.html'>2</a>` 这种相对地址，
        # 优先只在 pagelist 段内取；取不到再全页扫（详情页的「下一组美图」不带下划线，不会误伤）
        seg = page_html or ''
        mm = re.search(r"class\s*=\s*['\"]pagelist['\"](.*?)</div>", seg, re.S | re.I)
        if mm:
            seg = mm.group(1)
        nums = {int(x) for x in re.findall(r'_(\d{1,3})\.html', seg)}
        nums.discard(0)
        return base, cur, (max(nums) if nums else 0)
    # wnacg：/photos-index-aid-<aid>.html 与 /photos-index-page-<n>-aid-<aid>.html
    if site_of(url) == 'wnacg':
        m = _RE_WN_PAGER.match(path)
        if m:
            aid = m.group('aid')
            base = '/photos-index-aid-%s' % aid
            cur = int(m.group('n') or 1)
            nums = {int(x) for x in
                    re.findall(r'/photos-index-page-(\d{1,4})-aid-%s\.html' % aid, page_html or '')}
            nums.discard(0)
            return base, cur, (max(nums) if nums else 0)
        m = _RE_WN_LIST_PAGER.match(path)
        if m:
            cid = m.group('cid')
            base = '/albums-index-cate-%s' % cid
            cur = int(m.group('n') or 1)
            nums = {int(x) for x in
                    re.findall(r'/albums-index-page-(\d{1,4})-cate-%s\.html' % cid,
                               page_html or '')}
            nums.discard(0)
            return base, cur, (max(nums) if nums else 0)
        return '', 1, 0
    # lesmao 帖子页：/thread-<tid>-<n>-1.html —— 页码在第三段。
    # 通用兜底会把这个路径当成「没有页码」（末尾是 -1.html，前面不是 /），
    # 于是帖内翻页永远探不到页数；列表页（/?page=N）仍走通用逻辑。
    if site_of(url) == 'lesmao':
        m = _RE_LS_THREAD.match(path)
        if m:
            tid = m.group('tid')
            cur = int(m.group('n'))
            nums = {int(x) for x in
                    re.findall(r'/thread-%s-(\d+)-\d+\.html' % tid, page_html or '')}
            nums.discard(0)
            return '/thread-%s' % tid, cur, (max(nums) if nums else 0)
    # 4khd：列表 /page/<n>；详情页 /content/... 一页给完，别当成分页
    if site_of(url) == '4khd':
        if _RE_4K_POST.match(path):
            return '', 1, 0
        m = re.match(r'^(?P<base>.*?)/page/(?P<n>\d+)/?$', path)
        if m:
            base, cur = m.group('base') + '/page', int(m.group('n'))
        else:
            base, cur = path.rstrip('/') + '/page', 1
        nums = {int(x) for x in re.findall(r'/page/(\d{1,4})', page_html or '')}
        nums.discard(0)
        return base, cur, (max(nums) if nums else 0)
    # 站点专属的路径式分页（xchina 等）优先
    m = _RE_PATH_PAGER.match(path)
    if m:
        base, cur = m.group('base'), int(m.group('n'))
    else:
        # 通用兜底：/xxx/2 或 /xxx/2.html
        m = re.match(r'^(?P<base>.*?)/(?P<n>\d{1,4})(?:\.html)?/?$', path)
        if m and m.group('base'):
            base, cur = m.group('base'), int(m.group('n'))
    # 扫分页器里的所有页码
    nums = set()
    try:
        for href, inner in _RE_A_TAG.findall(page_html):
            h = _html.unescape(href).strip()
            if strict:
                # 链接文字必须是纯数字，才算「页码按钮」
                text = _html.unescape(_RE_TAG_STRIP.sub('', inner)).strip()
                text = text.replace(',', '')
                if not re.fullmatch(r'\d{1,4}', text):
                    continue
                n = int(text)
                if n and (re.search(r'[?&]page=%d(?:[&#]|$)' % n, h, re.I)
                          or (base and re.match(re.escape(base) + r'/%d/?(?:[?#]|$)' % n, h))
                          or (base and re.match(re.escape(base) + r'/%d\.html' % n, h))):
                    nums.add(n)
                continue
            for pat in (r'[?&]page=(\d+)', r'[?&](?:paged|p)=(\d+)'):
                mm = re.search(pat, h, re.I)
                if mm:
                    nums.add(int(mm.group(1)))
            if base:
                for pat in (re.escape(base) + r'/(\d{1,4})/?(?:[?#"\']|$)',
                            re.escape(base) + r'/(\d{1,4})\.html'):
                    mm = re.search(pat, h)
                    if mm:
                        nums.add(int(mm.group(1)))
    except Exception:
        pass
    nums.discard(0)
    maxp = max(nums) if nums else 0
    if strict and maxp == 0:
        # 严格模式没探到（老站分页器不是数字按钮），退回宽松模式再来一次
        return pager_state(page_html, url, strict=False)
    return base, cur, maxp


def describe():
    """规则清单（自检脚本 / 文档共用一份，避免文档和代码对不上）"""
    return {
        'site': 'xchina01（小黄书新版）',
        'hosts': list(XC_SITE_HOSTS),
        'cdn': list(XC_IMG_HOSTS),
        'list_urls': ['/photos', '/photos/new', '/photos/tag/<tag>', '/photo-series/<id>',
                      '/models', '/model/<id>', '/videos', '/videos/new',
                      '/video-series/<n>', '/video-category/<slug>', '/search?q='],
        'pager': {'type': 'path', 'pattern': '/photos/new/<n>', 'attr': 'rel="next"',
                  'total': 'form[data-page-jump][data-total]'},
        'detail': {'album_id': '/photo/<hex>', 'photos_badge': r'(\d+)P(\s*\+\s*(\d+)V)?',
                   'preview_cap': 24},
        'image': {'preview': '<album>/NNNNN_600x0.webp', 'original': '<album>/NNNNN.jpg',
                  'width': '继承预览文件名的数字位宽（4 位/5 位都可能）'},
        'video': {'inline': 'data-inline-videos(JSON)', 'file': '<album>/NNNNN.mp4',
                  'site_video': '/video/<id> → #video-player[data-src=/hls/<id>/master.m3u8]'},
        'anti_bot': {'server': 'cloudflare', 'needs': 'TLS 指纹伪装 / 真实浏览器',
                     'cookie': '_xcs（photoShow 看图页需要）', 'rate': '≈1 请求/秒 安全'},
    }


if __name__ == '__main__':
    print(json.dumps(describe(), ensure_ascii=False, indent=2))
