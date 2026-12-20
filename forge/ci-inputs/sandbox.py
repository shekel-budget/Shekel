"""The sandbox in which the filler runs a program out of an image: uv (``inputs.py``) and apt
(``debian.py``).

Such a program came from the internet, and the filler holds the internet, a token that reads Gitea
and the store.  So it is given none of them: no network, and no file of this host's but what its
caller binds.  bubblewrap makes the sandbox.
"""

SANDBOX = ("bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--uid", "0",
           "--gid", "0", "--clearenv", "--setenv", "PATH", "/usr/local/bin:/usr/sbin:/usr/bin")
