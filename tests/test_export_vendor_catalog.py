import contextlib
import copy
import csv
import io
import json
import os
import tempfile
import unittest
import xml.etree.ElementTree as ET
from http.client import IncompleteRead
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from test_catalog_auth import login_response
import export_vendor_catalog as exporter


def vendor(cve='OTHER', name=' Otro (No listado)', business=None, short_name='Short vendor'):
    return {'cve': cve, 'name': name, 'shortName': short_name, 'businessName': business}


def response(payload):
    return io.BytesIO(json.dumps(payload, ensure_ascii=True).encode())


class Progress(io.StringIO):
    def __init__(self):
        super().__init__()
        self.flushes = 0

    def flush(self):
        self.flushes += 1
        super().flush()


class VendorExportTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.opener_patch = patch('export_vendor_catalog.build_opener')
        self.opener = self.opener_patch.start().return_value
        self.addCleanup(self.opener_patch.stop)
        self.opener.open.return_value = response([vendor()])

    def run_cli(self, extra=(), output_dir=None):
        stdout, stderr = io.StringIO(), Progress()
        args = ['--token', 'SECRET_TOKEN', '--output-dir', str(output_dir or self.directory), *extra]
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = exporter.main(args)
        return code, stdout.getvalue(), stderr.getvalue()

    def test_one_get_default_endpoint_and_bearer_header(self):
        code, out, err = self.run_cli()
        self.assertEqual(code, 0, err)
        self.assertEqual(self.opener.open.call_count, 1)
        call = self.opener.open.call_args
        request = call.args[0]
        self.assertEqual(request.full_url, 'https://app.acme.com.mx/apiQA/v1/catalogs/vendors')
        self.assertEqual(request.get_method(), 'GET')
        self.assertEqual(request.get_header('Authorization'), 'Bearer SECRET_TOKEN')
        self.assertEqual(request.get_header('Accept'), 'application/json')
        self.assertEqual(call.kwargs['timeout'], 30)
        self.assertTrue(out.rstrip().endswith('Export completed successfully.'))
        self.assertNotIn('SECRET_TOKEN', out + err)

    def test_custom_url_query_is_unchanged(self):
        url = 'https://example.test/vendors?filter=active'
        self.assertEqual(self.run_cli(['--url', url])[0], 0)
        self.assertEqual(self.opener.open.call_args.args[0].full_url, url)
        self.assertEqual(self.opener.open.call_count, 1)

    def test_credentials_login_then_vendor_get(self):
        credentials = self.directory / 'credentials.json'
        credentials.write_text(json.dumps({'username': 'user', 'password': 'PASSWORD'}))
        with patch('catalog_auth.build_opener') as login:
            login.return_value.open.return_value = login_response()
            with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
                code = exporter.main(['--credentials-file', str(credentials),
                                      '--auth-url', 'https://example.test/login',
                                      '--url', 'https://example.test/vendors',
                                      '--output-dir', str(self.directory)])
            self.assertEqual(code, 0, err.getvalue())
            login.return_value.open.assert_called_once()
            self.assertEqual(login.return_value.open.call_args.args[0].full_url, 'https://example.test/login')
            self.opener.open.assert_called_once()
            request = self.opener.open.call_args.args[0]
            self.assertEqual(request.full_url, 'https://example.test/vendors')
            self.assertEqual(request.get_header('Authorization'), 'Bearer SECRET_TOKEN')
            self.assertNotIn('SECRET_TOKEN', out.getvalue() + err.getvalue())
            self.assertNotIn('PASSWORD', out.getvalue() + err.getvalue())

    def test_login_failure_or_bad_credentials_preserve_reports(self):
        names = ('vendors.csv', 'MT-Catalogo-vendors.xml')
        for name in names:
            (self.directory / name).write_text('existing')
        credentials = self.directory / 'credentials.json'
        with patch('catalog_auth.build_opener') as login:
            for body in ('{"username":"user","password":"PASSWORD"}', 'INVALID PASSWORD'):
                credentials.write_text(body)
                login.return_value.open.side_effect = URLError('PASSWORD')
                with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
                    code = exporter.main(['--credentials-file', str(credentials),
                                          '--output-dir', str(self.directory)])
                self.assertEqual(code, 1)
                self.assertNotIn('PASSWORD', out.getvalue() + err.getvalue())
                for name in names:
                    self.assertEqual((self.directory / name).read_text(), 'existing')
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
        with patch('catalog_auth.build_opener') as login:
            self.assertEqual(self.run_cli()[0], 0)
            login.assert_not_called()

    def test_domain_sets_login_and_catalog_hosts_with_explicit_url_override(self):
        credentials = self.directory / 'credentials.json'
        credentials.write_text('{"username":"user","password":"PASSWORD"}')
        for override in ([], ['--url', 'https://catalog.example.test/custom']):
            with self.subTest(override=override), patch('catalog_auth.build_opener') as login:
                self.opener.open.return_value = response([vendor()])
                login.return_value.open.return_value = login_response()
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    code = exporter.main(['--credentials-file', str(credentials),
                                          '--domain', 'real.example.test',
                                          '--output-dir', str(self.directory), *override])
                self.assertEqual(code, 0)
                self.assertEqual(login.return_value.open.call_args.args[0].full_url,
                                 'https://real.example.test/apiQA/auth-server/login')
                expected = override[1] if override else 'https://real.example.test/apiQA/v1/catalogs/vendors'
                self.assertEqual(self.opener.open.call_args.args[0].full_url, expected)

    def test_csv_and_xml_trim_names_preserve_other_strings_order_and_duplicates(self):
        name = '  Área & <Core>, "A"\nNext\r\nMore\rEnd  '
        records = [vendor(), vendor('001', name, '  Business, "Quoted"\nMéxico  '),
                   vendor('EMPTY', 'Empty business', ''), vendor()]
        self.opener.open.return_value = response(records)
        code, _, err = self.run_cli()
        self.assertEqual(code, 0, err)
        with (self.directory / 'vendors.csv').open(encoding='utf-8', newline='') as handle:
            self.assertEqual(list(csv.reader(handle)), [
                ['cve', 'name', 'shortName', 'businessName'],
                ['OTHER', 'Otro (No listado)', 'Short vendor', ''],
                ['001', name.strip(), 'Short vendor', '  Business, "Quoted"\nMéxico  '],
                ['EMPTY', 'Empty business', 'Short vendor', ''],
                ['OTHER', 'Otro (No listado)', 'Short vendor', '']])
        raw = (self.directory / 'MT-Catalogo-vendors.xml').read_bytes()
        self.assertTrue(raw.startswith(b'<?xml version="1.0" encoding="UTF-8"?>'))
        self.assertIn(b'\n\t<row>', raw)
        self.assertIn(b'&amp;', raw)
        self.assertIn(b'&#13;', raw)
        root = ET.fromstring(raw)
        self.assertEqual(root.tag, 'mapping-table')
        self.assertEqual([node.attrib for node in root.findall('col-def')],
                         [{'name': 'id', 'type': 'nocase'}, {'name': 'name', 'type': 'nocase'},
                          {'name': 'shortName', 'type': 'nocase'}])
        self.assertEqual([[col.text for col in row] for row in root.findall('row')],
                         [[record['cve'], record['name'].strip(), record['shortName']] for record in records])

    def test_empty_response_and_output_directory_creation(self):
        for flags in ([], ['--short-name-from-cve']):
            with self.subTest(flags=flags):
                self.opener.open.return_value = response([])
                target = self.directory / 'new' / 'reports'
                self.assertEqual(self.run_cli(flags, output_dir=target)[0], 0)
                with (target / 'vendors.csv').open(newline='') as handle:
                    self.assertEqual(list(csv.reader(handle)), [['cve', 'name', 'shortName', 'businessName']])
                root = ET.parse(target / 'MT-Catalogo-vendors.xml').getroot()
                self.assertEqual(len(root.findall('col-def')), 3)
                self.assertEqual(root.findall('row'), [])

    def test_current_directory_default(self):
        previous = Path.cwd()
        try:
            os.chdir(self.directory)
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(exporter.main(['--token', 'SECRET_TOKEN']), 0)
            self.assertTrue(Path('vendors.csv').is_file())
            self.assertTrue(Path('MT-Catalogo-vendors.xml').is_file())
        finally:
            os.chdir(previous)

    def test_request_progress_is_flushed_before_network_call(self):
        progress = Progress()

        def serve(request, timeout):
            self.assertIn('Requesting vendor catalog', progress.getvalue())
            self.assertGreater(progress.flushes, 0)
            return response([vendor()])

        self.opener.open.side_effect = serve
        with contextlib.redirect_stderr(progress):
            records = exporter.fetch_vendors('https://example.test/vendors', 'SECRET_TOKEN')
        self.assertEqual(records, [dict(vendor(), name='Otro (No listado)')])
        self.assertIn('1 vendors', progress.getvalue())

    def test_bad_records_preserve_both_existing_reports(self):
        missing_business = {'cve': 'X', 'name': 'Example'}
        bad_records = [None, {}, missing_business, vendor(cve=1), vendor(name=None),
                       vendor(cve=' '), vendor(name=''), vendor(business=23),
                       vendor(name='bad\x00'), vendor(name='\x1cGood\x1c'), vendor(cve='bad\x01'),
                       vendor(name='bad\ud800'), vendor(business='bad\ud800')]
        payloads = [None, {}, 'wrong'] + [[vendor(), bad] for bad in bad_records]
        for payload in payloads:
            with self.subTest(payload=payload):
                for name in ('vendors.csv', 'MT-Catalogo-vendors.xml'):
                    (self.directory / name).write_text('existing')
                self.opener.open.return_value = response(payload)
                code, out, err = self.run_cli()
                self.assertEqual(code, 1)
                self.assertNotIn('Export completed successfully.', out)
                self.assertNotIn('SECRET_TOKEN', err)
                for name in ('vendors.csv', 'MT-Catalogo-vendors.xml'):
                    self.assertEqual((self.directory / name).read_text(), 'existing')

    def test_http_network_and_invalid_json_failures_hide_sensitive_details(self):
        failures = [HTTPError('https://example.test', status, 'SECRET_TOKEN', {}, io.BytesIO(b'PRIVATE_BODY'))
                    for status in (302, 401, 500)]
        failures += [URLError('SECRET_TOKEN'), TimeoutError('SECRET_TOKEN'), IncompleteRead(b'PRIVATE_BODY')]
        for failure in failures:
            with self.subTest(failure=type(failure).__name__):
                for name in ('vendors.csv', 'MT-Catalogo-vendors.xml'):
                    (self.directory / name).write_text('existing')
                self.opener.open.side_effect = failure
                code, out, err = self.run_cli()
                self.assertEqual(code, 1)
                self.assertNotIn('SECRET_TOKEN', out + err)
                self.assertNotIn('PRIVATE_BODY', out + err)
                for name in ('vendors.csv', 'MT-Catalogo-vendors.xml'):
                    self.assertEqual((self.directory / name).read_text(), 'existing')
        self.opener.open.side_effect = None
        for body in (b'not JSON', b'[\xff]'):
            self.opener.open.return_value = io.BytesIO(body)
            self.assertEqual(self.run_cli()[0], 1)

    def test_invalid_cli_arguments_do_not_make_requests(self):
        for args in ([], ['--token', ''], ['--token', 'SECRET TOKEN'], ['--token', 'bad\x00'],
                     ['--token', 'SECRET', '--url', 'http://example.test'],
                     ['--token', 'SECRET', '--url', 'https://user:pass@example.test'],
                     ['--token', 'SECRET', '--url', 'https://example.test/#fragment']):
            with self.subTest(args=args), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as caught:
                    exporter.main(args)
                self.assertEqual(caught.exception.code, 2)
        self.opener.open.assert_not_called()

    def test_invalid_output_paths_preserve_existing_csv(self):
        csv_path = self.directory / 'vendors.csv'
        csv_path.write_text('existing')
        (self.directory / 'MT-Catalogo-vendors.xml').mkdir()
        self.assertEqual(self.run_cli()[0], 1)
        self.assertEqual(csv_path.read_text(), 'existing')

    def test_output_aliases_rejected(self):
        for kind in ('symlink', 'hardlink'):
            directory = self.directory / kind
            directory.mkdir()
            csv_path, xml_path = directory / 'vendors.csv', directory / 'MT-Catalogo-vendors.xml'
            csv_path.write_text('existing')
            try:
                if kind == 'symlink':
                    xml_path.symlink_to(csv_path)
                else:
                    os.link(csv_path, xml_path)
            except (OSError, NotImplementedError):
                continue
            self.opener.open.return_value = response([vendor()])
            self.assertEqual(self.run_cli(output_dir=directory)[0], 1)
            self.assertEqual(csv_path.read_text(), 'existing')

    def test_write_failure_has_no_final_success(self):
        original_open = Path.open

        def fail_xml_write(path, mode='r', *args, **kwargs):
            if 'w' in mode and path.name == 'MT-Catalogo-vendors.xml':
                raise OSError('Disk failure SECRET_TOKEN')
            return original_open(path, mode, *args, **kwargs)

        with patch.object(Path, 'open', fail_xml_write):
            code, out, err = self.run_cli()
        self.assertEqual(code, 1)
        self.assertNotIn('Export completed successfully.', out)
        self.assertNotIn('SECRET_TOKEN', err)
        self.assertNotIn('Traceback', err)

    def test_real_short_name_and_only_name_boundaries_are_trimmed(self):
        short = '  UPI & <Short>, "A"\nNext\rEnd  '
        record = vendor(cve=' 001 ', name=' \tUPI  SOLUCIONES\nNext \r\n',
                        business=' Business  name ', short_name=short)
        self.opener.open.return_value = response([record])
        code, _, errors = self.run_cli()
        self.assertEqual(code, 0, errors)
        with (self.directory / 'vendors.csv').open(encoding='utf-8', newline='') as handle:
            self.assertEqual(list(csv.reader(handle)), [
                ['cve', 'name', 'shortName', 'businessName'],
                [' 001 ', 'UPI  SOLUCIONES\nNext', short, ' Business  name ']])
        row = ET.parse(self.directory / 'MT-Catalogo-vendors.xml').getroot().find('row')
        self.assertEqual([col.text for col in row], [' 001 ', 'UPI  SOLUCIONES\nNext', short])

    def test_null_short_name_produces_empty_csv_and_xml_cells_without_flag(self):
        records = [vendor(short_name=None), vendor(cve='001', short_name='API short name')]
        self.opener.open.return_value = response(records)
        code, _, err = self.run_cli()
        self.assertEqual(code, 0, err)
        with (self.directory / 'vendors.csv').open(encoding='utf-8', newline='') as handle:
            self.assertEqual(list(csv.reader(handle)), [
                ['cve', 'name', 'shortName', 'businessName'],
                ['OTHER', 'Otro (No listado)', '', ''],
                ['001', 'Otro (No listado)', 'API short name', '']])
        rows = ET.parse(self.directory / 'MT-Catalogo-vendors.xml').getroot().findall('row')
        self.assertEqual(len(rows[0]), 3)
        self.assertEqual([col.text for col in rows[0]], ['OTHER', 'Otro (No listado)', None])
        self.assertEqual(rows[1][2].text, 'API short name')
        payload = [vendor(short_name=None)]
        self.assertEqual(exporter.validate_vendors(payload)[0]['shortName'], '')
        self.assertIsNone(payload[0]['shortName'])

    def test_normal_mode_rejects_missing_or_invalid_short_name_and_preserves_reports(self):
        bad_records = [{'cve': 'UPIS', 'name': ' UPI ', 'businessName': None}]
        bad_records += [vendor(short_name=value) for value in ('', ' \t ', 123, {},
                                                              'bad\x00', 'bad\ud800')]
        for bad in bad_records:
            with self.subTest(record=bad):
                for filename in ('vendors.csv', 'MT-Catalogo-vendors.xml'):
                    (self.directory / filename).write_text('existing')
                self.opener.open.return_value = response([vendor(), bad])
                code, out, err = self.run_cli()
                self.assertEqual(code, 1)
                self.assertIn('shortName', err)
                self.assertNotIn('Export completed successfully.', out)
                for filename in ('vendors.csv', 'MT-Catalogo-vendors.xml'):
                    self.assertEqual((self.directory / filename).read_text(), 'existing')

    def test_flag_uses_cve_for_old_and_new_api_records(self):
        records = [{'cve': 'UPIS', 'name': ' UPI SOLUCIONES SA DE CV ', 'businessName': None}]
        records += [vendor(cve=f'V{index}', short_name=value) for index, value in
                    enumerate(('Real API short name', None, '', '   ', 123, {}, 'bad\ud800'))]
        self.opener.open.return_value = response(records)
        code, _, errors = self.run_cli(['--short-name-from-cve'])
        self.assertEqual(code, 0, errors)
        with (self.directory / 'vendors.csv').open(encoding='utf-8', newline='') as handle:
            csv_rows = list(csv.reader(handle))[1:]
        self.assertEqual([row[2] for row in csv_rows], ['UPIS', 'V0', 'V1', 'V2', 'V3', 'V4', 'V5', 'V6'])
        xml_rows = ET.parse(self.directory / 'MT-Catalogo-vendors.xml').getroot().findall('row')
        self.assertEqual([row[2].text for row in xml_rows], [row[0] for row in csv_rows])
        self.assertEqual(csv_rows[0][1], 'UPI SOLUCIONES SA DE CV')

    def test_normalization_returns_copies_without_changing_input_records(self):
        for temporary in (False, True):
            with self.subTest(temporary=temporary):
                payload = [vendor(name='  Name  ', short_name=' API value ')]
                original = copy.deepcopy(payload)
                result = exporter.validate_vendors(payload, short_name_from_cve=temporary)
                self.assertEqual(payload, original)
                self.assertIsNot(result, payload)
                self.assertIsNot(result[0], payload[0])
                self.assertEqual(result[0]['name'], 'Name')
                self.assertEqual(result[0]['shortName'], 'OTHER' if temporary else ' API value ')


if __name__ == '__main__':
    unittest.main()
