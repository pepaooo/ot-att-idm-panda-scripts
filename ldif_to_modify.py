#!/usr/bin/env python3
"""Convert entry LDIF into modify LDIF using selected attributes' input values."""

import argparse
import base64
import binascii
import re
import sys
import unicodedata
from pathlib import Path

from panda_user_io import UserFileError, publish_documents


ATTRIBUTE_NAME = re.compile(r'(?:[A-Za-z][A-Za-z0-9-]*|[0-9]+(?:\.[0-9]+)+)(?:;[A-Za-z0-9-]+)*\Z')
RESERVED = {'dn', 'version', 'changetype', 'control'}


class ConversionError(Exception):
    """The LDIF or requested changes cannot be converted without guessing."""


def attribute_key(name: str) -> tuple:
    parts = name.lower().split(';')
    return (parts[0], *sorted(set(parts[1:])))


def selected_attribute(value: str) -> str:
    if not ATTRIBUTE_NAME.fullmatch(value) or attribute_key(value)[0] in RESERVED:
        raise argparse.ArgumentTypeError('specify an attribute name or OID; dn and LDIF directives cannot be modified')
    return value


class SelectOperation(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        operations = list(namespace.operations or [])
        operations.append((option_string[2:], values))
        namespace.operations = operations


def read_entries(path: Path) -> list:
    """Read inline values as bytes, unfolding lines before decoding Base64."""
    raw = path.read_bytes()
    if raw.startswith(b'\xef\xbb\xbf'):
        raw = raw[3:]
    logical = []
    for number, line in enumerate(raw.split(b'\n'), start=1):
        if line.endswith(b'\r'):
            line = line[:-1]
        if b'\r' in line or b'\0' in line:
            raise ConversionError(f'Input line {number}: raw CR or NUL is not valid LDIF text.')
        if line.startswith(b' '):
            if not logical or not logical[-1][1]:
                raise ConversionError(f'Input line {number}: continuation has no preceding nonempty line.')
            first_number, previous = logical[-1]
            logical[-1] = (first_number, previous + line[1:])
        else:
            logical.append((number, line))

    entries, seen_dns = [], set()
    dn, attributes = None, {}
    seen_version = False

    def finish_record():
        nonlocal dn, attributes
        if dn is not None:
            if dn in seen_dns:
                raise ConversionError('Input contains a repeated DN; refusing duplicate modification records.')
            seen_dns.add(dn)
            entries.append((dn, attributes))
            dn, attributes = None, {}

    for number, line in logical:
        if not line:
            finish_record()
            continue
        if line.startswith(b'#'):
            continue
        name_bytes, colon, payload = line.partition(b':')
        try:
            name = name_bytes.decode('ascii')
        except UnicodeError:
            raise ConversionError(f'Input line {number}: attribute names must be ASCII.') from None
        if not colon or not ATTRIBUTE_NAME.fullmatch(name):
            raise ConversionError(f'Input line {number}: invalid attribute/value syntax.')
        key = attribute_key(name)
        try:
            if payload.startswith(b':'):
                value = base64.b64decode(payload[1:].lstrip(b' '), validate=True)
            elif payload.startswith(b'<'):
                raise ConversionError(f'Input line {number}: external URL values are not supported; use inline values.')
            else:
                value = payload.lstrip(b' ')
                value.decode('utf-8')
        except (binascii.Error, UnicodeError, ValueError):
            raise ConversionError(f'Input line {number}: invalid Base64 or UTF-8 value.') from None
        if key == ('version',):
            if seen_version or dn is not None or entries or value != b'1':
                raise ConversionError('Only one version: 1 header is allowed, before all entries.')
            seen_version = True
            continue
        if key[0] in ('changetype', 'control'):
            raise ConversionError('Input must contain entry LDIF, not change records or controls.')
        if key == ('dn',):
            if dn is not None:
                raise ConversionError(f'Input line {number}: each entry must have one DN and a blank record separator.')
            try:
                text = value.decode('utf-8')
            except UnicodeError:
                raise ConversionError(f'Input line {number}: DN must contain valid UTF-8.') from None
            if not text.strip() or any(unicodedata.category(char) == 'Cc' for char in text):
                raise ConversionError(f'Input line {number}: DN must be nonblank and contain no control characters.')
            dn = value
        else:
            if dn is None:
                raise ConversionError(f'Input line {number}: each entry must start with dn.')
            attributes.setdefault(key, []).append(value)
    finish_record()
    if not entries and not seen_version:
        raise ConversionError('Input must contain LDIF entries or a version: 1 header.')
    return entries


def value_line(name: str, value: bytes) -> bytes:
    """Preserve binary/text bytes and emit safe, folded LDIF attribute lines."""
    if (value.startswith((b' ', b':', b'<')) or value.endswith(b' ')
            or any(byte < 0x20 or byte > 0x7e for byte in value)):
        line = name.encode('ascii') + b':: ' + base64.b64encode(value)
    else:
        line = name.encode('ascii') + b': ' + value
    parts = [line[:76]]
    remaining = line[76:]
    while remaining:
        parts.append(b' ' + remaining[:75])
        remaining = remaining[75:]
    return b'\n'.join(parts) + b'\n'


def render_changes(entries: list, operations: list) -> bytes:
    document = [b'version: 1\n\n']
    for number, (dn, attributes) in enumerate(entries, start=1):
        document.extend([value_line('dn', dn), b'changetype: modify\n'])
        for operation, name in operations:
            values = attributes.get(attribute_key(name))
            if values is None:
                raise ConversionError(f'Input record {number}: requested attribute {name} is missing. '
                                      'Use an attribute name present in every input entry.')
            document.append(value_line(operation, name.encode('ascii')))
            document.extend(value_line(name, value) for value in values)
            document.append(b'-\n')
        document.append(b'\n')
    return b''.join(document)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input_ldif', type=Path, help='Entry LDIF with inline attribute values')
    parser.add_argument('output_ldif', type=Path, help='Output LDIF containing changetype: modify records')
    parser.set_defaults(operations=None)
    parser.add_argument('--replace', dest='operations', action=SelectOperation, type=selected_attribute,
                        metavar='ATTRIBUTE', help='Replace an attribute with all its input values; repeat as needed')
    parser.add_argument('--add', dest='operations', action=SelectOperation, type=selected_attribute,
                        metavar='ATTRIBUTE', help='Add all input values for an attribute; repeat as needed')
    args = parser.parse_args(argv)
    if not args.operations:
        parser.error('specify at least one --replace ATTRIBUTE or --add ATTRIBUTE')
    keys = [attribute_key(name) for _, name in args.operations]
    if len(keys) != len(set(keys)):
        parser.error('specify each attribute only once, using either --replace or --add')
    try:
        entries = read_entries(args.input_ldif)
        document = render_changes(entries, args.operations)
        args.output_ldif.parent.mkdir(parents=True, exist_ok=True)
        publish_documents({args.output_ldif: document}, [args.input_ldif])
        print(f'{args.output_ldif}: {len(entries)} modify records; '
              f'{len(entries) * len(args.operations)} attribute operations.', flush=True)
        print('Modify LDIF generated successfully. No directory changes were performed.', flush=True)
    except (ConversionError, UserFileError) as exc:
        print(f'Error: {exc}', file=sys.stderr)
        return 1
    except (OSError, ValueError):
        print('Error: could not read the input LDIF or write the output. Check paths and permissions.', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
