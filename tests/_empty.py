"""The empty answers a test compares with, by kind.

``assert rows == EMPTY_LIST`` refuses a missing answer (``None``) and an empty
answer of another kind, as ``rows == []`` does, where ``assert not rows`` lets
both pass.  The bare literal is refused in the tests
(``shekel-bare-empty-comparison``), because pylint calls it a fault wherever it
can guess the answer's type and suggests ``not rows`` for it.

A list, tuple or dict the test made itself can be no other kind, so that one is
``assert not made``.

Only ever compared with: one that is changed fails every comparison after it.
"""

EMPTY_LIST = []
EMPTY_TUPLE = ()
EMPTY_DICT = {}
