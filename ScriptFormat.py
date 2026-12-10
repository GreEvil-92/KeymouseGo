# -*- encoding:utf-8 -*-
"""脚本格式相关：常量表、坐标换算、脚本生成与解析。

这里放的是纯逻辑（不依赖 Qt），GUI 端（UIVisualEditor）和运行端（UIFunc）
共用同一套规则，保证"预览的内容"就是"真正会跑的内容"。

KeymouseGo v5 的脚本格式就是一个 JSON 数组，每一项是一次事件：

    [delay, "EM", "mouse left down", ["0.57031%", "0.28704%"]]
    [delay, "EM", "mouse left up",   [-1, -1]]          # -1 表示鼠标当前位置
    [delay, "EK", "key down",        [70, "F", 0]]      # [虚拟键码, 键名, 扩展键]
    [delay, "EX", "input",           "要输入的文字"]
"""
import json
import re

# ---------------------------------------------------------------- 常量表 ----

# (下拉显示, 脚本里的按键名, 虚拟键码, 是否扩展键)
KEY_DEFS = []
for _c in 'ABCDEFGHIJKLMNOPQRSTUVWXYZ':
    KEY_DEFS.append((_c, _c.lower(), ord(_c), 0))
for _c in '0123456789':
    KEY_DEFS.append((_c, _c, ord(_c), 0))
for _i in range(1, 13):
    KEY_DEFS.append(('F%d' % _i, 'F%d' % _i, 111 + _i, 0))
KEY_DEFS += [
    ('Enter', 'Enter', 13, 0),
    ('Esc', 'Esc', 27, 0),
    ('Space', 'Space', 32, 0),
    ('Tab', 'Tab', 9, 0),
    ('Backspace', 'Backspace', 8, 0),
    ('CapsLock', 'CapsLock', 20, 0),
    ('Delete', 'Delete', 46, 1),
    ('Insert', 'Insert', 45, 1),
    ('Home', 'Home', 36, 1),
    ('End', 'End', 35, 1),
    ('PageUp', 'PageUp', 33, 1),
    ('PageDown', 'PageDown', 34, 1),
    ('Up ↑', 'Up', 38, 1),
    ('Down ↓', 'Down', 40, 1),
    ('Left ←', 'Left', 37, 1),
    ('Right →', 'Right', 39, 1),
    ('Shift', 'Shift', 16, 0),
    ('Ctrl', 'Ctrl', 17, 0),
    ('Alt', 'Alt', 18, 0),
    ('Win', 'Win', 91, 1),
    ('-', '-', 189, 0),
    ('=', '=', 187, 0),
    ('[', '[', 219, 0),
    (']', ']', 221, 0),
    ('\\', '\\', 220, 0),
    (';', ';', 186, 0),
    ("'", "'", 222, 0),
    (',', ',', 188, 0),
    ('.', '.', 190, 0),
    ('/', '/', 191, 0),
    ('`', '`', 192, 0),
]
KEY_BY_CODE = {k[2]: k for k in KEY_DEFS}
KEY_BY_NAME = {k[1].lower(): k for k in KEY_DEFS}

MOUSE_ACTIONS = [
    ('mouse left down', '按下左键'),
    ('mouse left up', '抬起左键'),
    ('mouse right down', '按下右键'),
    ('mouse right up', '抬起右键'),
    ('mouse middle down', '按下中键'),
    ('mouse middle up', '抬起中键'),
    ('mouse move', '移动鼠标'),
    ('mouse wheel up', '滚轮上滚'),
    ('mouse wheel down', '滚轮下滚'),
]
MOUSE_LABEL = dict(MOUSE_ACTIONS)

KEY_ACTIONS = [('key down', '按下按键'), ('key up', '抬起按键')]
KEY_LABEL = dict(KEY_ACTIONS)

TYPE_LABEL = {'EM': '鼠标', 'EK': '键盘', 'EX': '文字', 'CM': '注释'}


# ------------------------------------------------------------ 坐标换算 ----

def pct(value, dimension):
    """像素 -> 百分比字符串。

    限制在 0.00001 ~ 0.99999 之间，因为回放端用
    ``re.match('([0-1].[0-9]+)%')`` 解析，写成 0% / 100% 会解析失败。
    """
    try:
        v = float(value) / float(dimension or 1)
    except (TypeError, ZeroDivisionError):
        v = 0.0
    v = min(max(v, 0.00001), 0.99999)
    s = ('%.6f' % v).rstrip('0').rstrip('.')
    return s or '0.00001'


def percent_to_px(text, dimension):
    """百分比字符串 -> 像素"""
    try:
        return int(round(float(str(text).strip().rstrip('%')) * float(dimension or 1)))
    except (TypeError, ValueError):
        return 0


# ------------------------------------------------------------ 脚本生成 ----

