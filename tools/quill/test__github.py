"""The GitHub client, against scripted responses; nothing calls GitHub."""
from __future__ import annotations

import pytest
import requests

from tools.quill._exits import described
from tools.quill._github import (
    API,
    CUT_OFF,
    CUT_OFF_RETRIES,
    RATE_LIMIT_RETRIES,
    WAIT_BUDGET_SECONDS,
    GitHub,
    GitHubError,
    paged,
)
from tools.quill.stand_in_session import answered, session_of


def _session(sent, *answers):
    """A session that replays ``answers`` in order and keeps each request in ``sent``: its method,
    its address and all else it was sent with."""
    left = list(answers)

    def request(method, url, **kwargs):
        """Keep the request; answer with the next, or raise it where it is a failure."""
        sent.append((method, url, kwargs))
        answer = left.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    return session_of(request)


def test_rest_sends_the_token_and_api_version_and_decodes_the_body():
    """Every call carries the bearer token and pins the API version."""
    sent = []
    session = _session(sent, answered(200, {"name": "r"}))
    assert GitHub("t0k", session).rest("GET", "/repos/o/r") == {"name": "r"}
    method, url, kwargs = sent[0]
    assert (method, url) == ("GET", f"{API}/repos/o/r")
    assert kwargs["headers"]["Authorization"] == "Bearer t0k"
    assert kwargs["headers"]["X-GitHub-Api-Version"] == "2022-11-28"


def test_a_client_at_another_address_sends_every_request_there(monkeypatch):
    """finding#4985: a client of the forge running a job asks that forge's API and never
    GitHub's, so the job's token goes nowhere else, a GraphQL request's included; and a client
    made as every other is, after it, still asks GitHub."""
    sent = []
    session = _session(sent, answered(200, {"number": 7}), answered(200, {"data": {"a": 1}}),
                       answered(200, {}))
    monkeypatch.setattr(requests, "Session", lambda: session)
    forge = GitHub.at("http://forge.invalid:3000/api/v1", "job")
    assert forge.rest("GET", "/repos/o/r/pulls/7") == {"number": 7}
    forge.graphql("{ a }")
    GitHub("t0k").rest("GET", "/repos/o/r")
    assert [(url, kwargs["headers"]["Authorization"]) for _, url, kwargs in sent] == [
        ("http://forge.invalid:3000/api/v1/repos/o/r/pulls/7", "Bearer job"),
        ("http://forge.invalid:3000/api/v1/graphql", "Bearer job"),
        (f"{API}/repos/o/r", "Bearer t0k")]


def test_a_client_given_no_token_sends_no_credential():
    """A read of a public repository goes with no ``Authorization`` header at all, never a
    bearer of nothing, which GitHub would refuse as a bad credential."""
    sent = []
    session = _session(sent, answered(200, {"workflow_runs": []}))
    assert GitHub(None, session).rest("GET", "/repos/o/r/actions/runs") == {"workflow_runs": []}
    headers = sent[0][2]["headers"]
    assert "Authorization" not in headers
    assert headers["X-GitHub-Api-Version"] == "2022-11-28"


def test_rest_answers_none_for_an_empty_body():
    """A DELETE answers 204 with no body."""
    session = _session([], answered(204))
    assert GitHub("t", session).rest("DELETE", "/repos/o/r/labels/bug") is None


def test_rest_raises_with_the_status_on_an_error():
    """A 404 is a fact a caller branches on (the repository does not exist yet)."""
    session = _session([], answered(404, {"message": "Not Found"}))
    with pytest.raises(GitHubError) as raised:
        GitHub("t", session).rest("GET", "/repos/o/missing")
    assert raised.value.status == 404
    assert "Not Found" in str(raised.value)


