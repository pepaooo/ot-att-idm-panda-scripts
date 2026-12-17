import base64
import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import ldif_to_modify as converter


EXAMPLE = (b'version: 1\n\n'
           b'dn: cn=vendor01,ou=proveedores,ou=accounts,ou=att,o=data\n'
           b'cn: vendor01\nCustPndVendor: NA\nfullName: Jane Angilo\n'
           b'givenName: Jane\nsn: Angilo\nloginDisabled: TRUE\n'
           b'mail: test_vendor@example.test.idm\n'
           b'objectClass: CustomUser\nobjectClass: inetOrgPerson\n\n')


def logical_lines(document):
    lines = []
    for line in document.split(b'\n'):
        line = line.removesuffix(b'\r')
        if line.startswith(b' '):
            lines[-1] += line[1:]
        else:
            lines.append(line)
    return lines


class LdifModifyTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.source = self.directory / 'accounts.ldif'
        self.output = self.directory / 'modify.ldif'
        self.source.write_bytes(EXAMPLE)

    def run_cli(self, options):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = converter.main([str(self.source), str(self.output), *options])
        return code, out.getvalue(), err.getvalue()

    def test_replace_mail_example_and_unchanged_input(self):
        code, out, err = self.run_cli(['--replace', 'mail'])
        self.assertEqual(code, 0, err)
        self.assertEqual(self.output.read_bytes(),
                         b'version: 1\n\n'
                         b'dn: cn=vendor01,ou=proveedores,ou=accounts,ou=att,o=data\n'
                         b'changetype: modify\nreplace: mail\n'
                         b'mail: test_vendor@example.test.idm\n-\n\n')
        self.assertEqual(self.source.read_bytes(), EXAMPLE)
        self.assertIn('1 modify records', out)

    def test_repeated_mixed_operations_keep_requested_order_and_all_values(self):
        self.source.write_bytes(EXAMPLE + EXAMPLE.split(b'\n\n', 1)[1].replace(b'vendor01', b'vendor02'))
        code, _, err = self.run_cli(['--add', 'CustPndVendor', '--replace', 'mail', '--add', 'objectClass'])
        self.assertEqual(code, 0, err)
        raw = self.output.read_bytes()
        self.assertEqual(raw.count(b'changetype: modify\n'), 2)
        self.assertEqual(raw.count(b'add: CustPndVendor\nCustPndVendor: NA\n-\n'), 2)
        self.assertEqual(raw.count(b'add: objectClass\nobjectClass: CustomUser\nobjectClass: inetOrgPerson\n-\n'), 2)
        self.assertLess(raw.index(b'add: CustPndVendor'), raw.index(b'replace: mail'))
        self.assertLess(raw.index(b'replace: mail'), raw.index(b'add: objectClass'))

    def test_folded_base64_dn_unicode_and_binary_values_survive(self):
        dn = 'cn=José,ou=proveedores,o=data'.encode()
        text = ('  José\r\n' + 'Á' * 80 + ' ').encode()
        binary = b'\x00\xff\n\r\x80'
        encoded = base64.b64encode(text)
        self.source.write_bytes(b'\xef\xbb\xbfversion: 1\r\n\r\n# comment\r\n'
                                b'dn:: ' + base64.b64encode(dn) + b'\r\n'
                                b'description:: ' + encoded[:20] + b'\r\n ' + encoded[20:] + b'\r\n'
                                b'jpegPhoto:: ' + base64.b64encode(binary) + b'\r\n\r\n')
        code, _, err = self.run_cli(['--replace', 'description', '--add', 'jpegPhoto'])
        self.assertEqual(code, 0, err)
        lines = logical_lines(self.output.read_bytes())
        for name, expected in ((b'dn', dn), (b'description', text), (b'jpegPhoto', binary)):
            line = next(line for line in lines if line.startswith(name + b':: '))
            self.assertEqual(base64.b64decode(line.partition(b':: ')[2], validate=True), expected)
        self.assertTrue(all(len(line) <= 76 for line in self.output.read_bytes().split(b'\n')))

    def test_attribute_names_are_case_insensitive_and_options_are_supported(self):
        self.source.write_bytes(b'dn: cn=a,o=data\nMAIL: one\nmail: two\n'
                                b'description;lang-en: English\n1.2.3: oid-value\n\n')
        code, _, err = self.run_cli(['--replace', 'mail', '--add', 'DESCRIPTION;LANG-EN', '--add', '1.2.3'])
        self.assertEqual(code, 0, err)
        self.assertIn(b'replace: mail\nmail: one\nmail: two\n-\n', self.output.read_bytes())
        self.assertIn(b'DESCRIPTION;LANG-EN: English\n', self.output.read_bytes())
        self.assertIn(b'1.2.3: oid-value\n', self.output.read_bytes())

    def test_empty_attribute_value_is_preserved_as_a_value(self):
        self.source.write_bytes(b'dn: cn=a,o=data\ndescription:\n\n')
        self.assertEqual(self.run_cli(['--replace', 'description'])[0], 0)
        self.assertIn(b'replace: description\ndescription: \n-\n', self.output.read_bytes())

    def test_comments_headerless_files_and_final_record_without_blank_line(self):
        self.source.write_bytes(b'# initial\n folded comment\ndn: cn=a,o=data\n'
                                b'mail: first\n# between attributes\nmail: second')
        self.assertEqual(self.run_cli(['--replace', 'mail'])[0], 0)
        self.assertIn(b'mail: first\nmail: second\n-\n\n', self.output.read_bytes())

    def test_missing_attribute_in_later_record_preserves_old_output(self):
        self.output.write_bytes(b'old')
        self.source.write_bytes(EXAMPLE + b'dn: cn=second,o=data\ncn: second\n\n')
        code, out, err = self.run_cli(['--replace', 'mail'])
        self.assertEqual(code, 1)
        self.assertIn('record 2', err)
        self.assertIn('mail', err)
        self.assertEqual(self.output.read_bytes(), b'old')
        self.assertNotIn('successfully', out)

    def test_email_is_not_silently_aliased_to_mail(self):
        code, _, err = self.run_cli(['--replace', 'email'])
        self.assertEqual(code, 1)
        self.assertIn('email', err)
        self.assertFalse(self.output.exists())

    def test_invalid_cli_choices_never_read_input(self):
        for options in ([], ['--replace', 'dn'], ['--add', 'changetype'], ['--replace', 'bad name'],
                        ['--add', 'mail\nreplace'], ['--replace', 'mail', '--add', 'MAIL'],
                        ['--replace', 'mail', '--replace', 'mail']):
            with self.subTest(options=options), patch('ldif_to_modify.read_entries') as read:
                with self.assertRaises(SystemExit) as caught:
                    self.run_cli(options)
                self.assertEqual(caught.exception.code, 2)
                read.assert_not_called()

    def test_malformed_input_is_rejected_without_replacing_output(self):
        bad_inputs = [b'', b'version: 2\n\n', b' orphan\n', b'cn: missingdn\n\n',
                      b'dn: cn=a\ndn: cn=b\nmail: v\n\n', b'dn:\nmail: value\n\n',
                      b'dn:: !!!!\nmail: value\n\n', b'dn: cn=a\nmail:: !bad\n\n',
                      b'dn: cn=a\nmail:< file:///private\n\n',
                      b'dn: cn=a\nchangetype: modify\nreplace: mail\nmail: v\n-\n\n',
                      b'dn: cn=a\nbad name: value\n\n', b'dn: cn=a\nmail: \xff\n\n',
                      b'dn: cn=a\nmail: a\x00b\n\n', b'dn: cn=a\nmail: v\n\nversion: 1\n',
                      b'dn: cn=a\nmail: v\n\ndn: cn=a\nmail: v\n\n']
        for raw in bad_inputs:
            with self.subTest(raw=raw):
                self.source.write_bytes(raw)
                self.output.write_bytes(b'old')
                self.assertEqual(self.run_cli(['--replace', 'mail'])[0], 1)
                self.assertEqual(self.output.read_bytes(), b'old')

    def test_output_cannot_alias_input(self):
        for kind in ('same', 'symlink', 'hardlink'):
            with self.subTest(kind=kind):
                target = self.directory / 'alias.ldif'
                if kind == 'same':
                    target = self.source
                elif kind == 'symlink':
                    target.symlink_to(self.source)
                else:
                    os.link(self.source, target)
                self.output = target
                self.assertEqual(self.run_cli(['--replace', 'mail'])[0], 1)
                self.assertEqual(self.source.read_bytes(), EXAMPLE)
                if target != self.source:
                    target.unlink()

    def test_empty_export_and_publication_failure(self):
        self.source.write_bytes(b'version: 1\n\n')
        self.assertEqual(self.run_cli(['--replace', 'mail'])[0], 0)
        self.assertEqual(self.output.read_bytes(), b'version: 1\n\n')
        self.source.write_bytes(EXAMPLE)
        with patch('panda_user_io.os.replace', side_effect=OSError('write failure')):
            self.assertEqual(self.run_cli(['--replace', 'mail'])[0], 1)
        self.assertEqual(self.output.read_bytes(), b'version: 1\n\n')


if __name__ == '__main__':
    unittest.main()
