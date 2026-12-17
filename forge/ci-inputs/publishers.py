#!/usr/bin/env python3
"""The public sites CI's inputs come from: the one list of them.

CI's job machines reach no internet (ruling plan#4457), so the server here (``server.py``)
answers in these sites' place, and nothing but these.  Its certificate names the sites reached
over TLS (``certificate.sh``, which runs this file to print them).
"""

# Reached over TLS, on port 443.
TLS_PUBLISHERS = frozenset({
    "files.pythonhosted.org",  # the lock's packages
    "pypi.org",                # the index pages of the build tools a source build asks for
    "releases.astral.sh",      # uv's Python
    "registry-1.docker.io",    # Docker Hub's images
    "ghcr.io",                 # uv's image
    "github.com",              # the actions, by git, and the lint tools' releases
    # The actions' archives, never stored: Gitea's runner takes an archive's word for the commit
    # it holds (plan#4710).  Named all the same, because the runner falls back to git at once when
    # an archive is not found, and only after two waits of 10 to 30 seconds when its connection is
    # refused (act/common/git/fetch_action.go, read at v6.2.0).
    "codeload.github.com",
})

# Reached over plain HTTP, on port 80: apt checks Debian's signature, not the connection.
PLAIN_PUBLISHERS = frozenset({
    "deb.debian.org",          # the app image's Debian packages
})


if __name__ == "__main__":
    print("\n".join(sorted(TLS_PUBLISHERS)))
