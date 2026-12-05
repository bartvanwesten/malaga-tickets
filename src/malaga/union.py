"""Read Union Saint-Gilloise's ticket shop (Roboticket, ticketing.rusg.brussels) and its calendar.

The shop needs a login to buy, but three things are public:
- the product list per shop category (POST /MainPageCategory/GetActiveCategories), which gets a new
  product when the club puts a match in the shop. Past matches stay in it for months, so only new
  product ids count;
- each product's name (/Stadium/GetPixelViewContentData);
- the shop's front page for visitors who aren't logged in: a static layout file with one box per
  product. In December 2026 the home matches were in the list but had no box, while the away match
  in Lyon had one. A box most likely means everyone can see the match, not only members.
The calendar on rusg.brussels gives the date and kick-off of the match we're going for.
"""

import json
import logging
import re
from dataclasses import dataclass
from datetime import date, datetime, timezone

import httpx
from selectolax.lexbor import LexborHTMLParser as HTMLParser

from .config import TZ, UNION_TARGET
from .scrape import USER_AGENT, ScrapeError
from .track import normalize

log = logging.getLogger(__name__)

SHOP_URL = "https://ticketing.rusg.brussels/"
CATEGORIES_URL = SHOP_URL + "MainPageCategory/GetActiveCategories"
PRODUCT_URL = SHOP_URL + "Stadium/GetPixelViewContentData"
CALENDAR_URL = "https://rusg.brussels/en/calendar"
LAYOUT_RE = re.compile(r"https://static[\w.-]*roboticket\.com/Content/RUSG/PageLayout/[^'\"\s]+\.html")
# Shop categories that are not matches at Union's stadium or in a cup: trips, youth, membership.
SKIP_CATEGORIES = ("AWAY", "U23", "U21", "U18", "MEMBERSHIP", "MERCH", "BUS")
CATEGORY_NL = {"HOME MATCHES": "Thuiswedstrijd", "UEFA EUROPA LEAGUE": "Europa League",
               "UEFA CONFERENCE LEAGUE": "Conference League", "UEFA CHAMPIONS LEAGUE": "Champions League",
               "CROKY CUP": "Beker"}
SEASON_TICKET = 1  # Roboticket product type of a season ticket; other types are looked up as events
DATE_RE = re.compile(r"(\d{1,2})[./](\d{1,2})")
TIME_RE = re.compile(r"(\d{1,2}):(\d{2})")


@dataclass
class Product:
    id: str
    name: str
    category: str
    type: int
    public: bool  # has a box on the shop's front page for visitors who aren't logged in

    @property
    def url(self) -> str:
        return f"{SHOP_URL}Stadium/Index?eventId={self.id}"


@dataclass
class Fixture:
    """Union's match against the target opponent, from the calendar."""
    day: date
    kickoff: str | None  # "18:30"; None while the league hasn't fixed it


def client() -> httpx.Client:
    return httpx.Client(timeout=30, follow_redirects=True, max_redirects=10,
                        headers={"User-Agent": USER_AGENT, "Accept-Language": "en-GB,en;q=0.9"})


def _get(http: httpx.Client, url: str, **kw) -> httpx.Response:
    try:
        r = http.request(kw.pop("method", "GET"), url, **kw)
    except httpx.HTTPError as e:
        raise ScrapeError(f"Union: {type(e).__name__}: {e}") from e
    if r.status_code != 200:
        raise ScrapeError(f"Union: HTTP {r.status_code} for {url}")
    return r


def watched(category: str) -> bool:
    return not any(word in normalize(category) for word in SKIP_CATEGORIES)


def category_nl(category: str) -> str:
    return CATEGORY_NL.get(normalize(category), category)


def parse_categories(payload: dict) -> list[tuple[str, str, int]]:
    """(product id, category, product type) for every product in a watched category."""
    try:
        categories = json.loads(payload["ActiveCategories"]) if payload.get("Status") else None
    except (KeyError, TypeError, ValueError):
        categories = None
    if not categories:
        raise ScrapeError(f"Union: no shop categories (answer: {str(payload)[:200]})")
    out = []
    for cat in categories:
        if cat.get("IsActive") and watched(cat.get("Name", "")):
            out += [(str(p["ProductId"]), cat["Name"], p.get("ProductType", 0)) for p in cat.get("Products", [])]
    if not any(normalize(c.get("Name", "")) == "HOME MATCHES" for c in categories):
        log.warning("Union: no 'Home Matches' category in the shop any more: %s", [c.get("Name") for c in categories])
    return out


def parse_front_page(layout_html: str) -> set[str]:
    """Product ids with a box on the front page."""
    return {a.attributes.get("productid") for a in HTMLParser(layout_html).css("a.box[productid]")}


def product_name(http: httpx.Client, pid: str, ptype: int) -> str | None:
    key = "seasonTicketId" if ptype == SEASON_TICKET else "eventId"
    try:
        item = _get(http, PRODUCT_URL, params={key: pid}).json().get("Item") or {}
    except (ScrapeError, ValueError) as e:
        log.warning("Union: name of product %s not read: %s", pid, e)
        return None
    return item.get("Name")


