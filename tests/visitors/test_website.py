"""The website reader (visitors/website): what it keeps, and where it refuses to go."""

from __future__ import annotations

import pytest

from kohda.visitors import website
from kohda.visitors.website import WebsiteError

SITE = "https://shop.test"
WORDS = "We clean the air in clinics and homes. " * 10


def _net(monkeypatch, pages: dict, asked: list | None = None) -> None:
    async def request(method, url, **_):
        if asked is not None:
            asked.append(url)
        got = pages.get(url, 404)
        if isinstance(got, int):
            return got, {}, b""
        if got.startswith("->"):
            return 301, {"location": got[2:]}, b""
        return 200, {"content-type": "application/xml" if got.startswith("<urlset") else "text/html"}, got.encode()

    monkeypatch.setattr(website, "request", request)


async def test_reads_the_pages_of_this_site_only(monkeypatch):
    menu = "<nav><a href='/'>Home</a><a href='/about'>About us</a><a href='/ar'>عربي</a></nav>"
    asked: list[str] = []
    _net(monkeypatch, {
        f"{SITE}/": f"<title>Shop</title><script>secret()</script>{menu}<h1>Hi</h1><p>{WORDS}</p><a href='https://other.test/x'>x</a>"
                    "<a href='/admin'>Staff</a><a href='/login'>Sign in</a><a href='/brochure.pdf'>pdf</a><a href='tel:+1555'>Call</a>",
        f"{SITE}/about": f"<title>About</title>{menu}<p>Founded in 2010.</p>",
        f"{SITE}/ar": f"<title>عربي</title>{menu}<p>ننقي الهواء.</p>",
        f"{SITE}/sitemap.xml": "<urlset><url><loc>https://www.shop.test/deep</loc></url></urlset>",
        f"{SITE}/deep": f"{menu}<p>Only in the sitemap.</p>",
        f"{SITE}/gone": 404,
    }, asked)
    pages = await website.read(SITE)
    text = {p["url"].removeprefix(SITE): p["text"] for p in pages}
    assert list(text) == ["/", "/about", "/ar", "/deep"]
    assert "secret" not in text["/"] and "+1555" in text["/"] and "About us" in text["/"]
    assert text["/about"] == "Founded in 2010." and text["/ar"] == "ننقي الهواء."  # the menu once, on the home page
    assert all(u.startswith(SITE) and "admin" not in u and "login" not in u and "pdf" not in u for u in asked)


@pytest.mark.parametrize(("home", "why"), [
    ("->https://elsewhere.test/", "Use that address instead"),
    (401, "asks for a sign-in"),
    (500, "no home page"),
    ("<div id='root'></div><script src='/app.js'></script>", "almost no text"),
])
async def test_says_why_it_cannot_read(monkeypatch, home, why):
    _net(monkeypatch, {f"{SITE}/": home})
    with pytest.raises(WebsiteError, match=why):
        await website.read(SITE)


async def test_stays_within_its_size(monkeypatch):
    links = "".join(f"<a href='/p{i}'>{i}</a>" for i in range(200))
    _net(monkeypatch, {f"{SITE}/": f"{links}<p>{WORDS}</p>", **{f"{SITE}/p{i}": f"<p>{f'page {i} ' * 3000}</p>" for i in range(200)}})
    pages = await website.read(SITE)
    assert len(pages) <= website.MAX_PAGES and sum(len(p["text"]) for p in pages) <= website.SITE_CHARS
    assert max(len(p["text"]) for p in pages) <= website.PAGE_CHARS


@pytest.mark.parametrize("url", ["https://127.0.0.1/", "https://169.254.169.254/latest", "https://10.0.0.5/", "https://localhost/",
                                 "https://[::1]/", "http://example.com/", "https://user:pw@example.com/", "file:///etc/passwd"])
async def test_never_goes_inside(monkeypatch, url):
    """No private address, and only https, whatever a website or an install summary says."""
    from kohda.core.config import settings

    monkeypatch.setattr(settings(), "env", "production")
    with pytest.raises(WebsiteError, match="can't be found on the internet|must start with https"):  # not "didn't answer"
        await website.request("GET", url, seconds=3)


@pytest.mark.parametrize(("head", "name"), [
    ("<title>Home | Airguard</title>", "Airguard"),
    ("<title>Airguard - Clean air for every clinic</title>", "Airguard"),
    ("<title>Long words here</title><meta property='og:site_name' content='Air &amp; Co'>", "Air & Co"),
    ("", ""),
])
def test_the_websites_own_name(head, name):
    assert website.name_of(f"<head>{head}</head>") == name
