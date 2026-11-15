"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_deploy/test_proxy_trust_and_headers.py``, moved verbatim by ``tools/split``, and the
addresses and the nginx reader added since.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from collections.abc import Iterator
from dataclasses import dataclass

from tests._repo_root import REPO_ROOT


DEPLOY_DIR = REPO_ROOT / "deploy"


GUNICORN_CONF = REPO_ROOT / "gunicorn.conf.py"


BUNDLED_NGINX_CONF = DEPLOY_DIR / "nginx-bundled" / "nginx.conf"


SHARED_NGINX_CONF = DEPLOY_DIR / "nginx-shared" / "nginx.conf"


SHARED_VHOST_CONF = DEPLOY_DIR / "nginx-shared" / "conf.d" / "shekel.conf"


PROD_COMPOSE_OVERRIDE = DEPLOY_DIR / "docker-compose.prod.yml"


CLOUDFLARED_TEMPLATE = REPO_ROOT / "cloudflared" / "config.yml"


# Pinned subnets used by Commit C-33.  Each test that asserts a CIDR
# match references one of these so a re-pin gets a single point of
# update across the suite.
BUNDLED_BACKEND_CIDR = "172.31.0.0/24"


BUNDLED_FRONTEND_CIDR = "172.30.0.0/24"


SHARED_FRONTEND_CIDR = "172.32.0.0/24"


# cloudflared's pinned address on ``edge-tunnel``, the bridge it shares
# with the shared Nginx and Alloy and nothing else (ruling plan#3942).
# A bare address, not a range: the one peer the shared Nginx believes
# ``CF-Connecting-IP`` from (ruling plan#4066).
CLOUDFLARED_TUNNEL_ADDRESS = "172.34.6.20"


SHARED_CONF_D = DEPLOY_DIR / "nginx-shared" / "conf.d"


# One nginx token, in the order nginx's own reader tries them: a quoted
# string, a comment (a ``#`` that starts a token, to the end of its line),
# a statement end or block brace, then a bare word, which may hold a ``#``.
_NGINX_TOKEN = re.compile(
    r""""(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|#[^\n]*|[;{}]|[^\s;{}"']+"""
)


@dataclass(frozen=True)
class NginxBlock:
    """One block of an nginx file, as nginx reads it.

    ``head`` is the directive that opens it (``("server",)``,
    ``("location", "/")``), or ``()`` for the file itself.  ``body`` holds
    what it contains in file order: each directive as its words, and each
    block inside it as a ``NginxBlock``.
    """

    head: tuple[str, ...]
    body: tuple[tuple[str, ...] | NginxBlock, ...]


def parse_nginx(conf_text: str) -> NginxBlock:
    """Return ``conf_text`` as the block tree nginx reads.

    The text is tokenized as nginx reads it: comments dropped, and each
    directive ended by ``;`` or a brace however its whitespace falls, so
    a space before the ``;``, a directive sharing a line with another, or
    one split over lines is still read.  Quoted arguments keep their
    quotes.  Braces that do not pair raise ``ValueError``, so no directive
    is dropped unread.
    """
    # Each block still open, outermost first: its head and its body so far.
    open_blocks: list[
        tuple[tuple[str, ...], list[tuple[str, ...] | NginxBlock]]
    ] = [((), [])]
    statement: list[str] = []
    for token in _NGINX_TOKEN.findall(conf_text):
        if token.startswith("#"):
            continue
        if token not in (";", "{", "}"):
            statement.append(token)
            continue
        if token == "{":
            open_blocks.append((tuple(statement), []))
        elif statement:
            # A ``;`` ends a directive, and so does a ``}`` after one.
            open_blocks[-1][1].append(tuple(statement))
        if token == "}":
            if len(open_blocks) == 1:
                raise ValueError("a '}' closes no block")
            head, body = open_blocks.pop()
            open_blocks[-1][1].append(NginxBlock(head, tuple(body)))
        statement = []
    if len(open_blocks) != 1:
        raise ValueError(f"{len(open_blocks) - 1} block(s) left unclosed")
    return NginxBlock((), tuple(open_blocks[0][1]))


def nginx_directives_in(
    block: NginxBlock,
) -> Iterator[tuple[NginxBlock, tuple[str, ...]]]:
    """Yield each directive at every depth under ``block``, in file order,
    with the block that directly holds it.  A block's own head is a
    directive of the block holding it.
    """
    for item in block.body:
        if isinstance(item, NginxBlock):
            yield block, item.head
            yield from nginx_directives_in(item)
        else:
            yield block, item


def nginx_directive_args(conf_text: str, name: str) -> list[list[str]]:
    """Return the arguments of each ``name`` directive in ``conf_text``, at
    any depth and in file order, read by ``parse_nginx``.
    """
    return [
        list(words[1:])
        for _holder, words in nginx_directives_in(parse_nginx(conf_text))
        if words[:1] == (name,)
    ]


# The four security headers whose one home is the app's after-request
# hook (``_register_security_headers`` in ``app/__init__.py``, ruling
# plan#4210).  No nginx file may set any of them: nginx's ``add_header``
# sends its copy beside the app's, so each would arrive twice.
SECURITY_HEADERS = (
    "X-Content-Type-Options",
    "X-Frame-Options",
    "Referrer-Policy",
    "Permissions-Policy",
)


DOCKER_SUBPROCESS_TIMEOUT_S = 60


def _docker_available() -> bool:
    """Mirror the helper from C-32's test_deploy_configs.py.

    Returns True only when the ``docker`` CLI is installed and the
    daemon answers ``docker info``.  Hosts without Docker (locked-down
    CI sandboxes) skip subprocess-based tests rather than failing.
    """
    if shutil.which("docker") is None:
        return False
    try:
        result = subprocess.run(
            ["docker", "info"],
            capture_output=True,
            text=True,
            timeout=DOCKER_SUBPROCESS_TIMEOUT_S,
            check=False,
        )
    except (subprocess.TimeoutExpired, OSError):
        return False
    return result.returncode == 0
