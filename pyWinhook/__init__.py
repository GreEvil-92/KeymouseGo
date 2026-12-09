# -*- coding: utf-8 -*-
"""pyWinhook 兼容层（纯 ctypes，无需编译）

对外只暴露 KeymouseGo 需要的东西：
    HookManager, KeyboardEvent, cpyHook, HookConstants
"""
from ._engine import HookManager, KeyboardEvent, ENGINE  # noqa: F401
from . import cpyHook      # noqa: F401
from . import HookConstants  # noqa: F401

__all__ = ['HookManager', 'KeyboardEvent', 'cpyHook', 'HookConstants']
