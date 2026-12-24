"""Read the app's own pages as a browser would, for a rehearsal on a production copy.

What a rehearsal of an operator act needs before it can perform one act: an app pointed at the
copy it names and at nothing else (:func:`connect`), and the forms the owner's pages render and
what a browser would submit from them (:func:`forms_in`, :func:`browser_payload`).  The owner's
session is :func:`tests.manual.forged_sign_in.signed_in_client`'s.

**It is what is left of the account-10 repair's rehearsal** (plan step
``balance:X-f3c-2b-2c``), moved here when that rehearsal was retired (ruling#2412, 2026-10-30):
the repair was performed on production on 2026-10-12, and the rehearsal's last version is at
commit ``01ebee2b8``.  Every measurement quoted here was taken through that rehearsal, but for
the one :func:`connect` dates.  The rest of what moved, a session that sent each form and told a
refusal from an acceptance and the performance sheet it wrote, went once nothing called it
(task#6574); its last version is at commit ``bfe01e2a7``.

A release kit imports it as ``tests.manual.door_rehearsal``, the side's whole tree on its path.

**What the bank reconcile's rehearsal (task#2414) added**, itself deleted once that reconcile was
performed (task#6443): a submission is the form's controls IN ORDER with every value, as a browser
posts them (:func:`browser_payload`), because the Reconcile page repeats control names; and what
the owner could tick or pick is kept beside what is submitted (:class:`_Forms`).
"""

from html.parser import HTMLParser

from werkzeug.datastructures import MultiDict

from app import create_app
from app.extensions import db, login_manager
from app.rate_limits import limiter


