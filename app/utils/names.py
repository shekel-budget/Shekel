"""When two names its owner typed are one name.

A pay stub's one-off is refused where a paycheck line has its name (ruling **R-SAL51** (b)), and
a charge is asked about where a new item would have a paid bill's (step#8039).  Both compare them
here.
"""


def name_key(name: str) -> str:
    """Return the form a name is COMPARED in: capitals and extra spaces ignored."""
    return " ".join(name.split()).casefold()
