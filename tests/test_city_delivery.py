"""同城派送选单与停止条件。不连接控制器，也不读取游戏截图。"""

import sys
import unittest
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np


def load_delivery():
    # 与钱包任务的测试一样，隔离动作注册，避免切换 MaaFramework 的原生库。
    agent = Path(__file__).resolve().parents[1] / "agent"
    spec = spec_from_file_location("city_delivery", agent / "custom/action/city_delivery.py")
    module = module_from_spec(spec)
    stub = SimpleNamespace(AgentServer=SimpleNamespace(custom_action=lambda name: lambda cls: cls))
    name = "maa.agent.agent_server"
    previous = sys.modules.get(name)
    sys.modules[name] = stub
    try:
        with patch.object(sys, "path", [str(agent), *sys.path]):
            spec.loader.exec_module(module)
    finally:
        if previous is None:
            del sys.modules[name]
        else:
            sys.modules[name] = previous
    return module


delivery = load_delivery()


class CityDeliveryTest(unittest.TestCase):
    def setUp(self):
        log = patch.object(delivery, "logger")
        log.start()
        self.addCleanup(log.stop)
        self.ctx = Mock()
        self.ctx.tasker.stopping = False
        self.task = delivery.Delivery(self.ctx)
        self.task.act = Mock()
        self.img = np.zeros((720, 1280, 3), dtype=np.uint8)
        self.frame = delivery.Frame(self.ctx, self.img)
        self.frame.read = Mock(return_value=[])

    def add_stars(self, y, count):
        for i in range(count):
            x = round(99 + 18.6 * i)
            self.img[y - 5 : y + 6, x - 5 : x + 6] = (0, 175, 245)

    def test_completed_row_does_not_hide_another_five_star_order(self):
        self.add_stars(166, 5)
        self.add_stars(243, 3)
        self.add_stars(320, 5)
        self.frame.read.return_value = [("已完成", (266, 176))]
        _, candidate = self.task.find_order(self.frame, set())
        self.assertEqual(candidate, (5, 320))
        self.task.act.assert_not_called()

    def test_completed_detail_with_white_border_and_missing_list_label(self):
        self.add_stars(513, 5)
        self.img[474:513, 23:27] = 245
        self.frame.detail_stars = Mock(return_value=5)
        self.frame.text = Mock(return_value="已完成")
        _, candidate = self.task.best_order(self.frame)
        self.assertIsNone(candidate)
        self.task.act.assert_not_called()

    def test_tracking_is_not_enough_to_exclude_normal_orders(self):
        self.frame.text = Mock(return_value="追踪")
        self.assertIsNone(self.frame.unavailable_reason())
        self.frame.read.return_value = [("特殊订单", (1025, 133))]
        self.assertIsNotNone(self.frame.unavailable_reason())

    def test_scrollbar_remains_detectable_after_dimming(self):
        self.img[270:476, 303:309] = 155
        self.assertEqual(delivery.thumb(self.img), (306, 270, 206))

    def test_full_notice_precedes_any_click(self):
        self.frame.text = Mock(return_value="同时派遣数量已达上限")
        with self.assertRaisesRegex(delivery.Done, "full"):
            self.frame.check_notice()
        self.task.act.assert_not_called()

    def test_only_unavailable_orders_use_one_free_refresh(self):
        self.add_stars(513, 5)
        self.img[565:578, 53:97] = 220
        self.frame.read.return_value = [("已完成", (266, 523))]
        self.frame.order_complete = Mock(return_value=None)
        self.frame.board = Mock(return_value=True)
        self.frame.active_tab = Mock(return_value=True)
        self.frame.find = Mock(return_value=(166, 573))
        self.frame.text = Mock(side_effect=["刷新：1/1", "刷新：0/1"])
        self.task.wait = Mock(return_value=self.frame)
        with patch.object(delivery, "PrintT"), self.assertRaisesRegex(delivery.Done, "empty"):
            self.task.dispatch()
        self.task.act.assert_called_once_with(self.frame, (166, 573))

    def test_unchanged_refresh_count_does_not_spend_again(self):
        self.img[565:578, 53:97] = 220
        self.frame.text = Mock(return_value="刷新：1/1")
        self.task.last_refresh = 1
        with self.assertRaisesRegex(RuntimeError, "counter"):
            self.task.refresh(self.frame)
        self.task.act.assert_not_called()

    def test_stop_before_input(self):
        self.ctx.tasker.stopping = True
        with self.assertRaises(delivery.Interrupted):
            delivery.Delivery(self.ctx).act(self.frame, (166, 573))
        self.ctx.tasker.controller.post_click.assert_not_called()


if __name__ == "__main__":
    unittest.main()