class _Forms(HTMLParser):
    """Collect every form a response renders: method, url and its own controls.

    **The payload comes from the page, not from this file.**  An HTML form
    submits every control it renders, so a rehearsal that posts a chosen subset
    is not rehearsing the owner's click -- a hand-picked payload once shipped a
    route arm that was dead in a browser.  An act that submits a FORM fetches
    the form the owner opens, changes only what they type, and submits the rest
    exactly as rendered, including the version pin, the hidden ids and the
    selects' own current values.

    **Seven divergences from a browser were measured and fixed** over two
    review rounds of the account-10 rehearsal, each of which had this parser
    posting something no browser would.  **Three of the seven could not be
    reached on the forms that rehearsal drove** -- the ``<textarea>`` and the
    two ``<select multiple>`` cases: none of its eight forms rendered either
    (censused 2026-10-09).  They are fixed anyway because the parser is the
    thing that makes "the payload comes from the page" true, and a parser
    correct only on one rehearsal's pages is a claim about those pages rather
    than about the parser.

    * a CHECKED checkbox followed by a hidden partner of the same name -- the
      shape ``grid/_transaction_full_edit.html`` uses for its flags -- came out
      ``false``, because the controls were folded into a dict and the LAST
      value won.  Werkzeug's ``MultiDict`` gives ``request.form[key]`` the
      FIRST, so the flag survives once both are posted in order, which
      :func:`browser_payload` now does rather than folding them;
    * a ``<textarea>`` posted empty whatever it held, because its content was
      never read;
    * a ``<select multiple>`` posted only its last selected option;
    * a ``<select>`` with no ``selected`` fell back to its first option even
      when that option was ``disabled``, which the reset algorithm skips;
    * a ``<select multiple>`` with NOTHING selected posted its first option,
      where a browser posts no value at all;
    * a ``<option selected disabled>`` -- the placeholder idiom
      ``analytics/_income_statement.html`` uses -- was dropped and the next
      option posted in its place, though the markup's own selectedness makes it
      the submitted one;
    * a checked checkbox with no ``value`` posted the empty string rather than
      ``on``.

    Disabled controls are dropped because a browser drops them, which is what
    makes a finalised transfer's locked amount absent from the submission
    rather than re-posted.

    **What the owner COULD change is kept beside what is submitted** (
    task#2414): every enabled checkbox and radio rendered unticked
    (``unticked``, with the radios' names in ``radios``) and every single
    select's enabled options (``options``), so an act can tick and type only
    what the page offers; and what each option SAYS
    (``labels``, by ``(select name, value)``, its words with their whitespace
    folded), so a sheet names an option as the owner reads it rather than by
    the value it submits (task#2454).
    """

    _NOT_A_VALUE = {"submit", "button", "image", "reset"}

    #: The htmx attributes a form is sent by, in the order they are read.
    _VERBS = ("patch", "post", "put", "delete", "get")

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.forms: "list[dict]" = []
        self._form: "dict | None" = None
        self._select: "dict | None" = None
        self._textarea: "str | None" = None
        self._text: "list[str]" = []
        #: The open option: ``(select name, value)`` and its words so far.
        self._label: "tuple[tuple[str, str], list[str]] | None" = None

    def handle_starttag(self, tag, attrs):
        """Open a form, or record one control's submitted value."""
        attr = dict(attrs)
        if tag == "form":
            self._open_form(attr)
        elif self._form is None:
            return
        elif tag == "input":
            self._input(attr)
        elif tag == "select":
            self._select = (
                None if "disabled" in attr or not attr.get("name")
                else {
                    "name": attr["name"], "multiple": "multiple" in attr,
                    "selected": [], "first": None, "offered": [],
                }
            )
        elif tag == "option" and self._select is not None:
            self._option(attr)
        elif tag == "textarea" and attr.get("name") and "disabled" not in attr:
            self._textarea = attr["name"]
            self._text = []

    def _open_form(self, attr):
        """Start a form, taking its method and action from HTMX or plain HTML.

        Args:
            attr: The tag's attributes.
        """
        self._form = {
            "method": "post", "url": attr.get("action", ""),
            "controls": [], "unticked": [], "radios": set(), "options": {},
            "labels": {},
        }
        for verb in self._VERBS:
            if f"hx-{verb}" in attr:
                self._form["method"] = verb
                self._form["url"] = attr[f"hx-{verb}"]
                break
        self.forms.append(self._form)

    def _input(self, attr):
        """Record one ``<input>``'s submitted value, or drop it.

        Args:
            attr: The tag's attributes.
        """
        if "disabled" in attr or attr.get("type") in self._NOT_A_VALUE:
            return
        if not attr.get("name"):
            return
        ticked = attr.get("type") in ("checkbox", "radio")
        if attr.get("type") == "radio":
            self._form["radios"].add(attr["name"])
        if ticked and "checked" not in attr:
            self._form["unticked"].append(
                (attr["name"], attr.get("value", "on")),
            )
            return
        # A ticked control with no ``value`` submits the string ``on``; every
        # other control with no value submits the empty string.
        default = "on" if ticked else ""
        self._form["controls"].append((attr["name"], attr.get("value", default)))

    def _option(self, attr):
        """Record one ``<option>``'s value against the open select.

        Args:
            attr: The tag's attributes.
        """
        value = attr.get("value", "")
        # **A DISABLED option is still submitted when the markup marks it
        # selected**, and only the no-selection FALLBACK skips it: the reset
        # algorithm gives selectedness to the first option that is not
        # disabled, but an option that already carries ``selected`` keeps it.
        # ``analytics/_income_statement.html`` uses exactly that placeholder
        # idiom, and an earlier version dropped such an option and posted the
        # next one instead (adversarial review, 2026-09-01).
        if "disabled" not in attr:
            self._select["offered"].append(value)
            if self._select["first"] is None:
                self._select["first"] = value
        if "selected" in attr:
            self._select["selected"].append(value)
        # An option's end tag may be omitted, so the next option closes it too,
        # and so do its select and its form.  A ``label`` attribute is what a
        # browser shows in place of the option's text.
        self._commit_label()
        self._label = ((self._select["name"], value), [])
        if "label" in attr:
            self._label[1].append(attr["label"])
            self._commit_label()

    def _commit_label(self):
        """Record what the open option says, against its select's name and value."""
        if self._label is not None and self._form is not None:
            key, words = self._label
            self._form["labels"][key] = " ".join("".join(words).split())
        self._label = None

    def handle_data(self, data):
        """Accumulate an open textarea's content, or an open option's words."""
        if self._textarea is not None:
            self._text.append(data)
        elif self._label is not None:
            self._label[1].append(data)

    def handle_endtag(self, tag):
        """Close a form, an option, a select or a textarea, committing its value."""
        if tag in ("option", "select", "form"):
            self._commit_label()
        if tag == "form":
            self._form = None
        elif tag == "select" and self._select is not None:
            self._commit_select()
        elif tag == "textarea" and self._textarea is not None:
            if self._form is not None:
                self._form["controls"].append(
                    (self._textarea, "".join(self._text)),
                )
            self._textarea = None

    def _commit_select(self):
        """Append the open select's submitted value or values."""
        if self._form is not None:
            chosen = self._select["selected"]
            # A MULTI-select with nothing selected submits NOTHING.  The
            # first-option fallback belongs to a single select only, and
            # applying it to a multi-select posted a value no browser would.
            if not self._select["multiple"]:
                self._form["options"][self._select["name"]] = (
                    self._select["offered"]
                )
                if not chosen and self._select["first"] is not None:
                    chosen = [self._select["first"]]
                chosen = chosen[:1]
            for value in chosen:
                self._form["controls"].append((self._select["name"], value))
        self._select = None


