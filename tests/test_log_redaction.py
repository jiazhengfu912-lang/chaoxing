import io
import json
import unittest

from api.log_redaction import redact_record, redact_text, redact_value


class LogRedactionTests(unittest.TestCase):
    def test_real_log_shapes(self):
        secret = 'sensitive-value-42'
        for text in [
            '{"ktoken":"' + secret + '","status":200}',
            'https://service.invalid/image?auth_key=' + secret + '&width=400',
            'Authorization: Bearer ' + secret,
            "{'Cookie': 'session=" + secret + "; other=abc'}",
            'Cookie: session=' + secret + '; other=abc',
            'wifi_password="' + secret + '"',
        ]:
            with self.subTest(text=text):
                self.assertNotIn(secret, redact_text(text))
                self.assertIn('[REDACTED]', redact_text(text))

    def test_diagnostics_remain_valid_json(self):
        text = '{"ktoken":"sensitive-value-42","status":200,"token_count":3}'
        value = json.loads(redact_text(text))
        self.assertEqual(value['status'], 200)
        self.assertEqual(value['token_count'], 3)
        self.assertEqual(value['ktoken'], '[REDACTED]')

    def test_jwt_and_nested_extra(self):
        jwt = 'eyJhbGciOiJub25lIn0.eyJzdWIiOiIxIn0.signature'
        result = redact_value({'nested': [{'token': 'sensitive-value-42', 'url': 'url/' + jwt}], 'status': 200})
        self.assertNotIn(jwt, json.dumps(result))
        self.assertNotIn('sensitive-value-42', json.dumps(result))
        self.assertEqual(result['status'], 200)

    def test_loguru_serialized_output(self):
        from loguru import logger
        stream = io.StringIO()
        logger.remove()
        logger.configure(patcher=redact_record)
        sink = logger.add(stream, serialize=True, diagnose=False)
        try:
            logger.bind(token='sensitive-extra-42').info('ktoken="sensitive-message-42"')
        finally:
            logger.remove(sink)
        result = stream.getvalue()
        self.assertNotIn('sensitive-extra-42', result)
        self.assertNotIn('sensitive-message-42', result)
        self.assertEqual(json.loads(result)['record']['extra']['token'], '[REDACTED]')


if __name__ == '__main__':
    unittest.main()
