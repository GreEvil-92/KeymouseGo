# -*- coding: utf-8 -*-
"""对应 pyWinhook.cpyHook 的最小实现：cSetHook(nFilterType, handler)"""
from . import _engine


def cSetHook(nFilterType, handler):
    """安装鼠标低级钩子；handler(msg, x, y, data, flags, time, hwnd, window_name)"""
    if int(nFilterType) == _engine.WH_MOUSE_LL:
        _engine.ENGINE.start_mouse(handler)
    else:
        _engine.ENGINE.start_keyboard(_ManagerAdapter(handler))
    return True


def cUnHook():
    return True


class _ManagerAdapter(object):
    """把 C 风格回调包装成 HookManager 的键盘分发接口"""

    def __init__(self, handler):
        self._handler = handler

    def dispatch_keyboard(self, event):
        self._handler(event)

    def dispatch_mouse(self, msg, x, y, data, flags, time, hwnd, window_name):
        pass
