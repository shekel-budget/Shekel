"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_routes/test_salary_stubs.py``, moved verbatim by ``tools/split``.
"""

import re

from app import ref_cache
from app.enums import PaycheckLineKindEnum, WithholdingKindEnum
from app.extensions import db
from app.models.pay_stub import PayStub


_PAYDAY = "2026-03-27"


def _tax_field(member):
    """The form field of one tax."""
    return f"tax-{ref_cache.withholding_kind_id(member)}"


def _payload(world, *, payday=_PAYDAY, printed_net="2102.62", printed_gross="2999.62",
             roth="110.00", one_off=("Retro pay", "55.00")):
    """The worked example as the form posts it: every field the template emits.

    Vision is left blank (the stub does not print it).  Every line posts its
    kind select at the line's own kind, as the form pre-sets it (ruling
    R-SAL58; :func:`_printed_under` moves one).  A new stub's form renders two
    one-off rows; the first carries the one-off and the second is posted
    blank, as a browser posts it.
    """
    lines = world["lines"]
    taxable = str(ref_cache.paycheck_line_kind_id(PaycheckLineKindEnum.TAXABLE_EARNING))
    return {
        "payday": payday,
        "base_pay": "2884.62",
        f"line-{lines['health']}": "280.00",
        f"line-{lines['vision']}": "",
        f"line-{lines['dental']}": "35.00",
        f"line-{lines['roth']}": roth,
        f"line-{lines['phone']}": "60.00",
        **{f"line-kind-{lines[key]}": str(world["kinds"][key]) for key in lines},
        _tax_field(WithholdingKindEnum.FEDERAL_INCOME): "150.00",
        _tax_field(WithholdingKindEnum.STATE_INCOME): "100.00",
        _tax_field(WithholdingKindEnum.SOCIAL_SECURITY): "180.00",
        _tax_field(WithholdingKindEnum.MEDICARE): "42.00",
        "one_off_name": [one_off[0], ""],
        "one_off_kind": [taxable, ""],
        "one_off_amount": [one_off[1], ""],
        "notes": "",
        "printed_gross": printed_gross,
        "printed_net": printed_net,
    }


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


#: Ruling R-SAL126's words (amending R-SAL125's, which amended R-SAL123's), byte
#: for byte: the stub page's sentence under a one-off that changes the stub's taxes.
_ONE_OFF_SENTENCE = (
    b"This one-off can affect taxes, so this stub won't match any paycheck. "
    b"Paychecks use a matching stub first."
)
