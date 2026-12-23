"""Strict CSV inputs and staged publishing for PANDA user export/conversion."""

import argparse
import csv
import os
import sys
import tempfile
from pathlib import Path


class UserFileError(Exception):
    """An input or output file cannot safely be used."""


def parse_delimiter(value: str) -> str:
    if value.lower() == 'tab':
        return '\t'
    if value.lower() == 'comma':
        return ','
    if len(value) != 1 or value in '\r\n\0"':
        raise argparse.ArgumentTypeError('use tab, comma, or one character other than newline, NUL, or double quote')
    return value


def read_csv_rows(path: Path, required: tuple, delimiter: str,
                  encoding: str = 'utf-8-sig', *, allow_nul: bool = False) -> list:
    """Return rows by exact header names, preserving all string values."""
    previous_limit = csv.field_size_limit()
    limit = sys.maxsize
    while True:
        try:
            csv.field_size_limit(limit)
            break
        except OverflowError:
            # Some platforms' C long is narrower than Python's native size.
            limit //= 10
    try:
        with path.open(encoding=encoding, newline='') as handle:
            lines = handle
            if allow_nul:
                # Python 3.9/3.10 reject NUL before columns can be selected.
                # Escape it without changing CSV syntax, then restore every cell
                # so callers can reject selected controls and ignore unused data.
                escape, nul_code, literal_code = [char for char in '\ue000\ue001\ue002\ue003'
                                                  if char != delimiter][:3]
                lines = (line.replace(escape, escape + literal_code).replace('\0', escape + nul_code)
                         for line in handle)

                def restore(value):
                    return value.replace(escape + nul_code, '\0').replace(escape + literal_code, escape)

            reader = csv.reader(lines, delimiter=delimiter, strict=True)
            rows = (row for row in reader if row)
            headers = next(rows, None)
            if allow_nul and headers is not None:
                headers = [restore(value) for value in headers]
            if (not headers or any(not name.strip() for name in headers)
                    or len(headers) != len(set(headers)) or not set(required).issubset(headers)):
                raise UserFileError(f'{path}: require unique named headers including {", ".join(required)}.')
            records = []
            for number, row in enumerate(rows, start=1):
                if len(row) != len(headers):
                    raise UserFileError(f'{path}: record {number} has a different field count from the header.')
                if allow_nul:
                    row = [restore(value) for value in row]
                records.append(dict(zip(headers, row)))
            return records
    except (UnicodeError, LookupError):
        raise UserFileError(f'{path}: could not decode CSV with the selected encoding.') from None
    except csv.Error:
        raise UserFileError(f'{path}: malformed CSV.') from None
    except OSError:
        raise UserFileError(f'{path}: could not read CSV. Check its path and permissions.') from None
    finally:
        csv.field_size_limit(previous_limit)


def validate_output_paths(outputs: list, inputs: list) -> None:
    """Reject path/inode aliases before staging or replacing any output."""
    paths, identities = set(), set()
    try:
        for source in inputs:
            paths.add(source.resolve())
            stat = source.stat()
            identities.add((stat.st_dev, stat.st_ino))
        for output in outputs:
            resolved = output.resolve()
            if resolved in paths:
                raise UserFileError('Outputs must differ from inputs and from each other.')
            paths.add(resolved)
            if not resolved.parent.is_dir() or not os.access(resolved.parent, os.W_OK | os.X_OK):
                raise UserFileError('Output directories must exist and be writable.')
            if output.exists():
                if not output.is_file() or not os.access(output, os.W_OK):
                    raise UserFileError('Outputs must be writable regular files.')
                stat = output.stat()
                identity = (stat.st_dev, stat.st_ino)
                if identity in identities:
                    raise UserFileError('Outputs must not link to an input or another output.')
                identities.add(identity)
    except (OSError, RuntimeError):
        raise UserFileError('Could not validate input/output paths. Check their paths and permissions.') from None


def publish_documents(documents: dict, inputs: list) -> None:
    """Stage every document first; final replacements are not a transaction."""
    validate_output_paths(list(documents), inputs)
    staged = []
    replacing = False
    try:
        for target, content in documents.items():
            with tempfile.NamedTemporaryFile(dir=target.parent, prefix='.' + target.name + '.',
                                             suffix='.tmp', delete=False) as handle:
                temporary = Path(handle.name)
                staged.append((temporary, target))
                handle.write(content)
        replacing = True
        for temporary, target in staged:
            os.replace(temporary, target)
    except OSError:
        if replacing:
            raise UserFileError('Could not replace all outputs; files may contain mixed versions. '
                                'Rerun successfully before importing any files.') from None
        raise UserFileError('Could not stage outputs; existing reports were not replaced.') from None
    finally:
        for temporary, _ in staged:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                # Do not hide the original publication error if cleanup is denied.
                pass