def test_graphql_raises_on_errors_reported_inside_a_200():
    """GraphQL reports a refused mutation with status 200 and an ``errors`` list beside a
    ``data`` object holding null for what it refused, so the errors alone say it was."""
    session = _session([], answered(200, {"data": {"x": None}, "errors": [{"message": "nope"}]}))
    with pytest.raises(GitHubError, match="nope"):
        GitHub("t", session).graphql("mutation { x }")


def _client(session, slept=None, now=1_000.0):
    """A client over ``session`` whose waits are kept in ``slept`` instead of slept."""
    return GitHub("t", session, sleep=(slept if slept is not None else []).append,
                  clock=lambda: now)


def test_no_redirect_is_followed_and_a_3xx_is_an_error():
    """A transferred issue or a renamed repository answers 301; followed, a read would
    describe another repository's issue and a write would land where it was not aimed."""
    sent = []
    session = _session(sent, answered(301, {"message": "Moved Permanently", "url": "elsewhere"}))
    with pytest.raises(GitHubError) as raised:
        _client(session).rest("GET", "/repos/o/r/issues/5")
    assert raised.value.status == 301
    assert sent[0][2]["allow_redirects"] is False


_SECONDARY = {"message": "You have exceeded a secondary rate limit. Please wait a few minutes "
                         "before you try again."}


def test_a_secondary_limit_is_waited_out_as_retry_after_says_then_resent():
    """GitHub: "If the retry-after response header is present, you should not retry your
    request until after that many seconds has elapsed"."""
    sent = []
    session = _session(sent, answered(403, _SECONDARY, {"retry-after": "7"}),
                       answered(200, {"ok": 1}))
    slept = []
    assert _client(session, slept).rest("POST", "/repos/o/r/issues", {"title": "t"}) == {"ok": 1}
    assert slept == [7.0]
    assert [each[2]["json"] for each in sent] == [{"title": "t"}, {"title": "t"}]


def test_a_spent_limit_is_waited_out_until_its_reset():
    """GitHub: with ``x-ratelimit-remaining`` at 0, not "until after the time, in UTC epoch
    seconds, specified by the x-ratelimit-reset header"; a 429 too."""
    session = _session([], answered(429, {"message": "API rate limit exceeded"},
                                    {"x-ratelimit-remaining": "0", "x-ratelimit-reset": "1100"}),
                       answered(200, {"ok": 1}))
    slept = []
    _client(session, slept, now=1_000.0).rest("GET", "/repos/o/r")
    assert slept == [101.0]


def test_with_no_header_the_wait_doubles_from_a_minute_and_then_quill_stops():
    """GitHub: "wait for at least one minute before retrying", then "an exponentially
    increasing amount of time between retries, and throw an error after a specific number
    of retries" -- continuing "may result in the banning of your integration"."""
    sent = []
    session = _session(sent, *[answered(403, _SECONDARY) for _ in range(RATE_LIMIT_RETRIES + 1)])
    slept = []
    with pytest.raises(GitHubError, match="still rate limited after 5 waits; stopped"):
        _client(session, slept).rest("GET", "/repos/o/r")
    assert slept == [60.0, 120.0, 240.0, 480.0, 960.0]
    assert len(sent) == RATE_LIMIT_RETRIES + 1


def test_a_403_that_names_no_rate_limit_is_raised_at_once():
    """A 403 saying nothing of a rate limit, as GitHub refuses a token what it may not do, is no
    rate limit, so it is neither waited on nor resent."""
    sent = []
    session = _session(sent, answered(403, {"message": "Resource not accessible by integration"}))
    slept = []
    with pytest.raises(GitHubError) as raised:
        _client(session, slept).rest("DELETE", "/repos/o/r/issues/1/sub_issue", {"x": 1})
    assert (raised.value.status, slept, len(sent)) == (403, [], 1)


