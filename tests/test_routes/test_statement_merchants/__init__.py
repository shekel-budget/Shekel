"""
Shekel Budget App -- Where your merchants go, through HTTP

Plan step **bank_import:X-gk**, ruling **bank_import:R-IC**.  The durable home
for a merchant's standing answer: one row per merchant this account has ever
seen, edited ONE merchant at a time.

**The route's own subjects, none of which the service tests can see**:
OWNERSHIP (the security response rule's 404 for both "not found" and "not
yours"), the QUERY ARGUMENTS, the FORM PAYLOAD, the unit of work, and what the
screen SAYS.

**The cases that matter most read the page and post it back -- BOTH its bytes
and its ADDRESS.**  A hand-picked payload is written by the same person as the
template, so the two agree about a mistake as readily as about the truth, and
this arc has paid for that twice, once shipping a destination arm that was DEAD
in a browser.

**The address half was added 2026-08-31, after this module shipped a defect
green.**  Three cases scraped the controls with
:func:`~tests.test_routes._statement_forms.rule_form_controls` and then posted
them to a URL built by ``_url(..., edit=...)`` -- which the template never
emits.  The real save action carried no ``edit``, so every refusal re-rendered
with the row CLOSED while the case asserting it stayed open passed.  The same
lesson one level up: a form submits a target as surely as it submits a payload.
:func:`_save_action` reads the one, :func:`_search_url` serialises a GET form
the way a browser does -- duplicates and all, which is how the frozen search
box became visible.

**The ownership 404s are PAIRED with a case asserting the URL still routes.**
A 404 from the URL MAP and a 404 from the ownership gate are indistinguishable
in a response, so moving or renaming a route leaves its IDOR control passing
and guarding nothing -- measured once on a door that DESTROYS budget rows.

**The structural claim of the whole step has its own class**
(:class:`TestOnlyOneMerchantIsEverOnTheWire`).  The register submits every
merchant it renders, and three defects of the shape *saving one merchant
changed a second* have been found on that form.  A page that renders exactly
one control makes the class unconstructible, and the case that pins it reads
the rendered markup rather than trusting the template.
"""
