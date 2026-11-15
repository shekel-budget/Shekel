"""Proxy trust tests (C-33, F-015/F-156): the bundled and shared nginx configs' real-IP
trust, ``server_tokens``, forwarded address and the security headers they leave to the app
(ruling plan#4210), and the shared vhost's flood brake (ruling plan#4215), read as text, and
the shared config parsed by ``nginx -t`` in a container.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.test_deploy._compose import NGINX_TEST_IMAGE

from ._helpers import (
    BUNDLED_NGINX_CONF,
    SHARED_NGINX_CONF,
    SHARED_CONF_D,
    SHARED_VHOST_CONF,
    BUNDLED_FRONTEND_CIDR,
    CLOUDFLARED_TUNNEL_ADDRESS,
    SECURITY_HEADERS,
    DOCKER_SUBPROCESS_TIMEOUT_S,
    NginxBlock,
    _docker_available,
    nginx_directive_args,
    nginx_directives_in,
    parse_nginx,
)


# Each nginx deployment's files, read whole: bundled mode's one file, and
# shared mode's nginx.conf with every vhost its ``include
# /etc/nginx/conf.d/*.conf`` reads.
NGINX_DEPLOYMENTS = [
    pytest.param((BUNDLED_NGINX_CONF,), id="bundled"),
    pytest.param(
        (SHARED_NGINX_CONF, *sorted(SHARED_CONF_D.iterdir())), id="shared",
    ),
]


class TestBundledNginxRealIpAndTokens:
    """Verify the bundled-mode Nginx config disables ``server_tokens``
    (audit finding F-156), believes ``CF-Connecting-IP`` from loopback
    and the pinned ``frontend`` bridge alone (F-015), and keeps the
    long-lived ``Cache-Control`` of the ``/static/`` files it serves.
    """

    @pytest.fixture(scope="class")
    @classmethod
    def conf_text(cls) -> str:
        """Read the bundled-mode nginx.conf once per test class."""
        return BUNDLED_NGINX_CONF.read_text(encoding="utf-8")

    def test_server_tokens_off(self, conf_text: str) -> None:
        """``server_tokens off;`` lives in the http block so it
        applies to every server block beneath it (and to default
        error pages, which Nginx serves before any server block
        is selected).  Audit finding F-156.
        """
        assert "server_tokens off;" in conf_text

    def test_static_cache_control_preserved(self, conf_text: str) -> None:
        """The ``/static/`` location keeps its
        ``Cache-Control: public, immutable`` -- the OPPOSITE of the
        ``no-store`` Flask sets on dynamic responses.  Static assets
        are content-versioned and carry no session data; aggressive
        caching is required for performance.  Removing it would
        regress page-load times.
        """
        assert (
            'add_header Cache-Control "public, immutable" always;'
            in conf_text
        )

    def test_set_real_ip_from_dropped_loose_rfc1918_trust(
        self, conf_text: str
    ) -> None:
        """The historic ``set_real_ip_from`` block trusted three
        wide RFC 1918 ranges (covering every Docker bridge in the
        homelab).  C-33 narrowed it to 127.0.0.1 + the pinned
        ``frontend`` bridge.  Regression guard: each of the dropped
        loose CIDRs MUST be absent.
        """
        for loose in ("172.16.0.0/12", "192.168.0.0/16", "10.0.0.0/8"):
            assert (
                f"set_real_ip_from {loose};" not in conf_text
            ), (
                f"loose RFC 1918 trust not removed: "
                f"set_real_ip_from {loose} still present in "
                f"{BUNDLED_NGINX_CONF}"
            )

    def test_set_real_ip_from_only_pinned_frontend(
        self, conf_text: str
    ) -> None:
        """``set_real_ip_from`` MUST trust only loopback (cloudflared
        on the host) and the pinned ``frontend`` bridge subnet.
        """
        assert "set_real_ip_from 127.0.0.1;" in conf_text
        assert (
            f"set_real_ip_from {BUNDLED_FRONTEND_CIDR};" in conf_text
        )

    def test_real_ip_header_is_cf_connecting_ip(
        self, conf_text: str
    ) -> None:
        """``CF-Connecting-IP`` is the only header the bundled config
        promotes to ``$remote_addr``.  ``X-Forwarded-For`` is a list
        controlled by every hop and MUST NOT be the real_ip source.
        """
        assert "real_ip_header CF-Connecting-IP;" in conf_text


class TestSharedNginxRealIpAndTokens:
    """Verify the shared-mode Nginx config trusts ``CF-Connecting-IP``
    from cloudflared's one address and keeps ``server_tokens off``
    (audit findings F-015 + F-156, S-10).
    """

    @pytest.fixture(scope="class")
    @classmethod
    def conf_text(cls) -> str:
        """Read the shared-mode nginx.conf once per test class."""
        return SHARED_NGINX_CONF.read_text(encoding="utf-8")

    def test_server_tokens_off(self, conf_text: str) -> None:
        """The shared config already had ``server_tokens off;``
        before C-33; this test pins that posture so a future cleanup
        cannot accidentally remove it.
        """
        assert "server_tokens off;" in conf_text

    def test_set_real_ip_from_cloudflared_alone(self) -> None:
        """The shared Nginx believes ``CF-Connecting-IP`` from one peer:
        cloudflared's pinned address on ``edge-tunnel``, the bridge it
        shares with Nginx and Alloy and nothing else (rulings plan#3942,
        plan#4066).  Any other trusted entry lets its peers choose the
        client address: with the whole ``shekel-frontend`` /24 trusted, a
        forged LAN address from that bridge passed ``_lan-only.inc``
        (measured 2026-11-13, plan#2181).

        Every ``set_real_ip_from`` in ``nginx.conf`` and in each file of
        ``conf.d/`` (where a server-level entry would override the http
        one) is read as nginx reads it, so the expectation is that one
        entry in ``nginx.conf`` and none elsewhere, however spelled.
        """
        trusted = [
            (path.name, args)
            for path in (SHARED_NGINX_CONF, *sorted(SHARED_CONF_D.iterdir()))
            for args in nginx_directive_args(
                path.read_text(encoding="utf-8"), "set_real_ip_from"
            )
        ]
        assert trusted == [
            (SHARED_NGINX_CONF.name, [CLOUDFLARED_TUNNEL_ADDRESS])
        ], (
            f"the shared Nginx must trust {CLOUDFLARED_TUNNEL_ADDRESS} "
            f"alone, in {SHARED_NGINX_CONF.name}; it trusts {trusted}"
        )

    def test_real_ip_header_cf_connecting_ip(
        self, conf_text: str
    ) -> None:
        """Shared mode promotes ``CF-Connecting-IP`` to
        ``$remote_addr``, matching the bundled posture.  The earlier
        shared config had no real_ip directives at all, so audit logs
        recorded the cloudflared container IP for every WAN request
        (audit finding F-015 evidence).
        """
        assert "real_ip_header CF-Connecting-IP;" in conf_text

    def test_real_ip_recursive_off(self, conf_text: str) -> None:
        """``real_ip_recursive off`` keeps Nginx from walking a
        forwarded chain: CF-Connecting-IP is always a single client
        IP.  Any chain implies an injection attempt.
        """
        assert "real_ip_recursive off;" in conf_text


class TestForwardedForIsTheAddressNginxVerified:
    """Each nginx deployment sends ``X-Forwarded-For`` as the address it
    verified, alone (ruling plan#4213).  An appended header
    (``$proxy_add_x_forwarded_for``) keeps whatever the client sent in front
    of it, and that leftmost entry is the one Flask-Login's session check
    read before the app removed the header.
    """

    @pytest.mark.parametrize("conf_files", NGINX_DEPLOYMENTS)
    def test_every_forwarded_for_is_remote_addr(
        self, conf_files: tuple[Path, ...],
    ) -> None:
        """Every ``proxy_set_header X-Forwarded-For`` in the deployment's
        files, read as nginx reads directives, sets ``$remote_addr``, and
        there is at least one, so a deployment that forwards none fails too.
        """
        forwarded = [
            (path.name, args[1:])
            for path in conf_files
            for args in nginx_directive_args(
                path.read_text(encoding="utf-8"), "proxy_set_header"
            )
            if args and args[0].lower() == "x-forwarded-for"
        ]
        assert forwarded, "the deployment sets no X-Forwarded-For at all"
        assert all(value == ["$remote_addr"] for _, value in forwarded), (
            f"X-Forwarded-For must be $remote_addr alone; got {forwarded}"
        )


class TestNoNginxFileSetsTheSecurityHeaders:
    """No nginx file sets any of the four security headers, whose one home
    is the app's after-request hook (ruling plan#4210).  nginx's
    ``add_header`` sends its copy beside the app's rather than replacing
    it, so production's ``/login`` carried each twice (measured
    2026-11-14).  The app's half, that it sends each once, is
    ``tests/test_integration/test_security_headers.py``'s.
    """

    @pytest.mark.parametrize("conf_files", NGINX_DEPLOYMENTS)
    def test_no_add_header_names_a_security_header(
        self, conf_files: tuple[Path, ...],
    ) -> None:
        """No ``add_header`` in the deployment's files, read as nginx reads
        directives, names one of the four.  A name is compared as nginx
        and a browser read it: its quotes dropped and its case ignored.
        """
        owned = {name.lower() for name in SECURITY_HEADERS}
        set_by_nginx = [
            (path.name, args[0])
            for path in conf_files
            for args in nginx_directive_args(
                path.read_text(encoding="utf-8"), "add_header"
            )
            if args[0].strip("\"'").lower() in owned
        ]
        assert set_by_nginx == [], (
            f"no nginx file may set {SECURITY_HEADERS}, whose one home is "
            f"the app; these do: {set_by_nginx}"
        )


class TestSharedVhostTakesTheFloodBrake:
    """``shekel.conf``'s HTTPS server takes the shared per-address flood
    brake, as the host's other public vhosts do (ruling plan#4215): nginx
    drops a one-address flood before it ties up Gunicorn's two sync
    workers.  ``nginx.conf`` defines ``zone=public``, and
    ``TestSharedVhostNginxParse``'s ``nginx -t`` refuses a limit naming a
    zone no file defines.
    """

    def test_the_https_server_alone_holds_the_limit(self) -> None:
        """Every ``limit_req`` in ``shekel.conf``, read with the block that
        holds it, is the one at the HTTPS server's own level.  One set in
        a location would replace the server's there rather than add to it,
        and one in the port-80 server would leave the app unbraked.
        """
        root = parse_nginx(SHARED_VHOST_CONF.read_text(encoding="utf-8"))
        https_servers = [
            block for block in root.body
            if isinstance(block, NginxBlock)
            and block.head == ("server",)
            and ("listen", "443", "ssl") in block.body
        ]
        assert len(https_servers) == 1, (
            f"{SHARED_VHOST_CONF.name} must hold one `listen 443 ssl` "
            f"server; it holds {len(https_servers)}"
        )
        limits = [
            (
                "the HTTPS server" if holder is https_servers[0]
                else " ".join(holder.head) or "the file's top level",
                words[1:],
            )
            for holder, words in nginx_directives_in(root)
            if words[:1] == ("limit_req",)
        ]
        assert limits == [
            ("the HTTPS server", ("zone=public", "burst=100", "nodelay"))
        ], (
            f"{SHARED_VHOST_CONF.name}'s HTTPS server must set "
            f"`limit_req zone=public burst=100 nodelay;` and no block "
            f"another; its limits are {limits}"
        )


@pytest.mark.docker
class TestSharedVhostNginxParse:
    """Validate ``deploy/nginx-shared/`` parses cleanly via
    ``nginx -t`` inside an ephemeral container of the compose's bundled
    nginx image (``NGINX_TEST_IMAGE``; production's shared proxy runs a
    later line, see ``_compose``).

    The shared-mode config references TLS certificate paths
    (``/etc/nginx/certs/fullchain.pem``) that exist only on the
    production host.  The fixture stages a self-signed cert + key in
    a tmp_path scratch directory and bind-mounts them into the
    container, so ``nginx -t`` can read the files without the test
    needing host-side state.  ``server_name`` resolves at request
    time, not at config load, so no additional ``--add-host`` is
    required for the vhost.
    """

    @pytest.fixture(scope="class")
    @classmethod
    def synthetic_cert_dir(cls, tmp_path_factory) -> Path:
        """Generate a one-shot self-signed cert/key pair for the
        nginx -t run.  Re-uses the host's ``openssl`` binary because
        every Linux developer host already has it; skips otherwise.

        The cert is RSA-2048 with a 1-day validity -- plenty for the
        nginx -t lifecycle.  CN = shekel.test (placeholder; nginx
        does not use it during -t).
        """
        if shutil.which("openssl") is None:
            pytest.skip("openssl not available; cannot stage TLS cert")
        cert_dir = tmp_path_factory.mktemp("shared_certs")
        key_path = cert_dir / "key.pem"
        cert_path = cert_dir / "fullchain.pem"
        result = subprocess.run(
            [
                "openssl", "req", "-x509", "-nodes",
                "-newkey", "rsa:2048",
                "-keyout", str(key_path),
                "-out", str(cert_path),
                "-days", "1",
                "-subj", "/CN=shekel.test",
            ],
            capture_output=True,
            text=True,
            timeout=DOCKER_SUBPROCESS_TIMEOUT_S,
            check=False,
        )
        if result.returncode != 0:
            pytest.skip(
                "openssl failed to generate test cert: "
                f"{result.stderr}"
            )
        # Permissions: nginx running as nginx user inside the image
        # needs to read the key.  ``cap_add: DAC_OVERRIDE`` is not
        # available in this test container, so widen the file mode.
        os.chmod(key_path, 0o644)
        os.chmod(cert_path, 0o644)
        return cert_dir

    def test_shared_nginx_t(self, synthetic_cert_dir: Path) -> None:
        """``nginx -t`` against the merged shared config must exit 0.

        The container layout mirrors production:
          /etc/nginx/nginx.conf       <- deploy/nginx-shared/nginx.conf
          /etc/nginx/conf.d/          <- deploy/nginx-shared/conf.d/
          /etc/nginx/certs/           <- synthetic_cert_dir
        """
        if not _docker_available():
            pytest.skip(
                "docker not available; cannot run nginx -t in container"
            )
        result = subprocess.run(
            [
                "docker", "run", "--rm",
                # ``shekel-prod-app`` is referenced via Docker DNS
                # in the vhost; pin it to loopback so nginx accepts
                # the upstream during config validation.
                "--add-host", "shekel-prod-app:127.0.0.1",
                "-v",
                f"{SHARED_NGINX_CONF}:/etc/nginx/nginx.conf:ro",
                "-v",
                f"{SHARED_VHOST_CONF.parent}:/etc/nginx/conf.d:ro",
                "-v",
                f"{synthetic_cert_dir}:/etc/nginx/certs:ro",
                "--entrypoint", "nginx",
                NGINX_TEST_IMAGE,
                "-t",
                "-c", "/etc/nginx/nginx.conf",
            ],
            capture_output=True,
            text=True,
            timeout=DOCKER_SUBPROCESS_TIMEOUT_S,
            check=False,
        )
        assert result.returncode == 0, (
            "nginx -t failed for the shared-mode config:\n"
            f"  stdout: {result.stdout}\n"
            f"  stderr: {result.stderr}"
        )
        assert "syntax is ok" in result.stderr
        assert "test is successful" in result.stderr
