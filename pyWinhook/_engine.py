# -*- coding: utf-8 -*-
"""纯 ctypes 实现的 Windows 全局低级钩子（WH_KEYBOARD_LL / WH_MOUSE_LL）

为什么不用官方 pyWinhook：它需要 swig + MSVC 编译，在没有编译环境的机器上根本装不上。
这里直接调 user32，接口与 pyWinhook 用到的部分保持兼容：

    import pyWinhook
    hm = pyWinhook.HookManager()
    hm.KeyAll = callback          # callback(event) -> bool
    hm.HookKeyboard()

    pyWinhook.cpyHook.cSetHook(pyWinhook.HookConstants.WH_MOUSE_LL, handler)
    # handler(msg, x, y, data, flags, time, hwnd, window_name) -> bool

低级钩子必须装在"会泵消息的线程"里，所以这里起一个专用后台线程：
线程内 PeekMessage 建队列 → SetWindowsHookEx → GetMessage 循环。
回调在该线程触发，调用方需要自己把事件转回主线程（Recorder 里用 Qt 队列连接完成）。
"""
import ctypes
import threading

from ctypes import wintypes

user32 = ctypes.WinDLL('user32', use_last_error=True)
kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)

WH_KEYBOARD_LL = 13
WH_MOUSE_LL = 14
HC_ACTION = 0
WM_QUIT = 0x0012
WM_APP_INSTALL = 0x0400 + 1
WM_USER = 0x0400
PM_NOREMOVE = 0x0000

WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_RBUTTONDOWN = 0x0204
WM_RBUTTONUP = 0x0205
WM_MBUTTONDOWN = 0x0207
WM_MBUTTONUP = 0x0208
WM_MOUSEWHEEL = 0x020A
WM_XBUTTONDOWN = 0x020B
WM_XBUTTONUP = 0x020C

LLKHF_INJECTED = 0x10
LLMHF_INJECTED = 0x01


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [('vkCode', wintypes.DWORD),
                ('scanCode', wintypes.DWORD),
                ('flags', wintypes.DWORD),
                ('time', wintypes.DWORD),
                ('dwExtraInfo', ctypes.c_void_p)]


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [('pt', wintypes.POINT),
                ('mouseData', wintypes.DWORD),
                ('flags', wintypes.DWORD),
                ('time', wintypes.DWORD),
                ('dwExtraInfo', ctypes.c_void_p)]


HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int,
                              wintypes.WPARAM, wintypes.LPARAM)

