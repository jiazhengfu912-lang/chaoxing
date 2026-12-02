# -*- coding: utf-8 -*-
"""回归测试：非任务视频播放到结尾后必须退出并处理下一个任务。"""
import json
import os
import sqlite3
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from api.base import Chaoxing, SessionManager, StudyResult  # noqa: E402


class _Response:
    def __init__(self, data):
        self.status_code = 200
        self._data = data
        self.text = json.dumps(data)
        self.url = "https://example.invalid/progress"

    def json(self):
        return self._data


class _Session:
    def __init__(self, has_job_limit=False, max_progress_requests=2, duration=10):
        self.headers = {}
        self.cookies = {}
        self.progress_params = []
        self.has_job_limit = has_job_limit
        self.max_progress_requests = max_progress_requests
        self.duration = duration

    def get(self, url, params=None, headers=None):
        if "/ananas/status/" in url:
            return _Response(
                {
                    "status": "success",
                    "dtoken": "dtoken",
                    "crc": "crc",
                    "key": "key",
                    "duration": self.duration,
                }
            )

        self.progress_params.append(dict(params or {}))
        if len(self.progress_params) > self.max_progress_requests:
            raise AssertionError("视频到达 100% 后仍在重复上报")
        return _Response(
            {
                "isPassed": False,
                "videoTimeLimit": False,
                "hasJobLimit": self.has_job_limit,
            }
        )


class _AlwaysPassedSession(_Session):
    def get(self, url, params=None, headers=None):
        if "/ananas/status/" in url:
            return super().get(url, params=params, headers=headers)

        self.progress_params.append(dict(params or {}))
        return _Response(
            {
                "isPassed": True,
                "videoTimeLimit": False,
                "hasJobLimit": False,
            }
        )


class _ProgressBar:
    def __init__(self):
        self.n = 0
        self.leave = False

    def refresh(self):
        return None

    def close(self):
        return None


class VideoCompletionTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.progress_path = Path(self.temp.name) / "replay.sqlite3"
        self.chaoxing = Chaoxing(replay_progress_path=self.progress_path)
        self.course = {
            "clazzId": "class-1",
            "courseId": "course-1",
            "cpi": "cpi-1",
        }
        self.job = {
            "type": "video",
            "jobid": "",
            "name": "非任务视频.mp4",
            "otherinfo": "nodeId_1-cpi_1-rt_d",
            "objectid": "object-1",
            "playTime": 10_000,
            "rt": "0.9",
            "videoFaceCaptureEnc": "",
            "attDuration": "",
            "attDurationEnc": "",
        }

    def test_instant_completion_probe_does_not_skip_non_task_video(self):
        session = _Session()
        with patch.object(self.chaoxing.video_log_limiter, "limit_rate"), patch.object(
            self.chaoxing, "get_uid", return_value="user-1"
        ):
            passed, state = self.chaoxing.video_progress_log(
                session,
                self.course,
                self.job,
                {},
                "dtoken",
                10,
                10,
                _isdrag=4,
            )

        self.assertFalse(passed)
        self.assertEqual(state, 200)

    def test_zero_progress_video_must_play_before_accepting_passed_state(self):
        session = _AlwaysPassedSession()
        zero_progress_job = dict(self.job, playTime=0)
        clock = Mock()
        clock.time.side_effect = (float(tick) for tick in range(0, 1000, 10))
        with patch.object(SessionManager, "get_session", return_value=session), patch.object(
            self.chaoxing.video_log_limiter, "limit_rate"
        ), patch.object(self.chaoxing, "get_uid", return_value="user-1"), patch(
            "api.base.time", clock
        ), patch(
            "api.base.tqdm", return_value=_ProgressBar()
        ):
            result = self.chaoxing.study_video(
                self.course,
                zero_progress_job,
                {},
                _speed=1.0,
                _type="Video",
            )

        self.assertEqual(result, StudyResult.SUCCESS)
        self.assertEqual(
            [params["isdrag"] for params in session.progress_params],
            [3],
        )

    def test_force_full_playback_ignores_early_passed_state_until_video_end(self):
        session = _AlwaysPassedSession(duration=100)
        replay_job = dict(self.job, playTime=90_000)
        clock = Mock()
        clock.time.side_effect = (float(tick) for tick in range(0, 1000, 10))
        with patch.object(SessionManager, "get_session", return_value=session), patch.object(
            self.chaoxing.video_log_limiter, "limit_rate"
        ), patch.object(self.chaoxing, "get_uid", return_value="user-1"), patch(
            "api.base.time", clock
        ), patch(
            "api.base.random.uniform", return_value=30
        ), patch(
            "api.base.tqdm", return_value=_ProgressBar()
        ):
            result = self.chaoxing.study_video(
                self.course,
                replay_job,
                {},
                _speed=1.0,
                _type="Video",
                _force_full_playback=True,
            )

        self.assertEqual(result, StudyResult.SUCCESS)
        reported_times = [params["playingTime"] for params in session.progress_params]
        self.assertGreater(len(reported_times), 1)
        self.assertLess(reported_times[0], 100)
        self.assertEqual(reported_times[-1], 100)

    def test_non_task_video_returns_after_real_playback_reaches_end(self):
        session = _Session()
        with patch.object(SessionManager, "get_session", return_value=session), patch.object(
            self.chaoxing.video_log_limiter, "limit_rate"
        ), patch.object(self.chaoxing, "get_uid", return_value="user-1"), patch(
            "api.base.time.sleep", return_value=None
        ), patch("api.base.tqdm", return_value=_ProgressBar()):
            result = self.chaoxing.study_video(
                self.course,
                self.job,
                {},
                _speed=1.0,
                _type="Video",
            )

        self.assertEqual(result, StudyResult.SUCCESS)
        self.assertEqual(
            [params["isdrag"] for params in session.progress_params],
            [4, 3],
        )

    def test_formal_video_stops_after_bounded_final_confirmations(self):
        session = _Session(has_job_limit=True, max_progress_requests=4)
        formal_job = dict(self.job, jobid="video-job-1")
        with patch.object(SessionManager, "get_session", return_value=session), patch.object(
            self.chaoxing.video_log_limiter, "limit_rate"
        ), patch.object(self.chaoxing, "get_uid", return_value="user-1"), patch(
            "api.base.time.sleep", return_value=None
        ), patch("api.base.tqdm", return_value=_ProgressBar()):
            result = self.chaoxing.study_video(
                self.course,
                formal_job,
                {},
                _speed=1.0,
                _type="Video",
            )

        self.assertEqual(result, StudyResult.TIMEOUT)
        self.assertEqual(len(session.progress_params), 4)

    def _run_replay(self, session, speed=1.0):
        clock = Mock()
        clock.time.side_effect = (float(tick) for tick in range(0, 2000, 10))
        with patch.object(SessionManager, "get_session", return_value=session), patch.object(
            self.chaoxing.video_log_limiter, "limit_rate"
        ), patch.object(self.chaoxing, "get_uid", return_value="user-1"), patch(
            "api.base.time", clock
        ), patch("api.base.random.uniform", return_value=30), patch(
            "api.base.tqdm", return_value=_ProgressBar()
        ):
            return self.chaoxing.study_video(
                self.course, self.job, {}, _speed=speed, _force_full_playback=True
            )

    def test_legacy_speed_argument_does_not_accelerate_video_progress(self):
        session = _AlwaysPassedSession(duration=100)
        self.assertEqual(self._run_replay(session, speed=2.0), StudyResult.SUCCESS)
        self.assertEqual(session.progress_params[0]["playingTime"], 30)
        self.assertEqual(session.progress_params[-1]["playingTime"], 100)

    def test_interruption_reopens_at_last_successful_report_then_skips_completed_video(self):
        session = _AlwaysPassedSession(duration=100)
        original_get = session.get

        def interrupt_second_report(url, **kwargs):
            if "/ananas/status/" not in url and len(session.progress_params) == 1:
                raise KeyboardInterrupt()
            return original_get(url, **kwargs)

        with patch.object(session, "get", side_effect=interrupt_second_report):
            with self.assertRaises(KeyboardInterrupt):
                self._run_replay(session)

        key = self.chaoxing.replay_progress.key("user-1", self.course, self.job, {})
        checkpoint = session.progress_params[0]["playingTime"]
        self.assertEqual(checkpoint, 30)
        self.assertLess(checkpoint, 100)
        self.assertEqual(self.chaoxing.replay_progress.load(key, 100), (checkpoint, False))

        # 新实例模拟关掉脚本后重新启动；平台仍报告旧的完成状态。
        self.chaoxing = Chaoxing(replay_progress_path=self.progress_path)
        resumed = _AlwaysPassedSession(duration=100)
        with patch("api.base.logger.info") as log_info:
            self.assertEqual(self._run_replay(resumed), StudyResult.SUCCESS)
        log_info.assert_any_call(
            "全部重看模式：从本地检查点 {}s 继续观看：{}", checkpoint, self.job["name"]
        )
        self.assertGreater(resumed.progress_params[0]["playingTime"], checkpoint)
        self.assertEqual(resumed.progress_params[-1]["playingTime"], 100)
        self.assertEqual(self.chaoxing.replay_progress.load(key, 100), (100, True))

        self.chaoxing = Chaoxing(replay_progress_path=self.progress_path)
        completed = _AlwaysPassedSession(duration=100)
        self.assertEqual(self._run_replay(completed), StudyResult.SUCCESS)
        self.assertEqual(completed.progress_params, [])

    def test_normal_mode_does_not_read_or_write_replay_records(self):
        with patch.object(self.chaoxing.replay_progress, "load") as load, patch.object(
            self.chaoxing.replay_progress, "save"
        ) as save:
            self.test_zero_progress_video_must_play_before_accepting_passed_state()
        load.assert_not_called()
        save.assert_not_called()
        self.assertFalse(self.progress_path.exists())

    def test_failed_report_does_not_record_completion(self):
        session = _AlwaysPassedSession(duration=100)
        with patch.object(self.chaoxing, "video_progress_log", return_value=(False, 500)):
            self.assertEqual(self._run_replay(session), StudyResult.ERROR)
        key = self.chaoxing.replay_progress.key("user-1", self.course, self.job, {})
        self.assertEqual(self.chaoxing.replay_progress.load(key, 100), (0, False))

    def test_endpoint_without_confirmation_is_not_saved_as_completed(self):
        session = _Session(has_job_limit=True, duration=100, max_progress_requests=10)
        self.assertEqual(self._run_replay(session), StudyResult.TIMEOUT)
        key = self.chaoxing.replay_progress.key("user-1", self.course, self.job, {})
        self.assertEqual(self.chaoxing.replay_progress.load(key, 100), (100, False))

    def test_checkpoint_write_failure_does_not_report_success(self):
        session = _AlwaysPassedSession(duration=100)
        with patch.object(self.chaoxing.replay_progress, "save", side_effect=sqlite3.OperationalError("disk full")):
            self.assertEqual(self._run_replay(session), StudyResult.ERROR)

    def test_checkpoint_read_failure_does_not_silently_restart(self):
        session = _AlwaysPassedSession(duration=100)
        with patch.object(self.chaoxing.replay_progress, "load", side_effect=sqlite3.DatabaseError("corrupt")):
            self.assertEqual(self._run_replay(session), StudyResult.ERROR)
        self.assertEqual(session.progress_params, [])


if __name__ == "__main__":
    unittest.main()
