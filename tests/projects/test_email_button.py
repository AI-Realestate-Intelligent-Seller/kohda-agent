"""The email button: it knows who the email goes to, and in Slack it opens a ready email in Gmail."""

from urllib.parse import parse_qs, urlparse

from kohda.graph.tools import clean_buttons
from kohda.slack.blocks import answer_blocks

EMAIL = {"label": "Open in email", "email": "Hi Bob,\nany news & dates?", "subject": "Update", "to": "bob@x.test"}


def test_the_address_goes_in_to():
    assert clean_buttons({"buttons": [EMAIL]})[0]["to"] == "bob@x.test"
    assert "Put the address in to" in clean_buttons({"buttons": [{"label": "Open in email", "email": "bob@x.test"}]})
    assert "one email address" in clean_buttons({"buttons": [{**EMAIL, "to": "Bob"}]})


def _slack(**change):
    blocks = answer_blocks("t1", {"text": "Here it is.", "buttons": clean_buttons({"buttons": [{**EMAIL, **change}]})}, lambda u: u)
    url = next(b for b in blocks if b["type"] == "actions")["elements"][0]["url"]
    return parse_qs(urlparse(url).query), url, str(blocks)


def test_slack_opens_a_ready_email():
    query, url, _ = _slack()
    assert url.startswith("https://mail.google.com/mail/?")
    assert (query["to"], query["su"], query["body"]) == (["bob@x.test"], ["Update"], ["Hi Bob,\nany news & dates?"])
    query, url, shown = _slack(email="سلام " * 300)  # too long for Slack's link: the words are in the message
    assert len(url) <= 3000 and query["to"] == ["bob@x.test"] and "body" not in query and "سلام سلام" in shown
