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


def site_of(url):
    """判定 URL 属于哪个站点规则；不认识返回 None"""
    try:
        host = (urlsplit(url).netloc or '').lower().split(':')[0]
    except Exception:
        return None
    if 'xchina01' in host or host in XC_SITE_HOSTS:
        return 'xchina'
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


def expand_images(page_html, url='', want_video=True):
    """按站点命名规律，把「页面只给了一部分」的图补全

    只在识别为 xchina 且拿得到相册 ID / 张数时生效；正常站点返回 []。
    返回的是**原图**直链，调用方仍需自行校验文件头（越界编号会回 200 + HTML）。
    """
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
