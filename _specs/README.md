# _specs —— 打包配置归档

这里放的是历史所有 PyInstaller 打包配置（`.spec`），一个版本一份，从 v3.1.30 到 v4.2.5 共 46 份，外加最近一次构建日志 `_build_v425.log`。

## 为什么要归档

46 个 spec 平铺在项目根目录，把源码、脚本、文档全挤到后面去了。它们本身不改代码，只是构建参数，集中放这里不影响任何东西。

## 为什么挪了还能打包

每份 spec 里的源码路径都是**绝对路径**：

```python
a = Analysis(
    [r'L:\工作流\小工具\全能网页助手\scrapling_grabber_gui.py'],
    pathex=[r'L:\工作流\小工具\全能网页助手'],
```

所以 spec 文件本身放在哪个目录都无所谓，PyInstaller 认的是里面写的路径。

## 怎么打包

**双击项目根目录的 `打包.bat`** 就行。它会：

1. 按 `%LOCALAPPDATA%\Python315/314/313/312` → `_build_env315b` → PATH 顺序找一个**真能跑起来**的 Python
2. 检查这个 Python 装了 PyInstaller，没装会提示安装命令
3. 从 `_specs\*.spec` 里取**修改时间最新**的那一份
4. 在项目根目录执行，产物落到 `dist\`

命令行等价写法（在项目根目录执行）：

```bat
python -m PyInstaller --noconfirm --distpath dist --workpath _build_tmp _specs\全能网页助手_GUI_v4.2.5.spec
```

注意 `--distpath` / `--workpath` 是相对**当前工作目录**的，不是相对 spec 所在目录。所以别 `cd _specs` 之后再跑，产物会掉进 `_specs\dist`。

## 新版本怎么加

按老 spec 复制一份改成新版本号（改 `name='全能网页助手_GUI_vX.Y.Z'`），扔进这里即可，`打包.bat` 会自动认最新的。

## spec 里那两个必须保留的补丁

这两段删了会出问题，别当垃圾清理掉：

| 补丁 | 作用 |
|---|---|
| `iterate_instructions` 包裹 | 绕开 PyInstaller 在 Python 3.15 字节码上的崩溃 |
| `abi3t-compat/python3t.dll` 收集 | `curl_cffi` 的 `_wrapper.pyd` 导入表要 `python3t.dll`，不收集就会静默降级成 requests，TLS 指纹过不了 Cloudflare，全站 403 |
