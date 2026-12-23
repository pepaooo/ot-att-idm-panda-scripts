# PANDA bulk export and IdM provisioning

Python tools to export PANDA application data and prepare IdM resources, roles,
catalog mappings, and Proveedores accounts. The converters generate files for
review and import; they do not apply changes to IdM.
The update commands directly change account status or selected data in the application API.

Requires **Python 3.9+**. No additional packages are needed. Run commands from
the project directory and keep the shared Python modules beside the scripts.

## Scripts

| Script | Purpose | Documentation |
| --- | --- | --- |
| [export_profile_catalogs.py](export_profile_catalogs.py) | Export all profiles and template/area/level catalogs | [Reference](docs/script-reference.md#export-profile-catalogs) |
| [export_vendor_catalog.py](export_vendor_catalog.py) | Export vendors to CSV and XML | [Reference](docs/script-reference.md#export-vendors) |
| [export_users.py](export_users.py) | Export users, optionally filtered by status or external flag | [Reference](docs/script-reference.md#export-users) |
| [update_user_status.py](update_user_status.py) | Enable/disable application accounts and record each result | [Reference](docs/script-reference.md#update-user-status) |
| [update_user_data.py](update_user_data.py) | Update selected firstname/lastname/email values from CSV | [Reference](docs/script-reference.md#update-user-data) |
| [panda_profiles_to_resource_csv.py](panda_profiles_to_resource_csv.py) | Generate resource, Level 10 role, association, and role lookup CSVs | [Reference](docs/script-reference.md#generate-profile-resources-and-roles) |
| [panda_catalogs_to_xml.py](panda_catalogs_to_xml.py) | Convert template/area/level CSVs to XML mapping tables | [Reference](docs/script-reference.md#convert-catalogs-to-xml) |
| [panda_roles10_to_mapping_xml.py](panda_roles10_to_mapping_xml.py) | Join roles and approvers into a workflow mapping table | [Reference](docs/script-reference.md#build-the-approvers-mapping) |
| [panda_users_to_proveedores.py](panda_users_to_proveedores.py) | Generate Proveedores account LDIF, assignments, and a review CSV | [Reference](docs/script-reference.md#generate-proveedores-accounts) |
| [panda_users_to_panda_attributes.py](panda_users_to_panda_attributes.py) | Generate LDIF adding PANDA attributes to enabled external accounts | [Reference](docs/script-reference.md#add-panda-attributes-to-proveedores) |
| [ldif_to_modify.py](ldif_to_modify.py) | Convert selected account attributes into add/replace LDIF operations | [Reference](docs/script-reference.md#generate-modify-ldif) |

The [script reference](docs/script-reference.md) documents inputs, outputs, every
parameter, defaults, and examples. Run any command with `--help` for usage.

## Credentials

The three exporters and both account updaters share the same login mechanism. Copy
[credentials.example.json](credentials.example.json) outside the checkout, for
example to `/etc/bulk_panda/credentials.json`, and replace its placeholders:

```json
{
  "username": "user",
  "password": "REPLACE_WITH_REAL_PASSWORD"
}
```

Make the file readable only by the account running the scripts:

```bash
chmod 600 /etc/bulk_panda/credentials.json
```

In the examples, replace `YOUR_REAL_DOMAIN` with the real hostname, optionally
including `:port`, **without** `https://` or a path. The default
`app.acme.com.mx` is fictitious. Each API command logs in once, reads the bearer
token from the response's Authorization header, and keeps it in memory.

See [shared exporter options](docs/script-reference.md#shared-exporter-options)
for existing-token authentication and full endpoint overrides.

To disable one account while preserving its exact username:

```bash
python3 update_user_status.py \
  --domain YOUR_REAL_DOMAIN \
  --credentials-file /etc/bulk_panda/credentials.json \
  --status D --username ' vendor name ' \
  --output reports/status-update-results.csv
```

Use `--status E` to enable, or replace `--username` with `--input-file FILE` for
a CSV containing a `username` header. See the [status updater reference](docs/script-reference.md#update-user-status)
for CSV delimiters and success/failure/unknown outcomes.

For firstname, lastname, or email updates, use [update_user_data.py](docs/script-reference.md#update-user-data)
with `--input-file FILE` and repeatable `--field` options. Any blank selected
value skips the whole account's PUT and is recorded in the results CSV.

## Common workflow: export users and prepare Proveedores

1. Export profiles and application users. These examples fetch all pages and
   write to `reports/`:

```bash
python3 export_profile_catalogs.py \
  --domain YOUR_REAL_DOMAIN \
  --credentials-file /etc/bulk_panda/credentials.json \
  --output-dir reports

python3 export_users.py \
  --domain YOUR_REAL_DOMAIN \
  --credentials-file /etc/bulk_panda/credentials.json \
  --output reports/users.csv
```

2. Generate the profile-to-role lookup:

```bash
python3 panda_profiles_to_resource_csv.py reports/profiles.json \
  --generaMapeoRol10 reports/panda_role10_mapping.csv
```

3. Provide an IdM export at `reports/idm-users.csv` with `cn` and `dn` headers
   (UTF-8, tab-separated by default), then generate provisioning files:

```bash
python3 panda_users_to_proveedores.py reports/users.csv \
  --role-mapping reports/panda_role10_mapping.csv \
  --idm-users reports/idm-users.csv \
  --output-dir reports/proveedores
```

4. Review all four generated files. Create the accounts in IdM before importing
   the two role-assignment files.

| Generated file | Purpose |
| --- | --- |
| `proveedores.ldif` | Account entries |
| `asignacionesRolesPerfil.csv` | Profile-role assignments |
| `asignacionesRolesCuenta.csv` | PANDA account-role assignments |
| `revisionProveedores.csv` | Skipped accounts, unresolved managers, and other review items |

Only external accounts are selected. By default, an unmapped profile excludes
the account from all provisioning outputs. `--include-unmapped-users` includes
such accounts in LDIF only, without either assignment. Missing managers omit the
relationship and produce a review item. Status `E` enables login; `D` disables
it. Other statuses skip the affected account.

See [Proveedores rules and options](docs/script-reference.md#generate-proveedores-accounts)
for required columns, email affixes, vendor attributes, and PANDA attributes.
Keep real credentials, identity exports, and generated reports outside version
control. Successful reruns overwrite their selected outputs.

## Operations and tests

Use absolute paths for scheduled jobs. See
[manual runs and cron](docs/script-reference.md#manual-runs-and-cron) and
[exit codes and file handling](docs/script-reference.md#exit-codes-and-file-handling).

Run the local test suite without live API or IdM access:

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v
```
