"""Synthetic data only. Tests never open a USB device."""
from dataclasses import replace
import unittest
from unittest.mock import Mock, patch

from keyboard_rs7 import Keyboard, State, backup, encode, restore, pack_actions, unpack_actions


def empty_state(count, size):
    return State(bytes(size), 0, (bytes([1, 1]),) * count, 0x132D)


EMPTY = empty_state(8, 1498)


class DiscoveryTests(unittest.TestCase):
    def discover(self, *devices):
        hid = Mock()
        hid.enumerate.return_value = devices
        with patch.dict("sys.modules", {"hid": hid}):
            keyboard = Keyboard()
        hid.enumerate.assert_called_once_with(0x373B, 0)
        hid.device.assert_not_called()
        return keyboard

    def test_models(self):
        for pid in (0x11AD, 0x11DF, 0x132D, 4252, 4253, 4254, 4450, 4451, 4452, 4536,
                    4537, 4560, 4566, 4584, 4585, 4586, 4587, 4617, 4623, 4624, 4697,
                    4699, 4700, 4756, 4815, 4848, 4862, 4874, 4912):
            with self.subTest(pid=pid):
                device = dict(product_id=pid, usage_page=0xFF60, usage=0x61, path=b"config")
                keyboard = self.discover(dict(device, usage_page=1), dict(device, usage=1),
                                         dict(device, product_id=0xFFFF), device)
                self.assertEqual((keyboard.product_id, keyboard.path), (pid, b"config"))
                fake = Fake(replace(EMPTY, product_id=pid))
                with patch.object(keyboard, "request", fake.request):
                    state = keyboard.read()
                self.assertEqual(state, fake.state)
                blob = backup(state)
                self.assertTrue(blob.startswith(f"RS7-{pid:04X}-v1".encode()))
                self.assertEqual(restore(blob, state), state)
                if pid != 0x132D:
                    with self.assertRaises(ValueError):
                        restore(blob, EMPTY)

    def test_no_unique_interface(self):
        device = dict(product_id=0x11AD, usage_page=0xFF60, usage=0x61, path=b"v2")
        with self.assertRaises(ValueError):
            self.discover(dict(device, product_id=0xFFFF))
        with self.assertRaises(ValueError):
            self.discover(device, dict(device, product_id=0x132D, path=b"v3"))
        with self.assertRaises(ValueError):
            self.discover(device, dict(device, product_id=4252, path=b"rs6"))
        with self.assertRaises(ValueError):
            self.discover(*(dict(device, product_id=pid) for pid in (4625, 8670, 4370)))

    def test_impossible_layout_stops_before_write(self):
        for count, size in [(0, 1024), (8, 7)]:
            dev = Fake()
            with patch.object(dev, "request", side_effect=[bytes([count]), size.to_bytes(2, "big")]):
                with self.assertRaisesRegex(ValueError, "结束标记"):
                    dev.apply(EMPTY, replace(EMPTY, sleep=120))
                self.assertEqual([c.args for c in dev.request.call_args_list], [(12,), (13,)])


class TabTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        from app import App
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest("Tk display unavailable")
        root.withdraw()
        self.addCleanup(root.destroy)
        with patch.object(root, "after", return_value=None):
            app = App(root)
        root.update()
        app.state = EMPTY.edit(0, encode("Hello!", 32))
        app.device = Fake(app.state)
        app.refresh()
        self.assertIsNone(app.editor)
        app.slots[0].invoke()
        self.root, self.app = root, app

    def test_slot_list_resizes(self):
        app = self.app
        app.drop_editor()
        for count in (16, 3, 1):
            app.state = empty_state(count, 1024)
            app.refresh()
            self.root.update()
            self.assertEqual(len(app.slots), count)
            app.slots[-1].invoke()
            self.assertEqual(app.index, count - 1)
            self.assertEqual(app.editor.limit, (1024 - count) // 14 * 2)
            app.drop_editor()

    def test_four_hour_preset(self):
        app = self.app
        app.tabs[1].invoke()
        app.presets[240].invoke()
        self.assertEqual(app.minutes.get(), "240")
        self.assertTrue(app.presets[240].active)
        self.assertEqual(app.device.writes, 0)

    def test_batch_delay(self):
        editor = self.app.editor
        editor.select_all.invoke()
        editor.batch_delay.set("64")
        editor.apply_button.invoke()
        data = unpack_actions(editor.result(0).slots[0])
        self.assertEqual([delay for _, delay in data], [64]*len(editor.items))
        editor.select_all.invoke()
        editor.selected[1].set(True)
        editor.sync_selection()
        editor.batch_delay.set("300")
        editor.apply_button.invoke()
        self.assertEqual([v.get() for v in editor.delays[:3]], ["64","300","64"])
        with patch.object(editor, "warn") as warn:
            editor.batch_delay.set("255")
            editor.apply_button.invoke()
            warn.assert_called_once()
        self.assertEqual(editor.delays[1].get(), "300")
        editor.reset()
        self.assertEqual(editor.result(0), self.app.state)
        self.assertFalse(any(v.get() for v in editor.selected))
        self.assertEqual(self.app.device.writes, 0)

    @patch("tkinter.messagebox.askyesno", return_value=True)
    @patch("keyboard_rs7.time.sleep")
    def test_draft_across_tabs(self, _sleep, _confirm):
        root, app = self.root, self.app
        app.editor.delays[0].set("45")
        app.tabs[1].invoke()
        app.presets[120].invoke()
        self.assertEqual(app.device.writes, 0)
        app.sleep_save.invoke()
        self.wait(root, app)
        app.tabs[0].invoke()
        self.assertEqual(app.editor.delays[0].get(), "45")
        self.assertEqual(app.state.sleep, 120)
        app.editor.save()
        self.wait(root, app)
        self.assertEqual(app.device.state.sleep, 120)
        self.assertEqual(unpack_actions(app.device.state.slots[0])[0][1], 45)

    def wait(self, root, app):
        for _ in range(50):
            if not app.busy:
                return
            root.after(20, root.quit)
            root.mainloop()
        self.fail("UI did not finish the simulated write")


class Fake(Keyboard):
    def __init__(self, state=EMPTY):
        self.product_id = state.product_id
        self.state = state
        self.writes = 0
        self.fail = None

    def request(self, command, body=b""):
        if command == 12:
            return bytes([self.state.count])
        if command == 13:
            return self.state.size.to_bytes(2, "big")
        if command == 2:
            if body == bytes([150, 38]):
                return body + bytes([self.state.sleep])
            assert body[:2] == bytes([150, 77])
            return body + self.state.modes[body[2]]
        if command in (14, 15):
            i = int.from_bytes(body[:2], "big")
            end = i + body[2]
            assert end <= self.state.size and body[2] <= 28
            mem = self.state.memory
            if command == 14:
                return body + mem[i:end]
            self.state = replace(self.state, memory=mem[:i] + body[3:] + mem[end:])
        elif command == 3:
            if body[:2] == bytes([150, 38]):
                self.state = replace(self.state, sleep=body[2])
            else:
                assert body[:2] == bytes([150, 77])
                modes = list(self.state.modes)
                modes[body[2]] = body[3:]
                self.state = replace(self.state, modes=tuple(modes))
        else:
            raise AssertionError("Unknown command")
        self.writes += 1
        if self.writes == self.fail:
            raise IOError("simulated lost reply")
        return body


@patch("keyboard_rs7.time.sleep", lambda _: None)
class Tests(unittest.TestCase):
    def test_dynamic_capacity(self):
        for count, size in [(7, 1498), (8, 1024), (16, 4097), (1, 15), (2, 2)]:
            with self.subTest(count=count, size=size):
                state = empty_state(count, size)
                dev = Fake(state)
                self.assertEqual(dev.read(), state)
                pairs = (size - count) // 14
                self.assertEqual(state.action_limit(0), pairs * 2)
                with self.assertRaises(ValueError):
                    state.edit(0, encode("a" * (pairs + 1), 32))
                if pairs:
                    state = state.edit(count - 1, encode("a" * pairs, 32))
                new = replace(state, sleep=120)
                self.assertEqual(dev.apply(dev.read(), new), new)
                self.assertEqual(restore(backup(new), empty_state(count, size)), new)
                self.assertEqual(new.action_limit(count - 1), pairs * 2)
                if count > 1:
                    self.assertEqual(new.action_limit(0), 0)

    def test_layout_change(self):
        before = empty_state(4, 128)
        other = empty_state(5, 126)
        dev = Fake(before)
        with self.assertRaises(ValueError):
            dev.apply(before, other)
        self.assertEqual(dev.writes, 0)
        with self.assertRaises(ValueError):
            restore(backup(other), before)

    def test_rs6_save(self):
        before = replace(EMPTY, product_id=4252)
        dev = Fake(before)
        after = replace(before.edit(0, encode("Hello!", 32)), sleep=120)
        self.assertEqual(dev.apply(before, after), after)
        self.assertEqual(dev.read(), after)
        self.assertEqual(restore(backup(before), after), before)

    def test_actions(self):
        data = encode("Hello World!", 32)
        self.assertEqual(pack_actions(unpack_actions(data)), data)
        actions = [(225, 300), (5, 65278), (-5, 0), (-225, 0)]
        self.assertEqual(unpack_actions(pack_actions(actions)), actions)
        for invalid in [[(4, 1)], [(-4, 1)], [(4, 255), (-4, 0)], [(4, 1), (4, 1)]]:
            with self.assertRaises(ValueError):
                pack_actions(invalid)
        with self.assertRaises(ValueError):
            unpack_actions(b"abc")

    def test_modes(self):
        new = replace(EMPTY, modes=EMPTY.modes[:-1]+(bytes([2, 3]),))
        dev = Fake()
        self.assertEqual(dev.apply(EMPTY, new), dev.read())
        dev = Fake()
        dev.fail = 1
        with self.assertRaisesRegex(ValueError, "已核对"):
            dev.apply(EMPTY, new)
        self.assertEqual(dev.read(), EMPTY)

    def test_shift(self):
        data = encode("AB!z", 32)
        self.assertEqual(list(data[2::7]), [225, 4, 4, 5, 5, 30, 30, 225, 29, 29])
        self.assertEqual(data[-2:], b"\x01\x01")
        self.assertEqual(data[5], 33)
        self.assertEqual(list(data[1::7]), [2, 2, 3, 2, 3, 2, 3, 3, 2, 3])

    def test_ascii(self):
        self.assertNotIn(0, encode("".join(map(chr, range(32, 127))), 254))
        for text, ms in [("", 32), ("你好", 32), ("a\n", 32), ("b", 255), ("a", 0)]:
            with self.assertRaises(ValueError):
                encode(text, ms)

    def test_size(self):
        self.assertEqual(EMPTY.edit(0, encode("a"*106, 10)).free, 6)
        with self.assertRaises(ValueError):
            EMPTY.edit(0, encode("a"*107, 10))

    def test_edit(self):
        old = EMPTY.edit(7, encode("Demo", 32))
        new = old.edit(0, encode("a"*24, 32))
        self.assertEqual(len(new.slots[0]), 336)
        dev = Fake(old)
        self.assertEqual(dev.apply(old, new), new)
        self.assertEqual(dev.read().slots[7], old.slots[7])
        self.assertEqual(dev.apply(new, new.edit(0, b"")), old)

    def test_stale(self):
        dev = Fake(replace(EMPTY, sleep=30))
        with self.assertRaises(ValueError):
            dev.apply(EMPTY, replace(EMPTY, sleep=60))
        self.assertEqual(dev.writes, 0)

    def test_sleep(self):
        dev = Fake()
        target = replace(EMPTY, sleep=120)
        self.assertEqual(dev.apply(EMPTY, target), target)
        self.assertEqual(dev.writes, 1)

    def test_rollback(self):
        dev = Fake()
        dev.fail = 2
        with self.assertRaisesRegex(ValueError, "已核对"):
            dev.apply(EMPTY, EMPTY.edit(2, encode("Testing", 32)))
        self.assertEqual(dev.read(), EMPTY)

    def test_backup(self):
        data = replace(EMPTY.edit(3, encode("Test", 24)), sleep=90)
        blob = backup(data)
        self.assertEqual(restore(blob, EMPTY), data)
        for bad in [blob[:-1], bytes(len(blob)), blob + b"!"]:
            with self.assertRaises(ValueError):
                restore(bad, EMPTY)
        with self.assertRaises(ValueError):
            restore(blob, replace(EMPTY, modes=(b"\x02\x01",)*8))
