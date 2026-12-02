"""题库开关必须控制初始化和做题，而不只是显示菜单。"""
import unittest
from unittest.mock import Mock, mock_open, patch

import main
from api.base import Chaoxing, SessionManager, StudyResult


class TikuOptionsTestCase(unittest.TestCase):
    def setUp(self):
        main.logger.remove()

    def test_login_initialization_does_not_load_question_bank(self):
        with patch.object(main.Tiku, "get_tiku_from_config") as factory:
            client = main.init_chaoxing(
                {"username": "test", "password": "test", "use_tiku": True},
                {"provider": "AI"},
            )
        factory.assert_not_called()
        self.assertTrue(client.tiku.DISABLE)

    def test_disabled_tiku_does_not_load_default_config_initialize_or_request_work(self):
        client = Chaoxing()
        with patch.object(main.Tiku, "get_tiku_from_config") as factory, patch.object(
            main.DummyTiku, "init_tiku"
        ) as initialize, patch.object(SessionManager, "get_session") as session, patch("builtins.input") as prompt:
            main.configure_tiku(client, {"use_tiku": False}, {"provider": "AI", "delay": "bad"})
            self.assertEqual(client.study_work({}, {}, {}), StudyResult.SUCCESS)
        factory.assert_not_called()
        initialize.assert_not_called()
        session.assert_not_called()
        prompt.assert_not_called()
        self.assertTrue(client.tiku.DISABLE)

    def test_enabled_tiku_initializes_existing_provider_and_delay(self):
        client = Chaoxing()
        provider = Mock(DISABLE=False)
        provider._conf = {"provider": "TikuYanxi", "delay": "2"}
        with patch.object(main.Tiku, "get_tiku_from_config", return_value=provider) as factory:
            main.configure_tiku(client, {"use_tiku": True}, {}, config_path="test.ini")
        factory.assert_called_once_with({}, config_path="test.ini")
        provider.init_tiku.assert_called_once()
        self.assertIs(client.tiku, provider)
        self.assertEqual(client.kwargs["query_delay"], 2.0)

    def test_missing_provider_remains_disabled_and_warns(self):
        client = Chaoxing()
        with patch.object(main.Tiku, "get_tiku_from_config", return_value=main.DummyTiku()), patch.object(
            main.DummyTiku, "init_tiku"
        ), patch.object(main.logger, "warning") as warning:
            main.configure_tiku(client, {"use_tiku": True}, {})
        self.assertTrue(client.tiku.DISABLE)
        warning.assert_called_once()

    def test_cli_can_enable_disable_or_default_to_no_tiku(self):
        for flags, expected in (([], False), (["--use-tiku"], True), (["--no-use-tiku"], False)):
            with self.subTest(flags=flags), patch.object(main.sys, "argv", ["main.py", *flags]):
                config, _, _, _ = main.init_config()
            self.assertEqual(config["use_tiku"], expected)

    def test_config_switch_and_cli_override(self):
        for setting, flags, expected in (
            ("true", [], True), ("false", [], False),
            ("true", ["--no-use-tiku"], False), ("false", ["--use-tiku"], True),
        ):
            content = f"[common]\nuse_tiku={setting}\n[tiku]\nprovider=AI\n"
            with self.subTest(setting=setting, flags=flags), patch("builtins.open", mock_open(read_data=content)), patch.object(
                main.sys, "argv", ["main.py", "-c", "test.ini", *flags]
            ), patch("builtins.input") as prompt:
                config, _, _, _ = main.init_config()
            self.assertEqual(config["use_tiku"], expected)
            prompt.assert_not_called()


if __name__ == "__main__":
    unittest.main()
