import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch
import local_series as q


class QueueTest(unittest.TestCase):
    def test_switch_only_at_boundary(self):
        obj = q.fresh(3, 10)
        opt = q.config("BY", "flex")
        self.assertEqual(q.next_case(obj, opt), (0, 10, "flex", "B", "B", 0))
        obj["rows"].append({"result": "胜"})
        self.assertEqual(q.next_case(obj, opt), (1, 11, "flex", "Y", "Y", 0))
        self.assertEqual(
            q.next_case(obj, q.config("B", "swift")), (1, 11, "swift", "B", "Y", 0)
        )
        obj["rows"].append({"result": "平"})
        self.assertEqual(q.next_case(obj, opt), (2, 12, "flex", "B", "B", 1))
        obj["rows"].append({"result": "负"})
        with self.assertRaises(ValueError):
            q.next_case(obj, opt)

    def test_resume(self):
        with TemporaryDirectory() as root:
            state = Path(root) / "state.json"
            page = Path(root) / "score.html"
            obj = q.fresh(4, 550)
            with patch.multiple(q, STATE=state, PAGE=page):
                q.publish(obj, "加载引擎和模型")
                obj["rows"].append(
                    dict(
                        result="平",
                        rounds=49,
                        moves=[50, 2, 1, 0],
                        model="B",
                        rival="Y",
                        team="flex",
                        seat=0,
                        seed=550,
                        ban="",
                        banned="",
                        pick="",
                        vs="",
                    )
                )
                q.publish(obj, "已暂停")
                resumed = q.read(state)
                self.assertEqual(
                    q.next_case(resumed, q.config("Y", "main"))[:2], (1, 551)
                )
                self.assertNotIn("http-equiv", page.read_text(encoding="utf8"))
                self.assertEqual(len(list(Path(root).iterdir())), 2)

    def test_bad_config(self):
        for args in [("", "main"), ("Z", "main"), ("BY", "?")]:
            with self.assertRaises(ValueError):
                q.config(*args)
        for n in (0, 1001):
            with self.assertRaises(ValueError):
                q.fresh(n, 1)


if __name__ == "__main__":
    unittest.main()
