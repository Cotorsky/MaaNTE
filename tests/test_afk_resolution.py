"""挂机队列的生命周期测试。无需游戏窗口。"""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "agent"), *sys.path]):
    from utils import afk_resolution as afk


class AfkResolutionTest(unittest.TestCase):
    def setUp(self):
        self.factory = Mock()
        self.sink = afk.AfkResolution({"First", "Second"}, self.factory)
        self.addCleanup(self.sink.close)

    def notify(self, event, number=1, entry="First", hwnd=987):
        self.sink.on_raw_notification(
            None, "Tasker.Task." + event, {"entry": entry, "task_id": number, "uuid": f"{hwnd:016X}"}
        )

    def test_queue_does_not_restore_between_tasks(self):
        self.notify("Starting")
        self.notify("Succeeded")
        previous_timer = self.sink.timer
        self.notify("Starting", 2, "Second")
        self.assertTrue(previous_timer.finished.is_set())
        self.factory.assert_called_once_with(987)
        self.factory.return_value.close.assert_not_called()
        self.notify("Succeeded", 2, "Second")
        self.sink.timer.join(2)
        self.factory.return_value.close.assert_called_once()

    def test_failed_and_stopped_tasks_release_window(self):
        for event in ("Failed", "Stopped"):
            with self.subTest(event=event):
                self.factory.reset_mock()
                self.notify("Starting")
                self.notify(event)
                timer = self.sink.timer
                self.assertIsNotNone(timer)
                timer.join(2)
                self.factory.return_value.close.assert_called_once()

    def test_agent_shutdown_releases_pending_window_once(self):
        self.notify("Starting")
        self.notify("Succeeded")
        self.sink.close()
        self.sink.close()
        self.notify("Starting", 2, "Second")
        self.factory.assert_called_once()
        self.factory.return_value.close.assert_called_once()

    def test_unrelated_tasks_do_not_resize(self):
        self.notify("Starting", entry="RealTimeTaskMain")
        self.notify("Succeeded", entry="RealTimeTaskMain")
        self.factory.assert_not_called()

    def test_switching_window_releases_old_lease(self):
        first = Mock()
        second = Mock()
        self.factory.side_effect = [first, second]
        self.notify("Starting")
        self.notify("Starting", 2, "Second", hwnd=234)
        self.notify("Succeeded")
        first.close.assert_called_once()
        second.close.assert_not_called()
        self.sink.close()
        second.close.assert_called_once()

    def test_scope_ignores_other_controllers_shared_entries_and_realtime(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "config").mkdir()
            (root / "resource/tasks").mkdir(parents=True)
            tasks = [
                {"name": "Cafe", "entry": "First"},
                {"name": "Daily", "entry": "Second"},
                {"name": "Assist", "entry": "Loop", "group": ["RealTimeAssist"]},
                {"name": "Off", "entry": "Disabled"},
            ]
            (root / "resource/tasks/tasks.json").write_text(json.dumps({"task": tasks}), encoding="utf-8")
            queue = [{"taskName": item["name"], "enabled": item["name"] != "Off"} for item in tasks]
            instances = [
                {"name": "挂机任务", "controllerName": "Win32-Front", "tasks": queue},
                {"name": "Other", "controllerName": "Win32-Front", "tasks": [queue[1]]},
                {"name": "Other", "controllerName": "Win32", "tasks": [queue[0]]},
            ]
            (root / "config/mxu-MaaNTE.json").write_text(json.dumps({"instances": instances}), encoding="utf-8")
            self.assertEqual(afk.afk_entries(root, "Win32-Front"), {"First"})
            self.assertEqual(afk.afk_entries(root, "Win32"), set())


if __name__ == "__main__":
    unittest.main()
