# -*- coding: utf-8 -*-
"""回归测试：课程选择匹配、多课程顺序执行、音频识别与 403/验证码处理。"""
import json
import os
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import main  # noqa: E402
from api.base import Chaoxing, SessionManager, StudyResult, infer_media_type  # noqa: E402
from api.captcha import CxCaptcha  # noqa: E402
from api.config import GlobalConst as gc  # noqa: E402
from api.decode import decode_course_card  # noqa: E402
from api.exceptions import InputFormatError  # noqa: E402


class CourseSelectionTestCase(unittest.TestCase):
    def setUp(self):
        main.logger.remove()
        self.courses = [
            {"courseId": "100001", "clazzId": "200001", "cpi": "9001", "title": "示例课程A", "teacher": "王老师"},
            {"courseId": "100002", "clazzId": "200002", "cpi": "9001", "title": "示例俱乐部", "teacher": "张教练", "desc": "周一上午班"},
            {"courseId": "100002", "clazzId": "200003", "cpi": "9001", "title": "示例俱乐部", "teacher": "李教练", "desc": "周三下午班"},
            {"courseId": "100003", "clazzId": "200004", "cpi": "9001", "title": "示例课程B"},
        ]

    def test_whitespace_chinese_commas_and_selection_order_are_respected(self):
        selected = main.filter_courses(self.courses, [" 100003 ， 100001 "])
        self.assertEqual(
            [(c["courseId"], c["clazzId"]) for c in selected],
            [("100003", "200004"), ("100001", "200001")],
        )

    def test_single_clazz_selection_with_colon(self):
        selected = main.filter_courses(self.courses, ["100002:200003"])
        self.assertEqual(
            [(c["courseId"], c["clazzId"]) for c in selected],
            [("100002", "200003")],
        )

    def test_direct_clazz_id_selects_exact_class(self):
        selected = main.filter_courses(self.courses, ["200003"])
        self.assertEqual(
            [(c["courseId"], c["clazzId"]) for c in selected],
            [("100002", "200003")],
        )

    def test_interactive_index_selects_exact_class_and_prints_teacher_desc(self):
        with patch("builtins.input", return_value="3"), patch("builtins.print") as print_mock:
            selected = main.filter_courses(self.courses, None)
        self.assertEqual(
            [(c["courseId"], c["clazzId"]) for c in selected],
            [("100002", "200003")],
        )
        printed = "\n".join(" ".join(str(a) for a in call.args) for call in print_mock.call_args_list)
        self.assertIn("[3]", printed)
        self.assertIn("李教练", printed)
        self.assertIn("周三下午班", printed)

    def test_interactive_multi_clazz_course_id_prompts_to_narrow_class(self):
        with patch("builtins.input", side_effect=["100002", "2"]), patch("builtins.print"):
            selected = main.filter_courses(self.courses, None)
        self.assertEqual(
            [(c["courseId"], c["clazzId"]) for c in selected],
            [("100002", "200003")],
        )

    def test_interactive_multi_clazz_course_id_can_pick_by_clazz_id_or_all(self):
        with patch("builtins.input", side_effect=["100002", "200002"]), patch("builtins.print"):
            selected_one = main.filter_courses(self.courses, None)
        self.assertEqual(
            [(c["courseId"], c["clazzId"]) for c in selected_one],
            [("100002", "200002")],
        )

        with patch("builtins.input", side_effect=["100002", ""]), patch("builtins.print"):
            selected_all = main.filter_courses(self.courses, None)
        self.assertEqual(
            [(c["courseId"], c["clazzId"]) for c in selected_all],
            [("100002", "200002"), ("100002", "200003")],
        )

    def test_unmatched_non_interactive_course_list_does_not_fallback_to_all(self):
        with self.assertRaises(InputFormatError) as ctx:
            main.filter_courses(self.courses, ["999999999"])
        self.assertIn("999999999", str(ctx.exception))

    def test_non_interactive_small_number_does_not_match_list_index(self):
        with self.assertRaises(InputFormatError):
            main.filter_courses(self.courses, ["1"])

    def test_interactive_unmatched_input_reprompts_instead_of_watching_all(self):
        with patch("builtins.input", side_effect=["999999999", " 100001 "]), patch("builtins.print"):
            selected = main.filter_courses(self.courses, None)
        self.assertEqual(
            [(c["courseId"], c["clazzId"]) for c in selected],
            [("100001", "200001")],
        )

    def test_interactive_blank_input_returns_deduplicated_all_courses(self):
        duplicated = self.courses + [self.courses[0]]
        with patch("builtins.input", return_value=""), patch("builtins.print"):
            selected = main.filter_courses(duplicated, None)
        self.assertEqual(len(selected), 4)

    def test_empty_course_catalog_returns_empty_list(self):
        self.assertEqual(main.filter_courses([], ["100001"]), [])

    def test_interactive_partial_match_prompts_confirmation(self):
        with patch("builtins.input", side_effect=["100001,999999999", "n"]), patch("builtins.print"):
            selected = main.filter_courses(self.courses, None)
        self.assertEqual(
            [(c["courseId"], c["clazzId"]) for c in selected],
            [("100001", "200001")],
        )

    def test_main_executes_selected_courses_sequentially_without_interleaving(self):
        execution_order = []

        class FakeChaoxing:
            def __init__(self):
                self.kwargs = {}
                self.tiku = None

            @staticmethod
            def login(**kwargs):
                return {"status": True, "msg": "ok"}

            @staticmethod
            def get_course_list():
                return [
                    {"courseId": "c1", "clazzId": "cl1", "cpi": "1", "title": "课程A"},
                    {"courseId": "c2", "clazzId": "cl2", "cpi": "1", "title": "课程B"},
                ]

            @staticmethod
            def get_course_point(course_id, clazz_id, cpi):
                return {
                    "points": [
                        {"id": f"{course_id}-p1", "title": f"{course_id}-1.1", "has_finished": False},
                        {"id": f"{course_id}-p2", "title": f"{course_id}-1.2", "has_finished": False},
                    ]
                }

        class FakeNotification:
            def config_set(self, config):
                return None

            def get_notification_from_config(self):
                return self

            def init_notification(self):
                return None

            def send(self, message):
                return None

        def record_chapter(chaoxing, course, point, speed, replay_all_videos=False):
            execution_order.append((course["courseId"], point["title"]))
            return main.ChapterResult.SUCCESS

        common_config = {
            "speed": 1.0,
            "jobs": 1,
            "video_mode": "normal",
            "notopen_action": "retry",
            "add_learning_count": False,
            "target_count": 100,
            "course_list": ["c2", "c1"],
            "use_cookies": False,
            "use_tiku": False,
        }

        with patch.object(main.sys, "argv", ["main.py", "-c", "dummy.ini"]), patch.object(
            main, "init_config", return_value=(common_config, {}, {}, None)
        ), patch.object(main, "init_chaoxing", return_value=FakeChaoxing()), patch.object(
            main, "Notification", FakeNotification
        ), patch.object(main, "process_chapter", side_effect=record_chapter):
            main.main()

        self.assertEqual(
            execution_order,
            [
                ("c2", "c2-1.1"),
                ("c2", "c2-1.2"),
                ("c1", "c1-1.1"),
                ("c1", "c1-1.2"),
            ],
        )


