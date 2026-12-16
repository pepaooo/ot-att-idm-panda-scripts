import argparse
import base64
import copy
import contextlib
import csv
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import export_users
import panda_users_to_proveedores as converter


REQUIRED = ['username', 'firstname', 'lastname', 'email', 'isExternal', 'managerUsername',
            'template.key', 'area.key', 'level.key', 'status']
ROLE_BASE = ('cn=Level10,cn=RoleDefs,cn=RoleConfig,cn=AppConfig,cn=User Application Driver,'
             'cn=DriverSet1,ou=idm,ou=services,o=system')
PROFILE_DN = 'cn=PANDA-5-VEN-ULOTH,' + ROLE_BASE
ACCOUNT_DN = 'cn=PANDA-Account,' + ROLE_BASE
MANAGER_DN = 'cn=Boss01,ou=users,ou=att,o=data'
OUTPUTS = ['proveedores.ldif', 'asignacionesRolesPerfil.csv',
           'asignacionesRolesCuenta.csv', 'revisionProveedores.csv']


def account(username='vendor01', **changes):
    result = {'username': username, 'firstname': 'Jane', 'lastname': 'Angilo Cab',
              'email': 'vendor@example.test', 'isExternal': 'true', 'managerUsername': 'BOSS01',
              'template.key': '5', 'area.key': 'VEN', 'level.key': 'ULOTH',
              'status': 'E', 'unused': 'ignored'}
    result.update(changes)
    return result


def parse_ldif(document):
    """Independent test reader: unfold, separate records, decode base64 values."""
    lines = []
    for line in document.splitlines():
        if line.startswith(b' '):
            lines[-1] += line[1:]
        else:
            lines.append(line)
    entries, current = [], {}
    for line in lines + [b'']:
        if not line:
            if 'dn' in current:
                entries.append(current)
            current = {}
            continue
        if line.startswith(b'#'):
            continue
        name, value = line.split(b':', 1)
        if value.startswith(b':'):
            decoded = base64.b64decode(value[1:].strip(), validate=True).decode('utf-8')
        else:
            decoded = value[1:].decode('utf-8') if value.startswith(b' ') else value.decode('utf-8')
        current.setdefault(name.decode('ascii'), []).append(decoded)
    return entries


class ProveedoresTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.users = self.directory / 'users.csv'
        self.roles = self.directory / 'roles.csv'
        self.idm = self.directory / 'idm.csv'
        self.output = self.directory / 'out'
        self.user_rows = [account()]
        self.role_rows = [{'Name': 'A different name', 'Id': '5-VEN-ULOTH', 'DN': PROFILE_DN}]
        self.idm_rows = [{'cn': 'boss01', 'dn': MANAGER_DN, 'givenName': 'Not Jane',
                          'surname': 'Not Angilo', 'loginDisabled': 'TRUE', 'mail': 'idm@example.test'}]
        self.save()

    def write_csv(self, path, headers, rows, delimiter='\t', encoding='utf-8-sig'):
        with path.open('w', encoding=encoding, newline='') as handle:
            writer = csv.DictWriter(handle, fieldnames=headers, delimiter=delimiter)
            writer.writeheader()
            writer.writerows(rows)

    def save(self):
        self.write_csv(self.users, ['unused'] + list(reversed(REQUIRED)), self.user_rows)
        self.write_csv(self.roles, ['DN', 'Name', 'Id'], self.role_rows, ',')
        self.write_csv(self.idm, ['surname', 'dn', 'loginDisabled', 'cn', 'givenName', 'mail'], self.idm_rows)

    def run_cli(self, extra=()):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = converter.main([str(self.users), '--role-mapping', str(self.roles),
                                   '--idm-users', str(self.idm), '--output-dir', str(self.output), *extra])
        return code, out.getvalue(), err.getvalue()

    def read_output(self, filename, delimiter='\t'):
        with (self.output / filename).open(encoding='utf-8', newline='') as handle:
            return list(csv.DictReader(handle, delimiter=delimiter))

    def entries(self):
        return parse_ldif((self.output / 'proveedores.ldif').read_bytes())

    def assert_aligned(self, usernames):
        entries = self.entries()
        self.assertEqual([entry['cn'][0] for entry in entries], usernames)
        dns = [entry['dn'][0] for entry in entries]
        for name in ('asignacionesRolesPerfil.csv', 'asignacionesRolesCuenta.csv'):
            rows = self.read_output(name)
            self.assertEqual([row['member'] for row in rows], dns)
            with (self.output / name).open() as handle:
                self.assertEqual(next(csv.reader(handle, delimiter='\t')), ['cn-role-10', 'member'])

    def test_application_attributes_and_both_roles_exactly_match_accounts(self):
        code, out, err = self.run_cli()
        self.assertEqual(code, 0, err)
        self.assert_aligned(['vendor01'])
        entry = self.entries()[0]
        self.assertEqual(entry['dn'], ['cn=vendor01,ou=proveedores,ou=accounts,ou=att,o=data'])
        self.assertEqual(entry['cn'], ['vendor01'])
        self.assertEqual(entry['givenName'], ['Jane'])
        self.assertEqual(entry['sn'], ['Angilo Cab'])
        self.assertEqual(entry['fullName'], ['Jane Angilo Cab'])
        self.assertEqual(entry['mail'], ['vendor@example.test'])
        self.assertEqual(entry['CustApplications'], ['PANDA'])
        self.assertEqual(entry['loginDisabled'], ['FALSE'])
        self.assertEqual(entry.get('DirXML-Associations'), [
            'cn=MID-PANDA,cn=DriverSet1,ou=idm,ou=services,o=system#1#vendor01'])
        self.assertEqual(entry['manager'], [MANAGER_DN])
        self.assertNotIn('CustPndVendor', entry)
        self.assertNotIn('changetype', entry)
        self.assertEqual(entry['objectClass'], ['CustomUser', 'DirXML-EntitlementRecipient', 'inetOrgPerson',
                                              'ndsLoginProperties', 'nrfIdentity', 'organizationalPerson', 'Person', 'Top'])
        self.assertEqual(self.read_output('asignacionesRolesPerfil.csv')[0]['cn-role-10'], PROFILE_DN)
        self.assertEqual(self.read_output('asignacionesRolesCuenta.csv')[0]['cn-role-10'], ACCOUNT_DN)
        self.assertEqual(self.read_output('revisionProveedores.csv'), [])
        self.assertIn('1 accepted', out)

    def test_idm_only_resolves_manager_and_never_filters_accounts(self):
        self.assertEqual(self.run_cli()[0], 0)
        before = self.entries()
        self.idm_rows[0].update(givenName='Something Else', surname='Changed', loginDisabled='FALSE',
                                mail='changed-idm@example.test')
        self.idm_rows.append(dict(self.idm_rows[0], cn='vendor01', dn='cn=vendor01,ou=users,ou=att,o=data'))
        self.save()
        self.assertEqual(self.run_cli()[0], 0)
        self.assertEqual(self.entries(), before)

    def test_missing_profiles_skip_all_outputs_missing_managers_keep_all(self):
        self.user_rows = [account(), account('internal', isExternal='false', firstname=''),
                          account('unmapped', **{'template.key': '999', 'managerUsername': ''}),
                          account('missing_manager', managerUsername=''),
                          account('unknown_manager', managerUsername='not-found'),
                          account('blank_key', **{'template.key': ''})]
        self.save()
        self.assertEqual(self.run_cli()[0], 0)
        self.assert_aligned(['vendor01', 'missing_manager', 'unknown_manager'])
        self.assertTrue(all('manager' not in entry for entry in self.entries()[1:]))
        review = self.read_output('revisionProveedores.csv')
        self.assertEqual([row['action'] for row in review], ['skipped', 'manager_omitted', 'manager_omitted', 'skipped'])
        self.assertEqual([row['sourceRow'] for row in review], ['3', '4', '5', '6'])
        self.assertEqual(review[0]['profileId'], '999-VEN-ULOTH')

    def test_boolean_variants_and_duplicate_unused_fields(self):
        self.user_rows = [account(isExternal=' TRUE '), account(isExternal='1', unused='changed'),
                          account('skip0', isExternal='0'), account('skipfalse', isExternal='FALSE')]
        self.save()
        self.assertEqual(self.run_cli()[0], 0)
        self.assert_aligned(['vendor01'])
        self.assertEqual(self.read_output('revisionProveedores.csv')[0]['action'], 'duplicate_ignored')

    def test_invalid_candidate_data_and_conflicting_duplicates_preserve_finals(self):
        bad_rows = [[account(isExternal='')], [account(isExternal='yes')], [account(firstname=' ')],
                    [account(lastname='')], [account(email='')], [account(username='')],
                    [account(username='bad\nname')], [account(email='bad\x00mail')],
                    [account(), account(firstname='Changed')], [account(), account('VENDOR01')],
                    [account(**{'template.key': 'A-B', 'area.key': 'C', 'level.key': 'D'}),
                     account('second', **{'template.key': 'A', 'area.key': 'B-C', 'level.key': 'D'})]]
        self.output.mkdir()
        for filename in OUTPUTS:
            (self.output / filename).write_text('old')
        for rows in bad_rows:
            with self.subTest(rows=rows):
                self.user_rows = rows
                self.save()
                code, out, _ = self.run_cli()
                self.assertEqual(code, 1)
                self.assertNotIn('successfully', out)
                self.assertTrue(all((self.output / filename).read_text() == 'old' for filename in OUTPUTS))

    def test_role_and_manager_conflicts_or_controls_fail(self):
        for kind in ('role_conflict', 'manager_conflict', 'role_control', 'manager_control', 'blank_id', 'blank_cn'):
            with self.subTest(kind=kind):
                self.role_rows = [{'Id': '5-VEN-ULOTH', 'DN': PROFILE_DN, 'Name': 'ignored'}]
                self.idm_rows = [{'cn': 'boss01', 'dn': MANAGER_DN}]
                if kind == 'role_conflict':
                    self.role_rows.append(dict(self.role_rows[0], DN='cn=different'))
                elif kind == 'manager_conflict':
                    self.idm_rows.append({'cn': 'BOSS01', 'dn': 'cn=different'})
                elif kind == 'role_control':
                    self.role_rows[0]['DN'] = 'cn=bad\nvalue'
                elif kind == 'manager_control':
                    self.idm_rows[0]['dn'] = 'cn=bad\0value'
                elif kind == 'blank_id':
                    self.role_rows[0]['Id'] = ''
                else:
                    self.idm_rows[0]['cn'] = ''
                self.write_csv(self.roles, ['Name', 'Id', 'DN'], self.role_rows, ',')
                self.write_csv(self.idm, ['cn', 'dn'], self.idm_rows)
                self.assertEqual(self.run_cli()[0], 1)

    def test_identical_lookup_duplicates_and_exact_leading_zero_keys(self):
        self.user_rows = [account(**{'template.key': '005'})]
        dn = 'cn=role-from-mapping,' + ROLE_BASE
        self.role_rows = [{'Name': 'not used', 'Id': '005-VEN-ULOTH', 'DN': dn}] * 2
        self.idm_rows *= 2
        self.save()
        self.assertEqual(self.run_cli()[0], 0)
        self.assertEqual(self.read_output('asignacionesRolesPerfil.csv')[0]['cn-role-10'], dn)

    def test_unicode_base64_newlines_folding_and_dn_escaping(self):
        username = ' #A,+"\\<>;= '
        self.user_rows = [account(username, firstname='  José\nNext\rEnd ', lastname='Á' * 150)]
        self.save()
        self.assertEqual(self.run_cli()[0], 0)
        self.assert_aligned([username])
        entry = self.entries()[0]
        self.assertEqual(entry['cn'], [username])
        self.assertEqual(entry['givenName'], ['  José\nNext\rEnd '])
        self.assertEqual(entry['sn'], ['Á' * 150])
        self.assertEqual(entry.get('DirXML-Associations'), [
            'cn=MID-PANDA,cn=DriverSet1,ou=idm,ou=services,o=system#1#' + username])
        self.assertEqual(entry['dn'], ['cn=\\ #A\\,\\+\\"\\\\\\<\\>\\;\\=\\ ,ou=proveedores,ou=accounts,ou=att,o=data'])
        raw = (self.output / 'proveedores.ldif').read_bytes()
        self.assertIn(b'givenName:: ', raw)
        self.assertTrue(all(len(line) <= 76 for line in raw.splitlines()))
        self.assertIn(b'\n ', raw)
        self.assertTrue(raw.startswith(b'version: 1\n\n'))

    def test_zero_accounts_and_all_unmapped(self):
        for rows in ([], [account(isExternal='false')], [account(**{'template.key': 'missing'})]):
            with self.subTest(rows=rows):
                self.user_rows = rows
                self.save()
                self.assertEqual(self.run_cli()[0], 0)
                self.assert_aligned([])

    def test_input_and_output_delimiters_and_explicit_legacy_encoding(self):
        self.write_csv(self.users, REQUIRED + ['unused'], self.user_rows, ',')
        self.write_csv(self.roles, ['Name', 'Id', 'DN'], self.role_rows, ';')
        self.idm_rows[0]['givenName'] = 'Niño'
        self.write_csv(self.idm, ['cn', 'dn', 'givenName', 'surname', 'loginDisabled', 'mail'], self.idm_rows,
                       '|', 'cp1252')
        arguments = ['--delimiter', 'comma', '--role-delimiter', ';', '--idm-delimiter', '|',
                     '--output-delimiter', ';']
        self.assertEqual(self.run_cli(arguments)[0], 1)
        self.assertEqual(self.run_cli(arguments + ['--idm-encoding', 'cp1252'])[0], 0)
        for name in ('asignacionesRolesPerfil.csv', 'asignacionesRolesCuenta.csv'):
            self.assertEqual(self.read_output(name, ';')[0]['member'], self.entries()[0]['dn'][0])

    def test_malformed_inputs_fail_without_outputs(self):
        for text in ('username\tusername\nA\tB\n', 'username\nA\n',
                     '\t'.join(REQUIRED) + '\nonly-one\n', '\t'.join(REQUIRED) + '\n"bad'):
            with self.subTest(text=text):
                self.users.write_text(text)
                self.assertEqual(self.run_cli()[0], 1)
                self.assertFalse(self.output.exists())

    def test_output_aliases_to_inputs_and_each_other(self):
        self.output.mkdir()
        (self.output / 'proveedores.ldif').symlink_to(self.users)
        before = self.users.read_bytes()
        self.assertEqual(self.run_cli()[0], 1)
        self.assertEqual(self.users.read_bytes(), before)
        (self.output / 'proveedores.ldif').unlink()
        target = self.output / 'asignacionesRolesPerfil.csv'
        target.write_text('old')
        os.link(target, self.output / 'asignacionesRolesCuenta.csv')
        self.assertEqual(self.run_cli()[0], 1)
        self.assertEqual(target.read_text(), 'old')

    def test_publishing_failures_never_claim_success(self):
        self.assertEqual(self.run_cli()[0], 0)
        before = {name: (self.output / name).read_bytes() for name in OUTPUTS}
        with patch('panda_user_io.tempfile.NamedTemporaryFile', side_effect=OSError('disk full')):
            self.assertEqual(self.run_cli()[0], 1)
        self.assertEqual({name: (self.output / name).read_bytes() for name in OUTPUTS}, before)
        with patch('panda_user_io.os.replace', side_effect=OSError('replace error')):
            code, out, err = self.run_cli()
        self.assertEqual(code, 1)
        self.assertNotIn('successfully', out)
        self.assertIn('Rerun', err)

    def test_review_source_row_counts_logical_multiline_records(self):
        self.user_rows = [account(firstname='First\nSecond'), account('missing', managerUsername='')]
        self.save()
        self.assertEqual(self.run_cli()[0], 0)
        self.assertEqual(self.read_output('revisionProveedores.csv')[0]['sourceRow'], '2')

    def test_exported_csv_is_directly_consumable(self):
        record = {'username': 'from_api', 'firstname': 'Jane', 'lastname': 'Angilo Cab',
                  'email': 'vendor@example.test', 'isExternal': True, 'managerUsername': None, 'status': 'E',
                  'profile': {'template': {'name': 'Vendor', 'key': '5'},
                              'area': {'name': 'Vendor', 'key': 'VEN'},
                              'level': {'name': 'Other', 'key': 'ULOTH'}}}
        headers, rows = export_users.flatten_users([record])
        self.users.write_bytes(export_users.render_users_csv(headers, rows, '\t'))
        self.assertEqual(self.run_cli()[0], 0)
        self.assert_aligned(['from_api'])
        self.assertNotIn('manager', self.entries()[0])

    def test_exported_large_unused_field_does_not_prevent_conversion(self):
        self.user_rows[0]['unused'] = 'a' * 140000
        self.save()
        self.assertEqual(self.run_cli()[0], 0)
        self.assert_aligned(['vendor01'])

    def test_quote_delimiter_fails_before_replacing_any_output(self):
        self.assertEqual(self.run_cli()[0], 0)
        before = {name: (self.output / name).read_bytes() for name in OUTPUTS}
        for flag in ('--delimiter', '--role-delimiter', '--idm-delimiter', '--output-delimiter'):
            with self.subTest(flag=flag):
                with self.assertRaises(SystemExit) as caught:
                    self.run_cli([flag, '"'])
                self.assertEqual(caught.exception.code, 2)
                self.assertEqual({name: (self.output / name).read_bytes() for name in OUTPUTS}, before)

    def test_include_unmapped_users_ldif_superset_and_equal_assignment_subsets(self):
        self.user_rows = [account('unmapped', status='D', **{'template.key': '999'}),
                          account('mapped'), account('blank_profile', **{'template.key': ''}),
                          account('second_mapped', status='D'),
                          account('invalid_status', status='unexpected', managerUsername='missing')]
        self.save()
        code, out, err = self.run_cli(['--include-unmapped-users'])
        self.assertEqual(code, 0, err)
        entries = self.entries()
        self.assertEqual([entry['cn'][0] for entry in entries],
                         ['unmapped', 'mapped', 'blank_profile', 'second_mapped'])
        self.assertEqual([entry['loginDisabled'][0] for entry in entries], ['TRUE', 'FALSE', 'FALSE', 'TRUE'])
        expected_members = ['cn=mapped,ou=proveedores,ou=accounts,ou=att,o=data',
                            'cn=second_mapped,ou=proveedores,ou=accounts,ou=att,o=data']
        for filename in ('asignacionesRolesPerfil.csv', 'asignacionesRolesCuenta.csv'):
            self.assertEqual([row['member'] for row in self.read_output(filename)], expected_members)
        self.assertEqual([entry['manager'] for entry in entries], [[MANAGER_DN]] * 4)
        self.assertEqual([row['action'] for row in self.read_output('revisionProveedores.csv')],
                         ['ldif_only', 'ldif_only', 'skipped'])
        self.assertIn('4 accepted LDIF accounts', out)
        self.assertIn('2 assigned accounts', out)
        self.assertIn('2 LDIF-only accounts', out)
        self.assertIn('1 invalid-status skips', out)

    def test_all_unmapped_users_option_emits_no_account_or_profile_roles(self):
        self.user_rows = [account('no_role', **{'template.key': 'missing'}),
                          account('blank_role', managerUsername='', **{'area.key': ''})]
        self.save()
        self.assertEqual(self.run_cli(['--include-unmapped-users'])[0], 0)
        self.assertEqual([entry['cn'][0] for entry in self.entries()], ['no_role', 'blank_role'])
        self.assertEqual(self.read_output('asignacionesRolesPerfil.csv'), [])
        self.assertEqual(self.read_output('asignacionesRolesCuenta.csv'), [])
        self.assertIn('manager', self.entries()[0])
        self.assertNotIn('manager', self.entries()[1])
        review = self.read_output('revisionProveedores.csv')
        self.assertEqual([row['action'] for row in review], ['ldif_only', 'ldif_only', 'manager_omitted'])
        self.assertEqual([row['sourceRow'] for row in review], ['1', '2', '2'])

    def test_status_normalization_and_invalid_values_skip_only_affected_accounts(self):
        for flags in ([], ['--include-unmapped-users']):
            with self.subTest(flags=flags):
                self.user_rows = [account('enabled', status=' e '), account('disabled', status=' d '),
                                  account('blank', status=''), account('unknown', status='X'),
                                  account('invalid_unmapped', status='invalid', managerUsername='',
                                          **{'template.key': ''}),
                                  account('internal', status='', isExternal='false')]
                self.save()
                code, _, err = self.run_cli(flags)
                self.assertEqual(code, 0, err)
                self.assert_aligned(['enabled', 'disabled'])
                self.assertEqual([entry['loginDisabled'][0] for entry in self.entries()], ['FALSE', 'TRUE'])
                review = self.read_output('revisionProveedores.csv')
                self.assertEqual([row['username'] for row in review], ['blank', 'unknown', 'invalid_unmapped'])
                self.assertTrue(all(row['action'] == 'skipped' and 'status' in row['reason'].lower() for row in review))

    def test_missing_status_header_preserves_all_existing_outputs(self):
        self.assertEqual(self.run_cli()[0], 0)
        before = {name: (self.output / name).read_bytes() for name in OUTPUTS}
        headers = [name for name in REQUIRED if name != 'status']
        rows = [{name: self.user_rows[0][name] for name in headers}]
        self.write_csv(self.users, headers, rows)
        code, _, _ = self.run_cli()
        self.assertEqual(code, 1)
        self.assertEqual({name: (self.output / name).read_bytes() for name in OUTPUTS}, before)

    def test_invalid_status_does_not_bypass_required_account_validation(self):
        self.assertEqual(self.run_cli()[0], 0)
        before = {name: (self.output / name).read_bytes() for name in OUTPUTS}
        for flags in ([], ['--include-unmapped-users']):
            for changes in ({'username': ''}, {'firstname': ' '}, {'lastname': ''}, {'email': ''},
                            {'username': 'bad\rname'}, {'email': 'bad\x00mail'}):
                with self.subTest(flags=flags, changes=changes):
                    self.user_rows = [account('valid'), account(status='invalid', **changes)]
                    self.save()
                    code, _, _ = self.run_cli(flags)
                    self.assertEqual(code, 1)
                    self.assertEqual({name: (self.output / name).read_bytes() for name in OUTPUTS}, before)

    def test_equivalent_status_duplicates_collapse_but_conflicting_statuses_fail(self):
        self.user_rows = [account(status=' E '), account(status='e')]
        self.save()
        self.assertEqual(self.run_cli()[0], 0)
        self.assert_aligned(['vendor01'])
        self.assertEqual(self.read_output('revisionProveedores.csv')[0]['action'], 'duplicate_ignored')
        before = {name: (self.output / name).read_bytes() for name in OUTPUTS}
        self.user_rows = [account(status='E'), account(status='D')]
        self.save()
        self.assertEqual(self.run_cli()[0], 1)
        self.assertEqual({name: (self.output / name).read_bytes() for name in OUTPUTS}, before)

    def test_association_uses_original_unicode_username_for_ldif_only_accounts(self):
        username = 'á' * 80 + ',+user'
        self.user_rows = [account(username, status='E', **{'template.key': 'missing'})]
        self.save()
        self.assertEqual(self.run_cli(['--include-unmapped-users'])[0], 0)
        entry = self.entries()[0]
        self.assertEqual(entry.get('DirXML-Associations'), [
            'cn=MID-PANDA,cn=DriverSet1,ou=idm,ou=services,o=system#1#' + username])
        self.assertIn('\\,\\+', entry['dn'][0])
        raw = (self.output / 'proveedores.ldif').read_bytes()
        self.assertIn(b'DirXML-Associations:: ', raw)
        self.assertTrue(all(len(line) <= 76 for line in raw.splitlines()))
        self.assertEqual(self.read_output('asignacionesRolesCuenta.csv'), [])

    def test_prepared_counts_separate_ldif_assignments_and_exclusions(self):
        rows = [account(), account('unmapped', **{'template.key': 'missing'}),
                account('invalid', status=''), account('missing_manager', managerUsername='')]
        accounts, _, counts = converter.prepare_accounts(rows, {'5-VEN-ULOTH': PROFILE_DN},
                                                        {'boss01': MANAGER_DN}, True)
        self.assertEqual(len(accounts), 3)
        self.assertEqual({key: counts.get(key) for key in ('accepted', 'assigned', 'ldif_only',
                                                          'skipped', 'invalid_status', 'omitted_managers')},
                         {'accepted': 3, 'assigned': 2, 'ldif_only': 1, 'skipped': 0,
                          'invalid_status': 1, 'omitted_managers': 1})

    def test_omit_panda_attributes_only_removes_both_attributes_from_each_ldif_entry(self):
        self.user_rows = [account('mapped', status='D'),
                          account('unmapped', **{'template.key': 'missing'})]
        self.save()
        for flags in ([], ['--include-unmapped-users']):
            with self.subTest(flags=flags):
                self.assertEqual(self.run_cli(flags)[0], 0)
                original_entries = self.entries()
                other_files = {name: (self.output / name).read_bytes() for name in OUTPUTS if name != 'proveedores.ldif'}
                for entry in original_entries:
                    if entry['loginDisabled'] == ['FALSE']:
                        self.assertIn('CustApplications', entry)
                        self.assertIn('DirXML-Associations', entry)
                    else:
                        self.assertNotIn('CustApplications', entry)
                        self.assertNotIn('DirXML-Associations', entry)
                code, _, err = self.run_cli([*flags, '--omit-panda-attributes'])
                self.assertEqual(code, 0, err)
                expected_entries = [{name: values for name, values in entry.items()
                                     if name not in ('CustApplications', 'DirXML-Associations')}
                                    for entry in original_entries]
                self.assertEqual(self.entries(), expected_entries)
                self.assertEqual({name: (self.output / name).read_bytes() for name in other_files}, other_files)

    def test_email_affixes_wrap_the_complete_address_only(self):
        self.assertEqual(self.run_cli()[0], 0)
        original_entry = self.entries()[0]
        original_input = self.users.read_bytes()
        other_files = {name: (self.output / name).read_bytes() for name in OUTPUTS if name != 'proveedores.ldif'}
        cases = [(['--email-prefix', 'test_'], 'test_vendor@example.test'),
                 (['--email-suffix', '.disabled'], 'vendor@example.test.disabled'),
                 (['--email-prefix', 'test_', '--email-suffix', '.disabled'], 'test_vendor@example.test.disabled')]
        for flags, expected in cases:
            with self.subTest(flags=flags):
                code, _, err = self.run_cli(flags)
                self.assertEqual(code, 0, err)
                self.assertEqual(self.entries(), [{**original_entry, 'mail': [expected]}])
                self.assertEqual(self.users.read_bytes(), original_input)
                self.assertEqual({name: (self.output / name).read_bytes() for name in other_files}, other_files)

    def test_explicit_empty_email_affixes_preserve_ldif_bytes(self):
        self.assertEqual(self.run_cli()[0], 0)
        original = (self.output / 'proveedores.ldif').read_bytes()
        self.assertEqual(self.run_cli(['--email-prefix', '', '--email-suffix', ''])[0], 0)
        self.assertEqual((self.output / 'proveedores.ldif').read_bytes(), original)

    def test_email_affixes_compose_with_unmapped_and_attribute_omission_options(self):
        self.user_rows = [account('mapped'), account('unmapped', **{'template.key': 'missing'})]
        self.save()
        flags = ['--include-unmapped-users', '--omit-panda-attributes']
        self.assertEqual(self.run_cli(flags)[0], 0)
        other_files = {name: (self.output / name).read_bytes() for name in OUTPUTS if name != 'proveedores.ldif'}
        self.assertEqual(self.run_cli([*flags, '--email-prefix', 'test_', '--email-suffix', '.disabled'])[0], 0)
        entries = self.entries()
        self.assertEqual([entry['cn'][0] for entry in entries], ['mapped', 'unmapped'])
        for entry in entries:
            self.assertEqual(entry['mail'], ['test_vendor@example.test.disabled'])
            self.assertNotIn('CustApplications', entry)
            self.assertNotIn('DirXML-Associations', entry)
        self.assertEqual({name: (self.output / name).read_bytes() for name in other_files}, other_files)

    def test_unicode_and_boundary_spaces_in_email_affixes_survive_ldif_folding(self):
        prefix = ' Á' * 100
        suffix = 'é.disabled '
        self.assertEqual(self.run_cli(['--email-prefix', prefix, '--email-suffix', suffix])[0], 0)
        self.assertEqual(self.entries()[0]['mail'], [(' Á' * 100) + 'vendor@example.testé.disabled '])
        raw = (self.output / 'proveedores.ldif').read_bytes()
        self.assertIn(b'mail:: ', raw)
        self.assertTrue(all(len(line) <= 76 for line in raw.splitlines()))

    def test_email_affix_rendering_does_not_mutate_prepared_accounts(self):
        accounts, review, _ = converter.prepare_accounts([account()], {'5-VEN-ULOTH': PROFILE_DN},
                                                       {'boss01': MANAGER_DN})
        original = copy.deepcopy(accounts)
        documents = converter.build_documents(accounts, review, self.output, '\t',
                                              email_prefix='test_', email_suffix='.disabled')
        self.assertEqual(parse_ldif(documents[self.output / 'proveedores.ldif'])[0]['mail'],
                         ['test_vendor@example.test.disabled'])
        self.assertEqual(accounts, original)

    def test_invalid_email_affixes_fail_before_input_reads_or_publication(self):
        invalid_values = ['bad\n', '\rbad', 'bad\x00', 'bad\t', '\x7fbad', '\ud800']
        for flag in ('--email-prefix', '--email-suffix'):
            for value in invalid_values:
                with self.subTest(flag=flag, value_index=invalid_values.index(value)):
                    with self.assertRaises(argparse.ArgumentTypeError):
                        converter.parse_email_affix(value)
                    with patch('panda_users_to_proveedores.read_csv_rows') as read, \
                            patch('panda_users_to_proveedores.publish_documents') as publish:
                        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
                            converter.main(['missing-users.csv', '--role-mapping', 'missing-roles.csv',
                                            '--idm-users', 'missing-idm.csv', flag, value])
                        self.assertEqual(caught.exception.code, 2)
                        read.assert_not_called()
                        publish.assert_not_called()

    def test_optional_vendor_column_sets_ldif_attribute_without_changing_csv_outputs(self):
        self.assertEqual(self.run_cli()[0], 0)
        original_entry = self.entries()[0]
        other_files = {name: (self.output / name).read_bytes() for name in OUTPUTS if name != 'proveedores.ldif'}
        for value in ('00123', ' 00Á & Vendor '):
            with self.subTest(value=value):
                self.write_csv(self.users, ['cve_vendor'] + REQUIRED + ['unused'],
                               [account(cve_vendor=value)])
                original_input = self.users.read_bytes()
                code, _, err = self.run_cli()
                self.assertEqual(code, 0, err)
                self.assertEqual(self.entries(), [{**original_entry, 'CustPndVendor': [value]}])
                self.assertEqual(self.users.read_bytes(), original_input)
                self.assertEqual({name: (self.output / name).read_bytes() for name in other_files}, other_files)

    def test_blank_vendor_values_omit_attribute(self):
        for value in ('', ' \t '):
            with self.subTest(value=value):
                self.write_csv(self.users, REQUIRED + ['unused', 'cve_vendor'], [account(cve_vendor=value)])
                self.assertEqual(self.run_cli()[0], 0)
                self.assertNotIn('CustPndVendor', self.entries()[0])

    def test_vendor_attribute_is_included_for_ldif_only_accounts_with_panda_attributes_omitted(self):
        rows = [account('mapped', cve_vendor='001'),
                account('unmapped', cve_vendor='002', **{'template.key': 'missing'})]
        self.write_csv(self.users, REQUIRED + ['unused', 'cve_vendor'], rows)
        self.assertEqual(self.run_cli(['--include-unmapped-users', '--omit-panda-attributes'])[0], 0)
        entries = self.entries()
        self.assertEqual([entry['cn'][0] for entry in entries], ['mapped', 'unmapped'])
        self.assertEqual([entry.get('CustPndVendor') for entry in entries], [['001'], ['002']])
        self.assertTrue(all('CustApplications' not in entry and 'DirXML-Associations' not in entry for entry in entries))
        self.assertEqual(len(self.read_output('asignacionesRolesCuenta.csv')), 1)

    def test_conflicting_vendor_values_for_duplicate_account_preserve_existing_outputs(self):
        self.write_csv(self.users, REQUIRED + ['unused', 'cve_vendor'], [account(cve_vendor='001')])
        self.assertEqual(self.run_cli()[0], 0)
        before = {name: (self.output / name).read_bytes() for name in OUTPUTS}
        self.write_csv(self.users, REQUIRED + ['unused', 'cve_vendor'],
                       [account(cve_vendor='001'), account(cve_vendor='002')])
        self.assertEqual(self.run_cli()[0], 1)
        self.assertEqual({name: (self.output / name).read_bytes() for name in OUTPUTS}, before)

    def test_vendor_is_not_taken_from_manager_lookup(self):
        self.write_csv(self.idm, ['cn', 'dn', 'cve_vendor'],
                       [{'cn': 'boss01', 'dn': MANAGER_DN, 'cve_vendor': 'wrong-source'}])
        self.assertEqual(self.run_cli()[0], 0)
        self.assertNotIn('CustPndVendor', self.entries()[0])
        self.write_csv(self.users, REQUIRED + ['unused', 'cve_vendor'], [account(cve_vendor='001')])
        self.assertEqual(self.run_cli()[0], 0)
        self.assertEqual(self.entries()[0].get('CustPndVendor'), ['001'])

    def test_panda_attributes_are_only_written_for_enabled_accounts(self):
        rows = [account('mapped_enabled', status=' e ', cve_vendor='001'),
                account('mapped_disabled', status='D', cve_vendor='002'),
                account('unmapped_enabled', status='E', cve_vendor='003', **{'template.key': 'missing'}),
                account('unmapped_disabled', status=' d ', cve_vendor='004', **{'template.key': 'missing'})]
        self.write_csv(self.users, REQUIRED + ['unused', 'cve_vendor'], rows)
        flags = ['--include-unmapped-users']
        self.assertEqual(self.run_cli(flags)[0], 0)
        entries = self.entries()
        self.assertEqual([entry['cn'][0] for entry in entries],
                         ['mapped_enabled', 'mapped_disabled', 'unmapped_enabled', 'unmapped_disabled'])
        self.assertEqual([entry['loginDisabled'][0] for entry in entries], ['FALSE', 'TRUE', 'FALSE', 'TRUE'])
        self.assertEqual([entry['CustPndVendor'][0] for entry in entries], ['001', '002', '003', '004'])
        for entry in entries:
            if entry['loginDisabled'] == ['FALSE']:
                self.assertEqual(entry.get('CustApplications'), ['PANDA'])
                self.assertEqual(entry.get('DirXML-Associations'), [
                    'cn=MID-PANDA,cn=DriverSet1,ou=idm,ou=services,o=system#1#' + entry['cn'][0]])
            else:
                self.assertNotIn('CustApplications', entry)
                self.assertNotIn('DirXML-Associations', entry)
        other_files = {name: (self.output / name).read_bytes() for name in OUTPUTS if name != 'proveedores.ldif'}
        self.assertEqual(len(self.read_output('asignacionesRolesPerfil.csv')), 2)
        self.assertEqual(len(self.read_output('asignacionesRolesCuenta.csv')), 2)
        self.assertEqual(self.run_cli([*flags, '--omit-panda-attributes'])[0], 0)
        expected = [{name: values for name, values in entry.items()
                     if name not in ('CustApplications', 'DirXML-Associations')} for entry in entries]
        self.assertEqual(self.entries(), expected)
        self.assertEqual({name: (self.output / name).read_bytes() for name in other_files}, other_files)


if __name__ == '__main__':
    unittest.main()
