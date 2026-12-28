"""The counts later steps rest on (``tests/figures/counts/``) can be asked of this tree's tables.

A step that moves or renames what one names sees it fail here, before a run on a production copy
would end on it (``tools/rehearsal/counts.py``).
"""

import psycopg
import pytest

from app.extensions import db
from tests._repo_root import REPO_ROOT

_COUNTS = sorted((REPO_ROOT / "tests" / "figures" / "counts").glob("*.sql"))


@pytest.mark.usefixtures("records")
@pytest.mark.parametrize("question", _COUNTS, ids=[path.stem for path in _COUNTS])
def test_each_question_is_answered(question):
    """Every statement of it runs, and each heading it prints has an answer under it.

    The lines that begin with a backslash are ``psql``'s own, the headings among them.
    """
    lines = question.read_text(encoding="utf-8").splitlines()
    asked = "\n".join(line for line in lines if not line.startswith("\\"))
    headings = [line for line in lines if line.startswith("\\echo ")]
    answers = 0
    url = db.engine.url.set(drivername="postgresql").render_as_string(hide_password=False)
    with psycopg.connect(url, autocommit=True) as records, records.cursor() as cursor:
        cursor.execute(asked)
        while True:
            if cursor.description is not None:
                cursor.fetchall()
                answers += 1
            if not cursor.nextset():
                break
    assert answers >= len(headings) > 0
