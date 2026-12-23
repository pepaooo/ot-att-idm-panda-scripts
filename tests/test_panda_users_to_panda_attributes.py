import contextlib
import base64
import csv
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import panda_users_to_panda_attributes as converter


LDIF_NAME = 'proveedores-panda-attributes.ldif'
REVIEW_NAME = 'revisionAtributosPanda.csv'
ACCOUNT_BASE = 'ou=proveedores,ou=accounts,ou=att,o=data'
DRIVER_DN = 'cn=MID-PANDA,cn=DriverSet1,ou=idm,ou=services,o=system'


def read_changes(document):
    logical = []
    for line in document.splitlines():
        if line.startswith(b' '):
            logical[-1] += line[1:]
        else:
            logical.append(line)
    records, current = [], []
    for line in logical + [b'']:
        if not line:
            if current and current[0][0] == 'dn':
                records.append(current)
            current = []
        elif line == b'-':
            current.append(('-', ''))
        elif not line.startswith(b'version:'):
            name, value = line.split(b':', 1)
            if value.startswith(b':'):
                text = base64.b64decode(value[1:].strip(), validate=True).decode('utf-8')
            else:
                text = value[1:].decode('utf-8')
            current.append((name.decode('ascii'), text))
    return records


def user(username='vendor01', **changes):
    row = {'username': username, 'isExternal': 'true', 'status': 'E'}
    row.update(changes)
    return row


class PandaAttributeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.source = self.directory / 'users.csv'
        self.output = self.directory / 'out'

    def write_users(self, rows, delimiter='\t', extra=False):
        headers = ['status', 'username', 'isExternal']
        if extra:
            headers += ['firstname', 'unused']
        with self.source.open('w', encoding='utf-8-sig', newline='') as handle:
            writer = csv.DictWriter(handle, fieldnames=headers, delimiter=delimiter)
            writer.writeheader()
            writer.writerows(rows)

    def run_cli(self, extra=()):
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = converter.main([str(self.source), '--output-dir', str(self.output), *extra])
        return code, stdout.getvalue(), stderr.getvalue()

    def read_review(self, delimiter='\t'):
        with (self.output / REVIEW_NAME).open(encoding='utf-8', newline='') as handle:
            reader = csv.DictReader(handle, delimiter=delimiter)
            return reader.fieldnames, list(reader)

    def seed_outputs(self):
        self.output.mkdir(exist_ok=True)
        for name in (LDIF_NAME, REVIEW_NAME):
            (self.output / name).write_bytes(b'previous ' + name.encode('ascii'))

    def assert_old_outputs(self):
        for name in (LDIF_NAME, REVIEW_NAME):
            self.assertEqual((self.output / name).read_bytes(), b'previous ' + name.encode('ascii'))

    def test_selection_normalizes_only_external_and_status(self):
        rows = [user(' enabled name ', isExternal=' TRUE ', status=' e '),
                user('enabled2', isExternal='1'), user('disabled', status=' d '),
                user('', isExternal=' false ', status='bad'), user('', isExternal='0'),
                user('invalid1', status=''), user('invalid2', status='X')]
        accounts, review, counts = converter.prepare_attributes(rows)
        self.assertEqual([row['username'] for row in accounts], [' enabled name ', 'enabled2'])
        self.assertEqual(counts, {'application': 7, 'internal': 2, 'external': 5,
                                  'eligible': 2, 'disabled': 1, 'invalid_status': 2, 'duplicates': 0})
        self.assertEqual([row['sourceRow'] for row in review], [3, 6, 7])
        self.assertEqual([row['status'] for row in review], [' d ', '', 'X'])
        self.assertTrue(all(row['action'] == 'skipped' for row in review))

    def test_invalid_external_selector_fails_instead_of_guessing(self):
        for selector in ('', 'yes', '2', 'external'):
            with self.subTest(selector=selector), self.assertRaises(ValueError):
                converter.prepare_attributes([user(), user('second', isExternal=selector)])

    def test_invalid_external_username_fails_before_status_selection(self):
        for name in ('', '   ', 'bad\nname', 'bad\x00name', 'bad\x85name', '\ud800'):
            with self.subTest(name=repr(name)), self.assertRaises(ValueError):
                converter.prepare_attributes([user(name)])

    def test_duplicate_consumed_fields_only_and_first_occurrence_order(self):
        rows = [user('first', unused='one'), user('second'),
                user('first', isExternal='1', status=' e ', unused='different'),
                user('disabled', status='D'), user('disabled', status=' d ')]
        accounts, review, counts = converter.prepare_attributes(rows)
        self.assertEqual([row['username'] for row in accounts], ['first', 'second'])
        self.assertEqual(counts['duplicates'], 2)
        self.assertEqual(counts['disabled'], 1)
        self.assertEqual([row['action'] for row in review], ['duplicate_ignored', 'skipped', 'duplicate_ignored'])

    def test_conflicting_duplicate_case_or_enabled_disabled_fails(self):
        for rows in ([user('Vendor'), user('vendor')],
                     [user('one'), user('one', status='D')],
                     [user('one', status='D'), user('one')]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                converter.prepare_attributes(rows)

    def test_invalid_status_is_reviewed_before_duplicate_tracking(self):
        accounts, review, counts = converter.prepare_attributes([user('same', status='bad'), user('same')])
        self.assertEqual([row['username'] for row in accounts], ['same'])
        self.assertEqual(counts['invalid_status'], 1)
        self.assertEqual(counts['duplicates'], 0)
        self.assertEqual(review[0]['action'], 'skipped')

    def test_render_has_exactly_both_add_operations_and_no_creation_attributes(self):
        accounts, _, _ = converter.prepare_attributes([user('vendor01')])
        document = converter.render_attribute_changes(accounts)
        self.assertTrue(document.startswith(b'version: 1\n\n'))
        self.assertEqual(read_changes(document), [[
            ('dn', 'cn=vendor01,' + ACCOUNT_BASE), ('changetype', 'modify'),
            ('add', 'CustApplications'), ('CustApplications', 'PANDA'), ('-', ''),
            ('add', 'DirXML-Associations'), ('DirXML-Associations', DRIVER_DN + '#1#vendor01'), ('-', '')]])

    def test_dn_escaping_original_association_values_and_ldif_encoding(self):
        names = [' vendor name ', '#start', 'a,b+name', 'José', 'Á' * 130]
        expected_cns = ['\\ vendor name\\ ', '\\#start', 'a\\,b\\+name', 'José', 'Á' * 130]
        accounts, _, _ = converter.prepare_attributes([user(name) for name in names])
        document = converter.render_attribute_changes(accounts)
        records = read_changes(document)
        self.assertEqual(len(records), len(names))
        for record, name, escaped in zip(records, names, expected_cns):
            self.assertEqual(record[0], ('dn', 'cn=' + escaped + ',' + ACCOUNT_BASE))
            self.assertEqual(record[6], ('DirXML-Associations', DRIVER_DN + '#1#' + name))
        self.assertIn(b'dn:: ', document)
        self.assertIn(b'DirXML-Associations:: ', document)
        self.assertTrue(all(len(line) <= 76 for line in document.splitlines()))

    def test_cli_required_only_headers_bom_and_input_delimiters(self):
        for delimiter, flag in (('\t', 'tab'), (',', 'comma'), (';', ';')):
            with self.subTest(delimiter=delimiter):
                self.write_users([user('enabled')], delimiter)
                code, out, err = self.run_cli(['--delimiter', flag])
                self.assertEqual(code, 0, err)
                records = read_changes((self.output / LDIF_NAME).read_bytes())
                self.assertEqual(records[0][0], ('dn', 'cn=enabled,' + ACCOUNT_BASE))
                fields, review = self.read_review()
                self.assertEqual(fields, ['sourceRow', 'username', 'status', 'action', 'reason'])
                self.assertEqual(review, [])
                self.assertIn('1 eligible', out)
                self.assertIn(str(self.output / LDIF_NAME), out)
                self.assertIn(str(self.output / REVIEW_NAME), out)

    def test_cli_review_counts_logical_rows_and_ignores_unused_values(self):
        rows = [user('enabled', firstname='', unused='several\nlines\x00'),
                user('', isExternal='false', firstname='', unused=''),
                user('disabled', status=' d ', firstname='', unused=''),
                user('invalid', status='X', firstname='', unused=''),
                user('enabled', status=' e ', firstname='not used', unused='')]
        self.write_users(rows, extra=True)
        code, out, err = self.run_cli(['--output-delimiter', 'comma'])
        self.assertEqual(code, 0, err)
        records = read_changes((self.output / LDIF_NAME).read_bytes())
        self.assertEqual(len(records), 1)
        fields, review = self.read_review(',')
        self.assertEqual([row['sourceRow'] for row in review], ['3', '4', '5'])
        self.assertEqual([row['status'] for row in review], [' d ', 'X', ' e '])
        self.assertEqual([row['action'] for row in review], ['skipped', 'skipped', 'duplicate_ignored'])
        for fragment in ('5 application', '1 internal', '4 external', '1 eligible',
                         '1 disabled', '1 invalid-status', '1 duplicate'):
            self.assertIn(fragment, out)

    def test_empty_internal_and_disabled_only_produce_version_only_ldif(self):
        for rows in ([], [user('', isExternal='false')], [user('disabled', status='D')]):
            with self.subTest(rows=rows):
                self.write_users(rows)
                code, out, err = self.run_cli()
                self.assertEqual(code, 0, err)
                self.assertEqual((self.output / LDIF_NAME).read_bytes(), b'version: 1\n\n')
                self.assertIn('0 eligible', out)

    def test_default_output_directory_is_current_directory(self):
        self.write_users([user()])
        previous = Path.cwd()
        stdout = io.StringIO()
        try:
            os.chdir(self.directory)
            with contextlib.redirect_stdout(stdout):
                self.assertEqual(converter.main([str(self.source)]), 0)
        finally:
            os.chdir(previous)
        self.assertTrue((self.directory / LDIF_NAME).is_file())
        self.assertTrue((self.directory / REVIEW_NAME).is_file())

    def test_invalid_csv_and_consumed_rows_preserve_both_outputs(self):
        self.seed_outputs()
        for body in ('', 'username\tstatus\nu\tE\n', 'username\tusername\tstatus\tu\n',
                     'username\tisExternal\tstatus\t\n', 'username\tisExternal\tstatus\nu\ttrue\n',
                     'username\tisExternal\tstatus\nu\ttrue\t"bad'):
            with self.subTest(body=body):
                self.source.write_text(body)
                code, _, _ = self.run_cli()
                self.assertEqual(code, 1)
                self.assert_old_outputs()
        for rows in ([user(), user('bad\nname')], [user(), user('x', isExternal='bad')],
                     [user(), user('vendor01', status='D')]):
            with self.subTest(rows=rows):
                self.write_users(rows)
                code, _, _ = self.run_cli()
                self.assertEqual(code, 1)
                self.assert_old_outputs()

    def test_cli_invalid_delimiters_return_2(self):
        self.write_users([])
        for arguments in (['--delimiter', 'two'], ['--output-delimiter', '"']):
            with self.subTest(arguments=arguments), self.assertRaises(SystemExit) as caught:
                self.run_cli(arguments)
            self.assertEqual(caught.exception.code, 2)

    def test_output_input_and_output_output_aliases_rejected(self):
        for kind in ('input-symlink', 'input-hardlink', 'outputs-symlink', 'outputs-hardlink'):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as directory:
                target = Path(directory)
                self.write_users([user()])
                original = self.source.read_bytes()
                if kind.startswith('input'):
                    source, destination = self.source, target / LDIF_NAME
                else:
                    source, destination = target / LDIF_NAME, target / REVIEW_NAME
                    source.write_text('previous')
                if kind.endswith('symlink'):
                    destination.symlink_to(source)
                else:
                    os.link(source, destination)
                code, _, _ = self.run_cli(['--output-dir', str(target)])
                self.assertEqual(code, 1)
                self.assertEqual(self.source.read_bytes(), original)
                if kind.startswith('outputs'):
                    self.assertEqual(source.read_text(), 'previous')

    def test_staging_failure_preserves_both_previous_outputs(self):
        self.write_users([user()])
        self.seed_outputs()
        import panda_user_io
        original = panda_user_io.tempfile.NamedTemporaryFile
        for fail_at in (1, 2):
            with self.subTest(fail_at=fail_at):
                calls = 0

                def staging(*args, **kwargs):
                    nonlocal calls
                    calls += 1
                    if calls == fail_at:
                        raise OSError('simulated disk failure')
                    return original(*args, **kwargs)

                with patch('panda_user_io.tempfile.NamedTemporaryFile', side_effect=staging):
                    code, _, err = self.run_cli()
                self.assertEqual(code, 1)
                self.assertIn('existing reports were not replaced', err)
                self.assert_old_outputs()
                self.assertEqual(list(self.output.glob('*.tmp')), [])

    def test_replacement_failure_reports_mixed_versions_and_rerun_guidance(self):
        self.write_users([user()])
        self.seed_outputs()
        original = os.replace
        calls = 0

        def replacing(source, destination):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError('simulated replacement failure')
            original(source, destination)

        with patch('panda_user_io.os.replace', side_effect=replacing):
            code, _, err = self.run_cli()
        self.assertEqual(code, 1)
        self.assertIn('mixed versions', err)
        self.assertIn('Rerun successfully', err)


if __name__ == '__main__':
    unittest.main()
