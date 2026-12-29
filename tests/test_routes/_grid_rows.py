"""What a row of the budget grid says, read off the page."""

import re


def row_figures(html, label):
    """Return every money figure in the ``<tr>`` labelled *label*, in order.

    Read per ROW rather than by substring over a section, so ``$710``
    cannot be satisfied by ``-$710`` in another row and a fixture anchor
    (``-$500.00``) cannot satisfy a ``$500`` the test means for a
    different line.
    """
    start = html.index(label)
    row = html[start:html.index("</tr>", start)]
    return re.findall(r"-?\$[\d,]+(?:\.\d\d)?", row)