class MediaDetectionAnd403TestCase(unittest.TestCase):
    def setUp(self):
        main.logger.remove()

    def test_decode_course_card_preserves_module_and_infers_audio(self):
        payload = {
            "defaults": {"knowledgeid": "1001"},
            "attachments": [
                {
                    "isPassed": False,
                    "job": True,
                    "type": "video",
                    "jobid": "job-audio-1",
                    "mid": "mid-1",
                    "objectId": "obj-audio-1",
                    "otherInfo": "nodeId_1001-cpi_9001-rt_d",
                    "property": {
                        "name": "sample_listening.mp3",
                        "module": "insertaudio",
                    },
                }
            ],
        }
        html = "<script>mArg=" + json.dumps(payload, separators=(",", ":")) + ";</script>"
        jobs, _ = decode_course_card(html)
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["module"], "insertaudio")
        self.assertEqual(infer_media_type(jobs[0]), "Audio")

    def test_process_job_prefers_audio_for_mp3_before_video(self):
        calls = []

        class FakeChaoxing:
            def study_video(self, course, job, job_info, _speed, _type, _force_full_playback=False):
                calls.append(_type)
                return StudyResult.SUCCESS

        job = {
            "type": "video",
            "jobid": "job-audio-1",
            "name": "sample_listening.mp3",
        }
        result = main.process_job(FakeChaoxing(), {"title": "示例课程A"}, job, {}, 1.0)
        self.assertEqual(result, StudyResult.SUCCESS)
        self.assertEqual(calls, ["Audio"])

    def test_study_video_switches_to_audio_when_status_filename_is_audio(self):
        class FakeResp:
            def __init__(self, data):
                self.status_code = 200
                self._data = data
                self.text = json.dumps(data)
                self.url = "https://example.invalid"

            def json(self):
                return self._data

        class FakeSession:
            def __init__(self):
                self.headers = {}
                self.cookies = {}
                self.requests = []

            def get(self, url, params=None, headers=None):
                self.requests.append((url, dict(params or {}), dict(headers or {})))
                if "/ananas/status/" in url:
                    return FakeResp(
                        {
                            "status": "success",
                            "dtoken": "dtoken",
                            "crc": "crc",
                            "key": "key",
                            "duration": 10,
                            "filename": "lesson_audio.mp3",
                        }
                    )
                return FakeResp({"isPassed": True})

        chaoxing = Chaoxing()
        session = FakeSession()
        course = {"clazzId": "c1", "courseId": "co1", "cpi": "cpi1"}
        job = {
            "type": "video",
            "jobid": "j1",
            "name": "课前听力（无扩展名）",
            "otherinfo": "nodeId_1-cpi_1-rt_d",
            "objectid": "obj1",
            "playTime": 0,
            "rt": "0.9",
        }
        clock = Mock()
        clock.time.side_effect = (float(t) for t in range(0, 1000, 15))
        with patch.object(SessionManager, "get_session", return_value=session), patch.object(
            chaoxing.video_log_limiter, "limit_rate"
        ), patch.object(chaoxing, "get_uid", return_value="u1"), patch(
            "api.base.time", clock
        ), patch("api.base.tqdm", return_value=Mock(n=0)):
            result = chaoxing.study_video(course, job, {}, _type="Video")

        self.assertEqual(result, StudyResult.SUCCESS)
        progress_reqs = [r for r in session.requests if "/multimedia/log/" in r[0]]
        self.assertEqual(len(progress_reqs), 1)
        _, params, req_headers = progress_reqs[0]
        self.assertEqual(params["dtype"], "Audio")
        self.assertEqual(req_headers["Referer"], gc.AUDIO_HEADERS["Referer"])

    def test_captcha_submit_disables_redirects_and_detects_302(self):
        fake_session = Mock()
        fake_session.headers = {}
        fake_session.get.side_effect = [
            Mock(status_code=200, headers={"Content-Type": "image/png; charset=utf-8"}, content=b"png"),
            Mock(status_code=302, headers={}),
        ]
        ocr = Mock()
        ocr.classification.return_value = "abcd"
        solver = CxCaptcha("ua", "k=v", ocr=ocr, session_obj=fake_session)
        self.assertTrue(solver.try_pass())
        submit_call = fake_session.get.call_args_list[1]
        self.assertFalse(submit_call.kwargs["allow_redirects"])

    def test_video_progress_log_breaks_early_when_no_captcha_image(self):
        class ForbiddenResp:
            status_code = 403
            text = "<!doctype html><html><head><title>403</title></head></html>"
            url = "https://example.invalid/log"

        class FakeSession:
            headers = {}
            cookies = {}

            def get(self, *args, **kwargs):
                return ForbiddenResp()

        chaoxing = Chaoxing()
        chaoxing._ocr = Mock()
        course = {"clazzId": "c1", "courseId": "co1", "cpi": "cpi1"}
        job = {"jobid": "j1", "objectid": "o1", "otherinfo": "nodeId_1-cpi_1", "rt": "0.9"}

        fake_solver = Mock()
        fake_solver.getCaptcha.return_value = None
        fake_solver.s = Mock(cookies={})
        with patch.object(chaoxing.video_log_limiter, "limit_rate"), patch.object(
            chaoxing, "get_uid", return_value="u1"
        ), patch("api.captcha.CxCaptcha", return_value=fake_solver), patch(
            "api.base.time.sleep"
        ) as sleep_mock:
            passed, state = chaoxing.video_progress_log(
                FakeSession(), course, job, {}, "dtoken", 100, 30
            )

        self.assertFalse(passed)
        self.assertEqual(state, 403)
        self.assertEqual(fake_solver.getCaptcha.call_count, 1)
        sleep_mock.assert_not_called()

    def test_recover_after_forbidden_preserves_live_cookies_and_relogins_if_invalid(self):
        chaoxing = Chaoxing()
        session = Mock()
        session.cookies = {"_uid": "live-uid", "vc3": "live-vc3"}
        refreshed_payload = {"status": "success", "dtoken": "new-dt", "duration": 100}

        with patch.object(SessionManager, "update_cookies") as update_cookies, patch.object(
            chaoxing, "_refresh_video_status", return_value=refreshed_payload
        ) as refresh_status, patch.object(
            chaoxing, "_validate_cookie_session", return_value=False
        ), patch.object(SessionManager, "relogin_if_needed", return_value=True) as relogin:
            result = chaoxing._recover_after_forbidden(session, {"objectid": "o1"}, "Audio")

        self.assertEqual(result, refreshed_payload)
        update_cookies.assert_not_called()
        relogin.assert_called_once_with(chaoxing)
        self.assertEqual(refresh_status.call_count, 2)


if __name__ == "__main__":
    unittest.main()
