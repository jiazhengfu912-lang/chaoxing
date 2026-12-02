# -*- coding: utf-8 -*-
"""全部重看进度的持久化和隔离测试，不访问平台。"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from api.replay_progress import ReplayProgress


class ReplayProgressTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "replay.sqlite3"
        self.store = ReplayProgress(self.path)
        self.course = {"courseId": "course-1", "clazzId": "class-1"}
        self.job = {"objectid": "object-1", "jobid": "job-1", "mid": "mid-1"}
        self.info = {"knowledgeid": "chapter-1"}
        self.key = self.store.key("user-1", self.course, self.job, self.info)

    def test_reopen_preserves_checkpoint_and_completion(self):
        self.assertEqual(self.store.load(self.key, 100), (0, False))
        self.store.save(self.key, 100, 40, False)
        reopened = ReplayProgress(self.path)
        self.assertEqual(reopened.load(self.key, 100), (40, False))
        reopened.save(self.key, 100, 100, True)
        self.assertEqual(ReplayProgress(self.path).load(self.key, 100), (100, True))

    def test_different_account_course_class_chapter_video_are_isolated(self):
        self.store.save(self.key, 100, 100, True)
        variants = [
            ("user-2", self.course, self.job, self.info),
            ("user-1", dict(self.course, courseId="course-2"), self.job, self.info),
            ("user-1", dict(self.course, clazzId="class-2"), self.job, self.info),
            ("user-1", self.course, self.job, {"knowledgeid": "chapter-2"}),
            ("user-1", self.course, dict(self.job, objectid="object-2"), self.info),
        ]
        for args in variants:
            with self.subTest(args=args):
                self.assertEqual(self.store.load(self.store.key(*args), 100), (0, False))

    def test_duration_change_requires_new_replay(self):
        self.store.save(self.key, 100, 100, True)
        self.assertEqual(self.store.load(self.key, 200), (0, False))
        self.store.save(self.key, 200, 30, False)
        self.assertEqual(self.store.load(self.key, 200), (30, False))

    def test_late_checkpoint_does_not_erase_completed_state(self):
        self.store.save(self.key, 100, 100, True)
        ReplayProgress(self.path).save(self.key, 100, 40, False)
        self.assertEqual(self.store.load(self.key, 100), (100, True))

    def test_reset_only_selected_account_and_course_class(self):
        other = self.store.key("user-2", self.course, self.job, self.info)
        other_class = self.store.key("user-1", dict(self.course, clazzId="class-2"), self.job, self.info)
        other_course = self.store.key("user-1", dict(self.course, courseId="course-2"), self.job, self.info)
        for key in (self.key, other, other_class, other_course):
            self.store.save(key, 100, 100, True)
        self.store.reset_courses("user-1", [self.course])
        self.assertEqual(self.store.load(self.key, 100), (0, False))
        for key in (other, other_class, other_course):
            self.assertEqual(self.store.load(key, 100), (100, True))

    def test_parallel_writes_keep_every_video(self):
        keys = [self.store.key("user-1", self.course, dict(self.job, objectid=str(i)), self.info)
                for i in range(12)]
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(lambda key: self.store.save(key, 100, 40, False), keys))
        for key in keys:
            self.assertEqual(ReplayProgress(self.path).load(key, 100), (40, False))


if __name__ == "__main__":
    unittest.main()
