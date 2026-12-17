#!/usr/bin/env python3
"""The public sites CI's inputs come from: the one list of them.

CI's job machines reach no internet (ruling plan#4457), so the server here (``server.py``)
answers in these sites' place, and nothing but these.  Its certificate names the sites reached
over TLS (``certificate.sh``, which runs this file to print them).  The filler (``filler.py``)
fetches from them beforehand, and from the few more they send a download on to.
"""

# GitHub's site for a repository's archives, of which none is ever stored: Gitea's runner takes an
# archive's word for the commit it holds (plan#4710).
ARCHIVES = "codeload.github.com"

# Reached over TLS, on port 443.
TLS_PUBLISHERS = frozenset({
    "files.pythonhosted.org",  # the lock's packages
    "pypi.org",                # the index pages of the build tools a source build asks for
    "releases.astral.sh",      # uv's Python
    "registry-1.docker.io",    # Docker Hub's images
    "ghcr.io",                 # uv's image
    "github.com",              # the actions, by git, and the lint tools' releases
    # Named though it holds nothing, because the runner falls back to git at once when an action's
    # archive is not found, and only after two waits of 10 to 30 seconds when its connection is
    # refused (act/common/git/fetch_action.go, read at v6.2.0).
    ARCHIVES,
})

# Reached over plain HTTP, on port 80: apt checks Debian's signature, not the connection.  The
# filler asks them over TLS all the same.
PLAIN_PUBLISHERS = frozenset({
    "deb.debian.org",          # the app image's Debian packages
})

# The only sites the filler asks, all over TLS: the publishers, and where each sends a download on
# to or signs a reader in.  Every one was seen in a fetch of this tree's inputs on 2026-12-16.  A
# download sent anywhere else is refused, so a publisher that moves its files needs a line here.
FILLER_SITES = (TLS_PUBLISHERS - {ARCHIVES}) | PLAIN_PUBLISHERS | {
    "auth.docker.io",                        # Docker Hub's sign-in, which takes anyone
    "production.cloudfront.docker.com",      # its images' layers
    "pkg-containers.githubusercontent.com",  # ghcr.io's images' layers
    "release-assets.githubusercontent.com",  # GitHub's release downloads
}


if __name__ == "__main__":
    print("\n".join(sorted(TLS_PUBLISHERS)))
