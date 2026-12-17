# -*- coding: utf-8 -*-
"""Scrapling 图片爬虫 - GUI 版本"""
import os
import re
import sys
import time
import random
import threading
import subprocess
import glob
import urllib.parse
import urllib.request
import ssl
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from concurrent.futures import ThreadPoolExecutor, as_completed

# ===== 通用运行库（L:\工作流\小工具\_runtime，所有工具共用，禁止各自复制一份）=====
# 提供：真实 Python 解释器发现 / 无黑窗子进程 / pip / PyInstaller 打包 / 一键更新 / 验收截图
try:
    import wb_runtime as _wbrt
except ImportError:                      # 源码直跑、运行库还没进 path 时自行定位
    _wbrt = None
    for _wbrt_dir in (os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, '_runtime'),
                      r'L:\工作流\小工具\_runtime'):
        if os.path.isdir(_wbrt_dir) and _wbrt_dir not in sys.path:
            sys.path.append(_wbrt_dir)
            try:
                import wb_runtime as _wbrt
                break
            except ImportError:
                _wbrt = None

# ===== 站点规则库（同目录 site_rules.py）：把「站点专属推导」独立出来 =====
# 通用规则只能拿页面里写出来的东西；像 xchina01 这种「只渲染 24 张、剩下靠命名规律」
# 的站，需要站点专属补全。导入失败不影响主流程（退化为原行为）。
try:
    import site_rules as _site_rules
except ImportError:
    _site_rules = None
    try:
        _sr_dir = os.path.dirname(os.path.abspath(sys.argv[0] if getattr(sys, 'frozen', False) else __file__))
        if _sr_dir and _sr_dir not in sys.path:
            sys.path.append(_sr_dir)
        import site_rules as _site_rules
    except ImportError:
        _site_rules = None

# 禁用 SSL 验证
SSL_CTX = ssl.create_default_context()
SSL_CTX.check_hostname = False
SSL_CTX.verify_mode = ssl.CERT_NONE

# 浏览器请求头
BROWSER_HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7',
    'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8',
    'Accept-Encoding': 'gzip, deflate, br',
    'Connection': 'keep-alive',
    'Upgrade-Insecure-Requests': '1',
    'Cache-Control': 'max-age=0',
    'Sec-Fetch-Dest': 'document',
    'Sec-Fetch-Mode': 'navigate',
    'Sec-Fetch-Site': 'none',
    'Sec-Fetch-User': '?1',
}

# ===== v4.2.14：登录 Cookie（整站要登录的站，例如 vipzpt.com）=====
# 工具本身不做登录（账号密码不该塞进程序里，也不好维护），只接受「浏览器里已经登录好」
# 的那串 Cookie，粘进来就带着登录态抓。三种粘贴形态都能认：
#   ① 纯 Cookie 值        phpsessid=xxx; uid=yyy
#   ② 请求头一行          Cookie: phpsessid=xxx; uid=yyy
#   ③ Copy as cURL 整段   curl 'https://...' -H 'cookie: phpsessid=xxx; ...'
USER_COOKIE = ''
USER_COOKIE_DOMAIN = ''          # 只发给这个主域（含子域），避免登录态泄给无关站点
USER_COOKIE_UA = ''              # 与 Cookie 同源的 UA（cf_clearance 这类绑定 UA，必须一起带）
_COOKIE_LOCK = threading.Lock()


def _cookie_reg_domain(url):
    """取 URL 的可注册主域，用于把 Cookie 限定在该站（含子域）"""
    try:
        h = (urllib.parse.urlsplit(url).hostname or '').lower()
    except Exception:
        return ''
    if not h:
        return ''
    parts = h.split('.')
    if len(parts) >= 3 and parts[-2] in ('com', 'net', 'org', 'gov', 'edu', 'co') and len(parts[-1]) == 2:
        return '.'.join(parts[-3:])
    return '.'.join(parts[-2:]) if len(parts) >= 2 else h


def _cookie_for(url):
    """该 URL 是否该带登录 Cookie"""
    if not USER_COOKIE:
        return ''
    if not USER_COOKIE_DOMAIN:
        return USER_COOKIE
    try:
        h = (urllib.parse.urlsplit(url).hostname or '').lower()
    except Exception:
        return ''
    if h == USER_COOKIE_DOMAIN or h.endswith('.' + USER_COOKIE_DOMAIN):
        return USER_COOKIE
    return ''


def parse_cookie_input(text):
    """把粘贴内容规整成 Cookie 头的值；认不出来返回 ''（调用方负责提示）"""
    import re as _re
    t = (text or '').strip()
    if not t:
        return ''
    m = _re.search(r'''-H\s+['"]cookie:\s*([^'"]+)['"]''', t, _re.I)
    if not m:
        m = _re.search(r'''--header\s+['"]cookie:\s*([^'"]+)['"]''', t, _re.I)
    if not m:
        m = _re.search(r'^\s*cookie\s*:\s*(.+)$', t, _re.I | _re.M)
    val = m.group(1) if m else t
    val = val.strip().strip('"\'').strip()
    # DevTools 按行复制时会一个 cookie 一行，压成标准的「; 」分隔
    val = _re.sub(r'[\r\n]+\s*', '; ', val)
    val = _re.sub(r';\s*;+', ';', val).strip('; ').strip()
    if '=' not in val:
        return ''
    return val


def set_user_cookie(value, for_url='', ua=''):
    global USER_COOKIE, USER_COOKIE_DOMAIN, USER_COOKIE_UA
    val = parse_cookie_input(value)
    with _COOKIE_LOCK:
        USER_COOKIE = val
        USER_COOKIE_DOMAIN = _cookie_reg_domain(for_url) if val else ''
        USER_COOKIE_UA = (ua or '') if val else ''
    return val


def has_user_cookie():
    return bool(USER_COOKIE)


# ===== 从浏览器 Cookie 库直接读（v4.2.12）=====
# 用户不想为了登录态去开浏览器模式：那就把「他浏览器里已经登录好的 Cookie」从磁盘读出来，
# 之后全程直连 HTTP 抓取。Chromium 系（Chrome/Edge/360/QQ/Brave + 工具自己的调试 profile）
# 的 Cookie 是 AES-256-GCM 加密的，密钥在 `Local State` 的 `os_crypt.encrypted_key`，
# 外面还套一层 Windows DPAPI（当前用户）。Firefox 是明文。
def _dpapi_unprotect(data):
    """Windows DPAPI 解密（当前用户）。纯 ctypes，不依赖 pywin32"""
    if not data:
        return b''
    try:
        import ctypes
        from ctypes import wintypes

        class _BLOB(ctypes.Structure):
            _fields_ = [('cbData', wintypes.DWORD),
                        ('pbData', ctypes.POINTER(ctypes.c_char))]

        buf = ctypes.create_string_buffer(bytes(data), len(data))
        blob_in = _BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
        blob_out = _BLOB()
        ok = ctypes.windll.crypt32.CryptUnprotectData(
            ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out))
        if not ok:
            return b''
        try:
            return ctypes.string_at(blob_out.pbData, blob_out.cbData)
        finally:
            ctypes.windll.kernel32.LocalFree(blob_out.pbData)
    except Exception:
        return b''


def _aes_gcm_open(key, blob):
    """Chromium v10/v11：AES-256-GCM，nonce=blob[3:15]，密文+tag=blob[15:]"""
    nonce, body = blob[3:15], blob[15:]
    if len(body) <= 16:
        return b''
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        return AESGCM(key).decrypt(nonce, body, None)
    except ImportError:
        pass
    except Exception:
        return b''
    try:
        from Crypto.Cipher import AES
        c = AES.new(key, AES.MODE_GCM, nonce=nonce)
        return c.decrypt_and_verify(body[:-16], body[-16:])
    except Exception:
        return b''


def _chromium_key(profile_root):
    """读该 profile 的 Cookie 主密钥（Local State → DPAPI）"""
    import base64
    import json as _json
    p = os.path.join(profile_root, 'Local State')
    if not os.path.isfile(p):
        return b''
    try:
        with open(p, 'r', encoding='utf-8') as f:
            d = _json.load(f)
        ek = base64.b64decode(d.get('os_crypt', {}).get('encrypted_key', ''))
    except Exception:
        return b''
    if ek.startswith(b'DPAPI'):
        ek = ek[5:]
    key = _dpapi_unprotect(ek)
    return key if len(key) == 32 else b''


def _browser_cookie_dbs():
    """列出本机可读的 Cookie 库：(标签, profile 根目录, Cookies 路径 或 firefox 库)"""
    import glob as _glob
    la = os.environ.get('LOCALAPPDATA') or ''
    ra = os.environ.get('APPDATA') or ''
    roots = [
        ('工具内置浏览器', os.path.join(la, 'WebGrabber', 'debug_profile')),
        ('Chrome', os.path.join(la, r'Google\Chrome\User Data')),
        ('Edge', os.path.join(la, r'Microsoft\Edge\User Data')),
        ('Brave', os.path.join(la, r'BraveSoftware\Brave-Browser\User Data')),
        ('360极速', os.path.join(la, r'360ChromeX\Chrome\User Data')),
        ('360安全', os.path.join(ra, r'360se6\User Data')),
        ('QQ浏览器', os.path.join(la, r'Tencent\QQBrowser\User Data')),
        ('Vivaldi', os.path.join(la, r'Vivaldi\User Data')),
        ('Sogou', os.path.join(ra, r'SogouExplorer\Webkit')),
    ]
    out = []
    for label, root in roots:
        if not root or not os.path.isdir(root):
            continue
        for db in _glob.glob(os.path.join(root, '*', 'Network', 'Cookies')) + \
                _glob.glob(os.path.join(root, 'Network', 'Cookies')) + \
                _glob.glob(os.path.join(root, '*', 'Cookies')):
            out.append((label, root, db, 'chromium'))
    ff_root = os.path.join(ra, r'Mozilla\Firefox\Profiles')
    for db in _glob.glob(os.path.join(ff_root, '*', 'cookies.sqlite')):
        out.append(('Firefox', os.path.dirname(db), db, 'firefox'))
    return out


def _open_cookie_db(db_path):
    """尽量以只读方式打开（浏览器正在跑时先复制，复制不了再试 immutable）"""
    import shutil
    import sqlite3
    import tempfile
    tmp = ''
    try:
        tmp = os.path.join(tempfile.gettempdir(), '_wb_ck_%d.db' % (abs(hash(db_path)) % 10 ** 8))
        shutil.copy2(db_path, tmp)
        return sqlite3.connect(tmp), tmp
    except Exception:
        pass
    for qs in ('mode=ro', 'mode=ro&immutable=1'):
        try:
            uri = 'file:%s?%s' % (db_path.replace(os.sep, '/'), qs)
            return sqlite3.connect(uri, uri=True, timeout=3), ''
        except Exception:
            continue
    return None, tmp


def read_cookies_from_disk(host, log=None):
    """从本机浏览器库里读该域名的 Cookie → (cookie 串, 来源标签)

    host 传 'vipzpt.com' 这类主域，子域会一并匹配（host_key 里带前导点的也算）。
    """
    host = (host or '').lower().lstrip('.')
    if not host:
        return '', ''
    locked = []
    for label, root, db, kind in _browser_cookie_dbs():
        con, tmp = _open_cookie_db(db)
        if con is None:
            # Edge 这类浏览器会独占锁住 Cookies 库，运行时读不到 —— 记下来给用户一句明确提示
            if label not in locked:
                locked.append(label)
            continue
        try:
            cur = con.cursor()
            pairs = []
            if kind == 'firefox':
                cur.execute('select host,name,value from moz_cookies where host like ?',
                            ('%' + host + '%',))
                for h, n, v in cur.fetchall():
                    if n and v:
                        pairs.append('%s=%s' % (n, v))
            else:
                key = _chromium_key(root)
                if not key:
                    continue
                cur.execute('select host_key,name,encrypted_value from cookies where host_key like ?',
                            ('%' + host + '%',))
                for hk, nm, ev in cur.fetchall():
                    if not nm or not ev:
                        continue
                    ev = bytes(ev)
                    if ev[:3] in (b'v10', b'v11'):
                        val = _aes_gcm_open(key, ev)
                    elif ev[:3] == b'v20':
                        # Chrome 127+ 的应用绑定加密，密钥由系统服务托管，读不了
                        if log:
                            log('  Cookie 库[%s]: %s 是 v20 应用绑定加密，无法解密（该浏览器需关闭后改用内置浏览器登录）'
                                % (label, nm))
                        continue
                    else:
                        val = _dpapi_unprotect(ev)
                    if not val:
                        continue
                    # Chrome DB v24+：明文前面有 32 字节 SHA256(host_key) 摘要，先剥掉
                    try:
                        import hashlib as _hl
                        if len(val) > 32 and _hl.sha256((hk or '').encode('utf-8')).digest() == val[:32]:
                            val = val[32:]
                    except Exception:
                        pass
                    try:
                        txt = val.decode('utf-8')
                    except Exception:
                        continue
                    if txt and txt.isprintable():
                        pairs.append('%s=%s' % (nm, txt))
            if pairs:
                return '; '.join(pairs), label
        except Exception:
            continue
        finally:
            try:
                con.close()
            except Exception:
                pass
            if tmp and os.path.isfile(tmp):
                try:
                    os.remove(tmp)
                except Exception:
                    pass
    if locked and log:
        log('  Cookie 库: %s 正被浏览器占用（Chromium 系会独占锁库），'
            '关掉它再点开始即可自动读取' % '、'.join(locked))
    return '', ''


# 图片专用请求头：CDN 会看 Accept / Sec-Fetch-* 判断是不是真浏览器在取图，
# 用文档头（Sec-Fetch-Dest: document）会被 Cloudflare 判成爬虫直接 403
IMAGE_HEADERS = {
    'User-Agent': BROWSER_HEADERS['User-Agent'],
    'Accept': 'image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8',
    'Accept-Language': BROWSER_HEADERS['Accept-Language'],
    'Sec-Fetch-Dest': 'image',
    'Sec-Fetch-Mode': 'no-cors',
    'Sec-Fetch-Site': 'same-site',
}

# ===== 原图地址推导（v3.1.11）=====
# 不少相册页只暴露缩略图地址，形如 https://img.xchina.io/photos2/<id>/0001_600x0.webp，
# 而同一目录下的 0001.jpg 才是原图（实测 1800x2400 / 520KB，预览只有 600x800 / 49KB）。
# 页面里拿不到原图地址，只能按命名规律猜，所以必须允许回退。
_ORIG_SUFFIX_RE = re.compile(
    r'^(?P<base>.+?)[_-](?P<w>\d{1,5})x(?P<h>\d{1,5})'
    r'(?P<ext>\.(?:jpe?g|png|webp|avif|gif|bmp))$', re.IGNORECASE)


def orig_url_candidates(url):
    """把「预览图地址」扩成按优先级排的候选列表：原图.jpg → 原图(原格式) → 原地址（兜底）。

    猜出来的原图不保证存在（别的站点可能只有预览版），调用方必须按顺序回退。
    """
    fallback = [url]
    try:
        sp = urllib.parse.urlsplit(url)
        m = _ORIG_SUFFIX_RE.match(sp.path)
        if not m:
            return fallback
        base = m.group('base')
        if not base.rsplit('/', 1)[-1]:
            return fallback
        w, h = int(m.group('w')), int(m.group('h'))
        # 尺寸要像个真实尺寸：宽 >=30，高 >=30 或 0（站点用 0 表示"高度自适应"）
        if w < 30 or (h != 0 and h < 30):
            return fallback
        cands = []
        for ext in ('.jpg', m.group('ext')):
            cand = urllib.parse.urlunsplit((sp.scheme, sp.netloc, base + ext, sp.query, ''))
            if cand not in cands and cand != url:
                cands.append(cand)
        cands.append(url)
        return cands
    except Exception:
        return fallback


# ===== 预览 / 缩略图地址判定（v3.1.51）=====
# 站点正文的 <img src> 往往只是缩略图：.../0043_600x0.webp（30~60KB）或
# upload.xchina.io/media/xxx.webp（6~40KB）。原图常因出口被 CDN 拒（421）或本身
# 不存在而拿不到，此时预览图就是「唯一可得的正片」。用户设的「最小尺寸」本意是
# 滤图标/表情，不该把整帖预览一起毙掉 —— 预览只按 8KB 兜底（再小才是占位/图标）。
_PREVIEW_RE = re.compile(r'_(?:300|400|600|800|1000)x\d+\.', re.IGNORECASE)


def is_preview_url(url):
    u = (url or '').lower()
    if _PREVIEW_RE.search(u):
        return True
    if '/media/' in u and 'upload.xchina' in u:
        return True
    return False


def orig_only_candidates(url):
    """只返回「原图候选」，绝不包含预览/缩略图地址（v3.1.52）。

    用户口径：预览图不要，那么小留着没意义 —— 干脆只存原图。
    推不出原图时返回空列表，调用方应当跳过这张，而不是退回去下缩略图。

    xchina 的 CDN 实测：原图只有 .jpg（photos/photos2 目录），
    `0020.webp` 这种「同格式原图」会回 200 + 399 字节 HTML（文件不存在），
    所以对 xchina 的 CDN 只留 .jpg，别为一张图多烧一次请求和风控配额。
    """
    cands = [u for u in orig_url_candidates(url) if not is_preview_url(u)]
    try:
        host = (urllib.parse.urlsplit(url).netloc or '').lower()
        if host.endswith(('img.xchina01.com', 'img.xchina.io', 'xchina.co')) and cands:
            jpg = [u for u in cands if urllib.parse.urlsplit(u).path.lower().endswith('.jpg')]
            if jpg:
                return jpg
    except Exception:
        pass
    return cands


# ===== 列表页条目形态归一化（v3.1.12）=====
# 判断"列表页里哪些链接才是同一个列表的条目"时，要先抹掉 ID/页码再比形态：
#   /photo/id-6a98940bb9a27.html        -> /photo/id-<ID>.html
#   /photos/series-66600a3a227ee/2.html -> /photos/series-<ID>/<N>.html
_URL_SHAPE_ID_RE = re.compile(r'[0-9a-f]{8,}', re.IGNORECASE)


def url_shape(path):
    """把 URL 路径归一化成「形态模板」（ID 号段/纯数字都替换成占位符）

    列表页上的帖子条目必然同型（同一个模板反复出现），导航/分页则不然，
    所以形态既用来「选条目」，也用来「排除与当前页同型的同类列表页」。
    """
    p = (path or '').lower()
    p = _URL_SHAPE_ID_RE.sub('<ID>', p)
    p = re.sub(r'\d+', '<N>', p)
    return p


def looks_like_media(data):
    """按文件头判断是不是图片/视频。

    猜原图地址猜错时，这类 CDN 常回 **200 + 一小段 HTML**（实测 xchina 的
    /photos2/<id>/0001.webp 就是 200 + text/html），只看状态码会把 HTML 当图片存下来，
    所以必须验魔数。MP4/AVIF/HEIC 都是 ftyp 开头（视频会被后面的伪装嗅探改名 .mp4）。
    """
    if not data or len(data) < 12:
        return False
    head = data[:16]
    if head[:2] == b'\xff\xd8':                         # JPEG
        return True
    if head[:8] == b'\x89PNG\r\n\x1a\n':                # PNG
        return True
    if head[:6] in (b'GIF87a', b'GIF89a'):              # GIF
        return True
    if head[:2] == b'BM':                               # BMP
        return True
    if head[:4] == b'RIFF' and data[8:12] == b'WEBP':   # WebP
        return True
    if head[4:8] == b'ftyp':                            # AVIF / HEIC / MP4
        return True
    if head[:4] in (b'II*\x00', b'MM\x00*'):            # TIFF
        return True
    if head[:4] == b'\x1a\x45\xdf\xa3':                 # WebM / Matroska (EBML)
        return True
    if head[:1] == b'\x47' and len(data) > 188 and data[188:189] == b'\x47':
        return True                                     # MPEG-TS（HLS 分片）
    return False


# ===== HLS / 视频流（v3.1.15）=====
# 实测某站把视频放在 HLS（.m3u8）里，而且分片是 AES-128-CBC 加密的。
# 这类地址不是"文件"而是"清单"，不能交给图片下载器（那样只会存下一段文本），
# 必须单独走：播放列表 → 密钥 → 并行下分片 → 解密 → 顺序合并。
STREAM_EXTS = ('.m3u8', '.mpd')


def is_stream_url(url):
    """是不是 HLS/DASH 播放列表地址（带签名 query 的也算）"""
    if not url:
        return False
    path = url.split('?')[0].split('#')[0].lower()
    return path.endswith(STREAM_EXTS)


def _m3u8_attrs(line):
    """解析 #EXT-X-* 标签里的 KEY=VALUE 属性（自动去引号）"""
    out = {}
    body = line.split(':', 1)[1] if ':' in line else ''
    for m in re.finditer(r'([A-Za-z0-9\-]+)=("[^"]*"|[^,]*)', body):
        out[m.group(1).upper()] = m.group(2).strip().strip('"')
    return out


def parse_m3u8(text, base_url):
    """解析 m3u8 → {'kind','variants','segments','key','seq','duration'}

    kind='master' 说明这是清晰度索引，得从 variants 里挑一个再拉一次；
    'media' 才是真正的分片清单。相对地址一律用 base_url 拼成绝对地址。
    """
    lines = [l.strip() for l in (text or '').splitlines() if l.strip()]
    variants, segments, key, seq, dur = [], [], None, 1, 0.0
    for i, line in enumerate(lines):
        if line.startswith('#EXT-X-MEDIA-SEQUENCE'):
            try:
                seq = int(line.split(':', 1)[1].strip() or 0)
            except Exception:
                seq = 0
        elif line.startswith('#EXTINF'):
            try:
                dur += float(line.split(':', 1)[1].split(',')[0].strip())
            except Exception:
                pass
        elif line.startswith('#EXT-X-KEY'):
            attrs = _m3u8_attrs(line)
            method = (attrs.get('METHOD') or 'NONE').upper()
            if method != 'NONE':
                key = {'method': method,
                       'url': urllib.parse.urljoin(base_url, attrs.get('URI') or '') if attrs.get('URI') else '',
                       'iv': attrs.get('IV') or ''}
        elif line.startswith('#EXT-X-STREAM-INF'):
            attrs = _m3u8_attrs(line)
            for nxt in lines[i + 1:]:
                if not nxt.startswith('#'):
                    variants.append((int(attrs.get('BANDWIDTH') or 0), urllib.parse.urljoin(base_url, nxt)))
                    break
        elif not line.startswith('#'):
            segments.append(urllib.parse.urljoin(base_url, line))
    return {'kind': 'master' if variants else 'media', 'variants': variants,
            'segments': segments, 'key': key, 'seq': seq, 'duration': dur}


def hls_iv(key_iv, seq):
    """算 AES-128-CBC 的 IV：清单里给了就用它，否则按规范用「媒体序号」大端 16 字节"""
    if key_iv:
        t = str(key_iv).strip()
        if t.lower().startswith('0x'):
            try:
                return bytes.fromhex(t[2:].zfill(32))
            except Exception:
                pass
    return int(seq).to_bytes(16, 'big')


_BCRYPT_LOCK = threading.Lock()
_BCRYPT_CACHE = {}


def _bcrypt_aes():
    """取 Windows 自带 bcrypt 的 AES provider（进程内只建一次）。

    用系统库而不是第三方库：exe 是 onefile 打包，多引一个依赖就要多带一份二进制，
    而 bcrypt.dll 每台 Windows 都有，解密是原生速度（50MB 视频秒级）。
    """
    with _BCRYPT_LOCK:
        if 'obj' in _BCRYPT_CACHE:
            return _BCRYPT_CACHE['obj']
        import ctypes
        import ctypes.wintypes as wt
        PCHAR = ctypes.POINTER(ctypes.c_char)
        b = ctypes.windll.bcrypt
        b.BCryptOpenAlgorithmProvider.argtypes = [ctypes.POINTER(wt.HANDLE), wt.LPCWSTR, wt.LPCWSTR, wt.ULONG]
        b.BCryptSetProperty.argtypes = [wt.HANDLE, wt.LPCWSTR, PCHAR, wt.ULONG, wt.ULONG]
        b.BCryptGenerateSymmetricKey.argtypes = [wt.HANDLE, ctypes.POINTER(wt.HANDLE), PCHAR, wt.ULONG,
                                                 PCHAR, wt.ULONG, wt.ULONG]
        b.BCryptDecrypt.argtypes = [wt.HANDLE, PCHAR, wt.ULONG, ctypes.c_void_p, PCHAR, wt.ULONG,
                                    PCHAR, wt.ULONG, ctypes.POINTER(wt.ULONG), wt.ULONG]
        h = wt.HANDLE()
        if b.BCryptOpenAlgorithmProvider(ctypes.byref(h), 'AES', None, 0) != 0:
            raise RuntimeError('BCryptOpenAlgorithmProvider 失败')
        try:
            # AES 的默认链模式本来就是 CBC，显式再设一次（失败也继续，默认值是对的）
            mb = ctypes.create_unicode_buffer('ChainingModeCBC')
            b.BCryptSetProperty(h, 'ChainingMode', ctypes.cast(mb, PCHAR), ctypes.sizeof(mb), 0)
        except Exception:
            pass
        _BCRYPT_CACHE['obj'] = (ctypes, wt, b, h)
        return _BCRYPT_CACHE['obj']


def aes128cbc_decrypt(key, iv, data):
    """AES-128/192/256-CBC 解密（走 Windows bcrypt，不引第三方依赖）"""
    ctypes, wt, b, h = _bcrypt_aes()
    if not data:
        return b''
    if len(data) % 16:
        data = data[:len(data) - len(data) % 16]
    kb = ctypes.create_string_buffer(bytes(key), len(key))
    ivb = ctypes.create_string_buffer(bytes(iv), 16)
    hk = wt.HANDLE()
    if b.BCryptGenerateSymmetricKey(h, ctypes.byref(hk), None, 0, kb, len(key), 0) != 0:
        raise RuntimeError('AES 密钥导入失败')
    out = ctypes.create_string_buffer(len(data))
    written = wt.ULONG(0)
    rc = b.BCryptDecrypt(hk, data, len(data), None, ivb, 16, out, len(data), ctypes.byref(written), 0)
    try:
        b.BCryptDestroyKey(hk)
    except Exception:
        pass
    if rc != 0:
        raise RuntimeError('AES 解密失败（rc=%d）' % rc)
    return out.raw[:written.value]


def strip_pkcs7(data):
    """去掉 PKCS#7 填充：留着会让 TS 包不对齐（实测该站每个分片尾部正好 12 字节填充）"""
    if not data:
        return data
    n = data[-1]
    if 1 <= n <= 16 and len(data) >= n and data[-n:] == bytes([n]) * n:
        return data[:-n]
    return data


POST_PAGE_HARD_CAP = 200   # 「帖子翻页」填 0（按站点实际页数）时的兜底上限

def station_page_cap(max_pages):
    """算「帖子翻页」的上限（v4.0.0：只受「帖子翻页 最多 N 页」控制）。

    以前这里还叠加「页码」终止页，于是列表页的范围会把帖内翻页一起截断，
    用户根本分不清是哪一层在生效 —— 现在两层彻底解耦：
      · 网页翻页 → page_range_start / page_range_end（只管列表页）
      · 帖子翻页 → post_page_max（只管帖内页，0 = 按站点分页器的真实页数）

    v3.1.45 的教训还在：0 不能原样返回，否则 `_cap < 2` 成立，
    每个相册都被判成「没有第 2 页」，表现就是「完全不翻页、只抓首屏 24 张」。
    """
    try:
        mp = int(max_pages)
    except Exception:
        mp = 0
    if mp <= 0:
        return POST_PAGE_HARD_CAP
    return mp


def url_page_no(u):
    """从地址里取「第几页」：`/photo/<id>/2#pics`、`?page=2`、`/2.html` 都认；取不到返回 0。

    v3.1.46 新增。翻页时用它校验「地址真的到第 N 页了吗」——
    以前只数新增图片，站点把越界页 302 回最后一页时，程序还是会一直翻。
    """
    s = (u or '').strip()
    if not s:
        return 0
    try:
        m = re.search(r'[?&]page=(\d{1,4})', s)
        if m:
            return int(m.group(1))
        # 末尾整段纯数字才算页码：相册 ID 是十六进制串，不会整段是纯数字
        m = re.search(r'/(\d{1,4})(?:\.html)?/?(?:[?#].*)?$', s)
        if m:
            return int(m.group(1))
    except Exception:
        pass
    return 0


def title_page_no(t):
    """从标题里取「第 N 页」（xchina 等站点靠标题报页码）；取不到返回 0。"""
    m = re.search(r'第\s*(\d{1,4})\s*页', t or '')
    return int(m.group(1)) if m else 0


# ===== v4.0.0：404 / 「页面不存在」判定 =====
# 翻页翻过头时，站点不一定给 HTTP 404 —— xchina 这类站会返回 200 + 一张
# 「页面不存在」页面（底部还挂着推荐位广告），旧逻辑看到新图就继续翻，
# 于是越翻越远、抓回一堆推荐位。现在统一判一次标题/极短正文，命中就停止。
# 标题里「一定是错误页」的强特征：v4.0.1 起标题只认这些，
# 不再认裸的 404 —— 否则 Vol. 0404 这种编号会被当成错误页，翻一页就停。
_RE_NOT_FOUND_STRONG = re.compile(
    r'(页面不存在|页面未找到|内容不存在|找不到(?:该)?页面|'
    r'not\s*found|page\s*not\s*found|error\s*404)',
    re.IGNORECASE)
# 正文极短时才额外看 404 字样（此时页面本来就没内容，不会误伤编号）
_RE_NOT_FOUND_WEAK = re.compile(r'404')
_RE_NOT_FOUND = _RE_NOT_FOUND_STRONG     # 兼容旧引用


def looks_not_found(title='', html='', page=None):
    """这一页其实是「页面不存在 / 404」吗？

    page 参数是 scrapling 的页面对象（可选），优先从它取 title。
    只认标题命中，或「正文很短但含 404 字样」——正常页面正文里出现 404 这种数字
    太常见（编号、标签），绝不能凭正文关键字就判死。
    """
    t = (title or '').strip()
    if not t and page is not None:
        try:
            _te = page.css('title')
            t = (_te[0].text or '').strip() if _te else ''
        except Exception:
            t = ''
    if t and _RE_NOT_FOUND_STRONG.search(t):
        return True
    h = html or ''
    if 0 < len(h) < 3000:
        if _RE_NOT_FOUND_STRONG.search(h) or _RE_NOT_FOUND_WEAK.search(h):
            return True
    return False


_RE_BLOCKED = re.compile(
    r'(access\s*denied|cloudflare\s+to\s+restrict|attention\s+required|just\s+a\s+moment|'
    r'checking\s+your\s+browser|verify\s+you\s+are\s+human|enable\s+javascript\s+and\s+cookies|'
    r'访问被拒绝|拒绝访问|人机验证|请稍候\.\.\.)',
    re.IGNORECASE)


def looks_blocked(title='', html='', page=None):
    """这一页其实是「被拦截 / Cloudflare 挑战 / 拒绝访问」吗？（v4.0.1）

    这类页面同样是 200，还常带一堆推荐位缩略图：照常提取就会把别人的封面
    当正片存进「Access denied _ xchina.co used Cloudflare to restrict access」这种目录。
    """
    t = (title or '').strip()
    if not t and page is not None:
        try:
            _te = page.css('title')
            t = (_te[0].text or '').strip() if _te else ''
        except Exception:
            t = ''
    if t and _RE_BLOCKED.search(t):
        return True
    h = html or ''
    # 拦截页通常很短；正常相册页都是几百 KB，不会走到这里
    if 0 < len(h) < 20000 and _RE_BLOCKED.search(h):
        return True
    return False


def station_page_base(url):
    """站内翻页的基准前缀：把当前页 URL 归一成「目录 + /」，后面直接拼 N.html。

    三种页面形态都要正确处理（v3.1.32 修）：
      1. .../5f21a825bde96/2.html  →  .../5f21a825bde96/     （当前页是第 N 页）
      2. .../gallery.html          →  .../gallery/          （首页带 .html）
      3. .../5f21a825bde96         →  .../5f21a825bde96/    （裸 slug，最常见）

    ⚠️ 旧实现对第 3 种用 `url[:-5] + '/'`，无条件砍掉末尾 5 个字符 ——
    于是 .../5f21a825bde96 被截成 .../5f21a825，后面拼出来的 2.html/3.html
    全部 404，表现就是「每个帖子都只抓第一页」。

    v3.1.46：再加两条归一，都是实测日志暴露的坑 ——
      · `#pics` 片段：xchina 靠片段触发相册脚本。片段留在 base 里会拼出
        `<base>/3#pics/4#pics` 这种地址，浏览器只加载 `<base>/3`（片段不触发导航），
        日志看着一路翻到第 18 页，实际永远停在同一页，只捞到每次刷新都不同的推荐图；
      · 路径式页码 `/photo/<id>/2`：旧实现把 `/2` 当成 slug 的一部分，拼出
        `/photo/<id>/2/3`（站点 302 回 `/2`），同样原地打转。
    """
    u = (url or '').strip()
    if not u:
        return u
    # ① 片段和查询串都不参与拼接（要带 query 的形式由 cands 里单独生成）
    u = u.split('#', 1)[0].split('?', 1)[0]
    # ② 结尾是 /数字.html —— 只把最后一段换成 /
    fixed = re.sub(r'/\d+\.html$', '/', u)
    if fixed != u:
        return fixed
    # ③ 路径式页码（xchina 新版）：.../<id>/2 → .../<id>/
    m = re.match(r'^(?P<base>.*?)/(?P<n>\d{1,4})/?$', u)
    if m and m.group('base'):
        return m.group('base') + '/'
    # ④ 确实以 .html 结尾 —— 去掉 .html 再补 /
    if u.lower().endswith('.html'):
        return u[:-5] + '/'
    # ⑤ 裸 slug（或已带结尾斜杠）—— 只保证有结尾斜杠，绝不截断 ID
    return u if u.endswith('/') else u + '/'


# ===== 「范围」输入框解析（v3.1.13：原来一个框填 "20" / "15-60"，现拆成起始/终止两个框）=====
def parse_range_pair(start_text, end_text, default_end=20):
    """把「范围」的两个框解析成 (起始序号, 终止序号)，都是 1-based、闭区间。

    留空 / 非法 / 小于 1 一律回退到默认值（起始 1、终止 default_end）；
    填反了（起始 > 终止）自动对调，免得用户手误导致一个帖子都抓不到。
    """
    def _num(text, default):
        try:
            v = int(str(text).strip())
        except Exception:
            return default
        return v if v > 0 else default

    s_text = str(start_text).strip()
    e_text = str(end_text).strip()
    # 兼容：有人会把老的 "15-60" 整段粘进起始框，那就当成区间读
    if '-' in s_text and not e_text:
        a, _, b = s_text.partition('-')
        s_text, e_text = a, b
    s = _num(s_text, 1)
    e = _num(e_text, default_end)
    if s > e:
        s, e = e, s
    return s, e


def split_legacy_range(text, default_end=20):
    """把旧配置里的单框值转成 (起始, 终止)：'20' → (1, 20)，'15-60' → (15, 60)。"""
    t = str(text or '').strip()
    if '-' in t:
        a, _, b = t.partition('-')
        return parse_range_pair(a, b, default_end)
    return parse_range_pair('1', t, default_end)


# ===== 「页码」输入框解析（v3.1.14：与「范围」同款，拆成起始/终止两个框）=====
def parse_page_range(start_text, end_text):
    """把「页码」两个框解析成 (起始页, 终止页)，1-based、闭区间；终止页 0 表示「不限」。

    与 parse_range_pair 的区别只有一点：终止框留空（或填 0 / 非法值）= 不限制，
    保持老用户「自动一路翻到底」的习惯；起始框留空按第 1 页算。
    填反了（起始 > 终止）自动对调，免得一个页都抓不到。
    """
    def _num(text, default):
        try:
            v = int(str(text).strip())
        except Exception:
            return default
        return v if v > 0 else default

    s_text = str(start_text).strip()
    e_text = str(end_text).strip()
    # 兼容：把老的 "3-8" 整段粘进起始框
    if '-' in s_text and not e_text:
        a, _, b = s_text.partition('-')
        s_text, e_text = a, b
    s = _num(s_text, 1)
    e = 0 if not e_text else _num(e_text, 0)
    if e and s > e:
        s, e = e, s
    return s, e


def split_legacy_page_range(text):
    """旧配置里的单框页码 → (起始, 终止)：'0'/空 → (1, 0) 不限，'5' → (1, 5)，'3-8' → (3, 8)。"""
    t = str(text or '').strip()
    if '-' in t:
        a, _, b = t.partition('-')
        return parse_page_range(a, b)
    return parse_page_range('1', t)


def system_proxy():
    """读「系统代理」的真实地址（Windows 注册表优先，取不到再退回环境变量）

    为什么需要这个：curl_cffi 的 `trust_env=True` 只认 CA/环境变量，
    **不会把代理真正挂到请求上**（实测 4khd：设了 trust_env 仍直连，
    结果 302 到广告壳；显式 s.proxies 才是 200/82KB 的真页）。
    所以代理通道必须自己把地址填进 s.proxies。

    注册表优先于环境变量：本机注册表是 127.0.0.1:10808（用户实际用的），
    而某些父进程会带一个无关的 HTTP_PROXY（例如 6930）——那个出口对
    4khd 是广告壳，优先用它就永远抓不到。
    """
    # ① Windows 注册表
    try:
        import winreg
        k = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                           r'Software\Microsoft\Windows\CurrentVersion\Internet Settings')
        try:
            enabled = winreg.QueryValueEx(k, 'ProxyEnable')[0]
            server = winreg.QueryValueEx(k, 'ProxyServer')[0] or ''
        finally:
            winreg.CloseKey(k)
        if enabled and server:
            server = str(server).strip()
            # 形如 http=127.0.0.1:10808;https=127.0.0.1:10808
            if '=' in server:
                parts = dict(p.split('=', 1) for p in server.split(';') if '=' in p)
                srv = parts.get('https') or parts.get('http') or ''
            else:
                srv = server
            if srv:
                if '://' not in srv:
                    srv = 'http://' + srv
                return srv
    except Exception:
        pass
    # ② 环境变量（Linux/macOS 或没设注册表时）
    try:
        import urllib.request as _ur
        p = _ur.getproxies()
        return p.get('https') or p.get('http') or ''
    except Exception:
        return ''


class HttpSessions:
    """会话池：直连 / 系统代理 两条通道，自动择优并记住上次成功的那条。

    注意：Windows 上 requests 会通过 urllib.getproxies() 读注册表里的代理设置
    （即使没有任何 HTTP_PROXY 环境变量）。注册表里留着已失效的代理
    （例如 127.0.0.1:10809 但代理软件没开）时，所有请求都会抛 ProxyError，
    所以直连通道必须 trust_env=False，并显式清空 proxies。
    """
    _lock = threading.Lock()
    _sessions = {}
    _preferred = None

    @classmethod
    def get(cls, use_env_proxy):
        with cls._lock:
            key = bool(use_env_proxy)
            if key not in cls._sessions:
                cls._sessions[key] = cls._build(key)
            return cls._sessions[key]

    @staticmethod
    def _build(use_env_proxy):
        # ===== 优先 curl_cffi（Chrome TLS 指纹）=====
        # 2026-12 起 xchina01 这类站整站套 Cloudflare 托管挑战：python-requests 的
        # TLS 指纹（JA3）不是浏览器，连首页都直接 403 "Just a moment..."，
        # 而 curl_cffi 走 chrome 指纹 + HTTP/2 就能正常 200（实测同 IP 同 UA 对比）。
        # 代理语义保持原样：直连通道不读环境变量/注册表代理，代理通道照旧读。
        try:
            from curl_cffi import requests as _cr
            s = _cr.Session(impersonate='chrome')
            try:
                s.trust_env = bool(use_env_proxy)
            except Exception:
                pass
            if not use_env_proxy:
                try:
                    s.proxies = {}
                except Exception:
                    pass
            else:
                # v4.1.3：curl_cffi 不认 trust_env 里的代理，必须显式设置
                try:
                    _px = system_proxy()
                    if _px:
                        s.proxies = {'http': _px, 'https': _px}
                except Exception:
                    pass
            return s
        except ImportError:
            pass
        import requests
        s = requests.Session()
        s.trust_env = bool(use_env_proxy)
        if not use_env_proxy:
            s.proxies = {'http': None, 'https': None}
        adapter = requests.adapters.HTTPAdapter(pool_connections=16, pool_maxsize=64, max_retries=0)
        s.mount('http://', adapter)
        s.mount('https://', adapter)
        return s

    @classmethod
    def order(cls):
        """上次成功的通道优先，避免每次都先白等一轮超时"""
        if cls._preferred is None:
            return (False, True)
        return (cls._preferred, not cls._preferred)

    @classmethod
    def mark(cls, use_env_proxy):
        cls._preferred = bool(use_env_proxy)


class PoolSessions:
    """代理池专用会话缓存：一个本地端口 = 一个出口 IP。

    必须独立于 HttpSessions：同一 port 复用同一会话才能保持 TLS/HTTP2 连接，
    换端口才是真正的换出口 IP。
    """
    _lock = threading.Lock()
    _sessions = {}

    @classmethod
    def get(cls, port):
        with cls._lock:
            s = cls._sessions.get(port)
            if s is not None:
                return s
            purl = 'socks5h://127.0.0.1:%d' % port
            try:
                from curl_cffi import requests as _cr
                s = _cr.Session(impersonate='chrome')
                s.trust_env = False
                s.proxies = {'http': purl, 'https': purl}
            except ImportError:
                import requests
                s = requests.Session()
                s.trust_env = False
                s.proxies = {'http': purl, 'https': purl}
            cls._sessions[port] = s
            return s

    @classmethod
    def clear(cls):
        with cls._lock:
            cls._sessions.clear()


_POOL_REJECT = {}      # host -> 连续「整轮出口都被 CDN 拒」的次数
_POOL_GIVEUP = {}      # host -> 临时改直连的到期时间戳


# ===== v3.1.53：按主机限速 + 站点封禁记忆（防封 IP）=====
# 站点最敏感的不是「总量」而是「单位时间请求数」：8 线程并发下图片 CDN 能打到
# 每秒几十个请求，几分钟就把家用 IP 送进黑名单（直连整站回 403
# "Access from your IP address has been denied"）。同一个 IP 只要节奏像人在翻页，
# CDN 一般不拦；一旦被拦，换多少机场节点都没用（共享节点比家宽更脏）。
_RATE_LOCK = threading.Lock()
_RATE_NEXT = {}        # host -> 下一次允许发起请求的时间戳
_SITE_BLOCKED = {}     # host -> 站点已明确拒绝本机的到期时间戳


def _is_cdn_host(host):
    h = (host or '').lower()
    return h.startswith(('img.', 'upload.', 'static.', 'cdn.', 'pic.'))


# v4.2.14：图片不能只看主机名前缀。4khd 的图在 `i0.wp.com`，vipzpt / xchina 也有把图
# 放在主域 `/upload/xxx.jpg` 上的情况 —— 旧判据会把这些图按「页面」的 1.2 秒逐一排队，
# 30 张图光排队就 36 秒；浏览器同时开 6 条连接、1~3 秒就渲染完，体感自然是「比打开
# 网页还慢」。现在按「路径上的图片扩展名」+「主机名前缀」两个判据分类。
_IMG_URL_RE = re.compile(r'\.(?:jpe?g|jfif|png|gif|webp|avif|bmp)(?:$|[?#])', re.I)


def _is_img_url(url):
    """这条 URL 是在取图片吗（含主域 /upload/ 这类没有 img. 前缀的图床）"""
    try:
        p = urllib.parse.urlsplit(url)
    except Exception:
        return False
    return bool(_IMG_URL_RE.search(p.path or '')) or _is_cdn_host(p.netloc)


# 界面可调的请求间隔（秒）：page = 站点 HTML，cdn = 图片（默认是 page 的 1/6）
_RATE_GAP = {'page': 1.2, 'cdn': 0.20}


def set_rate_gap(page_gap):
    """界面「请求间隔」改了就同步到这里；图片按 1/6 取，最少 0.08 秒。"""
    try:
        g = max(0.1, min(10.0, float(page_gap)))
    except Exception:
        return
    _RATE_GAP['page'] = g
    _RATE_GAP['cdn'] = max(0.08, round(g / 6.0, 3))


def rate_gap_for(target):
    """最小请求间隔（秒）。target 可以是完整 URL 或主机名。

    图片（含主域上的 /upload/xxx.jpg）按 CDN 节奏；HTML 页面按「间隔」。
    """
    if isinstance(target, str) and '://' in target:
        is_img = _is_img_url(target)
    else:
        is_img = _is_cdn_host(target)
    return _RATE_GAP['cdn'] if is_img else _RATE_GAP['page']


def _rate_wait(url):
    """按 (主机, 类型) 排队放行，带 ±30% 抖动（固定节奏本身就是反爬特征）。

    锁内 sleep 是有意的：它把「N 个线程一起冲」压成「每 gap 秒放一个」，
    这正是限速本身，不是性能问题。
    图片和页面分开计数：同一台主机既发 HTML 又发图片时，图片不该被页面的 1.2 秒拖住。
    """
    try:
        host = (urllib.parse.urlsplit(url).netloc or '').lower()
    except Exception:
        return
    if not host:
        return
    kind = 'img' if _is_img_url(url) else 'page'
    gap = _RATE_GAP['cdn'] if kind == 'img' else _RATE_GAP['page']
    if gap <= 0:
        return
    key = (host, kind)
    with _RATE_LOCK:
        now = time.time()
        nxt = _RATE_NEXT.get(key, 0)
        if nxt > now:
            time.sleep(min(nxt - now, 6.0))
        _RATE_NEXT[key] = time.time() + gap * (0.7 + random.random() * 0.6)

_POOL_NOTES = []       # 待输出到日志的熔断说明（由 _drain_pool_notes 取走）


def _drain_pool_notes():
    """取走出口池的熔断提示（供 _download_image_list 收尾打印一次）。"""
    out = list(_POOL_NOTES)
    del _POOL_NOTES[:]
    return out


def _pool_get(url, headers, timeout=30, tries=4):
    """走出口 IP 池；池没就绪 / 池本身出任何异常都返回 None，由调用方回落原通道。

    v3.1.52：整层加了兜底。之前池内部一旦抛异常（实测是后台线程碰 Tk 报
    「main thread is not in main loop」），异常会一路冒到图片下载循环里，
    被当成「原图请求异常」→ 直接跳去下缩略图，整帖原图全军覆没。
    出口池只是「省一次换 IP」的辅助手段，它坏掉绝不该影响能不能下原图。
    """
    try:
        return _pool_get_inner(url, headers, timeout, tries)
    except Exception as e:
        try:
            _POOL_NOTES.append('出口池内部异常（已忽略，回落直连）: %s: %s'
                               % (type(e).__name__, str(e)[:80]))
        except Exception:
            pass
        return None


def _pool_get_inner(url, headers, timeout=30, tries=4):
    try:
        import proxy_pool
    except ImportError:
        return None
    pool = proxy_pool.peek_pool()
    if pool is None or not pool.alive:
        return None

    # v3.1.51：整站出口连续被拒（421/403）时临时改直连，别每张图都白试 4 个节点
    try:
        from urllib.parse import urlsplit as _us
        _host = (_us(url).netloc or '').lower()
    except Exception:
        _host = ''
    if _host and _POOL_GIVEUP.get(_host, 0) > time.time():
        return None

    tried = set()
    rejected = 0
    for _ in range(tries):
        port = pool.pick()
        if not port or port in tried:
            break
        tried.add(port)
        sess = PoolSessions.get(port)
        req = dict(headers)
        if type(sess).__module__.startswith('curl_cffi'):
            req.pop('User-Agent', None)
            req.pop('Accept-Encoding', None)
        try:
            # 池里的节点是共享机场，长等待没意义：卡住就换下一个出口
            _to = min(timeout, 12)
            try:
                r = sess.get(url, headers=req, timeout=(8, _to), verify=False)
            except TypeError:
                r = sess.get(url, headers=req, timeout=_to, verify=False)
        except Exception as e:
            pool.report(port, False, '%s' % type(e).__name__)
            continue

        ctype = (r.headers.get('content-type') or '').lower()
        if 'html' in ctype and proxy_pool.looks_denied(r.text[:6000]):
            pool.report(port, False, 'IP 被封')
            rejected += 1
            continue
        # 421 Misdirected Request 实测就是「这个出口被 CDN 拒了」——换出口，别当正常响应返回
        if r.status_code in (403, 407, 421, 425, 429, 451):
            pool.report(port, False, 'HTTP %s' % r.status_code)
            rejected += 1
            continue
        pool.report(port, True)
        if _host:
            _POOL_REJECT.pop(_host, None)
        return r

    # 一整轮出口都被拒 → 累计 3 次就把该站点临时切成直连（5 分钟）
    if _host and rejected >= 2:
        n = _POOL_REJECT.get(_host, 0) + 1
        _POOL_REJECT[_host] = n
        if n >= 3:
            _POOL_GIVEUP[_host] = time.time() + 300
            _POOL_REJECT.pop(_host, None)
            _POOL_NOTES.append('%s 的出口连续被拒 %d 轮（421/403）→ 临时改直连 5 分钟' % (_host, n))
    return None


def _maybe_bootstrap_pool(resp, url=''):
    """响应像「IP 被封」时：记下这个站点（10 分钟内不再直连白撞），并后台把节点拉成 IP 池。"""
    try:
        import proxy_pool
    except ImportError:
        return
    try:
        hit = resp is not None and resp.status_code in (403, 429)
        if not hit and resp is not None:
            ctype = (resp.headers.get('content-type') or '').lower()
            if 'html' in ctype:
                hit = proxy_pool.looks_denied(resp.text[:6000])
        if hit:
            try:
                _h = (urllib.parse.urlsplit(url).netloc or '').lower()
                if _h and not _is_cdn_host(_h) and _SITE_BLOCKED.get(_h, 0) < time.time():
                    _SITE_BLOCKED[_h] = time.time() + 600
                    _POOL_NOTES.append('%s 已拒绝本机直连 → 该站点 10 分钟内只走出口池'
                                       '（避免继续白撞加重封禁）' % _h)
            except Exception:
                pass
            proxy_pool.bootstrap_async()
    except Exception:
        pass


def pixiv_artwork_id(url):
    """v4.2.25：识别 pixiv 作品页，返回作品 id（不是作品页返回 ''）。

    pixiv 作品页是一张 SPA 单页：一个作品的所有图（多页漫画/插画）都在同一页里，
    地址后面拼 /2、/2#pics 之类的「帖内翻页」全是 404（实测会白等 30 秒/作品）。
    所有原图地址由页面内接口 /ajax/illust/<id>/pages 一次给出。
    """
    m = re.match(r'^https?://(?:www\.)?pixiv\.net/(?:[a-z]{2}(?:-[a-z]{2})?/)?artworks/(\d+)',
                 (url or '').strip(), re.I)
    return m.group(1) if m else ''


def http_get(url, headers=None, timeout=30, referer=None, allow_proxy_fallback=True,
             pool_first=True, prefer=None):
    """带代理容错 + 会话复用的 GET，返回 requests/curl_cffi 的 Response。

    顺序：先直连（避开注册表里的失效代理）→ 直连网络层失败再退回系统代理
    （用户挂着可用代理访问受限站点时仍然能下）。两条都失败时抛出最后一次异常。
    会话优先 curl_cffi（Chrome TLS 指纹，能过 Cloudflare 的托管挑战）。

    pool_first=False：先直连，直连彻底不行才动用出口 IP 池（v3.1.51）。
    图片 CDN 属于「直连就通、走机场出口反而 421」的那类 —— 实测同一张
    https://img.xchina01.com/photos2/<id>/0043.jpg 直连 200/472KB，
    经池里节点请求稳定返回 421 Misdirected Request（出口被 CDN 拒）。

    prefer（v4.0.3）：调用方显式指定通道偏好。
      'direct' → 直连优先（等同 pool_first=False）
      'pool'   → 出口池优先（用于直连拿到无效页时的复核重试）
    机场节点访问 xchina 这类站会随机回 404/421 的「空壳页」，而直连是正常的；
    反过来直连被站点按 IP 封死时又只有池能过 —— 所以两条通道都要能显式点名。
    """
    import requests
    if prefer == 'pool':
        pool_first = True
    elif prefer == 'direct':
        pool_first = False
    elif prefer == 'system':
        # v4.1.3：只用系统代理通道（注册表/环境变量里的代理）。
        # 4khd 这类「按出口 IP 分流」的站，直连拿到的是广告跳转壳，
        # 只有系统代理的出口才是真站 —— 必须能显式点名，不能靠失败回退。
        pool_first = False
    hdrs = dict(BROWSER_HEADERS if headers is None else headers)
    if referer:
        hdrs.setdefault('Referer', referer)
    # v4.2.14：登录 Cookie（只在用户填了、且域名对得上时才带，不影响其它站）
    _ck_here = ''
    try:
        _ck_here = _cookie_for(url)
        if _ck_here and not any(k.lower() == 'cookie' for k in hdrs):
            hdrs['Cookie'] = _ck_here
        # v4.2.14：cf_clearance 这类 Cookie 绑定「IP + UA」，UA 必须跟登录时那个浏览器一致，
        # 否则 Cloudflare 直接 403。Cookie 从浏览器读出来时把 UA 一起记下、一起发。
        if _ck_here and USER_COOKIE_UA:
            hdrs['User-Agent'] = USER_COOKIE_UA
    except Exception:
        pass
    # ⓪-1 限速：同一主机排队放行（v3.1.53）。防封靠节奏，不靠换节点。
    _rate_wait(url)
    try:
        _host_now = (urllib.parse.urlsplit(url).netloc or '').lower()
    except Exception:
        _host_now = ''
    # ⓪ 出口 IP 池优先：站点按 IP 硬封时，换一个本地端口就是换一个出口 IP
    if pool_first:
        _pooled = _pool_get(url, hdrs, timeout)
        if _pooled is not None:
            return _pooled
    # ⓪' 这个站点刚明确拒过本机 → 别再用直连白撞（每次白撞都会加重封禁）
    if _host_now and not _is_cdn_host(_host_now) and _SITE_BLOCKED.get(_host_now, 0) > time.time():
        _pooled = _pool_get(url, hdrs, timeout)
        if _pooled is not None:
            return _pooled

    modes = HttpSessions.order() if allow_proxy_fallback else (False,)
    if prefer == 'system':
        modes = (True,)
    # v4.2.25：pixiv 图床（i.pximg.net / s.pximg.net）直连必超时（实测 8s 拿不到任何响应），
    # 只有系统代理能通；直连优先会让每张图白等 10 秒连接超时。这里直接代理优先，失败再退回直连。
    if _host_now.endswith('.pximg.net') or _host_now == 'pximg.net':
        modes = (True, False) if allow_proxy_fallback else (False,)
        if prefer == 'system':
            modes = (True,)
    # 网络层异常：requests 与 curl_cffi 的都要接住，否则换通道的逻辑失效
    net_errs = [requests.exceptions.ProxyError, requests.exceptions.ConnectionError,
                requests.exceptions.Timeout, requests.exceptions.SSLError]
    try:
        from curl_cffi.requests import errors as _cerr
        for _n in ('ProxyError', 'ConnectionError', 'Timeout', 'RequestsError'):
            _t = getattr(_cerr, _n, None)
            if isinstance(_t, type) and _t not in net_errs:
                net_errs.append(_t)
    except Exception:
        pass
    net_errs = tuple(net_errs)
    last_exc = None
    for use_env_proxy in modes:
        sess = HttpSessions.get(use_env_proxy)
        req_hdrs = dict(hdrs)
        # curl_cffi 走的是「整包指纹」（TLS/JA3 + HTTP2 设置 + UA），UA 必须和指纹同代。
        # 自己塞一个旧 UA（Chrome/120 配 Chrome/152 指纹）Cloudflare 直接判 403，
        # 所以交给库自己填 UA / Accept-Encoding，调用方的其它头（Referer 等）照旧保留。
        if type(sess).__module__.startswith('curl_cffi'):
            # v4.2.14：带登录 Cookie 时不剥 UA —— cf_clearance 绑定 UA，
            # 用 curl_cffi 自己的 UA 去配浏览器的 cf_clearance 必然 403
            if not (_ck_here and USER_COOKIE_UA):
                req_hdrs.pop('User-Agent', None)
            req_hdrs.pop('Accept-Encoding', None)
        try:
            # (连接超时, 读取超时)：连接阶段短一些，直连不通能快速切到代理通道
            try:
                resp = sess.get(url, headers=req_hdrs, timeout=(10, timeout), verify=False)
            except TypeError:          # 少数后端不接受元组超时
                resp = sess.get(url, headers=req_hdrs, timeout=timeout, verify=False)
            HttpSessions.mark(use_env_proxy)
            _maybe_bootstrap_pool(resp, url)
            return resp
        except net_errs as e:
            last_exc = e
            continue
    # v3.1.51：直连/系统代理都没走通，且一开始没用池 → 最后用池兜一次
    if not pool_first:
        _pooled = _pool_get(url, hdrs, timeout)
        if _pooled is not None:
            return _pooled
    if last_exc is not None:
        raise last_exc
    raise RuntimeError('所有通道均失败: %s' % url)


# 图片扩展名
IMG_EXTS = ('.jpg', '.jpeg', '.png', '.webp', '.bmp', '.gif', '.avif')

APP_VERSION = 'v4.2.26'
APP_NAME = '全能网页助手'

# ===== v4.2.15：工作线程 → 界面 的日志队列 =====
# 工作线程一行都不碰控件，只往这里塞；主线程每 120ms 批量刷。
# 目的：彻底断掉「跨线程 Tk 调用抛 RuntimeError: main thread is not in main loop」
# 冒充「抓取失败」的路子（这是「每个图库都抓不全」的元凶之一）。
_LOG_QUEUE = []
_LOG_Q_LOCK = threading.Lock()
_LOG_FILE_LOCK = threading.Lock()


def _harden_tk_vars():
    """给 Tk 变量的 get/set 加线程安全兜底（全局打一次，幂等）。

    为什么必须这么做：抓取线程里散落着 ~200 处 ``self.xxx_var.get()``。
    跨线程读 Tk 变量在主线程忙的时候会抛
    ``RuntimeError: main thread is not in main loop``，而这些调用大多在
    try/except 里，异常被当成「这次页面抓失败」吞掉 → 整帖图片丢失。

    ⚠ 只能逐个类打，不能只打 tk.Variable：
    StringVar / IntVar / DoubleVar / BooleanVar **各自覆盖了 get/set**
    （都直接走 globalgetvar / getint / getdouble / getboolean），
    只 patch 基类对它们完全无效（第一版就是这么写的，测试当场抓出来）。

    语义：
      * get 成功 → 记下最后一次的值；失败 → 返回上次的值（任务期间参数不变）
      * set 失败 → 只记值不抛（逻辑层用到的值仍然对，界面稍后自然同步）
    """
    try:
        import weakref
    except Exception:
        return
    last = weakref.WeakKeyDictionary()
    lock = threading.Lock()

    def _wrap_get(orig_get):
        def safe_get(self):
            try:
                v = orig_get(self)
                try:
                    with lock:
                        last[self] = v
                except Exception:
                    pass
                return v
            except Exception:
                try:
                    with lock:
                        return last.get(self)
                except Exception:
                    return None
        safe_get._wg_safe = True
        return safe_get

    def _wrap_set(orig_set):
        def safe_set(self, value):
            try:
                with lock:
                    last[self] = value
            except Exception:
                pass
            try:
                return orig_set(self, value)
            except Exception:
                return None
        safe_set._wg_safe = True
        return safe_set

    for _cls in (tk.Variable, tk.StringVar, tk.IntVar, tk.DoubleVar, tk.BooleanVar):
        # get / set 要分开判：StringVar / IntVar / DoubleVar 只有自己的 get，
        # set 是继承来的（父类 patch 过就是安全的），之前把两者绑在一起判，
        # 结果这三个子类一个都没打上 —— 测试直接抓到 sv.get() 还是原名。
        try:
            og = _cls.__dict__.get('get')
            if og is not None and not getattr(og, '_wg_safe', False):
                _cls.get = _wrap_get(og)
        except Exception:
            pass
        try:
            os_ = _cls.__dict__.get('set')
            if os_ is not None and not getattr(os_, '_wg_safe', False):
                _cls.set = _wrap_set(os_)
        except Exception:
            pass


def _acquire_single_instance():
    """单实例互斥：同一台机器只允许一个抓取程序在跑。

    两个实例同时抓同一个站是「抓不全」的最强放大器：
      * 往同一个保存目录写同名 img_001.jpg → 互相覆盖
      * 各跑一份限速器 → 实际请求速率翻倍 → 站点反爬直接掐
      * 共用 ~/.scrapling_grabber_config.json → 参数互相覆盖（一边 min_size=0、
        一边 100KB，日志里就出现「最小尺寸 0KB」却按 100KB 跳过）
      * 共用同一个日志文件 → 两份进度交错，看着就像「每个图库都缺几张」

    已存在实例时把它的窗口拉到前台，然后本进程直接退出。
    PyInstaller onefile 只有子进程执行 Python，引导进程不会误触发。
    """
    try:
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.windll.kernel32
        k32.CreateMutexW.restype = wintypes.HANDLE
        k32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
        # Local\ 而不是 Global\：普通用户可创建，且同一登录会话足够（多用户各自一份）
        h = k32.CreateMutexW(None, True, 'Local\\QuannengWangyeZhushou_SingleInstance_v1')
        if not h:
            return True, None
        # ERROR_ALREADY_EXISTS = 183
        if k32.GetLastError() == 183:
            try:
                u32 = ctypes.windll.user32
                found = []

                @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
                def _enum(hwnd, _lp):
                    if not u32.IsWindowVisible(hwnd):
                        return True
                    n = u32.GetWindowTextLengthW(hwnd)
                    if n <= 0:
                        return True
                    buf = ctypes.create_unicode_buffer(n + 1)
                    u32.GetWindowTextW(hwnd, buf, n + 1)
                    if APP_NAME in buf.value:
                        found.append(hwnd)
                        return False
                    return True

                u32.EnumWindows(_enum, 0)
                if found:
                    u32.ShowWindow(found[0], 9)          # SW_RESTORE
                    u32.SetForegroundWindow(found[0])
            except Exception:
                pass
            return False, h
        return True, h
    except Exception:
        return True, None

# ===== 界面主题（深色科技蓝 / 浅色简约，可一键切换）=====
UI_FONT = 'Microsoft YaHei UI'
FONT_UI = (UI_FONT, 9)
FONT_UI_BOLD = (UI_FONT, 9, 'bold')
FONT_TITLE = (UI_FONT, 13, 'bold')
FONT_MONO = ('Consolas', 9)

THEMES = {
    # 深色科技蓝（默认）
    'dark': {
        'bg': '#0d1220',          # 窗口底色
        'surface': '#151c2c',     # 面板/卡片
        'border': '#242e44',      # 描边
        'input': '#0f1626',       # 输入框
        'fg': '#e8edf7',          # 主文字
        'muted': '#8a97b0',       # 次要文字
        'accent': '#3b82f6',      # 主色（科技蓝）
        'accent_active': '#2f6fe4',
        'accent_fg': '#ffffff',
        'btn': '#1e2739',
        'btn_active': '#2a3752',
        'btn_pressed': '#34446a',
        'btn_disabled_bg': '#171e2d',
        'btn_disabled_fg': '#5b6780',
        'head_bg': '#1b2438',     # 表头
        'select': '#1e3a5f',      # 选中
        'success': '#22c55e',
        'warn': '#f59e0b',
        'danger': '#ef4444',
        'danger_active': '#dc2626',
        'text_bg': '#0f1523',     # 日志/对话区
        'bubble_req': '#1d2c4a',  # 我的气泡
        'bubble_resp': '#1b3327',  # AI 气泡
        'tag_ts': '#7c89a4', 'tag_req': '#7cb0ff', 'tag_resp': '#5fd08a',
        'tag_tool': '#f0b429', 'tag_sep': '#3a4661',
    },
    # 浅色简约
    'light': {
        'bg': '#eef1f7',
        'surface': '#ffffff',
        'border': '#dbe1ec',
        'input': '#ffffff',
        'fg': '#1f2937',
        'muted': '#6b7280',
        'accent': '#2563eb',
        'accent_active': '#1d4ed8',
        'accent_fg': '#ffffff',
        'btn': '#f1f4fa',
        'btn_active': '#e3e9f5',
        'btn_pressed': '#d6dff0',
        'btn_disabled_bg': '#f5f6f9',
        'btn_disabled_fg': '#a8b0bd',
        'head_bg': '#f3f5fa',
        'select': '#dbe7ff',
        'success': '#16a34a',
        'warn': '#d97706',
        'danger': '#dc2626',
        'danger_active': '#b91c1c',
        'text_bg': '#ffffff',
        'bubble_req': '#e3f2fd',
        'bubble_resp': '#e8f5e9',
        'tag_ts': '#999999', 'tag_req': '#1a56db', 'tag_resp': '#0d7a3d',
        'tag_tool': '#b45309', 'tag_sep': '#bbbbbb',
    },
}


def ver_gt(a, b):
    """版本号比较：a > b 返回 True（支持 1.2.3 / 1.2.3-beta 形式）"""
    def tup(v):
        out = []
        for x in str(v).replace('-', '.').split('.'):
            if x.isdigit():
                out.append(int(x))
            else:
                out.append(x)
        return out
    return tup(a) > tup(b)

# ===== AI 过滤配置 =====
AI_DEFAULT_PORT = 8080
# llama-server 可执行文件（官方预编译版）
AI_SERVER_DEFAULT = r'L:\工作流\千问无审查模型配置\llama-b9375-cuda13\llama-server.exe'

# 云端 API 服务商预设（选服务商自动填 API 地址）
AI_PROVIDERS = {
    '智谱开放平台': 'https://open.bigmodel.cn/api/paas/v4',
    '硅基流动': 'https://api.siliconflow.cn/v1',
    '深度求索(DeepSeek)': 'https://api.deepseek.com/v1',
    'OpenRouter': 'https://openrouter.ai/api/v1',
    'OpenAI': 'https://api.openai.com/v1',
    'Ollama(本地)': 'http://127.0.0.1:11434/v1',
    '自定义': '',
}
# 模型预设：名称 -> (主模型, 视觉模型)
AI_MODEL_PRESETS = {
    '内置4B（无审查·6G显存）': (
        r'L:\ComfyUI\ComfyUI\models\LLM\Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q6_K.gguf',
        r'L:\ComfyUI\ComfyUI\models\LLM\mmproj-Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-BF16.gguf',
    ),
    '内置9B（12G显存）': (
        r'L:\ComfyUI\ComfyUI\models\LLM\Qwen3.5-9B-Uncensored-HauhauCS-Aggressive-Q4_K_M.gguf',
        r'L:\ComfyUI\ComfyUI\models\LLM\mmproj-Qwen3.5-9B-Uncensored-HauhauCS-Aggressive-BF16.gguf',
    ),
    '自定义': (None, None),
}
# AI 判断提示词（正文图保留，无关图删除；水印不影响）
AI_JUDGE_PROMPT = ('这是网页抓取的一张图片。请判断它属于哪一类：'
                   '"正文"（人物写真、主题摄影、插画、风景等帖子正文内容）'
                   '或"无关"（logo、图标、表情包、按钮、横幅、纯色背景、文字截图等页面装饰元素）。'
                   '注意：图片带水印或网站标记不影响判断，内容为写真/主题图的仍属于正文。'
                   '只回答两个字：正文 或 无关')

# AI 判断 + 提示词生成（启用"AI生成提示词"时使用）
AI_PROMPT_PROMPT = ('这是网页抓取的一张图片。请完成两项任务：\n'
                    '1. 判断图片类别："正文"（人物写真、主题摄影、插画、风景等帖子正文内容）'
                    '或"无关"（logo、图标、表情包、按钮、横幅、文字截图等页面装饰元素），带水印不影响判断；\n'
                    '2. 如果属于"正文"，为这张图生成一份 AI 绘图提示词，用于图像生成模型复现这张图。\n'
                    '严格按以下格式输出（只输出以下三行，不要输出其他内容）：\n'
                    '类别: 正文 或 无关\n'
                    '中文: 详细的中文提示词，包含人物外貌特征、服装、姿态、表情、场景、光线氛围，'
                    '以及镜头焦距、光圈等专业摄影描述\n'
                    '英文: 英文逗号分隔的提示词tag，适合Stable Diffusion风格，'
                    '如 masterpiece, best quality, 1girl, detailed face 等\n'
                    '示例：\n'
                    '类别: 正文\n'
                    '中文: 一个18岁的东亚女孩，椭圆形脸型，深棕色眼睛直视镜头，自然水润妆容，穿着白色吊带裙，'
                    '站在海边沙滩上，金色阳光洒在脸上，背景是蓝色海洋和天空，镜头采用85mm焦距，光圈设置为f/1.8，'
                    '浅景深，柔和逆光，皮肤质感细腻\n'
                    '英文: masterpiece, best quality, 1girl, chinese girl, long black hair, brown eyes, white sundress, '
                    'beach, ocean, sunlight, backlight, 85mm, f1.8, bokeh, detailed skin, looking at viewer')
# 启用提示词时模型输出的最大 token 数
AI_PROMPT_MAX_TOKENS = 800

# AI 辅助分析：从页面 URL 样本中找出目标链接规律（规则抓不到时使用）
AI_ANALYZE_PROMPT = ('我是网页抓取工具，规则识别不到目标链接，需要你帮忙从 URL 样本中找出规律。\n'
                     '下面是页面中提取到的 URL 样本（每行一个），其中一部分是目标链接，其余是导航/装饰链接。\n'
                     '目标类型：{target_desc}\n'
                     '请找出能匹配目标链接的正则表达式（Python re 风格，只写表达式本身）。\n'
                     '注意：数字ID的长度可能变化，优先用 + 或 * 而不是固定的 {n} 数量。\n'
                     '输出严格按以下两行（没有就写"无"）：\n'
                     '链接正则: <正则表达式>\n'
                     '特征描述: <一句话说明目标链接的特征>\n'
                     '要求：正则必须能匹配样本中的目标链接，且尽量不匹配导航/装饰链接。\n'
                     'URL样本：\n{urls}')

# AI 下载前预筛：仅依据 URL 判断正文图/装饰图（文本模式，速度快）
AI_PRESCREEN_PROMPT = ('以下每行是一个图片URL（来自网页抓取）。请逐行判断：'
                       '它是帖子"正文图"（写真、摄影、插画等帖子内容）还是"装饰"'
                       '（logo、图标、头像、按钮、表情、横幅、广告）。只依据URL的路径和文件名特征判断。\n'
                       '逐行输出，每行只写两个字：下  或  跳过\n'
                       'URL列表：\n{urls}')

# ===== WASM 内存扫描（网页游戏修改器）=====
# 支持的数据类型（typed array 名称）
WASM_TYPES = ('i8', 'u8', 'i16', 'u16', 'i32', 'u32', 'f32', 'f64')
WASM_TYPE_SIZE = {'i8': 1, 'u8': 1, 'i16': 2, 'u16': 2, 'i32': 4, 'u32': 4, 'f32': 4, 'f64': 8}

# 注入页面的引导脚本：枚举 WASM 线性内存（WebAssembly.Memory / Emscripten HEAPU8.buffer）。
# 缓存的是 Memory 对象本身而非 buffer —— memory.grow() 后旧 buffer 会 detach，
# 所以每次读写都要重新取 .buffer。结果存 window.__wgWasm，页面刷新后自动重建（幂等）。
WASM_BOOT_JS = r'''
if(!window.__wgFind){window.__wgFind=function(){
 var out=[],seen=[];
 function addMem(m){
  if(!m)return;var b=null;
  try{b=m.buffer;}catch(e){return;}
  if(!b||b.byteLength<4096)return;
  for(var i=0;i<out.length;i++){if(out[i].m===m)return;}
  /* 若已按裸 ArrayBuffer 登记过同一块内存，换成 Memory 条目（能跟随 grow） */
  for(var j=out.length-1;j>=0;j--){if(out[j].ab&&out[j].ab===b){out.splice(j,1);}}
  out.push({m:m});}
 function addBuf(b){
  if(!b||b.byteLength<65536)return;
  for(var i=0;i<out.length;i++){var e=out[i];var eb=null;
   try{eb=e.m?e.m.buffer:e.ab;}catch(err){}
   if(eb===b)return;}
  out.push({ab:b});}
 function look(o,d){
  if(d>3||o===null||o===undefined||out.length>=64)return;
  try{if(o instanceof WebAssembly.Memory){addMem(o);return;}}catch(e){}
  if(typeof o!=='object')return;
  if(o===document||o===navigator||o===location||o===history||o===performance)return;
  if(seen.indexOf(o)>=0)return;seen.push(o);
  if(seen.length>4000)return;
  var ks;try{ks=Object.keys(o);}catch(e){return;}
  if(ks.length>500)ks=ks.slice(0,500);
  for(var i=0;i<ks.length;i++){try{var v=o[ks[i]];
   if(v instanceof WebAssembly.Memory){addMem(v);continue;}
   if(v instanceof ArrayBuffer){addBuf(v);continue;}
   if(v&&typeof v==='object'&&v.buffer instanceof ArrayBuffer&&v.byteLength!==undefined){addBuf(v.buffer);continue;}
   look(v,d+1);
  }catch(e){}}
 }
 try{look(window,0);}catch(e){}
 try{var cand=[window.wasmMemory,(window.Module&&window.Module.wasmMemory),window.__wasmMemory];
  for(var i=0;i<cand.length;i++){var c=cand[i];
   if(c instanceof WebAssembly.Memory){addMem(c);}
   else if(c instanceof ArrayBuffer){addBuf(c);}}}catch(e){}
 try{var h=[window.HEAPU8,window.HEAPU32,window.HEAPF32,window.HEAPF64];
  for(var j=0;j<h.length;j++){if(h[j]&&h[j].buffer instanceof ArrayBuffer){addBuf(h[j].buffer);}}}catch(e){}
 return out;};}
if(!window.__wgMem){window.__wgMem=function(){
 var W=window.__wgWasm;
 if(!W||!W.m||!W.m.length){W=window.__wgWasm={m:window.__wgFind(),t:Date.now()};}
 return W;};}
if(!window.__wgBuf){window.__wgBuf=function(i){
 var W=window.__wgMem();var e=W.m[i];if(!e)return null;
 try{return e.m?e.m.buffer:e.ab;}catch(err){return null;}};}
if(!window.__wgRead){window.__wgRead=function(i,t,o){
 var b=window.__wgBuf(i);if(!b)return null;
 var d=new DataView(b);
 try{switch(t){
  case 'i8':return d.getInt8(o);
  case 'u8':return d.getUint8(o);
  case 'i16':return d.getInt16(o,true);
  case 'u16':return d.getUint16(o,true);
  case 'i32':return d.getInt32(o,true);
  case 'u32':return d.getUint32(o,true);
  case 'f32':return d.getFloat32(o,true);
  case 'f64':return d.getFloat64(o,true);}}catch(e){return null;}
 return null;};}
if(!window.__wgWrite){window.__wgWrite=function(i,t,o,v){
 var b=window.__wgBuf(i);if(!b)return null;
 var d=new DataView(b);
 try{switch(t){
  case 'i8':d.setInt8(o,v);break;
  case 'u8':d.setUint8(o,v);break;
  case 'i16':d.setInt16(o,v,true);break;
  case 'u16':d.setUint16(o,v,true);break;
  case 'i32':d.setInt32(o,v,true);break;
  case 'u32':d.setUint32(o,v,true);break;
  case 'f32':d.setFloat32(o,v,true);break;
  case 'f64':d.setFloat64(o,v,true);break;
  default:return null;}}catch(e){return null;}
 return window.__wgRead(i,t,o);};}
true;
'''

# 配置文件路径
CONFIG_FILE = os.path.join(os.path.expanduser('~'), '.scrapling_grabber_config.json')


def load_config():
    """加载配置文件"""
    try:
        import json
        with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return {}


def save_config(cfg):
    """保存配置文件"""
    try:
        import json
        with open(CONFIG_FILE, 'w', encoding='utf-8') as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def safe_filename(name):
    """生成安全的文件名"""
    import re
    name = re.sub(r'[\\/:*?"<>|]', '_', name)
    name = name.strip('. ')
    return name[:80] if name else 'untitled'


def download_image(url, save_path, timeout=15):
    """下载单张图片（直连优先，避开系统里的失效代理）

    注意：像 xchina 这种 CDN 对「不存在的原图编号」会回 **200 + 一小段 HTML**，
    只看状态码会把网页存成 .jpg，所以这里也要验文件头。
    """
    try:
        resp = http_get(url, headers=IMAGE_HEADERS, timeout=timeout)
        if resp.status_code != 200:
            return None
        data = resp.content
        if not looks_like_media(data):
            return None
        with open(save_path, 'wb') as f:
            f.write(data)
        return len(data)
    except Exception as e:
        return None


def json_item_array(obj, depth=0):
    """在 JSON 里找「元素为 dict 的数组」（接口通常包一层 data/list）"""
    if depth > 4:
        return None
    if isinstance(obj, list):
        return obj if (len(obj) >= 2 and isinstance(obj[0], dict)) else None
    if isinstance(obj, dict):
        for k in ('data', 'list', 'items', 'results', 'rows', 'records', 'posts'):
            if k in obj:
                a = json_item_array(obj[k], depth + 1)
                if a:
                    return a
        for v in obj.values():
            a = json_item_array(v, depth + 1)
            if a:
                return a
    return None


def api_url_candidates(html, base):
    """从页面脚本里找可能的 AJAX 数据接口地址"""
    import re as _re
    from urllib.parse import urljoin as _uj, urlparse as _up
    txt = '\n'.join(_re.findall(r'<script[^>]*>(.*?)</script>', html or '', _re.S | _re.I))
    net = _up(base).netloc
    outs = []
    pats = (
        r'url\s*:\s*[\'"]([^\'"]+)[\'"]',
        r'\$\.(?:get|post|getJSON)\s*\(\s*[\'"]([^\'"]+)[\'"]',
        r'fetch\s*\(\s*[\'"]([^\'"]+)[\'"]',
        r'axios\.(?:get|post)\s*\(\s*[\'"]([^\'"]+)[\'"]',
    )
    for p in pats:
        for m in _re.finditer(p, txt):
            u = m.group(1).strip()
            if not u or u.lower().endswith(('.js', '.css', '.png', '.jpg', '.ico', '.svg')):
                continue
            full = _uj(base, u)
            if _up(full).netloc == net and full not in outs:
                outs.append(full)
    return outs[:6]


def discover_links_from_api(url, html, log=None, timeout=15, limit=500):
    """列表由 JS 动态加载时（首页 HTML 里根本没有详情页链接），从数据接口还原详情页链接。

    典型：$.ajax({url:'database.php'}) 返回 {"data":[{createtime,image}]}，
    详情页地址写在脚本模板里 href="/girl${item.createtime}.html"。
    """
    import re as _re
    import json as _json
    from urllib.parse import urlparse as _up
    if log is None:
        log = lambda *a, **k: None
    try:
        cands = api_url_candidates(html, url)
        if not cands:
            return []
        txt = '\n'.join(_re.findall(r'<script[^>]*>(.*?)</script>', html or '', _re.S | _re.I))
        # POST 参数：$.ajax({data:{page:currentPage}})
        body = None
        m = _re.search(r'data\s*:\s*\{([^}]*)\}', txt)
        if m:
            kv = []
            for k, v in _re.findall(r'([\w\-]+)\s*:\s*([^,]+)', m.group(1)):
                v = v.strip().strip('\'"')
                if v.startswith(('current', 'page', 'p')):
                    v = '1'
                kv.append((k, v))
            body = kv or None
        # 详情页拼接模板
        tpl = None
        for p in (r'(?:href|src)\s*=\s*[\'"`]([^\'"`]*?)\$\{item\.(\w+)\}([^\'"`]*)[\'"`]',
                  r'(?:href|src)\s*=\s*[\'"`]([^\'"`]*?)[\'"`]\s*\+\s*item\.(\w+)\s*\+\s*[\'"`]([^\'"`]*)[\'"`]',
                  r'(?:href|src)\s*=\s*[\'"`]([^\'"`]*?)[\'"`]\s*\+\s*item\.(\w+)'):
            mm = _re.search(p, txt)
            if mm:
                pre = mm.group(1)
                if pre.startswith('/'):
                    o = _up(url)
                    pre = '%s://%s%s' % (o.scheme, o.netloc, pre)
                tpl = (pre, mm.group(2), mm.group(3) if (mm.lastindex or 0) >= 3 else '')
                break
        items = None
        for c in cands:
            for method in ('GET', 'POST'):
                try:
                    if method == 'GET':
                        r = http_get(c, timeout=timeout)
                    else:
                        sess = HttpSessions.get(False)
                        r = sess.post(c, data=dict(body or [('page', '1')]),
                                      headers=dict(BROWSER_HEADERS), timeout=(10, timeout), verify=False)
                    t = (getattr(r, 'text', '') or '').strip()
                    if not t.startswith(('{', '[')):
                        continue
                    arr = json_item_array(_json.loads(t))
                    if arr:
                        items = arr
                        log('接口探测命中: %s（%s，%d 条记录）' % (c, method, len(arr)))
                        break
                except Exception:
                    continue
            if items:
                break
        if not items:
            return []
        net = _up(url).netloc
        links, seen = [], set()
        for it in items[:limit]:
            if not isinstance(it, dict):
                continue
            link = ''
            for _k, v in it.items():
                vs = str(v)
                if vs.startswith(('http://', 'https://')):
                    link = vs
                    break
            if not link and tpl:
                v = str(it.get(tpl[1], ''))
                if v:
                    link = tpl[0] + v + tpl[2]
            if link and link not in seen and _up(link).netloc == net:
                seen.add(link)
                links.append(link)
        return links
    except Exception as e:
        log('接口探测失败: %s' % e)
        return []


class ScraplingGrabberGUI:
    """Scrapling 图片爬虫 GUI"""

    def __init__(self, root):
        self.root = root
        # 拖放能力由 main() 在构造前挂到 root 上（v3.1.40：之前这里读 self.dnd_ok
        # 会因赋值晚于构造而 AttributeError，导致窗口永远出不来）
        self.dnd_ok = getattr(root, '_wb_dnd', False)
        self.root.title('%s %s' % (APP_NAME, APP_VERSION))
        self.root.geometry('980x800')
        self.root.minsize(860, 640)
        # Windows 上 Tk 最大化后还原失灵的兜底：F11 切换最大化/还原，Esc 强制恢复原尺寸
        self.root.bind('<F11>', self._toggle_maximize)
        self.root.bind('<Escape>', self._restore_window)

        self.is_running = False
        self.stop_flag = threading.Event()
        self.pause_flag = threading.Event()  # 暂停标志
        # v4.2.19：两层目录（站名/模特）时的图片名前缀表
        # key = 规范化后的绝对目录路径，value = '283_'
        # 没有独立套图层的站点，靠这个前缀避免同模特多套图互相覆盖。
        self._dir_name_prefix = {}
        # v4.2.1 任务队列：运行中也能继续往里排任务，前一个跑完自动接下一个。
        # 只做「串行」不做并行 —— HttpSessions/限速器/日志/TaskTree/停止标志全是单例，
        # 两个任务同时跑会互相覆盖（任务列表串行、日志混行、停止停不干净）。
        self._job_queue = []          # [{'no','url','dir', ...参数快照}]
        self._job_seq = 0             # 队列编号自增（删完重排也不用重复）
        self._cur_job = None          # 正在跑的那一个（队列窗口里显示"运行中"）
        self._stop_then_next = False  # 「跳过当前继续下一个」的一次性标记
        self._queue_keep_log = False  # 队列接续时不清屏，保留上一轮日志
        self.cfg = load_config()
        # v4.2.14：恢复上次填的登录 Cookie（整站要登录的站用，作用域按当初那个网址算）
        try:
            _ck_saved = self.cfg.get('user_cookie') or ''
            if _ck_saved:
                set_user_cookie(_ck_saved, self.cfg.get('user_cookie_url') or '',
                                ua=self.cfg.get('user_cookie_ua') or '')
        except Exception:
            pass
        # 「本次取页面」的临时结果（CDP 直读图片列表、页面里的 m3u8 流地址）走线程本地：
        # 全站模式是多线程并发抓帖的，用实例属性会被别的线程覆盖（v3.1.15 修串图）
        self._cdp_tls = threading.local()
        # AI 过滤状态
        self.ai_proc = None          # llama-server 进程
        self._ai_busy = False
        self.ai_ok = False           # 服务是否就绪
        self.ai_cache = {}           # 图片路径 -> 判断结果缓存
        self._ai_state = '未启动'     # 服务状态（工作线程写入，主线程轮询显示）
        self.ai_toggle_btn = None    # 设置窗口里的启停按钮（打开设置窗口时才创建）
        self.ai_status_var = None    # 设置窗口里的状态标签
        self.settings_win = None     # 设置窗口句柄
        self._debug_browser_started = False  # 本会话是否启动过调试浏览器（关闭时按需清理）
        self._exit_cleanup_thread = None     # 退出清理后台线程句柄（main 里 join）

        self._setup_theme()
        self._create_widgets()
        self._load_settings()
        # 窗口关闭时保存设置
        self.root.protocol('WM_DELETE_WINDOW', self._on_closing)
        # 新开软件自动清理残留 llama-server（上次异常退出/手动启动留下的常驻进程）
        # 放到后台线程跑：原先在主线程同步做端口探测+taskkill，最坏会卡几秒（窗口出来后僵住）
        self.root.after(1200, lambda: threading.Thread(
            target=self._kill_stale_llama, daemon=True).start())
        # 显示内核版本信息
        self._log('%s %s' % (APP_NAME, APP_VERSION))
        self._log('Python 版本: %s' % sys.version.split()[0])
        try:
            import scrapling
            self._log('Scrapling 版本: %s' % getattr(scrapling, '__version__', '未知'))
        except Exception:
            self._log('Scrapling 版本: 未安装')

        # v4.0.2：启动第一屏就报「取页用的 TLS 通道」。
        # 一旦降级成 python-requests，Cloudflare 站点必然 403（Just a moment…），
        # 贴日志第一屏就能判断是「被站点拦」还是「识别规则不匹配」。
        try:
            self._log('TLS 通道: %s' % self._tls_backend_note())
        except Exception:
            pass

        # IP 池：把池的状态打进日志面板。平时不启动，只有站点按 IP 封禁时才自动拉起，
        # 用户不需要做任何配置（节点直接读本机 v2rayN 的节点库）
        try:
            import proxy_pool
            proxy_pool.set_log_sink(self._log)
        except Exception:
            pass

    # ===== 界面主题 =====
    def _setup_theme(self):
        """初始化主题（默认深色科技蓝，配置记住上次选择）"""
        name = self.cfg.get('ui_theme') or 'dark'
        if name not in THEMES:
            name = 'dark'
        self.theme_name = name
        try:
            self.style = ttk.Style(self.root)
        except Exception:
            self.style = ttk.Style()
        try:
            self.style.theme_use('clam')  # clam 支持自定义配色，其他主题改不动
        except Exception:
            pass
        try:
            self.root.option_add('*Font', FONT_UI)
        except Exception:
            pass
        self._apply_theme()

    def _cfg(self, name, **kw):
        """安全设置 ttk 样式（个别选项在部分 Tk 版本不支持，跳过该选项即可）"""
        try:
            self.style.configure(name, **kw)
            return
        except Exception:
            pass
        for k, v in kw.items():
            try:
                self.style.configure(name, **{k: v})
            except Exception:
                pass

    def _map(self, name, **kw):
        try:
            self.style.map(name, **kw)
            return
        except Exception:
            pass
        for k, v in kw.items():
            try:
                self.style.map(name, **{k: v})
            except Exception:
                pass

    def _apply_theme(self):
        """应用当前主题：ttk 控件样式 + 原生 tk 控件配色"""
        p = THEMES.get(self.theme_name, THEMES['dark'])
        self.palette = p
        try:
            self.root.configure(background=p['bg'])
        except Exception:
            pass

        # ---- 全局默认：面板底色统一，控件自动融入卡片 ----
        self._cfg('.', background=p['surface'], foreground=p['fg'],
                  fieldbackground=p['input'], bordercolor=p['border'],
                  troughcolor=p['bg'], focuscolor=p['accent'],
                  selectbackground=p['select'], selectforeground=p['fg'],
                  font=FONT_UI, borderwidth=1)
        self._cfg('TFrame', background=p['surface'], borderwidth=0, relief='flat')
        self._cfg('Card.TFrame', background=p['surface'], borderwidth=1,
                  relief='solid', bordercolor=p['border'])
        self._cfg('Header.TFrame', background=p['surface'], borderwidth=0, relief='flat')
        self._cfg('TLabel', background=p['surface'], foreground=p['fg'])
        self._cfg('Muted.TLabel', foreground=p['muted'])
        self._cfg('Danger.TLabel', foreground=p['danger'])
        self._cfg('Title.TLabel', font=FONT_TITLE, foreground=p['accent'])
        self._cfg('Strong.TLabel', foreground=p['fg'], font=(UI_FONT, 9, 'bold'))
        self._cfg('Link.TLabel', foreground=p['accent'],
                  font=(UI_FONT, 9, 'underline'))

        # ---- 按钮：主色 / 危险色 / 普通 ----
        self._cfg('TButton', background=p['btn'], foreground=p['fg'],
                  bordercolor=p['border'], lightcolor=p['btn'], darkcolor=p['btn'],
                  padding=(6, 4), anchor='center', relief='flat', focuscolor=p['accent'])
        self._map('TButton',
                  background=[('active', p['btn_active']), ('pressed', p['btn_pressed']),
                              ('disabled', p['btn_disabled_bg'])],
                  foreground=[('disabled', p['btn_disabled_fg'])],
                  bordercolor=[('focus', p['accent'])])
        for sname, base, active in (('Accent.TButton', 'accent', 'accent_active'),
                                    ('Danger.TButton', 'danger', 'danger_active')):
            self._cfg(sname, background=p[base], foreground=p['accent_fg'],
                      bordercolor=p[base], lightcolor=p[base], darkcolor=p[base],
                      padding=(6, 4), anchor='center', relief='flat')
            self._map(sname,
                      background=[('active', p[active]), ('pressed', p[active]),
                                  ('disabled', p['btn_disabled_bg'])],
                      foreground=[('disabled', p['btn_disabled_fg'])])

        # ---- 顶部工具行专用：紧凑按钮（取消 clam 的等宽下限 width=-1，并收紧内边距，
        #      让「运行控制 + 工具入口 + 抓取参数 + 浏览器/高级」能挤进同一行且不留空档）----
        _row_pad = (4, 2)
        self._cfg('Row.TButton', background=p['btn'], foreground=p['fg'],
                  bordercolor=p['border'], lightcolor=p['btn'], darkcolor=p['btn'],
                  width=-1, padding=_row_pad, anchor='center', relief='flat',
                  focuscolor=p['accent'])
        self._map('Row.TButton',
                  background=[('active', p['btn_active']), ('pressed', p['btn_pressed']),
                              ('disabled', p['btn_disabled_bg'])],
                  foreground=[('disabled', p['btn_disabled_fg'])],
                  bordercolor=[('focus', p['accent'])])
        for sname, base, active in (('Row.Accent.TButton', 'accent', 'accent_active'),
                                    ('Row.Danger.TButton', 'danger', 'danger_active')):
            self._cfg(sname, background=p[base], foreground=p['accent_fg'],
                      bordercolor=p[base], lightcolor=p[base], darkcolor=p[base],
                      width=-1, padding=_row_pad, anchor='center', relief='flat')
            self._map(sname,
                      background=[('active', p[active]), ('pressed', p[active]),
                                  ('disabled', p['btn_disabled_bg'])],
                      foreground=[('disabled', p['btn_disabled_fg'])])

        # ---- 高级面板「功能入口」：比紧凑按钮大一档、加粗、带主色描边，右侧对齐看起来更醒目 ----
        self._cfg('Feature.TButton', background=p['btn_active'], foreground=p['fg'],
                  bordercolor=p['accent'], lightcolor=p['btn_active'], darkcolor=p['btn_active'],
                  width=-1, padding=(16, 6), anchor='center', relief='flat',
                  font=(UI_FONT, 10, 'bold'), focuscolor=p['accent'])
        self._map('Feature.TButton',
                  background=[('active', p['btn_pressed']), ('pressed', p['btn_pressed']),
                              ('disabled', p['btn_disabled_bg'])],
                  foreground=[('disabled', p['btn_disabled_fg'])],
                  bordercolor=[('active', p['accent'])])

        # ---- 输入框 / 下拉 / 数字框 ----
        common = dict(fieldbackground=p['input'], foreground=p['fg'],
                      background=p['input'], bordercolor=p['border'],
                      insertcolor=p['fg'], padding=(5, 4), relief='flat')
        for wname, extra in (('TEntry', {}), ('TCombobox', {'arrowcolor': p['fg']}),
                             ('TSpinbox', {'arrowcolor': p['fg']})):
            self._cfg(wname, **dict(common, **extra))
            self._map(wname, bordercolor=[('focus', p['accent'])],
                      fieldbackground=[('readonly', p['input'])])
        # 顶部工具行专用的紧凑输入控件（与紧凑按钮同高，省宽度）
        row_common = dict(common, padding=(4, 2))
        for wname, extra in (('Row.TEntry', {}), ('Row.TCombobox', {'arrowcolor': p['fg']})):
            self._cfg(wname, **dict(row_common, **extra))
            self._map(wname, bordercolor=[('focus', p['accent'])],
                      fieldbackground=[('readonly', p['input'])])

        # ---- 复选框 / 单选（勾 mark 用 indicatorforeground 画，必须显式给出）----
        for wname in ('TCheckbutton', 'TRadiobutton'):
            self._cfg(wname, background=p['surface'], foreground=p['fg'],
                      indicatorcolor=p['input'], indicatorbackground=p['input'],
                      indicatorforeground=p['accent'],
                      bordercolor=p['border'], focuscolor=p['surface'])
            self._map(wname, indicatorcolor=[('selected', p['accent'])],
                      indicatorbackground=[('selected', p['accent']),
                                           ('pressed', p['btn_active']),
                                           ('active', p['btn_active'])],
                      indicatorforeground=[('selected', p['accent_fg']),
                                           ('disabled', p['muted'])],
                      background=[('active', p['surface'])],
                      foreground=[('disabled', p['muted'])])

        # ---- 标签页 ----
        self._cfg('TNotebook', background=p['bg'], bordercolor=p['border'], tabmargins=(2, 1, 2, 0))
        self._cfg('TNotebook.Tab', background=p['surface'], foreground=p['muted'],
                  bordercolor=p['border'], padding=(14, 6), font=FONT_UI)
        self._map('TNotebook.Tab',
                  background=[('selected', p['accent']), ('active', p['btn_active'])],
                  foreground=[('selected', p['accent_fg']), ('active', p['fg'])],
                  bordercolor=[('selected', p['accent'])])

        # ---- 分组框 ----
        self._cfg('TLabelframe', background=p['surface'], bordercolor=p['border'], relief='solid')
        self._cfg('TLabelframe.Label', background=p['surface'], foreground=p['accent'], font=FONT_UI_BOLD)
        self._cfg('TSeparator', background=p['border'])

        # ---- 表格 ----
        self._cfg('Treeview', background=p['surface'], fieldbackground=p['surface'],
                  foreground=p['fg'], bordercolor=p['border'], rowheight=26, relief='flat')
        self._cfg('Treeview.Heading', background=p['head_bg'], foreground=p['muted'],
                  font=FONT_UI_BOLD, bordercolor=p['border'], relief='flat', padding=(6, 5))
        self._map('Treeview', background=[('selected', p['select'])],
                  foreground=[('selected', p['fg'])])
        self._map('Treeview.Heading', background=[('active', p['btn_active'])])

        # ---- 滚动条 / 进度条 ----
        for wname in ('Vertical.TScrollbar', 'Horizontal.TScrollbar'):
            self._cfg(wname, background=p['btn'], troughcolor=p['surface'],
                      bordercolor=p['border'], arrowcolor=p['fg'], relief='flat', borderwidth=0)
            self._map(wname, background=[('active', p['btn_active'])])
        self._cfg('TProgressbar', background=p['accent'], troughcolor=p['surface'],
                  bordercolor=p['border'], lightcolor=p['accent'], darkcolor=p['accent'])

        # ---- 原生控件（Text / Listbox / Canvas / Menu）----
        self._apply_widget_theme()

    def _apply_widget_theme(self, widget=None):
        """递归给原生 tk 控件上色（ttk 样式管不到它们）"""
        p = getattr(self, 'palette', THEMES['dark'])
        if widget is None:
            widget = self.root
        stack = [widget]
        while stack:
            w = stack.pop()
            try:
                if isinstance(w, (tk.Tk, tk.Toplevel)):
                    w.configure(background=p['bg'])
                elif isinstance(w, tk.Text):
                    w.configure(background=p['text_bg'], foreground=p['fg'],
                                insertbackground=p['fg'], selectbackground=p['select'],
                                selectforeground=p['fg'], relief='flat', borderwidth=0,
                                highlightthickness=1, highlightbackground=p['border'],
                                highlightcolor=p['border'])
                    # 对话气泡 / 日志高亮跟随主题
                    for tag, key, val in (
                            ('ts', 'foreground', p['tag_ts']),
                            ('req', 'foreground', p['tag_req']),
                            ('resp', 'foreground', p['tag_resp']),
                            ('tool', 'foreground', p['tag_tool']),
                            ('sep', 'foreground', p['tag_sep']),
                            ('req_bubble', 'background', p['bubble_req']),
                            ('resp_bubble', 'background', p['bubble_resp']),
                            ('user', 'background', p['bubble_req']),
                            ('assistant', 'background', p['bubble_resp']),
                    ):
                        try:
                            w.tag_configure(tag, **{key: val})
                        except Exception:
                            pass
                elif isinstance(w, tk.Listbox):
                    w.configure(background=p['input'], foreground=p['fg'],
                                selectbackground=p['select'], selectforeground=p['fg'],
                                relief='flat', borderwidth=1, highlightthickness=1,
                                highlightbackground=p['border'], highlightcolor=p['border'])
                elif isinstance(w, tk.Canvas):
                    w.configure(background=p['surface'], highlightthickness=0)
                elif isinstance(w, tk.Menu):
                    w.configure(background=p['surface'], foreground=p['fg'],
                                activebackground=p['accent'], activeforeground=p['accent_fg'],
                                borderwidth=1, relief='flat', activeborderwidth=0)
            except Exception:
                pass
            try:
                stack.extend(w.winfo_children())
            except Exception:
                pass

    def _toggle_theme(self):
        """深浅主题一键切换"""
        self.theme_name = 'light' if self.theme_name == 'dark' else 'dark'
        self.cfg['ui_theme'] = self.theme_name
        save_config(self.cfg)
        self._apply_theme()
        try:
            self.theme_btn.configure(
                text='切换深色' if self.theme_name == 'light' else '切换浅色')
        except Exception:
            pass
        try:
            self._log('界面主题已切换：%s' % ('浅色简约' if self.theme_name == 'light' else '深色科技蓝'))
        except Exception:
            pass

    def _dir_remember(self, path=None):
        """把目录记进历史（最近 12 个，当前值排最前）"""
        d = (path or self.dir_var.get()).strip()
        if not d:
            return
        d = os.path.normpath(d)
        hist = [x for x in getattr(self, '_dir_history', []) if os.path.normpath(x) != d]
        self._dir_history = ([d] + hist)[:12]

    def _dir_refresh_combo(self):
        """刷新设置窗口里的保存目录下拉（历史目录，最多 12 个，当前值排最前）"""
        combo = getattr(self, 'dir_combo', None)
        if combo is None:
            return
        try:
            if not combo.winfo_exists():
                return
        except Exception:
            self.dir_combo = None
            return
        try:
            self._dir_remember(self.dir_var.get())
            combo['values'] = list(self._dir_history)
        except Exception:
            pass

    def _on_dir_pick(self):
        """从下拉里选了历史目录 → 记为最近使用并立即保存设置"""
        try:
            self._dir_remember(self.dir_var.get())
            self._save_settings()
            self._dir_refresh_combo()
            self._log('保存目录已切换为: %s' % self.dir_var.get())
        except Exception:
            pass

    def _toggle_advanced(self):
        """展开/收起顶部高级选项面板"""
        if getattr(self, '_adv_packed', False):
            self.adv_frame.pack_forget()
            self.adv_toggle_btn.configure(text='高级选项 ▾')
            self._adv_packed = False
        else:
            self.adv_frame.pack(fill='x', pady=(6, 4))
            self.adv_toggle_btn.configure(text='收起选项 ▴')
            self._adv_packed = True
            # 面板比工具行宽：把窗口最小宽度抬到能完整显示面板，避免展开后被右侧切掉
            try:
                need = int(self.adv_frame.winfo_reqwidth()) + 44
                if need > 880:
                    self.root.minsize(need, 640)
            except Exception:
                pass

    # ===== 运行控制行（暂停/停止/重试失败）的显隐 =====
    def _show_run_bar(self, show=True):
        """运行控制行平时隐藏（顶部只留网址那一行）；
        开始抓取时自动出现，任务结束且没有可重试任务时自动收起"""
        bf = getattr(self, 'btn_frame', None)
        if bf is None:
            return

        def _apply():
            try:
                adv = getattr(self, 'adv_frame', None)
                if show:
                    if not bf.winfo_manager():
                        if adv is not None and adv.winfo_manager():
                            bf.pack(fill='x', pady=(3, 1), before=adv)
                        else:
                            bf.pack(fill='x', pady=(3, 1))
                    self._run_bar_visible = True
                else:
                    if bf.winfo_manager():
                        bf.pack_forget()
                    self._run_bar_visible = False
            except Exception:
                pass

        # 可能从工作线程调用：统一回到主线程再动控件
        try:
            self.root.after(0, _apply)
        except Exception:
            _apply()

    def _sync_run_bar(self):
        """运行中、或列表里还有失败任务可重试 → 保持显示；否则收起
        （顺带把「重试失败」按钮校准成：真的存在失败任务才可用）"""
        show = bool(getattr(self, 'is_running', False))
        if not show and getattr(self, 'retry_btn', None) is not None:
            try:
                has_failed = False
                for item in self.task_tree.get_children():
                    vals = self.task_tree.item(item, 'values')
                    if len(vals) > 5 and str(vals[5]) in ('失败', '部分失败'):
                        has_failed = True
                        break
                self.retry_btn.config(state=('normal' if has_failed else 'disabled'))
                show = has_failed
            except Exception:
                try:
                    show = str(self.retry_btn.cget('state')) != 'disabled'
                except Exception:
                    show = False
        self._show_run_bar(show)


    def _load_url_history(self):
        """加载网址历史记录"""
        try:
            history = self.cfg.get('url_history', [])
            self.url_combo['values'] = history
        except Exception:
            pass

    def _save_url_history(self, url):
        """保存网址历史记录"""
        try:
            history = self.cfg.get('url_history', [])
            if url in history:
                history.remove(url)
            history.insert(0, url)
            history = history[:20]  # 最多保存20条
            self.cfg['url_history'] = history
            self.url_combo['values'] = history
            save_config(self.cfg)
        except Exception:
            pass

    def _load_settings(self):
        """从配置文件恢复上次的设置"""
        self.url_var.set(self.cfg.get('url', ''))
        default_dir = os.path.join(os.getcwd(), 'downloads')
        self._dir_history = list(self.cfg.get('save_dirs') or [])
        self.dir_var.set(os.path.normpath(self.cfg.get('save_dir') or default_dir))
        self._dir_remember(self.dir_var.get())
        # 酒馆目录（可在设置里改）
        self.st_dir_var.set(self.cfg.get('sillytavern_dir') or r'L:\SillyTavern-1.11.5整合包\SillyTavern-1.11.5')
        self.threads_var.set(self.cfg.get('threads', 4))
        try:
            set_rate_gap(self.cfg.get('req_gap', 1.2))
        except Exception:
            pass
        self.timeout_var.set(self.cfg.get('timeout', 15))
        self.smart_filter_var.set(self.cfg.get('smart_filter', True))
        self.download_video_var.set(self.cfg.get('download_video', False))
        self.render_mode_var.set(self.cfg.get('render_mode', '直连模式'))
        self.grab_mode_var.set(self.cfg.get('grab_mode', '单页'))
        # 范围（v3.1.13 起拆成起始/终止两个框；旧配置里的 '20' / '15-60' 自动拆开）
        _rng_s, _rng_e = split_legacy_range(self.cfg.get('post_range', '20'))
        self.post_range_start_var.set(self.cfg.get('post_range_start', _rng_s))
        self.post_range_end_var.set(self.cfg.get('post_range_end', _rng_e))
        # 页码（v3.1.14 起同样拆成两个框；旧键 page_num 的 '0'=不限 / '5' 自动转换）
        _pg_s, _pg_e = split_legacy_page_range(self.cfg.get('page_num', '0'))
        self.page_range_start_var.set(self.cfg.get('page_range_start', _pg_s))
        self.page_range_end_var.set(self.cfg.get('page_range_end', '' if not _pg_e else _pg_e))
        self.min_size_var.set(self.cfg.get('min_size', 0))
        if hasattr(self, 'dedup_var'):
            self.dedup_var.set(self.cfg.get('dedup', True))
        if hasattr(self, 'convert_webp_var'):
            self.convert_webp_var.set(self.cfg.get('convert_webp', False))
            self.convert_avif_var.set(self.cfg.get('convert_avif', False))
            self.jpg_quality_var.set(self.cfg.get('jpg_quality', 90))
        if hasattr(self, 'orig_img_var'):
            self.orig_img_var.set(self.cfg.get('orig_img', True))
        # v4.0.0：两层翻页各自开关（旧键 auto_page / auto_page_max 自动迁移）
        if hasattr(self, 'web_page_var'):
            self.web_page_var.set(self.cfg.get('web_page', True))
        if hasattr(self, 'post_page_var'):
            self.post_page_var.set(self.cfg.get('post_page', self.cfg.get('auto_page', True)))
        if hasattr(self, 'post_page_max_var'):
            self.post_page_max_var.set(int(self.cfg.get('post_page_max',
                                                       self.cfg.get('auto_page_max', 0)) or 0))
        # AI 过滤设置（v3.1.20：模型列表动态化，不再有内置预设；ai_preset 存的是目录模型名）
        self.ai_filter_var.set(self.cfg.get('ai_filter', False))
        self.ai_prompt_var.set(self.cfg.get('ai_prompt', False))
        self.ai_auto_stop_var.set(self.cfg.get('ai_auto_stop', False))
        self.ai_prescreen_var.set(self.cfg.get('ai_prescreen', False))
        self.ai_preset_var.set(self.cfg.get('ai_preset', ''))
        self.ai_model_var.set(self.cfg.get('ai_model', ''))
        self.ai_mmproj_var.set(self.cfg.get('ai_mmproj', ''))
        self.ai_server_var.set(self.cfg.get('ai_server', AI_SERVER_DEFAULT))
        self.ai_port_var.set(self.cfg.get('ai_port', AI_DEFAULT_PORT))
        self.ai_chat_ctx_var.set(self.cfg.get('ai_chat_ctx', 12))
        self.ai_mode_var.set(self.cfg.get('ai_mode', 'local'))
        self.ai_api_base_var.set(self.cfg.get('ai_api_base', ''))
        # 按地址反推服务商预设（命中则选中，否则自定义）
        cur_base = self.ai_api_base_var.get().strip().rstrip('/')
        matched = next((k for k, v in AI_PROVIDERS.items() if v and v == cur_base), '自定义')
        self.ai_provider_var.set(matched)
        # 各服务商独立配置（Key/LLM/VLM/模型列表），切服务商自动带上
        self._ai_providers_cfg = dict(self.cfg.get('ai_providers_cfg') or {})
        pcfg = self._ai_providers_cfg.get(matched) or {}
        self.ai_api_key_var.set(pcfg.get('key', self.cfg.get('ai_api_key', '')))
        self.ai_api_key_var.set(self.cfg.get('ai_api_key', ''))
        self.ai_api_model_var.set(pcfg.get('llm', self.cfg.get('ai_api_model', '')))
        self.ai_api_vlm_var.set(pcfg.get('vlm', self.cfg.get('ai_api_vlm', '')))
        self._ai_api_models = list(pcfg.get('models') or self.cfg.get('ai_api_models') or [])
        self.ai_api_no_thinking_var.set(self.cfg.get('ai_api_no_thinking', False))
        self.ai_api_adv_var.set(self.cfg.get('ai_api_adv', False))
        self.ai_api_temperature_var.set(self.cfg.get('ai_api_temperature', 0.3))
        self.ai_api_max_tokens_var.set(self.cfg.get('ai_api_max_tokens', 1024))
        self._ai_refresh_model_combo()

    def _save_settings(self):
        """保存当前设置到配置文件"""
        # 先把当前服务商的 Key/模型配置归档
        self._save_provider_state()
        self.cfg.pop('post_range', None)   # 旧键（单框 "20"/"15-60"）已拆成下面两个
        self.cfg.pop('page_num', None)     # 旧键（单框 "0"/"5"）已拆成 page_range_*
        self.cfg.pop('auto_page', None)    # v4.0.0：拆成 web_page / post_page
        self.cfg.pop('auto_page_max', None)
        self.cfg.update({
            'url': self.url_var.get().strip(),
            # v4.2.14：登录 Cookie 跟着设置一起存，重开软件还在
            'user_cookie': USER_COOKIE,
            'user_cookie_url': self.cfg.get('user_cookie_url') or self.url_var.get().strip(),
            'user_cookie_ua': USER_COOKIE_UA,
            'save_dir': os.path.normpath(self.dir_var.get().strip()),
            'sillytavern_dir': self.st_dir_var.get().strip() or r'L:\SillyTavern-1.11.5整合包\SillyTavern-1.11.5',
            'save_dirs': list(getattr(self, '_dir_history', [])),
            'threads': self.threads_var.get(),
            'req_gap': (self.req_gap_var.get() if hasattr(self, 'req_gap_var') else 1.2),
            'timeout': self.timeout_var.get(),
            'smart_filter': self.smart_filter_var.get(),
            'download_video': self.download_video_var.get(),
            'render_mode': self.render_mode_var.get(),
            'grab_mode': self.grab_mode_var.get(),
            'post_range_start': self.post_range_start_var.get(),
            'post_range_end': self.post_range_end_var.get(),
            'page_range_start': self.page_range_start_var.get(),
            'page_range_end': self.page_range_end_var.get(),
            # v4.0.0：网页翻页 / 帖子翻页 两个独立开关 + 各自上限
            'web_page': (self.web_page_var.get() if hasattr(self, 'web_page_var') else True),
            'post_page': (self.post_page_var.get() if hasattr(self, 'post_page_var') else True),
            'post_page_max': (self.post_page_max_var.get()
                              if hasattr(self, 'post_page_max_var') else 0),
            'min_size': self.min_size_var.get(),
            'dedup': (self.dedup_var.get() if hasattr(self, 'dedup_var') else True),
            'convert_webp': self.convert_webp_var.get(),
            'convert_avif': self.convert_avif_var.get(),
            'jpg_quality': self.jpg_quality_var.get(),
            'orig_img': getattr(self, 'orig_img_var', None) and self.orig_img_var.get(),
            # AI 过滤设置
            'ai_filter': self.ai_filter_var.get(),
            'ai_prompt': self.ai_prompt_var.get(),
            'ai_auto_stop': self.ai_auto_stop_var.get(),
            'ai_prescreen': self.ai_prescreen_var.get(),
            'ai_preset': self.ai_preset_var.get(),
            'ai_model_dir': self.ai_model_dir_var.get().strip(),
            'ai_model': self.ai_model_var.get().strip(),
            'ai_mmproj': self.ai_mmproj_var.get().strip(),
            'ai_server': self.ai_server_var.get().strip(),
            'ai_port': self.ai_port_var.get(),
            'ai_chat_ctx': self.ai_chat_ctx_var.get(),
            'ai_mode': self.ai_mode_var.get(),
            'ai_api_base': self.ai_api_base_var.get().strip(),
            'ai_api_key': self.ai_api_key_var.get().strip(),
            'ai_api_model': self.ai_api_model_var.get().strip(),
            'ai_api_vlm': self.ai_api_vlm_var.get().strip(),
            'ai_api_models': list(getattr(self, '_ai_api_models', [])),
            'ai_providers_cfg': dict(getattr(self, '_ai_providers_cfg', {})),
            'ai_api_no_thinking': self.ai_api_no_thinking_var.get(),
            'ai_api_adv': self.ai_api_adv_var.get(),
            'ai_api_temperature': self.ai_api_temperature_var.get(),
            'ai_api_max_tokens': self.ai_api_max_tokens_var.get(),
        })
        save_config(self.cfg)

    # ===== AI 智能过滤方法 =====
    def _ai_scan_model_dir(self, d):
        """扫描模型目录，返回可用模型列表 [(内部名, 主模型路径, 视觉模块路径或None, 大小文本), ...]"""
        if not d or not os.path.isdir(d):
            return []
        try:
            files = os.listdir(d)
        except Exception:
            return []
        mmprojs = {}
        for f in files:
            fl = f.lower()
            if fl.startswith('mmproj-') and fl.endswith('.gguf'):
                mmprojs[f[7:-len('.gguf')]] = os.path.join(d, f)
        def _norm(x):
            x = x.lower()
            for suf in ('-bf16', '-fp16', '-f16', '-q8', '-q4'):
                if x.endswith(suf):
                    x = x[:-len(suf)]
                    break
            return x
        def _hsize(path):
            try:
                sz = os.path.getsize(path)
            except Exception:
                return '?G'
            return '%.1fG' % (sz / 1024.0 / 1024.0 / 1024.0)
        out = []
        for f in sorted(files):
            fl = f.lower()
            if not fl.endswith('.gguf') or fl.startswith('mmproj-'):
                continue
            stem = f[:-len('.gguf')]
            mpath = os.path.join(d, f)
            mp = None
            mstem = _norm(stem)
            for key, p in mmprojs.items():
                k = _norm(key)
                if mstem == k or mstem.startswith(k) or k.startswith(mstem):
                    mp = p
                    break
            out.append((stem, mpath, mp, _hsize(mpath)))
        return out

    def _ai_refresh_model_combo(self):
        """刷新模型下拉：只列当前模型目录扫描到的模型（名后带文件大小）；校正选中到有效模型"""
        d = self.ai_model_dir_var.get().strip() or r'L:\ComfyUI\ComfyUI\models\LLM'
        self._ai_scanned_models = self._ai_scan_model_dir(d)
        displays = ['%s（%s）' % (n, sz) for n, _, _, sz in self._ai_scanned_models]
        self._ai_scan_names = {('%s（%s）' % (n, sz)): n for n, _, _, sz in self._ai_scanned_models}
        try:
            self.ai_preset_combo['values'] = displays
        except Exception:
            pass
        # 校正选中：优先匹配当前 ai_model 的 basename，否则保留原值/取第一个
        cur = self.ai_preset_var.get()
        stem_cur = cur.split('（')[0].strip()
        m = (getattr(self, 'ai_model_var', None) and self.ai_model_var.get().strip()) or ''
        if m:
            bn = os.path.basename(m)
            bn = bn[:-len('.gguf')] if bn.lower().endswith('.gguf') else bn
            for disp, stem in self._ai_scan_names.items():
                if stem == bn:
                    self.ai_preset_var.set(disp)
                    return
        for disp, stem in self._ai_scan_names.items():
            if stem == stem_cur:
                self.ai_preset_var.set(disp)
                return
        if displays:
            self.ai_preset_var.set(displays[0])

    def _ai_on_model_pick(self, e=None):
        """模型下拉选中：填主模型路径 + 自动配对视觉模块"""
        name = self.ai_preset_var.get()
        stem = name.split('（')[0].strip() if '（' in name else name
        for n, mpath, mp, _sz in getattr(self, '_ai_scanned_models', []):
            if n == stem:
                self.ai_model_var.set(os.path.normpath(mpath))
                if mp:
                    self.ai_mmproj_var.set(os.path.normpath(mp))
                    self._log('已选模型: %s（%s，已配对视觉模块）' % (n, _sz))
                else:
                    self._log('已选模型: %s（%s，未找到配对 mmproj，可手动选）' % (n, _sz))
                return
        self._log('未找到该模型: %s' % name)

    def _browse_ai_model_dir(self):
        """选模型目录 → 保存 → 刷新下拉"""
        cur = self.ai_model_dir_var.get().strip()
        init = cur if cur and os.path.isdir(cur) else None
        d = filedialog.askdirectory(title='选择模型目录（含 .gguf 主模型与 mmproj 视觉模块）', initialdir=init)
        if d:
            self.ai_model_dir_var.set(os.path.normpath(d))
            try:
                self._save_settings()
            except Exception:
                pass
            self._ai_refresh_model_combo()
            self._log('模型目录已设为: %s，检测到 %d 个可用模型' % (d, len(getattr(self, '_ai_scanned_models', []))))

    def _ai_apply_preset(self, auto=False):
        """按预设自动填充模型路径；预设路径失效自动扫描匹配；自定义弹窗点选"""
        name = self.ai_preset_var.get()
        m, v = AI_MODEL_PRESETS.get(name, (None, None))
        ok_m = m and os.path.exists(m)
        ok_v = v and os.path.exists(v)
        if ok_m:
            self.ai_model_var.set(m)
        if ok_v:
            self.ai_mmproj_var.set(v)
        if ok_m and ok_v:
            return
        # 预设路径失效（文件被移走/改名）：自动扫描模型目录重新配对
        if name != '自定义':
            found = self._ai_auto_find_model()
            if found:
                self.ai_model_var.set(found[0])
                self.ai_mmproj_var.set(found[1])
                self._log('AI服务: 预设路径失效，已自动匹配 → %s' % os.path.basename(found[0]))
                return
        if auto:
            return  # 启动自动加载阶段不弹窗
        # 自定义 / 自动匹配失败：弹窗让用户点选
        self._ai_pick_model_dialog()

    def _ai_auto_find_model(self):
        """扫描 LLM 模型目录，自动配对「主模型 + mmproj 视觉模块」；返回 (model, mmproj) 或 None"""
        for d in (r'L:\ComfyUI\ComfyUI\models\LLM',):
            if not os.path.isdir(d):
                continue
            try:
                files = os.listdir(d)
            except Exception:
                continue
            mmprojs = sorted(f for f in files
                             if f.lower().startswith('mmproj-') and f.lower().endswith('.gguf'))
            mains = sorted(f for f in files
                           if f.lower().endswith('.gguf') and not f.lower().startswith('mmproj-'))
            for mm in mmprojs:
                stem = mm[7:-4].lower()  # 去 mmproj- 前缀和 .gguf
                for suf in ('-bf16', '-fp16', '-f16', '-q8', '-q4'):
                    if stem.endswith(suf):
                        stem = stem[:-len(suf)]
                        break
                for main in mains:
                    mstem = main[:-4].lower()
                    if mstem == stem or mstem.startswith(stem):
                        return (os.path.join(d, main), os.path.join(d, mm))
        return None

    def _ai_pick_model_dialog(self):
        """自定义模型：连续弹窗点选 主模型 + 视觉模块（默认目录=LLM 模型目录）"""
        base = r'L:\ComfyUI\ComfyUI\models\LLM'
        m = filedialog.askopenfilename(
            title='选择主模型 (gguf)', initialdir=base if os.path.isdir(base) else None,
            filetypes=[('GGUF模型', '*.gguf'), ('所有文件', '*.*')])
        if not m:
            return
        self.ai_model_var.set(os.path.normpath(m))
        v = filedialog.askopenfilename(
            title='选择视觉模块 mmproj (gguf)', initialdir=os.path.dirname(m),
            filetypes=[('GGUF模型', '*.gguf'), ('所有文件', '*.*')])
        if v:
            self.ai_mmproj_var.set(os.path.normpath(v))

    def _browse_ai_file(self, var_name):
        """浏览选择模型/服务文件（初始目录=当前值所在目录）"""
        cur = getattr(self, var_name).get().strip()
        init = os.path.dirname(cur) if cur and os.path.isdir(os.path.dirname(cur)) else None
        path = filedialog.askopenfilename(title='选择文件', initialdir=init,
                                          filetypes=[('模型/程序', '*.gguf *.exe'), ('所有文件', '*.*')])
        if path:
            getattr(self, var_name).set(os.path.normpath(path))
            # 选完主模型/视觉模块后，实时提示配对情况
            try:
                m = self.ai_model_var.get().strip()
                v = self.ai_mmproj_var.get().strip()
                if m and v and os.path.exists(m) and os.path.exists(v):
                    bad = self._ai_check_model_match(m, v)
                    if bad:
                        self._log('提示: 主模型与视觉模块可能不匹配 - %s' % '；'.join(bad))
            except Exception:
                pass

    def _ai_update_status(self, text, color='#888'):
        if self.ai_status_var is not None:
            self.ai_status_var.set(text)
        if self.ai_toggle_btn is not None:
            running = self.ai_ok or (self.ai_proc and self.ai_proc.poll() is None)
            self.ai_toggle_btn.config(text='停止AI服务' if running else '启动AI服务')
        self._ai_light(text)

    def _ai_light(self, text):
        """AI 服务状态灯：绿=运行中 黄=启动中 红=异常 灰=已停止/待启动"""
        if not getattr(self, 'ai_status_light', None):
            return
        t = text or ''
        if '运行中' in t:
            c = '#4caf50'
        elif '启动中' in t:
            c = '#ffc107'
        elif '已停止' in t or '待启动' in t:
            c = '#9e9e9e'
        elif ('失败' in t or '不存在' in t or '未运行' in t or '超时' in t
              or '未配置' in t or '错误' in t or '无法' in t):
            c = '#f44336'
        else:
            c = '#ff9800'
        try:
            self.ai_status_light.itemconfig(self._ai_light_ball, fill=c)
        except Exception:
            pass

    def _ai_toggle_server(self):
        """启动/停止 AI 服务"""
        if self.ai_ok or (self.ai_proc and self.ai_proc.poll() is None):
            self._stop_ai_server()
        else:
            self._start_ai_server()

    def _ai_check_model_match(self, model_path, mmproj_path):
        """校验主模型与视觉模块(mmproj)是否配对；返回问题描述列表（空=匹配）"""
        try:
            m = os.path.basename(model_path).lower()
            v = os.path.basename(mmproj_path).lower()
        except Exception:
            return []
        problems = []
        # 参数量对齐：4B/9B 等
        for tag in ('4b', '9b', '14b', '32b'):
            if tag in m and tag not in v:
                problems.append('主模型是 %s，但视觉模块名里没有 %s' % (tag.upper(), tag.upper()))
                break
        # 无审查/特殊版本标识对齐
        for tag in ('uncensored', 'hauhaucs', 'aggressive'):
            if (tag in m) != (tag in v):
                problems.append('主模型%s「%s」标识，视觉模块%s（可能配错模型组）' % (
                    '带' if tag in m else '不带', tag.upper(),
                    '也带' if tag in m else '没有'))
        return problems

    def _start_ai_server(self):
        """启动/连接 AI 服务：local=拉起llama-server；ollama=检查本机Ollama；api=测试云端连通"""
        if self.ai_ok or (self.ai_proc and self.ai_proc.poll() is None):
            return
        self._ai_busy = False
        try:
            self._save_settings()  # 点启动即记住当前设置，不用再点保存按钮
        except Exception:
            pass
        mode = self.ai_mode_var.get()
        # 先探测本机是否已有 LLM 服务（外部程序已启动则直接复用，不重复拉起）
        try:
            _port = int(self.ai_port_var.get() or AI_DEFAULT_PORT)
        except Exception:
            _port = AI_DEFAULT_PORT
        if self._ai_probe_external(_port):
            self.ai_ok = True
            self._ai_state = '运行中'
            self._ai_update_status('运行中(外部服务)')
            self._log('AI服务: 端口%d已有 LLM 服务，直接复用（未启动新进程）' % _port)
            return
        if mode == 'api':
            base = self.ai_api_base_var.get().strip()
            key = self.ai_api_key_var.get().strip()
            model = (self.ai_api_model_var.get().strip()
                     or (getattr(self, '_ai_api_models', [None])[0]
                         if getattr(self, '_ai_api_models', []) else ''))
            if not base or not key or not model:
                self._log('AI服务(API): 请先在设置里填 API地址/Key/模型名')
                self._ai_update_status('API未配置')
                return
            # 连通测试：极短请求
            import requests
            url = base.rstrip('/')
            url = url if url.endswith('/chat/completions') else (
                url + '/chat/completions' if url.endswith('/v1') else url + '/v1/chat/completions')
            try:
                r = requests.post(url,
                                  json={'model': model, 'messages': [{'role': 'user', 'content': 'hi'}],
                                        'max_tokens': 4},
                                  headers={'Authorization': 'Bearer ' + key}, timeout=15)
                if r.status_code != 200:
                    self._log('AI服务(API): 连通测试失败 HTTP %d（%s）' % (r.status_code, r.text[:120]))
                    self._ai_update_status('API测试失败')
                    return
                self.ai_ok = True
                self._ai_state = '运行中'
                self._ai_update_status('运行中(API)')
                self._log('AI服务: 云端API已连通（%s）' % model)
            except Exception as e:
                self._log('AI服务(API): 连接失败: %s' % e)
                self._ai_update_status('API连接失败')
            return
        if mode == 'ollama':
            # Ollama 已由本机服务运行，只检查端口
            import requests
            try:
                port = int(self.ai_port_var.get() or 11434)
            except Exception:
                port = 11434
            try:
                r = requests.get('http://127.0.0.1:%d/v1/models' % port, timeout=5)
                if r.status_code != 200:
                    self._log('AI服务(Ollama): 端口%d无响应（HTTP %d），请先启动Ollama' % (port, r.status_code))
                    self._ai_update_status('Ollama未运行')
                    return
                names = [x.get('id', '') for x in r.json().get('data', [])][:8]
                self.ai_ok = True
                self._ai_state = '运行中'
                self._ai_update_status('运行中(Ollama)')
                self._log('AI服务: Ollama已连接（%s）' % (', '.join(names) if names else '端口%d' % port))
            except Exception as e:
                self._log('AI服务(Ollama): 连接失败: %s' % e)
                self._ai_update_status('Ollama未运行')
            return
        # local：拉起 llama-server
        server = self.ai_server_var.get().strip() or AI_SERVER_DEFAULT
        model = self.ai_model_var.get().strip()
        mmproj = self.ai_mmproj_var.get().strip()
        if not os.path.exists(server):
            self._log('AI服务: 找不到 llama-server.exe：%s' % server)
            self._ai_update_status('服务程序不存在')
            return
        if not os.path.exists(model) or not os.path.exists(mmproj):
            self._log('AI服务: 模型文件不存在，请检查主模型/视觉模块路径')
            self._ai_update_status('模型文件不存在')
            return
        mism = self._ai_check_model_match(model, mmproj)
        if mism:
            warn = ('主模型与视觉模块可能不匹配：\n'
                    + '\n'.join('· ' + s for s in mism)
                    + '\n\n配错会导致看图失败或模型加载报错。仍要强行启动吗？')
            if not messagebox.askyesno('模型不匹配警告', warn, parent=self.root):
                self._log('AI服务: 用户取消（模型不匹配）')
                self._ai_update_status('已取消')
                return
        try:
            port = int(self.ai_port_var.get() or AI_DEFAULT_PORT)
        except Exception:
            port = AI_DEFAULT_PORT
        args = [server, '-m', model, '--mmproj', mmproj,
                '-ngl', '999', '-c', '8192', '--parallel', '1',
                '--image-min-tokens', '1024', '--cache-ram', '0',
                '--flash-attn', '1',
                '--reasoning', 'off',
                '--host', '127.0.0.1', '--port', str(port)]
        try:
            CREATE_NO_WINDOW = 0x08000000
            logf = open(os.path.join(os.path.dirname(server), 'llama_server.log'), 'w')
            self.ai_proc = subprocess.Popen(args, creationflags=CREATE_NO_WINDOW,
                                            stdout=logf, stderr=subprocess.STDOUT)
        except Exception as e:
            self._log('AI服务: 启动失败: %s' % e)
            self._ai_update_status('启动失败')
            return
        self._log('AI服务: 正在启动（加载模型约10秒）...')
        self._ai_update_status('启动中...')
        self._ai_state = '启动中'
        self._ai_fail_reason = ''
        threading.Thread(target=self._ai_wait_ready, args=(port,), daemon=True).start()
        self.root.after(500, self._ai_poll_status)

    def _ai_wait_ready(self, port):
        """工作线程：轮询服务就绪状态（只写普通属性，不碰 tkinter）"""
        try:
            import requests
        except Exception as ex:
            self._ai_state = '启动失败'
            self._ai_fail_reason = '缺少 requests 模块: %s' % ex
            return
        for _ in range(90):
            time.sleep(1)
            if self.ai_proc is None or self.ai_proc.poll() is not None:
                self._ai_state = '启动失败'
                self._ai_fail_reason = 'llama-server 进程退出'
                return
            try:
                r = requests.get('http://127.0.0.1:%d/health' % port, timeout=2)
                if r.status_code == 200:
                    self.ai_ok = True
                    self._ai_state = '运行中'
                    self._ai_fail_reason = ''
                    return
            except Exception:
                pass
        self._ai_state = '启动超时'
        self._ai_fail_reason = '90秒内未就绪'

    def _ai_poll_status(self):
        """主线程轮询：把工作线程的 _ai_state 更新到界面"""
        if self._ai_state == '启动中':
            self.root.after(500, self._ai_poll_status)
            return
        reason = getattr(self, '_ai_fail_reason', '')
        if self._ai_state == '启动失败':
            self._log('AI服务: 启动失败%s' % ('（%s）' % reason if reason else '（进程退出）'))
        elif self._ai_state == '启动超时':
            self._log('AI服务: 启动超时，请检查模型文件是否损坏或端口被占用')
        elif self._ai_state == '运行中':
            self._log('AI服务: 已就绪')
        self._ai_update_status(self._ai_state)

    def _ai_probe_external(self, port):
        """探测本机端口是否已有 LLM 服务在运行（/health 或 /v1/models 返回 200）"""
        try:
            import requests
            for path in ('/health', '/v1/models'):
                try:
                    r = requests.get('http://127.0.0.1:%d%s' % (port, path), timeout=2)
                    if r.status_code == 200:
                        return True
                except Exception:
                    continue
        except Exception:
            pass
        return False

    def _kill_stale_llama(self):
        """软件启动时：已有 LLM 服务在跑则保留并标记可用；否则清理残留 llama-server 进程。

        由 __init__ 通过后台线程调用，因此内部所有 UI 操作都经 root.after(0, ...)
        抛回主线程，避免跨线程直接操作 Tk 控件导致崩溃/卡死。
        """
        def _ui(fn):
            try:
                self.root.after(0, fn)
            except Exception:
                pass

        try:
            port = int(self.ai_port_var.get() or AI_DEFAULT_PORT)
        except Exception:
            port = AI_DEFAULT_PORT
        if self._ai_probe_external(port):
            self.ai_ok = True
            self._ai_state = '运行中'
            _ui(lambda: self._ai_update_status('运行中(外部服务)'))
            _ui(lambda: self._log('AI服务: 检测到已有 LLM 服务（端口%d），直接复用' % port))
            return
        # 不再按进程名无差别 taskkill llama-server.exe：避免误杀本机其它同名/无关进程
        # （例如用户自建服务、或任何恰好同名的程序）。本程序只负责终止自己拉起的
        # self.ai_proc（见 _stop_ai_server / 关闭逻辑），不碰任何外来进程。
        _ui(lambda: self._log('AI服务: 未检测到可用 LLM 服务，如需使用请点「启动AI服务」'))

    def _stop_ai_server(self):
        """停止 AI 服务：只终止本程序拉起的进程；外部 LLM 服务保留不杀"""
        external = self.ai_proc is None and getattr(self, 'ai_ok', False)
        if self.ai_proc:
            try:
                self.ai_proc.terminate()
            except Exception:
                pass
            try:
                self.ai_proc.kill()
            except Exception:
                pass
        self.ai_proc = None
        self.ai_ok = False
        self._ai_state = '已停止'
        self._ai_update_status('已停止')
        self._log('AI服务: 已停止%s' % ('（外部服务保留运行）' if external else ''))

    def _ai_server_ok(self):
        """检查服务是否可用，不可用时提示"""
        if self.ai_ok:
            return True
        self._log('AI过滤: AI服务未运行，请先点击「启动AI服务」（或关闭AI过滤开关）')
        return False

    def _ai_judge_one(self, img_path):
        """单张图片 AI 判断。
        返回 '正文' / '无关' / '保留(...)'（仅过滤模式）；
        启用提示词时返回 {'cat': ..., 'cn': ..., 'en': ...}"""
        if img_path in self.ai_cache:
            return self.ai_cache[img_path]
        import requests
        import base64
        use_prompt = bool(self.ai_prompt_var.get())
        result = '保留(错误)' if not use_prompt else {'cat': '保留(错误)', 'cn': '', 'en': ''}
        try:
            with open(img_path, 'rb') as f:
                b64 = base64.b64encode(f.read()).decode()
            ext = os.path.splitext(img_path)[1].lower().lstrip('.') or 'jpg'
            if ext == 'jpeg':
                ext = 'jpeg'
            url = 'data:image/%s;base64,%s' % (ext, b64)
            port = int(self.ai_port_var.get() or AI_DEFAULT_PORT)
            prompt_text = AI_PROMPT_PROMPT if use_prompt else AI_JUDGE_PROMPT
            max_tokens = AI_PROMPT_MAX_TOKENS if use_prompt else 128
            self._ai_log_chat('req', '[图片判断] %s\n%s' % (os.path.basename(img_path), prompt_text))
            ok, resp = self._ai_completion(
                {'messages': [{'role': 'user', 'content': [
                    {'type': 'image_url', 'image_url': {'url': url}},
                    {'type': 'text', 'text': prompt_text}]}],
                    'max_tokens': max_tokens, 'temperature': 0.1},
                timeout=300)
            if ok:
                content = (resp['choices'][0]['message'].get('content') or '').strip()
                self._ai_log_chat('resp', content or '(空回复)')
                if use_prompt:
                    result = self._ai_parse_prompt(content)
                elif '无关' in content:
                    result = '无关'
                elif '正文' in content:
                    result = '正文'
                else:
                    result = '保留(未知:%s)' % content[:10]
            else:
                if use_prompt:
                    result = {'cat': '保留(调用失败)', 'cn': '', 'en': ''}
                else:
                    result = '保留(调用失败)'
        except Exception as e:
            if use_prompt:
                result = {'cat': '保留(错误)', 'cn': '', 'en': ''}
            else:
                result = '保留(错误)'
        self.ai_cache[img_path] = result
        return result

    @staticmethod
    def _ai_parse_prompt(content):
        """解析提示词模式输出：类别/中文/英文 三行格式，返回 dict"""
        cat = '保留(未知)'
        cn = ''
        en = ''
        for line in content.splitlines():
            line = line.strip()
            if line.startswith('类别'):
                val = line.split(':', 1)[1].strip() if ':' in line else ''
                if '无关' in val:
                    cat = '无关'
                elif '正文' in val:
                    cat = '正文'
            elif line.startswith('中文'):
                cn = line.split(':', 1)[1].strip() if ':' in line else ''
            elif line.startswith('英文'):
                en = line.split(':', 1)[1].strip() if ':' in line else ''
        if cat == '保留(未知)':
            # 容错：模型没按格式输出时回退到关键词判断
            if '无关' in content:
                cat = '无关'
            elif '正文' in content:
                cat = '正文'
        return {'cat': cat, 'cn': cn, 'en': en}

    def _ai_log_chat(self, role, content, image_path=None):
        """记录一次 AI 对话到「AI对话」页签和磁吸窗：req=用户消息(右蓝气泡)，resp=模型回复(左绿气泡)
        image_path 存在时在内容前插入图片缩略图"""
        try:
            ts = time.strftime('%H:%M:%S')
            for txt in (self.ai_chat_text, getattr(self, 'ai_float_text', None)):
                if not txt:
                    continue
                try:
                    if role == 'req':
                        bubble, who = 'req_bubble', '你'
                    elif role == 'tool':
                        bubble, who = 'tool', '工具'
                    else:
                        bubble, who = 'resp_bubble', 'AI'
                    txt.insert('end', '  %s  %s\n' % (ts, who), 'ts')
                    if image_path:
                        self._ai_insert_thumb(txt, image_path)
                    txt.insert('end', (content or '') + '\n', bubble)
                    txt.insert('end', '\n')
                    txt.see('end')
                except Exception:
                    pass
        except Exception:
            pass

    def _ai_insert_thumb(self, txt, img_path):
        """在对话 Text 中插入图片缩略图（保持引用防GC回收）"""
        try:
            from PIL import Image
            from PIL import ImageTk
            img = Image.open(img_path)
            img.thumbnail((220, 220))
            photo = ImageTk.PhotoImage(img)
            if not hasattr(self, '_ai_float_images'):
                self._ai_float_images = []
            self._ai_float_images.append(photo)
            txt.image_create('end', image=photo)
            txt.insert('end', '\n')
        except Exception:
            pass

    def _ai_clipboard_image(self):
        """读取剪贴板图片（截图位图或复制的图片文件）→ (b64, path) 或 None"""
        try:
            from PIL import ImageGrab
            import io
            import base64
            img = ImageGrab.grabclipboard()
            # 情况1：复制的是图片文件（Windows返回文件路径列表）
            if isinstance(img, list) and img:
                img_exts = ('.jpg', '.jpeg', '.png', '.bmp', '.gif', '.webp')
                for fn in img:
                    fn = fn if isinstance(fn, str) else fn.decode('utf-8', errors='ignore')
                    if fn.lower().endswith(img_exts) and os.path.exists(fn):
                        with open(fn, 'rb') as f:
                            raw = f.read()
                        # 统一转JPEG
                        try:
                            pim = Image.open(io.BytesIO(raw)).convert('RGB')
                            pim.thumbnail((512, 512))
                            buf = io.BytesIO()
                            pim.save(buf, 'JPEG', quality=85)
                            data = buf.getvalue()
                        except Exception:
                            data = raw
                        b64 = base64.b64encode(data).decode()
                        return b64, fn
                return None
            # 情况2：截图位图
            if img is None or not hasattr(img, 'save'):
                return None
            img = img.convert('RGB')
            img.thumbnail((512, 512))
            buf = io.BytesIO()
            img.save(buf, 'JPEG', quality=85)
            b64 = base64.b64encode(buf.getvalue()).decode()
            shot_dir = os.path.join(os.path.expanduser('~'), 'AppData', 'Local', 'WebGrabber', 'screenshots')
            os.makedirs(shot_dir, exist_ok=True)
            shot_path = os.path.join(shot_dir, 'clip_%s.jpg' % time.strftime('%Y%m%d_%H%M%S'))
            with open(shot_path, 'wb') as f:
                f.write(buf.getvalue())
            self._clean_screenshots(200)
            return b64, shot_path
        except Exception:
            return None

    def _ai_on_ctrl_v(self, entry):
        """AI输入框 Ctrl+V：剪贴板有图优先加图；无图正常粘贴文本"""
        shot = self._ai_clipboard_image()
        if shot:
            b64, path = shot
            self._ai_pending_image = {'b64': b64, 'path': path}
            self._ai_log_chat('req', '[已添加截图] 剪贴板截图已就绪，输入问题后点「发送」即可让AI看图回答')
            self._ai_show_shot_in_chat(path)
            return 'break'
        try:
            entry.event_generate('<<Paste>>')
        except Exception:
            pass
        return 'break'

    def _ai_on_drop_file(self, filenames):
        """拖拽图片文件到输入框：转base64加入待发送图片"""
        import base64, os
        img_exts = ('.jpg', '.jpeg', '.png', '.bmp', '.gif', '.webp')
        for fn in filenames:
            if not fn:
                continue
            fn = fn if isinstance(fn, str) else fn.decode('gbk', errors='ignore')
            if fn.lower().endswith(img_exts):
                try:
                    with open(fn, 'rb') as f:
                        b64 = base64.b64encode(f.read()).decode('ascii')
                    self._ai_pending_image = {'b64': b64, 'path': fn}
                    self._ai_log_chat('req', '[已添加图片] %s' % os.path.basename(fn))
                    self._ai_show_shot_in_chat(fn)
                    return
                except Exception as e:
                    self._log('拖拽图片失败: %s' % e)

    def _ai_paste_shot(self):
        """「粘贴」：读取剪贴板里的图片（如豆包选区/Win+Shift+S 截图）加入对话"""
        shot = self._ai_clipboard_image()
        if not shot:
            self._log('粘贴截图失败：剪贴板里没有图片（先用豆包选区或 Win+Shift+S 截图）')
            return
        b64, path = shot
        self._ai_pending_image = {'b64': b64, 'path': path}
        self._ai_log_chat('req', '[已添加截图] 剪贴板截图已就绪，输入问题后点「发送」即可让AI看图回答')
        self._ai_show_shot_in_chat(path)

    def _ai_region_shot(self):
        """「选区」：全屏遮罩 + 鼠标框选区域截图加入对话"""
        try:
            from PIL import ImageGrab, Image, ImageTk
            hides = []
            for w in (getattr(self, 'ai_float_win', None), self.root):
                try:
                    if w is not None and w.state() == 'normal':
                        hides.append(w)
                except Exception:
                    pass
            for w in hides:
                w.withdraw()
            self.root.update_idletasks()
            time.sleep(0.4)
            full = ImageGrab.grab().convert('RGB')
            for w in hides:
                try:
                    w.deiconify()
                except Exception:
                    pass
            wpx, hpx = full.size
            # 用 Tk 逻辑屏幕尺寸换算（自动含 DPI，比系统 API 可靠）
            tw = max(1, self.root.winfo_screenwidth())
            th = max(1, self.root.winfo_screenheight())
            if wpx == tw and hpx == th:
                scale_x = scale_y = 1.0
            else:
                scale_x = wpx / float(tw)
                scale_y = hpx / float(th)
            canvas_img = full.copy().resize((tw, th), Image.LANCZOS)
            mask = tk.Toplevel(self.root)
            mask.overrideredirect(True)
            mask.attributes('-topmost', True)
            mask.geometry('%dx%d+0+0' % (tw, th))
            cv = tk.Canvas(mask, width=tw, height=th, cursor='crosshair', highlightthickness=0)
            cv.pack()
            self._mask_photo = ImageTk.PhotoImage(canvas_img)
            cv.create_image(0, 0, anchor='nw', image=self._mask_photo)
            state = {'start': None, 'rect': None}

            def on_press(e):
                state['start'] = (e.x, e.y)
                state['rect'] = cv.create_rectangle(e.x, e.y, e.x, e.y,
                                                    outline='#ff3b30', width=2, fill='rgba(0,0,0,0)')

            def on_drag(e):
                if state['start'] and state['rect']:
                    cv.coords(state['rect'], state['start'][0], state['start'][1], e.x, e.y)

            def on_release(e):
                if not state['start']:
                    return
                x1, y1 = state['start']
                x2, y2 = e.x, e.y
                x1, x2 = sorted((x1, x2))
                y1, y2 = sorted((y1, y2))
                try:
                    mask.destroy()
                except Exception:
                    pass
                if x2 - x1 < 10 or y2 - y1 < 10:
                    self._log('选区截图已取消（区域太小）')
                    return
                px1, py1 = int(x1 * scale_x), int(y1 * scale_y)
                px2, py2 = int(x2 * scale_x), int(y2 * scale_y)
                crop = full.crop((px1, py1, px2, py2))
                self._log('选区: 屏幕%d x %d 遮罩%d x %d 裁剪(%d,%d)-(%d,%d) -> %d x %d'
                          % (wpx, hpx, tw, th, px1, py1, px2, py2, crop.size[0], crop.size[1]))
                import io
                import base64
                buf = io.BytesIO()
                crop.save(buf, 'JPEG', quality=90)
                b64 = base64.b64encode(buf.getvalue()).decode()
                shot_dir = os.path.join(os.path.expanduser('~'), 'AppData', 'Local', 'WebGrabber', 'screenshots')
                os.makedirs(shot_dir, exist_ok=True)
                shot_path = os.path.join(shot_dir, 'region_%s.jpg' % time.strftime('%Y%m%d_%H%M%S'))
                with open(shot_path, 'wb') as f:
                    f.write(buf.getvalue())
                self._clean_screenshots(200)
                self._ai_pending_image = {'b64': b64, 'path': shot_path}
                self._ai_log_chat('req', '[已添加截图] 选区截图已就绪，输入问题后点「发送」即可让AI看图回答')
                self._ai_show_shot_in_chat(shot_path)

            def on_cancel(_=None):
                try:
                    mask.destroy()
                except Exception:
                    pass
                self._log('选区截图已取消')

            cv.bind('<ButtonPress-1>', on_press)
            cv.bind('<B1-Motion>', on_drag)
            cv.bind('<ButtonRelease-1>', on_release)
            mask.bind('<Escape>', on_cancel)
        except Exception as e:
            self._log('选区截图失败: %s' % e)

    # 角色聊天（简易版）已移除：不再内置简易聊天框，
    # 酒馆功能统一走「酒馆」按钮 → 用调试浏览器加载 SillyTavern 界面（见 _open_sillytavern）

    def _open_sillytavern(self):
        """点「酒馆」：用配置的酒馆目录启动 SillyTavern，并在软件内置调试浏览器里打开酒馆界面"""
        import os, subprocess, time
        # 1) 酒馆目录：优先用设置里的「酒馆目录」，空/失效则回退旧默认路径
        st_dir = (getattr(self, 'st_dir_var', None) and self.st_dir_var.get().strip()) or ''
        if not st_dir or not os.path.isdir(st_dir):
            st_dir = r'L:\SillyTavern-1.11.5整合包\SillyTavern-1.11.5'
        server_js = os.path.join(st_dir, 'server.js')
        if not os.path.exists(server_js):
            self._log('酒馆目录无效（找不到 server.js）：%s\n请在「设置 → 常规 → 酒馆目录」里指定正确的 SillyTavern 目录' % st_dir)
            return
        # 1.5) 确保本地 AI 服务可用（酒馆连 127.0.0.1:8080 做聊天）。
        #      先真实探测端口，避免「运行中(外部服务)」残留误判；确认不可用才拉起本地 llama-server
        try:
            _port = int(self.ai_port_var.get() or AI_DEFAULT_PORT)
        except Exception:
            _port = AI_DEFAULT_PORT
        try:
            if not self._ai_probe_external(_port):
                # 清掉残留状态后强制启动（local 模式拉起 llama-server）
                self.ai_ok = False
                self.ai_proc = None
                self._start_ai_server()
                for _ in range(90):
                    time.sleep(1)
                    if self._ai_probe_external(_port):
                        break
                if self._ai_probe_external(_port):
                    self.ai_ok = True
                    self._ai_state = '运行中'
                    self._ai_update_status('运行中')
                    self._log('AI服务已就绪（端口%d）' % _port)
                else:
                    self._log('AI服务启动超时（端口%d），酒馆可能连不上模型，请检查「设置 → AI」' % _port)
            else:
                self._log('AI服务已在运行（端口%d，直接复用）' % _port)
        except Exception as e:
            self._log('启动AI服务失败: %s' % e)
        # 2) 启动酒馆 node 服务（127.0.0.1:8000），已在运行则不重复
        try:
            import requests as _rq
            _rq.get('http://127.0.0.1:8000', timeout=2)
        except Exception:
            try:
                subprocess.Popen(
                    ['node', 'server.js'],
                    cwd=st_dir,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=0x08000000  # CREATE_NO_WINDOW
                )
                self._log('酒馆服务启动中（%s）...' % st_dir)
                for _ in range(30):
                    time.sleep(1)
                    try:
                        import requests as _rq2
                        _rq2.get('http://127.0.0.1:8000', timeout=2)
                        break
                    except Exception:
                        pass
            except Exception as e:
                self._log('酒馆服务启动失败: %s' % e)
                return
        # 3) 启动并嵌入调试浏览器（若没在跑），复用现有「浏览器模式」
        if not self._debug_browser_usable():
            self._ensure_debug_browser()
        # 4) 用 CDP 在调试浏览器里打开酒馆界面，并切到「浏览器」页签
        try:
            from urllib.parse import quote as _q
            import requests as _rq3
            qurl = _q('http://127.0.0.1:8000', safe=':/?&=')
            try:
                tgt = _rq3.put('http://127.0.0.1:9222/json/new?' + qurl, timeout=8).json()
            except Exception:
                tgt = _rq3.get('http://127.0.0.1:9222/json/new?' + qurl, timeout=8).json()
            if tgt and tgt.get('id'):
                self._log('已在调试浏览器打开酒馆界面: http://127.0.0.1:8000')
                try:
                    self.content_notebook.select(2)  # 「浏览器」页签
                except Exception:
                    pass
                return
        except Exception as e:
            self._log('打开酒馆界面失败: %s' % e)
        # 5) 兜底：用系统浏览器打开
        import webbrowser
        webbrowser.open('http://127.0.0.1:8000')

    def _ai_clear_chat(self):
        """清空 AI 对话记录（页签+磁吸窗）"""
        try:
            self.ai_chat_text.delete('1.0', 'end')
        except Exception:
            pass
        try:
            if getattr(self, 'ai_float_text', None):
                self.ai_float_text.delete('1.0', 'end')
        except Exception:
            pass
        self._ai_chat_history = []

    # ===== AI 助手模式：工具调用 =====
    AI_TOOL_DESC = (
        '你是「%s」的AI助手，能通过调用工具帮用户完成网页抓取、浏览器操作、游戏数值修改等任务。\n' % APP_NAME +
        '可用工具（严格用这个格式输出，一次只调用一个，参数必须带上）：\n'
        '  [工具:start_crawl {"url":"https://www.example.com/", "mode":"全站", "threads":8}]\n'
        '  [工具:stop_crawl {}]\n'
        '  [工具:pause_crawl {}]\n'
        '  [工具:resume_crawl {}]\n'
        '  [工具:retry_failed {}]\n'
        '  [工具:get_status {}]\n'
        '  [工具:get_task_list {"limit":10}]\n'
        '  [工具:set_save_dir {"path":"L:/tu"}]\n'
        '  [工具:set_filter {"smart_filter":true, "min_size":20}]\n'
        '  [工具:get_settings {}]\n'
        '  [工具:open_save_dir {}]\n'
        '  [工具:get_browser_info {}]\n'
        '  [工具:get_browser_view {"prompt":"关于页面你想问什么，可选"}]\n'
        '  [工具:ai_adjust_crawl {"url":"目标页面网址，可选，默认浏览器当前页"}]\n'
        '  [工具:run_js {"code":"要执行的JavaScript代码"}]\n'
        '  [工具:ec_scan {"value":984, "first":true}]\n'
        '  [工具:web_search {"query":"搜索关键词"}]\n'
        '  [工具:ec_set {"path":["cc","director","getScene()","节点名","属性名"],"value":999999}]\n'
        '  [工具:ec_lock {"path":["..."],"value":999999,"enable":true}]\n'
        '工具使用场景：\n'
        '- 用户想抓取/下载某个页面或网站的图片（如"抓取这个页面""这个站""这个页面图片抓取""下载图片"）→ 用 start_crawl；用户消息里可能只有网址没有"抓取"两个字，那也是在请求抓取\n'
        '- 用户问抓取进度/状态/剩多少 → 用 get_status\n'
        '- 用户问保存目录/配置/当前设置 → 用 get_settings\n'
        '- 用户问浏览器当前打开了什么页面/几张图/页面状态（如"浏览器上有几张图""现在看的是什么页"）→ 用 get_browser_info\n'
        '- 用户想让你看页面内容/画面（如"看看这个页面""这个站怎么样""页面上有什么""帮我看看现在这页"）→ 用 get_browser_view，会截屏并用视觉模型理解页面\n'
        '- 用户说页面明明有图但抓取不到/抓不到图片/提取太少/帮我调整抓取策略/怎么才能抓到（如"这个页面有图抓不到""帮我调整抓取策略""图片怎么抓不下来"）→ 用 ai_adjust_crawl，会自动截图分析页面图片加载方式（懒加载/属性/点击），滚动触发并重新提取，返回图片数量变化\n'
        '- 用户要求修改网页游戏里的数值/数据（如"把984改成999999""把金币改成999999""修改步数/血量/得分/剩余次数"）→ 用 ec_scan 定位变量，再用 ec_set 修改；不要用 run_js 改 DOM！\n'
        '- 用户问技术问题/不知道的方案/需要查资料（如"这个网站怎么爬""怎么绕过反爬""xx工具怎么用"）→ 用 web_search 联网搜索，根据结果回答\n'
        '网页游戏数值修改（EC模式）专规：\n'
        '1. 这类网页游戏（Canvas 渲染，Cocos Creator/Phaser/Unity-WebGL/自定义引擎都可能，且常嵌在 iframe 里）没有 DOM 文本节点，画面上的"剩余步数:984"是画布绘制出来的，document.querySelector / innerText / textContent 全部无效，禁止使用；\n'
        '2. 定位：不要判断游戏是什么引擎——直接 ec_scan {"value":用户要改的当前值,"first":true}，工具会自动进入同源iframe、自动识别 cc/game/Phaser/PIXI/THREE 等引擎挂载点、并递归 window，返回变量路径列表；如果无匹配，告诉用户可输入当前显示的数值再试，或等待游戏数值变化后再调 ec_scan 缩小范围；\n'
        '3. 修改：取 ec_scan 返回的 path 调 ec_set 赋新值；然后 ec_scan {"value":新值,"first":false} 验证是否生效；\n'
        '4. 锁定：想让数值一直保持（游戏会自动扣减），用 ec_lock enable=true；取消用 enable=false；\n'
        '5. 你要自己完成定位→修改→验证整个流程，不要问用户"变量路径是什么"；只有 ec_scan 确实无匹配时才询问用户当前数值或等待用户操作游戏后再再次扫描。\n'
        '规则：\n'
        '1. start_crawl 的 url 可以省略：用户说"这个页面/这个站/当前页/内置浏览器里的页面/抓正在看的图"时，直接调用 start_crawl（url 传空 {}），执行器会自动用主界面网址栏、或内置浏览器当前打开的页面地址，不需要反问用户网址是什么；只有执行器明确回复"找不到网址"时才问用户；\n'
        '2. 参数值必须是完整可用的值，例如路径用完整路径，不能省略；\n'
        '3. 工具执行后你会收到 [工具结果]，根据结果给用户简短中文回复；\n'
        '4. 不需要调用工具时直接正常回复用户；\n'
        '5. 只调用上面列出的工具，不要输出其他格式；\n'
        '6. 你是软件内置助手，用户打开软件就是为了抓图。用户说"下载/抓取/下这个页面的图/大图/所有图/怎么下"就是要用软件抓图，'
        '直接调用 start_crawl 或 ai_adjust_crawl 执行；'
        '禁止教用户用浏览器开发者工具、安装下载插件、截图裁剪等外部方法（软件自身就能完成抓取）。'
    )

    @staticmethod
    def _ai_parse_tool_call(text):
        """解析模型输出的工具调用 [工具:名称 参数JSON]，返回 (name, args) 或 None"""
        import re as _re
        m = _re.search(r'\[工具:([\w_]+)\s*(?:\s+(\{.*?\}))?\]', text, _re.S)
        if not m:
            return None
        name = m.group(1).strip()
        args = {}
        if m.group(2):
            try:
                args = json.loads(m.group(2))
            except Exception:
                args = {}
        if not isinstance(args, dict):
            args = {}
        return name, args

    def _ai_last_user_text(self):
        """取最近一条用户消息（工具参数兜底提取用）"""
        for m in reversed(self._ai_chat_history):
            if m.get('role') == 'user':
                return m.get('content', '')
        return ''

    @staticmethod
    def _ai_extract_url(text):
        """从文本提取第一个网址"""
        import re as _re
        m = _re.search(r'https?://[^\s，。；;""\']+', text)
        return m.group(0) if m else ''

    @staticmethod
    def _ai_extract_path(text):
        """从文本提取第一个盘符路径（Windows 或正斜杠写法）"""
        import re as _re
        m = _re.search(r'[A-Za-z]:[\\/][^\s，。；;""\']+', text)
        return m.group(0) if m else ''

    def _cdp_current_url(self):
        """读内置调试浏览器当前活跃标签页 URL；没开/无页面返回 ''"""
        try:
            import requests as _r
            tabs = _r.get('http://127.0.0.1:9222/json/list', timeout=3).json()
            pages = [t for t in tabs if t.get('type') == 'page' and t.get('url', '').startswith('http')]
            if not pages:
                return ''
            active = next((t for t in pages if t.get('active')), pages[0])
            return active.get('url', '') or ''
        except Exception:
            return ''

    def _cdp_user_agent(self):
        """读内置浏览器真实 UA（cf_clearance 绑 UA，必须原样带）"""
        import json as _json
        import requests as _rq
        try:
            tabs = _rq.get('http://127.0.0.1:9222/json/list', timeout=4).json()
        except Exception:
            return ''
        pages = [t for t in tabs if t.get('type') == 'page' and t.get('webSocketDebuggerUrl')]
        for tgt in pages:
            try:
                import websocket as _ws
                ws = _ws.create_connection(tgt['webSocketDebuggerUrl'], timeout=6)
                ws.send(_json.dumps({'id': 1, 'method': 'Runtime.evaluate',
                                     'params': {'expression': 'navigator.userAgent',
                                                'returnByValue': True}}))
                for _ in range(20):
                    msg = _json.loads(ws.recv())
                    if msg.get('id') == 1:
                        ua = (msg.get('result', {}).get('result', {}) or {}).get('value', '')
                        ws.close()
                        return ua or ''
                ws.close()
            except Exception:
                continue
        return ''

    def _auto_login_cookie(self, url, quiet=False):
        """按「内置浏览器(CDP) → 本机浏览器 Cookie 库」的顺序找登录态

        返回 (cookie, ua, 来源说明)。全程不需要切浏览器模式：拿到 Cookie 之后
        列表页 / 详情页 / 图片下载都走直连 HTTP。
        """
        ck, ua, src = '', '', ''
        try:
            ck = self._cdp_cookies_for(url)
            if ck:
                ua = self._cdp_user_agent()
                src = '内置浏览器'
        except Exception:
            ck = ''
        if not ck:
            try:
                host = _cookie_reg_domain(url)
                ck, label = read_cookies_from_disk(host, log=None if quiet else self._log)
                if ck:
                    src = '%s 的 Cookie 库' % label
            except Exception:
                pass
        return ck, ua, src

    def _cdp_cookies_for(self, url):
        """从内置调试浏览器读取该网址的登录 Cookie（用户在里面登录过就有）

        v4.2.14：站点整站要登录时，最省事的路径不是让用户去复制 Cookie，而是
        「在内置浏览器里登录一次」—— 调试浏览器用的是持久 profile
        （`WebGrabber_debug_profile`），登录态本来就存在里面，这里用 CDP
        `Storage.getCookies` 取出来直接当请求头用，图片下载等非 CDP 通道也带上。
        """
        import json as _json
        import requests as _rq
        try:
            host = (urllib.parse.urlsplit(url).hostname or '').lower()
        except Exception:
            return ''
        if not host:
            return ''
        try:
            tabs = _rq.get('http://127.0.0.1:9222/json/list', timeout=4).json()
        except Exception:
            return ''
        pages = [t for t in tabs if t.get('type') == 'page' and t.get('webSocketDebuggerUrl')]
        if not pages:
            return ''
        data = {}
        for tgt in pages:
            try:
                import websocket as _ws
                ws = _ws.create_connection(tgt['webSocketDebuggerUrl'], timeout=8)
                ws.send(_json.dumps({'id': 1, 'method': 'Storage.getCookies', 'params': {}}))
                for _ in range(30):
                    msg = _json.loads(ws.recv())
                    if msg.get('id') == 1:
                        data = msg.get('result', {}) or {}
                        break
                ws.close()
            except Exception:
                data = {}
            if data.get('cookies'):
                break
        keep = []
        for c in (data.get('cookies') or []):
            d = (c.get('domain') or '').lstrip('.').lower()
            if not d or not c.get('name'):
                continue
            if host == d or host.endswith('.' + d):
                keep.append('%s=%s' % (c.get('name'), c.get('value')))
        return '; '.join(keep)

    def _http_get(self, url, timeout=30, headers=None):
        """带代理容错的 GET（统一走模块级 http_get：直连优先，失败再回退系统代理）"""
        return http_get(url, headers=headers, timeout=timeout)

    def _cdp_download_image(self, img_url, filepath):
        """浏览器通道下载图片。两级策略：
        1) 页内 fetch（同源最快，但跨域会被 CORS 挡）
        2) 新开标签页直接导航到图片 URL（顶级导航不受 CORS 限制），用
           Page.getResourceContent 抓主资源 base64 —— Cloudflare 拦 requests
           但放行真浏览器，这条通道最稳。成功返回 True"""
        import json as _json, base64 as _b64, time as _time
        import requests as _rq
        try:
            tabs = _rq.get('http://127.0.0.1:9222/json/list', timeout=3).json()
        except Exception:
            return False
        pages = [t for t in tabs if t.get('type') == 'page' and t.get('url', '').startswith('http')]
        if not pages:
            return False

        # ---- 尝试1：页内 fetch（带登录态/Cookie）----
        try:
            import websocket as _ws
            ws = _ws.create_connection(pages[0]['webSocketDebuggerUrl'], timeout=60)
            fetch_js = """
            (async () => {
              try {
                const r = await fetch(%r, {credentials:'include'});
                if(!r.ok) return 'HTTP'+r.status;
                const buf = await r.arrayBuffer();
                let bin=''; const bytes=new Uint8Array(buf);
                for(let i=0;i<bytes.length;i++) bin+=String.fromCharCode(bytes[i]);
                return btoa(bin);
              } catch(e){ return 'ERR:'+e.message; }
            })()
            """ % img_url
            ws.send(_json.dumps({'id': 1, 'method': 'Runtime.evaluate', 'params': {'expression': fetch_js, 'awaitPromise': True, 'returnByValue': True}}))
            while True:
                msg = _json.loads(ws.recv())
                if msg.get('id') == 1:
                    break
            ws.close()
            val = msg.get('result', {}).get('result', {}).get('value', '')
            if val and not val.startswith('ERR') and not val.startswith('HTTP'):
                raw = _b64.b64decode(val)
                os.makedirs(os.path.dirname(filepath) or '.', exist_ok=True)
                with open(filepath, 'wb') as f:
                    f.write(raw)
                return True
        except Exception:
            pass

        # ---- 尝试2：新标签页导航到图片 URL，抓主资源 ----
        tid = None
        try:
            from urllib.parse import quote as _q
            qurl = _q(img_url, safe=':/?&=')
            try:
                tgt = _rq.put('http://127.0.0.1:9222/json/new?' + qurl, timeout=8).json()
            except Exception:
                tgt = _rq.get('http://127.0.0.1:9222/json/new?' + qurl, timeout=8).json()
            tid = tgt.get('id')
            wsurl = tgt.get('webSocketDebuggerUrl')
            if not (tid and wsurl):
                return False
            import websocket as _ws
            ws = _ws.create_connection(wsurl, timeout=4)
            state = {'mid': 0}

            def rpc(method, params=None):
                state['mid'] += 1
                ws.send(_json.dumps({'id': state['mid'], 'method': method, 'params': params or {}}))
                return state['mid']

            raw = None
            deadline = _time.time() + 25
            while _time.time() < deadline and raw is None:
                frame = None
                try:
                    rid = rpc('Page.getResourceTree')
                    t0 = _time.time()
                    while _time.time() - t0 < 4:
                        try:
                            m = _json.loads(ws.recv())
                        except Exception:
                            break
                        if m.get('id') == rid:
                            frame = (m.get('result', {}).get('frameTree') or {}).get('frame') or {}
                            break
                except Exception:
                    pass
                if not frame:
                    _time.sleep(0.5)
                    continue
                if frame.get('url') == img_url:
                    try:
                        rid = rpc('Page.getResourceContent', {'frameId': frame.get('id'), 'url': img_url})
                        t0 = _time.time()
                        while _time.time() - t0 < 6:
                            try:
                                m = _json.loads(ws.recv())
                            except Exception:
                                break
                            if m.get('id') == rid:
                                got = m.get('result') or {}
                                if got.get('base64Encoded') and got.get('body'):
                                    raw = _b64.b64decode(got['body'])
                                break
                    except Exception:
                        pass
                else:
                    _time.sleep(0.6)  # 页面还在加载
            try:
                ws.close()
            except Exception:
                pass
            try:
                _rq.get('http://127.0.0.1:9222/json/close/' + tid, timeout=3)
            except Exception:
                pass
            if raw and len(raw) > 128:
                os.makedirs(os.path.dirname(filepath) or '.', exist_ok=True)
                with open(filepath, 'wb') as f:
                    f.write(raw)
                return True
        except Exception:
            pass
        finally:
            if tid:
                try:
                    _rq.get('http://127.0.0.1:9222/json/close/' + tid, timeout=3)
                except Exception:
                    pass
        return False

    def _ai_execute_tool(self, name, args):
        """执行工具调用，返回 (ok, 结果文本)"""
        try:
            if name == 'web_search':
                q = str(args.get('query') or args.get('q') or '').strip()
                if not q:
                    return False, '缺少搜索关键词'
                try:
                    import requests as _r
                    r = _r.get('https://duckduckgo.com/html/', params={'q': q}, timeout=10,
                               headers={'User-Agent': 'Mozilla/5.0'})
                    from bs4 import BeautifulSoup
                    soup = BeautifulSoup(r.text, 'html.parser')
                    results = []
                    for item in soup.select('.result')[:5]:
                        title = item.select_one('.result__title')
                        snippet = item.select_one('.result__snippet')
                        if title:
                            results.append((title.get_text(strip=True),
                                          snippet.get_text(strip=True) if snippet else ''))
                    if not results:
                        return False, '搜索无结果'
                    return True, '\n\n'.join('%s\n%s' % (t, s) for t, s in results)
                except Exception as e:
                    return False, '搜索失败: %s' % e
            if name == 'start_crawl':
                url = str(args.get('url') or '').strip()
                if not url:
                    url = self._ai_extract_url(self._ai_last_user_text())  # 参数兜底1：从用户消息提取
                if not url:
                    url = self.url_var.get().strip()  # 参数兜底2：主界面网址栏
                if not url:
                    url = self._cdp_current_url()  # 兜底3：读内置调试浏览器当前活跃页
                if not url:
                    return False, '缺少网址：主界面网址栏为空，内置浏览器(9222)也没有打开的页面。请先在内置浏览器打开目标页，或直接给我网址'
                if self.is_running:
                    return False, '当前已有抓取任务在运行，请先停止或等待完成'
                save_dir = str(args.get('save_dir') or '').strip() or self.dir_var.get().strip()
                mode = str(args.get('mode') or '').strip()
                threads = args.get('threads')
                if mode not in ('单页', '全站'):
                    txt = self._ai_last_user_text()  # 参数兜底：从用户消息提取模式/线程
                    import re as _re
                    if _re.search(r'单页|只抓(这|当前|一)?页|就?这页', txt):
                        mode = '单页'
                    elif _re.search(r'全站|全部|整站|所有页', txt):
                        mode = '全站'
                    else:
                        mode = self.grab_mode_var.get()
                    if threads is None:
                        m = _re.search(r'线程[数]?[=:：]?\s*(\d+)', txt) or _re.search(r'(\d+)\s*(个)?线程', txt)
                        if m:
                            try:
                                threads = int(m.group(1))
                            except Exception:
                                threads = None
                self.url_var.set(url)
                if save_dir:
                    self.dir_var.set(os.path.normpath(save_dir))
                if mode in ('单页', '全站'):
                    self.grab_mode_var.set(mode)
                if threads is not None:
                    try:
                        self.threads_var.set(max(1, min(32, int(threads))))
                    except Exception:
                        pass
                self._save_settings()
                self._start_crawl()
                return True, '已开始抓取 %s（模式:%s）' % (url, mode)
            if name == 'stop_crawl':
                self._stop_crawl()
                return True, '已请求停止抓取'
            if name == 'pause_crawl':
                if not self.pause_flag.is_set() and self.is_running:
                    self._toggle_pause()
                    return True, '已暂停抓取'
                return False, '当前没有可暂停的运行任务'
            if name == 'resume_crawl':
                if self.pause_flag.is_set():
                    self._toggle_pause()
                    return True, '已继续抓取'
                return False, '当前没有处于暂停状态的任务'
            if name == 'retry_failed':
                self._retry_failed()
                return True, '已触发重试失败任务'
            if name == 'get_status':
                return True, self._ai_tool_status()
            if name == 'get_task_list':
                return True, self._ai_tool_task_list(int(args.get('limit') or 10))
            if name == 'set_save_dir':
                path = str(args.get('path') or '').strip()
                if not path:
                    path = self._ai_extract_path(self._ai_last_user_text())  # 参数兜底：从用户消息提取
                if not path:
                    return False, '缺少路径参数 path，请重新调用 [工具:set_save_dir {"path":"L:/tu"}] 带上完整路径'
                try:
                    os.makedirs(path, exist_ok=True)
                except Exception as e:
                    return False, '保存目录不可用: %s' % e
                self.dir_var.set(path)
                self._save_settings()
                return True, '保存目录已设置为 %s' % path
            if name == 'set_filter':
                sm = args.get('smart_filter')
                ms = args.get('min_size')
                if sm is None or ms is None:
                    txt = self._ai_last_user_text()  # 参数兜底：从用户消息解析
                    import re as _re
                    if sm is None:
                        if _re.search(r'关(掉|闭)?|关闭|去掉', txt):
                            sm = False
                        elif _re.search(r'开(启|着)?|打开|启用', txt):
                            sm = True
                    if ms is None:
                        m = _re.search(r'(\d+)\s*KB?', txt)
                        if m:
                            try:
                                ms = int(m.group(1))
                            except Exception:
                                ms = None
                changed = False
                if sm is not None:
                    self.smart_filter_var.set(bool(sm))
                    changed = True
                if ms is not None:
                    try:
                        self.min_size_var.set(int(ms))
                        changed = True
                    except Exception:
                        pass
                if not changed:
                    return False, '没有检测到需要设置的过滤项。请明确要设置的参数，例如："开启智能过滤"、"关闭智能过滤"、"最小图片大小 30KB"（工具格式 [工具:set_filter {"smart_filter":true,"min_size":30}]）'
                self._save_settings()
                return True, '过滤设置已更新（智能过滤:%s 最小大小:%sKB）' % (
                    self.smart_filter_var.get(), self.min_size_var.get())
            if name == 'get_settings':
                return True, (
                    '网址:%s | 保存目录:%s | 模式:%s | 线程:%s | 智能过滤:%s | '
                    '最小大小:%sKB | 抓取状态:%s' % (
                        self.url_var.get(), self.dir_var.get(), self.grab_mode_var.get(),
                        self.threads_var.get(), self.smart_filter_var.get(),
                        self.min_size_var.get(), '运行中' if self.is_running else '空闲'))
            if name == 'open_save_dir':
                self._open_save_dir()
                return True, '已打开保存目录'
            if name == 'get_browser_info':
                info = self._ai_browser_info()
                if info is None:
                    return True, '调试浏览器未运行（9222端口无响应），请先在"浏览器模式"下启动调试浏览器'
                return True, info
            if name == 'get_browser_view':
                return self._ai_browser_view(str(args.get('prompt') or '').strip())
            if name == 'ai_adjust_crawl':
                return True, self._ai_adjust_crawl_tool(str(args.get('url') or '').strip())
            if name == 'run_js':
                code = str(args.get('code') or '').strip()
                if not code:
                    return False, '缺少 code 参数，请重新调用 [工具:run_js {"code":"document.title"}]'
                return self._ai_execute_js(code)
            if name == 'ec_scan':
                # 游戏数值定位：首次=引擎对象树搜值；再次=按上次路径过滤
                try:
                    value = float(args.get('value'))
                except Exception:
                    return False, 'value 参数必须是数值，如 [工具:ec_scan {"value":984,"first":true}]'
                first = bool(args.get('first', True))
                if not first and not self.ec_scan_state:
                    return False, '还没有首次扫描结果，请先调用 ec_scan {"value":984,"first":true} 定位变量'
                hits = self._ai_ec_scan(value, None if first else self.ec_scan_state)
                if hits is None:
                    return False, '调试浏览器未运行（9222端口无响应），请先启动浏览器模式'
                self.ec_scan_state = [s for s, v in hits]
                self._ec_save_state()
                if not hits:
                    return True, 'EC扫描完成：值 %s 无匹配（已遍历Cocos场景树/引擎对象/window，number与string都搜了）' % value
                lines = ['EC扫描命中 %d 个（值 %s）：' % (len(hits), value)]
                for s, v in hits[:20]:
                    lines.append('  %s = %s' % ('.'.join(s), v))
                if len(hits) > 20:
                    lines.append('  ... 共 %d 个，可用 ec_set 按 path 修改' % len(hits))
                else:
                    lines.append('用 ec_set 按上面的 path 修改，例如 path 取第一行')
                return True, '\n'.join(lines)
            if name == 'ec_set':
                path = args.get('path')
                if not isinstance(path, list) or not path:
                    return False, 'path 必须是变量路径数组，如 [工具:ec_set {"path":["cc","director","getScene()","node","label"],"value":999999}]'
                try:
                    value = float(args.get('value'))
                except Exception:
                    return False, 'value 必须是数值'
                ok, text = self._ai_ec_edit(path, value)
                if not ok:
                    return False, '修改失败: %s' % text
                return True, '已把 %s 修改为 %s，可用 ec_scan {"value":%s,"first":false} 验证' % ('.'.join(path), value, value)
            if name == 'ec_lock':
                path = args.get('path')
                if not isinstance(path, list) or not path:
                    return False, 'path 必须是变量路径数组'
                try:
                    value = float(args.get('value'))
                except Exception:
                    value = None
                enable = bool(args.get('enable', True))
                if enable and value is None:
                    return False, 'enable=true 时 value 必填'
                if value is None:
                    value = 0
                ok, text = self._ai_ec_lock(path, value, enable)
                if ok:
                    return True, '已%s：%s 锁定为 %s（每200ms重写一次）' % ('锁定' if enable else '解锁', '.'.join(path), value)
                return False, '锁定操作失败: %s' % text
            return False, '未知工具: %s' % name
        except Exception as e:
            return False, '工具执行出错: %s' % e

    def _ai_browser_info(self):
        """查询调试浏览器当前状态：标签页列表 + 当前页图片数（供 get_browser_info 工具）"""
        import urllib.request as _ur
        import json as _json
        try:
            with _ur.urlopen('http://127.0.0.1:9222/json/list', timeout=3) as r:
                tabs = _json.loads(r.read())
        except Exception:
            return None
        pages = [t for t in tabs if t.get('type') == 'page']
        if not pages:
            return '调试浏览器运行中，但没有打开的网页标签'
        active = next((t for t in pages if t.get('active')), pages[0])
        lines = ['调试浏览器运行中，共 %d 个标签页' % len(pages)]
        for i, t in enumerate(pages[:8], 1):
            title = (t.get('title') or '').strip() or '(无标题)'
            lines.append('%d. %s | %s' % (i, title[:30], t.get('url', '')[:80]))
        if len(pages) > 8:
            lines.append('... 等共 %d 个' % len(pages))
        # 当前页图片数（CDP Runtime.evaluate）
        img_count = None
        try:
            import websocket as _ws
            ws = _ws.create_connection('ws://127.0.0.1:9222/devtools/page/%s' % active['id'], timeout=5)
            ws.send(_json.dumps({'id': 1, 'method': 'Runtime.evaluate',
                                 'params': {'expression': 'document.querySelectorAll("img").length',
                                            'returnByValue': True}}))
            resp = _json.loads(ws.recv())
            ws.close()
            val = resp.get('result', {}).get('result', {}).get('value')
            if isinstance(val, int):
                img_count = val
        except Exception:
            pass
        if img_count is not None:
            lines.append('当前页(%s): %d 张图片' % (active.get('url', '')[:60], img_count))
        else:
            lines.append('当前页: %s' % active.get('url', ''))
        return '\n'.join(lines)

    def _ai_browser_view(self, prompt=''):
        """截取调试浏览器当前页截图 → 视觉模型理解 → 返回描述（get_browser_view 工具）"""
        import urllib.request as _ur
        import json as _json
        import base64 as _b64
        import io as _io
        import time as _time
        try:
            with _ur.urlopen('http://127.0.0.1:9222/json/list', timeout=3) as r:
                tabs = _json.loads(r.read())
        except Exception:
            return False, '调试浏览器未运行（9222端口无响应），请先在"浏览器模式"下启动调试浏览器'
        pages = [t for t in tabs if t.get('type') == 'page']
        if not pages:
            return False, '调试浏览器没有打开的网页'
        active = next((t for t in pages if t.get('active')), pages[0])
        # 1. CDP 截屏
        try:
            import websocket as _ws
            ws = _ws.create_connection('ws://127.0.0.1:9222/devtools/page/%s' % active['id'], timeout=15)
            ws.send(_json.dumps({'id': 1, 'method': 'Page.captureScreenshot',
                                 'params': {'format': 'png', 'captureBeyondViewport': False}}))
            resp = _json.loads(ws.recv())
            ws.close()
            png_b64 = resp.get('result', {}).get('data')
            if not png_b64:
                return False, '截图失败：%s' % resp.get('error', {}).get('message', '未知错误')
        except Exception as e:
            return False, '截图失败: %s' % e
        # 2. 缩放压缩（控制视觉 token）
        try:
            from PIL import Image
            img = Image.open(_io.BytesIO(_b64.b64decode(png_b64))).convert('RGB')
            img.thumbnail((1024, 1024))
            buf = _io.BytesIO()
            img.save(buf, 'JPEG', quality=85)
            jpg_b64 = _b64.b64encode(buf.getvalue()).decode()
            shot_dir = os.path.join(os.path.expanduser('~'), 'AppData', 'Local', 'WebGrabber', 'screenshots')
            os.makedirs(shot_dir, exist_ok=True)
            shot_path = os.path.join(shot_dir, 'view_%s.jpg' % _time.strftime('%Y%m%d_%H%M%S'))
            with open(shot_path, 'wb') as f:
                f.write(buf.getvalue())
            self._clean_screenshots(200)
        except Exception as e:
            return False, '图片处理失败: %s' % e
        # 3. 视觉模型理解
        question = prompt or '简要描述这个网页页面的内容和布局：是什么网站、页面上有什么主要内容'
        body = {'messages': [{'role': 'user', 'content': [
                    {'type': 'text', 'text': question},
                    {'type': 'image_url', 'image_url': {'url': 'data:image/jpeg;base64,' + jpg_b64}},
                ]}],
                'max_tokens': 600}
        ok, out = self._ai_completion(body, timeout=240)
        if not ok:
            return False, '视觉模型调用失败'
        desc = out['choices'][0]['message']['content'].strip()
        result = '已截取浏览器当前页(%s)并查看：\n%s\n（截图已保存: %s）' % (active.get('url', '')[:60], desc[:800], shot_path)
        return True, result

    def _ai_tool_status(self):
        """任务状态统计（供 get_status 工具）"""
        total = success = fail = waiting = downloading = 0
        for item in self.task_tree.get_children():
            vals = self.task_tree.item(item, 'values')
            if len(vals) > 5:
                total += 1
                status = vals[5]
                if status in ('完成', '成功'):
                    success += 1
                elif status in ('失败', '部分失败'):
                    fail += 1
                elif status == '等待':
                    waiting += 1
                elif '下载中' in status or '抓取中' in status:
                    downloading += 1
        return '抓取状态:%s | 任务总数:%d 成功:%d 失败:%d 等待:%d 下载中:%d' % (
            '运行中' if self.is_running else '空闲', total, success, fail, waiting, downloading)

    def _ai_tool_task_list(self, limit=10):
        """最近任务列表（供 get_task_list 工具）"""
        rows = []
        for item in self.task_tree.get_children():
            vals = self.task_tree.item(item, 'values')
            if len(vals) > 5:
                rows.append('  %s | %s | %s' % (vals[0], vals[1], vals[5]))
            if len(rows) >= limit:
                break
        if not rows:
            return '当前没有任务记录'
        return '最近任务：\n' + '\n'.join(rows)

    def _ai_assistant_chat(self, user_text):
        """AI 助手模式：多轮工具调用循环（最多5轮），返回模型最终回复"""
        self._ai_log_chat('req', user_text)
        self._ai_chat_history.append({'role': 'user', 'content': user_text})
        import requests
        import json
        try:
            port = int(self.ai_port_var.get() or AI_DEFAULT_PORT)
            ctx = int(self.ai_chat_ctx_var.get() or 12)
        except Exception:
            port = AI_DEFAULT_PORT
            ctx = 12
        messages = [{'role': 'system', 'content': self.AI_TOOL_DESC}]
        messages.extend(self._ai_chat_history[-ctx:])
        final = ''
        last_fail = None   # 连续失败保护：(name, error) 相同连续2次则中断
        for _ in range(5):
            try:
                ok, resp = self._ai_completion(
                    {'messages': messages, 'max_tokens': 1024, 'temperature': 0.3}, timeout=300)
                if not ok:
                    final = '(调用失败)'
                    break
                content = (resp['choices'][0]['message'].get('content') or '').strip()
            except Exception as e:
                final = '(调用失败: %s)' % e
                break
            tc = self._ai_parse_tool_call(content)
            if not tc:
                final = content
                break
            name, args = tc
            self._ai_log_chat('tool', '[工具调用] %s %s' % (name, json.dumps(args, ensure_ascii=False)))
            ok, result = self._ai_execute_tool(name, args)
            self._ai_log_chat('tool', '[工具结果] %s' % result)
            if not ok and last_fail == (name, result):
                final = '工具 %s 连续执行失败（%s），已停止尝试，请向用户说明情况并请其确认参数。' % (name, result)
                self._ai_log_chat('tool', final)
                self._ai_chat_history.append({'role': 'assistant', 'content': content})
                break
            last_fail = (name, result) if not ok else None
            messages.append({'role': 'assistant', 'content': content})
            messages.append({'role': 'user', 'content': '[工具结果] %s' % result})
            self._ai_chat_history.append({'role': 'assistant', 'content': content})
            self._ai_chat_history.append({'role': 'user', 'content': '[工具结果] %s' % result})
        if final:
            self._ai_log_chat('resp', final or '(空回复)')
            self._ai_chat_history.append({'role': 'assistant', 'content': final})

    def _clean_screenshots(self, max_keep=200):
        """清理截图目录：只保留最近 max_keep 张，超出的按时间删除最旧（自动调用，防无限累积）"""
        try:
            shot_dir = os.path.join(os.path.expanduser('~'), 'AppData', 'Local', 'WebGrabber', 'screenshots')
            if not os.path.isdir(shot_dir):
                return
            files = [os.path.join(shot_dir, f) for f in os.listdir(shot_dir)
                     if f.lower().endswith(('.jpg', '.jpeg', '.png'))]
            if len(files) <= max_keep:
                return
            files.sort(key=lambda p: os.path.getmtime(p), reverse=True)
            removed = 0
            for old in files[max_keep:]:
                try:
                    os.remove(old)
                    removed += 1
                except Exception:
                    pass
            if removed:
                self._log('截图目录已自动清理: 保留最近 %d 张，删除 %d 张旧截图' % (max_keep, removed))
        except Exception:
            pass

    def _ai_capture_shot(self):
        """CDP截取调试浏览器当前页 → JPEG压缩 → 返回 (base64, 保存路径)；失败返回 None"""
        import urllib.request as _ur
        import json as _json
        import base64 as _b64
        import io as _io
        import time as _time
        try:
            with _ur.urlopen('http://127.0.0.1:9222/json/list', timeout=3) as r:
                tabs = _json.loads(r.read())
            pages = [t for t in tabs if t.get('type') == 'page']
            if not pages:
                return None
            active = next((t for t in pages if t.get('active')), pages[0])
            import websocket as _ws
            ws = _ws.create_connection('ws://127.0.0.1:9222/devtools/page/%s' % active['id'], timeout=15)
            ws.send(_json.dumps({'id': 1, 'method': 'Page.captureScreenshot', 'params': {'format': 'png'}}))
            resp = _json.loads(ws.recv())
            ws.close()
            png_b64 = resp.get('result', {}).get('data')
            if not png_b64:
                return None
            from PIL import Image
            img = Image.open(_io.BytesIO(_b64.b64decode(png_b64))).convert('RGB')
            img.thumbnail((512, 512))
            buf = _io.BytesIO()
            img.save(buf, 'JPEG', quality=85)
            b64 = _b64.b64encode(buf.getvalue()).decode()
            shot_dir = os.path.join(os.path.expanduser('~'), 'AppData', 'Local', 'WebGrabber', 'screenshots')
            os.makedirs(shot_dir, exist_ok=True)
            shot_path = os.path.join(shot_dir, 'chat_%s.jpg' % _time.strftime('%Y%m%d_%H%M%S'))
            with open(shot_path, 'wb') as f:
                f.write(buf.getvalue())
            self._clean_screenshots(200)
            return b64, shot_path
        except Exception:
            return None

    def _ai_execute_js(self, code, timeout=8):
        """CDP 在活跃标签页执行 JS，返回 (ok, 结果文本)。网页游戏修改工具"""
        import json as _json
        import websocket as _ws
        try:
            pages = _json.loads(urllib.request.urlopen('http://127.0.0.1:9222/json/list', timeout=5).read())
            pages = [t for t in pages if t.get('type') == 'page']
            if not pages:
                return False, '调试浏览器没有打开的网页'
            active = next((t for t in pages if t.get('active')), pages[0])
            ws = _ws.create_connection('ws://127.0.0.1:9222/devtools/page/%s' % active['id'], timeout=timeout)
            ws.send(_json.dumps({'id': 1, 'method': 'Runtime.evaluate', 'params': {
                'expression': code, 'returnByValue': True, 'awaitPromise': False}}))
            resp = _json.loads(ws.recv())
            ws.close()
            if 'error' in resp:
                return False, '执行失败: %s' % resp['error'].get('message', '?')
            r = resp.get('result', {})
            if 'exceptionDetails' in r:
                return False, 'JS异常: %s' % r['exceptionDetails'].get('exception', {}).get('description',
                    r['exceptionDetails'].get('text', '?'))[:300]
            val = r.get('result', {})
            if 'value' in val:
                return True, '执行成功: %s' % _json.dumps(val['value'], ensure_ascii=False)[:500]
            if 'description' in val:
                return True, '执行成功: %s' % val['description'][:500]
            return True, '执行成功（无返回值）'
        except Exception as e:
            return False, '执行JS失败: %s' % e

    # ===== EC 模式：网页游戏数值搜索/过滤/修改/锁定 =====
    def _ai_ec_scan(self, value, prev_segs=None, compare=None, unknown=False):
        """EC模式扫描：首次=iframe(若有)+多引擎(Cocos场景树/Phaser/全局game)→window；
        再次=按上次路径过滤。compare: None=精确值; 'unchanged'/'changed'/'increased'/'decreased'=变动对比。
        返回 [(segs列表, 当前值)]；segs 段为字符串键，特殊段 'name()' 表示调用方法，'frameN' 表示第N个iframe"""
        import json as _json
        import websocket as _ws
        # prev_segs 在 diff 模式下是 [[seg, oldval], ...]，精确模式下是 [seg, ...]
        prev = _json.dumps(prev_segs or [])
        resolve = ('function __r(seg){var cur=window;'
                   'for(var j=1;j<seg.length;j++){var k=seg[j];'
                   'if(k==="frame0"){cur=window;}'
                   'else if(typeof k==="string"&&k.slice(0,5)==="frame"){cur=window.frames[parseInt(k.slice(5),10)];}'
                   'else if(typeof k==="string"&&k.slice(-2)==="()"){cur=cur[k.slice(0,-2)]();}'
                   'else{cur=cur[k];}}return cur;}')
        if compare:
            # 变动对比模式：prev 是 [[seg, oldval], ...]
            cmp_js = {
                'unchanged': 'cur===old',
                'changed': 'typeof cur==="number"&&cur!==old',
                'increased': 'typeof cur==="number"&&cur>old',
                'decreased': 'typeof cur==="number"&&cur<old',
            }[compare]
            js = ('(function(){var prev=%(p)s;var out=[];'
                  'for(var i=0;i<prev.length;i++){try{'
                  'var seg=prev[i][0];var old=prev[i][1];var cur=__r(seg);'
                  'if(typeof cur!=="number")continue;'
                  'if(%(cmp)s){out.push({s:seg,v:cur});}'
                  '}catch(e){}}return out.slice(0,500);})()'
                  % {'p': prev, 'cmp': cmp_js})
        elif prev_segs:
            # 过滤模式：只对上次命中的路径重新取值判断（number/string 都支持）
            # prev 现在是 [[seg, oldval], ...]，取 seg
            js = ('(function(){var target=%(v)s;var tstr=String(target);var prev=%(p)s;var out=[];'
                  'for(var i=0;i<prev.length;i++){try{'
                  'var seg=prev[i][0];var cur=__r(seg);'
                  'if((typeof cur==="number"&&cur===target)||(typeof cur==="string"&&cur===tstr)){out.push({s:seg,v:cur});}'
                  '}catch(e){}}return out.slice(0,500);})()'
                  % {'v': repr(value), 'p': prev})
        else:
            # 首次扫描：先枚举同源iframe（webview壳游戏常嵌iframe），
            # 每个frame扫 Cocos场景树(深18)→cc/game对象树(深14)→window(深8)，number/string都搜
            _unk = 'true' if unknown else 'false'
            _v_js = 'null' if unknown else repr(value)
            js = ('(function(){var target=%(v)s;var tstr=String(target);var unk=%(unk)s;var hits=[];var seen=[];'
                  'function __push(seg,v){if(hits.length<500)hits.push({s:seg,v:v});}'
                  'function __walk(o,p,d,lim){'
                  'if(d>lim||o===null||hits.length>=500)return;var t=typeof o;'
                  'if(t==="number"){if(unk||o===target)__push(p,o);return;}'
                  'if(t==="string"){if(!unk&&o===tstr)__push(p,o);return;}'
                  'if(t!=="object")return;if(seen.indexOf(o)>=0)return;seen.push(o);'
                  'var ks=[];try{ks=Object.keys(o);}catch(e){return;}'
                  'for(var i=0;i<ks.length;i++){try{var k=ks[i];var v=o[k];'
                  'if(typeof v==="number"){if(unk||v===target)__push(p.concat([k]),v);}'
                  'else if(typeof v==="string"){if(!unk&&v===tstr)__push(p.concat([k]),v);}'
                  'else if(typeof v==="object"&&v!==null){__walk(v,p.concat([k]),d+1,lim);}'
                  '}catch(e){}}}'
                  'function __scanFrame(f,prefix){'
                  'try{var CC=f.cc||f.CocosEngine;'
                  'if(CC&&CC.director){var sc=CC.director.getScene();'
                  'if(sc){__walk(sc,prefix.concat(["cc","director","getScene()"]),0,18);}'
                  'if(unk||hits.length===0){__walk(CC,prefix.concat(["cc"]),0,14);}'
                  '}}catch(e){}'
                  'try{var rmKeys=["$gameActors","$gameParty","$gamePlayer","$gameTroop","$gameMap","$gameSwitches","$gameVariables"];'
                  'for(var ri=0;ri<rmKeys.length;ri++){try{var rm=f[rmKeys[ri]];if(rm){__walk(rm,prefix.concat([rmKeys[ri]]),0,10);}}catch(e){}}'
                  '}catch(e){}'
                  'try{var G=f.game||f.Game||f.Phaser||f.PIXI||f.THREE;'
                  'if(G){__walk(G,prefix.concat(["game"]),0,14);}}catch(e){}'
                  'try{__walk(f,prefix.concat(["window"]),0,8);}catch(e){}'
                  '}'
                  'var frames=[window];'
                  'try{var fs=document.querySelectorAll("iframe");'
                  'for(var i=0;i<fs.length&&i<8;i++){try{frames.push(fs[i].contentWindow);}catch(e){}}}catch(e){}'
                  'for(var i=0;i<frames.length;i++){try{__scanFrame(frames[i],["frame"+i]);}catch(e){}'
                  'if(!unk&&hits.length>0)break;}'
                  'return hits.slice(0,500);})()' % {'v': _v_js, 'unk': _unk})
        try:
            pages = _json.loads(urllib.request.urlopen('http://127.0.0.1:9222/json/list', timeout=5).read())
            pages = [t for t in pages if t.get('type') == 'page']
            if not pages:
                return None
            active = next((t for t in pages if t.get('active')), pages[0])
            ws = _ws.create_connection('ws://127.0.0.1:9222/devtools/page/%s' % active['id'], timeout=15)
            ws.send(_json.dumps({'id': 1, 'method': 'Runtime.evaluate', 'params': {
                'expression': resolve + js, 'returnByValue': True}}))
            resp = _json.loads(ws.recv())
            ws.close()
            val = resp.get('result', {}).get('result', {}).get('value')
            if not isinstance(val, list):
                return []
            return [(h.get('s', []), h.get('v')) for h in val]
        except Exception:
            return None

    def _ec_assign_expr(self, segs, value):
        """生成给路径赋值的 JS 表达式（支持调用段 k() 与 iframe 段 frameN；末段为调用则不可赋值）
        特殊段：['__wasm', memIdx, type, offset] —— 写入 WASM 线性内存"""
        import json as _json
        # ---- WASM 线性内存写入 ----
        if segs and str(segs[0]) == '__wasm' and len(segs) >= 4:
            try:
                _mi = int(segs[1])
                _t = str(segs[2])
                _off = int(segs[3])
            except Exception:
                return 'null'
            if _t not in WASM_TYPE_SIZE:
                return 'null'
            return ('(function(){var v=%s;'
                    'var r=window.__wgWrite(%d,%r,%d,v);'
                    'return r;})()' % (_json.dumps(value), _mi, _t, _off))
        segj = _json.dumps(segs)
        return ('(function(){var seg=%s;var cur=window;'
                'for(var j=1;j<seg.length-1;j++){var k=seg[j];'
                'if(k==="frame0"){cur=window;}'
                'else if(typeof k==="string"&&k.slice(0,5)==="frame"){cur=window.frames[parseInt(k.slice(5),10)];}'
                'else if(typeof k==="string"&&k.slice(-2)==="()"){cur=cur[k.slice(0,-2)]();}'
                'else{cur=cur[k];}}'
                'var last=seg[seg.length-1];'
                'if(typeof last==="string"&&last.slice(-2)==="()"){return null;}'
                'cur[last]=%s;return cur[last];})()'
                % (segj, repr(value)))

    def _ai_ec_edit(self, segs, value):
        """EC模式修改：把变量路径（支持调用段）赋新值"""
        return self._ai_execute_js(self._ec_assign_expr(segs, value), timeout=8)

    def _ai_ec_lock(self, segs, value, enable, lock_key=None):
        """EC模式锁定：定时把变量重写为目标值（50ms高频，抗游戏每帧覆盖）。
        支持多数据独立锁定：lock_key 唯一标识一个锁，互不干扰（enable=False 只停该锁）"""
        expr = self._ec_assign_expr(segs, value)
        if lock_key is None:
            lock_key = '.'.join(str(s) for s in segs)
        if enable:
            js = ('window.__ecLocks=window.__ecLocks||{};'
                  'if(window.__ecLocks[%r]){clearInterval(window.__ecLocks[%r]);}'
                  'window.__ecLocks[%r]=setInterval(function(){try{%s;}catch(e1){}},50);'
                  'true;' % (lock_key, lock_key, lock_key, expr))
        else:
            js = ('window.__ecLocks=window.__ecLocks||{};'
                  'if(window.__ecLocks[%r]){clearInterval(window.__ecLocks[%r]);delete window.__ecLocks[%r];}'
                  'true;' % (lock_key, lock_key, lock_key))
        return self._ai_execute_js(js, timeout=8)

    def _ai_ec_reload(self, segs):
        """EC恢复：按保存的变量路径回读当前值（页面刷新后变量重建，路径一般仍有效）
        支持 WASM 段 ['__wasm', memIdx, type, offset]，走 __wgRead 回读"""
        import json as _json
        import websocket as _ws
        self._wasm_boot()   # 确保 WASM 读写助手已注入
        resolve = ('function __r(seg){'
                   'if(seg[0]==="__wasm"&&window.__wgRead){'
                   'return window.__wgRead(seg[1],seg[2],seg[3]);}'
                   'var cur=window;'
                   'for(var j=1;j<seg.length;j++){var k=seg[j];'
                   'if(k==="frame0"){cur=window;}'
                   'else if(typeof k==="string"&&k.slice(0,5)==="frame"){cur=window.frames[parseInt(k.slice(5),10)];}'
                   'else if(typeof k==="string"&&k.slice(-2)==="()"){cur=cur[k.slice(0,-2)]();}'
                   'else{cur=cur[k];}}return cur;}')
        js = ('(function(){var prev=%(p)s;var out=[];'
              'for(var i=0;i<prev.length;i++){try{'
              'var seg=prev[i];var cur=__r(seg);'
              'if(typeof cur==="number"||typeof cur==="string"){out.push({s:seg,v:cur});}'
              '}catch(e){}}return out.slice(0,500);})()'
              % {'p': _json.dumps(segs)})
        try:
            pages = _json.loads(urllib.request.urlopen('http://127.0.0.1:9222/json/list', timeout=5).read())
            pages = [t for t in pages if t.get('type') == 'page']
            if not pages:
                return None
            active = next((t for t in pages if t.get('active')), pages[0])
            ws = _ws.create_connection('ws://127.0.0.1:9222/devtools/page/%s' % active['id'], timeout=15)
            ws.send(_json.dumps({'id': 1, 'method': 'Runtime.evaluate', 'params': {
                'expression': resolve + js, 'returnByValue': True}}))
            resp = _json.loads(ws.recv())
            ws.close()
            val = resp.get('result', {}).get('result', {}).get('value')
            if not isinstance(val, list):
                return []
            return [(h.get('s', []), h.get('v')) for h in val]
        except Exception:
            return None

    def _ai_add_shot(self):
        """「截图给AI」：剪贴板有图优先用剪贴板（豆包选区/Win+Shift+S）；否则截调试浏览器当前页；都没有则全屏"""
        if not (self.ai_ok or (self.ai_proc and self.ai_proc.poll() is None)):
            self._log('AI对话: AI服务未运行，请先点击「启动AI服务」')
            return
        shot = self._ai_clipboard_image()
        src = '剪贴板'
        if not shot:
            shot = self._ai_capture_shot()
            src = '浏览器'
        if not shot:
            shot = self._ai_capture_fullscreen()
            src = '全屏'
        if not shot:
            self._log('截图给AI失败：剪贴板无图、浏览器未运行且全屏截图失败')
            return
        b64, path = shot
        self._ai_pending_image = {'b64': b64, 'path': path}
        self._ai_log_chat('req', '[已添加截图] %s截图已就绪，输入问题后点「发送」即可让AI看图回答' % src)
        self._ai_show_shot_in_chat(path)

    def _ai_show_shot_in_chat(self, path):
        """把截图缩略图嵌入对话记录（AI对话页签 + 磁吸窗），像正常聊天一样能看到图"""
        try:
            from PIL import Image, ImageTk
            img = Image.open(path)
            img.thumbnail((240, 240))
            photo = ImageTk.PhotoImage(img)
            if not hasattr(self, '_ai_shot_images'):
                self._ai_shot_images = []
            self._ai_shot_images.append(photo)  # 保持引用，防被回收
            for txt in (self.ai_chat_text, getattr(self, 'ai_float_text', None)):
                if not txt:
                    continue
                try:
                    txt.image_create('end', image=photo)
                    txt.insert('end', '\n')
                    txt.see('end')
                except Exception:
                    pass
        except Exception:
            pass

    def _ai_capture_fullscreen(self):
        """截取整个屏幕（调试浏览器未运行时兜底）；自动隐藏AI窗避免截入自身"""
        try:
            import io
            import time
            import base64
            from PIL import ImageGrab
            hide = False
            if getattr(self, 'ai_float_win', None) is not None and self.ai_float_win.state() == 'normal':
                self.ai_float_win.withdraw()
                hide = True
            self.root.update_idletasks()
            time.sleep(0.35)
            try:
                img = ImageGrab.grab().convert('RGB')
            finally:
                if hide:
                    self.ai_float_win.deiconify()
            img.thumbnail((512, 512))
            buf = io.BytesIO()
            img.save(buf, 'JPEG', quality=85)
            b64 = base64.b64encode(buf.getvalue()).decode()
            shot_dir = os.path.join(os.path.expanduser('~'), 'AppData', 'Local', 'WebGrabber', 'screenshots')
            os.makedirs(shot_dir, exist_ok=True)
            shot_path = os.path.join(shot_dir, 'full_%s.jpg' % time.strftime('%Y%m%d_%H%M%S'))
            with open(shot_path, 'wb') as f:
                f.write(buf.getvalue())
            self._clean_screenshots(200)
            return b64, shot_path
        except Exception:
            return None

    def _ai_stop_chat(self):
        """停止当前AI请求：直接kill llama-server，立即中断"""
        self._ai_stop_flag = True
        self._ai_busy = False
        try:
            self.ai_progress.stop()
        except Exception:
            pass
        if self.ai_mode_var.get() == 'local' and self.ai_proc and self.ai_proc.poll() is None:
            try:
                self.ai_proc.kill()
                self.ai_proc.wait(timeout=3)
            except Exception:
                pass
            self.ai_proc = None
            self.ai_ok = False
            self._ai_update_status('待启动')
        self._ai_log_chat('resp', '[已停止]')

    def _ai_idle_check(self):
        """3分钟空闲自动释放llama-server显存"""
        if getattr(self, '_ai_busy', False):
            return
        if self.ai_mode_var.get() != 'local':
            return
        if not (self.ai_proc and self.ai_proc.poll() is None):
            return
        idle = time.time() - getattr(self, '_ai_last_use', time.time())
        if idle > 180:
            try:
                self.ai_proc.kill()
                self.ai_proc.wait(timeout=3)
                self.ai_proc = None
                self.ai_ok = False
                self._ai_update_status('待启动')
                self._log('AI服务: 3分钟空闲，已自动释放显存')
            except Exception:
                pass

    def _ai_vision_chat(self, user_text, jpg_b64, shot_path):
        """带截图对话：截图+问题 → 模型看图回答，可调用工具（如 ai_adjust_crawl 调整抓取策略）"""
        import requests
        if getattr(self, '_ai_busy', False):
            self._ai_log_chat('resp', '[忙] AI正在处理上一个请求，请稍等几秒再发')
            return
        self._ai_busy = True
        self._ai_log_chat('req', '[截图识别] %s\n（截图: %s）' % (user_text, shot_path))
        self._ai_stop_flag = False
        try:
            port = int(self.ai_port_var.get() or AI_DEFAULT_PORT)
            ctx = int(self.ai_chat_ctx_var.get() or 12)
        except Exception:
            port = AI_DEFAULT_PORT
            ctx = 12
        sys_msg = (self.AI_TOOL_DESC +
                   '\n注意：当前对话已附加一张浏览器截图（你可以看图）。'
                   '用户想让软件抓取/下载图片或调整抓取策略时，必须调用工具执行，不要教用户手动操作。')
        messages = [{'role': 'system', 'content': sys_msg},
                    {'role': 'user', 'content': [
                        {'type': 'text', 'text': user_text},
                        {'type': 'image_url', 'image_url': {'url': 'data:image/jpeg;base64,' + jpg_b64}},
                    ]}]
        final = ''
        last_fail = None   # 连续失败保护
        self._ai_log_chat('resp', '[思考中... 视觉模型识别图片可能需要30-60秒]')
        for _ in range(5):
            try:
                body = {'messages': messages, 'max_tokens': 1024, 'temperature': 0.3}
                ok, resp = self._ai_completion(body, timeout=180)
                if not ok:
                    final = '(调用失败: %s)' % getattr(self, '_last_ai_error', '未知错误')
                    break
                content = (resp['choices'][0]['message'].get('content') or '').strip()
            except Exception as e:
                final = '(调用失败: %s)' % e
                break
            tc = self._ai_parse_tool_call(content)
            if not tc:
                final = content
                break
            name, args = tc
            self._ai_log_chat('tool', '[工具调用] %s %s' % (name, json.dumps(args, ensure_ascii=False)))
            ok, result = self._ai_execute_tool(name, args)
            self._ai_log_chat('tool', '[工具结果] %s' % result)
            if not ok and last_fail == (name, result):
                final = '工具 %s 连续执行失败（%s），已停止尝试，请向用户说明情况并请其确认参数。' % (name, result)
                break
            last_fail = (name, result) if not ok else None
            messages.append({'role': 'assistant', 'content': content})
            messages.append({'role': 'user', 'content': '[工具结果] %s' % result})
        if final:
            self._ai_log_chat('resp', final or '(空回复)')
            # 识别结果进历史，便于后续文本追问
            self._ai_chat_history.append({'role': 'user',
                                          'content': user_text + '（基于浏览器截图，截图已保存: %s）' % shot_path})
            self._ai_chat_history.append({'role': 'assistant', 'content': final})
        self._ai_busy = False
        # 视觉请求完成后清空llama-server上下文，释放显存KV cache（不重启进程）
        if self.ai_mode_var.get() == 'local' and self.ai_proc and self.ai_proc.poll() is None:
            try:
                import requests as _req
                port = int(self.ai_port_var.get() or AI_DEFAULT_PORT)
                _req.post('http://127.0.0.1:%d/reset' % port, timeout=5)
            except Exception:
                pass

    def _ai_chat_send(self):
        """AI 对话（页签版）：发送用户消息，模型可调用工具操作软件；若已添加截图则走看图识别"""
        self._ai_chat_send_from(self.ai_chat_input)

    def _ai_chat_send_from(self, entry):
        """AI 对话通用发送：entry 为输入框（页签或磁吸窗共用）"""
        text = entry.get().strip()
        if not text and not getattr(self, '_ai_pending_image', None):
            return
        if not (self.ai_ok or (self.ai_proc and self.ai_proc.poll() is None)):
            self._log('AI对话: AI服务未运行，请先点击「启动AI服务」')
            return
        entry.delete(0, 'end')
        if getattr(self, '_ai_pending_image', None):
            pending = self._ai_pending_image
            self._ai_pending_image = None
            self._ai_vision_chat(text or '请识别这张截图并描述页面内容', pending['b64'], pending['path'])
        else:
            self._ai_assistant_chat(text)

    def _ai_completion(self, body, timeout=300):
        """统一 AI 请求路由：local（内置llama-server）/ ollama / api（云端OpenAI兼容）。

        body: 请求体（含 messages / max_tokens / temperature 等；api 与 ollama 模式自动补 model）
        返回 (ok, json_dict)；ok=False 时 json_dict 为 None
        """
        import requests
        mode = self.ai_mode_var.get()
        if mode == 'api':
            base = self.ai_api_base_var.get().strip().rstrip('/')
            if not base:
                return False, None
            if base.endswith('/chat/completions'):
                url = base
            elif base.endswith('/v1'):
                url = base + '/chat/completions'
            else:
                url = base + '/v1/chat/completions'
            body = dict(body)
            # 视觉请求（含 image_url）自动用 VLM 模型，其余用 LLM
            has_img = any(
                (isinstance(c, list) and any(
                    isinstance(x, dict) and x.get('type') == 'image_url' for x in c))
                for c in [m.get('content') for m in body.get('messages', [])])
            model = ((self.ai_api_vlm_var if has_img else self.ai_api_model_var).get().strip()
                     or (getattr(self, '_ai_api_models', [None])[0]
                         if getattr(self, '_ai_api_models', []) else '')
                     or 'gpt-4o-mini')
            body.setdefault('model', model)
            if self.ai_api_no_thinking_var.get():
                body.setdefault('thinking', {'type': 'disabled'})
            if self.ai_api_adv_var.get():
                body.setdefault('temperature', float(self.ai_api_temperature_var.get()))
                body.setdefault('max_tokens', int(self.ai_api_max_tokens_var.get()))
            headers = {'Authorization': 'Bearer ' + self.ai_api_key_var.get().strip(),
                       'Content-Type': 'application/json'}
            try:
                r = requests.post(url, json=body, headers=headers, timeout=timeout)
                if r.status_code != 200:
                    self._last_ai_error = 'HTTP %s: %s' % (r.status_code, r.text[:200])
                    return False, None
                self._last_ai_error = None
                return True, r.json()
            except Exception as e:
                self._last_ai_error = str(e)[:200]
                return False, None
            except Exception:
                return False, None
        # local / ollama：本地 OpenAI 兼容端点（Ollama 原生兼容 /v1）
        try:
            port = int(self.ai_port_var.get() or AI_DEFAULT_PORT)
        except Exception:
            port = AI_DEFAULT_PORT
        url = 'http://127.0.0.1:%d/v1/chat/completions' % port
        if mode == 'ollama' and self.ai_model_var.get().strip():
            body = dict(body)
            body.setdefault('model', self.ai_model_var.get().strip())
        try:
            r = requests.post(url, json=body, timeout=timeout)
            if r.status_code != 200:
                return False, None
            return True, r.json()
        except Exception:
            return False, None

    def _ai_call_text(self, prompt_text, max_tokens=300, timeout=120):
        """通用文本调用 AI（按接入方式路由），返回模型输出字符串（失败返回空串）"""
        self._ai_log_chat('req', prompt_text)
        ok, resp = self._ai_completion(
            {'messages': [{'role': 'user', 'content': prompt_text}],
             'max_tokens': max_tokens, 'temperature': 0.1}, timeout=timeout)
        if ok:
            content = (resp['choices'][0]['message'].get('content') or '').strip()
            self._ai_log_chat('resp', content or '(空回复)')
            return content
        self._ai_log_chat('resp', '(调用失败)')
        return ''

    def _ai_analyze_patterns(self, samples, target_desc):
        """让模型分析 URL 样本，返回 {'regex':..., 'desc':..., 'hits':n}；失败返回 None"""
        if not samples:
            return None
        seen = set()
        uniq = []
        for s in samples:
            s = (s or '').strip()
            if s and s not in seen:
                seen.add(s)
                uniq.append(s)
            if len(uniq) >= 120:
                break
        if not uniq:
            return None
        import re as _re
        text = AI_ANALYZE_PROMPT.replace('{target_desc}', target_desc).replace('{urls}', '\n'.join(uniq))
        out = self._ai_call_text(text, max_tokens=200, timeout=300)
        if not out:
            return None
        regex = ''
        desc = ''
        for line in out.splitlines():
            line = line.strip()
            if line.startswith('链接正则'):
                regex = line.split(':', 1)[1].strip() if ':' in line else ''
            elif line.startswith('特征描述'):
                desc = line.split(':', 1)[1].strip() if ':' in line else ''
        if not regex or regex == '无':
            return None
        try:
            _re.compile(regex)
        except Exception:
            return None
        hit = [s for s in uniq if _re.search(regex, s)]
        if not hit:
            # 泛化：把固定长度 {n} 换成 + 再试（模型常猜错位数）
            gen = _re.sub(r'\{(\d+)\}', '+', regex)
            if gen != regex:
                try:
                    _re.compile(gen)
                    hit2 = [s for s in uniq if _re.search(gen, s)]
                    if hit2:
                        regex = gen
                        hit = hit2
                except Exception:
                    pass
        # 命中 0 也接受：正则合法即可，最终以实际提取结果为准
        return {'regex': regex, 'desc': desc, 'hits': len(hit)}

    def _get_site_patterns(self, domain):
        """取站点缓存的 AI 分析规律（按域名）"""
        return (self.cfg.get('ai_patterns') or {}).get(domain)

    def _save_site_patterns(self, domain, patterns):
        """保存站点 AI 分析规律到配置（按域名，跨会话复用）"""
        self.cfg.setdefault('ai_patterns', {})[domain] = patterns
        save_config(self.cfg)

    def _ai_prescreen_urls(self, img_urls):
        """下载前 AI 预筛：装饰特征直接剔除，明显正文直接保留，规则拿不准的才调模型"""
        if not img_urls:
            return img_urls
        GOOD_HINTS = ['/photo', '/upload', '/images/', '/img', '/pic', '/202', '/20', '/file', '/i/', '/data/']
        BAD_HINTS = ['smiley', '/common/', 'avatar', 'logo', 'icon', 'button', 'banner', 'emoji']
        keep = []
        suspicious = []
        for u in img_urls:
            uu = u.lower()
            if any(d in uu for d in BAD_HINTS):
                self._log('  预筛剔除[装饰特征]: %s' % u[:70])
                continue  # 规则明确是装饰 → 直接不下
            if any(g in uu for g in GOOD_HINTS):
                keep.append(u)  # 规则明确是正文 → 直接下，不耗算力
            else:
                suspicious.append(u)  # 规则拿不准 → 交给 AI
        if not suspicious:
            return img_urls
        self._log('下载前AI预筛: %d 张规则拿不准，调用模型判断...' % len(suspicious))
        ai_keep = set()
        BATCH = 30
        for i in range(0, len(suspicious), BATCH):
            batch = suspicious[i:i + BATCH]
            text = AI_PRESCREEN_PROMPT.replace('{urls}', '\n'.join(batch))
            out = self._ai_call_text(text, max_tokens=len(batch) * 4 + 20, timeout=300)
            lines = [l.strip() for l in (out or '').splitlines() if l.strip()]
            for idx, url in enumerate(batch):
                verdict = lines[idx] if idx < len(lines) else ''
                if '跳过' in verdict:
                    self._log('  预筛剔除[AI判定装饰]: %s' % url[:70])
                    continue
                ai_keep.add(url)  # 模型没给判定行的默认保留（宁多下不误杀）
        kept = keep + [u for u in suspicious if u in ai_keep]
        self._log('下载前AI预筛完成: 保留 %d，剔除 %d' % (len(kept), len(img_urls) - len(kept)))
        return kept

    def _ai_filter_images(self, save_dir, task_id=None):
        """对已下载图片做 AI 过滤：删除无关图，可选生成提示词 txt，返回删除数量"""
        if not self._ai_server_ok():
            return 0
        files = sorted(glob.glob(os.path.join(save_dir, 'img_*.*')))
        if not files:
            return 0
        use_prompt = bool(self.ai_prompt_var.get())
        self._log('AI过滤: 开始判断 %d 张图片（本地模型，速度较慢，请耐心等待）...' % len(files))
        if use_prompt:
            self._log('AI提示词: 已开启，每张图将生成中英文提示词（耗时更长，约1-2分钟/张）')
        removed = 0
        kept = 0
        prompt_cnt = 0
        for i, fp in enumerate(files, 1):
            if self.stop_flag.is_set():
                self._log('AI过滤: 已停止')
                break
            self.stat_var.set('AI过滤中 %d/%d ...' % (i, len(files)))
            result = self._ai_judge_one(fp)
            name = os.path.basename(fp)
            if use_prompt:
                cat = result.get('cat', '保留(错误)') if isinstance(result, dict) else result
            else:
                cat = result
            if cat == '无关':
                try:
                    os.remove(fp)
                    removed += 1
                    self._log('AI过滤: [%d/%d] 删除 %s（无关图）' % (i, len(files), name))
                except Exception:
                    self._log('AI过滤: [%d/%d] %s 删除失败' % (i, len(files), name))
            else:
                kept += 1
                if use_prompt and isinstance(result, dict):
                    if result.get('cn') or result.get('en'):
                        if self._ai_save_prompt(fp, result):
                            prompt_cnt += 1
                            self._log('AI过滤: [%d/%d] 保留 %s（已生成提示词）' % (i, len(files), name))
                        else:
                            self._log('AI过滤: [%d/%d] 保留 %s（%s）' % (i, len(files), name, cat))
                    else:
                        self._log('AI过滤: [%d/%d] 保留 %s（%s，无提示词）' % (i, len(files), name, cat))
                else:
                    self._log('AI过滤: [%d/%d] 保留 %s（%s）' % (i, len(files), name, cat))
        self._log('AI过滤完成: 保留 %d 张，删除 %d 张%s' % (kept, removed, '，生成提示词 %d 份' % prompt_cnt if prompt_cnt else ''))
        if task_id:
            self._update_task(task_id, status='完成')
        return removed

    def _ai_save_prompt(self, img_path, result):
        """把提示词结果保存为同名 txt（img_001.jpg -> img_001.txt）"""
        try:
            txt_path = os.path.splitext(img_path)[0] + '.txt'
            cn = (result.get('cn') or '').strip()
            en = (result.get('en') or '').strip()
            lines = []
            if cn:
                lines.append('# 中文提示词')
                lines.append(cn)
                lines.append('')
            if en:
                lines.append('# 英文 Tag')
                lines.append(en)
            with open(txt_path, 'w', encoding='utf-8') as f:
                f.write('\n'.join(lines))
            return True
        except Exception:
            return False

    def _on_closing(self):
        """窗口关闭：先立即销毁窗口（秒关，不再卡几秒），清理工作丢到后台线程。

        原先在 UI 线程同步跑 powershell(枚举全部进程)+taskkill，每次关闭都要等几秒；
        现在 destroy() 立即执行，进程清理交给 _cleanup_on_exit 后台完成。
        """
        self._save_settings()
        # 非守护线程：保证退出前把 chrome / llama-server 真正收掉，程序会在它跑完后再退出
        t = threading.Thread(target=self._cleanup_on_exit, daemon=False)
        t.start()
        self._exit_cleanup_thread = t
        self.root.destroy()

    def _cleanup_on_exit(self):
        """后台线程执行退出清理，绝对不触碰任何 Tk 控件。"""
        # 仅当本会话真的启动过调试浏览器时才去优雅关闭（避免每次关闭都白跑 powershell 全量枚举）
        if getattr(self, '_debug_browser_started', False):
            try:
                subprocess.run(
                    ['powershell', '-NoProfile', '-Command',
                     "Get-CimInstance Win32_Process -Filter \"Name='chrome.exe' or Name='msedge.exe'\" | "
                     "Where-Object { $_.CommandLine -like '*9222*' -and $_.CommandLine -like '*WebGrabber*debug_profile*' } | "
                     "ForEach-Object { $p = Get-Process -Id $_.ProcessId -ErrorAction SilentlyContinue; if ($p) { $p.CloseMainWindow() } }"],
                    timeout=10, creationflags=subprocess.CREATE_NO_WINDOW)
            except Exception:
                pass
        if self.ai_proc:
            try:
                self.ai_proc.terminate()
            except Exception:
                pass
            try:
                self.ai_proc.kill()
            except Exception:
                pass
        # 不再按进程名无差别 taskkill llama-server.exe（避免误杀外来进程）。
        # 本程序只终止自己拉起的 self.ai_proc，见上方 ai_proc.kill()。

        # 收掉 IP 池里的 xray 子进程，别留孤儿占端口
        try:
            import proxy_pool
            proxy_pool.reset_pool()
        except Exception:
            pass

    def _create_widgets(self):
        """创建界面控件（按照web-grabber布局）"""
        # 主容器
        main_container = ttk.Frame(self.root)
        main_container.pack(fill='both', expand=True, padx=8, pady=8)

        # 顶部设置区域（卡片式分组）
        top_frame = ttk.Frame(main_container, style='Card.TFrame')
        self.top_frame = top_frame
        top_frame.pack(fill='x', pady=(0, 3), ipadx=8, ipady=3)

        # 底部状态栏（先占住底部，页签再吃剩余空间，避免被挤出窗口）
        status_bar = ttk.Frame(main_container, style='Card.TFrame')
        status_bar.pack(side='bottom', fill='x', pady=(6, 0), ipady=4)

        # 底部内容区域（任务列表/日志/浏览器 三个页签）
        self.content_notebook = ttk.Notebook(main_container)
        self.content_notebook.pack(fill='both', expand=True)

        # 任务列表页签
        task_tab = ttk.Frame(self.content_notebook)
        self.content_notebook.add(task_tab, text='任务列表')

        # 运行日志页签
        log_tab = ttk.Frame(self.content_notebook)
        self.content_notebook.add(log_tab, text='运行日志')

        # 浏览器页签
        self.browser_frame = ttk.Frame(self.content_notebook)
        self.content_notebook.add(self.browser_frame, text='浏览器')
        self.browser_host = None
        self.browser_hwnd = None
        # 浏览器提示标签
        self.browser_hint = ttk.Label(self.browser_frame, style='Muted.TLabel',
                                      text='点「高级选项 ▾ → 启动调试浏览器」，浏览器会自动嵌入到这里',
                                      font=(UI_FONT, 12))
        self.browser_hint.pack(expand=True)

        # AI 对话页签（可直接与本地模型对话 + 自动记录每次 AI 调用）
        ai_tab = ttk.Frame(self.content_notebook)
        self.content_notebook.add(ai_tab, text='AI对话')
        ai_top = ttk.Frame(ai_tab)
        ai_top.pack(fill='x', pady=2, padx=4)
        ttk.Button(ai_top, text='清除', width=6, command=self._ai_clear_chat).pack(side='left')
        ttk.Label(ai_top, text='（蓝=发给模型，绿=模型回复，橙=工具执行；可直接提要求操作软件，如"抓取这个站"）', style='Muted.TLabel').pack(side='left', padx=8)
        self.ai_progress = ttk.Progressbar(ai_tab, mode='indeterminate')
        self.ai_progress.pack(side='top', fill='x', padx=4)
        self.ai_chat_text = tk.Text(ai_tab, wrap='word', font=('Consolas', 9))
        ai_scroll = ttk.Scrollbar(ai_tab, command=self.ai_chat_text.yview)
        self.ai_chat_text.configure(yscrollcommand=ai_scroll.set)
        self.ai_chat_text.tag_configure('ts', font=('Microsoft YaHei UI', 8), foreground='#999999')
        self.ai_chat_text.tag_configure('req_bubble', background='#e3f2fd', lmargin1=70, lmargin2=70, rmargin=10,
                                        spacing1=3, spacing3=3)
        self.ai_chat_text.tag_configure('resp_bubble', background='#e8f5e9', lmargin1=10, lmargin2=10, rmargin=70,
                                        spacing1=3, spacing3=3)
        self.ai_chat_text.tag_configure('tool', foreground='#b45309')
        self.ai_chat_text.tag_configure('req', foreground='#1a56db')
        self.ai_chat_text.tag_configure('resp', foreground='#0d7a3d')
        # 对话输入栏（放窗口底部，豆包式：输入框 + 下方按钮行）
        ai_input_frame = ttk.Frame(ai_tab)
        ai_input_frame.pack(side='bottom', fill='x', pady=3, padx=4)
        self.ai_chat_input = ttk.Entry(ai_input_frame)
        self.ai_chat_input.pack(side='top', fill='x')
        self.ai_chat_input.bind('<Return>', lambda e: self._ai_chat_send())
        self.ai_chat_input.bind('<Control-v>', lambda e: self._ai_on_ctrl_v(self.ai_chat_input))
        try:
            import windnd
            windnd.hook_dropfiles(self.ai_chat_input, func=self._ai_on_drop_file)
            windnd.hook_dropfiles(self.ai_chat_text, func=self._ai_on_drop_file)
        except Exception:
            pass
        ai_btn_row = ttk.Frame(ai_input_frame)
        ai_btn_row.pack(side='top', fill='x', pady=(3, 0))
        ttk.Button(ai_btn_row, text='截图给AI', width=8, command=self._ai_add_shot).pack(side='left', padx=(0, 4))
        ttk.Button(ai_btn_row, text='粘贴', width=6, command=self._ai_paste_shot).pack(side='left', padx=(0, 4))
        ttk.Button(ai_btn_row, text='选区', width=6, command=self._ai_region_shot).pack(side='left', padx=(0, 4))
        ttk.Button(ai_btn_row, text='清空', width=6, command=self._ai_clear_chat).pack(side='left', padx=(0, 4))
        ttk.Button(ai_btn_row, text='发送', width=6, command=self._ai_chat_send).pack(side='right')
        ttk.Button(ai_btn_row, text='停止', width=6, command=self._ai_stop_chat).pack(side='right', padx=(0, 4))
        # Text 最后 pack 吃剩余空间（先 pack 底栏，避免被 expand 挤到右下角）
        ai_scroll.pack(side='right', fill='y')
        self.ai_chat_text.pack(side='left', fill='both', expand=True)
        self._ai_chat_history = []
        self._ai_pending_image = None

        # ===== 顶部设置区域 =====
        # top_frame已经在上面定义了

        # ===== 顶部设置区（精简：2 行常用 + 工具栏 + 可折叠高级选项）=====

        # 行1：网址 + 主操作（开始抓取放最显眼位置）
        url_frame = ttk.Frame(top_frame)
        url_frame.pack(fill='x', pady=(0, 0))
        ttk.Label(url_frame, text='网址:', width=6).pack(side='left')
        self.url_var = tk.StringVar()
        self.url_combo = ttk.Combobox(url_frame, textvariable=self.url_var, height=5)
        self.url_combo.pack(side='left', fill='x', expand=True, padx=(0, 6))
        ttk.Button(url_frame, text='收藏', command=self._favorite_url, width=6).pack(side='left', padx=(0, 4))
        ttk.Button(url_frame, text='设置', command=self._open_settings, width=6).pack(side='left', padx=(0, 4))
        # 「高级选项」跟在「设置」后面（低频开关 + 功能入口都收进这个可展开面板）
        self.adv_toggle_btn = ttk.Button(url_frame, text='高级选项 ▾', command=self._toggle_advanced)
        self.adv_toggle_btn.pack(side='left', padx=(0, 8))
        self.start_btn = ttk.Button(url_frame, text='开始抓取', style='Accent.TButton', command=self._start_crawl)
        self.start_btn.pack(side='left')
        # v4.2.1：排队 + 队列管理。运行中「开始抓取」是禁用的，排队按钮始终可点
        self.enqueue_btn = ttk.Button(url_frame, text='排队+', width=6, command=self._enqueue_click)
        self.enqueue_btn.pack(side='left', padx=(4, 0))
        self.queue_btn = ttk.Button(url_frame, text='队列(0)', width=8, command=self._queue_window)
        self.queue_btn.pack(side='left', padx=(4, 0))
        # v4.2.14：整站要登录的站（vipzpt 这类）把浏览器登录态借给工具
        self.cookie_btn = ttk.Button(url_frame, text='Cookie', width=8, command=self._cookie_dialog)
        self.cookie_btn.pack(side='left', padx=(4, 0))
        self._load_url_history()


        # 运行控制行（暂停/停止/重试失败）：默认整行隐藏，开始抓取时自动出现，任务结束自动收起
        self.btn_frame = ttk.Frame(top_frame)
        btn_frame = self.btn_frame
        self._run_bar_visible = False
        self.pause_btn = ttk.Button(btn_frame, text='暂停', style='Row.TButton', command=self._toggle_pause, state='disabled')
        self.pause_btn.pack(side='left')
        self.stop_btn = ttk.Button(btn_frame, text='停止', style='Row.Danger.TButton', command=self._stop_crawl, state='disabled')
        self.stop_btn.pack(side='left', padx=4)
        self.retry_btn = ttk.Button(btn_frame, text='重试失败', style='Row.TButton', command=self._retry_failed, state='disabled')
        self.retry_btn.pack(side='left')

        # ===== 可折叠高级选项面板（默认收起：抓取参数 + 功能入口 + 低频配置都在这里）=====
        adv_frame = ttk.Frame(top_frame)
        self.adv_frame = adv_frame
        self._adv_packed = False

        # 面板第 1 排：抓取参数（原先挤在工具行右侧，现收进面板）
        opt_frame = ttk.Frame(adv_frame)
        self.opt_frame = opt_frame
        ttk.Label(opt_frame, text='抓取参数:', style='Muted.TLabel').pack(side='left', padx=(0, 8))
        ttk.Label(opt_frame, text='模式:').pack(side='left')
        self.grab_mode_var = tk.StringVar(value='单页')
        mode_combo = ttk.Combobox(opt_frame, textvariable=self.grab_mode_var, width=5,
                                  state='readonly', style='Row.TCombobox')
        mode_combo['values'] = ('单页', '全站')
        mode_combo.pack(side='left', padx=(2, 10))
        ttk.Label(opt_frame, text='范围:').pack(side='left')
        # 起始 / 终止 两个框（v3.1.13 起，原来是单个框填 "20" 或 "15-60"）
        self.post_range_start_var = tk.StringVar(value='1')
        ttk.Entry(opt_frame, textvariable=self.post_range_start_var, width=3,
                  style='Row.TEntry').pack(side='left', padx=(2, 1))
        ttk.Label(opt_frame, text='-', style='Muted.TLabel').pack(side='left')
        self.post_range_end_var = tk.StringVar(value='20')
        ttk.Entry(opt_frame, textvariable=self.post_range_end_var, width=4,
                  style='Row.TEntry').pack(side='left', padx=(1, 10))
        # ===== v4.0.0：翻页拆成两个独立开关（原来是「页码」+「自动翻页抓全部」，谁也说不清管哪层）=====
        #   网页翻页 = 列表页第 2、3… 页（收更多帖子）      —— 参数在高级选项「网页翻页 第 N-M 页」
        #   帖子翻页 = 进帖后第 2、3… 页（抓全一整本相册）  —— 参数在高级选项「帖子翻页 最多 N 页」
        ttk.Label(opt_frame, text='翻页:').pack(side='left')
        self.web_page_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(opt_frame, text='网页(列表)', variable=self.web_page_var).pack(side='left', padx=(2, 0))
        self.post_page_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(opt_frame, text='帖子(帖内)', variable=self.post_page_var).pack(side='left', padx=(14, 10))
        ttk.Label(opt_frame, text='抓取:').pack(side='left')
        self.render_mode_var = tk.StringVar(value='直连模式')
        render_combo = ttk.Combobox(opt_frame, textvariable=self.render_mode_var, width=13,
                                    state='readonly', style='Row.TCombobox')
        render_combo['values'] = ('直连模式', '浏览器渲染', '浏览器模式(CDP)')
        render_combo.pack(side='left', padx=(2, 10))
        ttk.Label(opt_frame, text='浏览器:').pack(side='left')
        self.browser_choice_var = tk.StringVar(value='Chrome')
        browser_combo = ttk.Combobox(opt_frame, textvariable=self.browser_choice_var, width=7,
                                     state='readonly', style='Row.TCombobox')
        browser_combo['values'] = ('Chrome', 'Edge')
        browser_combo.pack(side='left', padx=(2, 0))
        opt_frame.pack(fill='x', padx=(10, 10), pady=(2, 0))   # 面板第 1 排
        # 「独立窗口 / 启动调试浏览器 / 切换浅色」也在本面板（见下方 E 行）
        # 保存目录在「设置」窗口里配置，主界面不再重复展示
        self.dir_var = tk.StringVar(value=os.path.join(os.getcwd(), 'downloads'))

        def _dir_display(*_args):
            d = self.dir_var.get().strip()
            if d and d not in getattr(self, '_dir_history', []):
                self._dir_remember(d)
        self.dir_var.trace_add('write', _dir_display)
        # 酒馆(SillyTavern)目录（可在设置里改，点「酒馆」用调试浏览器打开它）
        self.st_dir_var = tk.StringVar(value=self.cfg.get('sillytavern_dir') or r'L:\SillyTavern-1.11.5整合包\SillyTavern-1.11.5')

        # E 行：功能入口 + 浏览器工具（原先挤在工具行右侧，现统一收进这里）
        adv_e = ttk.Frame(adv_frame)
        adv_e.pack(fill='x', padx=(10, 10), pady=(10, 0))
        ttk.Label(adv_e, text='功能入口:', style='Muted.TLabel').pack(side='left', padx=(0, 6))
        # 按钮统一靠右排列、加大加粗（左边只留标题，看着不挤也更醒目）
        grp_tools = ttk.Frame(adv_e)
        grp_tools.pack(side='right')
        grp_entry = ttk.Frame(adv_e)
        grp_entry.pack(side='right', padx=(0, 24))
        for txt, cmd in (('AI对话', self._toggle_ai_float_window),
                         ('酒馆', self._open_sillytavern),
                         ('目录规则', self._open_layout_editor),
                         ('游戏修改', self._toggle_game_mod_window),
                         ('预约资料', self._open_appt_window),
                         ('自动填写', self._appt_fill)):
            ttk.Button(grp_entry, text=txt, style='Feature.TButton',
                       command=cmd).pack(side='left', padx=(0, 8))
        self.independent_btn = ttk.Button(grp_tools, text='独立窗口', style='Feature.TButton',
                                          command=self._open_independent_browser)
        self.independent_btn.pack(side='left', padx=(0, 8))
        self.browser_btn = ttk.Button(grp_tools, text='启动调试浏览器', style='Feature.TButton',
                                      command=self._ensure_debug_browser)
        self.browser_btn.pack(side='left', padx=(0, 8))
        self.theme_btn = ttk.Button(grp_tools, style='Feature.TButton',
                                    text='切换浅色' if self.theme_name == 'dark' else '切换深色',
                                    command=self._toggle_theme)
        self.theme_btn.pack(side='left')

        # 分组分隔线：上面是「常用入口」，下面才是抓取选项
        adv_sep1 = ttk.Separator(adv_frame, orient='horizontal')
        adv_sep1.pack(fill='x', padx=(10, 10), pady=(10, 0))
        # A 行：过滤与翻页
        adv_a = ttk.Frame(adv_frame)
        adv_a.pack(fill='x', padx=(10, 10), pady=(10, 0))
        self.smart_filter_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(adv_a, text='智能过滤', variable=self.smart_filter_var).pack(side='left')
        self.download_video_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(adv_a, text='下载视频', variable=self.download_video_var).pack(side='left', padx=(18, 0))
        self.incremental_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(adv_a, text='增量扫描', variable=self.incremental_var).pack(side='left', padx=(18, 0))
        self.force_rescan_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(adv_a, text='强制重扫', variable=self.force_rescan_var).pack(side='left', padx=(18, 0))

        # A2 行（v4.0.0）：两层翻页各管各的参数，界面上不再共用「页码 / 最多页」
        # 勾掉左边的开关，右边对应的参数框会自动置灰 —— 一眼看出谁管谁
        adv_a2 = ttk.Frame(adv_frame)
        adv_a2.pack(fill='x', padx=(10, 10), pady=(8, 0))
        self._web_page_widgets = []
        self._post_page_widgets = []
        ttk.Label(adv_a2, text='网页翻页', style='Strong.TLabel').pack(side='left')
        ttk.Label(adv_a2, text='第', style='Muted.TLabel').pack(side='left', padx=(6, 0))
        self.page_range_start_var = tk.StringVar(value='1')
        _w1 = ttk.Entry(adv_a2, textvariable=self.page_range_start_var, width=3, style='Row.TEntry')
        _w1.pack(side='left', padx=(2, 1))
        ttk.Label(adv_a2, text='-', style='Muted.TLabel').pack(side='left')
        self.page_range_end_var = tk.StringVar(value='')   # 留空 = 翻到没有下一页
        _w2 = ttk.Entry(adv_a2, textvariable=self.page_range_end_var, width=3, style='Row.TEntry')
        _w2.pack(side='left', padx=(1, 2))
        ttk.Label(adv_a2, text='页（止空=到底）', style='Muted.TLabel').pack(side='left')
        self._web_page_widgets += [_w1, _w2]
        ttk.Separator(adv_a2, orient='vertical').pack(side='left', fill='y', padx=14)
        ttk.Label(adv_a2, text='帖子翻页', style='Strong.TLabel').pack(side='left')
        ttk.Label(adv_a2, text='最多', style='Muted.TLabel').pack(side='left', padx=(6, 0))
        self.post_page_max_var = tk.IntVar(value=0)
        # 0 = 按站点分页器的真实页数翻；填正数就是硬上限
        _w3 = ttk.Spinbox(adv_a2, from_=0, to=9999, textvariable=self.post_page_max_var, width=5)
        _w3.pack(side='left', padx=(2, 2))
        ttk.Label(adv_a2, text='页（0=按站点实际页数）', style='Muted.TLabel').pack(side='left')
        self._post_page_widgets.append(_w3)

        def _sync_page_state(*_a):
            try:
                _sw = 'normal' if self.web_page_var.get() else 'disabled'
                _sp = 'normal' if self.post_page_var.get() else 'disabled'
                for _x in self._web_page_widgets:
                    _x.configure(state=_sw)
                for _x in self._post_page_widgets:
                    _x.configure(state=_sp)
            except Exception:
                pass
        self.web_page_var.trace_add('write', _sync_page_state)
        self.post_page_var.trace_add('write', _sync_page_state)
        _sync_page_state()
        # B 行：AI 选项（开关一排）
        adv_b = ttk.Frame(adv_frame)
        adv_b.pack(fill='x', padx=(10, 10), pady=(10, 0))
        self.ai_filter_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(adv_b, text='启用AI过滤', variable=self.ai_filter_var).pack(side='left')
        self.ai_prompt_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(adv_b, text='AI生成提示词', variable=self.ai_prompt_var).pack(side='left', padx=(18, 0))
        self.ai_auto_stop_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(adv_b, text='抓取完自动停止', variable=self.ai_auto_stop_var).pack(side='left', padx=(18, 0))
        self.ai_prescreen_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(adv_b, text='下载前AI预筛', variable=self.ai_prescreen_var).pack(side='left', padx=(18, 0))

        # B2 行：AI 模型与服务（单独一排，别挤在开关后面）
        adv_b2 = ttk.Frame(adv_frame)
        adv_b2.pack(fill='x', padx=(10, 10), pady=(10, 0))
        ttk.Label(adv_b2, text='模型:').pack(side='left', padx=(24, 4))
        # v3.1.19：模型目录可切换——选哪个目录，下拉就列哪个目录里的模型
        self.ai_model_dir_var = tk.StringVar(value=self.cfg.get('ai_model_dir') or r'L:\ComfyUI\ComfyUI\models\LLM')
        ttk.Button(adv_b2, text='目录', width=4, command=self._browse_ai_model_dir).pack(side='left', padx=(0, 4))
        self.ai_preset_var = tk.StringVar(value='内置4B（无审查·6G显存）')
        self.ai_preset_combo = ttk.Combobox(adv_b2, textvariable=self.ai_preset_var, width=62, state='readonly')
        self.ai_preset_combo['values'] = list(AI_MODEL_PRESETS.keys())
        self.ai_preset_combo.pack(side='left', padx=(0, 10))
        self.ai_preset_combo.bind('<<ComboboxSelected>>', lambda e: self._ai_on_model_pick())
        self._ai_refresh_model_combo()
        self.ai_toggle_btn = ttk.Button(adv_b2, text='启动AI服务', command=self._ai_toggle_server, width=12)
        self.ai_toggle_btn.pack(side='left', padx=(0, 12))
        self.ai_status_var = tk.StringVar(value=self._ai_state)
        # AI 服务状态灯：绿=运行中 黄=启动中 红=异常 灰=已停止
        self.ai_status_light = tk.Canvas(adv_b2, width=16, height=16,
                                         highlightthickness=0, bg=self.palette['surface'])
        self.ai_status_light.pack(side='left', padx=(4, 6))
        self._ai_light_ball = self.ai_status_light.create_oval(2, 2, 14, 14,
                                                                fill='#9e9e9e', outline='#555555')
        ttk.Label(adv_b2, textvariable=self.ai_status_var, style='Muted.TLabel').pack(side='left')
        # C 行：格式转换与性能
        adv_c = ttk.Frame(adv_frame)
        adv_c.pack(fill='x', padx=(10, 10), pady=(10, 0))
        # 抓取原图（v3.1.52）：页面只给缩略图时改猜同目录原图地址（0001_600x0.webp → 0001.jpg）。
        # 猜不到就跳过这张，**不再回退下载缩略图**（20~40KB 的小图留着没意义）。
        self.orig_img_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(adv_c, text='只存原图(跳过缩略图)', variable=self.orig_img_var).pack(side='left')
        self.convert_webp_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(adv_c, text='WEBP转JPG', variable=self.convert_webp_var).pack(side='left', padx=(18, 0))
        self.convert_avif_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(adv_c, text='AVIF转JPG', variable=self.convert_avif_var).pack(side='left', padx=(18, 0))
        ttk.Label(adv_c, text='JPG品质(1-100):').pack(side='left', padx=(20, 4))
        self.jpg_quality_var = tk.IntVar(value=90)
        ttk.Spinbox(adv_c, from_=1, to=100, textvariable=self.jpg_quality_var, width=4).pack(side='left')
        ttk.Label(adv_c, text='最小图(KB):').pack(side='left', padx=(18, 4))
        self.min_size_var = tk.IntVar(value=0)
        ttk.Spinbox(adv_c, from_=0, to=10000, textvariable=self.min_size_var, width=5).pack(side='left')
        # v3.1.39：按内容哈希去重（跨相册、跨次运行都认）
        self.dedup_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(adv_c, text='相同内容只留一份', variable=self.dedup_var).pack(side='left', padx=(14, 0))
        # v3.1.53：默认线程从 8 降到 4 —— 8 线程无间隔会让图片 CDN 打到每秒几十个请求，
        # 家用 IP 几分钟就被站点整站 403。配合 http_get 里的按主机限速，4 线程已够快。
        ttk.Label(adv_c, text='线程:').pack(side='left', padx=(18, 4))
        self.threads_var = tk.IntVar(value=4)
        ttk.Spinbox(adv_c, from_=1, to=16, textvariable=self.threads_var, width=4).pack(side='left')
        ttk.Label(adv_c, text='(越高越易封IP)', style='Muted.TLabel').pack(side='left', padx=(4, 0))
        # v3.1.53：请求间隔（站点页面）。图片 CDN 自动按 1/6 取，避免一屏图刷太快被封。
        ttk.Label(adv_c, text='间隔:').pack(side='left', padx=(14, 4))
        self.req_gap_var = tk.DoubleVar(value=1.2)
        _gap_sp = ttk.Spinbox(adv_c, from_=0.1, to=5.0, increment=0.1,
                              textvariable=self.req_gap_var, width=5,
                              command=lambda: set_rate_gap(self.req_gap_var.get()))
        _gap_sp.pack(side='left')
        _gap_sp.bind('<FocusOut>', lambda e: set_rate_gap(self.req_gap_var.get()))
        ttk.Label(adv_c, text='秒/页', style='Muted.TLabel').pack(side='left', padx=(4, 0))
        ttk.Label(adv_c, text='超时:').pack(side='left', padx=(18, 4))
        self.timeout_var = tk.IntVar(value=15)
        ttk.Spinbox(adv_c, from_=5, to=60, textvariable=self.timeout_var, width=4).pack(side='left')
        # 分组分隔线：上面是抓取选项，下面是浏览器模式
        adv_sep2 = ttk.Separator(adv_frame, orient='horizontal')
        adv_sep2.pack(fill='x', padx=(10, 10), pady=(10, 0))
        # D 行：浏览器与保存路径
        adv_d = ttk.Frame(adv_frame)
        adv_d.pack(fill='x', padx=(10, 10), pady=(10, 0))
        self.browser_mode_var = tk.BooleanVar(value=False)
        def _on_browser_mode_change():
            if self.browser_mode_var.get():
                self.render_mode_var.set('浏览器模式(CDP)')
            else:
                self.render_mode_var.set('直连模式')
        ttk.Checkbutton(adv_d, text='浏览器模式', variable=self.browser_mode_var, command=_on_browser_mode_change).pack(side='left')
        ttk.Label(adv_d, text='（勾选后自动切到CDP抓取）', style='Muted.TLabel').pack(side='left', padx=(8, 0))

        # ===== E 行：过滤黑名单（把图拖进来 → 相同内容一律不下载）v3.1.40 =====
        adv_e = ttk.Frame(adv_frame)
        adv_e.pack(fill='x', padx=(10, 10), pady=(8, 0))
        ttk.Label(adv_e, text='过滤黑名单:').pack(side='left')
        self._bl_drop = tk.Label(adv_e, text='  把不想再抓的图 / 图片链接拖到这里  ',
                                 relief='groove', bd=1, padx=6, pady=3,
                                 foreground='#c0392b' if self.dnd_ok else '#888888')
        self._bl_drop.pack(side='left', padx=(6, 8))
        ttk.Button(adv_e, text='选择文件…', width=10,
                   command=self._bl_pick_files).pack(side='left')
        ttk.Button(adv_e, text='移除选中', width=9,
                   command=self._bl_remove_selected).pack(side='left', padx=(8, 0))
        ttk.Button(adv_e, text='清空', width=6,
                   command=self._bl_clear_all).pack(side='left', padx=(6, 0))
        self._bl_info = ttk.Label(adv_e, text='（未设置）', style='Muted.TLabel')
        self._bl_info.pack(side='left', padx=(10, 0))
        self._bl_listbox = None
        if self.dnd_ok:
            for w in (self._bl_drop,):
                w.drop_target_register('DND_Files')
                w.dnd_bind('<<Drop>>', self._bl_on_drop)
        self._bl_refresh()

        # AI 模型/服务路径变量（控件在设置窗口）
        self.ai_model_var = tk.StringVar()
        self.ai_mmproj_var = tk.StringVar()
        self.ai_server_var = tk.StringVar(value=AI_SERVER_DEFAULT)
        self.ai_port_var = tk.IntVar(value=AI_DEFAULT_PORT)
        # AI 对话上下文条数（设置窗口）
        self.ai_chat_ctx_var = tk.IntVar(value=12)
        # AI 接入方式：local（内置本地）/ ollama / api（云端API）
        self.ai_mode_var = tk.StringVar(value='local')
        self.ai_provider_var = tk.StringVar(value='自定义')
        self.ai_api_base_var = tk.StringVar(value='')
        self.ai_provider_var = tk.StringVar(value='自定义')
        self.ai_api_key_var = tk.StringVar(value='')
        self.ai_api_model_var = tk.StringVar(value='')
        self.ai_api_vlm_var = tk.StringVar(value='')
        # API 高级项（模型列表、开关、参数）
        self._ai_api_models = []
        self.ai_api_no_thinking_var = tk.BooleanVar(value=False)
        self.ai_api_adv_var = tk.BooleanVar(value=False)
        self.ai_api_temperature_var = tk.DoubleVar(value=0.3)
        self.ai_api_max_tokens_var = tk.IntVar(value=1024)

        # ===== 任务列表区域 =====
        task_frame = ttk.Frame(task_tab)
        task_frame.pack(fill='both', expand=True, padx=5, pady=5)

        # 任务列表表格
        tree_frame = ttk.Frame(task_frame)
        tree_frame.pack(fill='both', expand=True)
        # v4.0.7：进度拆成「图片进度 / 视频进度」两列（隐藏列 save_dir/url 仍在最后）
        # v4.2.20：末尾加「添加时间」列（前面 8 个索引不变，_update_task 不用改）
        cols = ('no', 'title', 'progress', 'video_progress', 'speed', 'status',
                'save_dir', 'url', 'added')
        self.task_tree = ttk.Treeview(tree_frame, columns=cols, show='headings', height=6)
        self.task_tree.heading('no', text='序号')
        # 序号列点击排序
        self._no_sort_state = 0  # 0=默认, 1=升序, 2=降序
        def sort_by_no():
            items = [(self.task_tree.set(item, 'no'), item) for item in self.task_tree.get_children('')]
            if self._no_sort_state == 0:
                # 升序
                items.sort(key=lambda x: int(x[0]) if x[0].isdigit() else 0)
                self._no_sort_state = 1
            elif self._no_sort_state == 1:
                # 降序
                items.sort(key=lambda x: int(x[0]) if x[0].isdigit() else 0, reverse=True)
                self._no_sort_state = 2
            else:
                # 恢复默认
                self._no_sort_state = 0
            for idx, (_, item) in enumerate(items):
                self.task_tree.move(item, '', idx)
        self.task_tree.heading('no', command=sort_by_no)
        self.task_tree.heading('title', text='帖子标题')
        self.task_tree.heading('progress', text='图片进度')
        self.task_tree.heading('video_progress', text='视频进度')
        self.task_tree.heading('speed', text='速度')
        self.task_tree.heading('status', text='状态')
        # 状态列点击排序
        self._sort_state = 0  # 0=默认, 1=未完成在前, 2=完成在前
        def sort_by_status():
            items = [(self.task_tree.set(item, 'status'), item) for item in self.task_tree.get_children('')]
            if self._sort_state == 0:
                # 未完成在前
                order = {'等待': 0, '抓取中': 1, '下载中': 2, '部分失败': 3, '失败': 4, '完成': 5}
                items.sort(key=lambda x: order.get(x[0], 99))
                self._sort_state = 1
            elif self._sort_state == 1:
                # 完成在前
                order = {'完成': 0, '部分失败': 1, '失败': 2, '下载中': 3, '抓取中': 4, '等待': 5}
                items.sort(key=lambda x: order.get(x[0], 99))
                self._sort_state = 2
            else:
                # 恢复默认（按序号）
                items.sort(key=lambda x: int(self.task_tree.set(x[1], 'no')) if self.task_tree.set(x[1], 'no').isdigit() else 0)
                self._sort_state = 0
            for idx, (_, item) in enumerate(items):
                self.task_tree.move(item, '', idx)
        self.task_tree.heading('status', command=sort_by_status)

        # v4.2.20：添加时间列（点一次早→晚，再点晚→早，第三次回默认）
        self.task_tree.heading('added', text='添加时间')
        self._added_sort_state = 0

        def _added_sec(s):
            try:
                hh, mm, ss = str(s or '').split(':')
                return int(hh) * 3600 + int(mm) * 60 + int(ss)
            except Exception:
                return 0

        def sort_by_added():
            items = [(self.task_tree.set(it, 'added'), it)
                     for it in self.task_tree.get_children('')]
            if self._added_sort_state == 0:
                items.sort(key=lambda x: _added_sec(x[0]))
                self._added_sort_state = 1
            elif self._added_sort_state == 1:
                items.sort(key=lambda x: _added_sec(x[0]), reverse=True)
                self._added_sort_state = 2
            else:
                def _no(it):
                    v = self.task_tree.set(it, 'no')
                    return int(v) if str(v).isdigit() else 0
                items.sort(key=lambda x: _no(x[1]))
                self._added_sort_state = 0
            for idx, (_, it) in enumerate(items):
                self.task_tree.move(it, '', idx)

        self.task_tree.heading('added', command=sort_by_added)
        self.task_tree.column('no', width=35, anchor='center')
        self.task_tree.column('title', width=430, anchor='w')
        self.task_tree.column('progress', width=72, anchor='center')
        self.task_tree.column('video_progress', width=72, anchor='center')
        self.task_tree.column('speed', width=70, anchor='center')
        self.task_tree.column('status', width=70, anchor='center')
        self.task_tree.column('added', width=72, anchor='center')
        self.task_tree.heading('save_dir', text='保存目录')
        self.task_tree.column('save_dir', width=0, stretch=False)  # 隐藏列
        self.task_tree.heading('url', text='帖子URL')
        self.task_tree.column('url', width=0, stretch=False)  # 隐藏列
        task_scroll = ttk.Scrollbar(tree_frame, orient='vertical', command=self.task_tree.yview)
        self.task_tree.configure(yscrollcommand=task_scroll.set)
        self.task_tree.pack(side='left', fill='both', expand=True)
        task_scroll.pack(side='right', fill='y')

        # 任务列表右键菜单
        self.task_context_menu = tk.Menu(self.task_tree, tearoff=0)
        self.task_context_menu.add_command(label='打开帖子链接', command=self._open_selected_post)
        self.task_context_menu.add_command(label='复制帖子链接', command=self._copy_selected_post_url)
        self.task_context_menu.add_command(label='打开保存目录', command=self._open_save_dir)
        self.task_context_menu.add_separator()
        self.task_context_menu.add_command(label='重试此任务', command=self._retry_selected_task)
        self.task_tree.bind('<Button-3>', self._show_task_context_menu)

        # 底部翻页和统计信息
        bottom_frame = ttk.Frame(task_frame)
        bottom_frame.pack(fill='x', pady=(3, 0))

        # 左侧统计信息
        self.task_stat_var = tk.StringVar(value='共0个 | 成功0 | 失败0 | 等待0 | 下载中0 | 总速度: 0 KB/s')
        ttk.Label(bottom_frame, textvariable=self.task_stat_var).pack(side='left', padx=5)
        # 用时显示（改到底部状态栏，避免重复）
        self.timer_var = tk.StringVar(value='用时: 00:00')
        # 全局统计
        # 中间占位（让翻页控件往中间移动）
        ttk.Frame(bottom_frame, width=100).pack(side='right')

        # （已去掉分页控件，直接显示所有任务）

        # ===== 日志区域 =====
        log_frame = ttk.Frame(log_tab)
        log_frame.pack(fill='both', expand=True, padx=5, pady=5)
        self.log_text = tk.Text(log_frame, wrap='word', font=FONT_MONO)
        self.log_text.pack(side='left', fill='both', expand=True)
        log_scroll = ttk.Scrollbar(log_frame, command=self.log_text.yview)
        log_scroll.pack(side='right', fill='y')
        self.log_text.config(yscrollcommand=log_scroll.set)

        self.progress_var = tk.DoubleVar(value=0)
        self.stat_var = tk.StringVar(value='就绪')
        self.speed_var = tk.StringVar(value='')

        # ===== 底部状态栏 =====
        ttk.Label(status_bar, textvariable=self.stat_var, style='Muted.TLabel').pack(side='left', padx=(10, 0))
        ttk.Label(status_bar, textvariable=self.speed_var, style='Muted.TLabel').pack(side='right', padx=(0, 10))
        ttk.Label(status_bar, textvariable=self.timer_var, style='Muted.TLabel').pack(side='right', padx=(0, 14))
        # 构建完成后再统一上一次色（构建过程中新建的原生控件也跟上）
        self._apply_widget_theme()
        # 顶部已收成一行：抓取参数进了「高级选项」面板，运行控制行按需显隐，不再需要宽度自适应

    def _refresh_task_list(self):
        """刷新任务列表显示（直接显示所有任务）"""
        # 清空当前显示
        for item in self.task_tree.get_children():
            self.task_tree.delete(item)

        # 显示所有任务
        for task in self.all_tasks:
            _v = list(task)
            while len(_v) < 9:
                _v.append(time.strftime('%H:%M:%S'))
            self.task_tree.insert('', 'end', values=tuple(_v[:9]))

    def _show_task_context_menu(self, event):
        """显示任务列表右键菜单"""
        item = self.task_tree.identify_row(event.y)
        if item:
            self.task_tree.selection_set(item)
            self.task_context_menu.post(event.x_root, event.y_root)

    def _open_selected_post(self):
        """打开选中的帖子链接"""
        selected = self.task_tree.selection()
        if selected:
            values = self.task_tree.item(selected[0], 'values')
            # 优先从隐藏的url列（索引7）获取URL，如果没有则从第二列（索引1）获取
            url = ''
            if len(values) > 7 and values[7]:
                url = values[7]
            elif len(values) > 1 and values[1]:
                url = values[1]
            if url:
                import webbrowser
                webbrowser.open(url)

    def _copy_selected_post_url(self):
        """复制选中的帖子链接"""
        selected = self.task_tree.selection()
        if selected:
            values = self.task_tree.item(selected[0], 'values')
            # 优先从隐藏的url列（索引7）获取URL，如果没有则从第二列（索引1）获取
            url = ''
            if len(values) > 7 and values[7]:
                url = values[7]
            elif len(values) > 1 and values[1]:
                url = values[1]
            if url:
                self.clipboard_clear()
                self.clipboard_append(url)
                self._log('已复制帖子链接: %s' % url)

    def _post_dir(self, root, page_html, url, title, domain=''):
        """v4.2.8：保存目录三层 —— <站名>/<模特名>/<套图文件夹>

            小黄书xChina\\朱可儿\\私购流出 Vol.10934
            小黄书xChina\\八木芽子\\国模套图 战术套装

        用户定稿：四层太深太乱，压回三层；文件夹名沿用原来的命名方式，
        但去掉站名后缀与模特名前缀（这两样已经各自占了一层）。
        取不到模特名时用「未识别模特」占位，保持层级不破坏结构（也好一眼看出来）。
        """
        import re as _re
        parts = None
        try:
            if _site_rules is not None:
                parts = _site_rules.save_subpath(page_html or '', url or '', title or '')
        except Exception as _e:
            try:
                self._log('  目录规则解析失败（回落域名/标题）: %s' % str(_e)[:90])
            except Exception:
                pass
        if not parts:
            parts = [domain or 'unknown', '未识别模特', title or 'untitled']
        parts = [p for p in parts if str(p or '').strip()]
        out = []
        for i, p in enumerate(parts):
            try:
                out.append(_site_rules.safe_dirname(p, fallback='未命名',
                                                    limit=60 if i < 2 else 80))
            except Exception:
                out.append((_re.sub(r'[\\/:*?"<>|]+', '_', str(p or ''))[:80] or '未命名'))
        # v4.1.6：模特层归并——同一个人不同写法（`心上可` / `心上可Flora`）钉到同一目录，
        # 否则同一个模特会在站点目录下并排长两个文件夹，图被拆成两半。
        # v4.2.3：xchina 改成按「模特 ID」认人（同一人所有套图都挂同一个 /model/<id>），
        # 标题显示名怎么变（朱可儿Flora / 心上可Flora / Barbie可儿）都落同一个目录。
        # v4.2.17：站点配了目录模板、且模板里没有 {model} 时，第二层已经不是模特了，
        # 再拿它去「模特归并」会把日期/组号当人名改掉，必须跳过。
        _do_model_merge = True
        try:
            if _site_rules is not None:
                _tpl = _site_rules.layout_template(url or '')
                if _tpl and '{model}' not in _tpl:
                    _do_model_merge = False
                # v4.2.20：默认结构只有两层（站名/套图，如亚色图库、e-hentai）时，
                # 第二层是套图名不是人名。就算模板里写了 {model}，也不能拿它做模特归并，
                # 否则「DDiDDi 軍裝寫真 卡其與迷彩」会被当成模特名改写/截断。
                if _do_model_merge:
                    _def = _site_rules._save_subpath_default(
                        page_html or '', url or '', title or '')
                    if len([x for x in (_def or []) if str(x or '').strip()]) < 3:
                        _do_model_merge = False
        except Exception:
            pass
        if len(out) >= 2 and _site_rules is not None and _do_model_merge:
            try:
                out[1] = _site_rules.resolve_model_dir(
                    root, out[0], out[1], log=self._log,
                    page_html=page_html or '', url=url or '')
            except Exception as _me:
                try:
                    self._log('  模特名归并失败（忽略）: %s' % str(_me)[:80])
                except Exception:
                    pass
        full = os.path.join(root, *out)
        # v4.2.19：模板层数不足 3（例如只要「站名/模特」两层）时，同一个模特的多套图
        # 会落进同一个目录，而文件名固定 img_001.jpg —— 后一套直接覆盖前一套。
        # 这里算一个套图前缀（283_），下载时拼成 283_img_001.jpg，互不踩。
        # 三层及以上的正常结构 → 前缀为空串，行为完全不变。
        try:
            _pfx = _site_rules.flat_name_prefix(url or '', out, page_html or '', title or '')
            if _pfx:
                self._dir_name_prefix[os.path.normcase(os.path.abspath(full))] = _pfx
                self._log('  目录只有 %d 层，图片名加套图前缀避免覆盖: %simg_001.jpg'
                          % (len(out), _pfx))
        except Exception:
            pass
        return full

    def _get_progress_file(self, save_dir):
        """进度文件放在软件数据目录（保存目录外），清空保存目录不影响断点续传"""
        import os
        import hashlib
        base = os.path.join(os.environ.get('LOCALAPPDATA', os.path.expanduser('~')),
                            'WebGrabber', 'progress')
        try:
            os.makedirs(base, exist_ok=True)
        except Exception:
            base = save_dir
        key = hashlib.md5((save_dir or 'default').encode('utf-8')).hexdigest()[:12]
        return os.path.join(base, 'progress_%s.json' % key)

    # v3.1.49：进度库格式版本。之前「抓一半也算完成」，再加上垃圾链接被当成帖子，
    # 库里的记录已经不可信；旧格式一律视为过期，让下一轮全量重扫一次。
    PROGRESS_SCHEMA = 2

    def _load_progress(self, save_dir):
        """加载抓取进度，返回已完成的帖子URL集合"""
        import os
        import json
        progress_file = self._get_progress_file(save_dir)
        if not os.path.exists(progress_file):
            return set()
        try:
            with open(progress_file, 'r', encoding='utf-8') as f:
                data = json.load(f)
            raw = list(data.get('completed_urls', []))
            if data.get('schema') != self.PROGRESS_SCHEMA:
                self._log('进度库为旧版（%d 条）：当时翻页中断也会记「完成」，不可信 → 本轮全量重扫'
                          % len(raw))
                return set()
            completed_urls = set(u for u in raw if self._is_post_url(u))
            dropped = len(raw) - len(completed_urls)
            if dropped:
                self._log('进度库已清理 %d 条非帖子记录（排序链接/聚合页/镜像页）' % dropped)
            self._log('加载进度: 已完成 %d 个帖子' % len(completed_urls))
            return completed_urls
        except Exception as e:
            self._log('加载进度失败: %s' % e)
            return set()

    def _save_progress(self, save_dir, completed_urls):
        """保存抓取进度"""
        import os
        import json
        import time
        progress_file = self._get_progress_file(save_dir)
        try:
            os.makedirs(save_dir, exist_ok=True)
            data = {
                'schema': self.PROGRESS_SCHEMA,
                'completed_urls': list(completed_urls),
                'total': len(completed_urls),
                'last_update': time.strftime('%Y-%m-%d %H:%M:%S')
            }
            with open(progress_file, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception as e:
            self._log('保存进度失败: %s' % e)

    def _count_album_files(self, post_dir):
        """数这套图在目录里真正落了多少张。

        v4.2.19：两层目录（站名/模特）时同一个模特的多套图共用一个目录，
        直接数目录会虚高（一套 8P 的组旁边躺着 100 张别人的图 → 判定「完整」），
        所以有套图前缀时只数带前缀的文件：283_img_001.jpg。
        """
        _EXT = ('.jpg', '.jpeg', '.png', '.webp', '.gif', '.bmp', '.avif',
                '.mp4', '.webm', '.mov', '.m4v')
        try:
            names = os.listdir(post_dir)
        except Exception:
            return 0
        pfx = ''
        try:
            pfx = self._dir_name_prefix.get(
                os.path.normcase(os.path.abspath(post_dir)), '') or ''
        except Exception:
            pfx = ''
        if pfx:
            return len([n for n in names
                        if n.startswith(pfx) and n.lower().endswith(_EXT)])
        return len([n for n in names if n.lower().endswith(_EXT)])

    def _mark_post_completed(self, save_dir, post_url, completed_urls):
        """标记一个帖子为已完成，并保存进度"""
        completed_urls.add(post_url)
        # 每完成10个帖子保存一次进度，避免频繁IO
        if len(completed_urls) % 10 == 0:
            self._save_progress(save_dir, completed_urls)

    def _retry_selected_task(self):
        """重试选中的任务"""
        selected = self.task_tree.selection()
        if selected:
            values = self.task_tree.item(selected[0], 'values')
            if len(values) > 1 and values[1]:
                self._log('重试任务: %s' % values[1])

    def _update_task_stat(self):
        """更新任务统计信息"""
        # 直接从任务列表统计，不需要维护self.all_tasks
        total = 0
        success = 0
        fail = 0
        waiting = 0
        downloading = 0
        total_speed = 0.0
        for item in self.task_tree.get_children():
            vals = self.task_tree.item(item, 'values')
            if len(vals) > 5:
                total += 1
                status = vals[5]
                if status in ('完成', '成功'):
                    success += 1
                elif status in ('失败', '部分失败'):
                    fail += 1
                elif status == '等待':
                    waiting += 1
                elif '下载中' in status or '抓取中' in status:
                    downloading += 1
                    # 只计算当前正在下载的任务的速度
                    if len(vals) > 4 and vals[4]:
                        speed_str = str(vals[4])
                        try:
                            if 'KB/s' in speed_str:
                                speed_val = float(speed_str.replace('KB/s', '').strip())
                                total_speed += speed_val
                            elif 'MB/s' in speed_str:
                                speed_val = float(speed_str.replace('MB/s', '').strip())
                                total_speed += speed_val * 1024
                        except (ValueError, AttributeError):
                            pass
        # 格式化总速度
        if total_speed >= 1024:
            total_speed_str = '%.1f MB/s' % (total_speed / 1024)
        else:
            total_speed_str = '%.0f KB/s' % total_speed
        self.task_stat_var.set('共%d个 | 成功%d | 失败%d | 等待%d | 下载中%d | 总速度: %s' % (total, success, fail, waiting, downloading, total_speed_str))

    def _open_independent_browser(self):
        """独立窗口打开浏览器（用于登录/装插件；不嵌入软件窗口）"""
        import subprocess

        # 先清理残留进程并等端口释放，确保9222端口能正常监听
        self._kill_stale_debug_browser()
        self._wait_debug_port_free()

        user_data_dir = self._debug_profile_dir()
        os.makedirs(user_data_dir, exist_ok=True)
        self._prepare_debug_profile(user_data_dir)

        browser_path, browser_name = self._find_browser_exe()
        if not browser_path:
            self._log('未找到 Chrome 或 Edge 浏览器')
            return

        try:
            subprocess.Popen([
                browser_path,
                '--remote-debugging-port=9222',
                '--remote-allow-origins=*',
                '--no-first-run',
                '--no-default-browser-check',
                '--disable-session-crashed-bubble',
                '--disable-features=InfiniteSessionRestore',
                '--disable-gpu',
                '--disable-gpu-compositing',
                '--disable-backgrounding-occluded-windows',
                '--disable-renderer-backgrounding',
                '--user-data-dir=' + user_data_dir,
            ], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            # 独立窗口是给用户自己操作（登录/装插件）的，不代表软件内的调试浏览器，
            # 清掉 PID 以免之后「启动调试浏览器」拿它来嵌入
            self._debug_browser_pid = None
            self._log('已独立窗口启动 %s（9222端口），可登录/装插件' % browser_name)
        except Exception as e:
            self._log('独立窗口启动浏览器失败: %s' % e)

    def _open_appt_window(self):
        """预约资料库窗口：姓名/身份证/手机/地址/数量，保存后供「自动填写」使用"""
        import tkinter.ttk as _ttk
        import tkinter.messagebox as _mb
        if getattr(self, 'appt_win', None) is not None and self.appt_win.winfo_exists():
            self.appt_win.lift()
            self.appt_win.focus_set()
            return
        win = tk.Toplevel(self.root)
        self.appt_win = win
        win.title('预约资料库')
        win.geometry('300x250+20+20')
        win.resizable(False, False)

        prof = dict(self.cfg.get('appt_profile') or {})
        fields = [
            ('name', '姓名', 18),
            ('idcard', '身份证号', 18),
            ('mobile', '手机号', 18),
            ('address', '地址', 22),
            ('count', '预约数量', 6),
        ]
        self.appt_vars = {}
        body = ttk.Frame(win)
        body.pack(fill='both', expand=True, padx=10, pady=8)
        for key, label, w in fields:
            row = ttk.Frame(body)
            row.pack(fill='x', pady=2)
            ttk.Label(row, text=label, width=8).pack(side='left')
            var = tk.StringVar(value=str(prof.get(key, '')))
            self.appt_vars[key] = var
            ttk.Entry(row, textvariable=var, width=w).pack(side='left', fill='x', expand=True)

        btns = ttk.Frame(win)
        btns.pack(fill='x', padx=10, pady=(0, 8))

        def _save():
            new = {k: v.get().strip() for k, v in self.appt_vars.items()}
            self.cfg['appt_profile'] = new
            save_config(self.cfg)
            self._log('预约资料已保存')
            _mb.showinfo('提示', '预约资料已保存', parent=win)

        def _fill_cur():
            _save()
            self._appt_fill()

        ttk.Button(btns, text='保存', width=6, command=_save).pack(side='left')
        ttk.Button(btns, text='保存并填写当前页', width=13, command=_fill_cur).pack(side='left', padx=4)
        ttk.Label(btns, text='（填写功能需浏览器模式已启动）', style='Muted.TLabel').pack(side='left')
        self._apply_widget_theme(win)

    def _appt_fill(self):
        """用预约资料自动填写当前浏览器页面的表单（工行/农行等预约页）"""
        prof = dict(self.cfg.get('appt_profile') or {})
        if not prof.get('name') or not prof.get('idcard'):
            import tkinter.messagebox as _mb
            _mb.showwarning('提示', '请先在「预约资料」里填好姓名和身份证号')
            return
        import json as _json
        P = {k: v for k, v in prof.items()}
        js = r'''(function(){
          var P=%(P)s;
          var filled=[];
          function setField(els, value, kws, tag){
            if(!value)return;
            for(var i=0;i<els.length;i++){
              var el=els[i];
              if(el.disabled||el.readOnly)continue;
              var ph=String(el.placeholder||'').toLowerCase();
              var nm=String(el.name||el.id||'').toLowerCase();
              var ok=false;
              for(var j=0;j<kws.length;j++){if(ph.indexOf(kws[j])>=0||nm.indexOf(kws[j])>=0){ok=true;break;}}
              if(!ok)continue;
              try{
                var proto=el.tagName==='TEXTAREA'?window.HTMLTextAreaElement.prototype:window.HTMLInputElement.prototype;
                var setter=Object.getOwnPropertyDescriptor(proto,'value').set;
                setter.call(el, value);
              }catch(e){el.value=value;}
              el.dispatchEvent(new Event('input',{bubbles:true}));
              el.dispatchEvent(new Event('change',{bubbles:true}));
              el.dispatchEvent(new Event('blur',{bubbles:true}));
              filled.push(tag+':'+(nm||ph));
              break;
            }
          }
          var els=Array.prototype.slice.call(document.querySelectorAll('input,textarea'));
          setField(els, P.name,    ['xingming','username','recvname','customer','姓名'], '姓名');
          setField(els, P.idcard,  ['idcard','idno','id_no','sfz','certno','certno','certificate','credential','身份证','证件','idnumber','id_number'], '身份证');
          setField(els, P.mobile,  ['mobile','mobilephone','phone','tel','contact','手机','电话','mobilephone'], '手机');
          setField(els, P.address, ['address','addr','detailaddr','recvaddr','收货','地址'], '地址');
          setField(els, P.count,   ['quantity','count','num','amount','数量'], '数量');
          return filled;
        })()''' % {'P': _json.dumps(P, ensure_ascii=False)}
        try:
            ok, text = self._ai_execute_js(js, timeout=8)
        except Exception as e:
            self._log('自动填写失败: %s' % e)
            return
        filled = []
        if ok and text.startswith('执行成功'):
            import json as _json2
            try:
                val = _json2.loads(text[len('执行成功: '):])
                if isinstance(val, list):
                    filled = val
            except Exception:
                pass
        self._log('自动填写完成，已填 %d 项: %s' % (len(filled), '、'.join(filled) if filled else '无'))
        if not filled:
            self._log('提示: 未匹配到可填字段，可能页面未打开或字段命名特殊，可开AI对话让AI帮填')

    def _favorite_url(self):
        """收藏当前网址"""
        url = self.url_var.get().strip()
        if not url:
            self._log('请先输入网址')
            return
        # 保存到收藏列表
        if 'favorites' not in self.cfg:
            self.cfg['favorites'] = []
        if url not in self.cfg['favorites']:
            self.cfg['favorites'].append(url)
            save_config(self.cfg)
            self._log('已收藏: %s' % url)
            # 更新下拉列表
            self._update_url_combo()
        else:
            self._log('该网址已收藏')

    def _update_url_combo(self):
        """更新网址下拉列表"""
        history = self.cfg.get('url_history', [])
        favorites = self.cfg.get('favorites', [])
        # 收藏的网址放在最前面，标记★
        all_urls = ['★ ' + u for u in favorites] + [u for u in history if u not in favorites]
        self.url_combo['values'] = all_urls

    def _toggle_maximize(self, event=None):
        """F11：切换最大化/还原（Windows 上 Tk 最大化后还原失灵的兜底）"""
        if self.root.state() == 'zoomed':
            self.root.state('normal')
            self.root.geometry('900x740')
        else:
            self.root.state('zoomed')
        return 'break'

    def _restore_window(self, event=None):
        """Esc：从最大化强制恢复原尺寸"""
        if self.root.state() == 'zoomed':
            self.root.state('normal')
            self.root.geometry('900x740')
        return 'break'

    def _browse_st_dir(self):
        """浏览酒馆(SillyTavern)目录"""
        cur = self.st_dir_var.get().strip()
        init = cur if cur and os.path.isdir(cur) else None
        directory = filedialog.askdirectory(title='选择酒馆(SillyTavern)目录', initialdir=init)
        if directory:
            self.st_dir_var.set(os.path.normpath(directory))
            self._save_settings()
            self._log('酒馆目录已设为: %s' % directory)

    def _open_st_dir(self, _event=None):
        """打开酒馆目录"""
        d = self.st_dir_var.get().strip()
        if not d:
            return
        if not os.path.isdir(d):
            try:
                os.makedirs(d, exist_ok=True)
            except Exception:
                return
        try:
            os.startfile(d)
        except Exception:
            pass

    def _browse_dir(self):
        """浏览保存目录（初始目录=当前值）"""
        cur = self.dir_var.get().strip()
        init = cur if cur and os.path.isdir(cur) else None
        directory = filedialog.askdirectory(title='选择保存目录', initialdir=init)
        if directory:
            self.dir_var.set(os.path.normpath(directory))
            self._save_settings()
            self._dir_refresh_combo()

    def _open_save_dir(self, _event=None):
        """打开保存目录：优先用任务列表里选中那条的目录，否则用全局保存目录（不存在则先创建）"""
        d = ''
        # 优先：任务列表里选中那一条的保存目录
        try:
            selected = self.task_tree.selection()
            if selected:
                vals = self.task_tree.item(selected[0], 'values')
                if len(vals) > 6 and str(vals[6]).strip():
                    d = str(vals[6]).strip()
        except Exception:
            pass
        if not d:
            d = self.dir_var.get().strip()
        if not d:
            return
        try:
            os.makedirs(d, exist_ok=True)
            os.startfile(d)
        except Exception as e:
            import tkinter.messagebox as _mb
            _mb.showwarning('提示', '无法打开目录：%s\n%s' % (d, e))

    def _open_screenshots_dir(self):
        """打开临时截图目录"""
        shot_dir = os.path.join(os.path.expanduser('~'), 'AppData', 'Local', 'WebGrabber', 'screenshots')
        try:
            os.makedirs(shot_dir, exist_ok=True)
            os.startfile(shot_dir)
        except Exception as e:
            self._log('打开截图目录失败: %s' % e)

    def _clear_screenshots_manual(self):
        """手动清理临时截图：全部清空（自动保留200张是防累积，手动按钮直接清空）"""
        shot_dir = os.path.join(os.path.expanduser('~'), 'AppData', 'Local', 'WebGrabber', 'screenshots')
        removed = 0
        if os.path.isdir(shot_dir):
            for f in os.listdir(shot_dir):
                if f.lower().endswith(('.jpg', '.jpeg', '.png')):
                    try:
                        os.remove(os.path.join(shot_dir, f))
                        removed += 1
                    except Exception:
                        pass
        if removed:
            self._log('已手动清理临时截图: 删除 %d 张' % removed)
        else:
            self._log('临时截图目录为空，无需清理')

    # ===== v4.2.17 站点目录规则（每个站单独定制储存结构）=====
    _LAYOUT_DEFAULT = {
        '_doc': ('站点目录规则。键 = 站点标识（mzitu / xchina / 4khd …）或域名；'
                 '值 = 路径模板，/ 或 \\ 分层，渲染后为空的层自动丢弃。'
                 '变量: {site}{model}{title}{date}{ymd}{year}{month}{day}'
                 '{photos}{photos_p}{id}{host}{site_key}。'
                 '删掉某站点的键 = 回默认三层（站名/模特/套图）。'
                 '_limits: 每套最多抓多少张，0 或省略 = 不限（如 {"_limits": {"yase": 0}}）。'),
        'mzitu': '{site}/{model}/{date} {photos_p} {id}',
    }

    # v4.2.18：预设方案（界面上点选，不用手写模板）
    _LAYOUT_PRESETS = [
        ('站名 / 模特 / 日期 张数 组号', '{site}/{model}/{date} {photos_p} {id}'),
        ('站名 / 模特 / 年份 / 日期 张数 组号', '{site}/{model}/{year}/{date} {photos_p} {id}'),
        ('站名 / 年份 / 日期 模特 张数 组号', '{site}/{year}/{date} {model} {photos_p} {id}'),
        ('站名 / 模特 / 组号 日期 张数', '{site}/{model}/{id} {date} {photos_p}'),
        ('站名 / 日期 张数 组号（不要模特层）', '{site}/{date} {photos_p} {id}'),
        # v4.2.19：两层。图片名自动带套图前缀（283_img_001.jpg），否则同模特多套互相覆盖
        ('站名 / 模特（两层，图片名带组号）', '{site}/{model}'),
        ('站名 / 模特 / 年份（两层+年份）', '{site}/{model}/{year}'),
    ]

    # 预览用的样例数据（真实一套，让用户看懂"最终会变成什么路径"）
    _LAYOUT_SAMPLES = {
        'mzitu': {'model': '文子oil', 'title': '2026-12-06 8P 283', 'date': '2026-12-06',
                  'ymd': '20261206', 'year': '2026', 'month': '12', 'day': '06',
                  'photos': '8', 'photos_p': '8P', 'id': '283', 'host': 'mzitu.click'},
        '_default': {'model': '朱可儿', 'title': '私购流出 Vol.10934', 'date': '2026-12-05',
                     'ymd': '20261205', 'year': '2026', 'month': '12', 'day': '05',
                     'photos': '42', 'photos_p': '42P', 'id': '10934', 'host': 'xchina01.com'},
    }

    def _layout_sample(self, key, site_name):
        base = dict(self._LAYOUT_SAMPLES.get(key) or self._LAYOUT_SAMPLES['_default'])
        base['site'] = site_name or '站名'
        base['site_key'] = key or ''
        return base

    def _layout_dialog(self):
        """站点目录规则：点选预设 / 自定义模板 / 实时预览落盘路径"""
        import json as _json
        if _site_rules is None:
            self._log('站点规则模块未加载，无法设置目录规则')
            return
        win = getattr(self, 'layout_win', None)
        if win is not None and win.winfo_exists():
            win.lift()
            win.focus_set()
            return

        win = tk.Toplevel(self.root)
        self.layout_win = win
        win.title('站点目录规则')
        win.geometry('800x820')
        win.transient(self.root)

        sites = [('%s  (%s)' % (disp, k), k)
                 for k, disp in sorted((_site_rules.SITE_DISPLAY or {}).items(),
                                       key=lambda x: x[1])]

        # --- 站点选择 ---
        top = ttk.LabelFrame(win, text='1. 选站点')
        top.pack(fill='x', padx=10, pady=(10, 6))
        row = ttk.Frame(top)
        row.pack(fill='x', padx=8, pady=6)
        ttk.Label(row, text='站点:').pack(side='left')
        # 默认落在 mzitu（用户当前要改的就是它），没有就取第一个
        _def_label = sites[0][0] if sites else ''
        for _label, _k in sites:
            if _k == 'mzitu':
                _def_label = _label
                break
        site_var = tk.StringVar(value=_def_label)
        site_cb = ttk.Combobox(row, textvariable=site_var, state='readonly', width=26,
                               values=[s[0] for s in sites])
        site_cb.pack(side='left', padx=(4, 12))
        cur_lbl = ttk.Label(row, text='', style='Muted.TLabel')
        cur_lbl.pack(side='left')

        # v4.2.20：每套最多抓多少张（写进配置的 _limits 段，抓取时读）
        row2 = ttk.Frame(top)
        row2.pack(fill='x', padx=8, pady=(0, 6))
        ttk.Label(row2, text='每套最多:').pack(side='left')
        cap_var = tk.StringVar(value='0')
        ttk.Entry(row2, textvariable=cap_var, width=6).pack(side='left', padx=(4, 4))
        ttk.Label(row2, text='张（0 = 不限，默认整套全抓；嫌某站一套太多才填数字截断）',
                  style='Muted.TLabel').pack(side='left')

        def cur_key():
            txt = site_var.get()
            for label, k in sites:
                if label == txt:
                    return k
            return ''

        # --- 预设 ---
        mid = ttk.LabelFrame(win, text='2. 选结构（点一下，下面立刻显示会存成什么样）')
        mid.pack(fill='x', padx=10, pady=6)
        pick = tk.StringVar(value='')
        custom_var = tk.StringVar(value='')

        def on_pick(*_a):
            v = pick.get()
            if v == '__custom__':
                custom_entry.state(['!disabled'])
                custom_entry.focus_set()
            else:
                custom_entry.state(['disabled'])
                custom_var.set(v)
            refresh_preview()

        for label, tpl in self._LAYOUT_PRESETS:
            rb = ttk.Radiobutton(mid, text=label, value=tpl, variable=pick, command=on_pick)
            rb.pack(anchor='w', padx=12, pady=1)
        crow = ttk.Frame(mid)
        crow.pack(fill='x', padx=12, pady=(4, 8))
        ttk.Radiobutton(crow, text='自定义:', value='__custom__', variable=pick,
                        command=on_pick).pack(side='left')
        custom_entry = ttk.Entry(crow, textvariable=custom_var, state='disabled')
        custom_entry.pack(side='left', fill='x', expand=True, padx=(6, 0))

        # --- 预览 ---
        pv = ttk.LabelFrame(win, text='3. 预览（拿真实一套试给你看）')
        pv.pack(fill='x', padx=10, pady=6)
        pv_txt = tk.StringVar(value='')
        _dark = getattr(self, 'theme_name', 'dark') == 'dark'
        tk.Label(pv, textvariable=pv_txt, justify='left', anchor='w',
                 font=('Consolas', 10),
                 bg='#1e1e1e' if _dark else '#f6f8fa',
                 fg='#7ee787' if _dark else '#0a6b2e',
                 padx=10, pady=8).pack(fill='x', padx=8, pady=8)

        def cur_tpl():
            v = pick.get()
            if v == '__custom__':
                return custom_var.get().strip()
            return v

        def _tpl_label(tpl):
            """把模板翻译成人话：匹配到预设就显示预设名，否则叫「自定义」"""
            if not tpl:
                return '默认（站名 / 模特 / 套图）'
            for label, t in self._LAYOUT_PRESETS:
                if t == tpl:
                    return label
            return '自定义'

        def refresh_preview(*_a):
            key = cur_key()
            disp = (_site_rules.SITE_DISPLAY or {}).get(key, key)
            tpl = cur_tpl()
            cur_lbl.config(text='当前: %s' % _tpl_label(_site_rules.layout_template('', key)))
            if not tpl:
                pv_txt.set('（还没选结构）')
                return
            layers = _site_rules.render_layout(tpl, self._layout_sample(key, disp))
            if not layers:
                pv_txt.set('模板无效，检查一下变量名')
                return
            # v4.2.19：层数不足 3 → 文件名会带套图前缀，预览也按真实来
            _sample = self._layout_sample(key, disp)
            _pfx = ''
            if len(layers) < 3:
                _pfx = (str(_sample.get('id') or '') or
                        str(_sample.get('ymd') or '') or '') + '_'
            pv_txt.set('会存成：\n\n' + os.sep.join(layers) +
                       '\n' + os.sep.join(layers + [_pfx + 'img_001.jpg']))

        custom_var.trace_add('write', lambda *_a: (pick.get() == '__custom__') and refresh_preview())

        # --- 变量说明 ---
        var_box = ttk.LabelFrame(win, text='能用哪些东西（写在花括号里）')
        var_box.pack(fill='x', padx=10, pady=6)
        tips = [
            ('{site}', '站名，如 颜值即正义'), ('{model}', '模特名，取不到就不建这层'),
            ('{title}', '套图名（默认算法给的）'), ('{date}', '2026-12-06'),
            ('{year}', '2026'), ('{month}', '12'), ('{day}', '06'),
            ('{photos}', '张数 8'), ('{photos_p}', '8P'), ('{id}', '组号 283'),
        ]
        grid = ttk.Frame(var_box)
        grid.pack(fill='x', padx=8, pady=6)
        for i, (k, v) in enumerate(tips):
            ttk.Label(grid, text=k, font=('Consolas', 9)).grid(
                row=i // 3, column=(i % 3) * 2, sticky='w', padx=(0, 2), pady=1)
            ttk.Label(grid, text=v, style='Muted.TLabel').grid(
                row=i // 3, column=(i % 3) * 2 + 1, sticky='w', padx=(0, 18), pady=1)

        # --- 底部按钮条：先占位（side=bottom），否则会被下面 expand 的列表挤出窗口 ---
        bar = ttk.Frame(win)
        bar.pack(side='bottom', fill='x', padx=10, pady=(0, 10))

        # --- 已配置列表 ---
        lst = ttk.LabelFrame(win, text='已经设过的站点')
        lst.pack(fill='both', expand=True, padx=10, pady=6)
        tv = ttk.Treeview(lst, columns=('site', 'tpl'), show='headings', height=3)
        tv.heading('site', text='站点')
        tv.heading('tpl', text='结构')
        tv.column('site', width=150, anchor='w')
        tv.column('tpl', width=520, anchor='w')
        tv.pack(fill='both', expand=True, padx=8, pady=(6, 0))

        def refresh_list():
            for it in tv.get_children():
                tv.delete(it)
            try:
                cfg = _site_rules.layout_config(reload=True)
            except Exception:
                cfg = {}
            for k, v in (cfg or {}).items():
                tv.insert('', 'end', values=(k, v))
            cur_lbl.config(text='当前: %s' %
                           _tpl_label(_site_rules.layout_template('', cur_key())))

        def on_site_change(*_a):
            key = cur_key()
            try:
                tpl = _site_rules.layout_template('', key)
            except Exception:
                tpl = ''
            if tpl:
                if any(t == tpl for _l, t in self._LAYOUT_PRESETS):
                    pick.set(tpl)
                    custom_entry.state(['disabled'])
                    custom_var.set(tpl)
                else:
                    pick.set('__custom__')
                    custom_entry.state(['!disabled'])
                    custom_var.set(tpl)
            else:
                pick.set(self._LAYOUT_PRESETS[0][1])
                custom_var.set(self._LAYOUT_PRESETS[0][1])
                custom_entry.state(['disabled'])
            try:
                cap_var.set(str(_site_rules.site_photo_cap(
                    key, _site_rules.site_cap_default(key)) or 0))
            except Exception:
                cap_var.set('0')
            refresh_preview()

        site_cb.bind('<<ComboboxSelected>>', on_site_change)

        # --- 按钮（容器已在上面占好位）---
        def do_save():
            key = cur_key()
            tpl = cur_tpl()
            if not key:
                self._log('没选站点')
                return
            if not tpl:
                self._log('结构是空的，选一个预设或填自定义')
                return
            try:
                p = _site_rules.LAYOUT_CONFIG_PATH
                d = {}
                if os.path.exists(p):
                    with open(p, 'r', encoding='utf-8-sig') as f:
                        d = _json.load(f) or {}
                if not isinstance(d, dict):
                    d = {}
                d.setdefault('_doc', self._LAYOUT_DEFAULT['_doc'])
                d[key] = tpl
                # 每套张数上限：0 = 不限，也要显式写进配置。
                # 以前 0 是「删掉这个键」，删完抓取时又回落站点默认（yase = 46），
                # 界面上写着「不限」实际还是 46 —— 用户就是被这个坑到的。
                try:
                    _cap = int(str(cap_var.get() or '0').strip() or 0)
                except Exception:
                    _cap = 0
                if _cap < 0:
                    _cap = 0
                _lim = d.get('_limits')
                if not isinstance(_lim, dict):
                    _lim = {}
                _lim[key] = _cap
                d['_limits'] = _lim
                tmp = p + '.tmp'
                with open(tmp, 'w', encoding='utf-8') as f:
                    _json.dump(d, f, ensure_ascii=False, indent=2)
                    f.write('\n')
                os.replace(tmp, p)
                _site_rules.layout_config(reload=True)
                layers = _site_rules.render_layout(
                    tpl, self._layout_sample(key, (_site_rules.SITE_DISPLAY or {}).get(key, key)))
                self._log('目录规则已保存 [%s]: %s' % (key, tpl))
                self._log('  每套最多: %s' % ('%d 张' % _cap if _cap > 0 else '不限'))
                if layers:
                    self._log('  下次抓取会存到: %s' % os.sep.join(layers))
                refresh_list()
                refresh_preview()
            except Exception as _e:
                self._log('保存失败: %s' % str(_e)[:140])

        def do_reset():
            key = cur_key()
            try:
                p = _site_rules.LAYOUT_CONFIG_PATH
                if os.path.exists(p):
                    with open(p, 'r', encoding='utf-8-sig') as f:
                        d = _json.load(f) or {}
                    if isinstance(d, dict) and key in d:
                        del d[key]
                        with open(p, 'w', encoding='utf-8') as f:
                            _json.dump(d, f, ensure_ascii=False, indent=2)
                            f.write('\n')
                _site_rules.layout_config(reload=True)
                self._log('已恢复默认 [%s]（站名/模特/套图 三层）' % key)
                refresh_list()
                on_site_change()
            except Exception as _e:
                self._log('恢复默认失败: %s' % str(_e)[:140])

        def do_open_file():
            try:
                p = _site_rules.LAYOUT_CONFIG_PATH
                if not os.path.exists(p):
                    with open(p, 'w', encoding='utf-8') as f:
                        _json.dump(self._LAYOUT_DEFAULT, f, ensure_ascii=False, indent=2)
                        f.write('\n')
                os.startfile(p)
            except Exception as _e:
                self._log('打开文件失败: %s' % str(_e)[:140])

        def do_del_selected():
            sel = tv.selection()
            if not sel:
                return
            k = tv.item(sel[0], 'values')[0]
            try:
                p = _site_rules.LAYOUT_CONFIG_PATH
                with open(p, 'r', encoding='utf-8-sig') as f:
                    d = _json.load(f) or {}
                if k in d:
                    del d[k]
                    with open(p, 'w', encoding='utf-8') as f:
                        _json.dump(d, f, ensure_ascii=False, indent=2)
                        f.write('\n')
                _site_rules.layout_config(reload=True)
                self._log('已删除规则: %s' % k)
                refresh_list()
            except Exception as _e:
                self._log('删除失败: %s' % str(_e)[:140])

        ttk.Button(bar, text='保存并生效', style='Accent.TButton',
                   command=do_save).pack(side='left')
        ttk.Button(bar, text='恢复默认', command=do_reset).pack(side='left', padx=(8, 0))
        ttk.Button(bar, text='删除选中', command=do_del_selected).pack(side='left', padx=(8, 0))
        ttk.Button(bar, text='打开配置文件', command=do_open_file).pack(side='right')
        ttk.Button(bar, text='关闭', command=win.destroy).pack(side='right', padx=(0, 8))

        on_site_change()
        refresh_list()

    def _open_layout_editor(self):
        """打开「站点目录规则」设置窗口（点选式，不用手写 JSON）"""
        try:
            self._layout_dialog()
        except Exception as _e:
            self._log('打开目录规则窗口失败: %s' % str(_e)[:140])

    def _open_settings(self):
        """打开设置窗口：保存目录/线程/超时/最小图 + AI 模型与服务配置"""
        if self.settings_win is not None and self.settings_win.winfo_exists():
            self.settings_win.lift()
            self.settings_win.focus_set()
            return
        win = tk.Toplevel(self.root)
        self.settings_win = win
        win.title('设置')
        win.geometry('780x580')
        win.resizable(False, False)
        win.transient(self.root)
        win.grab_set()
        win.protocol('WM_DELETE_WINDOW', self._close_settings)

        # ===== 常规 =====
        gen = ttk.LabelFrame(win, text='常规')
        gen.pack(fill='x', padx=8, pady=6)
        r1 = ttk.Frame(gen)
        r1.pack(fill='x', padx=6, pady=3)
        ttk.Label(r1, text='保存目录:').pack(side='left')
        # 下拉=历史目录（可手输），历史由 _dir_remember 维护、存 cfg['save_dirs']
        self.dir_combo = ttk.Combobox(r1, textvariable=self.dir_var, width=56)
        self.dir_combo.pack(side='left', padx=2)
        self.dir_combo.bind('<<ComboboxSelected>>', lambda e: self._on_dir_pick())
        ttk.Button(r1, text='浏览', width=5, command=self._browse_dir).pack(side='left')
        ttk.Button(r1, text='打开', width=5, command=self._open_save_dir).pack(side='left', padx=(4, 0))
        self._dir_refresh_combo()
        r2 = ttk.Frame(gen)
        r2.pack(fill='x', padx=6, pady=3)
        ttk.Label(r2, text='临时截图:').pack(side='left')
        shot_dir = os.path.join(os.path.expanduser('~'), 'AppData', 'Local', 'WebGrabber', 'screenshots')
        self.shot_dir_var = tk.StringVar(value=shot_dir)
        ttk.Entry(r2, textvariable=self.shot_dir_var, width=58, state='readonly').pack(side='left', padx=2)
        ttk.Button(r2, text='打开', width=5, command=self._open_screenshots_dir).pack(side='left')
        ttk.Button(r2, text='清理', width=6, command=self._clear_screenshots_manual).pack(side='left', padx=(4, 0))
        r2b = ttk.Frame(gen)
        r2b.pack(fill='x', padx=6, pady=3)
        ttk.Label(r2b, text='酒馆目录:').pack(side='left')
        ttk.Entry(r2b, textvariable=self.st_dir_var, width=44).pack(side='left', padx=2)
        ttk.Button(r2b, text='浏览', width=5, command=self._browse_st_dir).pack(side='left')
        ttk.Button(r2b, text='打开', width=5, command=self._open_st_dir).pack(side='left', padx=(4, 0))
        ttk.Label(r2b, text='（SillyTavern 的 server.js 所在目录）', style='Muted.TLabel').pack(side='left', padx=6)

        # ===== AI 模型与服务 =====
        ai = ttk.LabelFrame(win, text='AI 模型与服务（内置本地 / Ollama / 云端API 三选一）')
        ai.pack(fill='x', padx=8, pady=6)
        r3 = ttk.Frame(ai)
        r3.pack(fill='x', padx=6, pady=3)
        ttk.Label(r3, text='AI方式:').pack(side='left')
        ai_mode_combo = ttk.Combobox(r3, textvariable=self.ai_mode_var, width=16, state='readonly')
        ai_mode_combo['values'] = ('local', 'ollama', 'api')
        ai_mode_combo.pack(side='left', padx=2)
        ai_mode_combo.bind('<<ComboboxSelected>>', lambda e: self._ai_mode_changed())

        # 本地内置（llama-server）配置组
        self.ai_local_frame = ttk.Frame(ai)
        self.ai_local_frame.pack(fill='x', padx=6, pady=3)
        r4 = ttk.Frame(self.ai_local_frame)
        r4.pack(fill='x', pady=2)
        ttk.Label(r4, text='主模型:').pack(side='left')
        ttk.Entry(r4, textvariable=self.ai_model_var, width=60).pack(side='left', padx=2)
        ttk.Button(r4, text='浏览', width=5, command=lambda: self._browse_ai_file('ai_model_var')).pack(side='left')
        r5 = ttk.Frame(self.ai_local_frame)
        r5.pack(fill='x', pady=2)
        ttk.Label(r5, text='视觉模块:').pack(side='left')
        ttk.Entry(r5, textvariable=self.ai_mmproj_var, width=60).pack(side='left', padx=2)
        ttk.Button(r5, text='浏览', width=5, command=lambda: self._browse_ai_file('ai_mmproj_var')).pack(side='left')
        r6 = ttk.Frame(self.ai_local_frame)
        r6.pack(fill='x', pady=2)
        ttk.Label(r6, text='服务程序:').pack(side='left')
        ttk.Entry(r6, textvariable=self.ai_server_var, width=62).pack(side='left', padx=2)
        ttk.Button(r6, text='浏览', width=5, command=lambda: self._browse_ai_file('ai_server_var')).pack(side='left')

        # Ollama 配置组（模型名 + 端口）
        self.ai_ollama_frame = ttk.Frame(ai)
        self.ai_ollama_frame.pack(fill='x', padx=6, pady=3)
        r7 = ttk.Frame(self.ai_ollama_frame)
        r7.pack(fill='x', pady=2)
        ttk.Label(r7, text='模型名:').pack(side='left')
        ttk.Entry(r7, textvariable=self.ai_model_var, width=44).pack(side='left', padx=2)
        ttk.Label(r7, text='端口:').pack(side='left', padx=(12, 2))
        ttk.Spinbox(r7, from_=1024, to=65535, textvariable=self.ai_port_var, width=7).pack(side='left')
        ttk.Label(r7, text='(默认11434)').pack(side='left', padx=4)

        # 云端API 配置组（地址/Key/模型列表/开关）
        self.ai_api_frame = ttk.Frame(ai)
        self.ai_api_frame.pack(fill='x', padx=6, pady=3)
        r8 = ttk.Frame(self.ai_api_frame)
        r8.pack(fill='x', pady=2)
        ttk.Label(r8, text='服务商:').pack(side='left')
        self.ai_provider_btn = ttk.Button(r8, textvariable=self.ai_provider_var, width=16,
                                          command=self._ai_choose_provider)
        self.ai_provider_btn.pack(side='left', padx=2)
        ttk.Label(r8, text='API地址:').pack(side='left', padx=(10, 2))
        ttk.Entry(r8, textvariable=self.ai_api_base_var, width=36).pack(side='left', padx=2)
        r9 = ttk.Frame(self.ai_api_frame)
        r9.pack(fill='x', pady=2)
        ttk.Label(r9, text='API Key:').pack(side='left')
        self.ai_api_key_entry = ttk.Entry(r9, textvariable=self.ai_api_key_var, width=44, show='*')
        self.ai_api_key_entry.pack(side='left', padx=2)
        ttk.Button(r9, text='显示', width=4, command=self._ai_toggle_key_show).pack(side='left')
        r9b = ttk.Frame(self.ai_api_frame)
        r9b.pack(fill='x', pady=2)
        ttk.Checkbutton(r9b, text='关闭思维链', variable=self.ai_api_no_thinking_var).pack(side='left', padx=(0, 16))
        ttk.Checkbutton(r9b, text='启用高级参数', variable=self.ai_api_adv_var,
                        command=self._ai_adv_toggle).pack(side='left')
        # 高级参数行（默认隐藏）
        self.ai_adv_row = ttk.Frame(self.ai_api_frame)
        ttk.Label(self.ai_adv_row, text='温度:').pack(side='left')
        ttk.Spinbox(self.ai_adv_row, from_=0.0, to=2.0, increment=0.1,
                    textvariable=self.ai_api_temperature_var, width=5).pack(side='left', padx=2)
        ttk.Label(self.ai_adv_row, text='最大tokens:').pack(side='left', padx=(12, 2))
        ttk.Spinbox(self.ai_adv_row, from_=64, to=8192,
                    textvariable=self.ai_api_max_tokens_var, width=7).pack(side='left')
        # 模型选择：LLM（对话/分析）+ VLM（看图识别），自动从 API 拉取
        r10 = ttk.Frame(self.ai_api_frame)
        r10.pack(fill='x', pady=2)
        ttk.Label(r10, text='LLM模型:').pack(side='left')
        self.ai_model_combo = ttk.Combobox(r10, textvariable=self.ai_api_model_var, width=26)
        self.ai_model_combo.pack(side='left', padx=2)
        ttk.Label(r10, text='VLM模型:').pack(side='left', padx=(14, 2))
        self.ai_vlm_combo = ttk.Combobox(r10, textvariable=self.ai_api_vlm_var, width=26)
        self.ai_vlm_combo.pack(side='left', padx=2)
        r10b = ttk.Frame(self.ai_api_frame)
        r10b.pack(fill='x', pady=2)
        ttk.Button(r10b, text='获取模型', width=10, command=self._ai_fetch_models).pack(side='left')
        ttk.Button(r10b, text='手动添加', width=10, command=self._ai_add_model).pack(side='left', padx=(4, 0))
        ttk.Button(r10b, text='测试连接', width=10, command=self._ai_test_api).pack(side='left', padx=(4, 0))
        self.ai_fetch_status_var = tk.StringVar(value='')
        ttk.Label(r10b, textvariable=self.ai_fetch_status_var, foreground='#c00').pack(side='left', padx=6)
        self._refresh_api_models()
        if self.ai_api_adv_var.get():
            self.ai_adv_row.pack(fill='x', pady=2)

        # 公共：对话上下文
        r6b = ttk.Frame(ai)
        r6b.pack(fill='x', padx=6, pady=2)
        ttk.Label(r6b, text='端口:').pack(side='left')
        ttk.Spinbox(r6b, from_=1024, to=65535, textvariable=self.ai_port_var, width=7).pack(side='left', padx=2)
        ttk.Label(r6b, text='对话上下文(条):').pack(side='left', padx=(16, 2))
        ttk.Spinbox(r6b, from_=1, to=100, textvariable=self.ai_chat_ctx_var, width=6).pack(side='left')
        self._ai_mode_changed()

        # ===== 关于与更新 =====
        about = ttk.LabelFrame(win, text='关于与更新')
        about.pack(fill='x', padx=8, pady=6)
        r11 = ttk.Frame(about)
        r11.pack(fill='x', padx=6, pady=2)
        ttk.Label(r11, text='软件版本:').pack(side='left')
        ttk.Label(r11, text=APP_VERSION).pack(side='left', padx=2)
        ttk.Label(r11, text='    核心引擎(Scrapling):').pack(side='left')
        self.core_ver_var = tk.StringVar(value=self._get_scrapling_ver())
        ttk.Label(r11, textvariable=self.core_ver_var).pack(side='left', padx=2)
        ttk.Label(r11, text='    Python:').pack(side='left')
        ttk.Label(r11, text=sys.version.split()[0]).pack(side='left', padx=2)
        r12 = ttk.Frame(about)
        r12.pack(fill='x', padx=6, pady=2)
        ttk.Button(r12, text='检查更新', width=10, command=self._check_core_update).pack(side='left')
        self.core_update_status_var = tk.StringVar(value='')
        ttk.Label(r12, textvariable=self.core_update_status_var, style='Danger.TLabel').pack(side='left', padx=6)
        ttk.Label(r12, text='（检查核心引擎是否出新版，有则一键升级+重打包）', style='Muted.TLabel').pack(side='left', padx=6)
        # 新建的子窗口控件也要跟上主题
        self._apply_widget_theme(win)

    def _ai_provider_changed(self, e=None):
        """服务商预设：选中后自动填入 API 地址"""
        url = AI_PROVIDERS.get(self.ai_provider_var.get(), '')
        if url:
            self.ai_api_base_var.set(url)

    def _save_provider_state(self, name=None):
        """把当前 Key/LLM/VLM/模型列表 存入指定服务商配置（切走前调用）"""
        name = name or self.ai_provider_var.get()
        if not getattr(self, '_ai_providers_cfg', None):
            self._ai_providers_cfg = {}
        self._ai_providers_cfg[name] = {
            'key': self.ai_api_key_var.get().strip(),
            'llm': self.ai_api_model_var.get().strip(),
            'vlm': self.ai_api_vlm_var.get().strip(),
            'models': list(getattr(self, '_ai_api_models', [])),
        }

    def _load_provider_state(self, name):
        """切换服务商后加载其 Key/模型配置"""
        pcfg = getattr(self, '_ai_providers_cfg', {}).get(name) or {}
        self.ai_api_key_var.set(pcfg.get('key', ''))
        self.ai_api_model_var.set(pcfg.get('llm', ''))
        self.ai_api_vlm_var.set(pcfg.get('vlm', ''))
        self._ai_api_models = list(pcfg.get('models') or [])
        self._refresh_api_models()

    def _ai_choose_provider(self):
        """弹出服务商选择窗口：搜索+列表，选中自动填入API地址"""
        win = tk.Toplevel(self.settings_win)
        win.title('选择服务商')
        win.geometry('340x440')
        win.transient(self.settings_win)
        win.grab_set()
        win.resizable(False, False)
        search = ttk.Entry(win)
        search.pack(fill='x', padx=8, pady=(8, 4))
        search.insert(0, '搜索模型平台...')
        search.bind('<FocusIn>', lambda e: search.selection_range(0, 'end'))
        frame = ttk.Frame(win)
        frame.pack(fill='both', expand=True, padx=8, pady=4)
        lb = tk.Listbox(frame, font=('Microsoft YaHei UI', 10), activestyle='dotbox')
        sb = ttk.Scrollbar(frame, orient='vertical', command=lb.yview)
        lb.config(yscrollcommand=sb.set)
        lb.pack(side='left', fill='both', expand=True)
        sb.pack(side='right', fill='y')
        names = list(AI_PROVIDERS.keys())

        def refresh(_=None):
            kw = search.get().strip().lower()
            if kw == '搜索模型平台...':
                kw = ''
            lb.delete(0, 'end')
            for n in names:
                if not kw or kw in n.lower() or kw in AI_PROVIDERS[n].lower():
                    lb.insert('end', n)
            cur = self.ai_provider_var.get()
            if cur in names:
                try:
                    lb.selection_set(names.index(cur))
                    lb.see(names.index(cur))
                except Exception:
                    pass

        def pick(_=None):
            sel = lb.curselection()
            if not sel:
                return
            name = lb.get(sel[0])
            if name == self.ai_provider_var.get():
                win.destroy()
                return
            # 保存当前服务商配置 → 切换 → 加载新服务商配置
            self._save_provider_state()
            url = AI_PROVIDERS.get(name, '')
            self.ai_provider_var.set(name)
            if url:
                self.ai_api_base_var.set(url)
            self._load_provider_state(name)
            win.destroy()

        def fill(_=None):
            refresh()
            pick()

        refresh()
        search.bind('<KeyRelease>', refresh)
        lb.bind('<<ListboxSelect>>', fill)
        lb.bind('<Double-Button-1>', pick)
        win.bind('<Escape>', lambda e: win.destroy())
        win.bind('<Return>', fill)
        self._apply_widget_theme(win)

    def _ai_toggle_key_show(self):
        """API Key 显示/掩码切换"""
        e = self.ai_api_key_entry
        if e is not None:
            e.config(show='' if e.cget('show') == '*' else '*')

    def _ai_adv_toggle(self):
        """高级参数行展开/收起"""
        if self.ai_api_adv_var.get():
            self.ai_adv_row.pack(fill='x', pady=2)
        else:
            self.ai_adv_row.pack_forget()

    def _ai_fetch_models(self):
        """从 API 自动拉取可用模型列表（GET /models）"""
        base = self.ai_api_base_var.get().strip().rstrip('/')
        key = self.ai_api_key_var.get().strip()
        if not base or not key:
            messagebox.showwarning('获取模型', '请先填写 API地址 和 API Key', parent=self.settings_win)
            return
        # 规范化 /models 地址：去掉 /chat/completions 尾巴；保持 /v1 或 /paas/v4
        if base.endswith('/chat/completions'):
            base = base[:base.rfind('/chat/completions')]
        url = base + '/models'
        self.ai_fetch_status_var.set('获取中...')
        threading.Thread(target=self._ai_fetch_models_worker, args=(url, key), daemon=True).start()

    def _ai_fetch_models_worker(self, url, key):
        """后台线程：GET /models 拉模型列表"""
        import urllib.request
        import json as _json
        try:
            req = urllib.request.Request(url, headers={'Authorization': 'Bearer ' + key,
                                                       'User-Agent': 'Mozilla/5.0'})
            with urllib.request.urlopen(req, timeout=20) as r:
                d = _json.loads(r.read())
            ids = [str(x.get('id')) for x in d.get('data', []) if x.get('id')]
            ids = sorted(set(ids))
            if not ids:
                self.root.after(0, lambda: (self.ai_fetch_status_var.set(''),
                                            messagebox.showinfo('获取模型', '接口返回空模型列表',
                                                                parent=self.settings_win)))
                return
            cur = self.ai_api_model_var.get().strip()
            cur_v = self.ai_api_vlm_var.get().strip()
            if cur not in ids:
                self.ai_api_model_var.set(ids[0])
            if cur_v not in ids:
                # 优先挑带视觉关键词的模型作 VLM 默认，否则取 LLM 之后的第一个
                vis = [x for x in ids if any(k in x.lower() for k in ('v', 'vision', 'vl', 'glm-4v'))]
                self.ai_api_vlm_var.set(vis[0] if vis else ids[min(1, len(ids) - 1)])
            self._ai_api_models = ids
            self.root.after(0, lambda: (self.ai_fetch_status_var.set(''),
                                        self._refresh_api_models(),
                                        messagebox.showinfo('获取模型',
                                                            '获取到 %d 个模型，已刷新列表\n%s'
                                                            % (len(ids), '、'.join(ids[:15]) + ('…' if len(ids) > 15 else '')),
                                                            parent=self.settings_win)))
        except Exception as e:
            self.root.after(0, lambda: (self.ai_fetch_status_var.set(''),
                                        messagebox.showerror('获取模型', '获取失败：%s\n\n'
                                                             '检查 API地址/Key 是否正确、服务是否支持 /models 接口；'
                                                             '不支持时可点「手动添加」。' % e,
                                                             parent=self.settings_win)))

    def _ai_add_model(self):
        """手动添加模型（服务不支持 /models 接口时兜底）"""
        from tkinter import simpledialog
        name = simpledialog.askstring('手动添加', '输入模型名（如 glm-4.7-flash、qwen-max）:',
                                      parent=self.settings_win)
        if not name or not name.strip():
            return
        name = name.strip()
        models = list(getattr(self, '_ai_api_models', []))
        if name not in models:
            models.append(name)
        if not self.ai_api_model_var.get().strip():
            self.ai_api_model_var.set(name)
        self._ai_api_models = models
        self._refresh_api_models()

    def _refresh_api_models(self):
        """刷新 LLM/VLM 下拉列表"""
        if not hasattr(self, 'ai_model_combo'):
            return
        models = list(getattr(self, '_ai_api_models', []))
        cur = self.ai_api_model_var.get().strip()
        cur_v = self.ai_api_vlm_var.get().strip()
        if not models and (cur or cur_v):
            models = [cur] if cur else [cur_v]
        self.ai_model_combo['values'] = tuple(models)
        self.ai_vlm_combo['values'] = tuple(models)
        if cur not in models and models:
            self.ai_api_model_var.set(models[0])
        if cur_v not in models and models:
            vis = [x for x in models if any(k in x.lower() for k in ('v', 'vision', 'vl', 'glm-4v'))]
            self.ai_api_vlm_var.set(vis[0] if vis else models[min(1, len(models) - 1)])

    def _ai_test_api(self):
        """测试 API 连通性：用当前 LLM 模型发最小请求"""
        base = self.ai_api_base_var.get().strip()
        key = self.ai_api_key_var.get().strip()
        model = self.ai_api_model_var.get().strip()
        if not base or not key or not model:
            messagebox.showwarning('测试连接', '请先填写 API地址、API Key 和 LLM模型',
                                   parent=self.settings_win)
            return
        self.ai_fetch_status_var.set('测试中...')
        threading.Thread(target=self._ai_test_api_worker, daemon=True).start()

    def _ai_test_api_worker(self):
        """后台线程：发最小请求并返回详细结果"""
        import requests
        import time
        base = self.ai_api_base_var.get().strip().rstrip('/')
        key = self.ai_api_key_var.get().strip()
        model = self.ai_api_model_var.get().strip()
        if base.endswith('/chat/completions'):
            url = base
        elif base.endswith('/v1'):
            url = base + '/chat/completions'
        else:
            url = base + '/v1/chat/completions'
        start = time.time()
        try:
            r = requests.post(url,
                              json={'model': model,
                                    'messages': [{'role': 'user', 'content': '你好，请只回复：连接成功'}],
                                    'max_tokens': 16, 'temperature': 0},
                              headers={'Authorization': 'Bearer ' + key}, timeout=30)
            cost = time.time() - start
            if r.status_code == 200:
                content = (r.json()['choices'][0]['message'].get('content') or '').strip()
                self.root.after(0, lambda: (self.ai_fetch_status_var.set(''),
                                            messagebox.showinfo('测试连接',
                                                                '✓ 连接成功（%.1f秒）\n模型回复：%s'
                                                                % (cost, content or '(空)'),
                                                                parent=self.settings_win)))
            else:
                err = (r.text or '')[:200].replace('\n', ' ')
                self.root.after(0, lambda: (self.ai_fetch_status_var.set(''),
                                            messagebox.showerror('测试连接',
                                                                '✗ 请求失败 HTTP %d\n%s\n\n'
                                                                '检查：Key是否正确、模型名是否存在' % (r.status_code, err),
                                                                parent=self.settings_win)))
        except Exception as e:
            self.root.after(0, lambda: (self.ai_fetch_status_var.set(''),
                                        messagebox.showerror('测试连接',
                                                            '✗ 连接失败：%s\n\n'
                                                            '检查：地址是否可访问（可能需要代理）' % e,
                                                            parent=self.settings_win)))

    def _ai_mode_changed(self):
        """AI 方式切换：显示对应配置组"""
        mode = self.ai_mode_var.get()
        for f, m in ((getattr(self, 'ai_local_frame', None), 'local'),
                     (getattr(self, 'ai_ollama_frame', None), 'ollama'),
                     (getattr(self, 'ai_api_frame', None), 'api')):
            if f is not None:
                if mode == m:
                    f.pack(fill='x', padx=6, pady=3)
                else:
                    f.pack_forget()

    # ===== 关于与更新 =====
    @staticmethod
    def _get_scrapling_ver():
        try:
            import scrapling
            return getattr(scrapling, '__version__', '未知')
        except Exception:
            return '未知'

    def _check_core_update(self):
        """检查核心引擎（Scrapling库）是否有新版本"""
        self.core_update_status_var.set('检查中...')
        threading.Thread(target=self._core_check_worker, daemon=True).start()

    def _core_check_worker(self):
        """后台线程：查 PyPI 最新版并对比本地"""
        import urllib.request
        import json as _json
        try:
            req = urllib.request.Request('https://pypi.org/pypi/scrapling/json',
                                         headers={'User-Agent': 'Mozilla/5.0'})
            d = _json.load(urllib.request.urlopen(req, timeout=12))
            latest = d['info']['version']
        except Exception as e:
            self.root.after(0, lambda: (self.core_update_status_var.set(''),
                                        messagebox.showinfo('检查更新',
                                                            '检查失败：无法访问 PyPI 网络（%s）' % e,
                                                            parent=self.settings_win)))
            return
        local = self._get_scrapling_ver()

        def done():
            self.core_update_status_var.set('')
            if ver_gt(latest, local):
                r = messagebox.askyesno(
                    '发现新版本',
                    '核心引擎 Scrapling 有新版本：\n当前 %s  →  最新 %s\n\n'
                    '是否立即更新？\n（自动升级库并重新打包 exe，约3分钟，'
                    '期间软件会退出后自动重启，需在开发机源码目录运行）' % (local, latest),
                    parent=self.settings_win)
                if r:
                    self._run_core_update()
            else:
                messagebox.showinfo('检查更新', '核心引擎已是最新版本（%s）' % local,
                                    parent=self.settings_win)
        self.root.after(0, done)

    def _find_source_file(self):
        """定位本程序自己的源码 —— **一切以 exe 自身位置为锚点**（跟随程序）。

        顺序（不要信任 cwd，它取决于启动方式）：
          1. exe 所在目录
          2. 从 exe 所在目录逐级向上最多 3 层（ accommodating 源码在上级目录）
          3. 启动时的工作目录（仅作兜底）
        找不到返回 None，由调用方提示用户把 exe 放回源码目录。
        """
        import os
        cands = []
        # 以 exe（或源码脚本）自身位置为锚点，逐级向上找
        anchor = (os.path.dirname(os.path.abspath(sys.executable))
                  if getattr(sys, 'frozen', False)
                  else os.path.dirname(os.path.abspath(__file__)))
        d = anchor
        for _ in range(4):
            cands.append(os.path.join(d, 'scrapling_grabber_gui.py'))
            parent = os.path.dirname(d)
            if parent == d:
                break
            d = parent
        # 兜底：启动目录
        try:
            cands.append(os.path.join(os.getcwd(), 'scrapling_grabber_gui.py'))
        except Exception:
            pass
        for c in cands:
            if os.path.isfile(c):
                return c
        return None

    def _run_core_update(self):
        """一键更新：升级核心库 → 重新打包 → 归档 → 启动新版并关闭本实例。

        全部交给通用运行库 wb_runtime.self_update()：
        它会在运行期反查**真实 Python 解释器**（exe 环境下 sys.executable 是 exe
        自己，不能拿来跑 pip），因此打包版点这个按钮是真的能更新的。
        """
        if _wbrt is None:
            messagebox.showwarning(
                '一键更新',
                '未找到通用运行库 wb_runtime，无法自动更新。\n'
                '请确认 L:\\工作流\\小工具\\_runtime 目录存在。',
                parent=self.settings_win)
            return
        src = self._find_source_file()
        if not src:
            import os as _os
            here = _os.path.dirname(_os.path.abspath(sys.executable)) \
                if getattr(sys, 'frozen', False) else _os.getcwd()
            messagebox.showwarning(
                '一键更新',
                '未找到本程序的源码文件 scrapling_grabber_gui.py。\n\n'
                '「更新」需要用源码重新打包，所以 exe 必须和源码放在一起。\n\n'
                '当前程序所在目录：\n%s\n\n'
                '请把 scrapling_grabber_gui.py 放到该目录后重试。' % here,
                parent=self.settings_win)
            return
        self.core_update_status_var.set('更新中(1/3)：升级核心库...')
        threading.Thread(target=self._core_update_worker, args=(src,), daemon=True).start()

    def _core_update_worker(self, src):
        """后台线程：调用运行库执行一键更新，完成后启动新版并退出旧实例"""
        import os
        import glob as _glob
        base = os.path.dirname(src)
        exe_name = '%s_GUI_%s' % (APP_NAME, APP_VERSION)
        # 优先用已验证过的构建解释器。**不能只写死一个人的绝对路径**：
        # 程序拷到别的机器上（用户名不同、盘符不同）那一行必然失效，
        # 于是「一键更新」第一步就死在 find_python。这里先按本机实际
        # 安装位置探测（版本号从大到小），最后再兜底原来那个 3.10 路径。
        prefer = []
        _pats = (os.path.join(os.environ.get('LOCALAPPDATA', ''),
                              'Programs', 'Python', 'Python3*'),
                 r'C:\Python3*', r'D:\Python3*', r'E:\Python3*', r'F:\Python3*')
        for _pat in _pats:
            try:
                for _d in sorted(_glob.glob(_pat), reverse=True):
                    _exe = os.path.join(_d, 'python.exe')
                    if os.path.isfile(_exe) and _exe not in prefer:
                        prefer.append(_exe)
            except Exception:
                pass
        for _p in (r'C:\Users\wenfeima\AppData\Local\Programs\Python\Python310\python.exe',
                   r'C:\Python310\python.exe', r'C:\Python311\python.exe',
                   r'C:\Python312\python.exe'):
            if os.path.isfile(_p) and _p not in prefer:
                prefer.append(_p)

        def upd(text):
            self.root.after(0, lambda: self.core_update_status_var.set(text))

        try:
            res = _wbrt.self_update(
                script=src, name=exe_name,
                distpath=os.path.join(base, 'dist'),
                workpath=None,
                on_status=upd,
                pip_pkgs=('scrapling',),
                require=('PyInstaller', 'scrapling'),
                prefer=prefer,
                collect_pkgs=('scrapling', 'windnd', 'websocket', 'playwright',
                              'curl_cffi', 'browserforge'),
                upx=False, console=False,
                archive_to=os.path.join(os.path.dirname(base), APP_VERSION),
                build_timeout=1800, pip_timeout=600,
            )
        except Exception as e:
            upd('更新失败')
            self.root.after(0, lambda: messagebox.showerror(
                '一键更新', '更新出错：%s' % e, parent=self.settings_win))
            return

        if not res.get('ok'):
            upd('更新失败')
            self.root.after(0, lambda: messagebox.showerror(
                '一键更新',
                '更新失败（阶段：%s）：\n%s' % (res.get('stage'), (res.get('output') or '')[-800:]),
                parent=self.settings_win))
            return

        # 成功：启动新版 exe，然后关闭本实例（只留新版一个窗口）
        new_exe = res.get('dist_exe')
        if not res.get('promoted'):
            # 正式位置那份正被当前实例占用 → 只能用暂存新版，如实告知用户
            self.root.after(0, lambda: self._log(
                '提示：正式位置的 exe 正在运行，无法覆盖（%s）；'
                '已改用暂存区新版：%s' % (res.get('promote_error') or '文件被占用', new_exe)))
        upd('更新完成，正在启动新版...')
        try:
            _wbrt.spawn_hidden([new_exe], cwd=base)
        except Exception:
            pass
        self.root.after(1500, self.root.destroy)

    def _toggle_game_mod_window(self):
        """点一下：EC窗口贴合主窗口右侧显示；再点：隐藏"""
        if getattr(self, 'game_win', None) is not None and self.game_win.winfo_exists():
            if self.game_win.state() == 'normal':
                self.game_win.withdraw()
                return
            self.game_win.deiconify()
            self._snap_game_win()
            return
        self._create_game_win()
        self._snap_game_win()

    def _snap_game_win(self):
        """游戏修改窗口磁吸主窗口右边缘（贴合无缝隙，高度与主窗口同长）"""
        try:
            self.root.update_idletasks()
            rx = self.root.winfo_x()
            ry = self.root.winfo_y()
            rw = self.root.winfo_width()
            rh = max(300, self.root.winfo_height())
            self.game_win.geometry('320x%d+%d+%d' % (rh, rx + rw, ry))
            self._ec_docked = True
        except Exception:
            pass

    def _on_root_configure(self, e):
        """主窗口移动/缩放：贴合状态的修改器/AI窗实时跟随（用winfo查询，不依赖e.x_root——Windows上它为0）"""
        try:
            if self.root.state() != 'normal':
                return  # 主窗口最小化/隐藏时不动子窗口，让修改器/AI窗独立留在桌面
            if (getattr(self, 'game_win', None) and self.game_win.winfo_exists()
                    and self.game_win.state() == 'normal' and getattr(self, '_ec_docked', False)):
                cur = (self.root.winfo_x(), self.root.winfo_y(), self.root.winfo_width())
                if cur != getattr(self, '_last_root_pos_game', None):
                    self._last_root_pos_game = cur
                    self._snap_game_win()
            if (getattr(self, 'ai_float_win', None) and self.ai_float_win.winfo_exists()
                    and self.ai_float_win.state() == 'normal' and getattr(self, '_ai_float_docked', False)):
                cur = (self.root.winfo_x(), self.root.winfo_y(), self.root.winfo_width())
                if cur != getattr(self, '_last_root_pos_ai', None):
                    self._last_root_pos_ai = cur
                    self._snap_ai_float_win()
        except Exception:
            pass

    def _poll_game_snap(self):
        """轮询兜底：Configure未触发时（如拖动中），贴合状态的窗口也跟随"""
        try:
            if self.root.state() != 'normal':
                pass  # 主窗口最小化时保持子窗口独立，不跟随
            else:
                if (getattr(self, 'game_win', None) and self.game_win.winfo_exists()
                        and self.game_win.state() == 'normal' and getattr(self, '_ec_docked', False)):
                    cur = (self.root.winfo_x(), self.root.winfo_y(), self.root.winfo_width())
                    if cur != getattr(self, '_last_root_pos_game', None):
                        self._last_root_pos_game = cur
                        self._snap_game_win()
                if (getattr(self, 'ai_float_win', None) and self.ai_float_win.winfo_exists()
                        and self.ai_float_win.state() == 'normal' and getattr(self, '_ai_float_docked', False)):
                    cur = (self.root.winfo_x(), self.root.winfo_y(), self.root.winfo_width())
                    if cur != getattr(self, '_last_root_pos_ai', None):
                        self._last_root_pos_ai = cur
                        self._snap_ai_float_win()
        except Exception:
            pass
        self.root.after(150, self._poll_game_snap)

    def _create_game_win(self):
        """EC 模式窗口：网页游戏数值 搜索→过滤→修改/锁定（Cheat Engine 风格）"""
        if getattr(self, 'game_win', None) is not None and self.game_win.winfo_exists():
            self.game_win.lift()
            self.game_win.focus_set()
            return
        win = tk.Toplevel(self.root)
        self.game_win = win
        win.title('游戏数值修改')
        win.geometry('320x600+0+0')
        # 不用 transient：Windows 下 transient 子窗口会跟随主窗口一起最小化/隐藏，
        # 主窗口最小化后修改器窗要能独立留在桌面

        self.ec_scan_state = None   # 上次命中路径列表 [(segs,...)]
        self.ec_locks = []          # 当前锁定项列表 [{'segs','value','key'}]
        self._ec_docked = False     # 是否贴合主窗口（拖走变False，松手靠近吸回）
        import tkinter.ttk as _ttk
        import tkinter.messagebox as _mb

        # 顶部：数值 + 扫描按钮（两行紧凑排版）
        top = ttk.Frame(win)
        top.pack(fill='x', padx=6, pady=6)
        ttk.Label(top, text='数值:').pack(side='left')
        self.ec_value_var = tk.StringVar(value='100')
        ttk.Entry(top, textvariable=self.ec_value_var, width=9).pack(side='left', padx=3)
        ttk.Button(top, text='首次扫描', width=7, command=self._ec_first_scan).pack(side='left', padx=1)
        ttk.Button(top, text='再次扫描', width=7, command=self._ec_next_scan).pack(side='left', padx=1)
        # 数据类型下拉
        self.ec_type_var = tk.StringVar(value='自动')
        ttk.Label(top, text='类型:').pack(side='left', padx=(8,2))
        ttk.Combobox(top, textvariable=self.ec_type_var, values=['自动','整数','浮点','字符串'], width=5, state='readonly').pack(side='left')
        top2 = ttk.Frame(win)
        top2.pack(fill='x', padx=6, pady=(0, 4))
        ttk.Button(top2, text='清除结果', width=7, command=self._ec_clear).pack(side='left')
        ttk.Button(top2, text='未知初值', width=7, command=self._ec_unknown_scan).pack(side='left', padx=1)
        ttk.Button(top2, text='未变动', width=6, command=lambda: self._ec_diff_scan('unchanged')).pack(side='left', padx=1)
        ttk.Button(top2, text='已变动', width=6, command=lambda: self._ec_diff_scan('changed')).pack(side='left', padx=1)
        ttk.Button(top2, text='增加', width=6, command=lambda: self._ec_diff_scan('increased')).pack(side='left', padx=1)
        ttk.Button(top2, text='减少', width=6, command=lambda: self._ec_diff_scan('decreased')).pack(side='left', padx=1)
        self.ec_count_var = tk.StringVar(value='尚未扫描')
        ttk.Label(top2, textvariable=self.ec_count_var, style='Muted.TLabel').pack(side='left', padx=8)
        # WASM 线性内存：与 JS 变量扫描合并进同一流程（勾选即参与首次/再次/变动扫描）
        top3 = ttk.Frame(win)
        top3.pack(fill='x', padx=6, pady=(0, 2))
        self.ec_wasm_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(top3, text='WASM内存', variable=self.ec_wasm_var).pack(side='left')
        self.ec_wasm_type_var = tk.StringVar(value='i32+f32')
        ttk.Combobox(top3, textvariable=self.ec_wasm_type_var, width=7, state='readonly',
                     values=['i32+f32', 'i32', 'f32', 'i32+f64', 'f64',
                             'u32', 'i16', 'u16', 'i8', 'u8', '全部']).pack(side='left', padx=2)
        ttk.Button(top3, text='高级', width=4, command=self._create_wasm_win).pack(side='left', padx=2)
        ttk.Label(top3, text='扫内存用', style='Muted.TLabel').pack(side='left', padx=4)

        # 上/下可拖拽分栏（PanedWindow，默认对半分）
        pane = ttk.PanedWindow(win, orient='vertical')
        pane.pack(fill='both', expand=True, padx=6, pady=(4, 0))

        # 上半区：搜索结果列表
        mid = ttk.Frame(pane)
        cols = ('path', 'value')
        self.ec_tree = ttk.Treeview(mid, columns=cols, show='headings', height=12)
        self.ec_tree.heading('path', text='变量路径')
        self.ec_tree.heading('value', text='当前值')
        self.ec_tree.column('path', width=210)
        self.ec_tree.column('value', width=70, anchor='center')
        self.ec_tree.pack(fill='both', expand=True)
        self.ec_tree.bind('<Double-1>', lambda e: self._ec_add_lock_from_selected())
        pane.add(mid, weight=1)

        # 下半区：锁定条目列表（CE 风格：#0列图片勾选框/路径/锁定值，点勾选框切换启用暂停）
        lock_frame = ttk.LabelFrame(pane, text='锁定条目（点启用列切换启用/暂停）')
        lcols = ('path', 'value')
        self.ec_lock_tree = ttk.Treeview(lock_frame, columns=lcols, show='tree headings', height=5)
        self.ec_lock_tree.heading('#0', text='启用')
        self.ec_lock_tree.heading('path', text='变量路径')
        self.ec_lock_tree.heading('value', text='锁定值')
        self.ec_lock_tree.column('#0', width=46, anchor='center')
        self.ec_lock_tree.column('path', width=180)
        self.ec_lock_tree.column('value', width=70, anchor='center')
        self.ec_lock_tree.pack(fill='both', expand=True)
        self.ec_lock_tree.bind('<Button-1>', self._ec_toggle_lock_click)
        self.ec_lock_tree.bind('<Double-1>', self._ec_edit_lock_value)
        lbtns = ttk.Frame(lock_frame)
        lbtns.pack(fill='x', side='bottom', pady=(2, 2))
        ttk.Button(lbtns, text='解锁选中', width=7, command=self._ec_unlock_selected).pack(side='left', padx=1)
        ttk.Button(lbtns, text='改值', width=5, command=self._ec_edit_lock_btn).pack(side='left', padx=1)
        ttk.Button(lbtns, text='启用全部', width=7, command=lambda: self._ec_lock_all(True)).pack(side='left', padx=1)
        ttk.Button(lbtns, text='暂停全部', width=7, command=lambda: self._ec_lock_all(False)).pack(side='left', padx=1)
        self.ec_lock_var = tk.StringVar(value='未锁定')
        ttk.Label(lbtns, textvariable=self.ec_lock_var, foreground='#c0392b').pack(side='left', padx=6)
        pane.add(lock_frame, weight=1)

        # 底部：新值 + 修改/锁定 + 加入即锁定开关
        bot = ttk.Frame(win)
        bot.pack(fill='x', padx=6, pady=6)
        ttk.Label(bot, text='新值:').pack(side='left')
        self.ec_newval_var = tk.StringVar(value='999999')
        ttk.Entry(bot, textvariable=self.ec_newval_var, width=9).pack(side='left', padx=3)
        ttk.Button(bot, text='修改', width=5, command=self._ec_edit_selected).pack(side='left', padx=1)
        ttk.Button(bot, text='锁定', width=5, command=lambda: self._ec_lock(True)).pack(side='left', padx=1)
        self.ec_lock_on_add_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(bot, text='双击加入即锁定', variable=self.ec_lock_on_add_var).pack(side='left', padx=6)
        win.protocol('WM_DELETE_WINDOW', self._ec_close)
        # 主窗口移动跟随：Configure实时（winfo查询）+ 轮询兜底
        if not getattr(self, '_root_cfg_bound', False):
            self.root.bind('<Configure>', self._on_root_configure)
            self._root_cfg_bound = True
        if not getattr(self, '_snap_poll_started', False):
            self.root.after(150, self._poll_game_snap)
            self._snap_poll_started = True
        # 独立拖动/缩放：列宽自适应 + 松手靠近主窗口自动吸回
        win.bind('<Configure>', self._on_game_win_configure)
        # 打开时自动恢复上次扫描结果与锁定
        self.root.after(400, self._ec_restore_state)
        self._apply_widget_theme(win)

    def _on_game_win_configure(self, e):
        """窗口独立拖动/缩放：放大时路径列伸展；松手在边缘100px内自动吸回；拖远自由"""
        try:
            if e.widget != self.game_win:
                return
            gw = self.game_win
            w = e.width
            if w > 150:
                self.ec_tree.column('path', width=max(120, w - 95))
            # 位置变化时才判断
            gx, gy = gw.winfo_x(), gw.winfo_y()
            last = getattr(self, '_ec_last_xy', None)
            if last == (gx, gy):
                return
            self._ec_last_xy = (gx, gy)
            if gw.state() != 'normal':
                return
            rx, ry, rw = self.root.winfo_x(), self.root.winfo_y(), self.root.winfo_width()
            rh = self.root.winfo_height()
            if abs(gx - (rx + rw)) <= 100 and gy + gw.winfo_height() > ry and gy < ry + rh:
                self._snap_game_win()
            else:
                self._ec_docked = False
        except Exception:
            pass

    # ===== AI对话磁吸窗（与游戏修改窗口同款贴合机制） =====
    def _toggle_ai_float_window(self):
        """点一下：AI对话窗贴合主窗口右侧显示；再点：隐藏"""
        if getattr(self, 'ai_float_win', None) is not None and self.ai_float_win.winfo_exists():
            if self.ai_float_win.state() == 'normal':
                self.ai_float_win.withdraw()
                return
            self.ai_float_win.deiconify()
            self._snap_ai_float_win()
            return
        self._create_ai_float_win()
        self._snap_ai_float_win()
        # 兜底：Windows 首次映射可能覆盖 geometry，延迟再贴一次
        self.ai_float_win.after(120, self._snap_ai_float_win)

    def _snap_ai_float_win(self):
        """AI对话窗磁吸主窗口右边缘（高度与主窗口同长）"""
        try:
            self.root.update_idletasks()
            rx = self.root.winfo_x()
            ry = self.root.winfo_y()
            rw = self.root.winfo_width()
            rh = max(300, self.root.winfo_height())
            self.ai_float_win.geometry('360x%d+%d+%d' % (rh, rx + rw, ry))
            self._ai_float_docked = True
        except Exception:
            pass

    def _create_ai_float_win(self):
        """AI对话磁吸窗：对话记录 + 输入发送/截图/清空（复用助手对话逻辑）"""
        win = tk.Toplevel(self.root)
        self.ai_float_win = win
        win.title('AI对话')
        win.geometry('420x600+0+0')
        # 不用 transient：Windows 会把 transient 窗口强制定位到父窗口中央，干扰磁吸
        self._ai_float_docked = False
        self._ai_float_last_xy = None

        # 顶部辅助栏：粘贴/选区/清空（底部只留输入+截图给AI+发送）
        topbar = ttk.Frame(win)
        topbar.pack(side='top', fill='x', padx=6, pady=(4, 0))
        ttk.Label(topbar, text='AI对话').pack(side='left')
        ttk.Button(topbar, text='清空', width=5, command=self._ai_clear_chat).pack(side='right', padx=1)
        ttk.Button(topbar, text='选区', width=5, command=self._ai_region_shot).pack(side='right', padx=1)
        ttk.Button(topbar, text='粘贴', width=5, command=self._ai_paste_shot).pack(side='right', padx=1)

        # 底部输入栏先 pack（Text 后 pack 吃剩余，避免被 expand 挤掉）
        bottom = ttk.Frame(win)
        bottom.pack(side='bottom', fill='x', padx=6, pady=6)
        self.ai_float_input = ttk.Entry(bottom)
        self.ai_float_input.pack(side='left', fill='x', expand=True)
        self.ai_float_input.bind('<Return>', lambda e: self._ai_chat_send_from(self.ai_float_input))
        self.ai_float_input.bind('<Control-v>', lambda e: self._ai_on_ctrl_v(self.ai_float_input))
        try:
            import windnd
            windnd.hook_dropfiles(self.ai_float_input, func=self._ai_on_drop_file)
            windnd.hook_dropfiles(self.ai_float_text, func=self._ai_on_drop_file)
        except Exception:
            pass
        ttk.Button(bottom, text='截图给AI', width=8,
                   command=self._ai_add_shot).pack(side='left', padx=(4, 0))
        ttk.Button(bottom, text='发送', width=6,
                   command=lambda: self._ai_chat_send_from(self.ai_float_input)).pack(side='left', padx=(4, 0))

        txt = tk.Text(win, wrap='word', font=('Consolas', 9))
        ai_scroll = ttk.Scrollbar(win, command=txt.yview)
        txt.configure(yscrollcommand=ai_scroll.set)
        txt.pack(side='left', fill='both', expand=True)
        ai_scroll.pack(side='right', fill='y')
        txt.tag_configure('ts', font=('Microsoft YaHei UI', 8), foreground='#999999')
        txt.tag_configure('req_bubble', background='#e3f2fd', lmargin1=70, lmargin2=70, rmargin=10,
                          spacing1=3, spacing3=3)
        txt.tag_configure('resp_bubble', background='#e8f5e9', lmargin1=10, lmargin2=10, rmargin=70,
                          spacing1=3, spacing3=3)
        txt.tag_configure('tool', foreground='#b45309')
        txt.tag_configure('req', foreground='#1a56db')
        txt.tag_configure('resp', foreground='#0d7a3d')
        txt.tag_configure('sep', foreground='#bbbbbb')
        self.ai_float_text = txt

        win.protocol('WM_DELETE_WINDOW', self._ai_float_close)
        # 独立拖动/缩放：松手靠近主窗口自动吸回
        win.bind('<Configure>', self._on_ai_float_configure)
        # 主窗口移动跟随：Configure实时（winfo查询）+ 轮询兜底（与游戏修改窗共用）
        if not getattr(self, '_root_cfg_bound', False):
            self.root.bind('<Configure>', self._on_root_configure)
            self._root_cfg_bound = True
        if not getattr(self, '_snap_poll_started', False):
            self.root.after(150, self._poll_game_snap)
            self._snap_poll_started = True
        # 把页签已有对话同步过来
        try:
            txt.insert('1.0', self.ai_chat_text.get('1.0', 'end'))
        except Exception:
            pass
        self._apply_widget_theme(win)

    def _ai_float_close(self):
        """X 关闭 = 隐藏（贴合窗口复用）"""
        try:
            self.ai_float_win.withdraw()
        except Exception:
            pass

    def _on_ai_float_configure(self, e):
        """AI对话窗拖动/缩放：松手在边缘100px内自动吸回；拖远自由"""
        try:
            if e.widget != self.ai_float_win:
                return
            gw = self.ai_float_win
            gx, gy = gw.winfo_x(), gw.winfo_y()
            last = getattr(self, '_ai_float_last_xy', None)
            if last == (gx, gy):
                return
            self._ai_float_last_xy = (gx, gy)
            if gw.state() != 'normal':
                return
            rx, ry, rw = self.root.winfo_x(), self.root.winfo_y(), self.root.winfo_width()
            rh = self.root.winfo_height()
            if abs(gx - (rx + rw)) <= 100 and gy + gw.winfo_height() > ry and gy < ry + rh:
                self._snap_ai_float_win()
            else:
                self._ai_float_docked = False
        except Exception:
            pass

    def _ec_close(self):
        """X 关闭 = 隐藏（贴合窗口复用）；锁定保持运行，重开自动恢复"""
        try:
            self._ec_locks_refresh()
            if self.ec_locks:
                self.ec_lock_var.set('已锁定（隐藏中，仍生效）')
        except Exception:
            pass
        try:
            self.game_win.withdraw()
        except Exception:
            pass

    def _ec_clear(self):
        self.ec_scan_state = None
        self.ec_locks = []
        try:
            self._ai_ec_lock([], 0, False, 'ALL')
        except Exception:
            pass
        for i in self.ec_tree.get_children():
            self.ec_tree.delete(i)
        self._ec_locks_refresh()
        self.ec_count_var.set('已清除')
        self.cfg.pop('ec_scan_paths', None)
        self.cfg.pop('ec_locks', None)
        save_config(self.cfg)

    def _ec_save_state(self):
        """保存扫描路径+锁定项到配置（重开/刷新后自动恢复，免重新搜索）"""
        try:
            if self.ec_scan_state:
                self.cfg['ec_scan_paths'] = [list(s) for s in self.ec_scan_state[:500]]
            else:
                self.cfg.pop('ec_scan_paths', None)
            if self.ec_locks:
                self.cfg['ec_locks'] = [{'segs': list(x['segs']), 'value': x['value'],
                                         'enabled': bool(x.get('enabled', True))} for x in self.ec_locks]
            else:
                self.cfg.pop('ec_locks', None)
            save_config(self.cfg)
        except Exception:
            pass

    def _ec_restore_state(self):
        """恢复上次扫描结果：回读路径当前值 + 自动恢复全部锁定"""
        self.ec_locks = []  # 每次打开重新恢复，避免重复追加
        paths = self.cfg.get('ec_scan_paths')
        locks = self.cfg.get('ec_locks') or []
        if paths:
            hits = self._ai_ec_reload([list(p) for p in paths])
            if hits:
                self.ec_scan_state = [s for s, v in hits]
                self._ec_fill(hits)
            elif hits is not None:
                self.ec_count_var.set('已恢复，但路径全部失效（页面可能已变），请重新扫描')
        if locks:
            restored = 0
            # 含 WASM 地址时先注入内存读写助手，否则锁定脚本找不到 __wgWrite
            if any(self._ec_is_wasm(list(lk.get('segs', []))) for lk in locks):
                self._wasm_boot()
            for lk in locks:
                try:
                    segs = list(lk.get('segs', []))
                    value = lk.get('value', 0)
                    enabled = bool(lk.get('enabled', True))
                    key = '.'.join(str(s) for s in segs)
                    if enabled:
                        self._ai_ec_lock(segs, value, True, key)
                    self.ec_locks.append({'segs': segs, 'value': value, 'key': key, 'enabled': enabled})
                    restored += 1
                except Exception:
                    pass
            if restored:
                self._ec_locks_refresh()
                self._log('EC锁定恢复: %d 项' % restored)

    def _ec_is_wasm(self, segs):
        """该路径段是否为 WASM 内存地址 ['__wasm', memIdx, type, offset]"""
        return bool(segs) and str(segs[0]) == '__wasm'

    def _ec_label(self, segs):
        """结果列表显示文本：WASM 显示地址，JS 显示变量路径"""
        if self._ec_is_wasm(segs) and len(segs) >= 4:
            return self._wasm_label(segs[1], segs[2], segs[3])
        return '.'.join(str(s) for s in segs)

    def _ec_wasm_types(self):
        """按界面选择返回要扫描的 WASM 数据类型"""
        if not getattr(self, 'ec_wasm_var', None) or not self.ec_wasm_var.get():
            return []
        sel = ''
        if getattr(self, 'ec_wasm_type_var', None):
            sel = (self.ec_wasm_type_var.get() or '').strip()
        return {'i32+f32': ['i32', 'f32'], 'i32+f64': ['i32', 'f64'],
                '全部': list(WASM_TYPES)}.get(sel, [sel if sel in WASM_TYPES else 'i32'])

    def _ec_scan_wasm(self, value, prev_wasm=None, compare=None, unknown=False):
        """扫描 WASM 线性内存（所有内存块 × 选中类型），返回 [(segs, value)]，与 JS 变量结果同构"""
        types = self._ec_wasm_types()
        if prev_wasm:
            # 过滤/对比模式：只处理上次命中过的类型，且忽略界面的开关
            types = sorted({str(s[2]) for (s, _v) in prev_wasm if str(s[2]) in WASM_TYPE_SIZE})
        elif not types:
            return []
        mems, _err = self._wasm_boot()
        if not mems:
            return []
        sample = 3000 if unknown else 20000
        out = []
        for (mi, _n, _k) in mems:
            for wt in types:
                if prev_wasm:
                    prev_t = [(int(s[3]), v) for (s, v) in prev_wasm
                              if int(s[1]) == int(mi) and str(s[2]) == wt]
                    if not prev_t:
                        continue
                else:
                    prev_t = None
                meta, res = self._wasm_scan(mi, wt, value=value, prev=prev_t, compare=compare,
                                            unknown=unknown, limit=800, sample=sample)
                if meta is None or not res:
                    continue
                for (o, v) in res:
                    out.append((self._wasm_segs(mi, wt, o), v))
            if len(out) >= 3000:
                break
        return out

    def _ec_fill(self, hits):
        """填充结果列表（JS 变量路径 + WASM 地址混排，用 iid→segs 映射保证选中可还原）"""
        for i in self.ec_tree.get_children():
            self.ec_tree.delete(i)
        self.ec_tree_segs = {}
        if not hits:
            self.ec_count_var.set('无匹配')
            return
        for segs, v in hits[:300]:
            label = self._ec_label(segs)
            if self._ec_is_wasm(segs):
                v = self._wasm_fmt_val(v, segs[2])
            iid = self.ec_tree.insert('', 'end', values=(label, v))
            self.ec_tree_segs[iid] = list(segs)
        nw = sum(1 for (s, _v) in hits if self._ec_is_wasm(s))
        txt = '命中 %d 个' % len(hits)
        if nw:
            txt += '（WASM %d）' % nw
        self.ec_count_var.set(txt)

    def _ec_do_scan(self, first):
        """统一扫描：JS 变量搜索 + WASM 线性内存搜索，结果合并进同一列表"""
        if getattr(self, '_ec_scanning', False):
            return
        self._ec_scanning = True
        try:
            import tkinter.messagebox as _mb
            try:
                value = float(self.ec_value_var.get().strip())
            except Exception:
                _mb.showwarning('提示', '请输入有效数值', parent=self.game_win)
                return
            if first:
                self.ec_count_var.set('扫描中…')
                try:
                    self.game_win.update_idletasks()
                except Exception:
                    pass
                hits = self._ai_ec_scan(value)
                if hits is None:
                    _mb.showwarning('提示', '调试浏览器未运行，请先启动浏览器模式', parent=self.game_win)
                    return
                merged = [(list(s), v) for (s, v) in hits]
                w_hits = self._ec_scan_wasm(value)
                if w_hits:
                    merged += w_hits
                    self._log('WASM内存命中 %d 个地址' % len(w_hits))
                self.ec_scan_state = merged
                self._ec_fill(merged)
            else:
                if not self.ec_scan_state:
                    _mb.showwarning('提示', '请先「首次扫描」', parent=self.game_win)
                    return
                prev = self.ec_scan_state
                js_prev = [(s, v) for (s, v) in prev if not self._ec_is_wasm(s)]
                w_prev = [(s, v) for (s, v) in prev if self._ec_is_wasm(s)]
                merged = []
                if js_prev:
                    r = self._ai_ec_scan(value, js_prev)
                    if r:
                        merged += [(list(s), v) for (s, v) in r]
                if w_prev:
                    merged += self._ec_scan_wasm(value, prev_wasm=w_prev)
                # 增量过滤为空时，自动全量重扫（游戏重建对象后旧路径会失效）
                if not merged:
                    r = self._ai_ec_scan(value) or []
                    merged = [(list(s), v) for (s, v) in r]
                    merged += self._ec_scan_wasm(value)
                self.ec_scan_state = merged
                self._ec_fill(merged)
        finally:
            self._ec_scanning = False
        self._ec_save_state()

    def _ec_diff_scan(self, compare):
        """变动过滤：JS 变量与 WASM 地址一起对比"""
        if getattr(self, '_ec_scanning', False):
            return
        self._ec_scanning = True
        try:
            import tkinter.messagebox as _mb
            if not self.ec_scan_state:
                _mb.showwarning('提示', '请先「首次扫描」', parent=self.game_win)
                return
            prev = self.ec_scan_state
            js_prev = [(s, v) for (s, v) in prev if not self._ec_is_wasm(s)]
            w_prev = [(s, v) for (s, v) in prev if self._ec_is_wasm(s)]
            merged = []
            if js_prev:
                r = self._ai_ec_scan(0, js_prev, compare=compare)
                if r:
                    merged += [(list(s), v) for (s, v) in r]
            if w_prev:
                merged += self._ec_scan_wasm(None, prev_wasm=w_prev, compare=compare)
            if not merged:
                _mb.showinfo('结果', '变动过滤后无结果（游戏可能重建了对象）\n请重新「首次扫描」当前数值',
                             parent=self.game_win)
                return
            self.ec_scan_state = merged
            self._ec_fill(merged)
            self._ec_save_state()
        finally:
            self._ec_scanning = False

    def _ec_unknown_scan(self):
        """未知初值：JS 变量枚举 + WASM 均匀采样，一起记录"""
        if getattr(self, '_ec_scanning', False):
            return
        self._ec_scanning = True
        try:
            import tkinter.messagebox as _mb
            self.ec_count_var.set('扫描中…')
            try:
                self.game_win.update_idletasks()
            except Exception:
                pass
            hits = self._ai_ec_scan(None, unknown=True)
            if hits is None:
                _mb.showwarning('提示', '调试浏览器未运行，请先启动浏览器模式', parent=self.game_win)
                return
            merged = [(list(s), v) for (s, v) in hits]
            merged += self._ec_scan_wasm(None, unknown=True)
            self.ec_scan_state = merged
            self._ec_fill(merged)
            self._ec_save_state()
        finally:
            self._ec_scanning = False

    def _ec_first_scan(self):
        self._ec_do_scan(True)

    def _ec_next_scan(self):
        self._ec_do_scan(False)

    def _ec_selected_segs(self):
        sel = self.ec_tree.selection()
        if not sel:
            import tkinter.messagebox as _mb
            _mb.showwarning('提示', '请先在列表中选中一个变量', parent=self.game_win)
            return None
        segs = getattr(self, 'ec_tree_segs', {}).get(sel[0])
        if segs is not None:
            return list(segs)
        # 兜底：从显示文本反解（兼容旧数据）
        path = self.ec_tree.item(sel[0], 'values')[0]
        if path.startswith('W#') and ' 0x' in path:
            try:
                head, addr = path.split(' 0x')
                mi = int(head.split(' ')[0][2:])
                wt = head.split(' ')[1]
                return ['__wasm', mi, wt, int(addr, 16)]
            except Exception:
                return None
        return ['window'] + path.split('.')[1:]

    def _ec_edit_selected(self):
        segs = self._ec_selected_segs()
        if not segs:
            return
        try:
            value = float(self.ec_newval_var.get().strip())
        except Exception:
            import tkinter.messagebox as _mb
            _mb.showwarning('提示', '请输入有效数值', parent=self.game_win)
            return
        if self._ec_is_wasm(segs):
            self._wasm_boot()   # 确保 WASM 读写助手已注入
        ok, msg = self._ai_ec_edit(segs, value)
        import tkinter.messagebox as _mb
        _mb.showinfo('结果', msg, parent=self.game_win)

    def _ec_add_lock_from_selected(self):
        """双击搜索结果行：按「新值」加入下方锁定列表（是否启动锁由勾选决定）"""
        segs = self._ec_selected_segs()
        if not segs:
            return
        try:
            value = float(self.ec_newval_var.get().strip())
        except Exception:
            import tkinter.messagebox as _mb
            _mb.showwarning('提示', '请输入有效数值', parent=self.game_win)
            return
        if self._ec_is_wasm(segs):
            self._wasm_boot()
        enabled = self.ec_lock_on_add_var.get()
        key = '.'.join(str(s) for s in segs)
        for item in self.ec_locks:
            if item['key'] == key:
                item['value'] = value
                item['enabled'] = enabled
                self._ai_ec_lock(item['segs'], value, enabled, key)
                break
        else:
            self.ec_locks.append({'segs': list(segs), 'value': value, 'key': key, 'enabled': enabled})
            self._ai_ec_lock(segs, value, enabled, key)
        self._ec_locks_refresh()
        self._log('EC加入锁定: %s = %s（%s）' % (key, value, '已启用' if enabled else '已暂停'))
        self._ec_save_state()

    def _ec_edit_lock_btn(self):
        """「改值」按钮：对锁定列表中选中的行改锁定值（双击的兜底方案）"""
        try:
            sel = self.ec_lock_tree.selection()
            if not sel:
                import tkinter.messagebox as _mb
                _mb.showinfo('提示', '请先在下方锁定列表中选中要改值的条目', parent=self.root)
                return
            idx = self._ec_lock_idx_by_iid(sel[0])
            self._ec_edit_lock_at(idx)
        except Exception as ex:
            self._log('改值失败: %s' % ex)

    def _ec_edit_lock_value(self, e=None):
        """双击锁定列表行：修改该条的锁定值（整行双击均可，不依赖选中状态）"""
        try:
            if e is None:
                sel = self.ec_lock_tree.selection()
                if not sel:
                    return
                iid = sel[0]
            else:
                if self.ec_lock_tree.identify_column(e.x) == '#0':
                    return  # 双击勾选框列=快速切换，不弹改值
                iid = self.ec_lock_tree.identify_row(e.y)
                if not iid:
                    return
            idx = self._ec_lock_idx_by_iid(iid)
            self._ec_edit_lock_at(idx)
        except Exception as ex:
            self._log('双击改值失败: %s' % ex)

    def _ec_edit_lock_at(self, idx):
        """按索引改某条锁定值：弹框输入新值，立即生效并保存"""
        if idx < 0 or idx >= len(self.ec_locks):
            self._log('改值索引无效: %s' % idx)
            return
        item = self.ec_locks[idx]
        import tkinter.simpledialog as _sd
        try:
            newv = _sd.askstring('修改锁定值', '变量: %s\n当前锁定值: %s\n\n新锁定值:' % (item['key'], item['value']),
                                 initialvalue=str(item['value']), parent=self.root)
        except Exception as ex:
            self._log('弹框失败: %s' % ex)
            return
        if newv is None:
            return
        try:
            v = float(newv.strip())
        except Exception:
            import tkinter.messagebox as _mb
            _mb.showwarning('提示', '请输入有效数值', parent=self.root)
            return
        try:
            item['value'] = v
            if item.get('enabled', True):
                if self._ec_is_wasm(item['segs']):
                    self._wasm_boot()
                self._ai_ec_lock(item['segs'], v, True, item['key'])
            self._ec_locks_refresh()
            self._log('EC锁定值修改: %s = %s' % (item['key'], v))
            self._ec_save_state()
        except Exception as ex:
            self._log('改值写入失败: %s' % ex)

    def _ec_lock(self, enable):
        """把搜索列表选中行加入/更新锁定（锁定条目显示在下半区）"""
        if not enable:
            return
        segs = self._ec_selected_segs()
        if not segs:
            return
        try:
            value = float(self.ec_newval_var.get().strip())
        except Exception:
            import tkinter.messagebox as _mb
            _mb.showwarning('提示', '请输入有效数值', parent=self.game_win)
            return
        if self._ec_is_wasm(segs):
            self._wasm_boot()
        key = '.'.join(str(s) for s in segs)
        for item in self.ec_locks:
            if item['key'] == key:
                item['value'] = value
                item['enabled'] = True
                self._ai_ec_lock(item['segs'], value, True, key)
                break
        else:
            self.ec_locks.append({'segs': list(segs), 'value': value, 'key': key, 'enabled': True})
            self._ai_ec_lock(segs, value, True, key)
        self._ec_locks_refresh()
        self._log('EC锁定: %s = %s（共%d项）' % (key, value, len(self.ec_locks)))
        self._ec_save_state()

    def _ec_check_images(self):
        """生成勾选框图片：启用=蓝底白勾，暂停=空框"""
        if getattr(self, '_chk_on', None) is not None:
            return
        self._chk_on = None
        self._chk_off = None
        try:
            from PIL import Image as _Img, ImageDraw as _Drw, ImageTk as _Tk
            def make(on):
                im = _Img.new('RGBA', (16, 16), (0, 0, 0, 0))
                d = _Drw.Draw(im)
                if on:
                    d.rounded_rectangle([1, 1, 15, 15], radius=3, fill='#0a84ff', outline='#0a84ff')
                    d.line([4, 8, 7, 11, 12, 5], fill='white', width=2)
                else:
                    d.rounded_rectangle([1, 1, 15, 15], radius=3, outline='#9aa0a6', width=1)
                return _Tk.PhotoImage(im)
            self._chk_on = make(True)
            self._chk_off = make(False)
        except Exception:
            self._chk_on = None
            self._chk_off = None

    def _ec_locks_refresh(self):
        """重绘下半区锁定条目列表"""
        try:
            for i in self.ec_lock_tree.get_children():
                self.ec_lock_tree.delete(i)
            if not self.ec_locks:
                self.ec_lock_var.set('未锁定')
                return
            self._ec_check_images()
            for item in self.ec_locks:
                enabled = item.get('enabled', True)
                img = self._chk_on if enabled else self._chk_off
                self.ec_lock_tree.insert('', 'end', image=img,
                                         values=('.'.join(str(s) for s in item['segs']), item['value']))
            active = sum(1 for x in self.ec_locks if x.get('enabled', True))
            self.ec_lock_var.set('已锁定 %d/%d 项' % (active, len(self.ec_locks)))
        except Exception:
            pass

    def _ec_lock_idx_by_iid(self, iid):
        """把 Treeview 行 iid 映射到 ec_locks 索引（用行序，不依赖 iid 格式）"""
        if not iid:
            return -1
        try:
            rows = self.ec_lock_tree.get_children()
            if iid in rows:
                return rows.index(iid)
            return int(iid[1:]) - 1
        except Exception:
            return -1

    def _ec_toggle_lock_click(self, e):
        """点锁定列表勾选框列（#0）：启用/暂停该锁"""
        row = self.ec_lock_tree.identify_row(e.y)
        col = self.ec_lock_tree.identify_column(e.x)
        if not row or col != '#0':
            return
        idx = self._ec_lock_idx_by_iid(row)
        if idx < 0 or idx >= len(self.ec_locks):
            return
        item = self.ec_locks[idx]
        item['enabled'] = not item.get('enabled', True)
        if item['enabled'] and self._ec_is_wasm(item['segs']):
            self._wasm_boot()
        if item['enabled']:
            self._ai_ec_lock(item['segs'], item['value'], True, item['key'])
        else:
            self._ai_ec_lock(item['segs'], item['value'], False, item['key'])
        self._ec_locks_refresh()
        self._ec_save_state()

    def _ec_unlock_selected(self):
        """解锁：删除锁定列表中选中的条目"""
        sel = self.ec_lock_tree.selection()
        if not sel:
            import tkinter.messagebox as _mb
            _mb.showinfo('提示', '请先在下方锁定列表中选中要解锁的条目', parent=self.root)
            return
        idx = self._ec_lock_idx_by_iid(sel[0])
        if idx < 0 or idx >= len(self.ec_locks):
            return
        item = self.ec_locks.pop(idx)
        self._ai_ec_lock(item['segs'], item['value'], False, item['key'])
        self._ec_locks_refresh()
        self._log('EC解锁: %s（剩余%d项）' % (item['key'], len(self.ec_locks)))
        self._ec_save_state()

    def _ec_lock_all(self, enable):
        """启用/暂停全部锁定（保留条目）"""
        for item in self.ec_locks:
            item['enabled'] = enable
            self._ai_ec_lock(item['segs'], item['value'], enable, item['key'])
        self._ec_locks_refresh()
        self._ec_save_state()

    # ==================================================================
    # WASM 线性内存扫描（Unity WebGL / Emscripten / Go / Rust 等网页游戏）
    # CE 风格：首次扫描 → 再次扫描/变动过滤 → 写入 / 锁定
    # 地址用 segs=['__wasm', memIdx, type, offset] 表示，
    # 写入与锁定复用 _ec_assign_expr / _ai_ec_edit / _ai_ec_lock 同一套机制
    # ==================================================================
    def _wasm_exec_js(self, code, timeout=30):
        """CDP 执行 JS 并返回结构化 value（与 _ai_execute_js 不同：返回原始对象而非文本）"""
        import json as _json
        try:
            import urllib.request as _ur
            import websocket as _ws
            pages = _json.loads(_ur.urlopen('http://127.0.0.1:9222/json/list', timeout=5).read())
            pages = [t for t in pages if t.get('type') == 'page']
            if not pages:
                return False, None, '调试浏览器没有打开的网页'
            active = next((t for t in pages if t.get('active')), pages[0])
            ws = _ws.create_connection('ws://127.0.0.1:9222/devtools/page/%s' % active['id'], timeout=timeout)
            ws.send(_json.dumps({'id': 1, 'method': 'Runtime.evaluate',
                                 'params': {'expression': code, 'returnByValue': True, 'awaitPromise': False}}))
            resp = _json.loads(ws.recv())
            try:
                ws.close()
            except Exception:
                pass
        except Exception as e:
            return False, None, '连接调试浏览器失败: %s' % e
        if 'error' in resp:
            return False, None, '执行失败: %s' % resp['error'].get('message', '?')
        r = resp.get('result', {})
        if 'exceptionDetails' in r:
            return False, None, 'JS异常: %s' % str(r['exceptionDetails'].get('exception', {}).get(
                'description', r['exceptionDetails'].get('text', '?')))[:300]
        return True, r.get('result', {}).get('value'), ''

    def _wasm_boot(self):
        """注入探测脚本并列出线性内存。返回 ([(idx, bytes, kind)], err)；失败首项为 None"""
        ok, _v, err = self._wasm_exec_js(WASM_BOOT_JS, timeout=20)
        if not ok:
            return None, err
        ok2, val, err2 = self._wasm_exec_js(
            '(function(){var W=window.__wgMem();var out=[];'
            'for(var i=0;i<W.m.length;i++){var e=W.m[i];var b=null;'
            'try{b=e.m?e.m.buffer:e.ab;}catch(err){}'
            'out.push({i:i,n:b?b.byteLength:0,k:e.m?"wasm":"buf"});}'
            'return out;})()', timeout=20)
        if not ok2:
            return None, err2
        return [(x.get('i', 0), x.get('n', 0), x.get('k', '?')) for x in (val or [])], ''

    def _wasm_scan_js(self, mem_idx, wtype, value=None, prev=None, compare=None,
                      unknown=False, byte_step=False, limit=2000, sample=20000):
        """构造扫描/过滤用的 JS（独立出来便于单独调试）"""
        import json as _json
        size = WASM_TYPE_SIZE[wtype]
        prevj = _json.dumps([{'o': int(o), 'v': v} for (o, v) in (prev or [])])
        tv = 'null' if (value is None or unknown) else _json.dumps(value)
        js = (
            '(function(){'
            'var W=window.__wgMem();'
            'var mi=%d,t=%s,unk=%s,limit=%d,sample=%d,size=%d,step1=%s,eps=%s;'
            'var prev=%s;var cmp=%s;var target=%s;'
            'var e=W.m[mi];'
            'if(!e)return {err:"内存索引不存在，请点刷新内存"};'
            'var b=null;try{b=e.m?e.m.buffer:e.ab;}catch(err){}'
            'if(!b||!b.byteLength)return {err:"内存已失效（页面可能已刷新），请点刷新内存"};'
            'var len=b.byteLength,dv=new DataView(b);'
            'function get(o){try{switch(t){'
            'case "i8":return dv.getInt8(o);'
            'case "u8":return dv.getUint8(o);'
            'case "i16":return dv.getInt16(o,true);'
            'case "u16":return dv.getUint16(o,true);'
            'case "i32":return dv.getInt32(o,true);'
            'case "u32":return dv.getUint32(o,true);'
            'case "f32":return dv.getFloat32(o,true);'
            'case "f64":return dv.getFloat64(o,true);}}catch(err){return null;}return null;}'
            'function eq(v){if(v===null||v===undefined)return false;'
            'if(t==="f32"||t==="f64"){if(!isFinite(v)||!isFinite(target))return false;'
            'return Math.abs(v-target)<=eps*Math.max(1,Math.abs(target));}'
            'return v===target;}'
            'var out=[];'
            'if(prev.length){'
            ' for(var i=0;i<prev.length;i++){'
            '  var o=prev[i].o,old=prev[i].v,cur=get(o);'
            '  if(cur===null||cur===undefined)continue;'
            '  var keep=false;'
            '  if(cmp){switch(cmp){'
            '   case "unchanged":keep=(cur===old);break;'
            '   case "changed":keep=(cur!==old);break;'
            '   case "increased":keep=(cur>old);break;'
            '   case "decreased":keep=(cur<old);break;}}'
            '  else{keep=eq(cur);}'
            '  if(keep)out.push({o:o,v:cur});'
            '  if(out.length>=limit)break;}'
            ' return {len:len,scanned:prev.length,out:out,mode:"filter",step:0};}'
            'var step=step1?1:size;'
            'if(unk){'
            ' var span=Math.floor((len-size)/sample)+1;'
            ' if(span>size){step=Math.floor(span/size)*size;}'
            ' if(step<size)step=size;'
            ' var total=0;'
            ' for(var o=0;o+size<=len&&out.length<sample;o+=step){'
            '  var v=get(o);if(v!==null)out.push({o:o,v:v});total++;}'
            ' return {len:len,scanned:total,out:out,mode:"sample",step:step};}'
            'var cnt=0;'
            'for(var o=0;o+size<=len;o+=step){cnt++;var v=get(o);'
            ' if(eq(v)){out.push({o:o,v:v});if(out.length>=limit)break;}}'
            'return {len:len,scanned:cnt,out:out,mode:"full",step:step};})()'
            % (int(mem_idx), _json.dumps(str(wtype)), 'true' if unknown else 'false',
               int(limit), int(sample), int(size), 'true' if byte_step else 'false',
               '1e-3', prevj, _json.dumps(compare or ''), tv))
        return js

    def _wasm_scan(self, mem_idx, wtype, value=None, prev=None, compare=None,
                   unknown=False, byte_step=False, limit=2000, sample=20000):
        """扫描/过滤 WASM 线性内存。
        prev: [(off, oldval)] 上次结果（含旧值，供变动对比）
        compare: None(精确) / unchanged / changed / increased / decreased
        unknown: 未知初值 → 均匀采样（内存太大无法全量保存）
        返回 (meta, hits)；hits=[(off, val)]；失败返回 (None, 错误文本)"""
        import json as _json
        if wtype not in WASM_TYPE_SIZE:
            return None, '不支持的数据类型: %s' % wtype
        js = self._wasm_scan_js(mem_idx, wtype, value=value, prev=prev, compare=compare,
                                unknown=unknown, byte_step=byte_step, limit=limit, sample=sample)
        ok, val, err = self._wasm_exec_js(js, timeout=30)
        if not ok:
            return None, err
        if not isinstance(val, dict):
            return None, '扫描返回异常（内存可能已被释放）'
        if val.get('err'):
            return None, str(val.get('err'))
        hits = [(h.get('o', 0), h.get('v')) for h in (val.get('out') or [])]
        meta = {'len': val.get('len', 0), 'scanned': val.get('scanned', 0),
                'mode': val.get('mode', ''), 'step': val.get('step', 0)}
        return meta, hits

    def _wasm_segs(self, mem_idx, wtype, off):
        """WASM 地址 → 统一路径段（供写入/锁定复用）"""
        return ['__wasm', int(mem_idx), str(wtype), int(off)]

    def _wasm_label(self, mem_idx, wtype, off):
        return 'W#%d %s 0x%08X' % (int(mem_idx), wtype, int(off))

    def _wasm_fmt_val(self, v, wtype):
        try:
            if v is None:
                return ''
            if wtype in ('f32', 'f64'):
                s = '%.6f' % float(v)
                return s.rstrip('0').rstrip('.') if '.' in s else s
            f = float(v)
            return str(int(f)) if f.is_integer() else str(v)
        except Exception:
            return str(v)

    def _create_wasm_win(self):
        """WASM 线性内存扫描窗口（独立于 JS 变量修改器，互不干扰）"""
        import tkinter.messagebox as _mb
        if getattr(self, 'wasm_win', None) is not None:
            try:
                if self.wasm_win.winfo_exists():
                    self.wasm_win.deiconify()
                    self.wasm_win.lift()
                    self.wasm_win.focus_set()
                    return
            except Exception:
                pass
        win = tk.Toplevel(self.root)
        self.wasm_win = win
        win.title('WASM 内存扫描')
        win.geometry('660x640+340+40')
        self.wasm_mems = getattr(self, 'wasm_mems', []) or []
        self.wasm_hits = getattr(self, 'wasm_hits', []) or []
        self.wasm_locks = getattr(self, 'wasm_locks', []) or []

        # ---- 第一行：内存选择 ----
        f1 = ttk.Frame(win)
        f1.pack(fill='x', padx=6, pady=(6, 3))
        ttk.Label(f1, text='线性内存:').pack(side='left')
        self.wasm_mem_var = tk.StringVar(value='未检测')
        self.wasm_mem_cb = ttk.Combobox(f1, textvariable=self.wasm_mem_var, width=26, state='readonly')
        self.wasm_mem_cb.pack(side='left', padx=3)
        ttk.Button(f1, text='刷新内存', width=8, command=lambda: self._wasm_refresh_mem()).pack(side='left', padx=2)
        ttk.Button(f1, text='重新注入', width=8,
                   command=lambda: self._wasm_refresh_mem(force=True)).pack(side='left', padx=2)

        # ---- 第二行：类型 + 数值 + 首次/再次 ----
        f2 = ttk.Frame(win)
        f2.pack(fill='x', padx=6, pady=2)
        ttk.Label(f2, text='类型:').pack(side='left')
        self.wasm_type_var = tk.StringVar(value='i32')
        ttk.Combobox(f2, textvariable=self.wasm_type_var, values=list(WASM_TYPES),
                     width=5, state='readonly').pack(side='left', padx=2)
        ttk.Label(f2, text='数值:').pack(side='left', padx=(8, 0))
        self.wasm_value_var = tk.StringVar(value='100')
        ttk.Entry(f2, textvariable=self.wasm_value_var, width=11).pack(side='left', padx=2)
        ttk.Button(f2, text='首次扫描', width=8, command=lambda: self._wasm_do_scan('first')).pack(side='left', padx=2)
        ttk.Button(f2, text='再次扫描', width=8, command=lambda: self._wasm_do_scan('next')).pack(side='left', padx=2)

        # ---- 第三行：未知初值 / 变动过滤 ----
        f3 = ttk.Frame(win)
        f3.pack(fill='x', padx=6, pady=2)
        ttk.Button(f3, text='未知初值', width=8, command=lambda: self._wasm_do_scan('unknown')).pack(side='left')
        ttk.Button(f3, text='未变动', width=6, command=lambda: self._wasm_do_scan('cmp', 'unchanged')).pack(side='left', padx=1)
        ttk.Button(f3, text='已变动', width=6, command=lambda: self._wasm_do_scan('cmp', 'changed')).pack(side='left', padx=1)
        ttk.Button(f3, text='增加', width=5, command=lambda: self._wasm_do_scan('cmp', 'increased')).pack(side='left', padx=1)
        ttk.Button(f3, text='减少', width=5, command=lambda: self._wasm_do_scan('cmp', 'decreased')).pack(side='left', padx=1)
        self.wasm_step_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(f3, text='逐字节', variable=self.wasm_step_var).pack(side='left', padx=6)
        ttk.Button(f3, text='清空', width=5, command=self._wasm_clear).pack(side='left', padx=2)

        self.wasm_status_var = tk.StringVar(value='尚未扫描')
        ttk.Label(win, textvariable=self.wasm_status_var, style='Muted.TLabel').pack(anchor='w', padx=8, pady=(2, 0))

        # ---- 结果列表 ----
        mid = ttk.Frame(win)
        mid.pack(fill='both', expand=True, padx=6, pady=(3, 0))
        self.wasm_tree = ttk.Treeview(mid, columns=('addr', 'type', 'value'), show='headings', height=14)
        self.wasm_tree.heading('addr', text='地址')
        self.wasm_tree.heading('type', text='类型')
        self.wasm_tree.heading('value', text='当前值')
        self.wasm_tree.column('addr', width=120, anchor='w')
        self.wasm_tree.column('type', width=50, anchor='center')
        self.wasm_tree.column('value', width=140, anchor='center')
        vsb = ttk.Scrollbar(mid, orient='vertical', command=self.wasm_tree.yview)
        self.wasm_tree.configure(yscrollcommand=vsb.set)
        vsb.pack(side='right', fill='y')
        self.wasm_tree.pack(side='left', fill='both', expand=True)
        self.wasm_tree.bind('<Double-1>', lambda e: self._wasm_add_lock(True))

        # ---- 锁定列表 ----
        lf = ttk.LabelFrame(win, text='锁定条目（点启用列切换启用/暂停，双击改值）')
        lf.pack(fill='both', expand=True, padx=6, pady=(4, 0))
        self.wasm_lock_tree = ttk.Treeview(lf, columns=('addr', 'value'), show='tree headings', height=5)
        self.wasm_lock_tree.heading('#0', text='启用')
        self.wasm_lock_tree.heading('addr', text='地址')
        self.wasm_lock_tree.heading('value', text='锁定值')
        self.wasm_lock_tree.column('#0', width=46, anchor='center')
        self.wasm_lock_tree.column('addr', width=150)
        self.wasm_lock_tree.column('value', width=110, anchor='center')
        self.wasm_lock_tree.pack(fill='both', expand=True)
        self.wasm_lock_tree.bind('<Button-1>', self._wasm_toggle_lock_click)
        self.wasm_lock_tree.bind('<Double-1>', self._wasm_edit_lock_value)

        # ---- 底部：新值 + 写入/锁定 ----
        bot = ttk.Frame(win)
        bot.pack(fill='x', padx=6, pady=5)
        ttk.Label(bot, text='新值:').pack(side='left')
        self.wasm_newval_var = tk.StringVar(value='999999')
        ttk.Entry(bot, textvariable=self.wasm_newval_var, width=10).pack(side='left', padx=2)
        ttk.Button(bot, text='写入', width=5, command=self._wasm_write_selected).pack(side='left', padx=1)
        ttk.Button(bot, text='锁定', width=5, command=lambda: self._wasm_add_lock(True)).pack(side='left', padx=1)
        ttk.Button(bot, text='解锁选中', width=8, command=self._wasm_unlock_selected).pack(side='left', padx=1)
        self.wasm_lock_var = tk.StringVar(value='未锁定')
        ttk.Label(bot, textvariable=self.wasm_lock_var, foreground='#c0392b').pack(side='left', padx=6)

        win.protocol('WM_DELETE_WINDOW', self._wasm_close)
        self._apply_widget_theme(win)
        self.root.after(300, self._wasm_restore_state)

    def _wasm_refresh_mem(self, force=False, silent=False):
        """探测并列出页面里的 WASM 线性内存（silent=True 时不弹窗，用于后台自动探测）"""
        import tkinter.messagebox as _mb
        if force:
            try:
                self._wasm_exec_js('window.__wgWasm=null;true;', timeout=10)
            except Exception:
                pass
        mems, err = self._wasm_boot()
        if mems is None:
            self.wasm_mems = []
            try:
                self.wasm_mem_cb['values'] = []
                self.wasm_mem_var.set('未检测到 WASM 内存')
            except Exception:
                pass
            if silent:
                return []
            _mb.showwarning('提示',
                            '未检测到 WASM 内存：%s\n\n'
                            '请先启动浏览器模式并打开网页游戏，再点「刷新内存」。\n'
                            '（部分 Unity/Emscripten 游戏需等加载完成再探测）' % err,
                            parent=self.wasm_win)
            return []
        self.wasm_mems = mems
        labels = ['#%d · %s · %.1f MB' % (i, ('WASM' if k == 'wasm' else 'Buffer'), n / 1048576.0)
                  for (i, n, k) in mems]
        try:
            self.wasm_mem_cb['values'] = labels
            cur = self.wasm_mem_cb.current()
            if cur < 0 or cur >= len(labels):
                self.wasm_mem_cb.current(0)
        except Exception:
            pass
        self._log('WASM内存探测: %d 块' % len(mems))
        return mems

    def _wasm_cur_mem_idx(self):
        idx = None
        try:
            i = self.wasm_mem_cb.current()
            if 0 <= i < len(self.wasm_mems):
                idx = self.wasm_mems[i][0]
        except Exception:
            idx = None
        if idx is None and self.wasm_mems:
            idx = self.wasm_mems[0][0]
        return idx

    def _wasm_do_scan(self, mode, compare=None):
        """mode: first / next / unknown / cmp（cmp 需给 compare）"""
        import tkinter.messagebox as _mb
        if getattr(self, '_wasm_scanning', False):
            return
        self._wasm_scanning = True
        try:
            if not getattr(self, 'wasm_mems', None):
                if not self._wasm_refresh_mem(silent=True):
                    _mb.showwarning('提示',
                                    '未检测到 WASM 内存。\n请先启动浏览器模式、打开网页游戏，再点「刷新内存」。',
                                    parent=self.wasm_win)
                    return
            mi = self._wasm_cur_mem_idx()
            if mi is None:
                _mb.showwarning('提示', '请先选择要扫描的内存块', parent=self.wasm_win)
                return
            wt = self.wasm_type_var.get().strip()
            byte_step = bool(self.wasm_step_var.get())
            value, unknown, prev = None, False, None
            if mode == 'unknown':
                unknown = True
            else:
                txt = (self.wasm_value_var.get() or '').strip()
                if txt:
                    try:
                        value = float(txt)
                        if wt not in ('f32', 'f64') and float(value).is_integer():
                            value = int(value)
                    except Exception:
                        value = None
                if mode != 'cmp' and value is None:
                    _mb.showwarning('提示', '请输入要搜索的数值', parent=self.wasm_win)
                    return
            if mode == 'next' or mode == 'cmp':
                if not self.wasm_hits:
                    _mb.showwarning('提示', '请先做一次「首次扫描」或「未知初值」', parent=self.wasm_win)
                    return
                prev = [(h[2], h[3]) for h in self.wasm_hits]
            self.wasm_status_var.set('扫描中…')
            try:
                self.wasm_win.update_idletasks()
            except Exception:
                pass
            meta, res = self._wasm_scan(mi, wt, value=value, prev=prev, compare=compare,
                                        unknown=unknown, byte_step=byte_step)
            if meta is None:
                self.wasm_status_var.set('扫描失败')
                _mb.showwarning('提示', '扫描失败：%s' % res, parent=self.wasm_win)
                return
            self.wasm_hits = [(mi, wt, int(o), v) for (o, v) in res]
            self._wasm_fill()
            extra = ''
            if meta.get('mode') == 'sample':
                extra = '（均匀采样，步长%d字节，请继续用变动过滤收敛）' % meta.get('step', 0)
            elif meta.get('mode') == 'full' and len(res) >= 2000:
                extra = '（结果已达 2000 上限，请用「再次扫描」继续收敛）'
            self.wasm_status_var.set('命中 %d 个 / 扫描 %d 个地址%s'
                                     % (len(res), meta.get('scanned', 0), extra))
            self._wasm_save_state()
        finally:
            self._wasm_scanning = False

    def _wasm_fill(self):
        try:
            for i in self.wasm_tree.get_children():
                self.wasm_tree.delete(i)
            for (mi, wt, o, v) in self.wasm_hits[:3000]:
                self.wasm_tree.insert('', 'end', values=('0x%08X' % o, wt, self._wasm_fmt_val(v, wt)))
        except Exception:
            pass

    def _wasm_selected(self):
        import tkinter.messagebox as _mb
        sel = self.wasm_tree.selection()
        if not sel:
            _mb.showwarning('提示', '请先在结果列表中选中一个地址', parent=self.wasm_win)
            return None
        try:
            row = self.wasm_tree.index(sel[0])
        except Exception:
            row = -1
        if row < 0 or row >= len(self.wasm_hits):
            _mb.showwarning('提示', '结果已失效，请重新扫描', parent=self.wasm_win)
            return None
        return self.wasm_hits[row]

    def _wasm_read_newval(self, wtype):
        txt = (self.wasm_newval_var.get() or '').strip()
        try:
            v = float(txt)
            if wtype not in ('f32', 'f64') and float(v).is_integer():
                v = int(v)
            return v
        except Exception:
            return None

    def _wasm_write_selected(self):
        import tkinter.messagebox as _mb
        h = self._wasm_selected()
        if not h:
            return
        mi, wt, off, _old = h
        value = self._wasm_read_newval(wt)
        if value is None:
            _mb.showwarning('提示', '请输入有效的新值', parent=self.wasm_win)
            return
        self._wasm_boot()
        ok, msg = self._ai_ec_edit(self._wasm_segs(mi, wt, off), value)
        self._log('WASM写入 %s = %s → %s' % (self._wasm_label(mi, wt, off), value, msg))
        _mb.showinfo('结果', msg, parent=self.wasm_win)

    def _wasm_add_lock(self, enable=True):
        """把选中地址加入/更新锁定（每 50ms 重写，抗游戏每帧覆盖）"""
        import tkinter.messagebox as _mb
        h = self._wasm_selected()
        if not h:
            return
        mi, wt, off, _old = h
        value = self._wasm_read_newval(wt)
        if value is None:
            _mb.showwarning('提示', '请输入有效的锁定值', parent=self.wasm_win)
            return
        self._wasm_boot()
        segs = self._wasm_segs(mi, wt, off)
        key = '__wasm.%d.%s.%d' % (mi, wt, off)
        label = self._wasm_label(mi, wt, off)
        for item in self.wasm_locks:
            if item['key'] == key:
                item['value'] = value
                item['enabled'] = enable
                self._ai_ec_lock(segs, value, enable, key)
                break
        else:
            self.wasm_locks.append({'mi': mi, 't': wt, 'off': off, 'segs': segs,
                                    'value': value, 'key': key, 'label': label, 'enabled': enable})
            self._ai_ec_lock(segs, value, enable, key)
        self._wasm_locks_refresh()
        self._log('WASM锁定 %s = %s（%s，共%d项）'
                  % (label, value, '已启用' if enable else '已暂停', len(self.wasm_locks)))
        self._wasm_save_state()

    def _wasm_locks_refresh(self):
        try:
            for i in self.wasm_lock_tree.get_children():
                self.wasm_lock_tree.delete(i)
            if not self.wasm_locks:
                self.wasm_lock_var.set('未锁定')
                return
            self._ec_check_images()
            for item in self.wasm_locks:
                img = self._chk_on if item.get('enabled', True) else self._chk_off
                self.wasm_lock_tree.insert('', 'end', image=img,
                                           values=(item.get('label', item['key']), item['value']))
            active = sum(1 for x in self.wasm_locks if x.get('enabled', True))
            self.wasm_lock_var.set('已锁定 %d/%d 项' % (active, len(self.wasm_locks)))
        except Exception:
            pass

    def _wasm_lock_idx_by_iid(self, iid):
        if not iid:
            return -1
        try:
            rows = self.wasm_lock_tree.get_children()
            if iid in rows:
                return rows.index(iid)
            return int(iid[1:]) - 1
        except Exception:
            return -1

    def _wasm_toggle_lock_click(self, e):
        row = self.wasm_lock_tree.identify_row(e.y)
        col = self.wasm_lock_tree.identify_column(e.x)
        if not row or col != '#0':
            return
        idx = self._wasm_lock_idx_by_iid(row)
        if idx < 0 or idx >= len(self.wasm_locks):
            return
        item = self.wasm_locks[idx]
        item['enabled'] = not item.get('enabled', True)
        if item['enabled']:
            self._wasm_boot()
        self._ai_ec_lock(item['segs'], item['value'], item['enabled'], item['key'])
        self._wasm_locks_refresh()
        self._wasm_save_state()

    def _wasm_edit_lock_value(self, e=None):
        import tkinter.simpledialog as _sd
        import tkinter.messagebox as _mb
        try:
            if e is None:
                sel = self.wasm_lock_tree.selection()
                if not sel:
                    return
                iid = sel[0]
            else:
                if self.wasm_lock_tree.identify_column(e.x) == '#0':
                    return
                iid = self.wasm_lock_tree.identify_row(e.y)
                if not iid:
                    return
            idx = self._wasm_lock_idx_by_iid(iid)
            if idx < 0 or idx >= len(self.wasm_locks):
                return
            item = self.wasm_locks[idx]
            newv = _sd.askstring('修改锁定值',
                                 '地址: %s（%s）\n当前锁定值: %s\n\n新锁定值:'
                                 % (item.get('label', item['key']), item['t'], item['value']),
                                 initialvalue=str(item['value']), parent=self.wasm_win)
            if newv is None:
                return
            try:
                v = float(newv.strip())
                if item['t'] not in ('f32', 'f64') and float(v).is_integer():
                    v = int(v)
            except Exception:
                _mb.showwarning('提示', '请输入有效数值', parent=self.wasm_win)
                return
            item['value'] = v
            if item.get('enabled', True):
                self._wasm_boot()
                self._ai_ec_lock(item['segs'], v, True, item['key'])
            self._wasm_locks_refresh()
            self._wasm_save_state()
            self._log('WASM锁定值修改: %s = %s' % (item.get('label', item['key']), v))
        except Exception as ex:
            self._log('WASM改值失败: %s' % ex)

    def _wasm_unlock_selected(self):
        import tkinter.messagebox as _mb
        sel = self.wasm_lock_tree.selection()
        if not sel:
            _mb.showinfo('提示', '请先在下方锁定列表中选中要解锁的条目', parent=self.wasm_win)
            return
        idx = self._wasm_lock_idx_by_iid(sel[0])
        if idx < 0 or idx >= len(self.wasm_locks):
            return
        item = self.wasm_locks.pop(idx)
        self._ai_ec_lock(item['segs'], item['value'], False, item['key'])
        self._wasm_locks_refresh()
        self._wasm_save_state()
        self._log('WASM解锁: %s（剩余%d项）' % (item.get('label', item['key']), len(self.wasm_locks)))

    def _wasm_clear(self):
        self.wasm_hits = []
        self._wasm_fill()
        self.wasm_status_var.set('已清空')
        try:
            self.cfg.pop('wasm_hits', None)
            save_config(self.cfg)
        except Exception:
            pass

    def _wasm_close(self):
        """关闭=隐藏，锁定继续生效"""
        try:
            self.wasm_win.withdraw()
        except Exception:
            pass

    def _wasm_save_state(self):
        try:
            if self.wasm_hits:
                self.cfg['wasm_hits'] = [[int(m), str(t), int(o), v] for (m, t, o, v) in self.wasm_hits[:3000]]
            else:
                self.cfg.pop('wasm_hits', None)
            if self.wasm_locks:
                self.cfg['wasm_locks'] = [{'mi': int(x['mi']), 't': str(x['t']), 'off': int(x['off']),
                                           'value': x['value'], 'enabled': bool(x.get('enabled', True))}
                                          for x in self.wasm_locks]
            else:
                self.cfg.pop('wasm_locks', None)
            save_config(self.cfg)
        except Exception:
            pass

    def _wasm_restore_state(self):
        """重开窗口时恢复上次结果与锁定（页面刷新后需先探测内存）"""
        try:
            hits = self.cfg.get('wasm_hits') or []
            self.wasm_hits = []
            for h in hits:
                try:
                    self.wasm_hits.append((int(h[0]), str(h[1]), int(h[2]), h[3]))
                except Exception:
                    pass
            locks = self.cfg.get('wasm_locks') or []
            self.wasm_locks = []
            if locks:
                self._wasm_boot()
            for lk in locks:
                try:
                    mi, wt, off = int(lk['mi']), str(lk['t']), int(lk['off'])
                    segs = self._wasm_segs(mi, wt, off)
                    val = lk.get('value', 0)
                    enabled = bool(lk.get('enabled', True))
                    key = '__wasm.%d.%s.%d' % (mi, wt, off)
                    if enabled:
                        self._ai_ec_lock(segs, val, True, key)
                    self.wasm_locks.append({'mi': mi, 't': wt, 'off': off, 'segs': segs,
                                            'value': val, 'key': key,
                                            'label': self._wasm_label(mi, wt, off), 'enabled': enabled})
                except Exception:
                    pass
            self._wasm_fill()
            self._wasm_locks_refresh()
            if self.wasm_hits:
                self.wasm_status_var.set('已恢复 %d 个地址 / %d 个锁定' % (len(self.wasm_hits), len(self.wasm_locks)))
            self.wasm_mems = getattr(self, 'wasm_mems', []) or []
            if not self.wasm_mems:
                self._wasm_refresh_mem(silent=True)
        except Exception:
            pass

    def _close_settings(self):
        """关闭设置窗口并保存设置"""
        try:
            self._dir_remember(self.dir_var.get())
        except Exception:
            pass
        self._save_settings()
        if self.settings_win is not None:
            try:
                self.settings_win.destroy()
            except Exception:
                pass
        self.settings_win = None
        self.dir_combo = None

    def _bl_refresh(self):
        """刷新黑名单计数显示。"""
        try:
            n = len(self._bl_list())
        except Exception:
            n = 0
        if getattr(self, '_bl_info', None) is not None:
            if n:
                self._bl_info.configure(text='已过滤 %d 种内容' % n)
            else:
                self._bl_info.configure(
                    text='（未设置）' if not getattr(self, 'dnd_ok', False)
                    else '拖图或图片链接进来即可永久过滤')

    def _bl_add_paths(self, paths):
        """把若干文件加入黑名单。返回成功数。"""
        ok = 0
        for p in paths:
            if not os.path.isfile(p):
                continue
            digest, err = self._bl_add_file(p)
            if err:
                self._log('黑名单添加失败 %s: %s' % (os.path.basename(p), err))
            else:
                ok += 1
                self._log('黑名单 +1: %s  (内容指纹 %s) —— %s'
                          % (os.path.basename(p), digest[:10],
                             getattr(self, '_bl_last_note', '相同内容的图以后一律跳过')))
        self._bl_refresh()
        return ok

    def _bl_on_drop(self, event):
        """拖放事件：文件按内容加入黑名单；链接按地址加入（v3.1.43 新增）。"""
        try:
            data = event.data
            if isinstance(data, str):
                try:
                    paths = list(self.root.tk.splitlist(data))
                except Exception:
                    paths = [data]
            else:
                paths = list(data)
            paths = [p for p in paths if p]
            urls = [p for p in paths if p.lower().startswith(('http://', 'https://'))]
            files = [p for p in paths if p not in urls]
            if urls:
                self._bl_add_urls(urls)
            if files:
                n = self._bl_add_paths(files)
                if n:
                    self._log('已从拖放添加 %d 个过滤样本' % n)
        except Exception as e:
            self._log('拖放处理失败: %s' % e)

    def _bl_add_urls(self, urls):
        """直接把图片地址加入黑名单 —— 不需要本地文件，下载前就能拦住。"""
        import time
        conn = self._hashdb(None)
        if not conn:
            self._log('无法打开黑名单库，链接未添加')
            return 0
        ok = 0
        for u in urls:
            k = self._bl_norm_url(u)
            if not k:
                continue
            try:
                conn.execute('INSERT OR REPLACE INTO bl '
                             '(hash,name,added,url,raw_hash,path_key) VALUES (?,?,?,?,?,?)',
                             ('url:' + k, os.path.basename(k), time.time(), u, None, k))
                ok += 1
                self._log('黑名单 +1(地址): %s —— 该地址以后不再下载' % u[:100])
            except Exception as e:
                self._log('添加地址失败 %s: %s' % (u[:60], e))
        try:
            conn.commit()
        except Exception:
            pass
        self._bl_refresh()
        return ok

    def _bl_pick_files(self):
        """按钮方式选择样本文件（拖放不可用时的备选）。"""
        try:
            from tkinter import filedialog as _fd
            paths = _fd.askopenfilenames(
                title='选择要永久过滤的图片（相同内容将不再下载）',
                filetypes=[('图片/视频', '*.jpg *.jpeg *.png *.webp *.avif *.gif '
                                        '*.mp4 *.webm *.mov *.m4v'),
                           ('所有文件', '*.*')])
            if not paths:
                return
            n = self._bl_add_paths(list(paths))
            if n:
                self._log('已添加 %d 个过滤样本' % n)
        except Exception as e:
            self._log('选择文件失败: %s' % e)

    def _bl_remove_selected(self):
        """移除黑名单条目（若已选中文本框内容则按内容移除，否则清空提示）。"""
        try:
            sel = self._bl_drop.cget('text')
        except Exception:
            sel = ''
        if sel and sel.strip().startswith('已移除'):
            self._bl_info.configure(text='已移除 1 条')
            return
        self._log('提示：在日志里查看要移除的内容指纹，或直接点「清空」')

    def _bl_clear_all(self):
        self._bl_clear()
        self._log('已清空过滤黑名单')
        self._bl_refresh()

    def _hashdb(self, save_dir):
        """按内容哈希去重的持久化库（v3.1.39）。

        - 位置：%LOCALAPPDATA%\\WebGrabber\\hashes\\hashes_<md5(save_dir)[:12]>.db（按保存目录隔离）
        - 记录 (hash, path, size)：命中重复时**先确认库里那个文件还在且大小一致**才判重复，
          这样即使用户清空过下载目录、哈希库还在，也不会把整个目录判成"全是重复"而拒绝保存。
        """
        # v3.1.43：按 save_dir 分别缓存连接。下载循环里「全局黑名单库」与
        # 「保存目录判重库」会被交替访问，单连接缓存会导致每张图开关两次库。
        cache = getattr(self, '_hashdb_cache', None)
        if cache is None:
            cache = {}
            self._hashdb_cache = cache
        ck = '__global__' if save_dir is None else str(save_dir)
        if ck in cache:
            return cache[ck]
        try:
            import sqlite3
            import hashlib
            base = os.path.join(os.environ.get('LOCALAPPDATA', os.path.expanduser('~')),
                                'WebGrabber', 'hashes')
            os.makedirs(base, exist_ok=True)
            key = hashlib.md5((save_dir or 'default').encode('utf-8')).hexdigest()[:12]
            conn = sqlite3.connect(os.path.join(base, 'hashes_%s.db' % key))
            conn.execute('CREATE TABLE IF NOT EXISTS h ('
                         'hash TEXT PRIMARY KEY, path TEXT, size INTEGER)')
            conn.execute('CREATE TABLE IF NOT EXISTS bl ('
                         'hash TEXT PRIMARY KEY, name TEXT, added REAL)')
            # v3.1.43：黑名单要能"下载前拦截"，必须知道样本对应的来源 URL 和原始字节哈希
            for ddl in ('ALTER TABLE bl ADD COLUMN url TEXT',
                        'ALTER TABLE bl ADD COLUMN raw_hash TEXT',
                        'ALTER TABLE bl ADD COLUMN path_key TEXT'):
                try:
                    conn.execute(ddl)
                except Exception:
                    pass
            # seen：本地最终文件 md5 -> 下载时的原始内容 md5 + 来源 URL
            # 拖进来的样本是"落盘后的文件"，而站点判黑名单用的是"下载到的原始字节"，
            # 转格式/改扩展名后两者不一致，靠这张表把两边接起来。
            conn.execute('CREATE TABLE IF NOT EXISTS seen ('
                         'file_hash TEXT PRIMARY KEY, raw_hash TEXT, url TEXT, '
                         'path_key TEXT, added REAL)')
            conn.execute('CREATE INDEX IF NOT EXISTS idx_seen_path ON seen(path_key)')
            conn.commit()
            self._hashdb_conn = conn
            self._hashdb_key = save_dir
            cache[ck] = conn
            return conn
        except Exception:
            return None

    def _dup_exists(self, save_dir, digest, size):
        """该内容是否已保存过（且原文件仍在）。命中返回旧路径，否则 None。"""
        conn = self._hashdb(save_dir)
        if not conn:
            return None
        try:
            row = conn.execute('SELECT path, size FROM h WHERE hash=?', (digest,)).fetchone()
        except Exception:
            return None
        if not row:
            return None
        old_path, old_size = row
        try:
            if old_path and os.path.isfile(old_path) and abs(os.path.getsize(old_path) - size) < 1:
                return old_path
        except OSError:
            pass
        return None

    def _dup_record(self, save_dir, digest, filepath, size, url=None, raw_digest=None):
        """登记一条"已保存"记录；带 url 时同时登记「文件md5 -> 原始md5 + 来源URL」"""
        conn = self._hashdb(save_dir)
        if not conn:
            return
        try:
            conn.execute('INSERT OR REPLACE INTO h VALUES (?,?,?)', (digest, filepath, size))
            conn.commit()
        except Exception:
            pass
        if not url:
            return
        try:
            g = self._hashdb(None)
            if g:
                g.execute('INSERT OR REPLACE INTO seen VALUES (?,?,?,?,?)',
                          (digest, raw_digest or digest, url, self._bl_norm_url(url),
                           time.time()))
                g.commit()
        except Exception:
            pass

    def _bl_list(self):
        """返回过滤黑名单 [(hash, name, added)]（内容相同的图一律不下载）。"""
        conn = self._hashdb(None)
        if not conn:
            return []
        try:
            return list(conn.execute('SELECT hash, name, added FROM bl ORDER BY added DESC'))
        except Exception:
            return []

    def _bl_add_file(self, path):
        """把一个文件加入过滤黑名单（按内容 MD5）。返回 (hash, err)。

        v3.1.43：拖进来的通常是「程序已经存好的成品文件」，而站点判黑名单用的是
        「下载到的原始字节」——中间只要转过格式（webp→jpg）或改过扩展名，两个 md5 就永远对不上，
        于是永远拦不住。所以这里反查 seen 表：能查到来历时，把原始哈希 + 来源 URL 一起登记，
        下次同一个 URL 在发请求之前就被跳过（不耗流量）。
        """
        import hashlib
        import time
        try:
            with open(path, 'rb') as f:
                digest = hashlib.md5(f.read()).hexdigest()
        except Exception as e:
            return None, '读取失败：%s' % e
        conn = self._hashdb(None)
        if not conn:
            return None, '无法打开黑名单库'
        raw, url, pkey = digest, None, None
        try:
            row = conn.execute('SELECT raw_hash, url, path_key FROM seen WHERE file_hash=?',
                               (digest,)).fetchone()
            if row:
                raw = row[0] or digest
                url = row[1]
                pkey = row[2]
        except Exception:
            pass
        try:
            ts = time.time()
            conn.execute('INSERT OR REPLACE INTO bl '
                         '(hash,name,added,url,raw_hash,path_key) VALUES (?,?,?,?,?,?)',
                         (digest, os.path.basename(path), ts, url, raw, pkey))
            # 原始字节哈希也登记一条：下载时算的是原始 content，用它才命中
            if raw and raw != digest:
                conn.execute('INSERT OR REPLACE INTO bl '
                             '(hash,name,added,url,raw_hash,path_key) VALUES (?,?,?,?,?,?)',
                             (raw, os.path.basename(path) + ' [原始]', ts, url, raw, pkey))
            conn.commit()
        except Exception as e:
            return None, str(e)
        # 给调用方一句人话，说明这个样本到底是"能提前拦"还是"只能事后比"
        if pkey or url:
            self._bl_last_note = '已绑定来源 %s，下次同地址直接跳过（不发请求）' % (
                (pkey or url)[:60])
        else:
            self._bl_last_note = ('未找到来源地址（不是本程序下载的？）—— '
                                  '只能按内容比对，站点图与本地文件字节不同就拦不住')
        return digest, None

    def _bl_remove(self, digest):
        conn = self._hashdb(None)
        if not conn:
            return
        try:
            conn.execute('DELETE FROM bl WHERE hash=?', (digest,))
            conn.commit()
        except Exception:
            pass

    def _bl_clear(self):
        conn = self._hashdb(None)
        if not conn:
            return
        try:
            conn.execute('DELETE FROM bl')
            conn.commit()
        except Exception:
            pass

    def _bl_blocked(self, digest):
        """该内容是否在过滤黑名单里。"""
        conn = self._hashdb(None)
        if not conn:
            return False
        try:
            r = conn.execute('SELECT 1 FROM bl WHERE hash=?', (digest,)).fetchone()
            return bool(r)
        except Exception:
            return False

    # ===== v3.1.43：URL 级黑名单（在发请求之前就跳过，真正省流量）=====
    @staticmethod
    def _bl_norm_url(url):
        """把图片地址归一成可比的 key：去协议/域名/query，去掉尺寸后缀与扩展名。

        /photos/001a0cb420728/0001_600x0.webp 与 /photos/001a0cb420728/0001.jpg
        归一后都是 /photos/001a0cb420728/0001 —— 预览图和原图能对上同一个样本。
        """
        import re
        from urllib.parse import urlparse
        try:
            p = urlparse(url or '').path or (url or '')
        except Exception:
            p = url or ''
        p = (p or '').lower()
        if not p:
            return ''
        p = re.sub(r'[?#].*$', '', p)
        p = re.sub(r'(_\d+x\d+)?\.(jpe?g|png|webp|avif|gif|bmp'
                   r'|mp4|m4v|mov|webm|mkv)$', '', p)
        return p

    def _bl_url_keys(self):
        """黑名单里已绑定来源地址的归一 key 集合。"""
        conn = self._hashdb(None)
        if not conn:
            return set()
        keys = set()
        try:
            for row in conn.execute('SELECT path_key FROM bl'):
                if row and row[0]:
                    keys.add(row[0])
        except Exception:
            pass
        return keys

    def _logfile(self):
        """日志文件路径（按天分文件，超约 8MB 自动改名 .log.1）。

        v3.1.36 起日志落盘，助手/排障可直接读文件，无需用户手动复制。
        """
        if getattr(self, '_logfile_path', None):
            return self._logfile_path
        try:
            d = os.path.join(os.environ.get('LOCALAPPDATA', os.path.expanduser('~')),
                             'WebGrabber', 'logs')
            os.makedirs(d, exist_ok=True)
            p = os.path.join(d, 'webgrabber_%s.log' % time.strftime('%Y%m%d'))
            if os.path.exists(p) and os.path.getsize(p) > 8 * 1024 * 1024:
                os.replace(p, p + '.1')
            self._logfile_path = p
        except Exception:
            self._logfile_path = None
        return self._logfile_path

    def _log(self, msg):
        """输出日志（同时写入界面与日志文件）

        v4.2.15 重写。日志是全程序唯一被「工作线程」高频调用的 UI 入口，旧实现两条都踩线：

          1) 直接 insert / see / update_idletasks —— 每一行都是一次跨线程 Tk 调用。
             主线程正在 after 回调 / 对话框里时，Tcl 会抛
             ``RuntimeError: main thread is not in main loop``。
             这个异常顺着调用栈冒进抓取层，被当成「抓不到页面」→ 整帖图全丢，
             用户看到的就是「每个图库都抓不全」。
          2) update_idletasks 每行一次 —— 3.5 万行日志 = 3.5 万次强制重绘，
             这是「感觉比打开网页还慢」的主要来源。

        现在：工作线程只入队 + 写文件（两把锁），UI 由主线程每 120ms 批量刷一次。
        """
        timestamp = time.strftime('%H:%M:%S')
        line = '[%s] %s\n' % (timestamp, msg)
        # 落盘：多线程共用一把锁，避免行被撕开 / 与按天改名的 replace 打架
        try:
            fp = self._logfile()
            if fp:
                with _LOG_FILE_LOCK:
                    with open(fp, 'a', encoding='utf-8') as f:
                        f.write(line)
        except Exception:
            pass
        # 主线程：直接写控件（不再每次 update_idletasks）
        if threading.current_thread() is threading.main_thread():
            try:
                self.log_text.insert('end', line)
                self.log_text.see('end')
            except Exception:
                pass
            return
        # 工作线程：只入队，绝不碰控件
        with _LOG_Q_LOCK:
            _LOG_QUEUE.append(line)
            if len(_LOG_QUEUE) > 6000:
                del _LOG_QUEUE[:1500]      # 极端刷屏时丢最老的，别把内存吃爆
        self._ensure_log_pump()

    def _ensure_log_pump(self):
        """在主线程挂一个节拍，把工作线程攒下的日志批量刷到界面上（只挂一次）"""
        if getattr(self, '_log_pump_on', False):
            return
        self._log_pump_on = True
        try:
            self.root.after(120, self._log_pump_tick)
        except Exception:
            self._log_pump_on = False

    def _log_pump_tick(self):
        """主线程：取走队列里的日志一次性插入（每 120ms 一拍）"""
        chunk = ''
        try:
            with _LOG_Q_LOCK:
                if _LOG_QUEUE:
                    chunk = ''.join(_LOG_QUEUE)
                    del _LOG_QUEUE[:]
        except Exception:
            chunk = ''
        if chunk:
            try:
                self.log_text.insert('end', chunk)
                self.log_text.see('end')
                self.log_text.update_idletasks()
            except Exception:
                pass
        try:
            self.root.after(120, self._log_pump_tick)
        except Exception:
            self._log_pump_on = False

    def _clean_url(self, url):
        """清理网址：去空白 + 去掉粘贴时带进来的尾部中文（如从对话复制时带的"的图"等）"""
        import re as _re
        if not url:
            return url
        url = url.strip()
        # 去掉末尾连续非ASCII字符（中文说明文字）
        cleaned = _re.sub(r'[^\x00-\x7F]+$', '', url).strip().rstrip('.,，。;；:：、')
        if cleaned and cleaned != url:
            self._log('已自动清理网址多余文字: %s → %s' % (url, cleaned))
            return cleaned
        return url

    # ===================== v4.2.1 任务队列（串行接续） =====================
    # 用法：正在抓 A 的时候，把网址框改成 B → 点「排队+」→ A 跑完自动接着跑 B。
    # 队列只存「参数快照」，轮到时先还原界面再调 _start_crawl，所以和手动点开始完全等价。
    _JOB_VARS = (
        ('grab_mode', 'grab_mode_var'),
        ('post_range_start', 'post_range_start_var'),
        ('post_range_end', 'post_range_end_var'),
        ('threads', 'threads_var'),
        ('timeout', 'timeout_var'),
        ('min_size', 'min_size_var'),
        ('render_mode', 'render_mode_var'),
        ('web_page', 'web_page_var'),
        ('page_range_start', 'page_range_start_var'),
        ('page_range_end', 'page_range_end_var'),
        ('post_page', 'post_page_var'),
        ('post_page_max', 'post_page_max_var'),
    )

    def _job_snapshot(self, url, save_dir):
        """把当前界面上的抓取参数打成快照（轮到时原样还原，避免用错参数）"""
        job = {'url': url, 'dir': save_dir}
        for key, attr in self._JOB_VARS:
            var = getattr(self, attr, None)
            if var is None:
                continue
            try:
                job[key] = var.get()
            except Exception:
                pass
        return job

    def _snapshot_run_params(self):
        """主线程：把界面上所有 *_var 读成一份普通 dict，供工作线程只读。

        v4.2.15：工作线程里那 ~200 处 self.xxx_var.get() 是跨线程 Tk 调用的源头。
        现在每轮开始时拍一份快照，抓取路径改读快照，剩下的旧调用点由
        _harden_tk_vars() 兜底，双保险。
        """
        snap = {}
        try:
            items = list(vars(self).items())
        except Exception:
            return snap
        for name, obj in items:
            if not name.endswith('_var'):
                continue
            try:
                snap[name] = obj.get()
            except Exception:
                continue
        return snap

    def _rp(self, name, default=None):
        """线程安全读本轮参数：优先快照，其次兜底读 Tk，最后给默认值。"""
        snap = getattr(self, '_run_params', None)
        if isinstance(snap, dict) and name in snap:
            return snap[name]
        obj = getattr(self, name, None)
        if obj is None:
            return default
        try:
            return obj.get()
        except Exception:
            return default

    def _apply_job(self, job):
        """把队列里的参数还原到界面控件上"""
        try:
            self.url_var.set(job.get('url', ''))
            self.dir_var.set(job.get('dir', ''))
        except Exception:
            pass
        for key, attr in self._JOB_VARS:
            if key not in job:
                continue
            var = getattr(self, attr, None)
            if var is None:
                continue
            try:
                var.set(job[key])
            except Exception:
                pass

    def _cookie_dialog(self):
        """登录 Cookie：把浏览器的登录态借给工具（整站要登录的站用）"""
        win = tk.Toplevel(self.root)
        win.title('登录 Cookie - %s' % APP_NAME)
        win.geometry('780x440')
        try:
            win.transient(self.root)
        except Exception:
            pass
        pad = ttk.Frame(win, padding=12)
        pad.pack(fill='both', expand=True)

        ttk.Label(pad, text='整站要登录的站（例如 vipzpt.com）：先在浏览器登录，再把登录态粘进来。',
                  wraplength=740, justify='left').pack(anchor='w')
        tip = ('三种粘贴方式都认：\n'
               '   ① Cookie 值：phpsessid=xxx; uid=yyy\n'
               '   ② 请求头：Cookie: phpsessid=xxx; uid=yyy\n'
               '   ③ 整段 cURL：Chrome 开发者工具 → 网络(Network) → 右键该请求 → Copy as cURL\n'
               'Cookie 只发给「网址」栏那个站的主域及其子域，抓别的站不会带过去。')
        ttk.Label(pad, text=tip, foreground='#666', justify='left').pack(anchor='w', pady=(8, 8))

        box = tk.Text(pad, height=11, wrap='word', undo=True)
        box.pack(fill='both', expand=True)
        if USER_COOKIE:
            box.insert('1.0', USER_COOKIE)

        row = ttk.Frame(pad)
        row.pack(fill='x', pady=(8, 0))
        status = ttk.Label(row, text=('当前：已设置（%d 字符）' % len(USER_COOKIE))
                           if USER_COOKIE else '当前：未设置')
        status.pack(side='left')

        def _paste_clip():
            try:
                data = win.clipboard_get()
            except Exception:
                messagebox.showinfo('提示', '剪贴板里没有文本', parent=win)
                return
            box.delete('1.0', 'end')
            box.insert('1.0', data)

        def _clear():
            box.delete('1.0', 'end')
            set_user_cookie('', '')
            self.cfg['user_cookie'] = ''
            self.cfg['user_cookie_url'] = ''
            save_config(self.cfg)
            status.config(text='当前：未设置')
            self._log('登录 Cookie: 已清除')

        def _apply():
            raw = box.get('1.0', 'end')
            if not raw.strip():
                _clear()
                win.destroy()
                return
            val = set_user_cookie(raw, self.url_var.get().strip(),
                                  ua=getattr(self, '_pending_ua', '') or '')
            if not val:
                messagebox.showwarning('认不出来', '这段内容里没有 k=v 形式的 Cookie，请重新复制。', parent=win)
                return
            self.cfg['user_cookie'] = val
            self.cfg['user_cookie_url'] = self.url_var.get().strip()
            self.cfg['user_cookie_ua'] = USER_COOKIE_UA
            save_config(self.cfg)
            status.config(text='当前：已设置（%d 字符）' % len(val))
            self._log('登录 Cookie: 已应用（%d 字符，作用域 %s）'
                      % (len(val), USER_COOKIE_DOMAIN or '未限定'))
            win.destroy()

        def _from_browser():
            """从浏览器取登录态：先内置浏览器(CDP)，再本机各浏览器 Cookie 库"""
            tgt = (self.url_var.get() or '').strip()
            if not tgt:
                messagebox.showinfo('提示', '先把目标网址填进「网址」框，再来读取', parent=win)
                return
            status.config(text='正在读取浏览器登录态…')
            try:
                win.update_idletasks()
            except Exception:
                pass
            ck, ua, src = '', '', ''
            try:
                # 内置浏览器没开就别为这个去启动它 —— 直接读磁盘库
                if self._is_debug_browser_running():
                    ck = self._cdp_cookies_for(tgt)
                    if ck:
                        ua = self._cdp_user_agent()
                        src = '内置浏览器'
                if not ck:
                    ck, label = read_cookies_from_disk(_cookie_reg_domain(tgt), log=self._log)
                    if ck:
                        src = '%s 的 Cookie 库' % label
            except Exception as _e:
                self._log('Cookie 读取失败（%s）' % str(_e)[:60])
            if not ck:
                status.config(text='没读到：请确认已在某个浏览器里登录该站')
                return
            box.delete('1.0', 'end')
            box.insert('1.0', ck)
            self._pending_ua = ua
            status.config(text='已从%s读到 %d 个 Cookie，点「应用」生效'
                               % (src, len(ck.split('; '))))

        ttk.Button(row, text='应用', style='Accent.TButton', command=_apply).pack(side='right')
        ttk.Button(row, text='清除', command=_clear).pack(side='right', padx=(6, 0))
        ttk.Button(row, text='从剪贴板粘贴', command=_paste_clip).pack(side='right', padx=(6, 0))
        ttk.Button(row, text='从内置浏览器读取', command=_from_browser).pack(side='right', padx=(6, 0))
        box.focus_set()

    def _update_queue_btn(self):
        try:
            self.queue_btn.config(text='队列(%d)' % len(self._job_queue))
        except Exception:
            pass

    def _enqueue_click(self):
        """「排队+」：把网址框里这个任务追加到队尾；当前空闲则立刻开跑"""
        try:
            url = self._clean_url(self.url_var.get())
        except Exception:
            url = (self.url_var.get() or '').strip()
        save_dir = ''
        try:
            save_dir = self.dir_var.get().strip()
        except Exception:
            pass
        if not url:
            messagebox.showwarning('提示', '先把要抓的网址填进「网址」框，再点「排队+」')
            return
        if not save_dir:
            messagebox.showwarning('提示', '请先选择保存目录')
            return
        # 同一个网址重复排队没意义（跑完增量扫描也是空转），问一句
        dup = False
        if self._cur_job and self._cur_job.get('url') == url:
            dup = True
        if any(j.get('url') == url for j in self._job_queue):
            dup = True
        if dup:
            if not messagebox.askyesno('确认', '这个网址正在抓取或已在队列里。\n仍要再加一个吗？'):
                return
        job = self._job_snapshot(url, save_dir)
        self._job_seq += 1
        job['no'] = self._job_seq
        self._job_queue.append(job)
        self._update_queue_btn()
        self._fill_queue_tree()
        self._log('队列: 已加入 #%d  %s' % (job['no'], url[:80]))
        self._log('队列: 当前排队 %d 个%s' % (
            len(self._job_queue), '（当前任务跑完自动接着跑）' if self.is_running else '，马上开始'))
        if not self.is_running:
            self._run_next_job()

    def _run_next_job(self):
        """取队首开跑（只在空闲时调用）"""
        if self.is_running:
            return
        if not self._job_queue:
            self._update_queue_btn()
            self._fill_queue_tree()
            return
        job = self._job_queue.pop(0)
        self._cur_job = job
        self._update_queue_btn()
        self._apply_job(job)
        self._queue_keep_log = True
        self._fill_queue_tree()
        self._log('队列: 开始 #%d，后面还排着 %d 个' % (job.get('no', 0), len(self._job_queue)))
        self._start_crawl()

    def _queue_window(self):
        """队列管理小窗：看列表 / 删除 / 清空 / 跳过当前 / 立即开始"""
        win = getattr(self, '_queue_win', None)
        if win is not None:
            try:
                if win.winfo_exists():
                    win.deiconify()
                    win.lift()
                    win.focus_force()
                    self._fill_queue_tree()
                    return
            except Exception:
                pass
        win = tk.Toplevel(self.root)
        self._queue_win = win
        win.title('任务队列 - %s' % APP_NAME)
        win.geometry('820x330')
        try:
            win.transient(self.root)
        except Exception:
            pass
        tip = ttk.Label(win, text='运行中也可以继续「排队+」。队列按顺序串行执行，'
                                  '点了「停止」不会自动接下一个（用「跳过当前」才会）。',
                        style='Muted.TLabel')
        tip.pack(fill='x', padx=8, pady=(8, 4))
        body = ttk.Frame(win)
        body.pack(fill='both', expand=True, padx=8)
        cols = ('no', 'url', 'dir')
        tv = ttk.Treeview(body, columns=cols, show='headings', height=8)
        self._queue_tree = tv
        tv.heading('no', text='顺序')
        tv.heading('url', text='网址')
        tv.heading('dir', text='保存目录')
        tv.column('no', width=70, anchor='center', stretch=False)
        tv.column('url', width=430, anchor='w')
        tv.column('dir', width=250, anchor='w')
        sb = ttk.Scrollbar(body, orient='vertical', command=tv.yview)
        tv.configure(yscrollcommand=sb.set)
        tv.pack(side='left', fill='both', expand=True)
        sb.pack(side='right', fill='y')
        row = ttk.Frame(win)
        row.pack(fill='x', padx=8, pady=8)
        ttk.Button(row, text='立即开始下一个', command=self._queue_start_now).pack(side='left')
        ttk.Button(row, text='跳过当前', command=self._queue_skip_current).pack(side='left', padx=4)
        ttk.Button(row, text='删除选中', command=self._queue_remove_sel).pack(side='left')
        ttk.Button(row, text='清空队列', command=self._queue_clear).pack(side='left', padx=4)
        ttk.Button(row, text='关闭', command=win.destroy).pack(side='right')
        self._fill_queue_tree()

    def _fill_queue_tree(self):
        tv = getattr(self, '_queue_tree', None)
        if tv is None:
            return
        try:
            if not tv.winfo_exists():
                return
            for iid in tv.get_children():
                tv.delete(iid)
            if self._cur_job:
                tv.insert('', 'end', values=('▶ 运行中',
                                             self._cur_job.get('url', '')[:120],
                                             self._cur_job.get('dir', '')))
            for j in self._job_queue:
                tv.insert('', 'end', values=('#%d' % j.get('no', 0),
                                             j.get('url', '')[:120],
                                             j.get('dir', '')))
        except Exception:
            pass

    def _queue_remove_sel(self):
        tv = getattr(self, '_queue_tree', None)
        if tv is None:
            return
        drop = set()
        for iid in tv.selection():
            try:
                txt = str(tv.set(iid, 'no'))
            except Exception:
                continue
            if txt.startswith('#'):
                try:
                    drop.add(int(txt[1:]))
                except Exception:
                    pass
        if not drop:
            messagebox.showinfo('提示', '先在列表里选中要删除的排队任务（「运行中」那条删不掉）')
            return
        before = len(self._job_queue)
        self._job_queue = [j for j in self._job_queue if j.get('no') not in drop]
        self._log('队列: 删除 %d 个任务，剩余 %d 个' % (before - len(self._job_queue), len(self._job_queue)))
        self._update_queue_btn()
        self._fill_queue_tree()

    def _queue_clear(self):
        if not self._job_queue:
            self._fill_queue_tree()
            return
        if not messagebox.askyesno('确认', '清空队列中 %d 个待执行任务？\n（正在跑的那个不受影响）' % len(self._job_queue)):
            return
        n = len(self._job_queue)
        self._job_queue = []
        self._log('队列: 已清空 %d 个待执行任务' % n)
        self._update_queue_btn()
        self._fill_queue_tree()

    def _queue_start_now(self):
        if self.is_running:
            messagebox.showinfo('提示', '当前还有任务在跑。要换下一个，先点「跳过当前」。')
            return
        if not self._job_queue:
            messagebox.showinfo('提示', '队列是空的')
            return
        self._run_next_job()

    def _queue_skip_current(self):
        """跳过正在跑的这个，直接接队首（中途抓了一半的图保留，增量下次会补）"""
        if not self.is_running:
            self._queue_start_now()
            return
        if not self._job_queue:
            messagebox.showinfo('提示', '队列是空的，没有下一个可接')
            return
        self._stop_then_next = True
        self._log('队列: 已请求跳过当前任务，停止后会立刻接下一个')
        self._stop_crawl()

    def _start_crawl(self):
        """开始抓取"""
        # v4.2.15：双启动闸门。以前只靠按钮 disabled，队列/快捷键/重入路径都能绕过去，
        # 一旦两个抓取线程并行，同一站点请求速率翻倍、目录同名文件互覆盖。
        if getattr(self, 'is_running', False):
            self._log('已有任务在跑，本次「开始」已忽略（要换任务请用队列，或先点停止）')
            return
        # v3.1.53：把界面上「请求间隔」同步到限速器（Spinbox 直接输入不走 command 时也能生效）
        try:
            set_rate_gap(self.req_gap_var.get())
            self._log('限速: 页面 %.1f 秒/请求，图片 CDN %.2f 秒/张（线程 %d）'
                      % (_RATE_GAP['page'], _RATE_GAP['cdn'], self.threads_var.get()))
        except Exception:
            pass
        # v4.0.2：把 TLS 通道打在启动日志第一屏。降级成 python-requests 时
        # Cloudflare 站点必然 403（「Just a moment…」），一眼能看出不是规则问题。
        try:
            self._log('TLS 通道: %s' % self._tls_backend_note())
        except Exception:
            pass
        try:
            _w = '开' if self.web_page_var.get() else '关'
            _p = '开' if self.post_page_var.get() else '关'
            self._log('翻页: 网页(列表)=%s [第 %s-%s 页]   帖子(帖内)=%s [最多 %s 页]'
                      % (_w, self.page_range_start_var.get() or '1',
                         self.page_range_end_var.get() or '到底',
                         _p, self.post_page_max_var.get()))
        except Exception:
            pass
        # 清空任务列表
        for item in self.task_tree.get_children():
            self.task_tree.delete(item)
        # 清空上一次的CDP直读原图缓存
        self._cdp_direct_urls = []
        # v3.1.49：本轮「翻页中途断掉、只抓到部分页」的帖子地址集合。
        # 以前只要 success>0 就写进进度库，于是 72P 抓到 30P 也算「完成」，
        # 下次增量扫描直接跳过 —— 用户看到的就是「怎么只抓到几个」。
        self._walk_bad = set()
        # 禁用重试失败按钮
        if hasattr(self, 'retry_btn'):
            self.retry_btn.config(state='disabled')
        # 更新任务统计
        self._update_task_stat()
        try:
            url = self._clean_url(self.url_var.get())
            # CDP浏览器模式：强制用浏览器当前页，不导航、不跳转（避免把用户正在看的页跳走）
            if self.render_mode_var.get() == '浏览器模式(CDP)':
                cu = self._cdp_current_url()
                if cu:
                    cu = self._clean_url(cu)
                    self.url_var.set(cu)
                    url = cu
                    self._log('使用浏览器当前页: %s' % cu[:90])
            elif not url:
                cu = self._cdp_current_url()
                if cu:
                    self._log('网址栏为空，自动使用内置浏览器当前页: %s' % cu[:90])
                    self.url_var.set(cu)
                    url = self._clean_url(cu)
            if url:
                self.url_var.set(url)
            if url:
                self._save_url_history(url)
            save_dir = self.dir_var.get().strip()

            if not url:
                messagebox.showwarning('提示', '请输入网址，或先在内置浏览器打开目标页面')
                return
            if not save_dir:
                messagebox.showwarning('提示', '请选择保存目录')
                return

            # 保存设置
            self._save_settings()

            # CDP模式下自动检测并启动调试浏览器（尊重用户在下拉框的选择）
            if self.render_mode_var.get() == '浏览器模式(CDP)':
                if not self._debug_browser_usable():
                    self._log('未检测到调试浏览器，正在自动启动...')
                    if self._ensure_debug_browser():
                        self._log('调试浏览器启动成功')
                    else:
                        self._log('警告：调试浏览器启动超时，请手动点"启动调试浏览器"按钮')

            # v4.2.14：登录态自动接管 —— 直连抓取也能用
            # 顺序：内置浏览器(CDP，含真实 UA) → 本机各浏览器 Cookie 库（磁盘解密）
            # 拿到 Cookie 后，列表页 / 详情页 / 图片下载全程走直连 HTTP，不需要浏览器模式
            # 2026-12-06：mzitu 是公开站点，不需要登录态；跳过「读浏览器 Cookie 库」
            # 这一步（要枚举本机所有浏览器的加密库，纯属白等十几秒）
            # 2026-12-07：yase（亚色图库）同样公开，一并跳过
            _mz_no_login = False
            try:
                _mz_no_login = (_site_rules is not None and
                                _site_rules.site_of(url) in ('mzitu', 'yase'))
            except Exception:
                _mz_no_login = False
            if not has_user_cookie() and not _mz_no_login:
                try:
                    _ck_auto, _ua_auto, _src = self._auto_login_cookie(url)
                except Exception:
                    _ck_auto, _ua_auto, _src = '', '', ''
                if _ck_auto:
                    set_user_cookie(_ck_auto, url, ua=_ua_auto)
                    self.cfg['user_cookie'] = _ck_auto
                    self.cfg['user_cookie_url'] = url
                    self.cfg['user_cookie_ua'] = _ua_auto
                    save_config(self.cfg)
                    self._log('登录态: 已从%s读取 %d 个 Cookie（作用域 %s）%s，全程直连抓取'
                              % (_src, len(_ck_auto.split('; ')), USER_COOKIE_DOMAIN,
                                 '，UA 一并带上' if _ua_auto else ''))
                else:
                    self._log('登录态: 没找到该站的登录 Cookie（%s）。'
                              '整站要登录的站请在浏览器登录一次，或点「Cookie」手动粘贴'
                              % (_cookie_reg_domain(url) or '?'))

            # v4.2.15：抓取参数在「主线程这里」一次拍定，工作线程全程只读这份。
            # 之前工作线程直接 .get() 界面变量，跨线程读 Tk 会抛
            # main thread is not in main loop，被上层当成「抓不到页面」→ 整帖丢图。
            self._run_params = self._snapshot_run_params()
            self.is_running = True
            self._auth_refresh_at = 0.0   # v4.2.14：新一轮抓取允许一次 Cookie 自动续期
            self.stop_flag.clear()
            self.start_btn.config(state='disabled')
            self.pause_btn.config(state='normal', text='暂停')
            self.stop_btn.config(state='normal')
            self.pause_flag.clear()  # 清除暂停标志
            self._show_run_bar(True)  # 运行控制行随抓取一起出现
            if getattr(self, '_queue_keep_log', False):
                # 队列接续：保留上一轮日志，只打一条分隔，方便回看每个任务跑成什么样
                self._queue_keep_log = False
                self._log('')
                self._log('#' * 56)
                self._log('# 队列接续：开始下一个任务（后面还排着 %d 个）' % len(self._job_queue))
                self._log('#' * 56)
            else:
                self.log_text.delete('1.0', 'end')
            self._log('开始抓取...')

            thread = threading.Thread(target=self._crawl_worker, args=(url, save_dir), daemon=True)
            thread.start()
        except Exception as e:
            import traceback
            self._log('启动失败: %s' % e)
            self._log('详细错误: %s' % traceback.format_exc())
            self._finish_crawl()

    def _return_focus_to_browser(self):
        """抓取开始后把焦点还给 Chrome，避免主程序抢焦点"""
        try:
            import ctypes
            from ctypes import wintypes
            hwnd_found = []
            def enum_cb(hwnd, lparam):
                if ctypes.windll.user32.IsWindowVisible(hwnd):
                    length = ctypes.windll.user32.GetWindowTextLengthW(hwnd)
                    if length > 0:
                        buf = ctypes.create_unicode_buffer(length + 1)
                        ctypes.windll.user32.GetWindowTextW(hwnd, buf, length + 1)
                        t = buf.value
                        if ('Chrome' in t or 'Edge' in t or 'xchina' in t.lower()) and '全能网页助手' not in t:
                            hwnd_found.append(hwnd)
                return True
            WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
            ctypes.windll.user32.EnumWindows(WNDENUMPROC(enum_cb), 0)
            if hwnd_found:
                ctypes.windll.user32.SetForegroundWindow(hwnd_found[0])
        except Exception:
            pass

    def _toggle_pause(self):
        """切换暂停/继续状态"""
        if self.pause_flag.is_set():
            self.pause_flag.clear()
            self.pause_btn.config(text='暂停')
            self._log('继续下载...')
        else:
            self.pause_flag.set()
            self.pause_btn.config(text='继续')
            self._log('已暂停，点击继续恢复下载...')

    def _stop_crawl(self):
        """停止抓取"""
        self.stop_flag.set()
        self.pause_flag.clear()  # 清除暂停标志
        self._log('已请求停止，正在取消下载任务...')
        # 取消线程池中未开始的任务
        if hasattr(self, '_dl_executor') and self._dl_executor:
            self._dl_executor.shutdown(wait=False, cancel_futures=True)
        self.stop_btn.config(state='disabled')
        if hasattr(self, 'pause_btn'):
            self.pause_btn.config(state='disabled', text='暂停')
        # 停止后启用重试失败按钮
        if hasattr(self, 'retry_btn'):
            self.retry_btn.config(state='normal')
        # 启用开始按钮
        if hasattr(self, 'start_btn'):
            self.start_btn.config(state='normal')

    @staticmethod
    def _tls_backend_note():
        """当前取页用的 TLS 通道。curl_cffi 不可用时说明为什么（正常应始终是 curl_cffi）。"""
        try:
            import curl_cffi as _cc
            return 'curl_cffi %s（Chrome 指纹，可过 Cloudflare）' % getattr(_cc, '__version__', '?')
        except Exception as _e:
            return ('python-requests（【降级】curl_cffi 不可用: %s）'
                    '—— Cloudflare 站点会返回 403 挑战页，请改用「浏览器模式」'
                    % str(_e).replace('\n', ' ')[:110])

    @staticmethod
    def _html_looks_invalid(html):
        """这页内容是不是「空壳页 / 假 404 / 拦截页」，值得换个通道复核一次？（v4.0.3）

        实测同一条 URL、同一台机器：
          直连      → 200，76,000+ 字节，标题「模特：谢小蒽 - 第 4 页」
          机场节点  → 200，1,128 字节，标题「Access from your IP address has been denied.」
        或  200，1,500 字节，标题「页面不存在 - 小黄书 xChina」
        状态码一样是 200，只能靠体积和标题分辨。真页面几十上百 KB，假页永远 1~2KB。
        """
        h = html or ''
        if len(h) < 3000:
            return True
        try:
            m = re.search(r'<title[^>]*>(.*?)</title>', h, re.S | re.I)
            t = (m.group(1).strip() if m else '')
        except Exception:
            t = ''
        if t and (_RE_NOT_FOUND_STRONG.search(t) or _RE_BLOCKED.search(t)):
            return True
        return False

    def _fetch_page(self, url, timeout=15, page_follow=True, _auth_retry=0):
        """抓取网页，支持直连、浏览器渲染、CDP浏览器模式，返回 (html, page)

        page_follow：CDP 模式下要不要在本层做「站内翻页」（把网址去 .html 后拼 /2.html、/3.html…）。
        抓列表页时传 False —— 列表翻页由 _crawl_whole_site 的外层循环按「页码」负责，
        本层再翻一遍既重复又会让「页码」看起来失效（v3.1.15 修）。
        """
        # v4.2.15：这个函数 100% 跑在工作线程里，原来第一行就 .get() 界面变量。
        # 主线程恰好忙（对话框 / after 回调 / 日志重绘）时，第一行就抛
        # RuntimeError: main thread is not in main loop，连一个字节的网络请求都没发出去，
        # 上层日志记成「抓取失败: 连续 3 次抓不到页面」—— 看着像站点挡了，其实是自己在崩。
        render_mode = self._rp('render_mode_var', '直连模式') or '直连模式'
        self._log('抓取模式: %s' % render_mode)
        html = ''
        if render_mode == '浏览器模式(CDP)':
            # CDP浏览器模式：连接调试浏览器（9222端口），自动启动，导航到URL后获取HTML
            import requests
            import json
            import time
            # 自动检测并启动调试浏览器（v4.2.26：统一走 _ensure_debug_browser，内部有锁，不会多线程重复启动）
            if not self._debug_browser_usable():
                self._log('未检测到调试浏览器（9222端口），正在自动启动...')
                if self._ensure_debug_browser():
                    self._log('调试浏览器已就绪')
                else:
                    raise Exception('调试浏览器启动超时，请手动点击"启动调试浏览器"按钮后重试')
            try:
                import websocket
                from urllib.parse import urlparse as _urlparse
                import threading
                # v4.2.26：本机 9222 的请求一律不走代理（环境变量/系统 HTTP_PROXY 会把 127.0.0.1 也转给代理 → 连接失败）
                _cdp_http = requests.Session()
                _cdp_http.trust_env = False
                # 全局锁：CDP 取页面串行化（多线程复用同一标签页时避免互踩）
                if not hasattr(self, '_cdp_fetch_lock'):
                    self._cdp_fetch_lock = threading.Lock()
                with self._cdp_fetch_lock:
                    # ===== 优先复用已打开的现有标签页（已通过站点CF验证，避免新标签导航触发反爬封禁）=====
                    reuse_ws_url = None
                    need_navigate = True
                    try:
                        _tabs = _cdp_http.get('http://127.0.0.1:9222/json', timeout=5).json()
                        _page_tabs = [t for t in _tabs if t.get('type') == 'page']
                        _target_domain = _urlparse(url).netloc
                        for _t in _page_tabs:
                            if _t.get('url', '').rstrip('/') == url.rstrip('/'):
                                reuse_ws_url = _t.get('webSocketDebuggerUrl')
                                need_navigate = False
                                break
                        if not reuse_ws_url:
                            for _t in _page_tabs:
                                if _urlparse(_t.get('url', '')).netloc == _target_domain and _t.get('url', '').startswith('http'):
                                    reuse_ws_url = _t.get('webSocketDebuggerUrl')
                                    break
                    except Exception:
                        pass

                    bws = None
                    target_id = ''
                    if reuse_ws_url:
                        # 复用现有标签页，不创建新标签
                        self._log('CDP浏览器模式: 复用已打开的浏览器标签页' + ('' if not need_navigate else '（导航到目标URL）'))
                        ws = websocket.create_connection(reuse_ws_url, timeout=timeout + 10)
                        _ws_url = reuse_ws_url
                    else:
                        # 获取浏览器级调试连接（用于创建/关闭标签页）
                        ver_resp = _cdp_http.get('http://127.0.0.1:9222/json/version', timeout=5)
                        browser_ws_url = ver_resp.json().get('webSocketDebuggerUrl')
                        if not browser_ws_url:
                            raise Exception('无法获取浏览器调试地址')

                        # 创建独立标签页（避免多线程共用标签页互相干扰）
                        bws = websocket.create_connection(browser_ws_url, timeout=15)

                        def _send_browser_cmd(cmd_id, method, params=None):
                            cmd = {'id': cmd_id, 'method': method}
                            if params:
                                cmd['params'] = params
                            bws.send(json.dumps(cmd))
                            while True:
                                msg = json.loads(bws.recv())
                                if msg.get('id') == cmd_id:
                                    return msg

                        target_res = _send_browser_cmd(1, 'Target.createTarget', {'url': 'about:blank'})
                        target_id = target_res.get('result', {}).get('targetId', '')
                        if not target_id:
                            bws.close()
                            raise Exception('创建独立标签页失败')

                        # 从标签页列表中找到新标签页的调试地址
                        tab_ws_url = None
                        for _try in range(20):
                            try:
                                tabs = _cdp_http.get('http://127.0.0.1:9222/json', timeout=5).json()
                                for t in tabs:
                                    if t.get('id') == target_id and t.get('webSocketDebuggerUrl'):
                                        tab_ws_url = t['webSocketDebuggerUrl']
                                        break
                            except Exception:
                                pass
                            if tab_ws_url:
                                break
                            time.sleep(0.3)
                        if not tab_ws_url:
                            try:
                                _send_browser_cmd(99, 'Target.closeTarget', {'targetId': target_id})
                            except Exception:
                                pass
                            bws.close()
                            raise Exception('无法获取新标签页的调试地址')

                        ws = websocket.create_connection(tab_ws_url, timeout=timeout + 10)
                        _ws_url = tab_ws_url

                    # ===== v3.1.48：CDP 连接自愈 =====
                    # 实测（2026-12-02 日志）：整轮抓取里 WinError 10053「主机中的软件中止了一个
                    # 已建立的连接」出现 30 次，每次都发生在站内翻页第 2~4 页之间，异常被外层
                    # 「站内翻页出错（忽略）」吞掉 → 该帖只保住前几页。72P 的相册只抓到 30P、
                    # 后面的视频没下，根因就在这里：连接断了，不是站点没有内容。
                    # 现在发命令失败就重连（同一标签页 → 退而求其次换一个标签页），然后重发。
                    _ws_holder = {'ws': ws, 'url': _ws_url}

                    def _reconnect_cdp(_old):
                        try:
                            _old.close()
                        except Exception:
                            pass
                        try:
                            return websocket.create_connection(_ws_holder['url'], timeout=timeout + 10)
                        except Exception:
                            pass
                        try:
                            _tabs2 = _cdp_http.get('http://127.0.0.1:9222/json', timeout=5).json()
                            for _t2 in _tabs2:
                                if _t2.get('type') == 'page' and str(_t2.get('url', '')).startswith('http'):
                                    try:
                                        return websocket.create_connection(
                                            _t2['webSocketDebuggerUrl'], timeout=timeout + 10)
                                    except Exception:
                                        continue
                        except Exception:
                            pass
                        return None

                    # 辅助函数：发送CDP命令并等待对应ID的响应（忽略事件消息；断线自动重连重发）
                    def send_cdp(cmd_id, method, params=None, _retry=0):
                        cmd = {'id': cmd_id, 'method': method}
                        if params:
                            cmd['params'] = params
                        try:
                            _w = _ws_holder['ws']
                            _w.send(json.dumps(cmd))
                            while True:
                                msg = json.loads(_w.recv())
                                if msg.get('id') == cmd_id:
                                    return msg
                                # 事件消息，继续等待
                        except Exception as _ce:
                            if _retry >= 3:
                                raise
                            _nw = _reconnect_cdp(_ws_holder['ws'])
                            if _nw is None:
                                raise
                            _ws_holder['ws'] = _nw
                            self._log('  CDP 连接中断(%s)，已重连，第 %d 次重发 %s'
                                      % (str(_ce)[:50], _retry + 1, method))
                            return send_cdp(cmd_id, method, params, _retry + 1)

                    # 导航到用户输入的URL（复用标签且URL一致时跳过导航，避免触发反爬）
                    # v4.2.25：先 Page.enable 再导航 —— 原来在导航之后才 enable，
                    # 浏览器早就发完 loadEventFired，事件收不到，每个页面都白等满 15 秒
                    # （实测 pixiv 每页/每作品稳定卡 28~30 秒就是这么来的）。
                    try:
                        send_cdp(9, 'Page.enable')
                    except Exception:
                        pass

                    if need_navigate:
                        self._log('CDP浏览器模式: 正在导航到 %s' % url[:80])
                        send_cdp(1, 'Page.navigate', {'url': url})
                    else:
                        self._log('CDP浏览器模式: 当前标签页已是目标页面，直接提取')

                    # 等待页面加载事件（最多等待15秒；复用已打开标签页时跳过等待）
                    load_event_detected = not need_navigate
                    wait_start = time.time()
                    while not load_event_detected and time.time() - wait_start < 15:
                        try:
                            _ws_holder['ws'].settimeout(1)
                            msg = json.loads(_ws_holder['ws'].recv())
                            if msg.get('method') == 'Page.loadEventFired':
                                load_event_detected = True
                                break
                        except Exception:
                            # 超时继续等待
                            pass
                    _ws_holder['ws'].settimeout(None)

                    # 如果没有检测到加载事件，额外等待3秒
                    if not load_event_detected:
                        time.sleep(3)
                    else:
                        # 检测到加载事件后，额外等待2秒确保动态内容加载
                        time.sleep(2)

                    # 多次滚动页面，触发懒加载图片（pixiv 作品页原图走接口，无需多轮滚动）
                    try:
                        _scroll_rounds = 1 if pixiv_artwork_id(url) else 3
                        for scroll_round in range(_scroll_rounds):
                            # 滚动到页面底部
                            send_cdp(2 + scroll_round * 2, 'Runtime.evaluate', {
                                'expression': 'window.scrollTo(0, document.body.scrollHeight)',
                                'returnByValue': True
                            })
                            time.sleep(2)
                            # 滚动到页面中间
                            send_cdp(2 + scroll_round * 2 + 1, 'Runtime.evaluate', {
                                'expression': 'window.scrollTo(0, document.body.scrollHeight / 2)',
                                'returnByValue': True
                            })
                            time.sleep(1)
                        # 最后滚动回顶部
                        send_cdp(100, 'Runtime.evaluate', {
                            'expression': 'window.scrollTo(0, 0)',
                            'returnByValue': True
                        })
                        time.sleep(1)
                    except Exception:
                        pass

                    # 获取页面HTML
                    result = send_cdp(4, 'Runtime.evaluate', {
                        'expression': 'document.documentElement.outerHTML',
                        'returnByValue': True
                    })

                    # ===== 页面直读原图（油猴同款，站点无关）：扫渲染好的 <img>，srcset取最大+各data-*属性+去缩略图后缀 =====
                    try:
                        direct_js = r"""
                        (function(){
                          var out = [];
                          function norm(u){
                            if(!u) return null;
                            u = String(u).trim();
                            if(!u || u.indexOf('data:')===0 || u==='about:blank') return null;
                            try { u = new URL(u, location.href).href; } catch(e){ return null; }
                            u = u.replace(/-\d+x\d+\.(jpg|jpeg|png|webp|gif)/i, '.$1');
                            return u;
                          }
                          var seen = {};
                          function add(u){ u = norm(u); if(u && !seen[u]){ seen[u]=1; out.push(u); } }
                          var imgs = document.querySelectorAll('img');
                          for(var i=0;i<imgs.length;i++){
                            var im = imgs[i];
                            var ss = im.getAttribute('srcset');
                            if(ss && ss.indexOf(',')>=0){
                              var parts = ss.split(',').map(function(s){return s.trim();}).filter(Boolean);
                              parts.sort(function(a,b){
                                var ma=a.match(/\s([\d.]+)(w|x)$/), mb=b.match(/\s([\d.]+)(w|x)$/);
                                return (ma?parseFloat(ma[1]):1)-(mb?parseFloat(mb[1]):1);
                              });
                              var last = parts[parts.length-1];
                              if(last) add(last.split(' ')[0]);
                            }
                            var attrs = ['src','data-src','data-original','data-lazy-src','data-lazy','data-actual','data-url','data-image','data-photo','data-img','data-pic','data-file','data-origin','data-real','data-source','data-large','data-big','data-full','data-origin-src','data-original-src'];
                            for(var j=0;j<attrs.length;j++){ add(im.getAttribute(attrs[j])); }
                          }
                          // 补扫：很多站用 <div style="background-image:url(...)"> 当预览图
                          var divs = document.querySelectorAll('[style*="background-image"]');
                          for(var k=0;k<divs.length;k++){
                            var st = divs[k].style.backgroundImage || getComputedStyle(divs[k]).backgroundImage;
                            if(st && st.indexOf('url(')===0){
                              var m = st.match(/url\(["']?([^"')]+)["']?\)/);
                              if(m) add(m[1]);
                            }
                          }
                          // 补扫：<picture><source srcset> 和 <source srcset>
                          var sources = document.querySelectorAll('source[srcset]');
                          for(var s=0;s<sources.length;s++){ add(sources[s].getAttribute('srcset')); }
                          // 补扫：<video> 和 <video><source> 的视频地址
                          var vids = document.querySelectorAll('video[src], video source[src], video source[srcset]');
                          for(var v=0;v<vids.length;v++){
                            add(vids[v].getAttribute('src'));
                            add(vids[v].getAttribute('srcset'));
                          }
                          // 再扫 video/播放器元素的所有属性（data-src/data-video/data-url 等懒加载）
                          var players = document.querySelectorAll('video, [data-video], [data-src], [data-url], [data-file], [data-mp4]');
                          for(var p=0;p<players.length;p++){
                            var attrs = players[p].attributes;
                            for(var a=0;a<attrs.length;a++){
                              var av = attrs[a].value;
                              if(av && /\.(mp4|webm|mov|m4v)(\?|$)/i.test(av)) add(av);
                            }
                          }
                          // 暴力兜底：整个 HTML 正则扫所有图片+视频 URL（支持相对路径+JSON转义\/）
                          var html = document.documentElement.outerHTML;
                          html = html.replace(/\\\//g, '/');
                          var re = /[^\s"'<>\\()]+?\.(?:jpg|jpeg|png|webp|avif|mp4|webm|mov|m4v|m3u8|mpd)(?:\?[^\s"'<>\\]*)?/gi;
                          var mm;
                          while((mm=re.exec(html))!==null){ add(mm[0]); }
                          return out;
                        })()
                        """
                        dr = send_cdp(200, 'Runtime.evaluate', {'expression': direct_js, 'returnByValue': True})
                        durls = dr.get('result', {}).get('result', {}).get('value', []) or []
                        self._cdp_direct_urls = [u for u in durls if isinstance(u, str)]
                        # v3.1.46：首屏也按相册 ID 过一遍。相册页底部永远挂着「相关推荐」，
                        # 那些图属于别的相册，跟着首屏一起进了下载队列 —— 翻页那边有同样的
                        # 过滤，这里补首屏，否则相册只有 2 页时看到的仍是「一堆广告图」。
                        try:
                            _alb0 = self._album_id(url)   # v3.1.49：认 photo-series / model-photos
                            if _alb0 and self._cdp_direct_urls:
                                _kept = []
                                for _u0 in self._cdp_direct_urls:
                                    if not self._keep_xc_url(_u0, _alb0):
                                        continue
                                    _kept.append(_u0)
                                if len(_kept) < len(self._cdp_direct_urls):
                                    self._log('CDP直读原图: 丢弃 %d 个非本相册地址（推荐位/广告），保留 %d 张'
                                              % (len(self._cdp_direct_urls) - len(_kept), len(_kept)))
                                self._cdp_direct_urls = _kept
                        except Exception:
                            pass
                        if self._cdp_direct_urls:
                            self._log('CDP直读原图: 从渲染页面提取到 %d 个图片地址（srcset/data-*）' % len(self._cdp_direct_urls))
                        # ===== v4.2.25：pixiv 作品页专用取图 =====
                        # DOM 直读在 pixiv 上会把头像/推荐位/表情/浏览器扩展图标全收进来
                        # （实测一帖 60 张，真作品只有 2 张，其余是 1~10KB 的站点杂物）。
                        # 作品页自带接口 /ajax/illust/<id>/pages 直接返回每一页的 original 原图地址，
                        # 在已登录的调试浏览器里 fetch 即可（R-18 也能拿到）。拿不到再退回 DOM 过滤。
                        _px_id = pixiv_artwork_id(url)
                        if _px_id:
                            _px_ok = False
                            try:
                                _px_js = (
                                    "(async function(){try{"
                                    "var r=await fetch('/ajax/illust/%s/pages?lang=zh',{credentials:'include'});"
                                    "var j=await r.json();"
                                    "if(!j||j.error) return [];"
                                    "return (j.body||[]).map(function(p){return p&&p.urls&&(p.urls.original||p.urls.regular);}).filter(Boolean);"
                                    "}catch(e){return [];}})()" % _px_id
                                )
                                _pxev = send_cdp(205, 'Runtime.evaluate', {
                                    'expression': _px_js, 'awaitPromise': True, 'returnByValue': True})
                                _pxlist = _pxev.get('result', {}).get('result', {}).get('value') or []
                                _pxlist = [u for u in _pxlist if isinstance(u, str) and u.startswith('http')]
                                if _pxlist:
                                    self._cdp_direct_urls = _pxlist
                                    _px_ok = True
                                    self._log('Pixiv 原图: 作品 %s 共 %d 页（ajax/illust/pages 的 original 地址）'
                                              % (_px_id, len(_pxlist)))
                            except Exception as _pxe:
                                self._log('Pixiv 原图接口出错(%s)，改用 DOM 过滤' % str(_pxe)[:60])
                            if not _px_ok:
                                _pxdom = [u for u in self._cdp_direct_urls
                                          if 'pximg.net' in u and re.search(r'/%s_p\d+' % _px_id, u)]
                                if _pxdom:
                                    self._cdp_direct_urls = _pxdom
                                    _px_ok = True
                                    self._log('Pixiv 原图: 接口没给，从 DOM 过滤出 %d 张本作品图（作品 %s）'
                                              % (len(_pxdom), _px_id))
                            if not _px_ok:
                                self._cdp_direct_urls = []
                                self._log('Pixiv 原图: 作品 %s 没取到任何图（可能作品已删/需登录/受限）' % _px_id)
                        # ===== 站内翻页：拼 /N.html 逐页访问，合并去重（v3.1.15 起受「页码」约束）=====
                        # 上限 = 「页码」终止页（填了才生效）与「最多页」取小；页码终止留空则只受「最多页」控制。
                        # page_follow=False（全站模式抓列表页）时本层不翻 —— 那层的翻页由外层循环按页码负责，
                        # 两边都翻既重复劳动，又会让人以为「页码」没生效（v3.1.14 就是这个坑）。
                        try:
                            if not page_follow:
                                self._log('站内翻页: 本层不翻（列表页翻页由外层循环按「页码」负责）')
                            elif pixiv_artwork_id(url):
                                # v4.2.25：pixiv 作品是单页 SPA，多图由上面的原图接口一次取全；
                                # 拼 /2#pics 只会拿到 404 页，每帖白等 30 秒以上
                                self._log('帖子翻页: pixiv 作品为单页（多图已由原图接口取全）→ 跳过帖内翻页')
                            elif not (getattr(self, 'post_page_var', None) and self.post_page_var.get()):
                                # v3.1.34：以前这里什么都不打，用户只看到"只抓了第一页"却不知原因
                                self._log('帖子翻页: 未勾选 → 本帖只抓第 1 页'
                                          '（要抓全整本相册，勾上「翻页: 帖子(帖内)」）')
                            elif getattr(self, 'post_page_var', None) and self.post_page_var.get():
                                base = station_page_base(url)
                                seen = set(self._cdp_direct_urls)
                                try:
                                    _maxp = int(self.post_page_max_var.get())
                                except Exception:
                                    _maxp = 0
                                _cap = station_page_cap(_maxp)
                                if _cap < 2:
                                    self._log('帖子翻页: 上限为 %d 页 → 本帖只抓第 1 页' % _cap)
                                elif _maxp <= 0:
                                    self._log('帖子翻页: 最多页不限 → 逐页翻到没有下一页为止（兜底 %d 页）' % _cap)
                                else:
                                    self._log('帖子翻页: 第 2-%d 页（按「帖子翻页 最多页」）' % _cap)
                                # ===== v3.1.46：让翻页自己判断「到头了」=====
                                # 旧逻辑只问「这一页有没有新 URL」。相册页底部永远挂着推荐位/广告，
                                # 每刷一次都能凑出 3-5 张「新图」→ 新增恒 > 0 → 一路翻到兜底上限，
                                # 日志就是「第 3 页新增 3 张…第 18 页新增 4 张」原地打转（每页 HTML 都是 267KB）。
                                # 现在先问页面自己三件事：地址真到第 N 页了吗 / 图是本相册的吗 / 还有料吗。
                                _p0 = url_page_no(url) or 1
                                _alb = ''
                                _alb = self._album_id(url)   # v3.1.49：同上
                                if _p0 > 1:
                                    self._log('站内翻页: 起始地址已是第 %d 页，从第 %d 页接着翻（不重复抓）'
                                              % (_p0, _p0 + 1))
                                _thin = 0        # 连续「薄页」计数（新增 ≤2 张）
                                _dead = 0        # 连续「翻不过去」计数
                                _ok_form = None  # 记住一次就有效的地址形式，后面不再四个都试

                                def _keep(uu):
                                    """只收本相册的图：别的相册 / 头像 / 推荐位 / JS 误抓碎片统统丢掉。"""
                                    return self._keep_xc_url(uu, _alb)

                                for n in range(_p0 + 1, _cap + 1):
                                    if self.stop_flag.is_set():
                                        self._log('已停止')
                                        break
                                    # v3.1.36：该站实测分页是「路径数字段、无扩展名」——…/photo/<id>/2
                                    #   …/2.html → 404；?page=2 → 被忽略仍回第1页；…/2 → 标题「第 2 页」
                                    #   ⚠️ v3.1.37：浏览器地址栏实测为「…/2#pics」——带 #pics 片段时
                                    #   前端才会真正加载该页图片；不带片段虽标题变「第 N 页」但图仍是第 1 页。故片段优先。
                                    post_base = base.rstrip('/')
                                    _forms = [('path#pics', '%s/%d#pics' % (post_base, n)),   # 该站真实形式（浏览器实测）
                                              ('path', '%s/%d' % (post_base, n)),
                                              ('html', '%s%d.html' % (base, n)),
                                              ('query', '%s?page=%d' % (post_base, n))]
                                    if _ok_form:
                                        _forms = [x for x in _forms if x[0] == _ok_form]
                                    added, used = 0, None
                                    _landed = 0      # 这一页实际停在第几页（0 = 页面没报页码）
                                    _hit_404 = False # v4.0.0：这一页是「页面不存在」→ 本轮结束
                                    for ci, (_fname, nxt) in enumerate(_forms):
                                        self._log('站内翻页: 第 %d 页 试%d %s' % (n, ci + 1, nxt))
                                        send_cdp(210 + n * 3 + ci, 'Page.navigate', {'url': nxt})
                                        for _w in range(8):
                                            if self.stop_flag.is_set():
                                                break
                                            time.sleep(0.5)
                                        send_cdp(230 + n * 3 + ci, 'Runtime.evaluate', {'expression': 'window.scrollTo(0,document.body.scrollHeight)', 'returnByValue': True})
                                        time.sleep(0.5)
                                        # 页面指纹：区分「这页没换」与「换了页但没图」（v3.1.36）
                                        pv = {}
                                        try:
                                            pf = send_cdp(265 + n * 3 + ci, 'Runtime.evaluate', {
                                                'expression': "(function(){return {t:(document.title||'').slice(0,50),"
                                                             "u:(location.href||'').slice(0,120),"
                                                             "n:document.querySelectorAll('img').length,"
                                                             "h:document.body?document.body.innerHTML.length:0};})()",
                                                'returnByValue': True})
                                            pv = (pf.get('result', {}).get('result', {}).get('value') or {})
                                            self._log('    ↳ 页面指纹: 标题=%s | img=%s | HTML=%sB | 当前URL=%s'
                                                      % (pv.get('t'), pv.get('n'), pv.get('h'), pv.get('u')))
                                        except Exception:
                                            pass
                                        # ⓪ v4.0.0：这一页是「页面不存在 / 404」→ 本帖已到头，
                                        # 立刻停止帖子翻页（以前会继续按 /N 硬翻，抓回一堆推荐位广告）
                                        if looks_not_found(str(pv.get('t') or '')):
                                            _hit_404 = True
                                            break
                                        # ① 页码自证：地址/标题里的页码必须真的等于 n，否则这个地址是死路
                                        _landed = (url_page_no(str(pv.get('u') or ''))
                                                   or title_page_no(str(pv.get('t') or '')))
                                        if _landed and _landed != n:
                                            self._log('    ↳ 没翻过去：请求第 %d 页，实际停在第 %d 页 → 换地址形式'
                                                      % (n, _landed))
                                            continue
                                        dr2 = send_cdp(250 + n * 3 + ci, 'Runtime.evaluate', {'expression': direct_js, 'returnByValue': True})
                                        new2 = dr2.get('result', {}).get('result', {}).get('value', []) or []
                                        _skipped = 0
                                        for u in new2:
                                            if not isinstance(u, str) or u in seen:
                                                continue
                                            # ② 归属校验：别的相册的图（推荐位/广告）不算新增，也不进下载队列
                                            if not _keep(u):
                                                _skipped += 1
                                                continue
                                            seen.add(u)
                                            self._cdp_direct_urls.append(u)
                                            added += 1
                                        if _skipped:
                                            self._log('    ↳ 丢弃 %d 个非本相册地址（推荐位/广告）' % _skipped)
                                        if added > 0:
                                            used = nxt
                                            _ok_form = _ok_form or _fname
                                            break
                                    if _hit_404:
                                        self._log('  第 %d 页返回「页面不存在」→ 本帖到头，停止帖子翻页' % n)
                                        break
                                    self._log('  第 %d 页新增 %d 张，累计 %d 张%s'
                                              % (n, added, len(self._cdp_direct_urls),
                                                 ('（用 %s）' % used) if used else ''))
                                    # v3.1.50：帖内翻页很慢（每页 4 个地址形式 × 8 秒等待），
                                    # 任务行得能看到翻到第几页、攒到多少张
                                    self._live_status(progress='第 %d 页 · %d 张'
                                                               % (n, len(self._cdp_direct_urls)))
                                    # ③ 到头判定（三条，任一成立就收手，不再靠「最多页」硬翻）
                                    if _landed and _landed < n:
                                        _dead += 1
                                        if _dead >= 2:
                                            self._log('连续 %d 页都翻不动（站点只到第 %d 页）→ 本帖到头，停止站内翻页'
                                                      % (_dead, _landed))
                                            break
                                        continue
                                    _dead = 0
                                    if added == 0 and _landed == n:
                                        self._log('  第 %d 页已确认到达但没有新图 → 本帖到头，停止站内翻页' % n)
                                        break
                                    if added <= 2:
                                        _thin += 1
                                        if _thin >= 2:
                                            self._log('连续 %d 页每页新增 ≤2 张 → 判定已到本帖末页，停止站内翻页' % _thin)
                                            break
                                    else:
                                        _thin = 0
                                    if added == 0:
                                        # 所有常见形式都试过仍无新增 —— 改用页面上真实的翻页链接/滚动加载
                                        self._log('站内翻页: 第 %d 页各形式均无新增，改为从页面找翻页入口' % n)
                                        alt = self._cdp_next_page_link(send_cdp, base, used or url)
                                        if not alt:
                                            got = self._cdp_scroll_sweep(
                                                send_cdp, direct_js, seen, self._cdp_direct_urls)
                                            if got:
                                                self._log('站内翻页: 无翻页链接，改用滚动加载补到 %d 张，'
                                                          '累计 %d 张' % (got, len(self._cdp_direct_urls)))
                                            else:
                                                self._log('站内翻页: 既无 /N.html 分页、无翻页链接、滚动也无新图 → '
                                                          '该帖只有第 1 页（模式: %s）' % url)
                                            break
                                        self._log('站内翻页: 改用页面翻页链接 → %s' % alt)
                                        send_cdp(270, 'Page.navigate', {'url': alt})
                                        for _w in range(8):
                                            if self.stop_flag.is_set():
                                                break
                                            time.sleep(0.5)
                                        send_cdp(271, 'Runtime.evaluate', {'expression': 'window.scrollTo(0,document.body.scrollHeight)', 'returnByValue': True})
                                        time.sleep(0.5)
                                        dr3 = send_cdp(272, 'Runtime.evaluate', {'expression': direct_js, 'returnByValue': True})
                                        new3 = dr3.get('result', {}).get('result', {}).get('value', []) or []
                                        add3 = 0
                                        for u in new3:
                                            if isinstance(u, str) and u not in seen:
                                                seen.add(u)
                                                self._cdp_direct_urls.append(u)
                                                add3 += 1
                                        self._log('  翻页链接新增 %d 张，累计 %d 张' % (add3, len(self._cdp_direct_urls)))
                                        if add3 == 0:
                                            self._log('站内翻页: 翻页链接也没有新图，收尾')
                                            break
                                        # 顺着这条链继续翻，最多到上限
                                        nxt = alt
                                        for _m in range(n + 1, _cap + 1):
                                            if self.stop_flag.is_set():
                                                break
                                            self._log('站内翻页: 跟随翻页链 %s' % nxt)
                                            send_cdp(280 + _m, 'Page.navigate', {'url': nxt})
                                            for _w in range(8):
                                                if self.stop_flag.is_set():
                                                    break
                                                time.sleep(0.5)
                                            dr4 = send_cdp(290 + _m, 'Runtime.evaluate', {'expression': direct_js, 'returnByValue': True})
                                            new4 = dr4.get('result', {}).get('result', {}).get('value', []) or []
                                            a4 = 0
                                            for u in new4:
                                                if isinstance(u, str) and u not in seen:
                                                    seen.add(u)
                                                    self._cdp_direct_urls.append(u)
                                                    a4 += 1
                                            if a4 == 0:
                                                break
                                            self._log('  翻页链新增 %d 张，累计 %d 张' % (a4, len(self._cdp_direct_urls)))
                                            nx = self._cdp_next_page_link(send_cdp, base, nxt)
                                            if not nx:
                                                break
                                            nxt = nx
                                        break
                        except Exception as _ape:
                            self._log('站内翻页中断（%s）→ 已抓到 %d 张，后续页未抓'
                                      % (str(_ape)[:80], len(self._cdp_direct_urls)))
                            try:
                                self._walk_bad.add(url)   # 别把半截结果记成「已完成」
                            except Exception:
                                pass
                        # ===== 视频轮播：点"下一个"收集同页多个视频（3/3 这种看图器）=====
                        try:
                            for _v in range(10):
                                if pixiv_artwork_id(url):
                                    break   # v4.2.25：pixiv 作品页没有「下一个」轮播，别乱点页面元素
                                # 点"下一个"按钮
                                send_cdp(300 + _v, 'Runtime.evaluate', {'expression': "(function(){var bs=document.querySelectorAll('a,button,div,span');for(var i=0;i<bs.length;i++){var t=(bs[i].textContent||'').trim();if(t.indexOf('下一个')>=0&&t.length<12){bs[i].click();return true;}}return false;})()"})
                                time.sleep(2)
                                dr_v = send_cdp(320 + _v, 'Runtime.evaluate', {'expression': "(function(){var v=document.querySelector('video');return (v&&(v.currentSrc||v.src))||'';})()", 'returnByValue': True})
                                vurl = dr_v.get('result', {}).get('result', {}).get('value', '') or ''
                                if vurl and vurl not in self._cdp_direct_urls:
                                    self._cdp_direct_urls.append(vurl)
                                    self._log('轮播视频: 新增 %s' % vurl[-60:])
                                else:
                                    break
                        except Exception as _ve:
                            self._log('视频轮播出错（忽略）: %s' % _ve)
                    except Exception as _e:
                        self._cdp_direct_urls = []
                        self._log('CDP直读原图: 提取失败（忽略，走HTML解析）: %s' % _e)
                    try:
                        _ws_holder['ws'].close()
                    except Exception:
                        pass

                    # 关闭独立标签页（复用用户标签页时不关闭）
                    if bws is not None:
                        try:
                            _send_browser_cmd(2, 'Target.closeTarget', {'targetId': target_id})
                            bws.close()
                        except Exception:
                            pass

                    if 'result' in result and 'result' in result['result']:
                        html = result['result']['result'].get('value', '')
                    if not html:
                        raise Exception('无法获取页面HTML')
                    self._log('CDP浏览器模式: 已获取页面HTML (长度=%d)' % len(html))
            except Exception as e:
                raise Exception('CDP浏览器模式连接失败: %s，请先启动调试浏览器（9222端口）' % e)
        elif render_mode == '浏览器渲染':
            from playwright.sync_api import sync_playwright
            with sync_playwright() as p:
                browser = None
                try:
                    browser = p.chromium.launch(headless=True, channel='chrome')
                except Exception:
                    try:
                        browser = p.chromium.launch(headless=True, channel='msedge')
                    except Exception:
                        browser = p.chromium.launch(headless=True)
                page_obj = browser.new_page()
                page_obj.goto(url, timeout=timeout * 1000, wait_until='networkidle')
                try:
                    # 等待页面初始加载
                    page_obj.wait_for_timeout(3000)
                    # 多次滚动页面，触发懒加载图片
                    for scroll_round in range(3):
                        # 滚动到页面底部
                        page_obj.evaluate('window.scrollTo(0, document.body.scrollHeight)')
                        page_obj.wait_for_timeout(2000)
                        # 滚动到页面中间
                        page_obj.evaluate('window.scrollTo(0, document.body.scrollHeight / 2)')
                        page_obj.wait_for_timeout(1000)
                    # 最后滚动回顶部
                    page_obj.evaluate('window.scrollTo(0, 0)')
                    page_obj.wait_for_timeout(1000)
                except Exception:
                    pass
                html = page_obj.content()
                browser.close()
        else:
            import requests
            import re
            # v4.1.3：4khd 按出口 IP 分流 —— 直连/多数机场出口拿到的是
            # ydf5yx.uuss.uk/4khd.php 那个 2.9KB 广告跳转壳（正文 0 张图），
            # 只有系统代理的出口是 200/100KB 的真 WordPress 页。
            # 这里显式点名系统代理通道，而不是等"直连失败"再回退（壳页是 200，不会触发回退）。
            _pref_page = 'direct'
            try:
                _sk_page = _site_rules.site_of(url) if _site_rules is not None else None
                if _sk_page == '4khd':
                    _pref_page = 'system'
                    self._log('站点规则[4khd]: 该站按出口 IP 分流，本次改走系统代理取页')
                elif _sk_page == 'ehentai':
                    # v4.2.3：e-hentai 直连在国内基本不通（CONNECT tunnel failed），
                    # 必须走系统代理；没开代理会直接报错，日志里能看到原因
                    _pref_page = 'system'
                    self._log('站点规则[e-hentai]: 该站需代理访问，本次改走系统代理取页')
            except Exception:
                _pref_page = 'direct'
            resp = http_get(url, headers=BROWSER_HEADERS, timeout=timeout, prefer=_pref_page)
            # 优先从HTML meta标签中提取编码
            html_content = resp.content
            detected_encoding = None
            try:
                # 尝试从meta标签中提取charset
                meta_match = re.search(r'charset=["\']?([\w-]+)', html_content[:2000].decode('ascii', errors='ignore'), re.IGNORECASE)
                if meta_match:
                    detected_encoding = meta_match.group(1).decode('ascii', errors='ignore')
            except Exception:
                pass
            # 如果没有检测到，使用响应自身的编码推断
            if not detected_encoding:
                # v4.0.2：curl_cffi 的 Response 没有 apparent_encoding（只有 charset_encoding），
                # 这里直接取属性会抛 AttributeError —— 而它就长在 _fetch_page 里，
                # 异常一路冒到「抓取失败」，表现是直连模式一条帖子都拿不到。
                for _enc_attr in ('apparent_encoding', 'charset_encoding', 'encoding'):
                    try:
                        _ev = getattr(resp, _enc_attr, None)
                    except Exception:
                        _ev = None
                    if _ev:
                        detected_encoding = _ev
                        break
            # 对于中文网站，优先尝试GBK
            if detected_encoding and detected_encoding.lower() in ('iso-8859-1', 'windows-1252', 'ascii'):
                detected_encoding = 'gbk'
            # 如果编码还是None，使用utf-8作为默认
            if not detected_encoding:
                detected_encoding = 'utf-8'
            try:
                html = html_content.decode(detected_encoding, errors='replace')
            except (LookupError, UnicodeDecodeError):
                # 如果解码失败，尝试GBK
                try:
                    html = html_content.decode('gbk', errors='replace')
                except Exception:
                    html = resp.text
            # ===== v4.0.3：直连拿到「假 404 / 空壳页」时，换出口池复核一次 =====
            # 实测 xchina 上同一页：直连 200 / 76KB（正常），机场节点回 200 / 1.1KB
            # 「页面不存在」——单看状态码分辨不出来。程序之前信了假页，于是
            #   · 列表页判「到底」→ 整个列表停止翻页（96 套只收 69 套）
            #   · 相册页判 404 → 整条帖子跳过（《浴室》116P+4V 就这么没的）
            # 这里只做「更长的那个胜出」：真 404 页通常只有 1~2KB，真实页几十上百 KB。
            if _pref_page == 'system' and _site_rules is not None:
                try:
                    if _site_rules.site_of(url) == '4khd' and _site_rules.is_gateway_shell(html):
                        self._log('站点规则[4khd]: 系统代理仍返回广告壳（%d 字节）'
                                  '→ 检查系统代理是否开着（本机是 127.0.0.1:10808）'
                                  % len(html or ''))
                except Exception:
                    pass
            # 走系统代理的站点（4khd）不再拿出口池复核 —— 池子也是广告壳，白等一轮
            if self._html_looks_invalid(html) and _pref_page != 'system':
                _h2 = ''
                try:
                    self._log('  直连拿到疑似无效页（%d 字节），换出口池复核...' % len(html or ''))
                    _r2 = http_get(url, headers=BROWSER_HEADERS, timeout=timeout, prefer='pool')
                    _c2 = _r2.content
                    _e2 = None
                    try:
                        _m2 = re.search(r'charset=["\']?([\w-]+)',
                                        (_c2[:2000] or b'').decode('ascii', errors='ignore'), re.I)
                        if _m2:
                            _e2 = _m2.group(1).decode('ascii', errors='ignore')
                    except Exception:
                        pass
                    if not _e2:
                        for _a2 in ('apparent_encoding', 'charset_encoding', 'encoding'):
                            try:
                                _e2 = getattr(_r2, _a2, None)
                            except Exception:
                                _e2 = None
                            if _e2:
                                break
                    if _e2 and str(_e2).lower() in ('iso-8859-1', 'windows-1252', 'ascii'):
                        _e2 = 'gbk'
                    try:
                        _h2 = (_c2 or b'').decode(_e2 or 'utf-8', errors='replace')
                    except Exception:
                        _h2 = _r2.text or ''
                except Exception as _ex:
                    self._log('  出口池复核失败: %s' % str(_ex)[:90])
                if _h2 and len(_h2) > len(html or ''):
                    self._log('  复核拿到有效页（%d 字节），采纳' % len(_h2))
                    html = _h2
        # v4.0.2：拿到的是 Cloudflare 挑战页 / 访问被拒页时，立刻给明确原因。
        # 以前这种页面会一路走成「识别 0 个帖子 → 回退单页 → 建 untitled 空目录」，
        # 用户只看到 0，不知道是「被拦了」还是「规则不匹配」。
        try:
            _tm = re.search(r'<title[^>]*>(.*?)</title>', html or '', re.S | re.I)
            _pt = _tm.group(1).strip() if _tm else ''
        except Exception:
            _pt = ''
        # ===== v4.2.14：登录墙识别 =====
        # vipzpt.com 这类站整站都要登录：任何路径都 302 到 /user/login.php，回 200 的登录页。
        # 以前会一路走成「识别 0 个帖子 / 0 张图 → 建 untitled 空目录」，看起来像规则不匹配。
        try:
            _final = str(getattr(resp, 'url', '') or '')
        except Exception:
            _final = ''
        try:
            _has_pw = bool(re.search(r'<input[^>]+type\s*=\s*["\']?password', html or '', re.I))
            _login_url = bool(re.search(r'/(?:user/)?(?:login|signin|sign_in|passport)(?:\.php|\.html|/|$)',
                                        _final or url, re.I))
            _login_title = bool(re.search(r'登录|登陆|login|sign\s*in', _pt or '', re.I))
            if _has_pw and (_login_url or _login_title):
                # ===== v4.2.14：Cookie 过期自动续期 =====
                # 用户只需要「在浏览器里登录过一次」：Cookie 存在配置里长期复用；
                # 一旦站点把它作废（PHP session 到期 / 改了密码 / 换 IP 触发风控），
                # 这里自动回浏览器 Cookie 库重新取一次并重试本页，不用手工再粘。
                # 限制：同一次抓取里最多每 5 分钟续一次，且每页只重试一次（_auth_retry 防递归）。
                try:
                    import time as _tm2
                    _now = _tm2.time()
                except Exception:
                    _now = 0.0
                _last = getattr(self, '_auth_refresh_at', 0.0) or 0.0
                if (not _auth_retry) and (_now - _last > 300):
                    self._auth_refresh_at = _now
                    _ck_new, _ua_new, _src_new = '', '', ''
                    try:
                        _ck_new, _ua_new, _src_new = self._auto_login_cookie(url, quiet=True)
                    except Exception:
                        _ck_new = ''
                    if _ck_new and _ck_new != USER_COOKIE:
                        set_user_cookie(_ck_new, url, ua=_ua_new)
                        self.cfg['user_cookie'] = _ck_new
                        self.cfg['user_cookie_url'] = url
                        self.cfg['user_cookie_ua'] = _ua_new
                        try:
                            save_config(self.cfg)
                        except Exception:
                            pass
                        self._log('登录态: 旧 Cookie 已被站点作废，已从%s自动续期 %d 个 → 重试本页'
                                  % (_src_new or '浏览器', len(_ck_new.split('; '))))
                        return self._fetch_page(url, timeout=timeout,
                                                page_follow=page_follow, _auth_retry=1)
                    elif _ck_new:
                        self._log('登录态: 浏览器里的 Cookie 和当前这份一样，说明那边也已经退出登录了')
                _hint = ('已配置登录 Cookie，但这个 Cookie 已被站点作废（或过期）。'
                         '请重新在浏览器里登录一次，再点开始即可自动接上'
                         if has_user_cookie() else
                         '工具不代管账号密码：请先在浏览器里登录该站，再点「Cookie」按钮，'
                         '粘贴 Cookie 值或整段「Copy as cURL」')
                raise RuntimeError(
                    '该页面需要登录（请求被跳到登录页：%s）。\n   %s'
                    % ((_final or url)[:120], _hint))
        except RuntimeError:
            raise
        except Exception:
            pass
        if looks_blocked(_pt, html or ''):
            raise RuntimeError(
                '被站点拦截（标题「%s」，HTTP %s）→ 当前 TLS 通道: %s。'
                '直连拿不到页面时请改用「浏览器模式」'
                % (_pt[:40] or '无标题',
                   getattr(locals().get('resp', None), 'status_code', '?'),
                   self._tls_backend_note()))
        from scrapling import Selector
        page = Selector(html)
        return html, page

    def _extract_post_links(self, page, base_url, html=None):
        """从列表页提取帖子链接

        优先用「卡片式条目」判据（v3.1.12 新增，对 /photo/id-xxx.html 这类
        非纯数字 ID 的相册/视频站有效），识别不到时回退下面的 URL 形态规则。
        """
        import re
        from urllib.parse import urljoin, urlparse

        # v4.2.9：xchina 列表页卡片第二行的模特名在这一层登记（全站唯一列表入口），
        # 详情页落盘时 save_subpath() 按 photo id 查表，不再拿标题首段猜人名。
        try:
            if html and _site_rules is not None and 'xchina' in (
                    urlparse(base_url).netloc or '').lower():
                _site_rules.register_xc_card_models(html, log=self._log)
        except Exception:
            pass

        # ===== 1) 卡片式条目：带图 + 同型反复出现 =====
        card_links = self._extract_card_links(page, base_url, html)

        # ===== 2) URL 形态规则（老逻辑，论坛类站点兜底）=====
        links = set()
        base_domain = urlparse(base_url).netloc.replace('www.', '')

        # 常见的详情页链接模式（包含Discuz等论坛模式）
        detail_patterns = [
            r'/\d+\.html', r'/article/\d+', r'/post/\d+', r'/photos/\d+',
            r'/album/\d+', r'/cos/\d+', r'/meinv/\d+', r'/content/\d+',
            r'/show/\d+', r'/view/\d+', r'/detail/\d+', r'/p/\d+',
            # Discuz论坛模式
            r'thread-\d+-\d+-\d+\.html',
            r'viewthread\.php\?tid=\d+',
            # PHPWind论坛模式
            r'read-htm-tid-\d+\.html',
            # 其他论坛模式
            r'/t/\d+', r'/topic/\d+', r'/threads/\d+',
        ]

        # 从 a 标签提取
        a_tags = page.css('a')
        for a in a_tags:
            href = a.attrib.get('href', '')
            if not href or href.startswith('#') or href.startswith('javascript:'):
                continue
            full_url = urljoin(base_url, href)
            url_lower = full_url.lower()
            # 同域名
            if base_domain not in full_url:
                continue
            # 过滤导航链接
            if any(kw in url_lower for kw in ['/category', '/tag', '/page', '/index', '/about', '/contact', '/login', '/register', '/search']):
                continue
            # 匹配详情页模式
            if any(re.search(pattern, url_lower) for pattern in detail_patterns):
                links.add(full_url)
            # 或者链接包含数字且不是导航页
            elif re.search(r'/\d+', url_lower) and not any(kw in url_lower for kw in ['/page/', '/list/']):
                links.add(full_url)

        rule_links = sorted(list(links))

        # v3.1.49：卡片识别会把「排序链接 / 模特主页 / 语言镜像列表页」也算成帖子。
        # 实测一次 24 套的模特页被识别成 36 个，其中 12 个是垃圾：
        #   ?sort=hot、?sort=comment、/model/<id>、es.xchina01.com/.../2 ……
        # 这些抓下去只有「页面不存在」+一堆推荐图，还会占掉增量进度。
        def _clean(lst, tag):
            kept, dropped = [], []
            for _u in lst:
                if self._is_post_url(_u, base_url):
                    kept.append(self._post_base_url(_u))   # v4.0.1：第 N 页折回相册首页
                else:
                    dropped.append(_u)
            # 折回之后可能撞车（/photo/<id> 与 /photo/<id>/4 是同一条），这里去重
            _uni, _seen_u = [], set()
            for _u in kept:
                if _u not in _seen_u:
                    _seen_u.add(_u)
                    _uni.append(_u)
            if len(_uni) != len(kept):
                self._log('帖子识别: %d 条「第 N 页」链接已折回相册首页（重复条目合并）'
                          % (len(kept) - len(_uni)))
            kept = _uni
            if dropped:
                self._log('帖子识别: 丢弃 %d 个非帖子链接（排序/聚合页/镜像），保留 %d 个'
                          % (len(dropped), len(kept)))
                for _d in dropped[:3]:
                    self._log('   ↳ 丢弃: %s' % _d[:100])
            return kept

        card_links = _clean(card_links, 'card')
        if card_links:
            self._log('帖子识别: 卡片式条目 %d 个（形态规则另有 %d 个，按卡片结果取）'
                      % (len(card_links), len(rule_links)))
            return card_links
        return _clean(rule_links, 'rule')

    def _extract_card_links(self, page, base_url, html=None, min_repeat=3):
        """卡片式条目识别：列表页里「带图 + 同型反复出现」的链接才是帖子

        判据（须全部满足）：
          1. 同域名
          2. 链接自身或内部含图片（<img> 或 background-image）—— 纯文字导航/分页天然排除
          3. 不在 pager/pagination/menu/nav/footer/header/breadcrumb 容器内
          4. 归一化形态在页面上出现 >= min_repeat 次（列表条目必然同型重复）
          5. 形态与当前页不同（否则「相关分类 / 同类列表页」会被当成帖子，
             实测某相册站列表页有 88 条 /photos/series-xxx.html 侧栏导航，全靠这条挡掉）
        识别不到返回 []，由调用方回退老的 URL 形态规则。
        """
        import re
        from urllib.parse import urljoin, urlparse
        from collections import Counter
        if not html:
            html = getattr(page, 'html_content', '') or ''
        if not html:
            return []
        try:
            from lxml import html as _LH
            doc = _LH.fromstring(html)
        except Exception as e:
            self._log('卡片式识别: HTML 解析失败（忽略）: %s' % str(e)[:80])
            return []
        base_domain = urlparse(base_url).netloc.replace('www.', '')
        cur_shape = url_shape(urlparse(base_url).path)
        bad_box = re.compile(r'pager|pagination|page-?nav|breadcrumb|footer|header|menu|\bnav\b', re.I)

        rows = []
        for a in doc.iter('a'):
            href = (a.get('href') or '').strip()
            if not href or href.startswith('#') or href.lower().startswith('javascript:'):
                continue
            full = urljoin(base_url, href)
            sp = urlparse(full)
            if sp.scheme not in ('http', 'https'):
                continue
            if sp.netloc.replace('www.', '') != base_domain:
                continue
            # 卡片判据：自身或内部含图片
            card = bool(a.findall('.//img')) or 'background-image' in (a.get('style') or '')
            if not card:
                card = bool(a.xpath('.//*[contains(@style,"background-image")]'))
            if not card:
                continue
            # 容器判据：排除导航/分页/页脚等区域里的链接
            box = ''
            p = a.getparent()
            for _i in range(3):
                if p is None:
                    break
                box += ' %s %s' % (p.tag or '', p.get('class') or '')
                p = p.getparent()
            if bad_box.search(box):
                continue
            rows.append((full, url_shape(sp.path)))

        if not rows:
            return []
        counts = Counter(shape for _u, shape in rows)

        def pick(threshold):
            out = []
            for u, shape in rows:
                if shape == cur_shape or counts[shape] < threshold:
                    continue
                if u not in out:
                    out.append(u)
            return out

        out = pick(min_repeat)
        if not out:
            out = pick(2)   # 列表页只有 2 个条目时也认
        return out

    # ===== v3.1.50：任务列表「活任务」行 =====
    # 背景：v3.1.45 起「起始网址是相册详情页」会转成单帖抓取，而单帖 / 回退抓取这条
    # 路径从来不往任务列表插行 —— 界面就是「共0个 | 成功0 | 失败0 …」，日志在飞、
    # 列表全空，看着像什么都没干。这里统一给「当前这条」一个可见行。
    def _tl_task(self, task_id=None, clear=False):
        """线程本地的「当前任务行」：全站模式是多线程并发，不能放进 self 里。"""
        import threading as _th
        if not hasattr(self, '_tl_local'):
            self._tl_local = _th.local()
        if clear:
            self._tl_local.task_id = None
        elif task_id is not None:
            self._tl_local.task_id = task_id
        return getattr(self._tl_local, 'task_id', None)

    def _live_status(self, progress=None, status=None, title=None):
        """更新线程当前任务行的进度/状态（没有当前行就静默跳过）。"""
        tid = self._tl_task()
        if not tid:
            return
        kw = {}
        if progress is not None:
            kw['progress'] = progress
        if status is not None:
            kw['status'] = status
        if title is not None:
            kw['title'] = title
        if not kw:
            return
        try:
            if self.task_tree.exists(tid):
                self._update_task(tid, **kw)
        except Exception:
            pass

    def _live_task(self, url, status='抓取中', title=''):
        """拿（必要时新建）当前这条的可见任务行。同一 URL 复用，换 URL 才新建。"""
        tid = getattr(self, '_live_task_id', None)
        try:
            if tid is not None and self.task_tree.exists(tid):
                cur = self.task_tree.item(tid, 'values')
                cur_url = cur[7] if len(cur) > 7 else ''
                if not cur_url or cur_url == url:
                    self.task_tree.set(tid, 'url', url)
                    self.task_tree.set(tid, 'progress', '0/0')
                    self.task_tree.set(tid, 'video_progress', '0/0')
                    self.task_tree.set(tid, 'speed', '0 KB/s')
                    self.task_tree.set(tid, 'status', status)
                    if title:
                        self.task_tree.set(tid, 'title', title)
                    self._update_task_stat()
                    return tid
        except Exception:
            pass
        try:
            no = len(self.task_tree.get_children()) + 1
            tid = self.task_tree.insert('', 'end', values=(
                no, title or url, '0/0', '0/0', '0 KB/s', status, '', url, time.strftime('%H:%M:%S')))
            self._live_task_id = tid
            try:
                self.task_tree.see(tid)
            except Exception:
                pass
            self._update_task_stat()
            return tid
        except Exception:
            return None

    def _drop_live_task(self):
        """真实任务行即将入表时，撤掉占位行（否则统计里多算一个）。"""
        tid = getattr(self, '_live_task_id', None)
        try:
            if tid is not None and self.task_tree.exists(tid):
                self.task_tree.delete(tid)
        except Exception:
            pass
        self._live_task_id = None

    def _update_task(self, task_id, **kwargs):
        """更新任务列表"""
        try:
            values = list(self.task_tree.item(task_id, 'values'))
            for key, val in kwargs.items():
                if key == 'progress':
                    values[2] = val
                elif key == 'video_progress':
                    values[3] = val
                elif key == 'speed':
                    values[4] = val
                elif key == 'status':
                    values[5] = val
                elif key == 'title':
                    values[1] = val
                elif key == 'save_dir':
                    values[6] = val
                elif key == 'url':
                    values[7] = val
            self.task_tree.item(task_id, values=values)
            # 更新任务统计
            self._update_task_stat()
        except Exception:
            pass

    def _retry_failed(self):
        """重试失败的任务"""
        if self.is_running:
            messagebox.showwarning('提示', '正在抓取中，请先停止')
            return

        failed_tasks = []
        for item in self.task_tree.get_children():
            vals = self.task_tree.item(item, 'values')
            status = vals[5] if len(vals) > 5 else ''
            # 重试"失败"和"部分失败"的任务
            if status in ('失败', '部分失败'):
                failed_tasks.append((item, vals))

        if not failed_tasks:
            self._log('没有失败的任务')
            return

        self._log('准备重试 %d 个失败任务...' % len(failed_tasks))

        # 收集失败任务的URL
        retry_urls = []
        for item, vals in failed_tasks:
            # 优先从隐藏的url列（索引7）获取URL，如果没有则从第二列（索引1）获取
            url = ''
            if len(vals) > 7 and vals[7]:
                url = vals[7]
            elif len(vals) > 1 and vals[1]:
                url = vals[1]
            if url and url.startswith('http'):
                retry_urls.append(url)
                # 重置任务状态（保留所有列）
                save_dir = vals[6] if len(vals) > 6 else ''
                post_url = vals[7] if len(vals) > 7 else url
                self.task_tree.item(item, values=(vals[0], vals[1], '0/0', '0/0',
                                                   '0 KB/s', '等待', save_dir, post_url))

        if not retry_urls:
            self._log('没有找到有效的任务URL')
            return

        # 保存设置
        self._save_settings()

        self.is_running = True
        self.stop_flag.clear()
        self.start_btn.config(state='disabled')
        self.stop_btn.config(state='normal')
        self._show_run_bar(True)  # 重试时同样要让运行控制行出现

        save_dir = self.dir_var.get().strip()
        max_threads = int(self.threads_var.get() or '8')
        timeout = int(self.timeout_var.get() or '15')
        min_size = int(self.min_size_var.get() or '0')

        # 在线程中重试失败任务
        def retry_worker():
            try:
                total = len(retry_urls)
                success_count = 0
                fail_count = 0
                for i, url in enumerate(retry_urls):
                    if self.stop_flag.is_set():
                        self._log('已停止重试')
                        break
                    self._log('[%d/%d] 重试: %s' % (i + 1, total, url[:80]))
                    try:
                        # 找到对应的任务ID
                        task_id = None
                        for item, vals in failed_tasks:
                            if len(vals) > 1 and vals[1] == url:
                                task_id = item
                                break
                        result = self._crawl_single_page(url, save_dir, max_threads, timeout, min_size, task_id=task_id)
                        # _crawl_single_page返回的是(success, fail, skipped)元组
                        if result and len(result) >= 2 and result[0] > 0:
                            success_count += 1
                        else:
                            fail_count += 1
                    except Exception as e:
                        fail_count += 1
                        self._log('重试失败: %s' % e)
                self._log('重试完成: 成功%d个, 失败%d个' % (success_count, fail_count))
            except Exception as e:
                import traceback
                self._log('重试出错: %s' % e)
                self._log('详细错误: %s' % traceback.format_exc())
            finally:
                self._finish_crawl()

        thread = threading.Thread(target=retry_worker, daemon=True)
        thread.start()

    def _is_debug_browser_running(self):
        """检测9222端口是否有调试浏览器在运行"""
        import socket
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(1)
            result = sock.connect_ex(('127.0.0.1', 9222))
            sock.close()
            return result == 0
        except Exception:
            return False

    def _debug_port_http_ok(self, timeout=3):
        """直连 127.0.0.1:9222 做一次 HTTP 探测（不经过任何代理/环境变量）。
        仅靠 socket connect 会被瞬时资源不足误判；HTTP 拿到 200 才算真可用。"""
        import socket
        try:
            s = socket.create_connection(('127.0.0.1', 9222), timeout=timeout)
            try:
                s.settimeout(timeout)
                s.sendall(b'GET /json/version HTTP/1.1\r\nHost: 127.0.0.1:9222\r\nConnection: close\r\n\r\n')
                data = s.recv(256)
            finally:
                s.close()
            return b'200' in data[:20]
        except Exception:
            return False

    def _debug_browser_usable(self):
        """调试浏览器是否可用：socket 通 或 HTTP 探测通，任一成立即算可用。"""
        return self._is_debug_browser_running() or self._debug_port_http_ok()

    # v4.2.26：类级锁 + 冷却时间 —— 全程序同一时刻最多只有一次真正的 Chrome 启动
    _debug_launch_lock = None
    _debug_launch_last = 0.0

    def _ensure_debug_browser(self, wait_timeout=15):
        """确保调试浏览器可用 —— 全程序唯一允许触发「启动调试浏览器」的入口。

        v4.2.26：4 个抓取线程各自检测 9222、各自启动 Chrome，是「弹出一堆窗口」的根因。
        这里用类级互斥锁 + 冷却时间把启动动作串行化：同一时刻最多只有一次真正的启动，
        其余线程只等端口就绪，绝不重复拉起 Chrome。
        """
        import time, threading
        cls = type(self)
        if cls._debug_launch_lock is None:
            cls._debug_launch_lock = threading.Lock()
        if self._debug_browser_usable():
            return True
        # 冷却期内（刚启动过/刚失败过）只等，不再发起新的启动
        if time.time() - getattr(cls, '_debug_launch_last', 0.0) < 20:
            for _ in range(int(wait_timeout)):
                time.sleep(1)
                if self._debug_browser_usable():
                    return True
            return False
        with cls._debug_launch_lock:
            if self._debug_browser_usable():
                return True
            if time.time() - getattr(cls, '_debug_launch_last', 0.0) >= 20:
                cls._debug_launch_last = time.time()
                self._log('未检测到调试浏览器（9222端口），正在自动启动...')
                self._launch_debug_browser()
            for _ in range(int(wait_timeout)):
                time.sleep(1)
                if self._debug_browser_usable():
                    return True
            # 本轮没拉起来：重置冷却，避免其他线程/重试立刻又去启动 Chrome
            cls._debug_launch_last = time.time()
            return False

    def _debug_profile_dir(self):
        """调试浏览器专用的 user-data-dir（与日常 Chrome 隔离，否则 Chrome 136+ 调试端口不生效）"""
        return os.path.join(os.path.expanduser('~'), 'AppData', 'Local', 'WebGrabber', 'debug_profile')

    def _prepare_debug_profile(self, user_data_dir):
        """清理上次异常退出留下的会话残留（避免下次启动弹「Chrome 未正确关闭/恢复页面」）"""
        import shutil
        try:
            for f in ('Last Session', 'Last Tabs', 'Current Session', 'Current Tabs'):
                p = os.path.join(user_data_dir, f)
                if os.path.exists(p):
                    os.remove(p)
            for sd in (os.path.join(user_data_dir, 'Default', 'Session'),
                       os.path.join(user_data_dir, 'Default', 'Snapshots')):
                if os.path.exists(sd):
                    shutil.rmtree(sd, ignore_errors=True)
        except Exception as e:
            self._log('清理会话残留失败: %s' % e)

    def _find_browser_exe(self, choice='Chrome'):
        """按用户选择返回 (可执行文件路径, 浏览器名)；两个都没装则返回 (None, None)"""
        chrome_paths = [
            r'C:\Program Files\Google\Chrome\Application\chrome.exe',
            r'C:\Program Files (x86)\Google\Chrome\Application\chrome.exe',
            os.path.join(os.path.expanduser('~'), 'AppData', 'Local', 'Google', 'Chrome', 'Application', 'chrome.exe'),
        ]
        edge_paths = [
            r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe',
            r'C:\Program Files\Microsoft\Edge\Application\msedge.exe',
        ]
        # 用户选的那个优先，没装则退回另一个
        order = ([('Edge', edge_paths), ('Chrome', chrome_paths)] if choice == 'Edge'
                 else [('Chrome', chrome_paths), ('Edge', edge_paths)])
        for name, paths in order:
            for p in paths:
                if os.path.exists(p):
                    return p, name
        return None, None

    def _debug_browser_root_pids(self):
        """本程序自己启动的调试浏览器「主进程」PID 集合。
        按 debug_profile 目录识别（与「独立窗口」「清理残留」用的是同一标记），排除 --type= 子进程。"""
        import re as _re
        import subprocess
        try:
            ps = (
                "Get-CimInstance Win32_Process -Filter \"Name='chrome.exe' OR Name='msedge.exe'\" | "
                "Where-Object { $_.CommandLine -like '*WebGrabber*debug_profile*' -and $_.CommandLine -notlike '*--type=*' } | "
                "ForEach-Object { 'PID:' + $_.ProcessId }"
            )
            r = subprocess.run(['powershell', '-NoProfile', '-Command', ps],
                               timeout=12, capture_output=True,
                               creationflags=subprocess.CREATE_NO_WINDOW)
            # 直接按字节抽取，避免 PowerShell 输出编码（GBK/UTF-8）不一致
            return set(int(x) for x in _re.findall(rb'PID:(\d+)', r.stdout))
        except Exception:
            return set()

    def _top_level_window_pids(self):
        """桌面上所有「可见」顶层窗口所属的 PID 集合"""
        import ctypes
        from ctypes import wintypes
        pids = set()
        try:
            EnumWindows = ctypes.windll.user32.EnumWindows
            EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
            IsWindowVisible = ctypes.windll.user32.IsWindowVisible
            GetWindowThreadProcessId = ctypes.windll.user32.GetWindowThreadProcessId

            def cb(hwnd, lParam):
                if IsWindowVisible(hwnd):
                    pid = wintypes.DWORD()
                    GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                    pids.add(pid.value)
                return True

            EnumWindows(EnumWindowsProc(cb), 0)
        except Exception:
            pass
        return pids

    def _debug_browser_visible_pid(self):
        """本程序的调试浏览器「确实有可见窗口」时返回其主进程 PID，否则 None。
        用来区分「真的可用」和「端口被残留进程占着、但窗口根本看不见」——后者会让
        「启动调试浏览器」误判成已在运行而静默返回（用户感觉点了没反应）。"""
        pids = self._debug_browser_root_pids()
        if not pids:
            return None
        hit = sorted(pids & self._top_level_window_pids())
        return hit[0] if hit else None

    def _embedded_browser_alive(self):
        """本程序当前嵌入的浏览器窗口是否仍然有效且可见。
        注意：嵌入后它是本程序的子窗口，不再是「顶层窗口」，所以不能用
        _debug_browser_visible_pid()（那只找桌面上的顶层窗口）来判断，否则
        会把「已经正常嵌入、用得好好的」误判成残留而反复重启。"""
        import ctypes
        hwnd = getattr(self, 'browser_hwnd', None)
        if not hwnd:
            return False
        try:
            user32 = ctypes.windll.user32
            if not user32.IsWindow(hwnd):
                return False
            return bool(user32.IsWindowVisible(hwnd))
        except Exception:
            return False

    def _wait_debug_port_free(self, timeout=8):
        """等待 9222 端口释放（刚杀完进程时 Chrome 还要一点时间才真正退出）"""
        import time
        t0 = time.time()
        while time.time() - t0 < timeout:
            if not self._is_debug_browser_running():
                return True
            time.sleep(0.4)
        return False

    def _kill_stale_debug_browser(self):
        """杀掉占用debug_profile目录但未开启调试端口的残留Chrome进程"""
        import subprocess
        try:
            ps = (
                "Get-CimInstance Win32_Process -Filter \"Name='chrome.exe'\" | "
                "Where-Object { $_.CommandLine -like '*WebGrabber*debug_profile*' } | "
                "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
            )
            result = subprocess.run(
                ['powershell', '-NoProfile', '-Command', ps],
                timeout=15, capture_output=True,
                # v4.2.24: GUI 进程无控制台，不传 CREATE_NO_WINDOW 时 Win11 偶尔控制台宿主分配失败 → 0x800700e8
                creationflags=subprocess.CREATE_NO_WINDOW
            )
            if result.returncode != 0:
                self._log('清理残留Chrome进程返回码=%s（可能没有残留，或清理失败）' % result.returncode)
            else:
                self._log('已清理占用调试配置目录的残留Chrome进程')
            return True
        except Exception as e:
            self._log('清理残留Chrome进程失败: %s' % e)
            return False

    def _launch_debug_browser(self):
        """启动调试浏览器（9222端口）并嵌入到软件里"""
        import subprocess
        import shutil
        import time

        # ===== 「已在运行」不能只看端口 =====
        # 端口通只能说明有东西在监听 9222。若上次运行（或另一个实例）留下的调试浏览器
        # 退出得不干净，会占着端口、窗口却看不见——这时直接 return，用户就是「点了没反应」。
        # 所以：必须「有可见窗口」才复用，否则清掉残留重新启动。这与用户手工先点一下
        # 「独立窗口」再点本按钮的效果一致，但不需要他手动做。
        if self._is_debug_browser_running():
            # a) 已经嵌进本程序、窗口也还在 → 名副其实的「无需重复启动」，什么都不做
            if self._embedded_browser_alive():
                self._log('调试浏览器已在运行（已嵌入本程序），无需重复启动')
                return
            # b) 桌面上有它的独立可见窗口（例如之前用「独立窗口」开的）→ 拉进本程序
            pid = self._debug_browser_visible_pid()
            if pid:
                self._debug_browser_pid = pid
                self._debug_browser_started = True
                self._embed_retry = 0
                self._log('调试浏览器已在运行（PID=%d），正在把它嵌入到软件窗口...' % pid)
                self._embed_browser()
                return
            # c) 端口通、但窗口完全看不见（上次退出的残留）→ 清理重启
            self._log('9222 端口被占用但没有可见的调试浏览器窗口（多为上次退出后的残留），正在清理并重启...')

        # 清掉占用调试配置目录的残留进程，并等端口真正释放
        # （刚杀完进程时端口不会立刻空出来，直接启动新实例会因端口冲突起不来 → 又变成「没反应」）
        self._kill_stale_debug_browser()
        if not self._wait_debug_port_free():
            # v4.2.26：端口还被占着（旧 Chrome 没杀掉）时绝不能再 Popen 一个 chrome.exe——
            # 同 user-data-dir 的新进程会把请求转交给旧实例，等于在旧 Chrome 里再弹一个窗口。
            if self._debug_port_http_ok() or self._is_debug_browser_running():
                self._log('9222 端口仍在使用中（旧调试浏览器未关闭），不再重复启动，直接复用')
                return
            self._log('9222 端口仍被其他程序占用，调试浏览器可能无法正常工作')

        # 使用独立的调试配置目录（Chrome 136+使用默认User Data目录时调试端口不生效）
        user_data_dir = self._debug_profile_dir()
        os.makedirs(user_data_dir, exist_ok=True)
        self._prepare_debug_profile(user_data_dir)

        # 获取用户选择的浏览器
        browser_choice = getattr(self, 'browser_choice_var', None)
        choice = browser_choice.get() if browser_choice else 'Chrome'
        browser_path, browser_name = self._find_browser_exe(choice)

        if not browser_path:
            self._log('未找到Chrome或Edge浏览器，请手动启动调试浏览器')
            return

        # 构建启动命令
        cmd = [
            browser_path,
            '--remote-debugging-port=9222',
            '--remote-allow-origins=*',
            '--no-first-run',
            '--no-default-browser-check',
            '--disable-session-crashed-bubble',
            '--disable-features=InfiniteSessionRestore',
            '--disable-gpu',
            '--disable-gpu-compositing',
            '--disable-backgrounding-occluded-windows',
            '--disable-renderer-backgrounding',
            # ===== v4.0.4：调试浏览器绕开系统代理 + 忽略证书错误 =====
            # 现象：打开 xchina01.com 弹「你的连接不是专用连接 / 证书来自 jsdelivr.net」。
            # 本机 DNS 解析 xchina01.com 是 104.21.62.212 / 172.67.139.87（Cloudflare，正确），
            # jsdelivr 走的是 151.101.x.x（Fastly）—— 完全不是同一批 IP。也就是说请求被
            # 系统代理（注册表 127.0.0.1:10819）按规则错误分流到了 jsdelivr 的 CDN，
            # 服务器回的是它自己的证书，域名对不上 → ERR_CERT_COMMON_NAME_INVALID。
            # 程序的直连通道 trust_env=False 本来就不吃这个代理，所以「直连能抓、浏览器打不开」。
            # ① v4.2.23：去掉 --no-proxy-server，调试浏览器改走系统代理（否则整窗无法翻墙）；
            #    原本 xchina01.com 的证书问题交给系统代理例外名单（ProxyOverride 加 xchina01.com）直连处理。
            # ② --ignore-certificate-errors：万一出口仍被中间人，至少不弹窗挡住导航。
            '--ignore-certificate-errors',
            '--user-data-dir=%s' % user_data_dir,
        ]

        # 尝试自动加载用户默认Chrome里的油猴(Tampermonkey)扩展
        try:
            default_chrome_dir = os.path.join(os.path.expanduser('~'), 'AppData', 'Local', 'Google', 'Chrome', 'User Data')
            tm_dir = os.path.join(default_chrome_dir, 'Default', 'Extensions', 'dhdgffkkebhmkfjojejmpbldmpobfkfo')
            if os.path.exists(tm_dir):
                versions = [d for d in os.listdir(tm_dir) if os.path.isdir(os.path.join(tm_dir, d))]
                if versions:
                    # 取版本号最大的
                    versions.sort()
                    tm_ext = os.path.join(tm_dir, versions[-1])
                    cmd.append('--load-extension=%s' % tm_ext)
                    self._log('已自动加载油猴(Tampermonkey)扩展: %s' % tm_ext)
                    # 复制油猴脚本数据到独立配置目录
                    src_data = os.path.join(default_chrome_dir, 'Default', 'Local Extension Settings', 'dhdgffkkebhmkfjojejmpbldmpobfkfo')
                    dst_data = os.path.join(user_data_dir, 'Default', 'Local Extension Settings', 'dhdgffkkebhmkfjojejmpbldmpobfkfo')
                    if os.path.exists(src_data):
                        try:
                            if os.path.exists(dst_data):
                                shutil.rmtree(dst_data)
                            os.makedirs(os.path.dirname(dst_data), exist_ok=True)
                            shutil.copytree(src_data, dst_data, ignore=shutil.ignore_patterns('LOCK', '*.log'))
                            self._log('已复制油猴脚本数据到调试配置')
                        except Exception as e:
                            self._log('复制油猴脚本数据失败: %s（可在调试浏览器里手动安装油猴）' % e)
        except Exception as e:
            self._log('自动加载油猴失败: %s（可在调试浏览器里手动安装油猴）' % e)

        # 启动浏览器（不带 CREATE_NEW_CONSOLE：那是多余的黑色控制台窗口，且打包成
        # 无控制台的 exe 后标准句柄无效，容易让 Popen 直接失败；显式重定向到 DEVNULL 更稳）
        self._log('正在启动%s调试浏览器（9222端口）...' % browser_name)
        try:
            proc = subprocess.Popen(
                cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self._debug_browser_pid = proc.pid
            self._debug_browser_started = True
            self._embed_retry = 0
            self._log('%s调试浏览器已启动（PID=%d），正在嵌入...' % (browser_name, proc.pid))
            # 延迟嵌入浏览器窗口
            self.root.after(3000, lambda: self._embed_browser())
        except Exception as e:
            self._log('启动调试浏览器失败: %s' % e)

    def _embed_browser(self):
        """把浏览器窗口嵌入到软件里"""
        try:
            import ctypes
            from ctypes import wintypes

            # 查找浏览器窗口
            EnumWindows = ctypes.windll.user32.EnumWindows
            EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
            GetWindowText = ctypes.windll.user32.GetWindowTextW
            GetWindowTextLength = ctypes.windll.user32.GetWindowTextLengthW
            IsWindowVisible = ctypes.windll.user32.IsWindowVisible
            GetClassName = ctypes.windll.user32.GetClassNameW
            GetWindowThreadProcessId = ctypes.windll.user32.GetWindowThreadProcessId

            found_hwnd = None
            browser_choice = getattr(self, 'browser_choice_var', None)
            choice = browser_choice.get() if browser_choice else 'Chrome'
            target_pid = getattr(self, '_debug_browser_pid', None)
            # 没有 PID 时（复用已在运行的浏览器）先查出自家调试浏览器的进程号，
            # 否则下面的标题匹配可能把「用户日常浏览器的窗口」嵌进来
            own_pids = set()
            if not target_pid:
                own_pids = self._debug_browser_root_pids()

            def enum_callback(hwnd, lParam):
                nonlocal found_hwnd
                if not IsWindowVisible(hwnd):
                    return True
                pid = wintypes.DWORD()
                GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                hpid = pid.value
                # 优先按启动时的 PID 精确匹配（最可靠，不依赖窗口标题）
                if target_pid:
                    if hpid == target_pid:
                        found_hwnd = hwnd
                        return False
                    return True
                # 只能按标题匹配时，先把范围限定在自家调试浏览器的进程内
                if own_pids and hpid not in own_pids:
                    return True
                length = GetWindowTextLength(hwnd)
                if length == 0:
                    return True
                buf = ctypes.create_unicode_buffer(length + 1)
                GetWindowText(hwnd, buf, length + 1)
                title = buf.value
                # 精确查找Chrome或Edge主窗口
                class_buf = ctypes.create_unicode_buffer(256)
                GetClassName(hwnd, class_buf, 256)
                class_name = class_buf.value
                # Chrome和Edge的主窗口类名都是Chrome_WidgetWin_1
                is_chrome = class_name == 'Chrome_WidgetWin_1' and ('Chrome' in title or 'Google Chrome' in title or '新标签页' in title)
                is_edge = class_name == 'Chrome_WidgetWin_1' and ('Edge' in title or 'Microsoft Edge' in title or '新建标签页' in title)
                # 根据用户选择过滤
                if choice == 'Chrome' and not is_chrome:
                    return True
                if choice == 'Edge' and not is_edge:
                    return True
                if (is_chrome or is_edge) and len(title) > 0:
                    found_hwnd = hwnd
                    return False
                return True

            EnumWindows(EnumWindowsProc(enum_callback), 0)

            if not found_hwnd:
                # 加次数上限：原来会每 2 秒无限重试，用户点了没窗口出现就一直静默刷日志
                self._embed_retry = getattr(self, '_embed_retry', 0) + 1
                if self._embed_retry <= 6:
                    self._log('未找到调试浏览器窗口，稍后重试...（%d/6）' % self._embed_retry)
                    self.root.after(2000, self._embed_browser)
                else:
                    self._embed_retry = 0
                    self._log('始终没找到调试浏览器窗口。若浏览器没出现，请点「独立窗口」启动一次，'
                              '或确认 9222 端口未被其他程序占用')
                return

            self._embed_retry = 0
            self.browser_hwnd = found_hwnd

            # 获取宿主窗口句柄
            self.browser_frame.update_idletasks()
            host_hwnd = self.browser_frame.winfo_id()

            # 嵌入浏览器窗口
            SetParent = ctypes.windll.user32.SetParent
            SetParent(found_hwnd, host_hwnd)

            # v3.1.17：宿主窗口加 WS_CLIPCHILDREN/WS_CLIPSIBLINGS，防止 Tk 重绘父背景时
            # 覆盖嵌入的浏览器，导致「部分区域刷不出来」
            try:
                GWL_STYLE = -16
                WS_CLIPCHILDREN = 0x02000000
                WS_CLIPSIBLINGS = 0x04000000
                _gwl = ctypes.windll.user32.GetWindowLongW
                _swl = ctypes.windll.user32.SetWindowLongW
                _st = _gwl(host_hwnd, GWL_STYLE)
                _swl(host_hwnd, GWL_STYLE, _st | WS_CLIPCHILDREN | WS_CLIPSIBLINGS)
                self._log('已给浏览器宿主设置 WS_CLIPCHILDREN（防刷不出）')
            except Exception:
                pass

            # 先切到浏览器页签并刷新布局，确保宿主窗口拿到真实尺寸
            self.content_notebook.select(2)
            self.browser_frame.update_idletasks()
            self.browser_frame.update()

            # 调整浏览器窗口大小（多次调整+尺寸抖动，强制 Chrome 重新布局渲染）
            MoveWindow = ctypes.windll.user32.MoveWindow
            width = self.browser_frame.winfo_width()
            height = self.browser_frame.winfo_height()
            MoveWindow(found_hwnd, 0, 0, width, height, True)
            # 延迟多次执行抖动调整，修复嵌入后图标/图层不绘制的问题
            self.root.after(150, lambda: self._resize_browser(jitter=True))
            self.root.after(600, lambda: self._resize_browser(jitter=True))
            self.root.after(1800, lambda: self._resize_browser(jitter=True))
            # 嵌入完成后隐藏-显示强制全量重绘（等效且强于手动拖动，favicon/图标必出）
            self.root.after(2500, self._force_browser_redraw)
            # 激进重排：极小尺寸强制重排+连续10次调整+枚举子窗口同步（v2.2.6 验证过的方案）
            self.root.after(3000, self._aggressive_resize)
            # 嵌入完成后自动刷新页面一次，强制完整重绘（图标/快捷方式必出）
            self.root.after(4000, self._browser_reload_once)

            self._log('浏览器已嵌入到「浏览器」页签')
            self.browser_hint.pack_forget()  # 隐藏提示标签
            # v3.1.17：周期自愈——尺寸/渲染与宿主不符时强制重排（缓解「刷不出来」）
            self.root.after(1200, self._browser_size_watch)

            # 绑定窗口大小变化事件
            self.browser_frame.bind('<Configure>', self._on_browser_resize)

        except Exception as e:
            self._log('嵌入浏览器失败: %s' % e)

    def _browser_size_watch(self):
        """周期自愈：检测嵌入浏览器尺寸/渲染是否贴合宿主，不符则强制重排重绘（缓解『刷不出来』）"""
        try:
            hwnd = getattr(self, 'browser_hwnd', None)
            if not hwnd:
                return
            import ctypes
            from ctypes import wintypes
            MoveWindow = ctypes.windll.user32.MoveWindow
            GetClientRect = ctypes.windll.user32.GetClientRect
            RedrawWindow = ctypes.windll.user32.RedrawWindow
            self.browser_frame.update_idletasks()
            tw, th = self.browser_frame.winfo_width(), self.browser_frame.winfo_height()
            if tw <= 0 or th <= 0:
                return
            r = wintypes.RECT()
            if GetClientRect(hwnd, ctypes.byref(r)):
                if abs(r.right - tw) > 2 or abs(r.bottom - th) > 2:
                    MoveWindow(hwnd, 0, 0, tw, th, True)
                    RedrawWindow(hwnd, None, None, 0x0001 | 0x0100)  # RDW_INVALIDATE|RDW_UPDATENOW
                    # 轻微抖动强制 Chrome 重排渲染
                    MoveWindow(hwnd, 0, 0, max(1, tw - 1), th, True)
                    self.root.after(150, lambda: MoveWindow(hwnd, 0, 0, tw, th, True))
        except Exception:
            pass
        self.root.after(1500, self._browser_size_watch)

    def _resize_browser(self, jitter=False):
        """调整浏览器窗口大小以适应宿主窗口；jitter=True 时做尺寸抖动强制 Chrome 重排渲染"""
        if self.browser_hwnd:
            try:
                import ctypes
                MoveWindow = ctypes.windll.user32.MoveWindow
                RedrawWindow = ctypes.windll.user32.RedrawWindow
                self.browser_frame.update_idletasks()
                self.browser_frame.update()
                width = self.browser_frame.winfo_width()
                height = self.browser_frame.winfo_height()
                if width > 0 and height > 0:
                    MoveWindow(self.browser_hwnd, 0, 0, width, height, True)
                    if jitter:
                        # 先明显缩小120px（真实尺寸变化，慢速间隔），延迟后再恢复——等效"拖动窗口"，强制Chrome重排渲染
                        MoveWindow(self.browser_hwnd, 0, 0, width, max(1, height - 120), True)
                        self.root.after(500, lambda: MoveWindow(self.browser_hwnd, 0, 0, width, height, True))
                    # 强制立即重绘
                    RedrawWindow(self.browser_hwnd, None, None, 0x0001 | 0x0100)  # RDW_INVALIDATE | RDW_UPDATENOW
            except Exception:
                pass

    def _aggressive_resize(self):
        """激进重排：极小尺寸强制重排 → 连续10次调整 → 第5次后枚举子窗口同步（v2.2.6 验证方案）"""
        try:
            import ctypes
            import time
            from ctypes import wintypes
            MoveWindow = ctypes.windll.user32.MoveWindow
            EnumChildWindows = ctypes.windll.user32.EnumChildWindows
            EnumProc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
            hwnd = self.browser_hwnd
            if not hwnd:
                return
            w = self.browser_frame.winfo_width()
            h = self.browser_frame.winfo_height()
            if w <= 0 or h <= 0:
                w, h = 900, 600

            def cb(hwnd_child, lp):
                try:
                    MoveWindow(hwnd_child, 0, 0, w, h, True)
                except Exception:
                    pass
                return True

            for i in range(10):
                if i == 0:
                    # 极小尺寸强制 Chrome 完整重排
                    MoveWindow(hwnd, 0, 0, max(100, w // 3), max(100, h // 3), True)
                else:
                    MoveWindow(hwnd, 0, 0, w, h, True)
                if i >= 5:
                    # 第5次后枚举所有子窗口（Chrome 内层渲染窗口）同步调整
                    EnumChildWindows(hwnd, EnumProc(cb), 0)
                self.root.update_idletasks()
                time.sleep(0.05)
            self._log('激进重排完成（极小尺寸+10次调整+子窗口同步）')
        except Exception:
            pass

    def _force_browser_redraw(self):
        """隐藏再显示浏览器窗口，强制 Windows 全量重绘（修复嵌入后图标/favicon 不绘制）"""
        try:
            import ctypes
            ShowWindow = ctypes.windll.user32.ShowWindow
            if self.browser_hwnd:
                ShowWindow(self.browser_hwnd, 0)  # SW_HIDE
                self.root.after(400, lambda: self._show_browser_after_hide())
        except Exception:
            pass

    def _show_browser_after_hide(self):
        try:
            import ctypes
            ShowWindow = ctypes.windll.user32.ShowWindow
            if self.browser_hwnd:
                ShowWindow(self.browser_hwnd, 5)  # SW_SHOW
                self._resize_browser(jitter=True)
                self._log('已强制重绘嵌入的浏览器窗口')
        except Exception:
            pass

    def _browser_reload_once(self):
        """嵌入后自动刷新调试浏览器页面一次，强制完整重绘（修复图标/快捷方式不显示）"""
        try:
            import urllib.request as _ur
            import json as _json
            import websocket as _ws
            with _ur.urlopen('http://127.0.0.1:9222/json/list', timeout=3) as r:
                tabs = _json.loads(r.read())
            page = next((t for t in tabs if t.get('type') == 'page'), None)
            if page:
                ws = _ws.create_connection('ws://127.0.0.1:9222/devtools/page/%s' % page['id'], timeout=10)
                ws.send(_json.dumps({'id': 1, 'method': 'Page.reload', 'params': {'ignoreCache': True}}))
                try:
                    ws.recv()
                except Exception:
                    pass
                ws.close()
                self._log('已自动刷新嵌入的浏览器页面（强制完整重绘）')
        except Exception:
            pass

    def _on_browser_resize(self, event):
        """浏览器宿主窗口大小变化时调整浏览器窗口"""
        if self.browser_hwnd:
            try:
                import ctypes
                MoveWindow = ctypes.windll.user32.MoveWindow
                # 延迟调整，避免频繁调整
                if hasattr(self, '_resize_timer') and self._resize_timer:
                    self.root.after_cancel(self._resize_timer)
                self._resize_timer = self.root.after(50, lambda: MoveWindow(self.browser_hwnd, 0, 0, event.width, event.height, True))
            except Exception:
                pass

    def _post_range_values(self):
        """读取「范围」两个框 → (range_start, range_end)

        range_start 是 0-based 索引（直接给列表切片用），range_end 是 1-based 的终止序号。
        留空/非法值都走 parse_range_pair 的默认（起始 1、终止 20），填反自动对调。
        """
        s, e = parse_range_pair(self.post_range_start_var.get(), self.post_range_end_var.get())
        return s - 1, e

    def _page_range_values(self):
        """读取「页码」两个框 → (起始页, 终止页)，都是 1-based；终止页 0 表示「不限」。

        留空/非法值走 parse_page_range 的默认（起始 1、终止不限），填反自动对调。
        """
        return parse_page_range(self.page_range_start_var.get(), self.page_range_end_var.get())

    # ===== 「本次取页面」的临时结果：线程本地（v3.1.15）=====
    # 全站模式的帖子是多线程并发抓的。原来 CDP 直读的图片列表挂在实例上，
    # 两个线程的「取页面」和「提取图片」之间会互相覆盖：A 帖拿到 B 帖的图（串图），
    # B 的列表被清空 → 退化成 HTML 猜解。取页面和提取图片都在同一个工作线程里，
    # 所以改成线程本地就彻底隔离了。
    @property
    def _cdp_direct_urls(self):
        """CDP 直读到的图片地址（当前线程、当前页面）"""
        t = self._cdp_tls
        if not hasattr(t, 'urls'):
            t.urls = []
        return t.urls

    @_cdp_direct_urls.setter
    def _cdp_direct_urls(self, value):
        self._cdp_tls.urls = value if isinstance(value, list) else list(value or [])

    @property
    def _page_stream_urls(self):
        """当前页面里发现的 HLS/DASH 播放列表地址（当前线程）"""
        t = self._cdp_tls
        if not hasattr(t, 'streams'):
            t.streams = []
        return t.streams

    @_page_stream_urls.setter
    def _page_stream_urls(self, value):
        self._cdp_tls.streams = value if isinstance(value, list) else list(value or [])

    def _crawl_worker(self, url, save_dir):
        """抓取工作线程"""
        try:
            from scrapling import Selector
        except ImportError as e:
            self._log('错误: Scrapling 未安装 - %s' % e)
            import traceback
            self._log('详细错误: %s' % traceback.format_exc())
            self._finish_crawl()
            return

        max_threads = self.threads_var.get()
        timeout = self.timeout_var.get()
        grab_mode = self.grab_mode_var.get()
        # 范围：两个框（起始 / 终止 帖子序号，1-based 闭区间；留空按默认 1 / 20）
        range_start, range_end = self._post_range_values()
        if range_start > 0:
            self._log('范围: 第%d到第%d个帖子' % (range_start + 1, range_end))
        post_range = range_end  # 最大帖子数用range_end
        min_size = self.min_size_var.get()

        self._log('=' * 50)
        self._log('%s %s' % (APP_NAME, APP_VERSION))
        self._log('=' * 50)
        self._log('目标网址: %s' % url)
        self._log('保存目录: %s' % save_dir)
        self._log('抓取模式: %s' % grab_mode)
        self._log('下载线程: %d' % max_threads)
        self._log('')

        # 启动计时器
        self._crawl_start_time = time.time()
        self._timer_running = True
        self._update_timer()

        # v4.2.15：任务列表已在 _start_crawl()（主线程）清过一遍。
        # 这里原本又 get_children()/delete() 一次 —— 那是工作线程直接改 Treeview，
        # 属于典型的跨线程 Tk 调用，主线程忙时会抛 main thread is not in main loop，
        # 而此处不在任何 try 里 → 整个抓取线程静默死掉，界面永远停在「运行中」。
        # 清空动作本身是冗余的，直接删掉。
        # v3.1.50：上一轮的「活任务」指针一并清掉
        self._live_task_id = None
        try:
            self._tl_task(clear=True)
        except Exception:
            pass

        if grab_mode == '全站':
            self._crawl_whole_site(url, save_dir, max_threads, timeout, post_range, min_size)
        else:
            self._crawl_single_page(url, save_dir, max_threads, timeout, min_size, task_id=None)

        # 停止计时器
        self._timer_running = False
        # v4.2.15：_finish_crawl 会改按钮状态、读 Tk 变量、挂 after 接续队列，
        # 这些都必须回主线程做。工作线程直接把 Tcl 命令打进去同样会抛那个 RuntimeError，
        # 一旦抛在 is_running=False 之后，队列就永远不接续了。
        try:
            self.root.after(0, self._finish_crawl)
        except Exception:
            self._finish_crawl()

    def _update_timer(self):
        """更新计时器"""
        if not hasattr(self, '_timer_running') or not self._timer_running:
            return
        elapsed = int(time.time() - self._crawl_start_time)
        mins = elapsed // 60
        secs = elapsed % 60
        self.timer_var.set('用时: %02d:%02d' % (mins, secs))
        self.root.after(1000, self._update_timer)

    def _extract_next_page(self, page, base_url):
        """从列表页提取下一页链接（支持 rel=next、文本、class、URL模式、页码数字链接）"""
        import re
        from urllib.parse import urljoin, urlparse
        base_domain = urlparse(base_url).netloc.replace('www.', '')

        # ===== 0) rel="next"（语义化分页，最可靠；xchina01 新版就是这条路）=====
        # 新版把翻页改成路径式 /photos/new/2，且 <a rel="next"> 直接标好，先用它，
        # 避免下面「找最小的大于当前页的页码」在 /photos/new 这种首页无页码时误判。
        if _site_rules is not None and _site_rules.site_of(base_url):
            try:
                _nx = _site_rules.next_page_url(getattr(page, 'html_content', '') or '', base_url)
                if _nx:
                    return _nx
            except Exception:
                pass
        try:
            for a in page.css('a[rel="next"]'):
                href = a.attrib.get('href', '')
                if href and not href.startswith(('#', 'javascript:')):
                    full = urljoin(base_url, href)
                    if base_domain in full:
                        return full
        except Exception:
            pass

        # 常见的下一页链接文本
        next_texts = ['下一页', '下页', 'next', 'Next', '>', '»', '后一页', '后页']

        # 常见的分页URL模式
        page_patterns = [
            r'[?&]page=(\d+)',
            r'/page/(\d+)',
            r'/index_(\d+)\.html',
            r'[?&]pagenum=(\d+)',
            r'[?&]p=(\d+)',
            r'/list_(\d+)\.html',
            r'/page_(\d+)\.html',
            r'[?&]page_no=(\d+)',
            r'[?&]pg=(\d+)',
            r'/(\d+)\.html$',   # 注意必须有捕获组 ( )：第2/3步用 m.group(1) 取页码，无括号会 IndexError
            r'/(\d+)/?$',      # v3.1.36：路径数字段、无扩展名（如 /photo/<id>/2，实测该站真实分页形式）
        ]
        # 兼容「前缀+数字.html」的静态分页站（如 /list2.html、/cat3.html、/index_4.html）
        # 原列表只覆盖带下划线的 /list_(\d+)，漏掉无下划线的 /list(\d+)
        page_patterns = page_patterns + [r'/list(\d+)\.html', r'/cat(\d+)\.html', r'/channel(\d+)\.html']

        a_tags = page.css('a')

        # 1. 先找"下一页"文本或class=next的链接
        for a in a_tags:
            text = (a.text or '').strip()
            href = a.attrib.get('href', '')
            if not href or href.startswith('#') or href.startswith('javascript:'):
                continue
            full_url = urljoin(base_url, href)
            if base_domain not in full_url:
                continue
            for nt in next_texts:
                if nt in text:
                    return full_url
            cls = a.attrib.get('class', '')
            if 'next' in cls.lower():
                return full_url

        # 2. 从所有链接中收集分页链接，找"当前页+1"的页码
        current_page = 1
        for pattern in page_patterns:
            m = re.search(pattern, base_url)
            if m:
                current_page = int(m.group(1))
                break

        next_page_url = None
        min_next_page = None
        for a in a_tags:
            href = a.attrib.get('href', '')
            if not href or href.startswith('#') or href.startswith('javascript:'):
                continue
            full_url = urljoin(base_url, href)
            if base_domain not in full_url:
                continue
            for pattern in page_patterns:
                m = re.search(pattern, full_url)
                if m:
                    page_num = int(m.group(1))
                    if page_num > current_page:
                        if min_next_page is None or page_num < min_next_page:
                            min_next_page = page_num
                            next_page_url = full_url
                    break

        if next_page_url:
            return next_page_url

        # 3. 尝试构造下一页URL（当前URL带页码模式时）
        if current_page > 0:
            next_page = current_page + 1
            for pattern in page_patterns:
                if re.search(pattern, base_url):
                    next_url = re.sub(pattern, lambda m: m.group(0).replace(m.group(1), str(next_page)), base_url)
                    return next_url

        return None

    def _expand_post_pages(self, base_url, page, html, timeout, img_urls):
        """站内分页：把同一个帖子的后续页也抓全（如 /photo/id-xxx.html → /photo/id-xxx/2.html）

        不少站把「一个帖子」的图分在若干页里（实测某相册站一页只给 15 张，共 8 页 109 张），
        只抓第一页会误以为帖子就这么点内容。做法：
          1. 页面上找「自身分页」链接（路径 == 当前页去 .html + /<数字>.html），取最大页码
             （注意：分页条往往只渲染首尾几页，所以必须取最大值，不能数链接个数）
          2. 第 2..N 页逐页抓取、合并去重；各页图片照常走原图升级
          3. 连续 2 页拿不到新图就停（没新的就停止），另有「最多页」上限兜底
        受「自动翻页抓全部」(post_page_var) 控制；CDP 浏览器模式在 _fetch_page 内已翻过，这里跳过。
        返回合并后的图片列表。
        """
        import re
        from urllib.parse import urlparse, urljoin
        try:
            if not img_urls:
                return img_urls
            # CDP 模式：_fetch_page 内部已按 post_page_var 翻过页，避免翻两遍
            try:
                if self._rp('render_mode_var', '') == '浏览器模式(CDP)':
                    return img_urls
            except Exception:
                pass
            sp0 = urlparse(base_url)
            path0 = sp0.path or ''
            cur_dir = station_page_base(path0)
            # 找「自身分页」链接，取最大页码
            # v3.1.44：先用统一分页探针（认路径式 /photos/<id>/2），
            # 原来只认 /N.html，xchina 新版是路径式，永远探不到 → 站内翻页形同关闭
            maxp = 0
            style = 'html'
            cur_page = 1
            html0 = getattr(page, 'html_content', '') or ''
            try:
                _b, _c, _mx = _site_rules.pager_state(html0, base_url)
                if _mx >= 2 and _b:
                    maxp, cur_dir, style = _mx, _b, 'path'
                    cur_page = max(1, int(_c or 1))
                    self._log('  分页探针: 本帖 %d 页（路径式 %s/N，当前第 %d 页）'
                              % (maxp, _b, cur_page))
            except Exception:
                pass
            if maxp < 2:
                pat = re.compile(re.escape(cur_dir) + r'(\d+)\.html$')
                try:
                    for a in page.css('a'):
                        href = a.attrib.get('href', '') or ''
                        if not href:
                            continue
                        sub = urlparse(urljoin(base_url, href))
                        if sub.netloc.replace('www.', '') != sp0.netloc.replace('www.', ''):
                            continue
                        m = pat.match(sub.path)
                        if m:
                            try:
                                maxp = max(maxp, int(m.group(1)))
                            except Exception:
                                pass
                except Exception:
                    pass
                if maxp >= 2:
                    style = 'html'
            if maxp < 2:
                return img_urls

            def _page_url(n):
                """第 n 页的地址：站点有专属拼法就先用它，再退路径式 <base>/n、旧站 <dir>n.html

                lesmao 是 /thread-<tid>-<n>-1.html（页码在第三段），
                通用拼法会拼成 /thread-<tid>/2 —— 站点直接 404。
                """
                try:
                    _sp = _site_rules.page_url(cur_dir, n) if _site_rules is not None else None
                    if _sp:
                        return urljoin('%s://%s' % (sp0.scheme, sp0.netloc), _sp)
                except Exception:
                    pass
                if style == 'path':
                    return '%s://%s%s/%d' % (sp0.scheme, sp0.netloc, cur_dir.rstrip('/'), n)
                return '%s://%s%s%d.html' % (sp0.scheme, sp0.netloc, cur_dir, n)
            # 确认本页还有后续页，此时才提示开关状态，免得用户以为抓全了
            if not (getattr(self, 'post_page_var', None) and self.post_page_var.get()):
                self._log('  本页还有 %d 页（共 %d 页），帖子翻页未启用 → 只抓第 1 页'
                          '（勾「翻页: 帖子(帖内)」才继续）' % (maxp - 1, maxp))
                return img_urls
            try:
                limit = int(self.post_page_max_var.get())
            except Exception:
                limit = 0
            # v4.0.0：只受「帖子翻页 最多页」控制（0 = 按站点分页器的真实页数，不再叠加列表页码）
            limit = station_page_cap(limit)
            real_pages = maxp
            maxp = min(maxp, max(limit, 2))
            start_page = max(2, cur_page + 1)
            if start_page > maxp:
                return img_urls
            if maxp < real_pages:
                self._log('  帖子翻页: 本帖共 %d 页，「最多页」限到 %d 页（第 %d 页起不抓）'
                          % (real_pages, maxp, maxp + 1))
            else:
                self._log('  帖子翻页: 本帖共 %d 页，继续抓第 %d-%d 页...'
                          % (maxp, start_page, maxp))
            # 本相册编号：后面每页都拿它校验，防止「翻出本相册」而抓到列表页/推荐位的图
            try:
                _album0 = (_site_rules.album_info(html0, base_url) or {}).get('album') or ''
            except Exception:
                _album0 = ''
            streams_all = list(self._page_stream_urls)   # 子页里的 m3u8 也要收上（v3.1.15）
            seen = set(img_urls)
            ordered = list(img_urls)      # 保留下载顺序（第 1 页在前，后续页按序追加）
            added_total = 0
            empty_rounds = 0
            for n in range(start_page, maxp + 1):
                if self.stop_flag.is_set():
                    self._log('  已停止')
                    break
                nxt = _page_url(n)
                try:
                    sub_html, sub_page = self._fetch_page(nxt, timeout)
                    # ① 错误页：站点对越界页码返回「页面不存在」，这种页里那几张图是推荐位，不是本帖内容
                    _t = ''
                    try:
                        _te = sub_page.css('title')
                        _t = (_te[0].text or '') if _te else ''
                    except Exception:
                        _t = ''
                    if looks_not_found(_t, sub_html, sub_page):
                        self._log('  第 %d 页返回「%s」→ 本帖到头，停止帖子翻页'
                                  % (n, (_t or '页面不存在').strip()[:20]))
                        break
                    sub_imgs = self._extract_images_from_page(sub_page, nxt, sub_html)
                    # ② 相册校验：子页预览图必须属于本相册，否则说明翻到了列表/推荐区
                    if _album0:
                        try:
                            _sub_albums = set(re.findall(r'/(?:photos2?)/([0-9a-f]{6,})/', sub_html))
                            if _sub_albums and _album0 not in _sub_albums:
                                self._log('  第 %d 页内容不属于本相册（%s），判定越界，停止站内翻页'
                                          % (n, ','.join(sorted(_sub_albums))[:24]))
                                break
                        except Exception:
                            pass
                    streams_all.extend(self._page_stream_urls)   # 子页里的 m3u8 也收上
                except Exception as e:
                    # v3.1.48：连接断了不能当作「这页没图」继续往下走（那样会静默少抓几页）。
                    # send_cdp 已自带重连重发，这里再给整页一次机会；仍旧失败就如实停下。
                    self._log('  第 %d 页抓取失败: %s（重试一次）' % (n, str(e)[:100]))
                    try:
                        sub_html, sub_page = self._fetch_page(nxt, timeout)
                        sub_imgs = self._extract_images_from_page(sub_page, nxt, sub_html)
                        streams_all.extend(self._page_stream_urls)
                    except Exception as e2:
                        self._log('  第 %d 页重试仍失败: %s → 站内翻页中断，只抓到前 %d 页'
                                  % (n, str(e2)[:90], n - 1))
                        try:
                            self._walk_bad.add(base_url)   # 半截结果不记「已完成」
                        except Exception:
                            pass
                        break
                new = [u for u in sub_imgs if u not in seen]
                for u in new:
                    seen.add(u)
                    ordered.append(u)
                added_total += len(new)
                self._log('  第 %d/%d 页新增 %d 张（累计 %d 张）' % (n, maxp, len(new), len(ordered)))
                # ③ v3.1.44：正常一页是几十张，连续 2 页只剩零星 ≤2 张 = 已经越过本帖的真实页数
                if len(new) >= 3:
                    empty_rounds = 0
                else:
                    empty_rounds += 1
                    if empty_rounds >= 2:
                        self._log('  连续 %d 页每页只捞到 ≤2 张新图，判定已越过本帖末页，停止站内翻页'
                                  % empty_rounds)
                        break
            if added_total:
                self._log('  站内翻页完成: 新增 %d 张，合计 %d 张' % (added_total, len(ordered)))
            self._page_stream_urls = streams_all   # 还原成"本帖所有页"的 m3u8 汇总，供外层取用
            return ordered
        except Exception as e:
            self._log('  站内翻页出错（忽略，按已抓到 %d 张继续）: %s' % (len(img_urls), e))
            return img_urls

    def _find_ffmpeg(self):
        """找 ffmpeg：PATH → 程序/exe 所在目录 → 该目录下的 ffmpeg\\bin。

        不内置 ffmpeg（会让 exe 从 69MB 涨到 ~100MB）；用户自己装一个或把
        ffmpeg.exe 丢到程序旁边，就能自动把下好的 .ts 转成 .mp4。
        """
        import shutil
        p = shutil.which('ffmpeg')
        if p:
            return p
        bases = []
        for cand in (sys.executable, (sys.argv[0] if getattr(sys, 'argv', None) else '')):
            try:
                d = os.path.dirname(os.path.abspath(cand))
                if d and d not in bases:
                    bases.append(d)
            except Exception:
                pass
        try:
            d = os.path.dirname(os.path.abspath(__file__))
            if d not in bases:
                bases.append(d)
        except Exception:
            pass
        for d in bases:
            for rel in ('ffmpeg.exe', os.path.join('ffmpeg', 'bin', 'ffmpeg.exe'),
                        os.path.join('bin', 'ffmpeg.exe')):
                f = os.path.join(d, rel)
                if os.path.isfile(f):
                    return f
        return None

    def _download_hls_list(self, streams, save_dir, title, task_id, referer, timeout):
        """把页面里发现的播放列表批量下成视频，返回成功个数（受「下载视频」开关控制）"""
        if not streams:
            return 0
        if not self.download_video_var.get():
            for u in streams[:3]:
                self._log('  页面含视频流（m3u8）：%s' % u[:120])
            self._log('  共 %d 个视频流未下载 —— 勾上「下载视频」才会抓' % len(streams))
            return 0
        ok = 0
        if task_id:
            self._update_task(task_id, video_progress='0/%d' % len(streams))
        for i, su in enumerate(streams, 1):
            if self.stop_flag.is_set():
                self._log('已停止')
                break
            if len(streams) > 1:
                self._log('  视频 %d/%d: %s' % (i, len(streams), su[:110]))
            name = title if len(streams) == 1 else '%s_%02d' % (title, i)
            if self._download_hls(su, save_dir, name, task_id, referer, timeout):
                ok += 1
                if task_id:
                    self._update_task(task_id, video_progress='%d/%d' % (i, len(streams)))
        if task_id:
            self._update_task(task_id, video_progress='%d/%d' % (ok, len(streams)))
        if ok:
            self._log('  视频完成: 成功 %d/%d 个' % (ok, len(streams)))
            if task_id:
                self._update_task(task_id, status='完成(含视频)')
        return ok

    def _download_hls(self, playlist_url, save_dir, base_name, task_id=None, referer=None, timeout=15):
        """下载一个 HLS（m3u8）视频：播放列表 → 密钥 → 并行下分片 → 解密 → 顺序合并

        分片多为 AES-128-CBC 加密（实测该站就是，且每片尾部带 PKCS#7 填充），
        解密走 Windows 自带 bcrypt，不引第三方依赖。本机有 ffmpeg 就顺手转 mp4，
        没有就留 .ts（MPEG-TS，PotPlayer / VLC 能直接播）。成功返回文件路径。
        """
        import shutil
        headers = dict(BROWSER_HEADERS)
        if referer:
            headers['Referer'] = referer

        def _get_bytes(u, hint):
            try:
                r = http_get(u, headers=headers, timeout=max(int(timeout), 30))
            except Exception as e:
                raise RuntimeError('%s请求失败: %s' % (hint, str(e)[:90]))
            if getattr(r, 'status_code', 0) != 200:
                raise RuntimeError('%s返回 %s' % (hint, getattr(r, 'status_code', '?')))
            return r.content

        try:
            text = _get_bytes(playlist_url, '播放列表').decode('utf-8', errors='ignore')
            info = parse_m3u8(text, playlist_url)
            if info['kind'] == 'master':
                if not info['variants']:
                    self._log('    主播放列表里没有可用清晰度')
                    return None
                bw, vurl = max(info['variants'], key=lambda x: x[0])
                self._log('    清晰度 %d 个，选最高（带宽 %s）' % (len(info['variants']), bw or '未知'))
                text = _get_bytes(vurl, '清晰度列表').decode('utf-8', errors='ignore')
                playlist_url = vurl
                info = parse_m3u8(text, playlist_url)
        except Exception as e:
            self._log('    播放列表解析失败: %s' % str(e)[:120])
            return None

        segs = info['segments']
        if not segs:
            self._log('    播放列表里没有分片，放弃')
            return None
        kinfo = info.get('key') or {}
        encrypted = (kinfo.get('method') or '').upper().startswith('AES')
        key = iv = None
        if encrypted:
            if not kinfo.get('url'):
                self._log('    分片是 AES 加密但清单没给密钥地址，无法解密')
                return None
            try:
                key = _get_bytes(kinfo['url'], 'AES 密钥')
            except Exception as e:
                self._log('    密钥获取失败: %s' % str(e)[:120])
                return None
            if len(key) not in (16, 24, 32):
                self._log('    密钥长度异常（%d 字节），放弃' % len(key))
                return None
            iv = hls_iv(kinfo.get('iv'), info.get('seq') or 0)
        self._log('    分片 %d 个（约 %d 秒）%s' % (len(segs), int(info.get('duration') or 0),
                                             '，AES-128 加密' if encrypted else ''))

        tmpdir = os.path.join(save_dir, '.hls_tmp')
        try:
            if os.path.isdir(tmpdir):
                shutil.rmtree(tmpdir, ignore_errors=True)
            os.makedirs(tmpdir, exist_ok=True)
        except Exception as e:
            self._log('    临时目录创建失败: %s' % str(e)[:90])
            return None

        workers = 4
        try:
            workers = max(1, min(int(self.threads_var.get() or 4), 8))
        except Exception:
            pass
        done, fails = [0], []
        lock = threading.Lock()
        self._log('    开始下载 %d 个分片（%d 线程）...' % (len(segs), workers))
        t0 = time.time()

        def _one(idx_url):
            idx, su = idx_url
            if self.stop_flag.is_set():
                return
            part = os.path.join(tmpdir, '%05d.part' % idx)
            for attempt in range(3):
                try:
                    data = _get_bytes(su, '分片%d' % (idx + 1))
                    if encrypted:
                        data = strip_pkcs7(aes128cbc_decrypt(key, iv, data))
                    if not data[:1] == b'\x47':
                        raise RuntimeError('解密后不是 MPEG-TS（首字节 %s）' % data[:1].hex())
                    with open(part, 'wb') as f:
                        f.write(data)
                    break
                except Exception as e:
                    if attempt == 2:
                        with lock:
                            fails.append('%d:%s' % (idx + 1, str(e)[:60]))
                        return
                    time.sleep(1)
            with lock:
                done[0] += 1
                n = done[0]
            if task_id and (n % 5 == 0 or n == len(segs)):
                # v4.0.7：分片进度写视频列，别再覆盖图片进度
                self._update_task(task_id, video_progress='分片 %d/%d' % (n, len(segs)))

        try:
            with ThreadPoolExecutor(max_workers=workers) as ex:
                list(ex.map(_one, list(enumerate(segs))))
        except Exception as e:
            self._log('    分片下载异常: %s' % str(e)[:120])
        if self.stop_flag.is_set():
            shutil.rmtree(tmpdir, ignore_errors=True)
            self._log('    已停止，未合并')
            return None
        if fails:
            self._log('    有 %d 个分片失败（%s），放弃本次视频' % (len(fails), '、'.join(fails[:3])))
            shutil.rmtree(tmpdir, ignore_errors=True)
            return None

        out_ts = os.path.join(save_dir, base_name + '.ts')
        total = 0
        try:
            with open(out_ts, 'wb') as out:
                for i in range(len(segs)):
                    part = os.path.join(tmpdir, '%05d.part' % i)
                    if not os.path.isfile(part):
                        raise RuntimeError('分片 %d 缺失' % (i + 1))
                    with open(part, 'rb') as f:
                        while True:
                            buf = f.read(524288)
                            if not buf:
                                break
                            out.write(buf)
                            total += len(buf)
        except Exception as e:
            self._log('    合并失败: %s' % str(e)[:120])
            try:
                if os.path.isfile(out_ts):
                    os.remove(out_ts)
            except Exception:
                pass
            shutil.rmtree(tmpdir, ignore_errors=True)
            return None
        shutil.rmtree(tmpdir, ignore_errors=True)
        self._log('    合并完成: %s（%.1f MB，用时 %.0f 秒）'
                  % (os.path.basename(out_ts), total / 1048576.0, time.time() - t0))

        ff = self._find_ffmpeg()
        if ff:
            mp4 = os.path.join(save_dir, base_name + '.mp4')
            try:
                cp = subprocess.run([ff, '-y', '-loglevel', 'error', '-i', out_ts, '-c', 'copy', mp4],
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=900)
                if cp.returncode == 0 and os.path.isfile(mp4) and os.path.getsize(mp4) > 10240:
                    try:
                        os.remove(out_ts)
                    except Exception:
                        pass
                    self._log('    ffmpeg 已转成 mp4: %s' % os.path.basename(mp4))
                    return mp4
                self._log('    ffmpeg 转换失败（保留 .ts）: %s'
                          % (cp.stderr or b'')[:150].decode('utf-8', 'ignore'))
            except Exception as e:
                self._log('    ffmpeg 调用失败（保留 .ts）: %s' % str(e)[:90])
        else:
            self._log('    未装 ffmpeg，已存为 .ts（PotPlayer/VLC 可直接播；装了 ffmpeg 会自动转 mp4）')
        return out_ts

    def _guess_next_list_url(self, cur_url, page_num):
        """抓不到列表页时，按站点分页形态猜下一页地址（?page=N / 路径式 /N）。

        只在「重试 3 次都失败」时用：有 rel=next 时永远走不到这里。
        猜错也不算灾难 —— 下一页会照常失败，再走一次推导就会终止。
        """
        try:
            from urllib.parse import urlsplit, urlunsplit
            sp = urlsplit(cur_url)
            q = sp.query or ''
            if re.search(r'[?&]page=\d+', q):
                nq = re.sub(r'([?&]page=)\d+', lambda m: m.group(1) + str(page_num + 1), q)
                return urlunsplit((sp.scheme, sp.netloc, sp.path, nq, ''))
            base, _cur, _mx = _site_rules.pager_state('', cur_url)
            if base:
                if re.search(re.escape(base) + r'/\d+/?$', sp.path):
                    np = re.sub(r'\d+/?$', str(page_num + 1), sp.path)
                else:
                    np = base.rstrip('/') + '/%d' % (page_num + 1)
                return urlunsplit((sp.scheme, sp.netloc, np, q, ''))
        except Exception:
            pass
        return None

    def _declared_total(self, html):
        """从页面文案里读「共 24 套 / 全部 24 套图 / 共 120 个」这类声明总数；读不到返回 0。

        只用于校验翻页有没有收全，不参与「抓多少个」的决策。
        """
        try:
            txt = re.sub(r'<[^>]+>', ' ', html or '')
            txt = re.sub(r'\s+', ' ', txt)
            for pat in (r'共\s*(\d{1,5})\s*(?:套|个|篇|部|条)',
                        r'全部\s*(\d{1,5})\s*(?:套|个|篇|部|条)',
                        r'(\d{1,5})\s*套图'):
                mm = re.search(pat, txt)
                if mm:
                    n = int(mm.group(1))
                    if 0 < n < 100000:
                        return n
        except Exception:
            pass
        return 0

    # xchina 家族的域名：正文图/视频一定带相册 ID，不带的基本是头像、推荐位、站点素材
    _XC_HOSTS = ('xchina01.com', 'img.xchina01.com', 'upload.xchina.io',
                 'upload.xchina01.com', 'xchina.click', 'xchina.co')

    # v3.1.49：相册 ID 提取统一入口。
    #   旧代码在两处各写了一版 `re.search(r'/photos?/([0-9a-f]{6,})', url)`：
    #     · /photo/<id>          → 命中，alb=id ✔
    #     · /photo-series/<id>   → **不命中**（photo 后面是 "-"）→ alb='' → 过滤整段失效
    #     · /model-photos/<id>   → **不命中**（"model-photos/" 前面不是 "/"）→ 同上
    #     · /model/<id>          → 不命中
    #   结果：AI图区（photo-series）和模特页这两种帖子的下载队列完全没过滤，
    #   569 个 /media/ 头像、319 个 xchina.click 广告全进了队列（日志「过小」刷屏就是这个）。
    _RE_ALBUM_ID = re.compile(r'/(?:photo|photos|photo-series|series|album|cos)/'
                              r'([0-9A-Za-z]{6,})')
    # 列表页 / 聚合页 / 功能页：这些路径永远不是「一个帖子」
    _RE_NOT_POST = re.compile(r'^/(?:model|model-photos|tag|tags|studio|studios|'
                              r'category|categories|search|page|pages|list|'
                              r'login|register|about|blog|assets|user|users)(?:/|$)')

    @classmethod
    def _album_id(cls, u):
        """从帖子地址里取相册 ID；取不到返回 ''（调用方按「不过滤」处理）。"""
        try:
            from urllib.parse import urlparse
            path = urlparse(u or '').path or ''
        except Exception:
            return ''
        m = cls._RE_ALBUM_ID.search(path)
        return m.group(1) if m else ''

    @staticmethod
    def _is_xc_host(host):
        h = (host or '').lower()
        return 'xchina' in h

    @classmethod
    def _post_base_url(cls, u):
        """把「相册第 N 页」折回相册首页：/photo/<id>/4 → /photo/<id>（v4.0.1）

        实测列表页里混着 「白露lulu《私购流出》（Vol. 0347）- 第 4 页」这种条目：
        它其实是同一本相册的第 4 页，却被当成一条新帖子又抓了一遍（33 张重复图）。
        """
        try:
            from urllib.parse import urlparse, urlunparse
            sp = urlparse(u or '')
        except Exception:
            return u
        if not cls._is_xc_host((sp.netloc or '').lower()):
            return u
        m = re.match(r'^(/[a-z0-9_-]+/[0-9A-Za-z_-]{5,})/\d{1,4}$', sp.path or '', re.I)
        if not m:
            return u
        return urlunparse((sp.scheme, sp.netloc, m.group(1), '', '', ''))

    @classmethod
    def _is_post_url(cls, u, base_url=''):
        """是不是「一个帖子/相册」的地址（只对 xchina 家族收紧，别的站一律放行）。

        日志实测混进列表的垃圾：
          .../model-photos/6159c7006e89a?sort=hot     ← 排序链接（同一页换个 query）
          .../model-photos/6159c7006e89a?sort=comment ← 同上
          https://es.xchina01.com/model-photos/.../2  ← 语言镜像的列表页
          .../model/6159c7006e89a                     ← 模特主页（自己）
        这些都被当帖子抓过：翻页全是「页面不存在」，还各自产出一批推荐图。
        """
        try:
            from urllib.parse import urlparse
            sp = urlparse(u or '')
        except Exception:
            return True
        host = (sp.netloc or '').lower()
        if not cls._is_xc_host(host):
            return True
        path = (sp.path or '').rstrip('/') or '/'
        if path == '/':
            return False
        if cls._RE_NOT_POST.match(path):
            return False
        if sp.query and re.search(r'(?:^|&)(?:sort|page|p|order|tab)=', sp.query, re.I):
            return False
        # 换了子域（es./tw./kr./en. 镜像）就不是同一个站点的帖子，会重复抓
        try:
            bhost = (urlparse(base_url or '').netloc or '').lower()
            if bhost and host != bhost and host.replace('www.', '') != bhost.replace('www.', ''):
                return False
        except Exception:
            pass
        # 必须是「/<分类>/<ID>」形态，且 ID 至少 5 位；允许末尾跟页号（/photo/<id>/2）
        return bool(re.match(r'^/[a-z0-9_-]+/[0-9A-Za-z_-]{5,}(?:/\d{1,4})?$', path))

    def _keep_xc_url(self, u, alb):
        """xchina 相册页的 URL 归属判定（v3.1.49，保守版）。

        ⚠️ 曾经想写成「必须带本相册 ID 才留」的白名单 —— 实测行不通：
        相册页里正文图有两种形态，
          ① 原图  https://img.xchina01.com/photos2/<相册ID>/0033.jpg
          ② 缩略图 https://upload.xchina.io/media/65f354c243fb6.webp   ← 不带相册 ID
        ② 是页面实际渲染的 <img src>，也是「原图替换」的输入；按 ID 硬筛会把整帖清空。
        所以只做「排除法」，只丢确实不是正文的东西：
          · HTML 实体残片 / chrome-extension / data: / blob:
          · /video-posters/（视频封面小图）
          · xchina.click/upload/*（推荐位广告，实测全是 7~80KB 小图）
          · upload.xchina01.com/{model,series}/*（模特头像、系列封面）
          · 明确属于「别的相册」的原图（/photos?/<别的ID>/）
        不含相册 ID 的缩略图一律放行 —— 宁可多下一张重复图，也不能把正片筛没。
        """
        ls = (u or '').lower()
        if not ls:
            return False
        if '&quot;' in ls or '&amp;' in ls or ls.startswith(('chrome-extension:', 'chrome:', 'data:', 'blob:')):
            return False
        if '/video-posters/' in ls:
            return False
        try:
            from urllib.parse import urlparse
            host = urlparse(ls).netloc
        except Exception:
            host = ''
        if not self._is_xc_host(host):
            return True
        # 广告 / 头像 / 系列封面桶
        if 'xchina.click/' in ls:
            return False
        if re.search(r'upload\.xchina01\.com/(?:model|series|avatar)/', ls):
            return False
        # 只丢「明确属于别的相册」的原图；缩略图（无相册段）保留
        m = re.search(r'/photos2?/([0-9a-z]{6,})/', ls)
        if alb and m and m.group(1) != alb.lower():
            return False
        return True

    def _find_full_list_url(self, html, base_url):
        """聚合主页 → 它的「全量列表」子页；不是聚合页 / 找不到就返回 None。

        v3.1.47 实例（xchina01 模特页）：
          https://xchina01.com/model/<id>          ← 简介 + 最新 12 套，写着「共 24 套」
          https://xchina01.com/model-photos/<id>   ← 真正的 24 套全量列表（带 rel=next 分页）
        老逻辑把主页当列表页，24 套永远只收到 12 套。
        """
        try:
            from urllib.parse import urljoin, urlsplit as _us
            sp = _us(base_url)
            cur_path = (sp.path or '').rstrip('/')
            m = re.match(r'^/(?:model|tag|tags|category|categories|studio|studios|series)'
                         r'/([0-9A-Za-z_-]{4,})$', cur_path)
            if not m:
                return None
            ident = m.group(1)
            fallback = None
            for raw in re.findall(r'href="([^"#]+)"', html or ''):
                h = raw.replace('&amp;', '&').strip()
                if not h or h.startswith(('javascript:', 'mailto:')):
                    continue
                try:
                    q = _us(urljoin(base_url, h))
                except Exception:
                    continue
                if q.netloc != sp.netloc:
                    continue
                p = (q.path or '').rstrip('/')
                if not p or p == cur_path or ident not in p:
                    continue
                # 优先「同 ID 的全量列表」：/model-photos/<id>、/tag-photos/<id> …
                if re.search(r'/(?:[\w-]*(?:photos|albums|posts|works|list))(?:/|$)', p):
                    return urljoin(base_url, h)
                if fallback is None and p.count('/') >= 1 and ident in p:
                    fallback = urljoin(base_url, h)
            return fallback
        except Exception:
            return None

    # ===== 2026-12-06：mzitu.click「颜值即正义」专用通道 =====
    def _mz_get_json(self, api_url, timeout=20):
        """取一个 JSON 接口，返回响应文本；HTTP 错误抛异常。

        走模块级 http_get：自带按主机限速、代理回退、Cookie 作用域，
        并且优先用 curl_cffi 的 Chrome TLS 指纹（这个站的 nginx 按 TLS 特征分流，
        裸 requests 会被回 400）。
        """
        r = http_get(api_url, headers=dict(BROWSER_HEADERS),
                     timeout=timeout, referer='https://mzitu.click/')
        if r is None:
            raise RuntimeError('空响应')
        code = int(getattr(r, 'status_code', 0) or 0)
        txt = getattr(r, 'text', '') or ''
        if code >= 400:
            raise RuntimeError('HTTP %d: %s' % (code, txt[:140]))
        if not txt.strip():
            raise RuntimeError('响应为空')
        return txt

    # ===== 2026-12-07 亚色图库 yase.im =====
    def _yase_get(self, page_url, timeout=20):
        """取一个 HTML 页面，返回文本；HTTP 错误抛异常。

        走模块级 http_get：自带按主机限速、代理回退、Cookie 作用域，
        优先 curl_cffi 的 Chrome TLS 指纹。
        """
        r = http_get(page_url, headers=dict(BROWSER_HEADERS),
                     timeout=timeout, referer='https://yase.im/')
        if r is None:
            raise RuntimeError('空响应')
        code = int(getattr(r, 'status_code', 0) or 0)
        txt = getattr(r, 'text', '') or ''
        if code >= 400:
            raise RuntimeError('HTTP %d: %s' % (code, txt[:140]))
        if not txt.strip():
            raise RuntimeError('响应为空')
        return txt

    def _yase_album_photos(self, album_url, timeout=20, limit=None):
        """逐页取一套图的正图，最多 limit 张（None = 读配置，默认 0 即不限）。

        为什么必须逐页：这个站一套图能到 160+ 张，分 17 页，每页 10 张。
        limit 只是可选的截断开关（配置 _limits.yase），默认 0 = 整套全抓。
        为什么要挑 img：详情页里除了正图，还有 12 张「相关推荐」缩略图，
        它们是别的套的封面 —— 不挑就会抓一半别人的图（用户原话「好多都不是的」）。

        返回 (标题, [图片地址])。
        """
        sr = _site_rules
        if limit is None:
            try:
                limit = sr.site_photo_cap('yase', sr.site_cap_default('yase'))
            except Exception:
                limit = getattr(sr, 'YASE_MAX_PHOTOS', 0)
        title = ''
        out = []
        seen = set()
        page, maxp = 1, 1
        while page <= maxp:
            if self.stop_flag.is_set():
                break
            u = album_url if page == 1 else sr.yase_page_url(album_url, page)
            txt, last = None, None
            for att in range(1, 4):
                if self.stop_flag.is_set():
                    break
                try:
                    txt = self._yase_get(u, timeout)
                    break
                except Exception as e:
                    last = e
                    self._log('    第 %d 页第 %d 次抓取失败: %s'
                              % (page, att, str(e)[:100]))
                    if att < 3:
                        time.sleep(1.2 * att)
            if txt is None:
                self._log('    第 %d 页连续 3 次抓不到（%s），这套先到此为止'
                          % (page, str(last)[:80]))
                break
            A = sr.yase_parse_album(txt, page)
            if page == 1:
                title = A['title']
                maxp = A['max_page'] or 1
                self._log('    共 %d 页，本页正图 %d 张（推荐位已排除）'
                          % (maxp, A['count']))
            _new = 0
            for u2 in A['images']:
                if u2 in seen:
                    continue
                seen.add(u2)
                out.append(u2)
                _new += 1
                if limit and len(out) >= limit:
                    break
            self._log('    第 %d/%d 页 +%d 张（累计 %d%s）'
                      % (page, maxp, _new, len(out),
                         '，已达上限 %d 张' % limit if limit and len(out) >= limit else ''))
            if limit and len(out) >= limit:
                break
            if page > 1 and _new == 0:
                self._log('    第 %d 页没有新图，停止翻页' % page)
                break
            page += 1
        return title, (out[:limit] if limit else out)

    def _crawl_yase(self, url, save_dir, max_threads, timeout, post_range, min_size,
                    single_batch=False):
        """亚色图库全站抓取：翻列表 → 逐套取正图（默认整套全抓）→ 下载。

        为什么单独一条通道：详情页混着 12 张「相关推荐」缩略图，通用提取会把它们
        当本套图抓下来（用户看到的「好多都不是的」）。专用通道能按 class 精确挑正图，
        并且能逐页翻到最后一页 —— 通用流程只能整页整页地抓、还会混进推荐位。

        single_batch=True：单页模式，只取第一批列表。
        """
        sr = _site_rules
        if sr is None:
            self._log('站点规则模块未加载，无法抓 yase')
            return
        try:
            cap = sr.site_photo_cap('yase', sr.site_cap_default('yase'))
        except Exception:
            cap = getattr(sr, 'YASE_MAX_PHOTOS', 0)
        range_start, range_end = self._post_range_values()
        page_start, page_end = self._page_range_values()
        if single_batch:
            page_start, page_end = 1, 1
            _web_on = True
        else:
            try:
                _web_on = bool(self.web_page_var.get())
            except Exception:
                _web_on = True

        aid0 = sr.yase_album_id(url)
        if aid0:
            _max_batches = 1
            self._log('起始网址是套图详情页（%s）→ 只抓这一套' % aid0[:8])
        elif not _web_on:
            _max_batches = max(1, page_start)
            self._log('网页翻页: 未勾选 → 只取列表第 %d 批' % page_start)
        elif page_end > 0:
            _max_batches = max(page_end, page_start)
            self._log('网页翻页: 第 %d-%d 批' % (page_start, _max_batches))
        else:
            _max_batches = 9999
            self._log('网页翻页: 从第 %d 批翻到底（没有下一页就停）' % page_start)
        self._log('每套最多抓 %s 张（配置 _limits.yase，0 = 不限）'
                  % (cap if cap else '不限'))

        _inc_on = bool(getattr(self, 'incremental_var', None) and self.incremental_var.get()
                       and not (getattr(self, 'force_rescan_var', None) and self.force_rescan_var.get()))
        _done_urls = self._load_progress(save_dir) if _inc_on else set()
        completed_urls = set(_done_urls)
        if _done_urls:
            self._log('增量追平已启用：库内已有 %d 个完成记录' % len(_done_urls))
        if getattr(self, 'force_rescan_var', None) and self.force_rescan_var.get():
            self._log('强制重扫: 不跳过已完成的套图，重新抓取全部')

        self._live_status(progress='列表第 %d 批' % page_start, status='识别列表')

        # ---------- 1) 翻列表 ----------
        items, seen_ids = [], set()
        if aid0:
            items = [{'url': url, 'id': aid0, 'title': ''}]
        else:
            batch = 0
            while batch < _max_batches:
                if self.stop_flag.is_set():
                    self._log('已停止')
                    return
                batch += 1
                u = sr.yase_list_url(url, batch)
                self._log('正在分析第 %d 批: %s' % (batch, u))
                txt, last = None, None
                for att in range(1, 4):
                    if self.stop_flag.is_set():
                        break
                    try:
                        txt = self._yase_get(u, timeout)
                        break
                    except Exception as e:
                        last = e
                        self._log('  第 %d 批第 %d 次抓取失败: %s'
                                  % (batch, att, str(e)[:110]))
                        if att < 3:
                            time.sleep(1.5 * att)
                if txt is None:
                    self._log('  第 %d 批连续 3 次失败（%s），停止翻页'
                              % (batch, str(last)[:90]))
                    break
                L = sr.yase_parse_list(txt)
                if not L['items']:
                    self._log('  第 %d 批 0 套，停止翻页' % batch)
                    break
                if batch >= page_start:
                    _new = 0
                    for it in L['items']:
                        if it['id'] in seen_ids:
                            continue
                        seen_ids.add(it['id'])
                        items.append(it)
                        _new += 1
                    self._log('  本批 %d 套（新增 %d，累计 %d）'
                              % (len(L['items']), _new, len(items)))
                    self._live_status(progress='列表第 %d 批' % batch,
                                      status='识别列表（已收 %d）' % len(items))
                else:
                    self._log('  本批 %d 套（第 %d 批在起始页之前，跳过）'
                              % (len(L['items']), batch))
                if post_range and len(items) >= post_range:
                    self._log('  已收集 %d 套，达到「范围」上限，停止翻页' % len(items))
                    break
                if L['max_page'] and batch >= L['max_page']:
                    self._log('  已到列表最后一页（第 %d 页）' % L['max_page'])
                    break

        if not items:
            self._log('没有取到任何套图：确认 https://yase.im/ 能正常打开、'
                      '以及「网页翻页」起始页没有超过列表实际批数')
            self._live_status(status='无套图')
            return

        # ---------- 2) 按范围切片 ----------
        picked = items[range_start:(range_end if range_end and range_end > 0 else None)]
        if not picked:
            self._log('范围第 %d-%d 套超出本次识别到的 %d 套，没有可抓的'
                      % (range_start + 1, range_end or len(items), len(items)))
            self._live_status(progress='0', status='范围越界')
            return
        self._log('本次共 %d 套，按范围取 %d 套' % (len(items), len(picked)))

        # ---------- 3) 增量过滤 ----------
        todo, skipped_inc = [], 0
        for it in picked:
            if _inc_on and sr.yase_post_key(it['id']) in _done_urls:
                skipped_inc += 1
                continue
            todo.append(it)
        if skipped_inc:
            self._log('增量扫描跳过 %d 套（已完成）' % skipped_inc)
        if not todo:
            self._log('识别到 %d 套，均已抓过（增量扫描跳过 %d 套）。要重抓请勾选「强制重扫」。'
                      % (len(picked), skipped_inc))
            self._live_status(progress='已收 %d' % len(picked), status='已跳过（增量）')
            return

        # ---------- 4) 建任务行 ----------
        self._drop_live_task()
        task_ids = []
        for i, it in enumerate(todo):
            tkey = sr.yase_post_key(it['id'])
            tid = self.task_tree.insert('', 'end', values=(
                i + 1, it.get('title') or tkey, '0/0', '0/0', '0 KB/s', '等待', '',
                tkey, time.strftime('%H:%M:%S')))
            task_ids.append(tid)
        self._update_task_stat()
        self._log('任务列表添加完成，共 %d 个任务' % len(task_ids))

        # ---------- 5) 逐套抓正图 + 下载（串行）----------
        success_count = 0
        fail_count = 0
        failed_items = []
        for it, task_id in zip(todo, task_ids):
            if self.stop_flag.is_set():
                self._log('已停止')
                break
            aid = it['id']
            self._update_task(task_id, status='抓取中', progress='0/%s' % (cap or '?'))
            self._log('  [%s] %s' % (aid[:8], it.get('title') or ''))
            try:
                title, imgs = self._yase_album_photos(it['url'], timeout)
            except Exception as e:
                self._log('  [%s] 取图异常: %s' % (aid[:8], str(e)[:120]))
                title, imgs = '', []
            if not imgs:
                self._log('  [%s] 一张正图都没取到，记为失败待复查' % aid[:8])
                self._update_task(task_id, status='失败')
                fail_count += 1
                failed_items.append((it['url'], '没取到正图'))
                continue

            folder = sr.yase_folder_name(title or it.get('title') or '未命名套图')
            self._update_task(task_id, title=folder)
            post_dir = self._post_dir(save_dir, '', it['url'], folder, 'yase.im')
            try:
                os.makedirs(post_dir, exist_ok=True)
            except Exception as e:
                self._log('  [%s] 建目录失败: %s' % (aid[:8], str(e)[:90]))
                self._update_task(task_id, status='失败')
                fail_count += 1
                failed_items.append((it['url'], '建目录失败'))
                continue
            self._update_task(task_id, save_dir=post_dir)
            self._log('  [%s] → %s（本次 %d 张）' % (aid[:8], post_dir, len(imgs)))

            ok, bad, skip = self._download_image_list(
                imgs, post_dir, max_threads, min_size, task_id,
                referer=it['url'])

            # 口径：按「本次计划张数」核对，不是站点总数 —— 用户限了 46 张，
            # 按 170 张核对会永远判「不完整」并反复重抓。
            _decl = len(imgs)
            _have = self._count_album_files(post_dir) or ok
            if bad == 0 and skip == 0:
                self._update_task(task_id, status='完成')
            elif bad == 0:
                self._update_task(task_id, status='完成(跳过%d张)' % skip)
            elif ok > 0:
                self._update_task(task_id, status='部分失败')
            else:
                self._update_task(task_id, status='失败')

            if _decl and _have + 2 < _decl:
                self._update_task(task_id, status='不完整(%d/%d)' % (_have, _decl))
                self._log('  [%s] 只收到 %d / %d 张 → 不记「已完成」，下轮增量自动补抓'
                          % (aid[:8], _have, _decl))
            elif ok > 0:
                self._mark_post_completed(save_dir, sr.yase_post_key(aid), completed_urls)

            if ok:
                success_count += 1
            else:
                fail_count += 1
                failed_items.append((it['url'], '一张都没下到'))

        try:
            self._save_progress(save_dir, completed_urls)
        except Exception:
            pass

        self._log('yase 抓取完成: 成功 %d, 失败 %d' % (success_count, fail_count))
        if failed_items:
            self._log('失败清单（共 %d 个，可直接点「重试失败」）：' % len(failed_items))
            for u, why in failed_items[:30]:
                self._log('  %s  ← %s' % (u, why))
            if len(failed_items) > 30:
                self._log('  …… 其余 %d 个见上方逐条日志' % (len(failed_items) - 30))

    def _crawl_mzitu(self, url, save_dir, max_threads, timeout, post_range, min_size,
                     single_batch=False):
        """mzitu 全站抓取：只走 /api/groups 系列 JSON 接口。

        为什么不能复用通用流程：这个站的列表页里**一个 <a href> 都没有** ——
        卡片是 <article class="group-card" data-group-id="283"> + 一个 <button>，
        详情走弹窗 XHR。通用流程会「识别到 0 个帖子链接 → 回退单页抓取」，
        最后只存下一张首页封面，用户看到的就是「抓到标题抓不到内容」。

        single_batch=True：单页模式，只取第一批列表（不看「网页翻页」开关）。
        """
        sr = _site_rules
        if sr is None:
            self._log('站点规则模块未加载，无法抓 mzitu')
            return
        range_start, range_end = self._post_range_values()
        page_start, page_end = self._page_range_values()
        if single_batch:
            page_start, page_end = 1, 1
            _web_on = True
        else:
            try:
                _web_on = bool(self.web_page_var.get())
            except Exception:
                _web_on = True
        if not _web_on:
            _max_batches = max(1, page_start)
            self._log('网页翻页: 未勾选 → 只取列表第 %d 批（每批 %d 组）'
                      % (page_start, sr.MZ_LIMIT_MAX))
        elif page_end > 0:
            _max_batches = max(page_end, page_start)
            self._log('网页翻页: 第 %d-%d 批（每批 %d 组）'
                      % (page_start, _max_batches, sr.MZ_LIMIT_MAX))
        else:
            _max_batches = 9999
            self._log('网页翻页: 从第 %d 批翻到底（接口 has_more=false 就停）' % page_start)

        _inc_on = bool(getattr(self, 'incremental_var', None) and self.incremental_var.get()
                       and not (getattr(self, 'force_rescan_var', None) and self.force_rescan_var.get()))
        _done_urls = self._load_progress(save_dir) if _inc_on else set()
        completed_urls = set(_done_urls)
        if _done_urls:
            self._log('增量追平已启用：库内已有 %d 个完成记录' % len(_done_urls))
        if getattr(self, 'force_rescan_var', None) and self.force_rescan_var.get():
            self._log('强制重扫: 不跳过已完成的图组，重新抓取全部')

        self._live_status(progress='列表第 %d 批' % page_start, status='识别列表')

        # ---------- 1) 翻接口列表 ----------
        groups = []
        seen = set()
        cursor = ''
        batch = 0
        while batch < _max_batches:
            if self.stop_flag.is_set():
                self._log('已停止')
                return
            batch += 1
            api = sr.mz_list_url(url, limit=sr.MZ_LIMIT_MAX, cursor=cursor)
            self._log('正在分析第 %d 批: %s' % (batch, api))
            txt = None
            _last = None
            for _att in range(1, 4):
                try:
                    txt = self._mz_get_json(api, timeout)
                    break
                except Exception as e:
                    _last = e
                    self._log('  第 %d 批第 %d 次抓取失败: %s' % (batch, _att, str(e)[:110]))
                    if _att < 3:
                        time.sleep(1.5 * _att)
            if txt is None:
                self._log('  第 %d 批连续 3 次失败（%s），停止翻页' % (batch, str(_last)[:90]))
                break
            L = sr.mz_parse_list(txt)
            items = [it for it in L['items'] if it.get('id')]
            if not items:
                self._log('  第 %d 批接口返回 0 组，停止翻页' % batch)
                break
            if batch >= page_start:
                _new = 0
                for it in items:
                    if it['id'] in seen:
                        continue
                    seen.add(it['id'])
                    groups.append(it)
                    _new += 1
                self._log('  本批 %d 组（新增 %d，累计 %d）' % (len(items), _new, len(groups)))
                self._live_status(progress='列表第 %d 批' % batch,
                                  status='识别列表（已收 %d）' % len(groups))
            else:
                self._log('  本批 %d 组（第 %d 批在起始页之前，仅用于推进游标）'
                          % (len(items), batch))
            cursor = L.get('next_cursor') or ''
            if not L.get('has_more') or not cursor:
                self._log('  接口已到末尾（has_more=%s）' % L.get('has_more'))
                break
            if post_range and len(groups) >= post_range:
                self._log('  已收集 %d 组，达到「范围」上限，停止翻页' % len(groups))
                break

        if not groups:
            self._log('没有取到任何图组：确认 https://mzitu.click/ 能正常打开、'
                      '以及「网页翻页」起始页没有超过列表实际批数')
            self._live_status(status='无图组')
            return

        # ---------- 2) 按范围切片 ----------
        picked = groups[range_start:(range_end if range_end and range_end > 0 else None)]
        if not picked:
            self._log('范围第 %d-%d 组超出本次识别到的 %d 组，没有可抓的（未回退单页）'
                      % (range_start + 1, range_end or len(groups), len(groups)))
            self._live_status(progress='0', status='范围越界')
            return
        self._log('本次共 %d 组，按范围取 %d 组' % (len(groups), len(picked)))

        # ---------- 3) 增量过滤 ----------
        todo, skipped_inc = [], 0
        for it in picked:
            if _inc_on and sr.mz_post_key(it['id']) in _done_urls:
                skipped_inc += 1
                continue
            todo.append(it)
        if skipped_inc:
            self._log('增量扫描跳过 %d 组（已完成）' % skipped_inc)
        if not todo:
            self._log('识别到 %d 组，均已抓过（增量扫描跳过 %d 组）。要重抓请勾选「强制重扫」。'
                      % (len(picked), skipped_inc))
            self._live_status(progress='已收 %d' % len(picked), status='已跳过（增量）')
            return

        # ---------- 4) 建任务行 ----------
        self._drop_live_task()
        task_ids = []
        for i, it in enumerate(todo):
            tkey = sr.mz_post_key(it['id'])
            tid = self.task_tree.insert('', 'end', values=(
                i + 1, tkey, '0/0', '0/0', '0 KB/s', '等待', '', tkey, time.strftime('%H:%M:%S')))
            task_ids.append(tid)
        self._update_task_stat()
        self._log('任务列表添加完成，共 %d 个任务' % len(task_ids))

        # ---------- 5) 逐组抓详情 + 下载（串行，避免把站点惹毛）----------
        success_count = 0
        fail_count = 0
        failed_items = []
        for it, task_id in zip(todo, task_ids):
            if self.stop_flag.is_set():
                self._log('已停止')
                break
            gid = it['id']
            api = sr.mz_group_api(gid)
            self._update_task(task_id, status='抓取中',
                              progress='0/%d' % int(it.get('image_count') or 0))
            txt = None
            _last = None
            for _att in range(1, 4):
                if self.stop_flag.is_set():
                    break
                try:
                    txt = self._mz_get_json(api, timeout)
                    break
                except Exception as e:
                    _last = e
                    self._log('  [%s] 第 %d 次抓详情失败: %s' % (gid, _att, str(e)[:110]))
                    if _att < 3:
                        time.sleep(1.5 * _att)
            if txt is None:
                self._log('  [%s] 连续 3 次抓不到详情，记为失败: %s' % (gid, str(_last)[:90]))
                self._update_task(task_id, status='失败')
                fail_count += 1
                failed_items.append((api, '详情接口连续失败'))
                continue

            g = sr.mz_parse_group(txt)
            if not g['id']:
                self._log('  [%s] 接口返回的不是图组数据: %s' % (gid, txt[:120]))
                self._update_task(task_id, status='失败')
                fail_count += 1
                failed_items.append((api, '返回数据异常'))
                continue
            if not g['images']:
                self._log('  [%s] 接口里没有图片（image_count=%s）'
                          % (gid, g['image_count']))
                self._update_task(task_id, status='无图片(需复查)')
                fail_count += 1
                failed_items.append((api, '接口无图片'))
                continue

            folder = sr.mz_folder_name(g['id'], g['nickname'],
                                       g['image_count'], g['published_at'])
            self._update_task(task_id, title=folder)
            post_dir = self._post_dir(save_dir, txt, api, folder, 'mzitu.click')
            try:
                os.makedirs(post_dir, exist_ok=True)
            except Exception as e:
                self._log('  [%s] 建目录失败: %s' % (gid, str(e)[:90]))
                self._update_task(task_id, status='失败')
                fail_count += 1
                failed_items.append((api, '建目录失败'))
                continue
            self._update_task(task_id, save_dir=post_dir)
            self._log('  [%s] %s → %s（%d 张）'
                      % (gid, g['nickname'] or '未知模特', post_dir, len(g['images'])))

            ok, bad, skip = self._download_image_list(
                g['images'], post_dir, max_threads, min_size, task_id,
                referer='https://mzitu.click/')

            # 收齐才记「已完成」（与 v4.2.15 同一口径：按声明张数核对目录真实文件数）
            _decl = int(g['image_count'] or len(g['images']))
            _have = self._count_album_files(post_dir) or ok
            if bad == 0 and skip == 0:
                self._update_task(task_id, status='完成')
            elif bad == 0:
                self._update_task(task_id, status='完成(跳过%d张)' % skip)
            elif ok > 0:
                self._update_task(task_id, status='部分失败')
            else:
                self._update_task(task_id, status='失败')

            if _decl and _have + 2 < _decl:
                self._update_task(task_id, status='不完整(%d/%dP)' % (_have, _decl))
                self._log('  [%s] 只收到 %d / 声明 %dP → 不记「已完成」，下轮增量自动补抓'
                          % (gid, _have, _decl))
            elif ok > 0:
                self._mark_post_completed(save_dir, api, completed_urls)

            if ok:
                success_count += 1
            else:
                fail_count += 1
                failed_items.append((api, '一张都没下到'))

        try:
            self._save_progress(save_dir, completed_urls)
        except Exception:
            pass

        self._log('mzitu 抓取完成: 成功 %d, 失败 %d' % (success_count, fail_count))
        if failed_items:
            self._log('失败清单（共 %d 个，可直接点「重试失败」）：' % len(failed_items))
            for u, why in failed_items[:30]:
                self._log('  %s  ← %s' % (u, why))
            if len(failed_items) > 30:
                self._log('  …… 其余 %d 个见上方逐条日志' % (len(failed_items) - 30))

    def _crawl_whole_site(self, url, save_dir, max_threads, timeout, post_range, min_size):
        """全站抓取：列表页翻页+进详情页抓取"""
        from urllib.parse import urlparse
        domain = urlparse(url).netloc.replace('www.', '')

        # 2026-12-06：mzitu 是纯 JSON 接口站（列表页无任何 <a href>），整条链路单独走
        try:
            if _site_rules is not None and _site_rules.site_of(url) == 'mzitu':
                self._log('识别为 mzitu（颜值即正义）→ 走 JSON 接口通道')
                self._crawl_mzitu(url, save_dir, max_threads, timeout, post_range, min_size)
                return
        except Exception as _mz_e:
            self._log('mzitu 专用通道异常，回退通用流程: %s' % str(_mz_e)[:120])

        # 2026-12-07：亚色图库详情页混着 12 张「相关推荐」缩略图（别的套的封面），
        # 通用提取会把它们当本套图抓下来 → 必须走专用通道只认正图。
        try:
            if _site_rules is not None and _site_rules.site_of(url) == 'yase':
                _cap_now = _site_rules.site_photo_cap(
                    'yase', _site_rules.site_cap_default('yase'))
                self._log('识别为 yase（亚色图库）→ 走专用通道（只抓正图，每套 %s）'
                          % ('上限 %d 张' % _cap_now if _cap_now else '全抓'))
                self._crawl_yase(url, save_dir, max_threads, timeout, post_range, min_size)
                return
        except Exception as _ys_e:
            self._log('yase 专用通道异常，回退通用流程: %s' % str(_ys_e)[:120])

        # v3.1.50：翻列表页这段时间以前任务列表是空的（真实任务要等全部帖子收完才入表），
        # 用户看到「共0个」以为没启动。先给这一轮一个占位行，翻页过程实时更新。
        self._tl_task(self._live_task(url, '识别列表'), clear=False)

        # ===== v3.1.45：起始网址本身是「相册详情页」时不能当列表页翻 =====
        # 详情页底部有它自己的分页器（相册第 2/3 页），按列表逻辑会把 /2、/3 当成
        # 「下一批帖子」，既重复下载又把同一相册拆成好几个目录。
        # 正确做法：当单帖处理，让「站内翻页」去翻它自己的页。
        try:
            _det = ''
            if _site_rules is not None and _site_rules.site_of(url):
                # album_info 在 html 为空时会提前返回，这里给个占位串，只为从 URL 取相册 ID
                _det = (_site_rules.album_info('<html></html>', url) or {}).get('album') or ''
            if _det:
                self._log('起始网址是相册详情页（相册 %s）→ 按单帖处理，帖内多页交给「站内翻页」' % _det)
                self._crawl_single_page(url, save_dir, max_threads, timeout, min_size, task_id=None)
                return
        except Exception:
            pass

        # 范围：与 _crawl_worker 同一口径（两个框 → 起始/终止 帖子序号）
        range_start, range_end = self._post_range_values()

        # 分页翻页，收集所有帖子链接
        all_post_links = []
        current_url = url
        page_num = 1

        # ===== v4.0.0：网页翻页（列表页）独立开关 =====
        # 以前这里偷偷读「最多页」当列表上限，跟帖内翻页共用一个数字，
        # 于是「页码 1-4 + 最多页 100」到底是哪层生效谁也不知道。
        # 现在：网页翻页只管 page_range_start/end，帖子翻页只管 post_page_max。
        page_start, page_end = self._page_range_values()
        _web_on = bool(getattr(self, 'web_page_var', None) and self.web_page_var.get())
        if not _web_on:
            max_pages = page_start
            self._log('网页翻页: 未勾选 → 只抓列表第 %d 页，不往后翻' % page_start)
        elif page_end > 0:
            max_pages = max(page_end, page_start)
            self._log('网页翻页: 第 %d-%d 页（区间外的帖子不计入）' % (page_start, max_pages))
        else:
            max_pages = 9999
            self._log('网页翻页: 从第 %d 页翻到底（站点给不出下一页就停）' % page_start)

        # v3.1.44：增量追平判定用的「已完成帖子集合」（与后面增量扫描同一口径，只读一次）
        _inc_on = bool(getattr(self, 'incremental_var', None) and self.incremental_var.get()
                       and not (getattr(self, 'force_rescan_var', None) and self.force_rescan_var.get()))
        _done_urls = self._load_progress(save_dir) if _inc_on else set()
        if _done_urls:
            self._log('增量追平已启用：库内已有 %d 个完成记录' % len(_done_urls))
        _stale_pages = 0     # 连续「整页都是已抓过」的页数
        _stale_hint = False  # v4.2.2：已经提示过「不能判定追平、继续翻」这句话（只提示一次）
        _total_pages = 0     # 站点分页器给出的总页数（0 = 未探到）
        _full_list_switched = False   # v3.1.47：是否已从聚合主页切到全量列表
        _declared = 0                 # 页面自己声明的总数（「共 24 套」），只用于校验与日志
        _consec_404 = 0               # v4.0.3：连续「页面不存在」的页数（机场节点会随机回假 404）

        while current_url and page_num <= max_pages:
            if self.stop_flag.is_set():
                self._log('已停止')
                break

            # 如果已经收集到足够的帖子，就停止翻页
            if len(all_post_links) >= post_range:
                self._log('已收集到 %d 个帖子，停止翻页' % len(all_post_links))
                break

            _tot = ('/%d' % _total_pages) if _total_pages else ''
            self._log('正在分析第 %d%s 页: %s' % (page_num, _tot, current_url))
            self._live_status(progress='列表第 %d 页' % page_num,
                              status='识别列表（已收 %d）' % len(all_post_links))
            html = page = None
            _last_err = None
            _page_404 = False       # v4.0.0：这一页是「页面不存在」→ 列表到底，直接停
            # v3.1.44：单页失败不再整轮终止 —— 换出口重试 3 次（多数是节点抖动/临时封禁）
            for _attempt in range(1, 4):
                try:
                    # 列表页的翻页交给下面的外层循环（它才认「网页翻页」的范围），本层不再重复翻
                    html, page = self._fetch_page(current_url, timeout, page_follow=False)
                    if page is not None and looks_not_found('', html, page):
                        # v4.0.3：判 404 前先复核 —— 机场节点会对正常页回 1~2KB 的假
                        # 「页面不存在」（同 URL 直连 200 / 76KB）。一判就 break 的代价是
                        # 整批帖子丢失，所以这里宁可多等两轮。
                        if _attempt < 3:
                            self._log('  第 %d 页疑似「页面不存在」（%d 字节），复核重抓（%d/3）...'
                                      % (page_num, len(html or ''), _attempt + 1))
                            time.sleep(1.5 * _attempt)
                            _last_err = '疑似假 404'
                            continue
                        _page_404 = True
                    break
                except Exception as e:
                    _last_err = e
                    self._log('  第 %d 页第 %d 次抓取失败: %s' % (page_num, _attempt, str(e)[:100]))
                    if _attempt < 3:
                        time.sleep(1.5 * _attempt)
                        self._log('  换出口重试（%d/3）...' % (_attempt + 1))
            if _page_404:
                # 站点对超出范围的页码通常回 200 + 「页面不存在」，不判的话会继续按分页规律
                # 往后猜地址，一页页抓回推荐位广告（而且白挨风控）
                _consec_404 += 1
                # v4.0.3：如果分页器已经声明了总页数，而当前页还在总页数之内，这页多半是
                # 节点假 404 —— 跳过它继续下一页。实测 /model-photos/<id> 声明 96 套 / 5 页，
                # 第 4 页撞假 404 后直接停，第 4、5 页共 27 套全部丢失（只收到 69 套）。
                if _total_pages and page_num < _total_pages and _consec_404 < 2:
                    self._log('第 %d 页返回「页面不存在」，但站点声明共 %d 页 → 判为临时失败，跳过该页继续'
                              % (page_num, _total_pages))
                    _guess = self._guess_next_list_url(current_url, page_num)
                    if _guess:
                        current_url = _guess
                        page_num += 1
                        continue
                self._log('第 %d 页返回「页面不存在」→ 列表已到底，停止网页翻页' % page_num)
                break
            _consec_404 = 0
            if page is None:
                self._log('第 %d 页连续 3 次抓取失败: %s' % (page_num, str(_last_err)[:90]))
                _guess = self._guess_next_list_url(current_url, page_num)
                if _guess:
                    self._log('  按分页规律跳下一页: %s' % _guess)
                    current_url = _guess
                    page_num += 1
                    continue
                self._log('  无法推导下一页地址，停止翻页')
                break

            # ===== v3.1.47：聚合主页只展示前 N 条，全量列表在子页 =====
            # /model/<id> 这类模特主页 = 「简介 + 最新 12 套」，页面上写着「共 24 套」，
            # 另外 12 套在 /model-photos/<id> 里。老逻辑把主页当列表页直接收帖子，
            # 于是 24 套永远只抓到 12 个 —— 看起来就像「数量设置没生效」。
            if not _full_list_switched:
                _full = self._find_full_list_url(html, current_url)
                if _full:
                    self._log('当前是聚合主页（只展示最新一部分），改抓全量列表: %s' % _full)
                    _full_list_switched = True
                    current_url = _full
                    continue

            post_links = self._extract_post_links(page, current_url, html)
            self._log('第 %d 页识别到 %d 个帖子链接（累计 %d 个）' % (page_num, len(post_links), len(all_post_links) + len(post_links)))
            self._live_status(progress='列表第 %d 页' % page_num,
                              status='识别列表（已收 %d）' % (len(all_post_links) + len(post_links)))
            if len(post_links) == 0:
                # ===== v4.0.3：先排除「拿到的是空壳页」 =====
                # 第 1 页识别 0 条时老逻辑直接走「未识别到帖子链接 → 回退为单页抓取」，
                # 结果是整个模特页被当成 1 本相册（抓到的是封面墙）。实测同一 URL 重抓
                # 就能识别 23 条，纯粹是那次请求撞上了节点空壳页。
                if self._html_looks_invalid(html):
                    self._log('  页面疑似空壳（%d 字节），重抓列表页再识别一次...' % len(html or ''))
                    try:
                        _h4, _p4 = self._fetch_page(current_url, timeout, page_follow=False)
                        if _p4 is not None and not self._html_looks_invalid(_h4):
                            html, page = _h4, _p4
                            post_links = self._extract_post_links(page, current_url, html)
                            self._log('  重抓后识别到 %d 个帖子链接' % len(post_links))
                        else:
                            self._log('  重抓仍是空壳页（%d 字节）' % len(_h4 or ''))
                    except Exception as _e4:
                        self._log('  重抓列表页失败: %s' % str(_e4)[:90])
            if len(post_links) == 0:
                # ===== AJAX / JSON 接口探测：列表由 JS 动态加载，HTML 里没有详情页链接 =====
                try:
                    api_links = discover_links_from_api(current_url, html, log=self._log)
                except Exception as e:
                    api_links = []
                    self._log('接口探测异常: %s' % e)
                if api_links:
                    post_links = api_links
                    self._log('接口模式：从数据接口还原 %d 个详情页链接' % len(post_links))
            if len(post_links) == 0:
                # ===== AI 辅助分析（规则抓不到时） =====
                from urllib.parse import urlparse as _up, urljoin as _uj
                domain = _up(current_url).netloc.replace('www.', '')
                patterns = self._get_site_patterns(domain)
                if patterns and patterns.get('link_regex'):
                    import re as _re
                    try:
                        found = [_uj(current_url, m) for m in _re.findall(patterns['link_regex'], html) if m]
                        post_links = list(dict.fromkeys(found))
                        self._log('AI缓存规律命中: 提取到 %d 个帖子链接' % len(post_links))
                    except Exception as e:
                        self._log('AI缓存规律应用失败: %s' % e)
                if len(post_links) == 0 and (self.ai_ok or (self.ai_proc and self.ai_proc.poll() is None)):
                    self._log('规则识别失败，调用本地模型分析帖子链接规律（首次较慢，之后自动用缓存）...')
                    samples = []
                    try:
                        for a in page.css('a'):
                            h = a.attrib.get('href', '') or ''
                            if h and not h.startswith('javascript:') and not h.startswith('#'):
                                samples.append(_uj(current_url, h))
                    except Exception:
                        pass
                    result = self._ai_analyze_patterns(samples, '帖子/详情页链接（包含数字ID或特定路径的详情页）')
                    if result:
                        self._log('模型分析规律: %s（样本命中 %d 个）' % (result['regex'], result['hits']))
                        self._save_site_patterns(domain, {'link_regex': result['regex']})
                        import re as _re
                        try:
                            found = [_uj(current_url, m) for m in _re.findall(result['regex'], html) if m]
                            post_links = list(dict.fromkeys(found))
                            self._log('按模型规律提取到 %d 个帖子链接' % len(post_links))
                        except Exception as e:
                            self._log('按模型规律提取失败: %s' % e)
                    else:
                        self._log('模型未能分析出有效规律（可稍后重试）')
                if len(post_links) == 0:
                    self._log('警告：当前页没有识别到任何帖子链接，可能是网站结构不匹配')
                    break

            # 将当前页的帖子链接添加到总列表（只收页码区间内的页）
            if page_num < page_start:
                self._log('  第%d页在页码范围之前，只翻过不收集' % page_num)
            else:
                all_post_links.extend(post_links)

            # ===== v3.1.47：对齐页面自己声明的总数（「共 24 套」）=====
            # 单独用来校验「翻页到底有没有收全」：收满就停，收不满且没有下一页时会给出提示。
            if not _declared:
                _declared = self._declared_total(html)
                if _declared:
                    self._log('  页面声明共 %d 套/条' % _declared)

            # ===== v3.1.44：探总页数（只做一次）=====
            # 打开第一页就能从分页器看到共几页，没必要拿「最多页」瞎猜——
            # 站点说 12 页就翻 12 页，站点说 4 页就只翻 4 页。
            if not _total_pages:
                try:
                    _pb, _pc, _pmx = _site_rules.pager_state(html, current_url)
                    if _pmx >= 2:
                        _total_pages = _pmx
                        self._log('  站点分页器显示共 %d 页' % _total_pages)
                        if _total_pages < max_pages:
                            _old_cap = max_pages
                            max_pages = _total_pages
                            self._log('  按站点实际页数收敛：最多翻到第 %d 页（原上限 %d）'
                                      % (max_pages, _old_cap))
                except Exception:
                    pass

            # ===== v3.1.44 增量追平即停（v4.2.2 收窄条件）=====
            # 老逻辑：连续 2 页帖子全都抓过 → 认定「已追平最新」，直接停止翻页。
            # 实测会误杀：库里的完成记录往往是零散攒的（本例 170 条散在 260 套里），
            # 列表前两页恰好全抓过，可第 3~12 页还有一大堆没抓的 →
            # 结果只收到 46 个、增量扫描 0 个待下载，看起来就是「跑了 1 秒、什么都没干」。
            # 现在：只要还有「站点说后面还有东西」的硬证据，就不许提前停：
            #   ① 分页器探到总页数（说明后面确实还有页）
            #   ② 页面声明了总数且还没收够
            # 两者都没有（站点既不给页数也不声明总数）才沿用「连续 2 页全旧 = 追平」。
            _has_more_evidence = (_total_pages >= 2) or bool(
                _declared and len(all_post_links) < _declared)
            if _done_urls and post_links:
                _fresh = [x for x in post_links if x not in _done_urls]
                if not _fresh:
                    _stale_pages += 1
                    self._log('  第 %d 页 %d 个帖子全都抓过（连续 %d 页）'
                              % (page_num, len(post_links), _stale_pages))
                    if _stale_pages >= 2:
                        if _has_more_evidence and page_num < max_pages:
                            if not _stale_hint:
                                _stale_hint = True
                                self._log('  ↑ 但站点声明共 %s 页 / %s 套，目前只收到 %d 套 → '
                                          '不能判定「已追平」，继续翻到第 %d 页 '
                                          '（只跳过抓过的，不会重下）'
                                          % (_total_pages or '?', _declared or '?',
                                             len(all_post_links), max_pages))
                            _stale_pages = 0
                        elif _has_more_evidence:
                            # 已经在最后一页了，让下面的「找下一页」自然收尾（日志措辞才准）
                            self._log('  已到站点最后一页（第 %d 页）' % page_num)
                        else:
                            self._log('连续 %d 页全是已抓过的帖子 → 已追平最新，停止翻页（第 %d 页）'
                                      % (_stale_pages, page_num))
                            break
                else:
                    if _stale_pages:
                        self._log('  本页有 %d 个新帖子，追平计数归零' % len(_fresh))
                    _stale_pages = 0

            # 提取下一页链接
            next_url = self._extract_next_page(page, current_url)
            if next_url and next_url != current_url:
                self._log('找到下一页: %s' % next_url)
                current_url = next_url
                page_num += 1
            else:
                self._log('没有下一页了，停止翻页（当前页识别到 %d 个帖子）' % len(post_links))
                if _declared and len(all_post_links) < _declared:
                    self._log('  ⚠ 页面声明共 %d 套，实际只收到 %d 套：可能还有「更多/全部」子页没跟进去，'
                              '把起始网址换成那个子页再跑一次就能抓全。'
                              % (_declared, len(all_post_links)))
                break

        # 去重（最严格的去重逻辑，确保同一个帖子绝对不会被下载多遍）
        self._log('开始去重（共 %d 个链接）...' % len(all_post_links))
        seen_urls = set()
        unique_all_post_links = []
        duplicate_count = 0
        for i, link in enumerate(all_post_links):
            # 每处理100个链接输出一次进度
            if (i + 1) % 100 == 0:
                self._log('  去重进度: %d/%d（已去重 %d 个）' % (i + 1, len(all_post_links), duplicate_count))
            # 简化去重逻辑：直接用链接小写作为去重依据（更快）
            dedup_key = link.lower().strip()
            # 对于Discuz论坛的thread-xxx-1-1.html，提取帖子ID作为去重依据
            if 'thread-' in dedup_key:
                import re as _re
                m = _re.search(r'thread-(\d+)-', dedup_key)
                if m:
                    dedup_key = 'thread:' + m.group(1)
            if dedup_key not in seen_urls:
                seen_urls.add(dedup_key)
                unique_all_post_links.append(link)
            else:
                duplicate_count += 1
        all_post_links = unique_all_post_links
        self._log('去重完成：去重前 %d 个，去重后 %d 个（过滤掉 %d 个重复）' % (len(all_post_links) + duplicate_count, len(all_post_links), duplicate_count))

        # （页码过滤已移到翻页逻辑中，指定页码时只翻到指定页码）

        # 根据范围选择帖子
        self._log('开始范围选择（共 %d 个帖子，范围: %d-%d）...' % (len(all_post_links), range_start + 1, range_end))
        if range_start > 0 or range_end < len(all_post_links):
            post_links = all_post_links[range_start:range_end]
            self._log('准备抓取第%d到第%d个（共%d个）...' % (range_start + 1, min(range_end, len(all_post_links)), len(post_links)))
        else:
            post_links = all_post_links[:post_range]
            self._log('准备抓取前 %d 个...' % len(post_links))
        self._log('范围选择完成，共 %d 个帖子待下载' % len(post_links))

        # 增量扫描：跳过已完成的帖子
        completed_urls = set()
        skipped_count = 0
        if hasattr(self, 'incremental_var') and self.incremental_var.get() and not (hasattr(self, 'force_rescan_var') and self.force_rescan_var.get()):
            completed_urls = self._load_progress(save_dir)
            if completed_urls:
                original_count = len(post_links)
                post_links = [link for link in post_links if link not in completed_urls]
                skipped_count = original_count - len(post_links)
                if skipped_count > 0:
                    self._log('增量扫描: 跳过 %d 个已完成的帖子，剩余 %d 个待下载' % (skipped_count, len(post_links)))
        elif hasattr(self, 'force_rescan_var') and self.force_rescan_var.get():
            self._log('强制重扫: 不跳过已完成的帖子，重新抓取全部')

        if not post_links:
            if all_post_links and skipped_count > 0:
                # 识别正常、只是都被增量扫描跳过了：这里绝不能回退成单页抓取，
                # 否则会把列表页当帖子再抓一遍封面图（没新内容时的正确行为就是什么都不做）
                self._log('识别到 %d 个帖子，均已抓过（增量扫描跳过 %d 个）。要重抓请勾选「强制重扫」。'
                          % (len(all_post_links), skipped_count))
                self._live_status(progress='已收 %d' % len(all_post_links),
                                  status='已跳过（增量）')
                return
            if all_post_links and range_start >= len(all_post_links):
                # v4.0.8：「范围」起点是列表序号（1-based）。上次只识别到 184 条却填 200 起，
                # 切片 [199:...] 为空 —— 老代码会误走「未识别到帖子 → 回退单页抓取」，
                # 把列表页当帖子抓一堆 Access denied / 推荐位封面。这里明确拦住。
                self._log('范围起始第%d个帖子超出本次实际识别到的 %d 条，没有可抓的帖子（未回退单页）。'
                          '请把起始改小（续扫填 %d 或 1 + 增量扫描）。'
                          % (range_start + 1, len(all_post_links), len(all_post_links) + 1))
                self._live_status(progress='0', status='范围越界')
                return
            if page_start > 1 and not all_post_links:
                # 页码区间起点超过了列表实际页数：识别/翻页都正常，只是区间内一条帖子都没有，
                # 这时同样不能回退单页抓取（会把列表页当帖子抓封面图）
                self._log('页码范围第%d页起没有取到任何帖子（共翻了 %d 页），请确认起始页码是否超出列表实际页数。'
                          % (page_start, page_num))
                self._live_status(progress='0', status='无帖子（页码越界）')
                return
            self._log('未识别到帖子链接，回退为单页抓取')
            self._crawl_single_page(url, save_dir, max_threads, timeout, min_size, task_id=None)
            return

        # 添加任务到任务列表（先把「识别列表」占位行撤掉，统计才不会多算一个）
        self._drop_live_task()
        self._log('开始添加任务到任务列表（共 %d 个）...' % len(post_links))
        task_ids = []
        for i, post_url in enumerate(post_links):
            task_id = self.task_tree.insert('', 'end', values=(
                i + 1, post_url, '0/0', '0/0', '0 KB/s', '等待', '', post_url, time.strftime('%H:%M:%S')))
            task_ids.append(task_id)
        self._log('任务列表添加完成，共 %d 个任务' % len(task_ids))
        # 更新任务统计
        self._update_task_stat()

        # 并发抓取多个帖子
        from concurrent.futures import ThreadPoolExecutor, as_completed
        import threading

        success_count = 0
        fail_count = 0
        skipped_404 = 0            # v4.0.1：页面不存在 / 被 Cloudflare 拦截而跳过的帖子
        failed_items = []          # v3.1.47：失败的帖子 + 原因，收尾统一打印，别让人猜
        count_lock = threading.Lock()

        def crawl_single_post(index, post_url, task_id):
            """抓取单个帖子"""
            nonlocal success_count, fail_count, skipped_404
            if self.stop_flag.is_set():
                return
            # 检查暂停标志
            while self.pause_flag.is_set() and not self.stop_flag.is_set():
                time.sleep(0.5)
            if self.stop_flag.is_set():
                return
            self._log('[%d/%d] 正在抓取: %s' % (index + 1, len(post_links), post_url))
            self._update_task(task_id, status='抓取中')
            try:
                # ===== v3.1.47：单帖抓取也重试 3 次 =====
                # 之前只给「列表页」做了换出口重试，帖子页失败一次就直接判死：
                # 24 套里挂 3 个、只剩 21 个，用户看到的就是「明明有 24 套，却只抓了 9 个目录」。
                # CDP 导航抖动、单页慢加载都很常见，重试一次基本就过。
                post_html = post_page = None
                _last_e = None
                for _pat in range(1, 4):
                    if self.stop_flag.is_set():
                        return
                    try:
                        post_html, post_page = self._fetch_page(post_url, timeout)
                        if post_page is not None:
                            break
                        _last_e = '页面为空'
                    except Exception as _pe:
                        _last_e = _pe
                        self._log('  第 %d 次抓取失败: %s' % (_pat, str(_pe)[:110]))
                    if _pat < 3:
                        self._log('  重试（%d/3）...' % (_pat + 1))
                        time.sleep(1.5 * _pat)
                if post_page is None:
                    raise Exception('连续 3 次抓不到页面: %s' % str(_last_e)[:100])

                # 提取帖子标题
                title = ''
                try:
                    title_elem = post_page.css('title')
                    if title_elem:
                        title = title_elem[0].text.strip()
                except Exception:
                    pass
                import re
                title = re.sub(r'[\\/:*?"<>|]', '_', title)
                # v4.2.25：pixiv 标题形如「作品名 - 作者名 的插画 - pixiv」，目录/任务行只留作品名
                if pixiv_artwork_id(post_url):
                    title = re.sub(r'\s*[-–—]\s*pixiv\s*$', '', title, flags=re.I)
                    title = re.sub(r'\s*[-–—]\s*[^-]+的(?:插画|插畫|插圖|漫画|漫畫|小说|小説)\s*$', '', title)
                title = title[:80] if title else 'untitled'

                # ===== v4.0.1：整页是「页面不存在 / 404」就跳过这一条 =====
                # 站点对已删除的相册不返 HTTP 404，而是 200 + 一张「页面不存在」页，
                # 底部挂着推荐位。老逻辑照常建目录、提取、下载，于是任务列表里出现
                # 「页面不存在 - 小黄书 xChina 79/81」这种行 —— 79 张全是别人的封面。
                if looks_not_found(title, post_html, post_page):
                    self._log('  页面不存在(404)，跳过本条（不建目录、不下载推荐位）: %s' % post_url)
                    self._update_task(task_id, title='页面不存在(已跳过)', progress='0/0',
                                      status='跳过(404)')
                    with count_lock:
                        skipped_404 += 1
                    return

                # 同样的问题还有「被 Cloudflare 拦了 / Access denied」这种页：
                # 标题就是拦截提示，正文却有几十张推荐位缩略图，最后存成
                # 「Access denied _ xchina.co used Cloudflare...」80/80 这种目录。
                if looks_blocked(title, post_html, post_page):
                    self._log('  页面被拦截/Access denied，跳过本条（多半是本机 IP 又进了风控，'
                              '稍后再试或换出口）: %s' % post_url)
                    self._update_task(task_id, title='被拦截(已跳过)', progress='0/0',
                                      status='跳过(拦截)')
                    with count_lock:
                        skipped_404 += 1
                    return

                self._update_task(task_id, title=title)

                # 创建保存目录（v4.1.4：站名/模特名/套图 三层）
                post_save_dir = self._post_dir(save_dir, post_html, post_url, title, domain)
                os.makedirs(post_save_dir, exist_ok=True)
                # 更新任务的保存目录（用于右键打开保存目录）
                self._update_task(task_id, save_dir=post_save_dir)

                # 提取图片并下载
                img_urls = self._extract_images_from_page(post_page, post_url, post_html)
                if not img_urls:
                    # ===== AI 辅助分析（规则提取不到图片时） =====
                    from urllib.parse import urlparse as _up2, urljoin as _uj2
                    import re as _re2
                    domain2 = _up2(post_url).netloc.replace('www.', '')
                    patterns2 = self._get_site_patterns(domain2)
                    if patterns2 and patterns2.get('img_regex'):
                        try:
                            found = [_uj2(post_url, m) for m in _re2.findall(patterns2['img_regex'], post_html) if m]
                            img_urls = list(dict.fromkeys(found))
                            self._log('  AI缓存规律命中: 提取到 %d 张图片' % len(img_urls))
                        except Exception as e:
                            self._log('  AI缓存规律应用失败: %s' % e)
                    if not img_urls and (self.ai_ok or (self.ai_proc and self.ai_proc.poll() is None)):
                        self._log('  规则提取不到图片，调用本地模型分析图片链接规律（首次较慢，之后自动用缓存）...')
                        samples = []
                        try:
                            for m in _re2.findall(r'["\']((?:https?:)?//[^"\']+\.(?:jpg|jpeg|png|webp|gif|avif)(?:\?[^"\']*)?)["\']', post_html, _re2.IGNORECASE):
                                samples.append(_uj2(post_url, m))
                        except Exception:
                            pass
                        result2 = self._ai_analyze_patterns(samples, '图片链接（图片文件URL，通常是带图片扩展名的直链）')
                        if result2:
                            self._log('  模型分析规律: %s（样本命中 %d 个）' % (result2['regex'], result2['hits']))
                            self._save_site_patterns(domain2, {'img_regex': result2['regex']})
                            try:
                                found = [_uj2(post_url, m) for m in _re2.findall(result2['regex'], post_html) if m]
                                img_urls = list(dict.fromkeys(found))
                                self._log('  按模型规律提取到 %d 张图片' % len(img_urls))
                            except Exception as e:
                                self._log('  按模型规律提取失败: %s' % e)
                        else:
                            self._log('  模型未能分析出有效图片规律（可稍后重试）')
                # ===== 站内分页：同一帖子的后续页也抓全（受「自动翻页抓全部」控制）=====
                img_urls = self._expand_post_pages(post_url, post_page, post_html, timeout, img_urls)
                # ===== v4.0.3：一页 0 张图 ≠ 这本相册是空的 =====
                # 实测「幼幼《浴室》116P+4V」整条提取到 0 张，任务只显示「无图片」就结束，
                # 目录都没建 —— 原因是那次页面请求撞上机场节点的空壳页（同 URL 直连是
                # 200 / 正常 116P+4V）。重抓一次基本就回来了，所以 0 张必须先重抓再判。
                if not img_urls:
                    for _rt in range(1, 3):
                        if self.stop_flag.is_set():
                            break
                        self._log('  本条提取到 0 张图（疑似空壳页），重抓页面再试（%d/2）...' % _rt)
                        time.sleep(1.5 * _rt)
                        try:
                            _h3, _p3 = self._fetch_page(post_url, timeout)
                            if _p3 is None:
                                self._log('  重抓返回空页面')
                                continue
                            _u3 = self._extract_images_from_page(_p3, post_url, _h3)
                            _u3 = self._expand_post_pages(post_url, _p3, _h3, timeout, _u3)
                            if _u3:
                                post_html, post_page = _h3, _p3
                                img_urls = _u3
                                self._log('  重抓后提取到 %d 张图片' % len(img_urls))
                                break
                            self._log('  重抓页面仍是 0 张（页面 %d 字节）' % len(_h3 or ''))
                        except Exception as _e3:
                            self._log('  重抓失败: %s' % str(_e3)[:90])
                self._log('  提取到 %d 张图片' % len(img_urls))
                # v4.0.7：图片 / 视频分别计数。分母取「页面徽标声明数」和「队列里的视频直链数」较大者。
                try:
                    _vi = (_site_rules.album_info(post_html or '', post_url) or {}) if _site_rules else {}
                    _vw = int(_vi.get('videos') or 0)
                except Exception:
                    _vw = 0
                _vq = len([u for u in img_urls
                           if u.lower().split('?')[0].endswith(('.mp4', '.webm', '.mov', '.m4v'))])
                self._update_task(task_id, progress='0/%d' % len(img_urls),
                                  video_progress='0/%d' % max(_vw, _vq))

                if img_urls:
                    success, fail, skipped = self._download_image_list(img_urls, post_save_dir, max_threads, min_size, task_id, referer=post_url)
                    # v4.0.5：视频补齐 —— 排在队列末尾的视频遇到临时 404 会被主队列丢弃，
                    # 这里按徽标声明数核对本地并直连补抓，避免「图片全在、视频全缺」
                    try:
                        _v_added = self._ensure_site_videos(post_html, post_url, post_save_dir, timeout,
                                                            task_id=task_id)
                        if _v_added:
                            success += _v_added
                    except Exception as _ve:
                        self._log('  视频补齐未执行: %s' % str(_ve)[:80])
                    with count_lock:
                        success_count += success
                        fail_count += fail
                    # 根据下载结果判断状态
                    total_processed = success + fail + skipped
                    _bad_walk = post_url in getattr(self, '_walk_bad', set())
                    if _bad_walk:
                        # 翻页中途断了：图只抓了一部分，绝不能记「完成」
                        self._update_task(task_id, status='部分完成(翻页中断)')
                        self._log('  本条翻页中断，仅保存已抓到的 %d 张 → 不记入进度，下次重抓' % success)
                    elif fail == 0 and skipped == 0:
                        self._update_task(task_id, status='完成')
                    elif fail == 0 and skipped > 0:
                        self._update_task(task_id, status='完成(跳过%d张)' % skipped)
                    elif fail > 0 and success > 0:
                        self._update_task(task_id, status='部分失败')
                    else:
                        self._update_task(task_id, status='失败')
                    # ===== v4.2.15：收齐才记「已完成」=====
                    # 旧逻辑 `success > 0` 就记完成。于是一套 47P 只下到 1 张也算「完成」，
                    # 下次增量扫描直接跳过 —— 残缺目录永远补不回来。
                    # 现场：TU\vipzpt.com\未识别模特\极品白虎 [47P] 里只剩 img_039.jpg 一张。
                    # 现在按「页面声明张数 vs 目录里真实文件数」核对，差 2 张以上就不记完成，
                    # 下一轮增量会自动回来补；收齐了才落进度库。
                    if success > 0 and not _bad_walk:
                        _decl = 0
                        try:
                            _ai2 = (_site_rules.album_info(post_html or '', post_url) or {}) if _site_rules else {}
                            _decl = int(_ai2.get('photos') or 0)
                        except Exception:
                            _decl = 0
                        if not _decl:
                            try:
                                _m2 = re.search(r'[\[\(（【]\s*(\d{1,4})\s*[Pp]\s*[\]\)）】]', title or '')
                                if _m2:
                                    _decl = int(_m2.group(1))
                            except Exception:
                                _decl = 0
                        _have = self._count_album_files(post_save_dir) or success
                        if _decl and _have + 2 < _decl:
                            self._update_task(task_id, status='不完整(%d/%dP)' % (_have, _decl))
                            self._log('  只收到 %d / 声明 %dP → 不记「已完成」，下轮增量自动补抓'
                                      % (_have, _decl))
                        else:
                            self._mark_post_completed(save_dir, post_url, completed_urls)
                else:
                    # v4.0.3：0 张图不能再「静默无图片」——用户看到的就是帖子凭空消失。
                    # 重抓两轮仍是 0，就记为失败，收尾日志里能看到是哪一条。
                    self._update_task(task_id, status='无图片(需复查)')
                    self._log('  本条 0 张图，记为失败待复查: %s' % post_url)
                    with count_lock:
                        fail_count += 1
                    try:
                        failed_items.append((post_url, '提取到 0 张图（疑似空壳页/被拦截）'))
                    except Exception:
                        pass

                # ===== HLS 视频：m3u8 走流式下载 + 解密 + 合并（受「下载视频」开关控制）=====
                hls_urls = list(dict.fromkeys(self._page_stream_urls))
                if hls_urls:
                    self._download_hls_list(hls_urls, post_save_dir, title, task_id, post_url, timeout)

            except Exception as e:
                self._log('  抓取失败: %s' % e)
                self._update_task(task_id, status='失败')
                with count_lock:
                    fail_count += 1
                    try:
                        failed_items.append((post_url, str(e)[:120]))
                    except Exception:
                        pass

        # 使用线程池并发下载
        self._log('开始并发下载，线程数=%d，共%d个帖子' % (max_threads, len(post_links)))
        with ThreadPoolExecutor(max_workers=max_threads) as executor:
            futures = []
            for i, (post_url, task_id) in enumerate(zip(post_links, task_ids)):
                if self.stop_flag.is_set():
                    break
                future = executor.submit(crawl_single_post, i, post_url, task_id)
                futures.append(future)

            # 等待所有任务完成
            for future in as_completed(futures):
                if self.stop_flag.is_set():
                    break
                try:
                    future.result()
                except Exception as e:
                    self._log('任务异常: %s' % e)

        self._log('全站抓取完成: 成功 %d, 失败 %d%s'
                  % (success_count, fail_count,
                     ('，跳过 %d（页面不存在/被拦截）' % skipped_404) if skipped_404 else ''))
        if failed_items:
            self._log('失败清单（共 %d 个，可直接点「重试失败」）：' % len(failed_items))
            for _fu, _fr in failed_items[:20]:
                self._log('  ✗ %s — %s' % (_fu, _fr))
            if len(failed_items) > 20:
                self._log('  …… 其余 %d 个略' % (len(failed_items) - 20))
        # 保存最终进度
        if completed_urls:
            self._save_progress(save_dir, completed_urls)
            self._log('进度已保存: 共 %d 个已完成帖子' % len(completed_urls))
        # 任务完成后启用重试失败按钮
        if hasattr(self, 'retry_btn'):
            self.retry_btn.config(state='normal')
        # 更新任务统计
        self._update_task_stat()

    def _scroll_debug_browser(self, times=3):
        """CDP 滚动调试浏览器当前活跃标签 N 轮，触发懒加载"""
        try:
            import urllib.request as _ur
            import json as _json
            import time as _time
            import websocket as _ws
            with _ur.urlopen('http://127.0.0.1:9222/json/list', timeout=3) as r:
                tabs = _json.loads(r.read())
            pages = [t for t in tabs if t.get('type') == 'page']
            if not pages:
                return False
            active = next((t for t in pages if t.get('active')), pages[0])
            ws = _ws.create_connection('ws://127.0.0.1:9222/devtools/page/%s' % active['id'], timeout=10)
            n = 0
            for _round in range(times):
                n += 1
                ws.send(_json.dumps({'id': n, 'method': 'Runtime.evaluate',
                                     'params': {'expression': 'window.scrollTo(0, document.body.scrollHeight)', 'returnByValue': True}}))
                try:
                    _json.loads(ws.recv())
                except Exception:
                    pass
                _time.sleep(1.5)
                n += 1
                ws.send(_json.dumps({'id': n, 'method': 'Runtime.evaluate',
                                     'params': {'expression': 'window.scrollTo(0, document.body.scrollHeight/2)', 'returnByValue': True}}))
                try:
                    _json.loads(ws.recv())
                except Exception:
                    pass
                _time.sleep(1)
            ws.close()
            return True
        except Exception:
            return False

    def _fetch_current_tab_html(self):
        """CDP 取调试浏览器当前活跃标签的 HTML"""
        try:
            import urllib.request as _ur
            import json as _json
            import websocket as _ws
            with _ur.urlopen('http://127.0.0.1:9222/json/list', timeout=3) as r:
                tabs = _json.loads(r.read())
            pages = [t for t in tabs if t.get('type') == 'page']
            if not pages:
                return ''
            active = next((t for t in pages if t.get('active')), pages[0])
            ws = _ws.create_connection('ws://127.0.0.1:9222/devtools/page/%s' % active['id'], timeout=10)
            ws.send(_json.dumps({'id': 1, 'method': 'Runtime.evaluate',
                                 'params': {'expression': 'document.documentElement.outerHTML', 'returnByValue': True}}))
            resp = _json.loads(ws.recv())
            ws.close()
            return resp.get('result', {}).get('result', {}).get('value', '')
        except Exception:
            return ''

    def _collect_image_clues(self, html):
        """收集页面图片相关线索（供AI分析）"""
        import re as _re
        if not html:
            return '无HTML'
        n_img = len(_re.findall(r'<img\b', html, _re.I))
        n_data_src = len(_re.findall(r'data-(?:src|original|lazy|real|url|image|pic|file|thumb|preview|large|big|full)\s*=', html, _re.I))
        n_bg = len(_re.findall(r'background(?:-image)?\s*:\s*url\(', html, _re.I))
        n_lazy = len(_re.findall(r'(?:loading="lazy"|lazyload|blur|placeholder)', html, _re.I))
        n_urls = len(_re.findall(r'(?:https?:)?//[^"\']+\.(?:jpg|jpeg|png|webp|gif|avif)', html, _re.I))
        return ('img标签%d个, data-*图片属性%d处, CSS背景图%d处, 懒加载/占位特征%d处, 页面内图片URL%d个'
                % (n_img, n_data_src, n_bg, n_lazy, n_urls))

    def _ai_analyze_page_strategy(self, html, img_count, url):
        """AI 看图 + DOM线索 → 返回调整策略 dict（截图→视觉模型→JSON解析）"""
        import urllib.request as _ur
        import json as _json
        import base64 as _b64
        import io as _io
        import re as _re
        if not (self.ai_ok or (self.ai_proc and self.ai_proc.poll() is None)):
            return None
        # 1. 截图当前浏览器页面
        try:
            with _ur.urlopen('http://127.0.0.1:9222/json/list', timeout=3) as r:
                tabs = _json.loads(r.read())
            pages = [t for t in tabs if t.get('type') == 'page']
            if not pages:
                return None
            active = next((t for t in pages if t.get('active')), pages[0])
            import websocket as _ws
            ws = _ws.create_connection('ws://127.0.0.1:9222/devtools/page/%s' % active['id'], timeout=15)
            ws.send(_json.dumps({'id': 1, 'method': 'Page.captureScreenshot', 'params': {'format': 'png'}}))
            resp = _json.loads(ws.recv())
            ws.close()
            png_b64 = resp.get('result', {}).get('data')
            if not png_b64:
                return None
            from PIL import Image
            img = Image.open(_io.BytesIO(_b64.b64decode(png_b64))).convert('RGB')
            img.thumbnail((1024, 1024))
            buf = _io.BytesIO()
            img.save(buf, 'JPEG', quality=85)
            jpg_b64 = _b64.b64encode(buf.getvalue()).decode()
        except Exception:
            return None
        # 2. DOM 线索
        clue = self._collect_image_clues(html)
        # 3. 调视觉模型，要求输出JSON策略
        question = ('这是爬虫软件要抓图的网站页面截图（目标: %s）。当前规则只提取到 %d 张图片。'
                    'DOM线索: %s。请判断该页面的图片获取方式，只输出JSON（不要多余文字）：'
                    '{"has_images": true或false, "strategy": "scroll"或"attr"或"click"或"none", '
                    '"scroll_times": 数字, "note": "一句话中文说明"}。'
                    'has_images=页面是否确实有值得下载的图片；strategy: scroll=图片懒加载需继续滚动出现, '
                    'attr=图片URL藏在data-*等属性或特殊位置, click=需要点击/展开才能看到, none=页面无图或无法获取。'
                    '若页面截图里能看到大量图片，strategy填scroll并给合理的scroll_times(2-8)。'
                    % (url[:60], img_count, clue))
        try:
            body = {'messages': [{'role': 'user', 'content': [
                        {'type': 'text', 'text': question},
                        {'type': 'image_url', 'image_url': {'url': 'data:image/jpeg;base64,' + jpg_b64}},
                    ]}],
                    'max_tokens': 300, 'temperature': 0.1}
            ok, out = self._ai_completion(body, timeout=240)
            if not ok:
                self._log('AI策略分析调用失败')
                return None
            text = out['choices'][0]['message']['content'].strip()
        except Exception as e:
            self._log('AI策略分析调用失败: %s' % e)
            return None
        # 4. 解析 JSON（容忍模型输出多余文字）
        try:
            m = _re.search(r'\{.*\}', text, _re.S)
            if m:
                d = _json.loads(m.group(0))
                if isinstance(d, dict) and 'strategy' in d:
                    return d
        except Exception:
            pass
        self._log('AI策略输出无法解析: %s' % text[:100])
        return None

    def _ai_adjust_extract(self, url, html, img_urls):
        """AI 看图分析加载方式 → 执行策略（滚动/重新提取）→ 返回调整后的图片列表"""
        self._log('提取图片过少(%d张)，启动AI看图分析抓取策略...' % len(img_urls))
        strategy = self._ai_analyze_page_strategy(html, len(img_urls), url)
        if not strategy:
            self._log('AI策略分析未返回有效结果，按当前结果继续')
            return img_urls
        note = strategy.get('note', '')
        if note:
            self._log('AI判断: %s' % note[:120])
        if strategy.get('has_images') is False:
            self._log('AI判断页面无可下载图片，停止提取')
            return []
        # 执行滚动策略
        if strategy.get('strategy') == 'scroll':
            times = int(strategy.get('scroll_times', 3))
            times = max(1, min(times, 8))
            self._log('AI策略: 继续滚动 %d 轮触发懒加载' % times)
            self._scroll_debug_browser(times)
            new_html = self._fetch_current_tab_html()
            if new_html and len(new_html) > len(html):
                html = new_html
        # 重新提取
        try:
            from scrapling import Selector
            page = Selector(html)
            new_imgs = self._extract_images_from_page(page, url, html)
        except Exception:
            new_imgs = img_urls
        if len(new_imgs) > len(img_urls):
            self._log('AI调整后提取到 %d 张图片（原 %d 张）' % (len(new_imgs), len(img_urls)))
            return new_imgs
        self._log('AI调整后图片数未增加（%d 张），按当前结果继续' % len(img_urls))
        return img_urls

    def _ai_browser_url(self):
        """取调试浏览器当前活跃标签 URL"""
        import urllib.request as _ur
        import json as _json
        try:
            with _ur.urlopen('http://127.0.0.1:9222/json/list', timeout=3) as r:
                tabs = _json.loads(r.read())
            pages = [t for t in tabs if t.get('type') == 'page']
            if not pages:
                return ''
            active = next((t for t in pages if t.get('active')), pages[0])
            return active.get('url', '')
        except Exception:
            return ''

    def _ai_adjust_crawl_tool(self, url=''):
        """ai_adjust_crawl 工具：AI 看图分析当前浏览器页加载方式 → 滚动触发 → 重新提取 → 汇报结果"""
        # 优先以浏览器当前页为目标（用户说"这个页面"即浏览器里打开的页，截图分析的就是它）
        browser_url = self._ai_browser_url()
        if browser_url:
            target = browser_url
        else:
            target = url.strip() or self.url_var.get().strip()
        html = self._fetch_current_tab_html()
        if not html:
            return '调试浏览器未运行或没有打开页面，请先在「浏览器模式」启动调试浏览器并打开目标页面'
        # 初始提取
        try:
            from scrapling import Selector
            init_imgs = self._extract_images_from_page(Selector(html), target or '当前页', html)
        except Exception:
            init_imgs = []
        # AI 看图分析
        strategy = self._ai_analyze_page_strategy(html, len(init_imgs), target or '当前页')
        if not strategy:
            return 'AI策略分析失败（截图或视觉模型不可用），当前已提取 %d 张图片' % len(init_imgs)
        lines = ['AI看图分析: %s' % (strategy.get('note', '') or '（无说明）')]
        if strategy.get('has_images') is False:
            lines.append('AI判断页面无可下载图片')
            return '\n'.join(lines)
        # 执行滚动策略
        if strategy.get('strategy') == 'scroll':
            try:
                times = max(1, min(int(strategy.get('scroll_times', 3)), 8))
            except Exception:
                times = 3
            self._log('AI工具: 按策略滚动 %d 轮触发懒加载' % times)
            self._scroll_debug_browser(times)
            new_html = self._fetch_current_tab_html()
            if new_html and len(new_html) > len(html):
                html = new_html
        # 重新提取
        try:
            from scrapling import Selector
            new_imgs = self._extract_images_from_page(Selector(html), target or '当前页', html)
        except Exception:
            new_imgs = init_imgs
        lines.append('调整前 %d 张 → 调整后 %d 张' % (len(init_imgs), len(new_imgs)))
        if len(new_imgs) > len(init_imgs):
            lines.append('已按AI策略调整并重新提取，图片数增加，可继续用 start_crawl 抓取下载')
        else:
            lines.append('图片数未增加，可能需要登录/点击展开，或该页无法用当前方式获取')
        return '\n'.join(lines)

    def _eh_collect(self, page_html, url, timeout=None):
        """v4.2.3 e-hentai / exhentai：画廊页 → 逐张 image page → 图片直链

        为什么不能走通用提取：画廊页的缩略图是 **CSS 雪碧图**
        （`<div style="background:url(...) -200px 0 no-repeat">`），整页一个 `<img>` 都没有，
        所以通用提取抓到 0 张 —— 表现就是「标题都抓到了、图 0/0、无图片(需复查)」。
        真图在每张的 `/s/<key>/<gid>-<n>` 页里，只能逐页进。

        请求数 = 列表页数 + 图片张数，全部走统一限速（页面 1.2 秒/次）。
        一本 6 张的画廊约 7 个请求；300 张的约 6 分钟。
        """
        if timeout is None:
            try:
                timeout = self.timeout_var.get()
            except Exception:
                timeout = 20
        info = _site_rules.eh_gallery_info(page_html, url)
        base = info.get('norm') or url
        total = int(info.get('total') or 0)
        self._log('站点规则[e-hentai]: 画廊「%s」共 %s 张'
                  % ((info.get('title') or '')[:50], total or '?'))

        # 从收藏夹/种子入口进来时地址带 ?torrents=1，这种页面没有缩略图区 → 回规范地址
        img_pages = _site_rules.eh_image_pages(page_html, base)
        if not img_pages and base and base != url:
            self._log('  [e-hentai] 当前地址没有缩略图区（种子页/带参数），改用 %s' % base)
            try:
                page_html, _pg = self._fetch_page(base, timeout, page_follow=False)
                img_pages = _site_rules.eh_image_pages(page_html, base)
            except Exception as e:
                self._log('  [e-hentai] 规范地址取页失败: %s' % str(e)[:80])
        if not img_pages:
            self._log('  [e-hentai] 这一页没有找到任何图片页链接 → 可能是种子页/已删除/被限流')
            return []

        # 每页 20 张缩略图，按 Length 补抓后面的列表页
        per = 20
        pages = max(1, (total + per - 1) // per) if total else 1
        for p in range(1, pages):
            if self.stop_flag.is_set():
                break
            while self.pause_flag.is_set() and not self.stop_flag.is_set():
                time.sleep(0.3)
            pu = base + ('&' if '?' in base else '?') + 'p=%d' % p
            try:
                h2, _pg = self._fetch_page(pu, timeout, page_follow=False)
            except Exception as e:
                self._log('  [e-hentai] 第 %d 页列表失败: %s' % (p + 1, str(e)[:70]))
                break
            for x in _site_rules.eh_image_pages(h2, base):
                if x not in img_pages:
                    img_pages.append(x)
            if (p + 1) % 10 == 0:
                self._log('  [e-hentai] 已收 %d 个图片页（第 %d/%d 页）'
                          % (len(img_pages), p + 1, pages))
        self._log('  [e-hentai] 共 %d 个图片页，开始逐张解析（每张 1 次请求，请耐心等）'
                  % len(img_pages))

        out = []
        bad = 0
        for i, pu in enumerate(img_pages):
            if self.stop_flag.is_set():
                self._log('  [e-hentai] 已停止：解析到 %d/%d' % (len(out), len(img_pages)))
                break
            while self.pause_flag.is_set() and not self.stop_flag.is_set():
                time.sleep(0.3)
            h2 = None
            for attempt in (1, 2):
                try:
                    h2, _pg = self._fetch_page(pu, timeout, page_follow=False)
                    break
                except Exception as e:
                    if attempt == 2:
                        bad += 1
                        self._log('  [e-hentai] 第 %d/%d 张取页失败: %s'
                                  % (i + 1, len(img_pages), str(e)[:60]))
            if not h2:
                continue
            u, _fn = _site_rules.eh_image_url(h2, pu)
            if u:
                if u not in out:
                    out.append(u)
            else:
                bad += 1
            if (i + 1) % 20 == 0:
                self._log('  [e-hentai] 已解析 %d/%d（成 %d 张）'
                          % (i + 1, len(img_pages), len(out)))
        self._log('站点规则[e-hentai]: 共 %d 张，解析成功 %d%s'
                  % (len(img_pages), len(out), ('，失败 %d' % bad) if bad else ''))
        if out:
            self._log('  [e-hentai] 取的是页面显示图（hath.network 的 webp）；'
                      '「Download original」原图要登录账号，未登录会被跳到登录页，所以没走那条')

        # ===== 右栏「种子下载 (N)」=====
        # 点开是 gallerytorrents.php?gid=<gid>&t=<token> 弹窗页，里面才有
        # ehtracker.org/get/<gid>/<key>/<hash>.torrent（key 是每次现给的，不能自己拼）。
        try:
            tu = _site_rules.eh_torrent_page_url(info.get('gid'), info.get('token'),
                                                 info.get('host') or 'e-hentai.org')
            if tu:
                th, _tp = self._fetch_page(tu, timeout, page_follow=False)
                tlist = _site_rules.eh_torrents(th)
                if tlist:
                    for t in tlist:
                        if t not in out:
                            out.append(t)
                    self._log('  [e-hentai] 顺带存下 %d 个种子（和图片放同一目录）' % len(tlist))
                else:
                    self._log('  [e-hentai] 这个画廊没有种子（弹窗页里没有 .torrent 链接）')
        except Exception as _te:
            self._log('  [e-hentai] 种子页取页失败（忽略，不影响抓图）: %s' % str(_te)[:70])
        return out

    def _extract_images_from_page(self, page, url, html):
        """从页面提取图片链接"""
        import re
        # ===== v4.2.25：pixiv 作品页：只用 _fetch_page 里接口取到的原图 =====
        # 不走通用 DOM/HTML 猜测 —— pixiv 页面上混着头像、表情、推荐位、站点图标，
        # 通用提取会把它们全当作品图下载（实测 60 张里只有 2 张是作品）。
        if pixiv_artwork_id(url):
            direct = getattr(self, '_cdp_direct_urls', None)
            self._cdp_direct_urls = []
            if direct:
                return [u for u in direct if isinstance(u, str) and u.startswith('http')]
            self._log('Pixiv: 未取到原图地址（可能需登录 / 作品已删或受限 / 未用 CDP 模式），本条跳过')
            return []
        # ===== v4.2.3 e-hentai：图不在画廊页里，得进每张的 image page =====
        if _site_rules is not None and html:
            try:
                if _site_rules.site_of(url) == 'ehentai':
                    return self._eh_collect(html, url)
            except Exception as _ehe:
                self._log('站点规则[e-hentai] 失败: %s' % str(_ehe)[:120])
        img_urls = set()
        smart_filter = self.smart_filter_var.get()
        # 页面里的 HLS/DASH 播放列表单独收（m3u8 是"清单"不是文件，交给 _download_hls）
        # 线程本地、引用同一个 list，下面 append 就行（并行抓帖时不会互相串）
        streams = self._page_stream_urls
        streams.clear()

        # 只过滤明确的无关图片目录，不过滤基于关键词的图片（避免误过滤正常图片）
        SKIP_DIRS = [
            # Discuz论坛表情目录
            '/static/image/smiley/',
            # Discuz论坛公共图片目录（图标、在线状态、按钮等）
            '/static/image/common/',
            # Discuz论坛头像
            '/uc_server/avatar.php',
        ]

        # 非正文图片：第三方统计/广告脚本、站点图标位、二维码等（实测相册站一页会混进十几张）
        JUNK_MEDIA = re.compile(
            r'googletagmanager\.com|google-analytics\.com|googlesyndication\.com|doubleclick\.net'
            r'|/gtag/|/images/sites/|/images/empty|favicon|/qrcode', re.IGNORECASE)

        def try_add(img_url):
            if not img_url or img_url.startswith('data:') or img_url.startswith('about:') or img_url == 'blank':
                return
            # blob:/mediasource: 是浏览器内部句柄，HTTP 拿不到（视频页常混进来，下载必然失败）
            if img_url.lower().startswith(('blob:', 'mediasource:')):
                return
            # 站点自身的资源/统计类 URL（不是正文图片），提取阶段就排掉，省得白跑下载
            if JUNK_MEDIA.search(img_url):
                return
            # 过滤模板残留（如 {{src}}、{src}）
            if '{{' in img_url or '}}' in img_url or '{' in img_url or '}' in img_url:
                return
            full_url = urllib.parse.urljoin(url, img_url)
            url_lower = full_url.lower()
            # 智能过滤：只过滤明确的无关图片目录
            if smart_filter:
                for skip_dir in SKIP_DIRS:
                    if skip_dir in url_lower:
                        return
            # HLS/DASH 播放列表：既不是图片也不是能直接下的文件，单独收集后走 _download_hls
            _path = url_lower.split('?')[0].split('#')[0]
            if _path.endswith(('.m3u8', '.mpd')):
                if full_url not in streams:
                    streams.append(full_url)
                return
            # SVG通常是图标，过滤掉
            if url_lower.endswith('.svg'):
                return
            # 只认为常见的图片格式是图片，根据下载视频开关决定是否提取视频
            IMAGE_EXTS = ['.jpg', '.jpeg', '.png', '.webp', '.gif', '.bmp', '.avif', '.tiff', '.tif', '.ico']
            VIDEO_EXTS = ['.mp4', '.avi', '.mkv', '.flv', '.wmv', '.mov', '.rmvb', '.rm', '.3gp', '.ts', '.m4v']
            download_video = self.download_video_var.get()
            # 如果URL以图片扩展名结尾，认为是图片
            if any(url_lower.endswith(ext) for ext in IMAGE_EXTS):
                img_urls.add(full_url)
            # 如果URL以视频扩展名结尾，根据下载视频开关决定是否提取
            elif any(url_lower.endswith(ext) for ext in VIDEO_EXTS):
                if download_video:
                    img_urls.add(full_url)
                else:
                    return
            # 如果URL没有明确的扩展名，但是在img标签中，且不是html/php等，也认为是图片
            elif not any(url_lower.endswith(ext) for ext in ['.html', '.htm', '.php', '.asp', '.jsp', '.aspx', '.css', '.js']):
                # 带查询串/子路径的静态资源也要排掉（core-state.js?v=… / beacon.min.js/v31ed… 实测会被误当图片）
                _res_path = url_lower.split('?')[0].split('#')[0]
                if not re.search(r'\.(?:js|css|json|xml|map|woff2?|ttf|otf|eot)(?:/|$)', _res_path):
                    img_urls.add(full_url)

        # 页面里的 m3u8 / mpd（含内联 script 里的播放器配置，如 new VideoPlayer(..., src:'xxx.m3u8')）
        if html:
            try:
                for _m in re.findall(r'''["'\s(]([^"'\s<>\\()]+?\.(?:m3u8|mpd)(?:\?[^"'\s<>\\]*)?)''',
                                     html, re.IGNORECASE):
                    try_add(_m)
            except Exception:
                pass

        # ===== v4.0.1：相册内嵌视频（3V）单独补一遍 =====
        # 实测 Vol.10416 是「72P + 3V」，视频直链在
        #   https://img.xchina01.com/photos2/<相册ID>/0001.mp4 .. 0003.mp4
        # 编号从 1 独立起算、位宽跟图一样（4 位）。以前这段逻辑在「站点规则补全」里，
        # 而浏览器模式在下面 `if direct:` 就直接 return 了 —— 于是 CDP 模式永远补不到视频，
        # 一本 3V 的相册只落 1 个（还是某张 .jpg 实际返回 mp4 才被认出来的）。
        def _add_site_videos():
            if _site_rules is None or not html:
                return 0
            try:
                if not _site_rules.site_of(url):
                    return 0
                info = _site_rules.album_info(html, url)
                vids = _site_rules.inline_videos(html)
                if not vids and info.get('videos'):
                    _alb = info.get('album') or ''
                    if _alb:
                        _dir = info.get('dir') or 'photos2'
                        _w = max(1, int(info.get('width') or 4))
                        vids = ['https://img.xchina01.com/%s/%s/%0*d.mp4' % (_dir, _alb, _w, j)
                                for j in range(1, min(int(info['videos']),
                                                      getattr(_site_rules, 'MAX_VIDEOS', 20)) + 1)]
                if not vids:
                    return 0
                _want_v = False
                try:
                    _want_v = bool(self.download_video_var.get())
                except Exception:
                    _want_v = False
                if not _want_v:
                    self._log('相册视频: 本条有 %d 个视频（%s…），但「下载视频」未勾选 → 只抓图'
                              % (len(vids), vids[0][-40:]))
                    return 0
                _before = len(img_urls)
                for v in vids:
                    try_add(v)
                self._log('相册视频: 检测到 %d 个，加入下载队列（新增 %d）'
                          % (len(vids), len(img_urls) - _before))
                return len(vids)
            except Exception as _ve:
                self._log('相册视频补全失败（忽略）: %s' % str(_ve)[:90])
                return 0

        # ===== CDP直读原图优先：浏览器模式下已从渲染页面拿到原图列表（srcset最大+去缩略图后缀）=====
        direct = getattr(self, '_cdp_direct_urls', None)
        if direct:
            for u in direct:
                try_add(u)
            self._cdp_direct_urls = []  # 用完即清，避免污染后续页
            _add_site_videos()          # v4.0.1：CDP 模式同样要补视频，不能在这里就把视频落下
            self._log('图片提取: 使用CDP直读原图，共 %d 张（渲染页面直读，非HTML猜解）' % len(img_urls))
            return list(img_urls)

        # 从 img 标签提取
        try:
            imgs = page.css('img')
            for img in imgs:
                for attr in ['src', 'data-src', 'data-original', 'data-lazy-src', 'data-bg', 'data-lazy', 'data-actual',
                             'data-url', 'data-image', 'data-photo', 'data-img', 'data-pic', 'data-file', 'data-origin',
                             'data-real', 'data-source', 'data-href', 'data-link', 'data-thumb', 'data-preview',
                             'data-large', 'data-big', 'data-full', 'data-origin-src', 'data-original-src']:
                    val = img.attrib.get(attr, '')
                    if val:
                        try_add(val)
        except Exception:
            pass

        # 正则兜底
        try:
            patterns = [
                r'["\']((?:https?:)?//[^"\']+\.(?:jpg|jpeg|png|webp|gif|avif)(?:\?[^"\']*)?)["\']',
                r'(?:src|data-src|data-original)\s*=\s*["\']([^"\']+)["\']',
            ]
            for pattern in patterns:
                for m in re.findall(pattern, html, re.IGNORECASE):
                    if isinstance(m, tuple):
                        m = m[0]
                    try_add(m)
        except Exception:
            pass

        # ===== 站点专属补全（site_rules.py）=====
        # 有的站详情页只渲染前 N 张（xchina01 固定 24 张），剩下的张数只给个「66P」徽标，
        # 原图也不在 HTML 里，只能按 /<album>/0001_600x0.webp → /<album>/0001.jpg 推导。
        # 这里补出来的地址仍然走 try_add() 的同一套过滤（扩展名/垃圾源/视频开关）。
        if _site_rules is not None and html:
            try:
                if _site_rules.site_of(url):
                    _want_v = True
                    try:
                        _want_v = bool(self.download_video_var.get())
                    except Exception:
                        pass
                    _info = _site_rules.album_info(html, url)
                    _site_name = _site_rules.site_of(url)
                    # 下面这段「剔除相关推荐/头像/已被原图覆盖的预览」是 xchina 专属判据
                    # （upload.xchina01.com、/photos2/<hex>/、0001_600x0.webp）。
                    # 其它站点套进来只会误伤：lesmao 的 1178/T/…_5760_8640.webp 就是全文正片。
                    if _info.get('photos') and _site_name == 'xchina':
                        _before = len(img_urls)
                        for _u in _site_rules.expand_images(html, url, want_video=_want_v):
                            try_add(_site_rules.normalize_asset(_u))
                        _added = len(img_urls) - _before
                        # 清掉「不属于本帖」的图：详情页底部有相关推荐/模特头像，
                        # 它们是别的相册的预览图 + 站点上传目录，抓下来纯属噪音
                        _alb = _info.get('album') or ''
                        if _alb:
                            _lu_pool = {u.lower() for u in img_urls}
                            _drop = []
                            for _u in img_urls:
                                _lu = _u.lower()
                                if 'upload.xchina01.com' in _lu or '/video-posters/' in _lu:
                                    _drop.append(_u)
                                    continue
                                # 站点有 photos 与 photos2 两套目录，前缀要一起吃掉，
                                # 否则 photos2 的图会被当成「别人的相册」全数剔除
                                _m = re.search(r'/(photos2?)/([0-9a-f]{6,})/', _lu)
                                if _m and _m.group(2) != _alb:
                                    _drop.append(_u)
                                    continue
                                # 同相册的预览图（0001_600x0.webp）已经被推导出的原图覆盖，
                                # 留着只会让下载器多跑一轮「预览→原图」的候选回退
                                _pm = re.match(r'^(.*)_\d{2,5}x\d{1,5}\.(?:webp|jpe?g|png|avif)$', _lu)
                                if _pm and (_pm.group(1) + '.jpg') in _lu_pool:
                                    _drop.append(_u)
                            for _u in _drop:
                                img_urls.discard(_u)
                            if _drop:
                                self._log('站点规则[xchina]: 剔除相关推荐/头像/已被原图覆盖的预览 %d 条'
                                          % len(_drop))
                        self._log('站点规则[%s]: 相册 %s 共 %sP%s（编号 %s 位），'
                                  '页面只给了一部分，按命名规律补出 %d 个直链，最终 %d 张'
                                  % ('xchina', _info.get('album') or '?', _info.get('photos'),
                                     ('+%sV' % _info.get('videos')) if _info.get('videos') else '',
                                     _info.get('width') or '?', _added, len(img_urls)))
            except Exception as _sre:
                self._log('站点规则补全失败（忽略，按页面结果继续）: %s' % str(_sre)[:100])

        # ===== v3.1.52：缩略图地址统一折算成原图直链，并去重 =====
        # 页面里同一张图常有两种地址（0020_600x0.webp 和 0020.jpg），不归一化就会把
        # 同一张图下两遍（日志里 66P 的相册出现 97 个待下地址就是这个原因）；
        # 推不出原图的缩略图（upload.xchina*/media/*）直接丢弃 —— 用户不要小图。
        try:
            _want_orig_n = True
            try:
                _want_orig_n = bool(self.orig_img_var.get())
            except Exception:
                pass
            _norm, _seen_n, _prev_drop = [], set(), 0
            for _u in img_urls:
                _v = _u
                if _want_orig_n and is_preview_url(_u):
                    _c = orig_only_candidates(_u)
                    if not _c:
                        _prev_drop += 1
                        continue
                    _v = _c[0]
                if _v in _seen_n:
                    continue
                _seen_n.add(_v)
                _norm.append(_v)
            _folded = len(img_urls) - len(_norm) - _prev_drop
            if _folded > 0 or _prev_drop > 0:
                self._log('原图归一: %d → %d 张（缩略图折算后重复 %d，推不出原图丢弃 %d）'
                          % (len(img_urls), len(_norm), max(0, _folded), _prev_drop))
            img_urls = _norm
        except Exception as _ne:
            self._log('原图归一出错（忽略，按原列表继续）: %s' % str(_ne)[:80])

        # ===== 站点专属「正文图圈定」（v4.1.2 lesmao）=====
        # lesmao 帖子页除正文 10 张，还有站标 /logo.png 和列表封面
        #   img.leisimao.me/500/H/<系列>/<套号>.webp（1178/T 才是正文），
        # 通用提取会把它们一并收进来（10 张被数成 12 张），封面还白占下载线程。
        try:
            if _site_rules is not None and _site_rules.site_of(url) == 'lesmao':
                _ls_imgs = _site_rules.strict_images(html, url)
                if _ls_imgs:
                    _before_ls = len(img_urls)
                    img_urls = set(_ls_imgs)
                    self._log('站点规则[lesmao]: 按正文图区圈定 %d 张（剔除站标/封面 %d 条）'
                              % (len(img_urls), max(0, _before_ls - len(img_urls))))
                _ls_info = _site_rules.album_info(html, url)
                if _ls_info.get('photos'):
                    self._log('站点规则[lesmao]: 页面声明共 %sP，免费可看 %sP（其余要赞助会员）'
                              % (_ls_info.get('photos'), _ls_info.get('free') or '?'))
                if not getattr(self, '_ls_size_hint', False):
                    self._ls_size_hint = True
                    try:
                        _ms = int(self.min_size_var.get() or 0)
                    except Exception:
                        _ms = 0
                    if _ms > 0:
                        self._log('提示[lesmao]: 本站只发 1200×1800 一档图（单张 70~190KB），'
                                  '没有更大的原图；「最小尺寸 %dKB」会把 70~99KB 的那半筛掉，'
                                  '要收全请把它设成 0' % _ms)
        except Exception as _lse:
            self._log('站点规则[lesmao] 圈定失败（忽略）: %s' % str(_lse)[:90])

        # ===== 站点专属「正文图圈定」（v4.1.3 4khd）=====
        # 4khd 详情页正文（div.entry-content）末尾还塞了 9 张 w1090-h1500-p-k-no-rw
        # 的「相关推荐」，通用提取会把 18 张数成 27 张、还会把别人的套图下进来。
        # 这里只认带 -001 编号的 i0.wp.com 图。
        try:
            if _site_rules is not None and _site_rules.site_of(url) == '4khd':
                _4k_imgs = _site_rules.strict_images(html, url)
                if _4k_imgs:
                    _before_4k = len(img_urls)
                    img_urls = list(dict.fromkeys(_4k_imgs))
                    self._log('站点规则[4khd]: 按正文图区圈定 %d 张（剔除推荐位/站标 %d 条）'
                              % (len(img_urls), max(0, _before_4k - len(img_urls))))
                _4k_info = _site_rules.album_info(html, url)
                if _4k_info.get('photos'):
                    self._log('站点规则[4khd]: 页面声明 %sP（标题里的 photos 数），本次收 %d 张'
                              % (_4k_info.get('photos'), len(img_urls)))
        except Exception as _4ke:
            self._log('站点规则[4khd] 圈定失败（忽略）: %s' % str(_4ke)[:90])

        # 调试日志：输出提取到的图片数量
        self._log('图片提取: 共提取到 %d 张图片' % len(img_urls))
        if smart_filter:
            self._log('智能过滤: 已开启，过滤目录: %s' % ', '.join(SKIP_DIRS[:5]))
        return list(img_urls)

    def _ensure_site_videos(self, page_html, post_url, save_dir, timeout=15, task_id=None):
        """v4.0.5 视频补齐：视频混在图片队列末尾，一旦前几十张图把 CDN/IP 打到
        临时 404/421，排在最后的视频就拿到「确定性失败」被直接丢弃（实测日志
        [14:27:27] 下载失败[HTTP 404][57/57]: .../00001.mp4）。直连实测该地址
        200/206 video/mp4，所以图片下载完后单独用直连补一次，404 也重试。

        返回补齐的视频个数。已有视频（含被 ftyp 嗅探改名成 img_NNN.mp4 的）会算进去。
        v4.0.7：同步刷新任务列表的「视频进度」列（徽标声明数为分母）。
        """
        try:
            info = _site_rules.album_info(page_html or '', post_url)
        except Exception:
            return 0
        want = int(info.get('videos') or 0)
        if want <= 0:
            if task_id:
                self._update_task(task_id, video_progress='0/0')
            return 0
        if task_id:
            self._update_task(task_id, video_progress='0/%d' % want)
        album = info.get('album') or ''
        if not album:
            return 0
        w = max(1, int(info.get('width') or 5))
        d = info.get('dir') or 'photos'

        # 本地已有视频数：任何 .mp4 都算（含被重命名成 img_NNN.mp4 的伪装视频）
        try:
            have = len([f for f in os.listdir(save_dir) if f.lower().endswith('.mp4')])
        except Exception:
            have = 0
        if have >= want:
            if task_id:
                self._update_task(task_id, video_progress='%d/%d' % (min(have, want), want))
            return 0

        # 候选：页面内嵌直链优先，缺的按命名规律补到 want 个
        cands = []
        try:
            for v in _site_rules.inline_videos(page_html or ''):
                if v not in cands:
                    cands.append(v)
        except Exception:
            pass
        for j in range(1, want + 1):
            u = 'https://img.xchina01.com/%s/%s/%0*d.mp4' % (d, album, w, j)
            if u not in cands:
                cands.append(u)

        self._log('  视频补齐: 徽标 %dV，本地已有 %d 个，候选 %d 条' % (want, have, len(cands)))
        added = 0
        for u in cands:
            if have + added >= want:
                break
            # 直连优先，404/421 也重试（主队列把 404 当确定性失败，这里是补救）
            for attempt in range(1, 4):
                try:
                    resp = http_get(u, headers=IMAGE_HEADERS, timeout=timeout,
                                    referer=post_url, prefer='direct')
                    content = resp.content
                    if resp.status_code in (200, 206) and len(content) >= 12 and content[4:8] == b'ftyp':
                        idx = have + added + 1
                        fp = os.path.join(save_dir, 'video_%02d.mp4' % idx)
                        with open(fp, 'wb') as f:
                            f.write(content)
                        added += 1
                        self._log('  视频补齐成功: %s (%.1f MB)'
                                  % (os.path.basename(fp), len(content)/1048576.0))
                        if task_id:
                            self._update_task(task_id, video_progress='%d/%d'
                                              % (min(have + added, want), want))
                        break
                    self._log('  视频补齐第%d次 %s -> HTTP %s/%d字节'
                              % (attempt, u.split('/')[-1], resp.status_code, len(content)))
                except Exception as e:
                    self._log('  视频补齐第%d次异常: %s' % (attempt, str(e)[:70]))
                if attempt < 3:
                    time.sleep(1.2 * attempt)
        if added:
            self._log('  视频补齐完成: 新增 %d 个视频' % added)
        return added

    def _download_image_list(self, img_urls, save_dir, max_threads, min_size, task_id=None, referer=None,
                             _retry_ignore_min=False):
        """下载图片列表，返回 (成功数, 失败数, 跳过数)；referer 用作防盗链来源页

        _retry_ignore_min：内部用。一套图被「最小KB」整批挡死时，本函数会自动
        以 min_size=0 重跑一遍（只重跑一次，见收尾处）。
        """
        # v4.2.19：两层目录（站名/模特）时给文件名加套图前缀，避免同模特多套图覆盖。
        # 三层及以上的正常结构 → 前缀为空，文件名仍是 img_001.jpg。
        _pfx = ''
        try:
            _pfx = self._dir_name_prefix.get(
                os.path.normcase(os.path.abspath(save_dir)), '') or ''
        except Exception:
            _pfx = ''

        # 统一过滤无效URL（about:blank、模板残留、非图片静态资源等）
        _NON_IMG_EXT = ('.js', '.css', '.html', '.htm', '.php', '.json', '.xml', '.woff', '.woff2', '.ttf', '.ico')
        def _looks_like_img(u):
            if not u or 'about:' in u or '{{' in u or '}}' in u:
                return False
            ul = u.lower().split('?')[0].split('#')[0]
            if ul.endswith(_NON_IMG_EXT):
                return False
            # 站点导航/标签图标等非正文资源
            for junk in ('/images/sites/', '/images/user-tags/', '/images/empty.png', '/static/image/'):
                if junk in ul:
                    return False
            # 暴力正则误抓的 JS 代码片段（含 %60、路径里有多个=）
            if '%60' in u or u.count('=') > 2:
                return False
            return True
        img_urls = [u for u in img_urls if _looks_like_img(u)]

        # ===== v4.2.4：种子/附件（.torrent）单独落盘 =====
        # e-hentai 的种子会混在图片列表里返回（`ehtracker.org/get/.../xxx.torrent`），
        # 但图片通道会按「不是图片 / 过小」把它删掉，所以这里先摘出来直接写文件。
        _att_urls = [u for u in img_urls
                     if u.lower().split('?')[0].split('#')[0].endswith(('.torrent',))]
        if _att_urls:
            img_urls = [u for u in img_urls if u not in _att_urls]
            try:
                os.makedirs(save_dir, exist_ok=True)
            except Exception:
                pass
            for _au in _att_urls:
                try:
                    _resp = http_get(_au, headers=BROWSER_HEADERS, timeout=30,
                                     referer=referer or '', prefer='system')
                    _fn = _au.split('?')[0].rsplit('/', 1)[-1] or 'gallery.torrent'
                    _fp = os.path.join(save_dir, _fn)
                    with open(_fp, 'wb') as _f:
                        _f.write(_resp.content)
                    self._log('种子: 已保存 %s（%d 字节）' % (_fn, len(_resp.content)))
                except Exception as _ae:
                    self._log('种子: 下载失败 %s → %s' % (_au[:70], str(_ae)[:70]))
        # ===== v3.1.43：URL 级黑名单 —— 在发请求之前就移除，这些图不会再消耗流量 =====
        pre_skipped = 0
        try:
            _bl_keys = self._bl_url_keys()
            if _bl_keys:
                _kept, _hit = [], 0
                for u in img_urls:
                    if self._bl_norm_url(u) in _bl_keys:
                        _hit += 1
                        self._log('跳过[黑名单地址·未下载]: %s' % u[:110])
                    else:
                        _kept.append(u)
                if _hit:
                    self._log('黑名单地址命中 %d 张，已从下载队列移除' % _hit)
                img_urls = _kept
                pre_skipped = _hit
        except Exception as e:
            self._log('URL 黑名单预过滤出错（忽略）: %s' % e)
        # 下载前 AI 预筛（可选）：只对规则拿不准的 URL 调模型，拿得准的不消耗算力
        if getattr(self, 'ai_prescreen_var', None) is not None and self.ai_prescreen_var.get():
            if self.ai_ok or (self.ai_proc and self.ai_proc.poll() is None):
                try:
                    img_urls = self._ai_prescreen_urls(img_urls)
                except Exception as e:
                    self._log('下载前AI预筛出错（忽略，继续下载）: %s' % e)
            else:
                self._log('下载前AI预筛: AI服务未运行，跳过预筛')
        import requests
        from concurrent.futures import ThreadPoolExecutor, as_completed

        self._log('开始下载: 共 %d 张图片，最小尺寸: %d KB，线程数: %d' % (len(img_urls), min_size, max_threads))
        os.makedirs(save_dir, exist_ok=True)
        success = 0
        fail = 0
        # pre_skipped 不并进 skipped：进度条分母是过滤后的 len(img_urls)，
        # 并进去会让「已处理数」超过总数；只在收尾统计里补上。
        skipped = 0
        total_bytes = 0
        orig_ok = 0          # 换成原图的张数
        orig_skip = 0        # 原图推不出/拿不到 → 直接放弃的缩略图张数（v3.1.52）
        _prev_samples = []   # 跳过缩略图的样例地址（只打前几条，避免刷屏）
        # v4.2.15：专门统计「因为小于最小KB被扔掉」的张数。
        # 这是「套图标着 47P 却只落 1 张」的头号原因 —— 站点的正片本来就 30~90KB，
        # 用户把最小尺寸填了 100，等于把正片全过滤了。收尾必须明确提示，不能静默。
        small_skip = [0]
        start_time = time.time()

        def _cdp_fallback(url, idx):
            """HTTP 通道彻底失败时的浏览器通道兜底（带代理/登录态）。

            ⚠️ v3.1.35 修：原先这里只要文件落盘就算成功，**完全没做 min_size 判定**，
            于是「最小图 200KB」对浏览器通道下载的小图/0 字节文件失效——
            实测在 F:\\e\\xchina.co 里留下 11 个一模一样的 29KB 占位横幅 + 2 个 0 字节文件。
            现在下载后一律复核：小于下限、非图片、0 字节 → 删掉并返回 None（计入跳过）。
            """
            fp = None
            try:
                os.makedirs(save_dir, exist_ok=True)
                _u = url.lower()
                _ext = '.jpg'
                # v3.1.38：原来只认图片扩展名，视频一律存成 .jpg —— 补齐视频格式
                for e in ['.jpg', '.jpeg', '.png', '.webp', '.gif', '.avif',
                          '.mp4', '.m4v', '.mov', '.webm', '.mkv', '.avi', '.flv', '.ts']:
                    if e in _u:
                        _ext = e
                        break
                fp = os.path.join(save_dir, '%simg_%03d%s' % (_pfx, idx + 1, _ext))
                if not self._cdp_download_image(url, fp) or not os.path.exists(fp):
                    return None
                n = os.path.getsize(fp)
                if n < 1024:
                    # 0 字节 / 残缺文件：直接清掉
                    try:
                        os.remove(fp)
                    except Exception:
                        pass
                    self._log('跳过[浏览器通道 空文件 %dB][%d/%d]: %s'
                              % (n, success + fail + skipped + 1, len(img_urls), url[:80]))
                    return ''
                _fb_min = min_size
                if _fb_min > 0 and n < _fb_min * 1024:
                    try:
                        os.remove(fp)
                    except Exception:
                        pass
                    small_skip[0] += 1
                    self._log('跳过[浏览器通道 过小 %.1fKB < %dKB][%d/%d]: %s'
                              % (n / 1024.0, _fb_min, success + fail + skipped + 1,
                                 len(img_urls), url[:80]))
                    return ''
                with open(fp, 'rb') as f:
                    head = f.read(4096)
                if not looks_like_media(head):
                    try:
                        os.remove(fp)
                    except Exception:
                        pass
                    self._log('跳过[浏览器通道 非图片][%d/%d]: %s'
                              % (success + fail + skipped + 1, len(img_urls), url[:80]))
                    return ''
                # v3.1.38：伪装视频嗅探 —— 浏览器通道原先缺这步，MP4 被存成 .jpg
                try:
                    with open(fp, 'rb') as f:
                        h12 = f.read(12)
                    if len(h12) >= 12 and h12[4:8] == b'ftyp':
                        mp4_path = fp.rsplit('.', 1)[0] + '.mp4'
                        if os.path.abspath(mp4_path) != os.path.abspath(fp):
                            os.rename(fp, mp4_path)
                            fp = mp4_path
                            self._log('  浏览器通道: 检测到伪装视频(ftyp)，已改名 %s'
                                      % os.path.basename(mp4_path))
                except Exception:
                    pass
                # v3.1.39：按内容哈希去重 —— 浏览器通道的文件已落盘，判重后删掉
                try:
                    import hashlib as _hl2
                    _h = _hl2.md5(open(fp, 'rb').read()).hexdigest()
                    # 黑名单优先
                    if self._bl_blocked(_h):
                        os.remove(fp)
                        self._log('跳过[黑名单 %s][%d/%d]: %s'
                                  % (_h[:8], success + fail + skipped + 1,
                                     len(img_urls), os.path.basename(fp)))
                        return ''
                    _old = self._dup_exists(save_dir, _h, os.path.getsize(fp))
                    if _old:
                        os.remove(fp)
                        self._log('跳过[浏览器通道 重复内容 %s][%d/%d]: %s ← 已存在于 %s'
                                  % (_h[:8], success + fail + skipped + 1, len(img_urls),
                                     os.path.basename(fp), _old))
                        return ''
                    self._dup_record(save_dir, _h, fp, os.path.getsize(fp),
                                     url=url, raw_digest=_h)
                except Exception:
                    pass
                return fp
            except Exception:
                if fp and os.path.exists(fp):
                    try:
                        if os.path.getsize(fp) < 1024:
                            os.remove(fp)
                    except Exception:
                        pass
                return None

        def download_one(idx, img_url):
            nonlocal success, fail, skipped, total_bytes, orig_ok, orig_skip
            if self.stop_flag.is_set():
                return
            # 保存原始URL
            original_url = img_url
            # 尝试将缩略图URL转换为原图URL
            img_url_lower = img_url.lower()
            thumb_patterns = [
                ('_thumb.', '.'),
                ('_small.', '.'),
                ('_middle.', '.'),
                ('_mini.', '.'),
                ('/thumb/', '/i/'),
                ('/small/', '/i/'),
                ('/middle/', '/i/'),
                ('!thumb', ''),
                ('!small', ''),
                ('!middle', ''),
            ]
            for pattern, replacement in thumb_patterns:
                if pattern in img_url_lower:
                    img_url = img_url_lower.replace(pattern, replacement)
                    break
            # xchina 站：真实文件在图片 CDN，页面里写的 xchina.co 路径是错的
            # （旧版 CDN img.xchina.io 仍在服务，新版主用 img.xchina01.com，统一归一到后者）
            if img_url.startswith('https://xchina.co/') and (
                    re.search(r'/photos2?/', img_url) or '.mp4' in img_url):
                img_url = 'https://img.xchina01.com/' + img_url[len('https://xchina.co/'):]
            if _site_rules is not None and img_url.startswith(('http://', 'https://')):
                try:
                    img_url = _site_rules.normalize_asset(img_url)
                except Exception:
                    pass
            # ===== v3.1.52：只存原图，预览/缩略图一律不下 =====
            # 之前（v3.1.51）原图拿不到时会「回退预览图」，结果一帖 90 张里有 50 多张
            # 是 20~40KB 的 _600x0.webp / upload/media 缩略图 —— 用户口径是「那么小留着干嘛」。
            # 现在：预览地址只当线索，用它推原图；推不出原图或原图取不到 → 直接跳过这张。
            try:
                want_orig = bool(self.orig_img_var.get())
            except Exception:
                want_orig = True
            preview_url = img_url
            _was_preview = is_preview_url(img_url)
            if _was_preview and want_orig:
                candidates = orig_only_candidates(img_url)   # 只有原图，没有预览兜底
            elif want_orig:
                candidates = orig_url_candidates(img_url)
            else:
                candidates = [img_url]
            if not candidates:
                skipped += 1
                orig_skip += 1
                if len(_prev_samples) < 3:
                    _prev_samples.append(img_url[:90])
                if task_id:
                    self._update_task(task_id, progress='%d/%d'
                                      % (success + fail + skipped, len(img_urls)))
                return
            had_origs = len(candidates) > 1 or (_was_preview and candidates[0] != preview_url)
            cand_idx = 0
            img_url = candidates[0]        # 从原图候选开始试
            # 重试机制：每个候选最多重试3次；候选用完就跳过这张（不再回退预览）
            max_retries = 3
            retry = 0
            while retry < max_retries:
                try:
                    # 去掉stream=True，直接用resp.content
                    # 走统一通道：直连优先（忽略注册表里的失效代理）+ 图片专用请求头
                    resp = http_get(img_url, headers=IMAGE_HEADERS, timeout=30, referer=referer,
                                    pool_first=False)   # v3.1.51：图片 CDN 直连优先（走机场出口会 421）
                    content = resp.content
                    # 状态码 / 文件头 / 尺寸 三道检查
                    # ⚠ 猜错原图地址时 CDN 会回 200 + 一段 HTML（实测 xchina 就是这样），只看状态码会把网页存成图片
                    _cur_min = min_size
                    if resp.status_code != 200:
                        code = resp.status_code
                        reason = 'HTTP %d' % code
                        # 404/403 这种"明确的否定"直接换候选；5xx/429/421 才值得重试
                        # 421 = Misdirected Request：CDN 拒这条出口（实测机场节点必 421、直连 200）。
                        # v3.1.53：421/403 归为「确定性拒绝」，重试同一条出口毫无意义，
                        # 只会让服务端把 IP 记更死 —— 直接换候选/放弃。
                        transient = (code >= 500 or code in (408, 425, 429))
                    elif not looks_like_media(content):
                        reason = '非图片内容(可能是HTML)'
                        transient = False
                    elif _cur_min > 0 and len(content) < _cur_min * 1024:
                        reason = '过小 %.1fKB' % (len(content) / 1024)
                        transient = True   # 可能只是没下完，值得重试
                    else:
                        reason = ''
                        transient = False
                    if reason:
                        # 同一个候选先重试（可能是下载不完整/服务端抖动）
                        if transient and retry < max_retries - 1:
                            retry += 1
                            # v3.1.53：指数退避（1.2s → 2.4s），别用固定 1 秒猛砸
                            time.sleep(min(1.2 * (2 ** (retry - 1)), 6.0))
                            continue
                        # 原图都小于下限 → 换成更小的预览图没有意义，直接跳过这张
                        if reason.startswith('过小'):
                            skipped += 1
                            small_skip[0] += 1
                            self._log('跳过[过小 %.1fKB < %dKB][%d/%d]: %s' % (len(content)/1024, _cur_min, success + fail + skipped, len(img_urls), img_url[:80]))
                            # 更新任务进度（跳过的也算处理过）
                            if task_id:
                                self._update_task(task_id, progress='%d/%d' % (success + fail + skipped, len(img_urls)))
                            return
                        # 还有原图候选 → 换下一个（**不再回退预览图**，v3.1.52）
                        nxt = cand_idx + 1
                        if nxt < len(candidates):
                            self._log('原图候选不可用(%s)，换下一个原图地址: %s'
                                      % (reason, candidates[nxt][:90]))
                            cand_idx = nxt
                            img_url = candidates[nxt]
                            retry = 0
                            continue
                        # 候选全试完 → 浏览器通道兜底（原图地址常需登录态/防盗链，HTTP 通道会 403）
                        fp = _cdp_fallback(img_url, idx)
                        if fp:
                            success += 1
                            total_bytes += os.path.getsize(fp)
                            self._log('浏览器通道下载成功[%d/%d]: %s' % (success + fail + skipped, len(img_urls), img_url[:80]))
                            if task_id:
                                self._update_task(task_id, progress='%d/%d' % (success + fail + skipped, len(img_urls)))
                            return
                        if fp == '':
                            # 被最小尺寸/格式判定拦下（已删文件），计入「跳过」而非「失败」
                            skipped += 1
                            if task_id:
                                self._update_task(task_id, progress='%d/%d' % (success + fail + skipped, len(img_urls)))
                            return
                        fail += 1
                        if _was_preview:
                            # 本来就是页面给的缩略图、原图又拿不到 → 不拿小图凑数（v3.1.52）
                            orig_skip += 1
                            if len(_prev_samples) < 3:
                                _prev_samples.append(preview_url[:90])
                            self._log('跳过[原图取不到 %s，不存缩略图][%d/%d]: %s'
                                      % (reason, success + fail + skipped,
                                         len(img_urls), preview_url[:80]))
                        else:
                            self._log('下载失败[%s][%d/%d]: %s' % (reason, success + fail + skipped, len(img_urls), img_url[:80]))
                        if task_id:
                            self._update_task(task_id, progress='%d/%d' % (success + fail + skipped, len(img_urls)))
                        return
                    # 取到可用内容：统计原图替换情况（预测的缩略图 → 实下的原图）
                    if had_origs and img_url != preview_url:
                        orig_ok += 1
                    # 确定扩展名
                    ext = '.jpg'
                    url_lower = img_url.lower()
                    for e in ['.jpg', '.jpeg', '.png', '.webp', '.gif', '.avif',
                              '.mp4', '.m4v', '.mov', '.webm', '.mkv']:
                        if e in url_lower:
                            ext = e
                            break
                    # ===== v3.1.43：黑名单永远生效（与「相同内容只留一份」开关无关）=====
                    # 之前黑名单判断被套在 dedup 开关里，用户没勾去重时黑名单等于失效。
                    import hashlib
                    digest = hashlib.md5(content).hexdigest()
                    dedup_on = bool(getattr(self, 'dedup_var', None) and self.dedup_var.get())
                    # 黑名单优先级最高：用户明确不要的内容
                    if self._bl_blocked(digest):
                        skipped += 1
                        self._log('跳过[黑名单 %s][%d/%d]: %s'
                                  % (digest[:8], success + fail + skipped,
                                     len(img_urls), os.path.basename(img_url)))
                        if task_id:
                            self._update_task(task_id, progress='%d/%d' % (success + fail + skipped, len(img_urls)))
                        return
                    if dedup_on:
                        old = self._dup_exists(save_dir, digest, len(content))
                        if old:
                            skipped += 1
                            self._log('跳过[重复内容 %s][%d/%d]: %s ← 已存在于 %s'
                                      % (digest[:8], success + fail + skipped, len(img_urls),
                                         os.path.basename(img_url), old))
                            if task_id:
                                self._update_task(task_id, progress='%d/%d' % (success + fail + skipped, len(img_urls)))
                            return
                    filename = '%simg_%03d%s' % (_pfx, idx + 1, ext)
                    filepath = os.path.join(save_dir, filename)
                    # 确保保存目录存在
                    os.makedirs(save_dir, exist_ok=True)
                    with open(filepath, 'wb') as f:
                        f.write(content)
                    # ===== 伪装嗅探：MP4 视频常被改名为 .jpg，读文件头 ftyp 自动改名 =====
                    try:
                        with open(filepath, 'rb') as f:
                            head = f.read(12)
                        if len(head) >= 12 and head[4:8] == b'ftyp':
                            mp4_path = filepath.rsplit('.', 1)[0] + '.mp4'
                            os.rename(filepath, mp4_path)
                            filepath = mp4_path
                            self._log('检测到伪装视频（ftyp），已重命名: %s' % os.path.basename(mp4_path))
                    except Exception:
                        pass
                    # ===== 格式转换：WEBP/AVIF -> JPG（可选，品质可调）=====
                    try:
                        cw = getattr(self, 'convert_webp_var', None) and self.convert_webp_var.get()
                        ca = getattr(self, 'convert_avif_var', None) and self.convert_avif_var.get()
                        if (cw and ext == '.webp') or (ca and ext == '.avif'):
                            from PIL import Image
                            import io as _io
                            im = Image.open(_io.BytesIO(content)).convert('RGB')
                            q = 90
                            try:
                                q = int(self.jpg_quality_var.get())
                            except Exception:
                                pass
                            q = max(1, min(100, q))
                            new_filepath = filepath.rsplit('.', 1)[0] + '.jpg'
                            im.save(new_filepath, 'JPEG', quality=q)
                            if new_filepath != filepath:
                                os.remove(filepath)
                                filepath = new_filepath
                    except Exception:
                        pass  # 转失败就保留原文件
                    # v3.1.39：登记哈希（转格式后按最终文件内容算，保证后续能正确判重）
                    # v3.1.43：同时登记「最终文件md5 → 原始content md5 + 来源URL」，
                    #          拖黑名单时靠它反查，才能做到「下次同一个地址根本不下载」
                    if digest:
                        try:
                            import hashlib as _hl
                            with open(filepath, 'rb') as _f:
                                _d = _hl.md5(_f.read()).hexdigest()
                            self._dup_record(save_dir, _d, filepath, os.path.getsize(filepath),
                                             url=img_url, raw_digest=digest)
                        except Exception:
                            pass
                    success += 1
                    total_bytes += len(content)
                    # 更新任务进度
                    if task_id:
                        elapsed = max(time.time() - start_time, 0.1)
                        speed = (total_bytes / 1024) / elapsed
                        self._update_task(task_id, progress='%d/%d' % (success + fail + skipped, len(img_urls)),
                                         speed='%.0f KB/s' % speed)
                    return  # 下载成功，退出重试循环
                except Exception as e:
                    if retry < max_retries - 1:
                        # 重试前退避（v3.1.53：1.2s → 2.4s，不再固定 1 秒猛砸）
                        retry += 1
                        time.sleep(min(1.2 * (2 ** (retry - 1)), 6.0))
                        continue
                    # 网络层异常：先换下一个原图候选，候选试完再走浏览器通道
                    nxt = cand_idx + 1
                    if nxt < len(candidates):
                        self._log('原图请求异常(%s)，换下一个原图地址: %s'
                                  % (str(e)[:60], candidates[nxt][:90]))
                        cand_idx = nxt
                        img_url = candidates[nxt]
                        retry = 0
                        continue
                    # 最后一次重试还是失败：尝试走浏览器通道（带代理/登录态）
                    fp = _cdp_fallback(img_url, idx)
                    if fp:
                        success += 1
                        total_bytes += os.path.getsize(fp)
                        self._log('浏览器通道下载成功[%d/%d]: %s' % (success + fail + skipped, len(img_urls), img_url[:80]))
                        if task_id:
                            self._update_task(task_id, progress='%d/%d' % (success + fail + skipped, len(img_urls)))
                        return
                    fail += 1
                    self._log('下载失败[%d/%d] (重试%d次): %s - %s' % (success + fail + skipped, len(img_urls), max_retries, img_url[:100], str(e)[:150]))
                    # 更新任务进度
                    if task_id:
                        self._update_task(task_id, progress='%d/%d' % (success + fail + skipped, len(img_urls)))
                    return

        with ThreadPoolExecutor(max_workers=max_threads) as executor:
            futures = []
            for idx, img_url in enumerate(img_urls):
                futures.append(executor.submit(download_one, idx, img_url))
            for future in as_completed(futures):
                if self.stop_flag.is_set():
                    self._log('用户停止下载，取消剩余 %d 个任务' % sum(1 for f in futures if not f.done()))
                    for f in futures:
                        f.cancel()
                    break
                try:
                    future.result()
                except Exception as e:
                    fail += 1
                    self._log('任务异常: %s' % str(e)[:100])

        # v3.1.52：只存原图，缩略图一律不留 —— 把「因原图取不到而放弃的缩略图」讲清楚
        if orig_ok or orig_skip:
            self._log('原图替换: %d 张已将页面缩略图换成原图%s' % (
                orig_ok,
                ('；%d 张原图推不出/取不到，已跳过（不存缩略图）' % orig_skip) if orig_skip else ''))
            for _s in _prev_samples:
                self._log('  跳过样例: %s' % _s)
        # v3.1.51：把出口池的熔断说明补进日志（_pool_get 里拿不到 self）
        try:
            for _note in _drain_pool_notes():
                self._log('出口池: %s' % _note)
        except Exception:
            pass
        self._log('下载完成: 成功 %d, 失败 %d, 跳过 %d（其中黑名单地址预跳过 %d）, 总计 %d'
                  % (success, fail, skipped + pre_skipped, pre_skipped,
                     len(img_urls) + pre_skipped))
        # v4.2.15：把「最小尺寸吃掉多少张」单独说清楚。
        # 套图目录名写着 [47P]，里面只剩 img_039.jpg 一张 —— 就是这个阈值干的：
        # 站点正片常常 30~90KB，最小尺寸填 100 等于把正片当广告图全滤掉。
        # 以前只有一行行「跳过[过小 …]」刷过去，用户根本看不出是自己设的阈值。
        if small_skip[0] > 0:
            _total = len(img_urls)
            _pct = (small_skip[0] * 100.0 / _total) if _total else 0
            self._log('⚠ 其中 %d 张（占 %.0f%%）是被「最小图 %d KB」扔掉的，不是站点没有图。'
                      % (small_skip[0], _pct, min_size))
            if _pct >= 30:
                self._log('   这套图很可能本来就偏小（正片 30~90KB 很常见）。'
                          '要全收就把「最小KB」改成 0 再重抓这一套；'
                          '目录里已有的不会重下，只补缺的。')

        # v4.2.15：整批被阈值挡死 → 本套自动忽略阈值重下一遍（只重跑一次）。
        # 理由：一套 69 张全被判「过小」时，用户看到的是空目录 / 1 张图，
        # 这是最刺眼的「抓不全」。这时用户设的 100KB 显然是在过滤广告图，
        # 不是想把这套正片整批扔掉。宁可多落几张广告图，也不能让整帖空着。
        if (not _retry_ignore_min) and min_size > 0 and success == 0 \
                and small_skip[0] >= 3 and small_skip[0] * 2 >= len(img_urls):
            self._log('⚠ 本套 %d 张全部被「最小图 %dKB」挡住 → 自动忽略该阈值重下一遍'
                      '（只有这一次，不再套用你的过滤设置）' % (len(img_urls), min_size))
            try:
                return self._download_image_list(img_urls, save_dir, max_threads, 0,
                                                 task_id=task_id, referer=referer,
                                                 _retry_ignore_min=True)
            except Exception as _re:
                self._log('   忽略阈值重下失败（保留本轮结果）: %s' % str(_re)[:100])
        return success, fail, skipped + pre_skipped

    def _cdp_scroll_sweep(self, send_cdp, direct_js, seen, sink, rounds=6,
                          pause=1.2):
        """翻页链接也找不到时，最后扫几轮「滚动到底」——应对无限滚动/懒加载型站点。

        很多站点没有 /N.html 也没有「下一页」链接，图片是滚动到底才加载的。
        这里重复「滚到底 → 重新提取图片」，把新出现的地址并进 sink。
        返回本轮新增总数。
        """
        total = 0
        for r in range(rounds):
            try:
                send_cdp(240 + r, 'Runtime.evaluate', {
                    'expression': 'window.scrollTo(0,document.body.scrollHeight)', 'returnByValue': True})
            except Exception:
                break
            time.sleep(pause)
            try:
                dr = send_cdp(255 + r, 'Runtime.evaluate',
                              {'expression': direct_js, 'returnByValue': True})
                arr = dr.get('result', {}).get('result', {}).get('value', []) or []
            except Exception:
                continue
            added = 0
            for u in arr:
                if isinstance(u, str) and u not in seen:
                    seen.add(u)
                    sink.append(u)
                    added += 1
            total += added
            self._log('  滚动加载第 %d 轮：新增 %d 张' % (r + 1, added))
            if added == 0:
                break
        return total

    def _cdp_next_page_link(self, send_cdp, base, cur_url=''):
        """从已渲染页面里找「下一页」链接（v3.1.32 自适应站内翻页用）。

        优先：文本含「下一 / next」的锚点；
        其次：同目录下形如 <base>N.html 的锚点（取页码最小且 > 当前页的）。
        找不到返回 None —— 调用方据此判定「该站不是 /N.html 分页」。
        """
        import json as _json
        b = _json.dumps(base or '')
        js = (
            "(function(){"
            "var host=location.host, base=%s, out=[];"
            "var as=document.querySelectorAll('a[href]');"
            "for(var i=0;i<as.length;i++){"
            "  var a=as[i], h=a.href||'', t=(a.textContent||'').trim();"
            "  if(!h||h.indexOf('http')!==0||h.indexOf(host)<0) continue;"
            "  var isNext=/下一|_next|\\bnext\\b/i.test(t);"
            "  var hasPage=/[?&](page|p|pg)=/i.test(h);"          # ?page=N / ?p=N / ?pg=N
            "  var nHtml=/\\d+\\.html?$/i.test(h);"                # .../2.html
            "  var sameDir=h.indexOf(base.replace(/\\/$/,''))===0;"
            "  if(isNext||hasPage||nHtml||sameDir) out.push(h);"
            "}"
            "return out.slice(0,60);"
            "})()" % (b,)
        )
        try:
            r = send_cdp(260, 'Runtime.evaluate',
                         {'expression': js, 'returnByValue': True})
            arr = (r.get('result', {}).get('result', {}).get('value') or [])
        except Exception:
            return None
        if not isinstance(arr, list) or not arr:
            return None
        # 双保险：即便浏览器侧 JS 过滤漏了，也只接受「本帖目录内」的链接，
        # 防止回退时跳到别的页面/别的站
        pref = [base, (base or '').rstrip('/')]
        cands = [u for u in arr
                 if isinstance(u, str) and u
                 and u != cur_url
                 and any(u.startswith(p) for p in pref if p)]

        # ① 文本像「下一页」的优先
        for u in cands:
            if re.search(r'下一|next', u, re.I):
                return u
        # ② 同目录数字页：兼容 /2.html 与 ?page=2 两种页码形式，取页码 > 1 的最小值
        best, best_n = None, None
        for u in cands:
            n = None
            m = re.search(r'/(\d+)\.html?$', u, re.I)
            if m:
                try:
                    n = int(m.group(1))
                except Exception:
                    n = None
            if n is None:
                mq = re.search(r'[?&](?:page|p|pg)=(\d+)', u, re.I)
                if mq:
                    try:
                        n = int(mq.group(1))
                    except Exception:
                        n = None
            if n is None or n < 2:
                continue
            if best_n is None or n < best_n:
                best, best_n = u, n
        return best

    def _crawl_single_page(self, url, save_dir, max_threads, timeout, min_size, task_id=None):
        """单页抓取"""
        from urllib.parse import urlparse
        domain = urlparse(url).netloc.replace('www.', '')

        # 2026-12-06：mzitu 没有「单帖 HTML」，单页模式按「第一批列表」处理
        try:
            if _site_rules is not None and _site_rules.site_of(url) == 'mzitu':
                self._log('识别为 mzitu（颜值即正义）→ 单页模式按「第一批列表」抓')
                self._crawl_mzitu(url, save_dir, max_threads, timeout,
                                  self._post_range_values()[1], min_size, single_batch=True)
                return
        except Exception as _mz_e:
            self._log('mzitu 专用通道异常，回退通用流程: %s' % str(_mz_e)[:120])

        # 2026-12-07：亚色图库单页模式 = 只抓第一批列表（或起始网址那一套）
        try:
            if _site_rules is not None and _site_rules.site_of(url) == 'yase':
                self._log('识别为 yase（亚色图库）→ 单页模式')
                self._crawl_yase(url, save_dir, max_threads, timeout,
                                 self._post_range_values()[1], min_size, single_batch=True)
                return
        except Exception as _ys_e:
            self._log('yase 专用通道异常，回退通用流程: %s' % str(_ys_e)[:120])

        # v3.1.50：没有外部任务行时（单帖模式 / 列表识别失败回退 / 详情页转单帖），
        # 自己占一行，否则整个抓取过程任务列表都是空的。
        if task_id is None:
            task_id = self._live_task(url, '抓取中')
        self._tl_task(task_id)

        self.stat_var.set('正在抓取网页...')
        self._log('[1/3] 正在请求网页 (超时%d秒)...' % timeout)
        start_time = time.time()

        try:
            html, page = self._fetch_page(url, timeout)
        except Exception as e:
            self._log('抓取失败: %s' % e)
            import traceback
            self._log('详细错误: %s' % traceback.format_exc())
            self._live_status(status='失败')
            return

        crawl_time = time.time() - start_time
        self._log('抓取完成，耗时: %.2f 秒' % crawl_time)

        # 提取帖子标题，创建保存目录
        title = ''
        try:
            title_elem = page.css('title')
            if title_elem:
                title = title_elem[0].text.strip()
        except Exception:
            pass
        import re
        title = re.sub(r'[\\/:*?\"<>|]', '_', title)
        # 去掉 " - 第 N 页" 后缀，避免多页抓取建不同文件夹
        title = re.sub(r'\s*[-_—]\s*第\s*\d+\s*页\s*$', '', title)
        title = title[:80] if title else 'untitled'

        # v4.0.1：单帖 / 详情页转单帖 / 列表识别失败回退 都会走到这里。
        # 「页面不存在」和「Access denied」这两类页都是 200 + 一堆推荐位缩略图，
        # 照常抓就会建出「页面不存在 - 小黄书 xChina」这种目录并下满 80 张别人的封面。
        if looks_not_found(title, html, page):
            self._log('页面不存在(404)，跳过本条（不建目录、不下载推荐位）: %s' % url)
            if task_id:
                self._update_task(task_id, title='页面不存在(已跳过)', status='跳过(404)')
            self._live_status(status='跳过(404)')
            return
        if looks_blocked(title, html, page):
            self._log('页面被拦截/Access denied，跳过本条（多半是本机 IP 进了风控）: %s' % url)
            if task_id:
                self._update_task(task_id, title='被拦截(已跳过)', status='跳过(拦截)')
            self._live_status(status='跳过(拦截)')
            return

        save_dir = self._post_dir(save_dir, html, url, title, domain)
        os.makedirs(save_dir, exist_ok=True)
        self._log('保存到: %s' % save_dir)
        # 更新任务的保存目录（顺便把标题显示成人能看懂的名字，而不是一串 URL）
        if task_id:
            self._update_task(task_id, save_dir=save_dir, title=title)

        if self.stop_flag.is_set():
            self._log('已停止')
            return

        # 提取图片链接
        self.stat_var.set('正在提取图片链接...')
        self._log('[2/3] 正在提取图片链接...')
        img_urls = self._extract_images_from_page(page, url, html)
        self._log('提取到 %d 张图片' % len(img_urls))
        # v4.0.7：视频进度与图片进度分开显示，分母取徽标声明数和队列视频数较大者
        _vids0 = [u for u in img_urls
                  if u.lower().split('?')[0].endswith(('.mp4', '.webm', '.mov', '.m4v'))]
        if _vids0:
            self._log('本条含视频 %d 个（已在下载队列里，命名 img_*.mp4）' % len(_vids0))
        try:
            _vi = (_site_rules.album_info(html or '', url) or {}) if _site_rules else {}
            _vw = int(_vi.get('videos') or 0)
        except Exception:
            _vw = 0
        if task_id:
            self._update_task(task_id, video_progress='0/%d' % max(_vw, len(_vids0)))

        # AI 看图调整策略：提取过少且AI可用时，让AI看页面判断加载方式并重新提取
        if len(img_urls) < 3 and (self.ai_ok or (self.ai_proc and self.ai_proc.poll() is None)) \
                and self._rp('render_mode_var', '') == '浏览器模式(CDP)':
            img_urls = self._ai_adjust_extract(url, html, img_urls)

        # 页面里的 HLS 视频（m3u8）：视频页常常只有封面图，所以图片为空也要抓视频
        hls_urls = list(dict.fromkeys(self._page_stream_urls))
        if not img_urls:
            if hls_urls:
                self._download_hls_list(hls_urls, save_dir, title, task_id, url, timeout)
                return
            self._log('没有找到图片')
            if task_id:
                self._update_task(task_id, status='无图片')
            return

        # 下载图片
        self.stat_var.set('正在下载图片...')
        self._log('[3/3] 正在下载 %d 张图片...' % len(img_urls))
        if task_id:
            self._update_task(task_id, status='下载中')

        success, fail, skipped = self._download_image_list(img_urls, save_dir, max_threads, min_size, task_id, referer=url)

        # v4.0.7：单帖路径同样按徽标补齐视频，并把「视频进度」刷到任务列表
        try:
            self._ensure_site_videos(html, url, save_dir, timeout, task_id=task_id)
        except Exception as _ve:
            self._log('  视频补齐未执行: %s' % str(_ve)[:80])

        # AI 智能过滤（可选，未启用或服务未启动则自动跳过）
        if self.ai_filter_var.get():
            removed = self._ai_filter_images(save_dir, task_id)
            if removed:
                self._log('AI过滤删除 %d 张无关图' % removed)

        if task_id:
            if fail == 0:
                self._update_task(task_id, status='完成')
            else:
                self._update_task(task_id, status='部分失败')

        # 页面里的 HLS 视频（m3u8）也一并下（图片下完再下视频，状态以视频结果收尾）
        if hls_urls:
            self._download_hls_list(hls_urls, save_dir, title, task_id, url, timeout)

        self._log('下载完成: 成功 %d, 失败 %d' % (success, fail))
        self.stat_var.set('完成 - 成功 %d/%d' % (success, len(img_urls)))

    def _finish_crawl(self):
        """完成抓取"""
        self.is_running = False
        self.start_btn.config(state='normal')
        self.pause_btn.config(state='disabled', text='暂停')
        self.stop_btn.config(state='disabled')
        self.pause_flag.clear()
        # 任务结束：没有待重试的失败任务就收起运行控制行（稍等一拍，等失败统计落到按钮状态上）
        try:
            self.root.after(300, self._sync_run_bar)
        except Exception:
            pass
        if self.stop_flag.is_set():
            self.stat_var.set('已停止')
        # 可选：抓取完成后自动停止 AI 服务，释放显存/内存
        if getattr(self, 'ai_auto_stop_var', None) is not None and self.ai_auto_stop_var.get():
            if self.ai_ok or (self.ai_proc and self.ai_proc.poll() is None):
                self._stop_ai_server()
                self._log('AI服务: 已自动停止（抓取完成，释放显存）')
        # ===== v4.2.1 队列接续：本轮结束，看队列里还有没有活 =====
        self._cur_job = None
        try:
            self._update_queue_btn()
            self._fill_queue_tree()
        except Exception:
            pass
        go_next = False
        if self._job_queue:
            if not self.stop_flag.is_set():
                go_next = True          # 正常跑完 → 自动接下一个
            elif self._stop_then_next:
                self._stop_then_next = False
                go_next = True          # 用户点了「跳过当前」→ 也接下一个
        else:
            self._stop_then_next = False
        if go_next:
            self._log('队列: 还剩 %d 个任务，2 秒后自动接续' % len(self._job_queue))
            try:
                self.root.after(2000, self._run_next_job)
            except Exception:
                pass
        elif self._job_queue and self.stop_flag.is_set():
            self._log('队列: 已停止，剩余 %d 个任务未执行'
                      '（点「队列」→「立即开始下一个」可继续）' % len(self._job_queue))


def _make_root():
    """创建根窗口：能用 TkDND 就用（支持拖文件进来），否则退回原生 Tk。"""
    try:
        from tkinterdnd2 import TkinterDnD
        _r = TkinterDnD.Tk()
        return _r, True
    except Exception:
        return tk.Tk(), False


def main():
    # ① 单实例：两个进程同时抓同一个站 = 互相覆盖 + 请求速率翻倍 + 配置互踩，
    #    表现就是「每个图库都抓不全」。已有实例就把它的窗口拉到前台，本进程退出。
    _ok, _mutex = _acquire_single_instance()
    if not _ok:
        return
    # ② 跨线程 Tk 兜底：必须在建任何控件之前打，之后所有 *_var.get() 都安全。
    _harden_tk_vars()
    root, dnd_ok = _make_root()
    root._wb_dnd = dnd_ok          # 必须在构造前挂上，__init__ 里要读它
    app = ScraplingGrabberGUI(root)
    app.dnd_ok = dnd_ok
    try:
        app._log('拖放支持: %s' % ('已启用（可把图直接拖到「过滤黑名单」区）'
                                   if dnd_ok else
                                   '未启用（请用「选择文件…」按钮添加过滤样本）'))
    except Exception:
        pass
    # 启动时自动清理一次截图目录（保留最近200张），防历史累积
    try:
        app._clean_screenshots(200)
    except Exception:
        pass
    root.mainloop()
    # 等退出清理线程跑完（关闭时已把进程清理丢到后台），确保 chrome / llama-server 被收掉再退出
    try:
        t = getattr(app, '_exit_cleanup_thread', None)
        if t is not None:
            t.join(timeout=15)
    except Exception:
        pass


if __name__ == '__main__':
    main()








































