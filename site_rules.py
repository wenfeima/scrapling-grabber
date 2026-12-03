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
import re
from urllib.parse import urljoin, urlsplit, urlunsplit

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
    return None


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
    return None


def expand_images(page_html, url='', want_video=True):
    """按站点命名规律，把「页面只给了一部分」的图补全

    只在识别为 xchina 且拿得到相册 ID / 张数时生效；正常站点返回 []。
    返回的是**原图**直链，调用方仍需自行校验文件头（越界编号会回 200 + HTML）。
    """
    # lovecutes 每页 10 张原图全都写在 HTML 里，不需要按命名推导；
    # 它的图片走 /static/images/<日期>/<slug>/xxx-001.jpg，套 xchina 的 CDN 规律只会造出假地址
    # mfsft / xiaojiejie 同理：图片地址毫无规律（hash 文件名），只能逐页翻、逐帖取
    if site_of(url) in ('lovecutes', 'mfsft', 'xiaojiejie'):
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