def format_script(steps, screen_w, screen_h):
    """把步骤列表渲染成 KeymouseGo v5 的脚本文本

    注释行写成独立的 ``// 文字``（不带行尾逗号），解析端会自动忽略；
    事件行之间仍用逗号分隔，只有最后一个事件行不带逗号。
    """
    lines = []          # ('event', 文本) 或 ('comment', 文本)
    for s in steps:
        if s.get('event_type') == 'CM':
            text = str(s.get('text', '')).replace('\n', ' ').strip()
            lines.append(('comment', '// ' + text))
            continue
        delay = max(0, int(round(float(s.get('delay') or 0))))
        et = s.get('event_type', 'EM')
        if et == 'EM':
            if s.get('current') or int(s.get('x', 0)) < 0 or int(s.get('y', 0)) < 0:
                action = '[-1, -1]'
            else:
                action = '["%s%%", "%s%%"]' % (pct(s.get('x', 0), screen_w),
                                               pct(s.get('y', 0), screen_h))
            lines.append(('event', '[%d, "EM", "%s", %s]' % (
                delay, s.get('action', 'mouse left down'), action)))
        elif et == 'EK':
            lines.append(('event', '[%d, "EK", "%s", [%d, "%s", %d]]' % (
                delay, s.get('action', 'key down'), int(s.get('vk', 70)),
                str(s.get('key', 'f')), int(s.get('extended', 0)))))
        else:
            lines.append(('event', '[%d, "EX", "input", %s]' % (
                delay, json.dumps(str(s.get('text', '')), ensure_ascii=False))))
    if not lines:
        return '[\n]'
    out = []
    last_event_idx = max(i for i, (kind, _) in enumerate(lines) if kind == 'event')
    for i, (kind, text) in enumerate(lines):
        if kind == 'event' and i < last_event_idx:
            out.append(text + ',')
        else:
            out.append(text)
    return '[\n' + '\n'.join(out) + '\n]'


def total_ms(steps):
    return sum(max(0, int(round(float(s.get('delay') or 0)))) for s in steps)


def new_step(event_type, sw, sh, x=None, y=None):
    """新建一个步骤（默认值）"""
    x = sw // 2 if x is None else x
    y = sh // 2 if y is None else y
    step = {'event_type': event_type, 'action': 'key down' if event_type == 'EK' else 'mouse left down',
            'x': x, 'y': y, 'current': False, 'delay': 100,
            'key': 'F', 'vk': 70, 'extended': 0, 'text': '', 'group': None}
    if event_type == 'EX':
        step['action'] = 'input'
    return step


def new_comment_step(text=''):
    """注释步骤：保存时写成 ``// 文字``，回放端解析时会自动忽略，不影响执行"""
    return {'event_type': 'CM', 'action': 'comment', 'text': str(text or ''),
            'delay': 0, 'group': None}


# ------------------------------------------------------------ 组合分组 ----
# 一个组合（右键单击 / 按键一次 / 左键拖动）通常由"按下 + 抬起"多步组成。
# 编辑器里给同一次组合加上相同的 group 标记，插入步骤时就能整组对待，
# 不会把新内容塞到组合中间。group 只是 GUI 用的标记，不会写进脚本。

_group_counter = [0]


def new_group_id():
    _group_counter[0] += 1
    return 'g%d' % _group_counter[0]


def _pair_base(step):
    """判断这一步是"按下/抬起"的哪一半，返回配对键（不是成对动作则返回 None）"""
    et = step.get('event_type')
    action = str(step.get('action') or '').lower()
    if et == 'EK' and action in ('key down', 'key up'):
        return ('EK', step.get('vk'), action[-3:])
    if et == 'EM':
        for btn in ('left', 'right', 'middle'):
            if action == 'mouse %s down' % btn:
                return ('EM', btn, 'down')
            if action == 'mouse %s up' % btn:
                return ('EM', btn, 'up')
    return None


def infer_groups(steps):
    """给相邻的「按下 + 抬起」补上组合标记（读旧脚本时用，保证老文件也有分组）"""
    i = 0
    while i < len(steps) - 1:
        a = _pair_base(steps[i])
        b = _pair_base(steps[i + 1])
        if (a and b and a[:-1] == b[:-1] and a[-1] == 'down' and b[-1] == 'up'
                and not steps[i].get('group')):
            gid = new_group_id()
            steps[i]['group'] = gid
            steps[i + 1]['group'] = gid
            i += 2
        else:
            i += 1
    return steps


# ------------------------------------------------------------ 脚本解析 ----

