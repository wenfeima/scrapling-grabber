# -*- coding: utf-8 -*-
"""找出「抓不全」的套图：目录名声明 [47P]，里面只有 1 张。

用法：
    python _tool_find_short_albums.py "L:\\工作流\\小工具\\TU"
    python _tool_find_short_albums.py "L:\\工作流\\小工具\\TU" --min-missing 3

输出：
    <根目录>\\_抓不全清单.txt     人看的清单（按缺口从大到小）
    <根目录>\\_抓不全清单.csv     给表格/脚本用

判定：
  * 从套图目录名里取声明的张数：`[47P]`、`(47P)`、（47P）、【47P】、`47p`
  * 也认 `Vol.xxxx` 后面跟的 `- 47P`、`_47P`
  * 目录里真实文件数 = 该目录（含子目录）下所有图片/视频扩展名文件
  * 声明 - 真实 >= --min-missing（默认 2）才算「抓不全」
  * 名字里没有声明数的目录跳过（判不了，不算错）

不修改任何文件，只读。
"""
import os
import re
import sys

IMG_VID_EXT = ('.jpg', '.jpeg', '.png', '.webp', '.gif', '.bmp', '.avif',
               '.mp4', '.webm', '.mov', '.m4v', '.zip', '.torrent')

DECL_RE = re.compile(r'[\[\(（【]\s*(\d{1,4})\s*[Pp]\s*[\]\)）】]')
DECL_LOOSE_RE = re.compile(r'(?:^|[\s_\-])(\d{1,4})\s*[Pp](?:$|[\s_\-\]])')


def declared_count(name):
    m = DECL_RE.search(name)
    if m:
        return int(m.group(1))
    m = DECL_LOOSE_RE.search(name)
    if m:
        n = int(m.group(1))
        # 「2024p」这种分辨率不要当张数
        if n <= 500:
            return n
    return 0


def count_files(path):
    n = 0
    for root, dirs, files in os.walk(path):
        for f in files:
            if f.lower().endswith(IMG_VID_EXT):
                n += 1
    return n


def scan(base, min_missing=2):
    rows = []
    for site in sorted(os.listdir(base)):
        sp = os.path.join(base, site)
        if not os.path.isdir(sp) or site.startswith('_'):
            continue
        for model in sorted(os.listdir(sp)):
            mp = os.path.join(sp, model)
            if not os.path.isdir(mp):
                continue
            # 兼容两层（E-Hentai）与三层
            subs = [d for d in sorted(os.listdir(mp)) if os.path.isdir(os.path.join(mp, d))]
            albums = subs if subs else ['']
            for alb in albums:
                ap = os.path.join(mp, alb) if alb else mp
                name = alb or model
                decl = declared_count(name)
                if not decl:
                    continue
                have = count_files(ap)
                miss = decl - have
                if miss >= min_missing:
                    rows.append((miss, decl, have, site, model, name, ap))
    rows.sort(key=lambda r: (-r[0], r[3], r[4]))
    return rows


def main():
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    base = args[0] if args else r'L:\工作流\小工具\TU'
    min_missing = 2
    for i, a in enumerate(sys.argv):
        if a == '--min-missing' and i + 1 < len(sys.argv):
            min_missing = int(sys.argv[i + 1])

    if not os.path.isdir(base):
        print('目录不存在: %s' % base)
        return 1

    print('扫描: %s' % base)
    rows = scan(base, min_missing)
    if not rows:
        print('没发现缺口 >= %d 张的套图（说明目录名里的声明数都对上了）' % min_missing)
        return 0

    total_missing = sum(r[0] for r in rows)
    print('发现 %d 套抓不全，合计缺 %d 张\n' % (len(rows), total_missing))
    print('%-6s %-6s %-6s %s' % ('缺口', '声明', '实有', '套图'))
    print('-' * 100)
    for miss, decl, have, site, model, name, path in rows[:60]:
        print('%-6d %-6d %-6d %s / %s / %s' % (miss, decl, have, site, model, name[:52]))
    if len(rows) > 60:
        print('… 还有 %d 套没打印，见清单文件' % (len(rows) - 60))

    txt = os.path.join(base, '_抓不全清单.txt')
    csv = os.path.join(base, '_抓不全清单.csv')
    with open(txt, 'w', encoding='utf-8') as f:
        f.write('缺口\t声明\t实有\t路径\n')
        for miss, decl, have, site, model, name, path in rows:
            f.write('%d\t%d\t%d\t%s\n' % (miss, decl, have, path))
    with open(csv, 'w', encoding='utf-8-sig') as f:
        f.write('缺口,声明,实有,站,模特,套图,路径\n')
        for miss, decl, have, site, model, name, path in rows:
            f.write('%d,%d,%d,"%s","%s","%s","%s"\n'
                    % (miss, decl, have, site, model, name.replace('"', '""'), path))
    print('\n清单已写: %s' % txt)
    print('          %s' % csv)
    return 0


if __name__ == '__main__':
    sys.exit(main())