def browser_payload(form: dict) -> MultiDict:
    """Return *form*'s controls as the payload a browser would submit.

    **Every control, in document order, every value of a repeated name kept**
    -- which is what a browser sends, so the server's own ``MultiDict`` then
    gives ``request.form[key]`` the first and ``getlist`` all of them, as it
    does for a browser.  *It was a dict keeping the FIRST value of a repeated
    name until task#2414*: right for a reader of ``form[key]``,
    wrong for the Reconcile page, whose ``ok`` and ``rows-<line>`` boxes are
    read as lists.

    Args:
        form: One parsed form.

    Returns:
        The submission.
    """
    return MultiDict(form["controls"])


def forms_in(html: str) -> "list[dict]":
    """Return every form in *html*.

    Args:
        html: A rendered page or HTMX fragment.

    Returns:
        One form dict per form, in document order.
    """
    parser = _Forms()
    parser.feed(html)
    return parser.forms


def connect(clone: str):
    """Build an app pointed at *clone*, refusing anything it is not.

    **A money-moving harness names its own target.**  ``DATABASE_URL`` is an
    environment variable and an environment variable is inherited: a shell that
    last exported the dev runtime's URL would silently rehearse against a
    database other sessions are working in, and ``shekel`` is what BOTH the
    deployed database and that runtime are called.  So the target is a required
    ARGUMENT, checked against the connection the app actually opened, and the
    one name that is never a rehearsal clone is refused outright.

    **The name check is the weaker half**: a name can only refuse the databases
    somebody thought of.  So a harness that writes also refuses, before its
    first act, any copy its own acts have already touched, whatever it is
    called -- the account-10 rehearsal did so by that repair's markers.  Not
    before its first WRITE: the app built here can write as it boots, because
    the development configuration creates the schemas and seeds the reference
    tables.

    Args:
        clone: The database this rehearsal is for.

    Returns:
        The configured Flask application.

    Raises:
        SystemExit: When *clone* is the shared name, or the connection is not
            to it.
    """
    if clone == "shekel":
        raise SystemExit(
            "'shekel' is the deployed database AND the shared dev runtime; "
            "clone one and rehearse against the copy"
        )
    app = create_app()
    # CSRF and strong session protection are both disabled for the rehearsal
    # and neither is under test: this forges a session because it has no
    # password for the database it is pointed at, exactly as
    # ``verify_render_surfaces`` does, and strong protection refuses a session
    # whose identifier was not minted inside a request.
    app.config["WTF_CSRF_ENABLED"] = False
    login_manager.session_protection = None
    # The rate limiter is off for the same reason: it counts one address's
    # requests to one page, and a rehearsal presses at a machine's pace where
    # the owner presses at a person's.  Measured 2026-10-31: the reconcile
    # rehearsal's 31st full-edit open inside a minute answered 429, against
    # the default ceiling of 30 a minute (``RATELIMIT_DEFAULT``), with a
    # Retry-After of 900 s.  It guards no money rule, and the flag is read on
    # every request, so switching it here takes effect after ``init_app``.
    limiter.enabled = False
    with app.app_context():
        live = db.session.execute(
            db.text("select current_database()")
        ).scalar_one()
    if live != clone:
        raise SystemExit(
            f"the copy named is {clone!r} and DATABASE_URL opened {live!r}"
        )
    return app