def strip_comment(line):
    """去掉行内 // 注释，但跳过字符串里的 //（否则文字里的网址会被截断）。

    同时支持双引号和单引号字符串（JSON5 允许单引号）。
    """
    quote = None          # 当前所在字符串的引号：'"' / "'" / None
    escaped = False
    i = 0
    while i < len(line):
        ch = line[i]
        if quote:
            if escaped:
                escaped = False
            elif ch == '\\':
                escaped = True
            elif ch == quote:
                quote = None
        else:
            if ch in ('"', "'"):
                quote = ch
            elif ch == '/' and i + 1 < len(line) and line[i + 1] == '/':
                return line[:i]
        i += 1
    return line


def loads_tolerant(text):
    """先按标准 JSON 解析，失败再按 json5 的常见写法修补（无引号键 / 尾逗号）"""
    text = '\n'.join(strip_comment(ln) for ln in text.splitlines())
    try:
        return json.loads(text)
    except Exception:
        pass
    fixed = re.sub(r'([{,]\s*)([A-Za-z_][A-Za-z0-9_]*)\s*:', r'\1"\2":', text)
    fixed = re.sub(r',(\s*[}\]])', r'\1', fixed)
    return json.loads(fixed)


def legacy_scripts_to_list(items):
    """旧版 {scripts:[{delay,event_type,action_type,action}]} -> v5 的数组项"""
    out = []
    for it in items:
        if not isinstance(it, dict):
            continue
        out.append([
            it.get('delay') or 0,
            it.get('event_type') or 'EM',
            it.get('action_type') or it.get('message') or 'mouse move',
            it.get('action'),
        ])
    return out


def _action_to_xy(action, sw, sh):
    """把 EM 的 action 拆成 (x, y, current)"""
    if not isinstance(action, (list, tuple)) or len(action) < 2:
        return 0, 0, False
    ax, ay = action[0], action[1]
    if isinstance(ax, bool):
        return int(ax), int(ay), False
    if isinstance(ax, (int, float)) and ax < 0:
        return 0, 0, True                     # [-1, -1] 表示当前位置
    if isinstance(ax, str):
        return percent_to_px(ax, sw), percent_to_px(ay, sh), False
    return int(ax), int(ay), False


def _key_action_to_fields(action, step):
    if isinstance(action, (list, tuple)) and len(action) >= 2:
        vk = int(action[0])
        info = KEY_BY_CODE.get(vk)
        step['vk'] = vk
        step['key'] = info[1] if info else str(action[1])
        step['extended'] = int(info[3]) if info else (int(action[2]) if len(action) > 2 else 0)
    return step


def v5_list_to_steps(items, sw, sh):
    """v5 数组项 -> GUI 的步骤列表"""
    steps = []
    for item in items:
        if not isinstance(item, (list, tuple)) or len(item) < 4:
            continue
        delay, et, msg, action = item[0], str(item[1]).upper(), str(item[2]).lower(), item[3]
        s = new_step('EM', sw, sh)
        s['event_type'] = et
        s['action'] = msg
        s['delay'] = int(delay or 0)
        if et == 'EM':
            s['x'], s['y'], s['current'] = _action_to_xy(action, sw, sh)
        elif et == 'EK':
            _key_action_to_fields(action, s)
        else:
            s['text'] = action if isinstance(action, str) else str(action)
            s['action'] = 'input'
        steps.append(s)
    return infer_groups(steps)


def load_script(path, sw, sh):
    """读取脚本文件，自动识别 v5 数组格式与旧版 json5 格式

    ``// 注释`` 行会被还原成注释步骤（按"一行一个事件"的约定对位）；
    识别不了对位关系时（比如手工改乱的多行格式）注释会被忽略，不影响读取。
    """
    with open(path, 'r', encoding='utf-8', errors='replace') as f:
        raw = f.read()

    # 先把独立成行的 // 注释抓出来，再解析剩下的 JSON
    event_re = re.compile(r'^\[.*\]\s*,?\s*$')
    pending = []
    comment_slots = []          # 与事件顺序对齐：每个事件前面挂着的注释
    code_lines = []
    for ln in raw.splitlines():
        s = ln.strip()
        if s.startswith('//'):
            pending.append(s.lstrip('/').strip())
            continue
        code_lines.append(ln)
        if event_re.match(s):
            comment_slots.append(pending)
            pending = []

    data = loads_tolerant('\n'.join(code_lines))
    if isinstance(data, dict) and 'scripts' in data:
        data = legacy_scripts_to_list(data['scripts'])
    if not isinstance(data, list):
        raise ValueError('无法识别的脚本格式')
    if data and isinstance(data[0], str):      # 第一个元素可能是插件名
        data = data[1:]
    steps = v5_list_to_steps(data, sw, sh)

    if len(comment_slots) == len(steps):       # 对得上号才还原注释
        out = []
        for texts, step in zip(comment_slots, steps):
            out.extend(new_comment_step(t) for t in texts if t)
            out.append(step)
        return out
    return steps
