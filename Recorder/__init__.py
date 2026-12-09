from platform import system

from PySide6.QtCore import Slot, QObject

import Recorder.globals

if system() == 'Windows':
    import Recorder.WindowsRecorder as _Recorder
elif system() in ['Linux', 'Darwin']:
    import Recorder.UniversalRecorder as _Recorder
else:
    raise OSError("Unsupported platform '{}'".format(system()))

setuphook = _Recorder.setuphook


class _CallbackBridge(QObject):
    """把钩子线程里产生的事件排队送回 Qt 主线程

    低级钩子跑在独立的 Windows 钩子线程里，直接在钩子线程操作界面会崩；
    这个对象在主线程创建（亲和主线程），信号跨线程发射时 Qt 自动排队投递。
    """

    def __init__(self, callback):
        super().__init__()
        self._callback = callback

    @Slot(object)
    def deliver(self, event):
        self._callback(event)


_bridge = None


# 捕获到事件后调用函数
def set_callback(callback):
    global _bridge
    _bridge = _CallbackBridge(callback)
    _Recorder.record_signals.event_signal.connect(_bridge.deliver)


# 槽函数:改变鼠标精度
@Slot(int)
def set_interval(value):
    globals.mouse_interval_ms = value
