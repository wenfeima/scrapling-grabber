# -*- coding: utf-8 -*-
"""任务队列冒烟测试：不碰网络，只验证快照/还原/队列窗口/计数按钮。"""
import os
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import scrapling_grabber_gui as G

root, dnd = G._make_root()
root._wb_dnd = dnd
root.withdraw()
app = G.ScraplingGrabberGUI(root)


def run():
    ok = True
    try:
        app.url_var.set('https://www.4khd.com/archives/123.html')
        app.dir_var.set(r'L:\工作流\小工具\TU\4KHD')
        app.grab_mode_var.set('全站')
        app.post_range_start_var.set('3')
        app.post_range_end_var.set('9')
        app.threads_var.set(8)

        snap = app._job_snapshot('https://a.test/1', r'L:\tmp\a')
        assert snap['grab_mode'] == '全站', snap
        assert snap['post_range_start'] == '3', snap
        assert snap['post_range_end'] == '9', snap
        assert snap['threads'] == 8, snap
        print('[OK] 快照内容正确:', sorted(snap.keys()))

        snap['grab_mode'] = '单页'
        snap['threads'] = 3
        app._apply_job(snap)
        assert app.grab_mode_var.get() == '单页'
        assert app.threads_var.get() == 3
        assert app.url_var.get() == 'https://a.test/1'
        print('[OK] 参数还原正确')

        app._queue_window()
        app._job_queue.append({'no': 1, 'url': 'https://a.test/1', 'dir': r'L:\a'})
        app._job_queue.append({'no': 2, 'url': 'https://b.test/2', 'dir': r'L:\b'})
        app._update_queue_btn()
        app._fill_queue_tree()
        assert app.queue_btn.cget('text') == '队列(2)', app.queue_btn.cget('text')
        rows = app._queue_tree.get_children()
        assert len(rows) == 2, len(rows)
        print('[OK] 队列窗口 2 行，按钮文字:', app.queue_btn.cget('text'))

        # 模拟「运行中」那条：_cur_job 有值时应额外显示一行且不可删
        app._cur_job = {'no': 9, 'url': 'https://run.test/x', 'dir': r'L:\run'}
        app._fill_queue_tree()
        assert len(app._queue_tree.get_children()) == 3
        first = app._queue_tree.set(app._queue_tree.get_children()[0], 'no')
        assert '运行中' in first, first
        print('[OK] 运行中行显示正常:', first)
        app._cur_job = None

        app._job_queue = []
        app._update_queue_btn()
        app._fill_queue_tree()
        assert app.queue_btn.cget('text') == '队列(0)'
        print('[OK] 清空后计数归零')
        print('SMOKE OK')
    except Exception:
        ok = False
        traceback.print_exc()
    finally:
        try:
            root.destroy()
        except Exception:
            pass
    print('RESULT:', 'PASS' if ok else 'FAIL')


root.after(900, run)
root.mainloop()
