"""Shared credentials-file login and authentication options for catalog exporters."""

import json
import re
import sys
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


DEFAULT_AUTH_URL = 'https://app.acme.com.mx/apiQA/auth-server/login'


class AuthenticationError(Exception):
    """Credentials or login response cannot supply a usable bearer token."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Do not send credentials to a redirect destination.
        return None


def validate_https_url(url: str) -> bool:
    try:
        parts = urlsplit(url)
        return bool(parts.scheme == 'https' and parts.hostname and parts.port != 0
                    and not parts.username and not parts.password and not parts.fragment
                    and not any(char.isspace() or ord(char) < 0x20 or ord(char) == 0x7F
                                for char in url))
    except ValueError:
        return False


def load_credentials(path: Path) -> dict:
    """Read the two required strings without stripping password whitespace."""
    try:
        with path.open(encoding='utf-8') as handle:
            payload = json.load(handle)
    except OSError:
        raise AuthenticationError('Could not read the credentials file. Check its path and permissions.') from None
    except (ValueError, UnicodeError):
        raise AuthenticationError('The credentials file must contain valid UTF-8 JSON.') from None
    if (not isinstance(payload, dict)
            or any(not isinstance(payload.get(field), str) or not payload[field].strip()
                   for field in ('username', 'password'))):
        raise AuthenticationError('The credentials file must contain nonblank username and password strings.')
    credentials = {field: payload[field] for field in ('username', 'password')}
    try:
        for value in credentials.values():
            value.encode('utf-8')
    except UnicodeError:
        raise AuthenticationError('Credentials must contain valid Unicode strings.') from None
    return credentials


def authenticate(path: Path, auth_url: str) -> str:
    """Log in once, reading the bearer token exclusively from the response header."""
    if not validate_https_url(auth_url):
        raise AuthenticationError('The authentication endpoint must be a valid HTTPS URL.')
    credentials = load_credentials(path)
    print('Authenticating (timeout: 30s)...', file=sys.stderr, flush=True)
    try:
        request = Request(auth_url, data=json.dumps(credentials, ensure_ascii=False).encode('utf-8'),
                          headers={'Content-Type': 'application/json', 'Accept': 'application/json'},
                          method='POST')
        with build_opener(NoRedirect()).open(request, timeout=30) as handle:
            values = handle.headers.get_all('Authorization', [])
            header = values[0] if len(values) == 1 else ''
    except HTTPError as exc:
        code = exc.code
        exc.close()
        raise AuthenticationError(f'HTTP {code} during authentication. Check credentials and the authentication endpoint.') from None
    except (URLError, OSError, HTTPException):
        raise AuthenticationError('Network failure during authentication.') from None
    except (ValueError, UnicodeError):
        raise AuthenticationError('The authentication request could not be processed.') from None
    match = re.fullmatch(r'(?i:Bearer) ([\x21-\x7e]+)', header)
    if not match:
        raise AuthenticationError('The authentication response must include a valid Authorization: Bearer token header.')
    print('Authentication successful.', file=sys.stderr, flush=True)
    return match.group(1)


def add_auth_arguments(parser) -> None:
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--credentials-file', type=Path, help='JSON file containing username and password')
    group.add_argument('--token', help='Existing raw bearer token (without the Bearer prefix); skips login')
    parser.add_argument('--domain', help='Server hostname, optionally with :port; applies to login and catalog URLs')
    parser.add_argument('--auth-url', help='Full login endpoint URL (HTTPS); overrides --domain for login')


def endpoint_for_domain(default_url: str, domain: str) -> str:
    """Replace the placeholder host while preserving the default endpoint path."""
    if domain is None:
        return default_url
    return urlsplit(default_url)._replace(netloc=domain).geturl()


def validate_auth_arguments(parser, args) -> None:
    if args.token is not None and (not args.token or any(not 0x21 <= ord(char) <= 0x7E
                                                        for char in args.token)):
        parser.error('--token must be a nonempty raw ASCII token without whitespace or controls')
    if args.domain is not None:
        candidate = 'https://' + args.domain
        if not validate_https_url(candidate) or urlsplit(candidate).netloc != args.domain:
            parser.error('--domain must be a hostname with an optional port, without a scheme, path, or credentials')
    if args.auth_url is None:
        args.auth_url = endpoint_for_domain(DEFAULT_AUTH_URL, args.domain)
    if not validate_https_url(args.auth_url):
        parser.error('--auth-url must be an HTTPS URL without credentials, controls, whitespace, or a fragment')