def test_a_graphql_rate_limit_inside_a_200_is_waited_out_and_its_data_never_read_for_it():
    """GitHub's GraphQL answers a rate limit 200 "with an error message"; that is waited out
    and resent.  A 200 whose DATA holds the words (a pull request's text may), or whose remaining
    count reached zero with no error, is an answer like any other."""
    limited = answered(200, {"data": None, "errors": [
        {"type": "RATE_LIMITED", "message": "API rate limit exceeded for installation."}]})
    answer = {"data": {"repository": {"body": "the secondary rate limit, explained"}}}
    sent = []
    session = _session(sent, limited, answered(200, answer),
                       answered(200, answer, {"x-ratelimit-remaining": "0"}))
    slept = []
    client = _client(session, slept)
    assert client.graphql("query { x }") == answer["data"]
    assert client.graphql("query { x }") == answer["data"]
    assert slept == [60.0] and len(sent) == 3


def test_a_rest_answer_is_never_read_as_a_graphql_rate_limit():
    """Only a GraphQL answer carries a rate limit inside a 200; a REST 200 whose body has an
    ``errors`` key saying the words is returned as it came."""
    body = {"errors": [{"message": "rate limit"}]}
    assert _client(_session([], answered(200, body))).rest("GET", "/repos/o/r") == body


def test_a_reset_already_past_waits_one_second_not_a_negative_time():
    """``time.sleep`` refuses a negative wait; a reset the clock has passed waits the one
    second "until after" it."""
    session = _session([], answered(403, {"message": "API rate limit exceeded"},
                                    {"x-ratelimit-remaining": "0", "x-ratelimit-reset": "900"}),
                       answered(200, {"ok": 1}))
    slept = []
    _client(session, slept, now=1_000.0).rest("GET", "/repos/o/r")
    assert slept == [1.0]


def test_a_429_that_says_nothing_of_a_rate_limit_is_raised_at_once():
    """GitHub's text names a 429 a rate limit beside a zero remaining count or an error
    message saying so; quill reads that, or a retry-after (how long GitHub says to wait),
    and nothing else."""
    session = _session([], answered(429, {"message": "Too many requests"}))
    slept = []
    with pytest.raises(GitHubError) as raised:
        _client(session, slept).rest("GET", "/repos/o/r")
    assert (raised.value.status, slept) == (429, [])


def test_a_403_carrying_only_retry_after_is_a_rate_limit_waited_out_as_it_says():
    """GitHub names a secondary limit by ``retry-after`` alone too: a 403 whose message says
    nothing of a limit but carries the header waits exactly what it says, once, then
    succeeds (review of A2, M1: with the header's test dropped, no other test failed)."""
    sent = []
    session = _session(sent, answered(403, {"message": "Forbidden"}, {"retry-after": "2"}),
                       answered(200, {"ok": 1}))
    slept = []
    assert _client(session, slept).rest("GET", "/repos/o/r") == {"ok": 1}
    assert slept == [2.0] and len(sent) == 2


def test_a_retry_after_written_as_an_http_date_waits_until_that_date():
    """RFC 9110's other form of ``retry-after``: 00:17:00 on 1970-01-01 is epoch 1,020, so
    at epoch 1,000 the wait is 20 seconds."""
    dated = {"retry-after": "Thu, 01 Jan 1970 00:17:00 GMT"}
    session = _session([], answered(403, _SECONDARY, dated), answered(200, {"ok": 1}))
    slept = []
    _client(session, slept, now=1_000.0).rest("GET", "/repos/o/r")
    assert slept == [20.0]


@pytest.mark.parametrize("headers", [
    {"retry-after": "-1"},
    {"retry-after": "nan"},
    {"retry-after": "inf"},
    {"retry-after": "soon"},
    {"retry-after": "Thu, 01 Jan 1970 00:17:00"},
    {"x-ratelimit-remaining": "0", "x-ratelimit-reset": "never"},
    {"x-ratelimit-remaining": "0", "x-ratelimit-reset": "inf"},
], ids=["negative", "nan", "infinite", "words", "date-without-zone", "reset-words",
        "reset-infinite"])