user32.SetWindowsHookExW.argtypes = (ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD)
user32.SetWindowsHookExW.restype = wintypes.HHOOK
user32.CallNextHookEx.argtypes = (wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
user32.CallNextHookEx.restype = ctypes.c_ssize_t
user32.UnhookWindowsHookEx.argtypes = (wintypes.HHOOK,)
user32.UnhookWindowsHookEx.restype = wintypes.BOOL
user32.GetMessageW.argtypes = (ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT)
user32.GetMessageW.restype = ctypes.c_int
user32.PeekMessageW.argtypes = (ctypes.POINTER(wintypes.MSG), wintypes.HWND,
                                wintypes.UINT, wintypes.UINT, wintypes.UINT)
user32.TranslateMessage.argtypes = (ctypes.POINTER(wintypes.MSG),)
user32.DispatchMessageW.argtypes = (ctypes.POINTER(wintypes.MSG),)
user32.PostThreadMessageW.argtypes = (wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
user32.PostThreadMessageW.restype = wintypes.BOOL
user32.GetKeyNameTextW.argtypes = (wintypes.LPARAM, wintypes.LPWSTR, ctypes.c_int)
user32.GetKeyNameTextW.restype = ctypes.c_int
kernel32.GetCurrentThreadId.restype = wintypes.DWORD


class KeyboardEvent(object):
    """与 pyWinhook.KeyboardEvent 中 KeymouseGo 会用到的字段保持一致"""

    def __init__(self, message_name, message, key, key_id, scan_code, extended, injected, time):
        self.MessageName = message_name
        self.Message = message
        self.Key = key
        self.KeyID = key_id
        self.ScanCode = scan_code
        self.Extended = extended
        self.Injected = injected
        self.Time = time
        self.Ascii = 0
        self.Alt = message_name.startswith('key sys')
        self.Transition = 0 if 'down' in message_name else 1

    def __str__(self):
        return '<KeyboardEvent %s %s(%d)>' % (self.MessageName, self.Key, self.KeyID)


_VK_FALLBACK = {0x08: 'Back', 0x09: 'Tab', 0x0D: 'Return', 0x1B: 'Escape', 0x20: 'Space',
                0x21: 'Prior', 0x22: 'Next', 0x23: 'End', 0x24: 'Home',
                0x25: 'Left', 0x26: 'Up', 0x27: 'Right', 0x28: 'Down',
                0x2C: 'Snapshot', 0x2D: 'Insert', 0x2E: 'Delete',
                0x5B: 'LWin', 0x5C: 'RWin', 0x5D: 'Apps',
                0x90: 'NumLock', 0x91: 'Scroll', 0x14: 'Capital',
                0x10: 'Shift', 0x11: 'Control', 0x12: 'Menu',
                0xA0: 'LShift', 0xA1: 'RShift', 0xA2: 'LControl', 0xA3: 'RControl',
                0xA4: 'LMenu', 0xA5: 'RMenu',
                0x6A: 'Multiply', 0x6B: 'Add', 0x6D: 'Subtract', 0x6E: 'Decimal',
                0x6F: 'Divide', 0xBA: 'OEM_1', 0xBB: 'OEM_Plus', 0xBC: 'OEM_Comma',
                0xBD: 'OEM_Minus', 0xBE: 'OEM_Period', 0xBF: 'OEM_2', 0xC0: 'OEM_3',
                0xDB: 'OEM_4', 0xDC: 'OEM_5', 0xDD: 'OEM_6', 0xDE: 'OEM_7'}


def _vk_name(vk, scan_code, extended):
    """取按键名称，优先用系统本地化名称（F6、Enter、A 等）"""
    try:
        lparam = (scan_code & 0xFF) << 16
        if extended:
            lparam |= 1 << 24
        buf = ctypes.create_unicode_buffer(64)
        if user32.GetKeyNameTextW(lparam, buf, 64) > 0 and buf.value:
            return buf.value
    except Exception:
        pass
    if 0x30 <= vk <= 0x39:              # 0-9
        return chr(vk)
    if 0x41 <= vk <= 0x5A:              # A-Z
        return chr(vk)
    if 0x60 <= vk <= 0x69:              # 小键盘 0-9
        return 'Num%d' % (vk - 0x60)
    if 0x70 <= vk <= 0x87:              # F1-F24
        return 'F%d' % (vk - 0x6F)
    return _VK_FALLBACK.get(vk, 'VK_%02X' % vk)


class _HookThread(threading.Thread):
    """专用钩子线程：装钩子 + 泵消息"""

    def __init__(self):
        super().__init__(name='winhook-shim', daemon=True)
        self.tid = None
        self.started_evt = threading.Event()
        self.ready_evt = threading.Event()
        self.error = None
        self._procs = {}
        self._handles = {}
        self._lock = threading.Lock()
        self._manager = None
        self._wanted = set()      # 希望安装的钩子类型
        self._launched = False

    # ---------- 由外部线程调用 ----------
    def set_manager(self, manager):
        self._manager = manager

    def install(self, hook_type):
        """请求安装某类钩子，可重复调用（线程启动前的请求会在启动时补齐）"""
        with self._lock:
            self._wanted.add(hook_type)
            need_start = not self._launched
            if need_start:
                self._launched = True
            tid = self.tid
        if need_start:
            self.start()
        elif tid:
            user32.PostThreadMessageW(tid, WM_APP_INSTALL, 0, 0)
        # tid 还是 None 说明线程刚启动还没就绪，run() 里的 _install_all 会补上

    # ---------- 线程内部 ----------
    def run(self):
        self.tid = kernel32.GetCurrentThreadId()
        msg = wintypes.MSG()
        # 先 Peek 一次，强制给本线程创建消息队列
        user32.PeekMessageW(ctypes.byref(msg), None, WM_USER, WM_USER, PM_NOREMOVE)

        self._install_all()
        self.ready_evt.set()

        while True:
            ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
            if ret <= 0:          # 0 = WM_QUIT，-1 = 出错
                break
            if msg.message == WM_APP_INSTALL:
                self._install_all()
                continue
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

        for handle in list(self._handles.values()):
            try:
                user32.UnhookWindowsHookEx(handle)
            except Exception:
                pass

    def _install_all(self):
        with self._lock:
            wanted = list(self._wanted)
        for hook_type in wanted:
            self._do_install(hook_type)

    def _do_install(self, hook_type):
        with self._lock:
            if hook_type in self._handles:
                return
        try:
            if hook_type == WH_KEYBOARD_LL:
                proc = HOOKPROC(self._keyboard_proc)
            elif hook_type == WH_MOUSE_LL:
                proc = HOOKPROC(self._mouse_proc)
            else:
                return
            handle = user32.SetWindowsHookExW(hook_type, proc, None, 0)
            if not handle:
                self.error = 'SetWindowsHookEx(hook=%d) failed: %d' % (
                    hook_type, ctypes.get_last_error())
                return
            with self._lock:
                self._procs[hook_type] = proc     # 必须持有引用，否则回调被回收
                self._handles[hook_type] = handle
        except Exception as e:                    # pragma: no cover
            self.error = repr(e)

    # 键盘回调
    def _keyboard_proc(self, ncode, wparam, lparam):
        try:
            if ncode == HC_ACTION and self._manager is not None:
                kb = ctypes.cast(ctypes.c_void_p(lparam), ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                name = {WM_KEYDOWN: 'key down', WM_KEYUP: 'key up',
                        WM_SYSKEYDOWN: 'key sys down', WM_SYSKEYUP: 'key sys up'}.get(wparam)
                if name is not None:
                    extended = bool(kb.flags & 0x01)
                    ev = KeyboardEvent(name, wparam,
                                       _vk_name(kb.vkCode, kb.scanCode, extended),
                                       kb.vkCode, kb.scanCode, extended,
                                       bool(kb.flags & LLKHF_INJECTED), kb.time)
                    self._manager.dispatch_keyboard(ev)
        except Exception:
            pass
        return user32.CallNextHookEx(None, ncode, wparam, lparam)

    # 鼠标回调
    def _mouse_proc(self, ncode, wparam, lparam):
        try:
            if ncode == HC_ACTION and self._manager is not None:
                ms = ctypes.cast(ctypes.c_void_p(lparam), ctypes.POINTER(MSLLHOOKSTRUCT)).contents
                data = ctypes.c_long(ms.mouseData).value
                extra = 0
                if wparam in (WM_MOUSEWHEEL,):
                    data = ctypes.c_short((ms.mouseData >> 16) & 0xFFFF).value
                elif wparam in (WM_XBUTTONDOWN, WM_XBUTTONUP):
                    xbutton = (ms.mouseData >> 16) & 0xFFFF
                    extra = 0x10000 if xbutton == 1 else 0x20000
                    data = extra
                self._manager.dispatch_mouse(wparam, ms.pt.x, ms.pt.y, data,
                                             ms.flags, ms.time, 0, '')
        except Exception:
            pass
        return user32.CallNextHookEx(None, ncode, wparam, lparam)


class HookManager(object):
    """与 pyWinhook.HookManager 兼容的最小实现"""

    def __init__(self):
        self.KeyAll = None
        self.KeyDown = None
        self.KeyUp = None
        self.MouseAll = None
        self.MouseAllButtons = None
        self.MouseMove = None

    # ---- 由钩子线程调用 ----
    def dispatch_keyboard(self, event):
        handler = self.KeyAll
        if handler is None:
            handler = self.KeyDown if 'down' in event.MessageName else self.KeyUp
        if handler is not None:
            handler(event)

    def dispatch_mouse(self, msg, x, y, data, flags, time, hwnd, window_name):
        handler = self.MouseAll or self.MouseAllButtons or self.MouseMove
        if handler is not None:
            handler(msg, x, y, data, flags, time, hwnd, window_name)

    # ---- 安装 / 卸载 ----
    def HookKeyboard(self):
        ENGINE.start_keyboard(self)
        return True

    def HookMouse(self):
        ENGINE.start_mouse(self)
        return True

    def UnhookKeyboard(self):
        pass

    def UnhookMouse(self):
        pass


class _Engine(object):
    def __init__(self):
        self._thread = _HookThread()
        self.keyboard_manager = None
        self.mouse_handler = None

    def start_keyboard(self, manager):
        self.keyboard_manager = manager
        self._thread.set_manager(self)
        self._thread.install(WH_KEYBOARD_LL)

    def start_mouse(self, handler):
        self.mouse_handler = handler
        self._thread.set_manager(self)
        self._thread.install(WH_MOUSE_LL)

    # ---- 由钩子线程调用 ----
    def dispatch_keyboard(self, event):
        manager = self.keyboard_manager
        if manager is not None:
            manager.dispatch_keyboard(event)

    def dispatch_mouse(self, msg, x, y, data, flags, time, hwnd, window_name):
        handler = self.mouse_handler
        if handler is not None:
            handler(msg, x, y, data, flags, time, hwnd, window_name)


ENGINE = _Engine()
