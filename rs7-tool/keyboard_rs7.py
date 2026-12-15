"""ATK RS7 and RS6 wired protocol. No writes on discovery."""
from contextlib import closing
from dataclasses import dataclass, replace
import hashlib
import time

# Decimal productId values from ATK HUB 3.2.36 ai.filters, excluding boot devices.
MODELS = {
    4909: "RS7 V3 Ultra", 4525: "RS7 V2", 4575: "RS7 V2",
    4252: "RS6", 4253: "RS6", 4254: "RS6", 4584: "RS6", 4450: "RS6", 4586: "RS6",
    4585: "RS6 Ultra", 4451: "RS6 Ultra", 4452: "RS6 Ultra",
    4536: "RS6 SERIES", 4566: "RS6 Ultra", 4587: "RS6 Ultra",
    4537: "RS6 x FLEET18",
    4560: "RS6 Air", 4617: "RS6 Air", 4699: "RS6 Air", 4700: "RS6 Air",
    4815: "RS6 Air", 4874: "RS6 Air ISO", 4756: "RS6 Air Cyber",
    4623: "RS6 Plus", 4862: "RS6 Plus", 4624: "RS6 Ultra Plus",
    4697: "RS6 Cube", 4848: "RS6 Cube", 4912: "RS6 V2",
}
CHUNK = 28
SHIFT = 225
MODES = ("松开即停止", "松开后完成本轮停止", "再次按下后停止",
         "再次按下后完成本轮停止", "再次按下立即重新执行", "无停止条件")
KEYS = {}
for low, high, start in [
    ("abcdefghijklmnopqrstuvwxyz", "ABCDEFGHIJKLMNOPQRSTUVWXYZ", 4),
    ("1234567890", "!@#$%^&*()", 30),
    ("-=[]\\", "_+{}|", 45),
    (";'"+chr(96)+",./", ':"~<>?', 51),
]:
    for i, (a, b) in enumerate(zip(low, high)):
        KEYS[a], KEYS[b] = (start + i, False), (start + i, True)
KEYS[" "] = (44, False)


def encode(text, delay):
    if not text:
        raise ValueError("请先输入要打出的文字。")
    if not 1 <= delay <= 254:
        raise ValueError("动作间隔请填 1 到 254 之间的整数。")
    events = []
    shifted = False
    for pos, char in enumerate(text, 1):
        if char not in KEYS:
            raise ValueError(f"第 {pos} 个字符无法输入。仅支持英文、数字、半角符号和空格。")
        code, needs_shift = KEYS[char]
        if needs_shift != shifted:
            events.append(SHIFT if needs_shift else -SHIFT)
            shifted = needs_shift
        events.extend((code, -code))
    if shifted:
        events.append(-SHIFT)
    return pack_actions([(key, delay if i < len(events)-1 else 0)
                         for i, key in enumerate(events)])