def test_a_wait_quill_cannot_read_stops_it_unslept_and_unsent(headers):
    """A wait that is no time quill can read cannot be honoured, and re-sending sooner than
    GitHub asks is what its documentation warns can ban the integration: quill stops,
    sleeping nothing and re-sending nothing (review of A2, M2: ``time.sleep`` raised on a
    negative, hung on an infinity, and a date raised a ValueError no command caught)."""
    sent = []
    session = _session(sent, answered(403, _SECONDARY, headers), answered(200, {"ok": 1}))
    slept = []
    with pytest.raises(GitHubError, match="no time quill can read.*stopped rather than "
                                          "re-sent early") as raised:
        _client(session, slept).rest("GET", "/repos/o/r")
    assert (raised.value.status, slept, len(sent)) == (403, [], 1)


def test_a_wait_past_the_budget_stops_quill_rather_than_being_shortened():
    """``retry-after: 100000`` (about 28 hours) is not slept, nor cut short: quill stops at
    once.  Waits add up per request, so a second 3,000 s wait after a first is refused too,
    and :data:`_github.WAIT_BUDGET_SECONDS` bounds the whole."""
    assert WAIT_BUDGET_SECONDS == 3600
    huge_sent = []
    huge = _session(huge_sent, answered(403, _SECONDARY, {"retry-after": "100000"}))
    slept = []
    with pytest.raises(GitHubError, match="wait of 100000 s after 0 s waited, past the 3600 s"):
        _client(huge, slept).rest("POST", "/repos/o/r/issues", {"title": "t"})
    assert (slept, len(huge_sent)) == ([], 1)
    twice_sent = []
    twice = _session(twice_sent, answered(403, _SECONDARY, {"retry-after": "3000"}),
                     answered(403, _SECONDARY, {"retry-after": "3000"}),
                     answered(200, {"ok": 1}))
    slept = []
    with pytest.raises(GitHubError, match="wait of 3000 s after 3000 s waited"):
        _client(twice, slept).rest("GET", "/repos/o/r")
    assert (slept, len(twice_sent)) == ([3000.0], 2)
    whole = _session([], answered(403, _SECONDARY, {"retry-after": "3600"}),
                     answered(200, {"ok": 1}))
    slept = []
    assert _client(whole, slept).rest("GET", "/repos/o/r") == {"ok": 1}
    assert slept == [3600.0]


#: A body that is not JSON, as an HTML page GitHub's front end serves is not.
_HTML = "<html><body>unicorn</body></html>"


@pytest.mark.parametrize("status", [502, 503, 504])
def test_a_read_github_cut_off_is_re_sent_three_times_waiting_longer_each_time(status):
    """ruling#1816: "a cut-off READ is re-sent up to 3 times, waiting longer each
    time" -- the same request each time, then the answer read as if it came first."""
    sent = []
    session = _session(sent, *[answered(status, {"message": "cut off"}) for _ in range(3)],
                       answered(200, {"ok": 1}))
    slept = []
    assert _client(session, slept).rest("GET", "/repos/o/r/issues/5") == {"ok": 1}
    assert slept == [2.0, 4.0, 8.0] and CUT_OFF_RETRIES == 3
    assert [each[:2] for each in sent] == [("GET", f"{API}/repos/o/r/issues/5")] * 4


@pytest.mark.parametrize("query", ["query($after: String) { x }", "  query { x }", "{ x }"])
def test_a_graphql_query_is_a_read_in_both_its_forms(query):
    """A GraphQL query is POSTed like a write, so the text decides: its keyword or its
    shorthand brace (the GraphQL specification) makes it a read, re-sent after a cut-off."""
    answer = {"data": {"x": 1}}
    sent = []
    session = _session(sent, answered(504, {"message": "timeout"}), answered(200, answer))
    slept = []
    assert _client(session, slept).graphql(query) == {"x": 1}
    assert slept == [2.0] and len(sent) == 2


