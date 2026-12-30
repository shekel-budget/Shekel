"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_routes/test_salary_stubs.py``, moved verbatim by ``tools/split``.
"""

import re
from html import unescape

from app import ref_cache
from app.enums import PaycheckLineKindEnum, WithholdingKindEnum
from app.extensions import db
from app.models.pay_stub import PayStub


_PAYDAY = "2026-03-27"


def _tax_field(member):
    """The form field of one tax."""
    return f"tax-{ref_cache.withholding_kind_id(member)}"


def _ytd_field(member):
    """The form field of one tax's year-to-date figure (step#2637)."""
    return f"tax-ytd-{ref_cache.withholding_kind_id(member)}"


def _line_ytd_field(world, key):
    """The form field of one paycheck line's year-to-date figure (ruling#7701)."""
    return f"line-ytd-{world['lines'][key]}"


def _payload(world, *, roth="110.00", one_off=("Retro pay", "55.00"), **fields):
    """The worked example as the form posts it: every field the template emits.

    Vision's amount is left blank and its year to date typed as ``$0.00`` (the
    stub does not print it, and the app takes it).  Every line posts its
    kind select at the line's own kind, as the form pre-sets it (ruling
    R-SAL58; :func:`_printed_under` moves one).  A new stub's form renders two
    one-off rows; the first carries the one-off and the second is posted
    blank, as a browser posts it.  The year-to-date column, required on every
    save (step#2637, ruling#5249), is the service suite's worked example's
    (``tests/test_services/test_pay_stub/_pay_stub_example.py``).

    Args:
        world: The worked example's world.
        roth: The Roth IRA line's figure.
        one_off: The first one-off row's ``(name, amount)``.
        **fields: Form fields posted in place of the example's, by their own
            names (``payday``, ``printed_net``, ``printed_gross``, ...).  A
            name the form does not post is refused, so a misspelt one cannot
            pass unread.

    Raises:
        KeyError: A name in *fields* is not one of the form's.
    """
    lines = world["lines"]
    taxable = str(ref_cache.paycheck_line_kind_id(PaycheckLineKindEnum.TAXABLE_EARNING))
    payload = {
        "payday": _PAYDAY,
        "base_pay": "2884.62",
        f"line-{lines['health']}": "280.00",
        f"line-{lines['vision']}": "",
        f"line-{lines['dental']}": "35.00",
        f"line-{lines['roth']}": roth,
        f"line-{lines['phone']}": "60.00",
        _line_ytd_field(world, "health"): "1960.00",
        _line_ytd_field(world, "vision"): "0.00",
        _line_ytd_field(world, "dental"): "245.00",
        **{f"line-kind-{lines[key]}": str(world["kinds"][key]) for key in lines},
        _tax_field(WithholdingKindEnum.FEDERAL_INCOME): "150.00",
        _tax_field(WithholdingKindEnum.STATE_INCOME): "100.00",
        _tax_field(WithholdingKindEnum.SOCIAL_SECURITY): "180.00",
        _tax_field(WithholdingKindEnum.MEDICARE): "42.00",
        _ytd_field(WithholdingKindEnum.FEDERAL_INCOME): "1050.00",
        _ytd_field(WithholdingKindEnum.STATE_INCOME): "700.00",
        _ytd_field(WithholdingKindEnum.SOCIAL_SECURITY): "1260.00",
        _ytd_field(WithholdingKindEnum.MEDICARE): "294.00",
        "ytd_gross": "20997.34",
        "one_off_name": [one_off[0], ""],
        "one_off_kind": [taxable, ""],
        "one_off_amount": [one_off[1], ""],
        "one_off_ytd": ["", ""],
        "notes": "",
        "printed_gross": "2999.62",
        "printed_net": "2102.62",
    }
    unknown = fields.keys() - payload.keys()
    if unknown:
        raise KeyError(f"not a field the stub form posts: {sorted(unknown)}")
    return {**payload, **fields}


def _printed_under(world: dict, payload: dict, **kinds) -> dict:
    """*payload* with each named line's kind select on another heading (ruling R-SAL58).

    Args:
        world: The worked example's world.
        payload: A :func:`_payload`.
        **kinds: ``line key=PaycheckLineKindEnum`` for each line the stub
            prints under a heading other than the line's own.
    """
    return {
        **payload,
        **{
            f"line-kind-{world['lines'][key]}": str(ref_cache.paycheck_line_kind_id(member))
            for key, member in kinds.items()
        },
    }


def _record(client, world, **overrides):
    """POST the record door; return the response."""
    return client.post(
        f"/salary/{world['profile_id']}/stubs", data=_payload(world, **overrides),
    )


def _stub():
    """The one stub, freshly read."""
    db.session.expire_all()
    return db.session.query(PayStub).one()


def _stub_on(day):
    """The stub dated *day*, freshly read."""
    db.session.expire_all()
    return db.session.query(PayStub).filter_by(payday=day).one()


def _field_names(html):
    """Every form control name the stub form renders, CSRF excepted."""
    start = html.index('<form method="POST"\n          action="/salary/')
    form = html[start:html.index("</form>", start)]
    return set(re.findall(r'name="([^"]+)"', form)) - {"csrf_token"}


def _control_order(html: str) -> list[str]:
    """The stub form's control names in the order the page renders them, CSRF excepted."""
    start = html.index('<form method="POST"\n          action="/salary/')
    form = html[start:html.index("</form>", start)]
    return [name for name in re.findall(r'name="([^"]+)"', form) if name != "csrf_token"]


def _control(html: str, name: str) -> str:
    """The rendered ``<input>`` named *name*, up to its closing bracket."""
    tail = html[html.index(f'name="{name}"'):]
    return tail[:tail.index(">")]


def _feedback_after(html: str, name: str) -> str:
    """The text of the first invalid-feedback block after the control named *name*."""
    tail = html[html.index(f'name="{name}"'):]
    tail = tail[tail.index('<div class="invalid-feedback">'):]
    text_start = len('<div class="invalid-feedback">')
    return " ".join(unescape(tail[text_start:tail.index("</div>")]).split())


#: Ruling R-SAL126's words (amending R-SAL125's, which amended R-SAL123's), byte
#: for byte: the stub page's sentence under a one-off that changes the stub's taxes.
_ONE_OFF_SENTENCE = (
    b"This one-off can affect taxes, so this stub won't match any paycheck. "
    b"Paychecks use a matching stub first."
)
