import contextlib
import csv
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit

from test_catalog_auth import login_response
import export_profile_catalogs as exporter


def item(name='Finance', key='023'):
    return {kind: {'name': name, 'key': key} for kind in ('template', 'area', 'level')}


def page(items, number=0, total=1):
    return {'content': items, 'number': number, 'totalPages': total,
            'last': number >= total - 1}


def response(payload):
    return io.BytesIO(json.dumps(payload).encode('utf-8'))


class ExportTests(unittest.TestCase):
    def setUp(self):
        self.opener = patch('export_profile_catalogs.build_opener').start().return_value
        self.addCleanup(patch.stopall)

    def collect(self, payload):
        self.opener.open.return_value = response(payload)
        return exporter.collect_catalogs('https://example.test/profiles', 'SECRET', 100)

    def test_credentials_login_once_then_all_profile_pages(self):
        self.opener.open.side_effect = [response(page([item()], 0, 2)), response(page([item()], 1, 2))]
        with tempfile.TemporaryDirectory() as tmp, patch('catalog_auth.build_opener') as login:
            credentials = Path(tmp) / 'credentials.json'
            credentials.write_text(json.dumps({'username': 'user', 'password': 'PASSWORD'}))
            login.return_value.open.return_value = login_response()
            with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
                code = exporter.main(['--credentials-file', str(credentials),
                                      '--auth-url', 'https://example.test/login',
                                      '--url', 'https://example.test/profiles', '--output-dir', tmp])
            self.assertEqual(code, 0, err.getvalue())
            login.return_value.open.assert_called_once()
            self.assertEqual(login.return_value.open.call_args.args[0].full_url, 'https://example.test/login')
            self.assertEqual(self.opener.open.call_count, 2)
            for call in self.opener.open.call_args_list:
                self.assertEqual(call.args[0].get_header('Authorization'), 'Bearer SECRET_TOKEN')
                self.assertTrue(call.args[0].full_url.startswith('https://example.test/profiles?'))
            self.assertNotIn('SECRET_TOKEN', out.getvalue() + err.getvalue())
            self.assertNotIn('PASSWORD', out.getvalue() + err.getvalue())

    def test_login_failure_or_bad_credentials_preserve_reports(self):
        with tempfile.TemporaryDirectory() as tmp, patch('catalog_auth.build_opener') as login:
            names = ('profiles.json', 'templates.csv', 'areas.csv', 'levels.csv')
            for name in names:
                (Path(tmp) / name).write_text('existing')
            credentials = Path(tmp) / 'credentials.json'
            for body in ('{"username":"user","password":"PASSWORD"}', 'INVALID PASSWORD'):
                credentials.write_text(body)
                login.return_value.open.side_effect = URLError('PASSWORD')
                with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
                    code = exporter.main(['--credentials-file', str(credentials), '--output-dir', tmp])
                self.assertEqual(code, 1)
                self.assertNotIn('PASSWORD', out.getvalue() + err.getvalue())
                for name in names:
                    self.assertEqual((Path(tmp) / name).read_text(), 'existing')
            self.opener.open.assert_not_called()

    def test_auth_cli_errors_do_not_request(self):
        with patch('catalog_auth.build_opener') as login:
            for args in (['--token', 'SECRET', '--credentials-file', 'credentials.json'],
                         ['--token', 'SECRET', '--auth-url', 'http://example.test']):
                with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
                    exporter.main(args)
                self.assertEqual(caught.exception.code, 2)
            login.assert_not_called()
            self.opener.open.assert_not_called()

    def test_raw_token_skips_login(self):
        self.opener.open.return_value = response(page([]))
        with tempfile.TemporaryDirectory() as tmp, patch('catalog_auth.build_opener') as login:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(exporter.main(['--token', 'SECRET', '--output-dir', tmp]), 0)
            login.assert_not_called()

    def test_domain_sets_login_and_catalog_hosts_with_explicit_url_override(self):
        for override in ([], ['--url', 'https://catalog.example.test/custom']):
            with self.subTest(override=override), tempfile.TemporaryDirectory() as tmp:
                credentials = Path(tmp) / 'credentials.json'
                credentials.write_text('{"username":"user","password":"PASSWORD"}')
                self.opener.open.return_value = response(page([]))
                with patch('catalog_auth.build_opener') as login:
                    login.return_value.open.return_value = login_response()
                    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                        code = exporter.main(['--credentials-file', str(credentials),
                                              '--domain', 'real.example.test', '--output-dir', tmp, *override])
                    self.assertEqual(code, 0)
                    self.assertEqual(login.return_value.open.call_args.args[0].full_url,
                                     'https://real.example.test/apiQA/auth-server/login')
                    expected = override[1] if override else 'https://real.example.test/apiQA/v1/catalogs/profiles'
                    self.assertEqual(self.opener.open.call_args.args[0].full_url, expected + '?page=0&size=100')

    def test_all_pages_unique_pairs_and_request(self):
        self.opener.open.side_effect = [
            response(page([item(), item('Finance', '024')], 0, 2)),
            response(page([item(), item('Other', '023')], 1, 2)),
        ]
        result = exporter.collect_catalogs(
            'https://example.test/profiles?filter=active&page=9&size=2', 'SECRET', 100)
        for kind in ('template', 'area', 'level'):
            self.assertEqual(result[kind], {('Finance', '023'), ('Finance', '024'), ('Other', '023')})
        for number, call in enumerate(self.opener.open.call_args_list):
            request = call.args[0]
            self.assertEqual(parse_qs(urlsplit(request.full_url).query),
                             {'filter': ['active'], 'page': [str(number)], 'size': ['100']})
            self.assertEqual(request.get_header('Authorization'), 'Bearer SECRET')
            self.assertEqual(call.kwargs['timeout'], 30)

    def test_categories_are_independent(self):
        record = item()
        record['area'] = {'name': 'Vendor', 'key': 'VEN'}
        record['level'] = {'name': 'Other', 'key': 'ULOTH'}
        result = self.collect(page([record]))
        self.assertEqual(result['template'], {('Finance', '023')})
        self.assertEqual(result['area'], {('Vendor', 'VEN')})
        self.assertEqual(result['level'], {('Other', 'ULOTH')})

    def test_csv_round_trip_sort_and_overwrite(self):
        pairs = {('Zeta', '002'), ('Área, "Core"\nTransport', '001')}
        catalogs = {kind: pairs for kind in ('template', 'area', 'level')}
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'reports'
            with contextlib.redirect_stdout(io.StringIO()):
                exporter.write_catalogs(catalogs, out)
            for filename in ('templates.csv', 'areas.csv', 'levels.csv'):
                with (out / filename).open(encoding='utf-8', newline='') as handle:
                    self.assertEqual(list(csv.reader(handle)), [['name', 'key']] +
                                     [list(pair) for pair in sorted(pairs)])
            with contextlib.redirect_stdout(io.StringIO()):
                exporter.write_catalogs({kind: set() for kind in catalogs}, out)
            self.assertEqual((out / 'templates.csv').read_text(), 'name,key\n')

    def test_empty_catalogs(self):
        self.assertEqual(self.collect(page([], total=0)),
                         {'template': set(), 'area': set(), 'level': set()})

    def test_malformed_records_and_pagination_rejected(self):
        bad = [None, {}, {'content': []}, page([None]), page([{}]),
               page([{'template': None}]), page([item(key=23)]),
               page([item(name=None)]), page([], number=1),
               dict(page([]), last=False), dict(page([]), totalPages=-1),
               dict(page([]), number=True), page([item()], total=0)]
        for payload in bad:
            with self.subTest(payload=payload), self.assertRaises(exporter.ExportError):
                self.collect(payload)

    def test_repeated_page_rejected(self):
        self.opener.open.side_effect = [response(page([item()], 0, 2)),
                                        response(page([item()], 0, 2))]
        with self.assertRaises(exporter.ExportError):
            exporter.collect_catalogs('https://example.test', 'SECRET', 100)

    def test_invalid_json(self):
        self.opener.open.return_value = io.BytesIO(b'not json')
        with self.assertRaises(exporter.ExportError):
            exporter.collect_catalogs('https://example.test', 'SECRET', 100)

    def test_failure_keeps_existing_files_and_hides_token(self):
        failures = [HTTPError('https://example.test', 401, 'SECRET', {}, None),
                    URLError('SECRET'), TimeoutError('SECRET')]
        for failure in failures:
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as tmp:
                for name in ('profiles.json', 'templates.csv', 'areas.csv', 'levels.csv'):
                    (Path(tmp) / name).write_text('existing')
                self.opener.open.side_effect = [response(page([item()], 0, 2)), failure]
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    code = exporter.main(['--token', 'SECRET', '--output-dir', tmp])
                self.assertEqual(code, 1)
                self.assertNotIn('SECRET', err.getvalue())
                for name in ('profiles.json', 'templates.csv', 'areas.csv', 'levels.csv'):
                    self.assertEqual((Path(tmp) / name).read_text(), 'existing')

    def test_combined_json_preserves_full_records_order_and_duplicates(self):
        first = item('Área, "Core"', '001')
        first['extra'] = {'nested': [True, None, {'label': 'México'}]}
        second = item('Vendor', 'VEN')
        self.opener.open.side_effect = [response(page([first, second], 0, 2)),
                                        response(page([first], 1, 2))]
        with tempfile.TemporaryDirectory() as tmp:
            output = io.StringIO()
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(exporter.main(['--token', 'SECRET', '--output-dir', tmp]), 0)
            raw = (Path(tmp) / 'profiles.json').read_text(encoding='utf-8')
            self.assertEqual(json.loads(raw), {'content': [first, second, first]})
            self.assertIn('México', raw)
            for name in ('templates.csv', 'areas.csv', 'levels.csv'):
                with (Path(tmp) / name).open(encoding='utf-8', newline='') as handle:
                    self.assertEqual(list(csv.reader(handle)),
                                     [['name', 'key'], ['Vendor', 'VEN'], ['Área, "Core"', '001']])
            self.assertIn('3 profiles', output.getvalue())
            self.assertTrue(output.getvalue().rstrip().endswith('Export completed successfully.'))

    def test_empty_json_and_csv_outputs(self):
        self.opener.open.return_value = response(page([], total=0))
        with tempfile.TemporaryDirectory() as tmp:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(exporter.main(['--token', 'SECRET', '--output-dir', tmp]), 0)
            self.assertEqual(json.loads((Path(tmp) / 'profiles.json').read_text()), {'content': []})
            for name in ('templates.csv', 'areas.csv', 'levels.csv'):
                self.assertEqual((Path(tmp) / name).read_text(), 'name,key\n')

    def test_invalid_later_record_preserves_all_outputs(self):
        self.opener.open.side_effect = [response(page([item()], 0, 2)),
                                        response(page([item(key=None)], 1, 2))]
        with tempfile.TemporaryDirectory() as tmp:
            names = ('profiles.json', 'templates.csv', 'areas.csv', 'levels.csv')
            for name in names:
                (Path(tmp) / name).write_text('existing')
            output = io.StringIO()
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(exporter.main(['--token', 'SECRET', '--output-dir', tmp]), 1)
            self.assertNotIn('Export completed successfully.', output.getvalue())
            for name in names:
                self.assertEqual((Path(tmp) / name).read_text(), 'existing')

    def test_json_write_failure_does_not_report_success(self):
        self.opener.open.return_value = response(page([item()]))
        with tempfile.TemporaryDirectory() as tmp:
            # A directory at the output filename causes a real filesystem write failure.
            (Path(tmp) / 'profiles.json').mkdir()
            output, errors = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
                self.assertEqual(exporter.main(['--token', 'SECRET', '--output-dir', tmp]), 1)
            self.assertNotIn('Export completed successfully.', output.getvalue())
            self.assertIn('Error:', errors.getvalue())
            self.assertFalse((Path(tmp) / 'templates.csv').exists())

    def test_invalid_arguments(self):
        for args in ([], ['--token', ''], ['--token', 'SECRET', '--page-size', '0'],
                     ['--token', 'SECRET', '--url', 'file:///tmp/data'],
                     ['--token', 'SECRET', '--url', 'http://example.test']):
            with self.subTest(args=args), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as caught:
                    exporter.main(args)
                self.assertEqual(caught.exception.code, 2)
        self.opener.open.assert_not_called()

    def test_main_success_prints_counts(self):
        self.opener.open.return_value = response(page([item()]))
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(exporter.main(['--token', 'SECRET', '--output-dir', tmp]), 0)
            self.assertTrue((Path(tmp) / 'templates.csv').exists())
            self.assertIn('1 unique', out.getvalue())
            self.assertNotIn('SECRET', out.getvalue())


if __name__ == '__main__':
    unittest.main()