def test_a_read_cut_off_a_fourth_time_stops_quill_naming_its_re_sends():
    """The third re-send's cut-off is the last: quill stops with the status and how many
    times it re-sent the read, never a fifth send."""
    sent = []
    session = _session(sent, *[answered(504, {"message": "We couldn't respond in time"})
                               for _ in range(4)])
    slept = []
    with pytest.raises(GitHubError, match=r"GET .*/repos/o/r -> 504 after 3 re-sends: .*"
                                          "couldn't respond") as raised:
        _client(session, slept).rest("GET", "/repos/o/r")
    assert (raised.value.status, slept, len(sent)) == (504, [2.0, 4.0, 8.0], 4)


@pytest.mark.parametrize(("method", "path", "body"), [
    ("POST", "/repos/o/r/issues", {"title": "t"}),
    ("PATCH", "/repos/o/r/issues/5", {"state": "closed"}),
    ("DELETE", "/repos/o/r/issues/5/labels/filing", None),
    ("POST", "/graphql", {"query": "mutation($p: ID!) { x }", "variables": {}}),
    ("POST", "/graphql", {"query": "# a comment first\nquery { x }", "variables": {}}),
    ("POST", "/graphql", {"variables": {}}),
], ids=["filing", "edit", "unmark", "mutation", "unreadable-query", "no-query"])
@pytest.mark.parametrize("status", sorted(CUT_OFF))
def test_a_write_github_cut_off_is_sent_once_and_says_to_read_it_back(method, path, body,
                                                                      status):
    """GitHub may have done a write before it cut the answer off, and a comment sent twice
    is two comments (ruling#1816): a write's 5xx is raised at once, and says so, for each
    answer a READ is re-sent after.  A GraphQL body whose text is not known to be a query is
    a write too: never re-sent."""
    sent = []
    session = _session(sent, answered(status, {"message": "cut off"}), answered(200, {"ok": 1}))
    slept = []
    with pytest.raises(GitHubError, match=f"-> {status}: .*a write is never re-sent, as GitHub "
                                          "may have done it.*read GitHub back") as raised:
        _client(session, slept).rest(method, path, body)
    assert (raised.value.status, slept, len(sent)) == (status, [], 1)


def test_a_write_left_unanswered_is_sent_once_and_says_to_read_it_back():
    """Review s56 M3: a write unanswered in time may have been done, as one cut off may: the
    failure is ``requests``' own, sent once, its note naming the write and saying to read it
    back."""
    sent = []
    session = _session(sent, requests.ReadTimeout("Read timed out."), answered(200, {"ok": 1}))
    with pytest.raises(requests.ReadTimeout) as failed:
        _client(session, []).rest("POST", "/repos/o/r/issues", {"title": "t"})
    assert len(sent) == 1
    assert described(failed.value) == (
        f"Read timed out.; while writing POST {API}/repos/o/r/issues, which is never re-sent, as "
        "GitHub may have done it before the answer was lost: read GitHub back before "
        "running the command again")


def test_a_read_left_unanswered_is_not_re_sent_and_says_nothing_of_a_write():
    """Only a cut-off (502, 503, 504) is re-sent: a read unanswered in time is raised as it
    came, with no note, since nothing was written."""
    sent = []
    session = _session(sent, requests.ReadTimeout("Read timed out."), answered(200, {"ok": 1}))
    with pytest.raises(requests.ReadTimeout) as failed:
        _client(session, []).rest("GET", "/repos/o/r")
    assert (len(sent), described(failed.value)) == (1, "Read timed out.")


def _page(nodes, cursor=None):
    """One page of a connection ``things``: its nodes, and the cursor of the page after it (None
    on the last)."""
    return answered(200, {"data": {"things": {
        "nodes": nodes, "pageInfo": {"hasNextPage": cursor is not None, "endCursor": cursor}}}})


