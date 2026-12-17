# -*- coding: utf-8 -*-
"""v4.2.13 回归：Cookie 被站点作废后，取页时能自动从浏览器续期并重试本页

不联网：把模块级 http_get 换成本地假响应。
场景：
  1) 旧 Cookie 已失效 → 站点返回登录页 → 自动续期 → 重试拿到正文
  2) 浏览器里也没有新 Cookie（和当前一样）→ 报明确错误，不无限重试
  3) 5 分钟内不重复续期（防止每页都去翻一次浏览器库）
"""
import importlib.util
import sys
import types

SRC = 'scrapling_grabber_gui.py'
spec = importlib.util.spec_from_file_location('g', SRC)
G = importlib.util.module_from_spec(spec)
sys.modules['g'] = G
spec.loader.exec_module(G)

LOGS = []
G.save_config = lambda cfg: None          # 不落盘

LOGIN_PAGE = ('<html><head><title>VIP登录 - 自拍图库</title></head><body>'
              '<form action="/user/login.php" method="post">'
              '<input type="text" name="username"><input type="password" name="password">'
              '</form></body></html>')
REAL_PAGE = ('<html><head><title>VIP排行榜 - 自拍图库</title></head><body>'
             '<div class="card"><a href="/photo/1">套图一</a></div>'
             '</body></html>')


class Resp:
    def __init__(self, text, url, code=200):
        self.text = text
        self.url = url
        self.status_code = code
        self.headers = {'content-type': 'text/html; charset=utf-8'}
        self.content = text.encode('utf-8')


class Stub:
    _fetch_page = G.ScraplingGrabberGUI._fetch_page

    def __init__(self, new_cookie):
        self.render_mode_var = types.SimpleNamespace(get=lambda: '直连模式')
        self.cfg = {}
        self._auth_refresh_at = 0.0
        self._new_cookie = new_cookie
        self.calls = 0

    def _log(self, msg):
        LOGS.append(msg)

    def _html_looks_invalid(self, html):
        return False

    def _tls_backend_note(self):
        return 'curl_cffi/chrome'

    def _auto_login_cookie(self, url, quiet=False):
        self.calls += 1
        if self._new_cookie:
            return self._new_cookie, 'Mozilla/5.0 TestUA', 'Edge 的 Cookie 库'
        return '', '', ''


def run_case(title, new_cookie, expect_ok):
    global LOGS
    LOGS = []
    stub = Stub(new_cookie)
    served = {'n': 0}

    def fake_http_get(url, headers=None, timeout=15, prefer='direct', **kw):
        served['n'] += 1
        if served['n'] == 1:
            return Resp(LOGIN_PAGE, 'https://vipzpt.com/user/login.php?ret=%2Fuser%2Fvip.php')
        return Resp(REAL_PAGE, url)

    G.http_get = fake_http_get
    G.set_user_cookie('ZPTSESSID=old; uid=1', 'https://vipzpt.com/x')
    stub.cfg['user_cookie'] = 'ZPTSESSID=old; uid=1'

    ok, err = False, ''
    try:
        html, page = stub._fetch_page('https://vipzpt.com/user/vip-toplist.php?type=3',
                                      timeout=5, page_follow=False)
        ok = 'VIP排行榜' in (html or '')
    except Exception as e:
        err = str(e)

    print('## %s' % title)
    print('   请求次数=%d | 续期调用=%d | 结果=%s' % (served['n'], stub.calls,
                                                 '拿到正文' if ok else ('异常: ' + err[:60])))
    for m in LOGS:
        if '登录态' in m or 'Cookie' in m:
            print('   log:', m)
    if expect_ok:
        assert ok, '应该续期后拿到正文'
        assert stub.calls == 1, '应只续期一次'
        assert 'ZPTSESSID=new' in G.USER_COOKIE, 'USER_COOKIE 应已换成新 Cookie'
        assert stub.cfg.get('user_cookie', '').startswith('ZPTSESSID=new'), '配置里应保存新 Cookie'
        assert G.USER_COOKIE_UA == 'Mozilla/5.0 TestUA', 'UA 应一起更新'
    else:
        assert not ok and '需要登录' in err, '应抛登录墙错误'
        assert stub.calls == 1, '也应只尝试续期一次'
    print('   PASS')


def run_no_repeat():
    """5 分钟内第二次遇到登录墙，不再去翻浏览器库"""
    global LOGS
    LOGS = []
    stub = Stub('ZPTSESSID=new; uid=1')
    stub._auth_refresh_at = 9e18          # 模拟「刚刚续过」
    G.http_get = lambda url, headers=None, timeout=15, prefer='direct', **kw: Resp(
        LOGIN_PAGE, 'https://vipzpt.com/user/login.php')
    G.set_user_cookie('ZPTSESSID=old; uid=1', 'https://vipzpt.com/x')
    try:
        stub._fetch_page('https://vipzpt.com/user/vip-toplist.php?type=3', timeout=5,
                         page_follow=False)
        raise AssertionError('应抛登录墙错误')
    except AssertionError:
        raise
    except Exception as e:
        assert '需要登录' in str(e)
    assert stub.calls == 0, '刚续过期，不应再翻浏览器库'
    print('## 5 分钟内不重复续期')
    print('   续期调用=0 | PASS')


run_case('旧 Cookie 失效 → 自动续期 → 重试成功', 'ZPTSESSID=new; uid=1', True)
run_case('浏览器里也没有新 Cookie → 明确报错', '', False)
run_no_repeat()
print('\nALL PASS')
