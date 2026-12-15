import argparse
import contextlib
import io
import json
import tempfile
import unittest
from email.message import Message
from http.client import IncompleteRead
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError

import catalog_auth as auth


def login_response(value='Bearer SECRET_TOKEN'):
    response = io.BytesIO(b'not a JSON body')
    response.headers = Message()
    if value is not None:
        response.headers['Authorization'] = value
    return response


class AuthenticationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'credentials.json'
        self.credentials = {'username': 'user', 'password': '  PASSWORD á  '}
        self.path.write_text(json.dumps(self.credentials), encoding='utf-8')
        patcher = patch('catalog_auth.build_opener')
        self.opener = patcher.start().return_value
        self.addCleanup(patcher.stop)

    def test_login_posts_exact_credentials_and_reads_header_only(self):
        self.opener.open.return_value = login_response('bEaReR SECRET_TOKEN')
        with contextlib.redirect_stderr(io.StringIO()) as log:
            self.assertEqual(auth.authenticate(self.path, auth.DEFAULT_AUTH_URL), 'SECRET_TOKEN')
        request = self.opener.open.call_args.args[0]
        self.assertEqual(request.full_url, 'https://app.acme.com.mx/apiQA/auth-server/login')
        self.assertEqual(request.get_method(), 'POST')
        self.assertEqual(request.get_header('Content-type'), 'application/json')
        self.assertEqual(json.loads(request.data), self.credentials)
        self.assertEqual(self.opener.open.call_args.kwargs, {'timeout': 30})
        self.assertEqual(self.opener.open.call_count, 1)
        self.assertNotIn('PASSWORD', log.getvalue())
        self.assertNotIn('SECRET_TOKEN', log.getvalue())

    def test_extra_credential_fields_are_not_sent(self):
        self.path.write_text(json.dumps(dict(self.credentials, extra='ignored')))
        self.assertEqual(auth.load_credentials(self.path), self.credentials)

    def test_invalid_credentials_fail_without_requests_or_secret_details(self):
        values = [None, [], {}, {'username': 'user'}, {'username': 1, 'password': 'PASSWORD'},
                  {'username': ' ', 'password': 'PASSWORD'},
                  {'username': 'user', 'password': None}, {'username': 'user', 'password': ' \t '},
                  {'username': 'user', 'password': '\ud800'}]
        bodies = [json.dumps(value).encode() for value in values] + [b'PASSWORD', b'\xff']
        for body in bodies:
            with self.subTest(body=body):
                self.path.write_bytes(body)
                with self.assertRaises(auth.AuthenticationError) as caught:
                    auth.authenticate(self.path, auth.DEFAULT_AUTH_URL)
                self.assertNotIn('PASSWORD', str(caught.exception))
        self.path.unlink()
        with self.assertRaises(auth.AuthenticationError):
            auth.authenticate(self.path, auth.DEFAULT_AUTH_URL)
        self.opener.open.assert_not_called()

    def test_invalid_response_headers_are_rejected(self):
        for value in (None, '', 'Basic SECRET_TOKEN', 'Bearer ', 'Bearer SECRET TOKEN',
                      'Bearer SECRET\tTOKEN', 'Bearer SECRET\x00', 'Bearer SECRETá',
                      'Bearer SECRET\x7f', 'Bearer SECRET\nTOKEN'):
            with self.subTest(value=value):
                self.opener.open.return_value = login_response(value)
                with self.assertRaises(auth.AuthenticationError) as caught:
                    auth.authenticate(self.path, auth.DEFAULT_AUTH_URL)
                self.assertNotIn('SECRET', str(caught.exception))

    def test_failures_hide_sensitive_exception_details(self):
        failures = [HTTPError('https://example.test', status, 'PASSWORD', {}, io.BytesIO(b'PRIVATE'))
                    for status in (302, 401, 500)]
        failures += [URLError('PASSWORD'), TimeoutError('PASSWORD'), IncompleteRead(b'PRIVATE')]
        for failure in failures:
            with self.subTest(failure=type(failure).__name__):
                self.opener.open.side_effect = failure
                with self.assertRaises(auth.AuthenticationError) as caught:
                    auth.authenticate(self.path, auth.DEFAULT_AUTH_URL)
                self.assertNotIn('PASSWORD', str(caught.exception))
                self.assertNotIn('PRIVATE', str(caught.exception))

    def test_invalid_https_urls_and_redirects(self):
        for url in ('http://example.test', 'https://user:pass@example.test',
                    'https://example.test/#fragment', 'https://example.test:0',
                    'https://example.test:\\bad', 'https://example.test/\nlogin'):
            with self.subTest(url=url):
                self.assertFalse(auth.validate_https_url(url))
        self.assertTrue(auth.validate_https_url('https://example.test/login?version=1'))
        self.assertIsNone(auth.NoRedirect().redirect_request(None, None, 302, '', {}, 'https://other.test'))

    def test_auth_cli_selection_and_validation(self):
        parser = argparse.ArgumentParser()
        auth.add_auth_arguments(parser)
        for arguments in ([], ['--token', ''], ['--token', 'a b'], ['--token', 'á'],
                          ['--token', 'bad\x00'], ['--token', 'x', '--credentials-file', str(self.path)],
                          ['--token', 'x', '--auth-url', 'http://example.test']):
            with self.subTest(arguments=arguments), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as caught:
                    args = parser.parse_args(arguments)
                    auth.validate_auth_arguments(parser, args)
                self.assertEqual(caught.exception.code, 2)
        for arguments in (['--token', 'SECRET'], ['--credentials-file', str(self.path)]):
            args = parser.parse_args(arguments)
            auth.validate_auth_arguments(parser, args)
        self.opener.open.assert_not_called()

    def test_domain_applies_to_login_unless_explicitly_overridden(self):
        parser = argparse.ArgumentParser()
        auth.add_auth_arguments(parser)
        args = parser.parse_args(['--token', 'SECRET', '--domain', 'real.example.test:8443'])
        auth.validate_auth_arguments(parser, args)
        self.assertEqual(args.auth_url, 'https://real.example.test:8443/apiQA/auth-server/login')
        args = parser.parse_args(['--token', 'SECRET', '--domain', 'real.example.test',
                                  '--auth-url', 'https://login.example.test/custom'])
        auth.validate_auth_arguments(parser, args)
        self.assertEqual(args.auth_url, 'https://login.example.test/custom')

    def test_invalid_domains_fail_before_requests(self):
        parser = argparse.ArgumentParser()
        auth.add_auth_arguments(parser)
        for domain in ('', 'https://example.test', 'example.test/path', 'user:pass@example.test',
                       'example.test?x=1', 'example.test#x', 'example.test:0',
                       'example.test:bad', 'example.test\n', 'example.test/'):
            with self.subTest(domain=domain), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as caught:
                    args = parser.parse_args(['--token', 'SECRET', '--domain', domain])
                    auth.validate_auth_arguments(parser, args)
                self.assertEqual(caught.exception.code, 2)
        self.opener.open.assert_not_called()


if __name__ == '__main__':
    unittest.main()