def _walk(session):
    """The walk of ``things`` over ``session``, a page a request (:func:`paged`)."""
    github = _client(session, [])
    return paged(lambda after: github.graphql("query($after: String) { things }", after=after),
                 lambda answer: answer["things"], "the things")


def test_a_walk_reads_each_page_after_the_last_ones_cursor():
    """The first page is asked with no cursor and each later one with the cursor the page before
    gave, until a page says none follows: every node in order, and the last answer beside them."""
    sent = []
    nodes, last = _walk(_session(sent, _page([1, 2], "one"), _page([3], "two"), _page([4])))
    assert nodes == [1, 2, 3, 4]
    assert last["things"]["nodes"] == [4]
    assert [each[2]["json"]["variables"]["after"] for each in sent] == [None, "one", "two"]


@pytest.mark.parametrize(("failure", "kind"), [
    (requests.ReadTimeout("Read timed out."), requests.ReadTimeout),
    (answered(200, {"data": None}), GitHubError)], ids=["unanswered", "no data"])
def test_a_walk_that_fails_names_what_it_read_and_the_page(failure, kind):
    """``requests``' message names the host and GitHub's the request, neither the read: a page's
    failure says which walk and which page it ended (step#1809)."""
    with pytest.raises(kind) as failed:
        _walk(_session([], _page([1], "one"), failure))
    assert described(failed.value).endswith("; while reading the things, page 2")


def test_a_500_to_a_read_is_no_cut_off_and_is_raised_at_once():
    """Only 502, 503 and 504 are a cut-off; a 500 is raised at once, with no write's note."""
    sent = []
    session = _session(sent, answered(500, {"message": "Server Error"}), answered(200, {"ok": 1}))
    with pytest.raises(GitHubError) as raised:
        _client(session, []).rest("GET", "/repos/o/r")
    assert raised.value.status == 500 and len(sent) == 1
    assert str(raised.value) == f'GET {API}/repos/o/r -> 500: {{"message": "Server Error"}}'


def test_a_cut_off_read_waits_as_long_as_its_retry_after_says():
    """A 503 naming its wait is re-sent no sooner (the module docstring's rule for any
    re-send), and one naming no time quill can read stops it unsent."""
    session = _session([], answered(503, {"message": "busy"}, {"retry-after": "30"}),
                       answered(200, {"ok": 1}))
    slept = []
    assert _client(session, slept).rest("GET", "/repos/o/r") == {"ok": 1}
    assert slept == [30.0]
    unreadable = _session([], answered(503, {"message": "busy"}, {"retry-after": "soon"}))
    with pytest.raises(GitHubError, match="answered 503, and GitHub's retry-after 'soon' is "
                                          "no time quill can read"):
        _client(unreadable, []).rest("GET", "/repos/o/r")


def test_a_rate_limit_and_a_cut_off_share_one_budget():
    """One request's waits, for either reason, add up against WAIT_BUDGET_SECONDS: 3,595 s
    for a rate limit, then 2 s for a cut-off, fit; the next cut-off's 4 s does not."""
    sent = []
    session = _session(sent, answered(403, _SECONDARY, {"retry-after": "3595"}),
                       answered(504, {"message": "cut off"}),
                       answered(504, {"message": "cut off"}),
                       answered(200, {"ok": 1}))
    slept = []
    with pytest.raises(GitHubError, match="-> 504, and the next re-send needs a wait of 4 s "
                                          "after 3597 s waited, past the 3600 s"):
        _client(session, slept).rest("GET", "/repos/o/r")
    assert (slept, len(sent)) == ([3595.0, 2.0], 3)


def test_a_get_answered_with_an_empty_body_is_an_error_naming_it():
    """Every GET quill sends reads a JSON body; an empty one would reach a caller as None."""
    with pytest.raises(GitHubError, match=r"GET .*/repos/o/r/issues/5 -> 200 with an empty body"):
        GitHub("t", _session([], answered(200))).rest("GET", "/repos/o/r/issues/5")