def pack_actions(actions):
    """Positive HID usage means press, negative means release."""
    data = bytearray()
    held = set()
    for i, (key, delay) in enumerate(actions, 1):
        if not 1 <= abs(key) <= 255 or (key > 0) == (abs(key) in held):
            raise ValueError(f"第 {i} 行按键顺序有误。每次按下后都要抬起同一个键。")
        if not 0 <= delay <= 65278 or delay % 256 == 255:
            raise ValueError(f"第 {i} 行的间隔无法存储，请换一个数值。")
        held.symmetric_difference_update([abs(key)])
        data.extend((1, 2 if key > 0 else 3, abs(key), 1, 4,
                     delay % 256 + 1, delay // 256 + 1))
    if held:
        raise ValueError("还有按键未抬起，请补上对应的抬起动作。")
    return bytes(data)


def unpack_actions(data):
    actions = []
    for i in range(0, len(data), 7):
        part = data[i:i+7]
        if (len(part) != 7 or 0 in part or part[0] != 1 or part[1] not in (2, 3)
                or part[3:5] != bytes([1, 4])):
            raise ValueError("这条指令含有暂不支持的动作，请在 ATK HUB 中编辑。")
        actions.append((part[2] if part[1] == 2 else -part[2],
                        part[5]-1 + (part[6]-1)*256))
    return actions


@dataclass(frozen=True)
class State:
    memory: bytes
    sleep: int
    modes: tuple
    product_id: int

    @property
    def count(self):
        return len(self.modes)

    @property
    def size(self):
        return len(self.memory)

    @property
    def slots(self):
        parts = self.memory.split(b"\0", self.count)
        if not self.count or len(parts) != self.count + 1:
            raise ValueError("快捷指令数据格式不匹配，已停止操作。")
        return parts[:-1]

    @property
    def free(self):
        return self.size - self.count - sum(map(len, self.slots))

    def action_limit(self, index):
        # Each complete press/release pair takes 14 bytes.
        return (self.free + len(self.slots[index])) // 14 * 2

    def edit(self, index, data):
        slots = self.slots
        if not 0 <= index < self.count or b"\0" in data:
            raise ValueError("快捷指令格式错误。")
        slots[index] = data
        packed = b"".join(x + b"\0" for x in slots)
        if len(packed) > self.size:
            raise ValueError(f"空间不足，M{index+1} 最多可保存 {self.action_limit(index)} 个动作。")
        return replace(self, memory=packed.ljust(self.size, b"\0"))


class Keyboard:
    def __init__(self):
        import hid
        matches = [d for d in hid.enumerate(0x373B, 0)
                   if d["product_id"] in MODELS
                   and (d["usage_page"], d["usage"]) == (0xFF60, 0x61)]
        if not matches:
            raise ValueError("请用 USB 数据线连接 RS6 系列、RS7 V3 Ultra 或 RS7 V2，再点「重新连接」。")
        if len(matches) != 1:
            raise ValueError("找到多个配置接口，请只连接要修改的那把键盘。")
        self.path = matches[0]["path"]
        self.product_id = matches[0]["product_id"]

    def request(self, command, body=b""):
        import hid
        with closing(hid.device()) as device:
            device.open_path(self.path)
            if device.write(bytes([0, command]) + body.ljust(31, b"\0")) < 33:
                raise IOError("发送失败")
            reply = bytes(device.read(512, 1500))
        if len(reply) < 32 or reply[0] != command:
            raise IOError("键盘未正确回应")
        return reply[1:32]

    def get(self, prefix):
        result = self.request(2, prefix)
        if not result.startswith(prefix):
            raise IOError("收到其他命令的回应")
        return result[len(prefix):]

    def read(self):
        count = self.request(12)[0]
        size = int.from_bytes(self.request(13)[:2], "big")
        if not count or size < count:
            raise ValueError(f"键盘报告 {count} 个位置、{size} 字节，无法为每个位置分配结束标记。")
        memory = bytearray()
        for i in range(0, size, CHUNK):
            n = min(CHUNK, size - i)
            prefix = i.to_bytes(2, "big") + bytes([n])
            reply = self.request(14, prefix)
            if not reply.startswith(prefix) or len(reply) < 3 + n:
                raise IOError("读取位置不匹配")
            memory.extend(reply[3:3+n])
        modes = tuple(self.get(bytes([150, 77, i]))[:2] for i in range(count))
        state = State(bytes(memory), self.get(bytes([150, 38]))[0], modes, self.product_id)
        state.slots
        return state

    def apply(self, before, after):
        if self.read() != before:
            raise ValueError("键盘设置已变化，请重新连接，确认内容后再保存。")
        if (after.size != before.size or after.count != before.count
                or after.product_id != before.product_id):
            raise ValueError("待保存的配置与当前键盘不匹配。")
        after.slots
        changes = []
        for i in range(0, before.size, CHUNK):
            old, new = before.memory[i:i+CHUNK], after.memory[i:i+CHUNK]
            if old != new:
                prefix = i.to_bytes(2, "big") + bytes([len(new)])
                changes.append((15, prefix + old, prefix + new))
        for index, (old, new) in enumerate(zip(before.modes, after.modes)):
            if old != new:
                if len(new) != 2 or not 1 <= new[0] <= len(MODES) or not new[1]:
                    raise ValueError("请检查启动方式和执行次数。")
                prefix = bytes([150, 77, index])
                changes.append((3, prefix + old, prefix + new))
        if before.sleep != after.sleep:
            changes.append((3, bytes([150, 38, before.sleep]), bytes([150, 38, after.sleep])))
        undo = []
        try:
            for command, old, new in changes:
                undo.append((command, old))
                self.request(command, new)
            for delay in (0.3, 1.5):
                time.sleep(delay)
                if self.read() != after:
                    raise IOError("读回不匹配")
        except Exception:
            for command, old in undo:
                try:
                    self.request(command, old)
                except Exception:
                    continue
            try:
                restored = self.read() == before
            except Exception:
                restored = False
            if restored:
                raise ValueError("保存失败，已核对并恢复原设置。请关闭 ATK HUB 后重试。") from None
            raise ValueError("无法确认是否已恢复。请重新连接，检查各项设置，必要时从备份恢复。") from None
        return after


def backup_header(state):
    # Legacy backups have an implicit layout. Include both dimensions for other layouts.
    layout = "v1" if (state.count, state.size) == (8, 1498) else f"v2-{state.count}-{state.size}:"
    return f"RS7-{state.product_id:04X}-{layout}".encode("ascii")


def backup(state):
    data = backup_header(state) + bytes([state.sleep]) + b"".join(state.modes) + state.memory
    return data + hashlib.sha256(data).digest()


def restore(blob, current):
    data, digest = blob[:-32], blob[-32:]
    header = backup_header(current)
    if (len(blob) != len(backup(current)) or not data.startswith(header)
            or hashlib.sha256(data).digest() != digest):
        raise ValueError("备份损坏，或产品编号、位置数、容量与当前键盘不符。")
    if data[len(header)+1:-current.size] != b"".join(current.modes):
        raise ValueError("播放方式与备份时不同。请先在 ATK HUB 恢复各指令原来的播放方式。")
    result = replace(current, memory=data[-current.size:], sleep=data[len(header)])
    result.slots
    return result