def scrape(http: httpx.Client | None = None, known: dict | None = None) -> list[Product]:
    """The products in the watched categories. known: saved names by product id, so only new
    products cost a name lookup."""
    http = http or client()
    known = known or {}
    front = _get(http, SHOP_URL).text  # also sets the session cookie the shop expects
    payload = _get(http, CATEGORIES_URL, method="POST", data={},
                   headers={"X-Requested-With": "XMLHttpRequest"}).json()
    products = parse_categories(payload)
    public: set[str] = set()
    if m := LAYOUT_RE.search(front):
        try:
            public = parse_front_page(_get(http, m.group(0)).text)
        except ScrapeError as e:  # the list is what matters; the front page is extra
            log.warning("Union: front page not read: %s", e)
    else:
        log.warning("Union: no front page layout link in the shop page")
    out = []
    for pid, category, ptype in products:
        name = known.get(pid) or product_name(http, pid, ptype) or f"Product {pid}"
        out.append(Product(pid, name, category, ptype, pid in public))
    return out


def season_year(day: int, month: int, today: date) -> date:
    """The calendar shows "17/04" without a year: the next such date from a month ago."""
    for year in (today.year - 1, today.year, today.year + 1):
        try:
            d = date(year, month, day)
        except ValueError:
            continue
        if (d - today).days >= -31:
            return d
    raise ValueError(f"no date for {day}/{month}")


def parse_calendar(html: str, today: date) -> Fixture | None:
    """Union's home match against the target opponent. A kick-off at midnight UTC (01:00 or 02:00
    in Brussels) is the calendar's placeholder for "not fixed yet"."""
    tree = HTMLParser(html)
    for card in tree.css(".calendar-card, .next-game-card"):
        teams = [normalize(p.text()) for p in card.css(".calendar-card__team p, .next-game-card__club p")]
        if len(teams) != 2 or "UNION" not in teams[0] or UNION_TARGET not in teams[1]:
            continue
        info_node = card.css_first(".calendar-card__info, .next-game-card__head-info")
        info = " ".join(info_node.text(separator=" ").split()) if info_node else ""
        if not (dm := DATE_RE.search(info)):
            continue
        day = season_year(int(dm.group(1)), int(dm.group(2)), today)
        kickoff = None
        if tm := TIME_RE.search(info[dm.end():]):
            local = datetime(day.year, day.month, day.day, int(tm.group(1)), int(tm.group(2)), tzinfo=TZ)
            if local.astimezone(timezone.utc).time() != datetime.min.time():
                kickoff = f"{local:%H:%M}"
        return Fixture(day, kickoff)
    return None


def fixture(http: httpx.Client | None = None, today: date | None = None) -> Fixture | None:
    """Best effort: None when the calendar can't be read."""
    http = http or client()
    try:
        return parse_calendar(_get(http, CALENDAR_URL).text, today or datetime.now(TZ).date())
    except (ScrapeError, ValueError, AttributeError) as e:
        log.warning("Union: calendar not read: %s", e)
        return None


# --- what changed ---------------------------------------------------------------------------

def is_target(name: str) -> bool:
    return UNION_TARGET in normalize(name)


def display(name: str) -> str:
    """RUSG - KAA Gent → Union – KAA Gent"""
    return re.sub(r"\bRUSG\b", "Union", name).replace(" - ", " – ")


def known_names(ustate: dict) -> dict:
    return {pid: s["name"] for pid, s in ustate.get("products", {}).items()
            if not s["name"].startswith("Product ")}


def update(ustate: dict, products: list[Product], at: datetime, baseline: bool = False
           ) -> tuple[list[Product], list[Product], list[dict]]:
    """Fold this check into the Union state. Returns (new in the shop, newly on the front page,
    history rows). baseline: the first check, whose products were there before we started."""
    saved = ustate.setdefault("products", {})
    stamp = at.isoformat(timespec="minutes")
    new, public, history = [], [], []
    listed = {p.id for p in products}
    for p in products:
        s = saved.get(p.id)
        if s is None:
            s = saved[p.id] = {"first_seen": stamp, "baseline": baseline}
            if not baseline:
                new.append(p)
                history.append({"at": stamp, "kind": "union_new", "product": p.id, "name": p.name,
                                "category": p.category, "public": p.public})
        if p.public and not s.get("public_since"):
            s["public_since"] = stamp
            if not baseline and p not in new:
                public.append(p)
                history.append({"at": stamp, "kind": "union_public", "product": p.id, "name": p.name})
        s.update(name=p.name, category=p.category, last_seen=stamp, listed=True)
    for pid, s in saved.items():
        if s.get("listed") and pid not in listed:
            s["listed"] = False
            history.append({"at": stamp, "kind": "union_removed", "product": pid, "name": s["name"]})
    return new, public, history


def saved_fixture(ustate: dict) -> Fixture | None:
    fx = ustate.get("fixture")
    return Fixture(date.fromisoformat(fx["day"]), fx["kickoff"]) if fx else None
