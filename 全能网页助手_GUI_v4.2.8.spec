# -*- mode: python; coding: utf-8 -*-
import os
# v4.2.8 打包配置（保存目录压回三层：站名 / 模特名 / 套图文件夹）（Python 3.15.2）
# 说明：v3.1.46~49 用的 _build_env312 随系统重装失效（uv 基础解释器 C:\Users\mawen\... 已不存在），
#      改用机器自带的官方 Python 3.15 重建环境，依赖版本与原环境完全一致，全部有 cp315/abi3 wheel。

try:
    from PyInstaller.lib.modulegraph import util as _mg_util
    _orig = getattr(_mg_util, 'iterate_instructions', None)
    if _orig is not None and not getattr(_orig, '_wbrt_patched', False):
        def _wbrt_safe_iterate(code_object):
            try:
                for _ins in _orig(code_object):
                    yield _ins
            except Exception:
                return
        _wbrt_safe_iterate._wbrt_patched = True
        _mg_util.iterate_instructions = _wbrt_safe_iterate
except Exception:
    pass

from PyInstaller.utils.hooks import collect_all

datas = []
binaries = []
hiddenimports = []
_pkgs = ('scrapling', 'windnd', 'websocket', 'playwright', 'curl_cffi', 'browserforge', 'tkinterdnd2')
for _pkg in _pkgs:
    try:
        _d, _b, _h = collect_all(_pkg)
        datas += _d
        binaries += _b
        hiddenimports += _h
    except Exception:
        pass

# ===== v4.1.2 关键修复：Python 3.15 的 stable-ABI shim =====
# cffi 编译出来的扩展（curl_cffi/_wrapper.pyd）导入表里写的是 python3t.dll，
# 只有 Python 3.15 安装目录下的 abi3t-compat\python3t.dll 提供它。
# PyInstaller 不会自动收集这个文件 → exe 里 `from curl_cffi import requests` 报
#   ImportError: DLL load failed while importing _wrapper: 找不到指定的模块
# 而 HttpSessions._build 里是 `except ImportError: pass`，于是静默降级成 python-requests。
# 那套 TLS 指纹过不了 Cloudflare → 页面一律 403「Just a moment…」，
# 用户看到的就是「直连模式啥也抓不到，只有浏览器模式能用」。
try:
    import sys as _sys
    import sysconfig as _syscfg
    # venv 里 sysconfig['data'] 指向 venv 根，abi3t-compat 只在基础解释器目录下，
    # 所以优先 sys.base_prefix（venv 会指回基础安装），再逐个回退。
    _cands = [
        os.path.join(_sys.base_prefix, 'abi3t-compat', 'python3t.dll'),
        os.path.join(_sys.prefix, 'abi3t-compat', 'python3t.dll'),
        os.path.join(os.path.dirname(_sys.executable), 'abi3t-compat', 'python3t.dll'),
        os.path.join(os.path.dirname(os.path.dirname(_sys.executable)), 'abi3t-compat', 'python3t.dll'),
        os.path.join(_syscfg.get_paths()['data'], 'abi3t-compat', 'python3t.dll'),
    ]
    _abi3t = next((p for p in _cands if os.path.isfile(p)), '')
    if _abi3t:
        binaries.append((_abi3t, '.'))
        print('[spec] 已加入 python3t.dll:', _abi3t)
    else:
        print('[spec] 警告：找不到 python3t.dll，尝试过:', _cands)
except Exception as _e:
    print('[spec] python3t.dll 收集失败:', _e)

a = Analysis(
    [r'L:\工作流\小工具\全能网页助手\scrapling_grabber_gui.py'],
    pathex=[r'L:\工作流\小工具\全能网页助手'],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports + ['proxy_pool', 'site_rules'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='全能网页助手_GUI_v4.2.8',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=None,
)