@pytest.mark.parametrize("call", [
    lambda github: github.rest("GET", "/repos/o/r"),
    lambda github: github.graphql("query { x }"),
], ids=["rest", "graphql"])
def test_a_body_that_is_not_json_is_an_error_naming_the_request(call):
    """``requests``' JSONDecodeError says only where the parse failed; the error names the
    request, and the rate-limit check never trips on the body first."""
    with pytest.raises(GitHubError, match=r"-> 200 with a body that is not JSON: '<html>"):
        call(GitHub("t", _session([], answered(200, _HTML))))


@pytest.mark.parametrize("answer", [None, {"data": None}, {}, [1], {"data": [1]}],
                         ids=["empty", "null", "absent", "a-list", "data-a-list"])
def test_a_graphql_answer_with_no_data_object_is_an_error_not_a_traceback(answer):
    """finding#1812: two runs ended in ``AttributeError: 'NoneType' object has no attribute
    'get'`` while GitHub answered 5xx.  An answer holding no ``data`` object is refused where
    it is read, so every caller's read takes quill's clean failed path."""
    github = GitHub("t", _session([], answered(200, answer)))
    with pytest.raises(GitHubError, match="graphql: an answer with no data object"):
        github.graphql("query { x }")


@pytest.mark.parametrize(("call", "answer"), [
    (lambda github: github.graphql("mutation { x }"), answered(200, {"data": None})),
    (lambda github: github.rest("PATCH", "/repos/o/r/issues/5", {"title": "t"}),
     answered(200, _HTML)),
    (lambda github: github.rest("POST", "/repos/o/r/issues", {"title": "t"}), answered(201)),
], ids=["mutation-no-data", "patch-not-json", "post-empty"])
def test_an_answer_quill_cannot_read_to_a_write_says_github_answered_it(call, answer):
    """GitHub answered the write, so it may stand: the error says so and to read GitHub
    back, as a write's 5xx does, and the write is sent once (finding#1812's class)."""
    sent = []
    session = _session(sent, answer, answered(200, {"ok": 1}))
    with pytest.raises(GitHubError, match="; GitHub answered the write, which quill never "
                                          "re-sends: read GitHub back before running "
                                          "the command again$"):
        call(GitHub("t", session))
    assert len(sent) == 1


@pytest.mark.parametrize("call", [
    lambda github: github.graphql("query { x }"),
    lambda github: github.rest("GET", "/repos/o/r"),
], ids=["query", "get"])
def test_an_answer_quill_cannot_read_to_a_read_says_nothing_of_a_write(call):
    """A read's unreadable answer names the request and no write."""
    with pytest.raises(GitHubError) as raised:
        call(GitHub("t", _session([], answered(200, _HTML))))
    assert "write" not in str(raised.value)


def test_only_a_delete_may_be_answered_with_an_empty_body():
    """GitHub answers 204 No Content to a DELETE; every other REST request quill sends is
    answered a JSON body its caller reads, so an empty one is refused (finding#1812).  GraphQL's
    is refused for holding no data object (the test above)."""
    assert GitHub("t", _session([], answered(204))).rest("DELETE", "/repos/o/r/x") is None
    for method in ("GET", "POST", "PATCH"):
        with pytest.raises(GitHubError, match=f"{method} .* -> 200 with an empty body"):
            GitHub("t", _session([], answered(200))).rest(method, "/repos/o/r/x", None)


def test_a_read_re_sent_once_then_refused_says_one_re_send():
    """The count of re-sends is read as English: one re-send, not "1 re-sends"."""
    session = _session([], answered(504, {"message": "cut off"}), answered(404, {"message": "no"}))
    with pytest.raises(GitHubError, match=r"-> 404 after 1 re-send: "):
        _client(session, []).rest("GET", "/repos/o/r")
