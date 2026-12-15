import argparse
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import panda_user_io as files


class UserFileTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.source = self.directory / 'source.csv'

    def test_delimiters(self):
        for value, expected in [('tab', '\t'), ('TAB', '\t'), ('comma', ','), (';', ';')]:
            self.assertEqual(files.parse_delimiter(value), expected)
        for value in ('', 'many', '\r', '\n', '\0', '"'):
            with self.subTest(value=value), self.assertRaises(argparse.ArgumentTypeError):
                files.parse_delimiter(value)

    def test_csv_headers_bom_quoting_and_values(self):
        self.source.write_text('\ufeffextra\tcn\tdn\nignored\t 001 \t"cn=Área,\nNext"\n\n', encoding='utf-8')
        rows = files.read_csv_rows(self.source, ('cn', 'dn'), '\t')
        self.assertEqual(rows, [{'extra': 'ignored', 'cn': ' 001 ', 'dn': 'cn=Área,\nNext'}])

    def test_bad_csv_rejected(self):
        for text in ('', 'cn\nvalue\n', 'cn\tcn\tdn\na\tb\tc\n',
                     'cn\t\tdn\na\tb\tc\n', 'cn\tdn\na\n',
                     'cn\tdn\na\tb\tc\n', 'cn\tdn\n"unterminated\tx'):
            with self.subTest(text=text):
                self.source.write_text(text)
                with self.assertRaises(files.UserFileError):
                    files.read_csv_rows(self.source, ('cn', 'dn'), '\t')

    def test_encoding_is_explicit(self):
        self.source.write_bytes('cn\tdn\nniño\tcn=niño\n'.encode('cp1252'))
        with self.assertRaises(files.UserFileError):
            files.read_csv_rows(self.source, ('cn', 'dn'), '\t')
        self.assertEqual(files.read_csv_rows(self.source, ('cn', 'dn'), '\t', 'cp1252')[0]['cn'], 'niño')
        with self.assertRaises(files.UserFileError):
            files.read_csv_rows(self.source, ('cn', 'dn'), '\t', 'not-an-encoding')

    def test_large_fields_are_read_without_changing_global_csv_limit(self):
        import csv
        previous = csv.field_size_limit()
        self.source.write_text('cn\tdn\textra\na\tcn=a\t' + 'x' * 140000 + '\n')
        rows = files.read_csv_rows(self.source, ('cn', 'dn'), '\t')
        self.assertEqual(len(rows[0]['extra']), 140000)
        self.assertEqual(csv.field_size_limit(), previous)

    def test_publish_complete_documents(self):
        self.source.write_bytes(b'input')
        first, second = self.directory / 'first', self.directory / 'second'
        first.write_bytes(b'old')
        files.publish_documents({first: b'one', second: b'two'}, [self.source])
        self.assertEqual(first.read_bytes(), b'one')
        self.assertEqual(second.read_bytes(), b'two')
        self.assertEqual(set(self.directory.iterdir()), {first, second, self.source})

    def test_aliases_and_bad_targets_preserve_input(self):
        self.source.write_bytes(b'input')
        alias = self.directory / 'alias'
        for kind in ('same', 'symlink', 'hardlink'):
            with self.subTest(kind=kind):
                target = self.source
                if kind == 'symlink':
                    alias.symlink_to(self.source)
                    target = alias
                elif kind == 'hardlink':
                    os.link(self.source, alias)
                    target = alias
                with self.assertRaises(files.UserFileError):
                    files.publish_documents({target: b'overwrite'}, [self.source])
                self.assertEqual(self.source.read_bytes(), b'input')
                if target == alias:
                    alias.unlink()
        with self.assertRaises(files.UserFileError):
            files.publish_documents({self.directory: b'bad'}, [self.source])
        with self.assertRaises(files.UserFileError):
            files.publish_documents({self.directory / 'missing' / 'bad': b'bad'}, [self.source])

    def test_output_aliases_rejected(self):
        first, second = self.directory / 'first', self.directory / 'second'
        first.write_bytes(b'old')
        for kind in ('symlink', 'hardlink'):
            with self.subTest(kind=kind):
                if kind == 'symlink':
                    second.symlink_to(first)
                else:
                    os.link(first, second)
                with self.assertRaises(files.UserFileError):
                    files.publish_documents({first: b'a', second: b'b'}, [])
                self.assertEqual(first.read_bytes(), b'old')
                second.unlink()

    def test_staging_failure_does_not_replace_any_final(self):
        first, second = self.directory / 'first', self.directory / 'second'
        first.write_bytes(b'old-one')
        second.write_bytes(b'old-two')
        real_temporary = tempfile.NamedTemporaryFile
        calls = 0

        def stage(*args, **kwargs):
            nonlocal calls
            calls += 1
            self.assertEqual(first.read_bytes(), b'old-one')
            self.assertEqual(second.read_bytes(), b'old-two')
            if calls == 2:
                raise OSError('staging failure')
            return real_temporary(*args, **kwargs)

        with patch('panda_user_io.tempfile.NamedTemporaryFile', side_effect=stage):
            with self.assertRaises(files.UserFileError):
                files.publish_documents({first: b'new-one', second: b'new-two'}, [])
        self.assertEqual(first.read_bytes(), b'old-one')
        self.assertEqual(second.read_bytes(), b'old-two')
        self.assertEqual(set(self.directory.iterdir()), {first, second})

    def test_replacement_failure_reports_nontransactional_state_and_cleans_temps(self):
        first, second = self.directory / 'first', self.directory / 'second'
        first.write_bytes(b'old-one')
        second.write_bytes(b'old-two')
        real_replace = os.replace
        calls = 0

        def replace(source, target):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError('replace failure')
            real_replace(source, target)

        with patch('panda_user_io.os.replace', side_effect=replace):
            with self.assertRaises(files.UserFileError) as caught:
                files.publish_documents({first: b'new-one', second: b'new-two'}, [])
        self.assertIn('rerun', str(caught.exception).lower())
        self.assertEqual(first.read_bytes(), b'new-one')
        self.assertEqual(second.read_bytes(), b'old-two')
        self.assertEqual(set(self.directory.iterdir()), {first, second})


if __name__ == '__main__':
    unittest.main()
