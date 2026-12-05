import json
from datetime import date, datetime

from malaga import union as u
from malaga.config import TZ

CATEGORIES = {"Status": True, "ActiveCategories": json.dumps([
    {"Id": 6, "Name": "Membership", "IsActive": True, "Products": [{"ProductId": 700, "ProductType": 9}]},
    {"Id": 9, "Name": "Away Matches", "IsActive": True, "Products": [{"ProductId": 10302, "ProductType": 0}]},
    {"Id": 10, "Name": "Home Matches", "IsActive": True, "Products": [{"ProductId": 9809, "ProductType": 0}]},
    {"Id": 11, "Name": "UEFA Europa League", "IsActive": True,
     "Products": [{"ProductId": 11325, "ProductType": 0}, {"ProductId": 1085, "ProductType": 1}]},
    {"Id": 12, "Name": "Croky Cup", "IsActive": True, "Products": [{"ProductId": 11193, "ProductType": 0}]},
    {"Id": 13, "Name": "U23", "IsActive": True, "Products": [{"ProductId": 10931, "ProductType": 0}]},
])}

# The front page layout file, shortened (Dec 2026): Lyon has a box, the home matches don't.
LAYOUT = ('<style>:root{}</style><div class="box-wrap" data-content="">'
          '<a href="/Stadium/Index?eventId=11325" class="box" producttype="0" productid="11325" '
          'productlistid="7888"><div class="full-bg"></div></a>'
          '<a href="https://rusg.brussels/fr/faq" class="box" producttype="15" productlistid="6670" '
          'productid="634"><div class="full-bg"></div></a></div>')


def calendar_card(home: str, away: str, day: str, time: str) -> str:
    return (f'<li><div class="calendar-card"><div class="calendar-card__row"><div class="calendar-card__teams">'
            f'<div class="calendar-card__team"><p class="text">{home}</p></div>'
            f'<div class="calendar-card__team"><p class="text">{away}</p></div></div>'
            f'<div class="calendar-card__info"><span class="text">{day}</span><p class="text">{time}</p></div>'
            f'</div></div></li>')


def test_categories_skip_trips_youth_and_membership():
    assert u.parse_categories(CATEGORIES) == [("9809", "Home Matches", 0), ("11325", "UEFA Europa League", 0),
                                              ("1085", "UEFA Europa League", 1), ("11193", "Croky Cup", 0)]


def test_front_page_boxes():
    assert u.parse_front_page(LAYOUT) == {"11325", "634"}


def test_calendar_kickoff_placeholder_and_real_time():
    page = calendar_card("Antwerp", "Union Saint-Gilloise", "Sat. 07/11", "18:15")  # away: not ours
    page += calendar_card("Union Saint-Gilloise", "Antwerp", "Sat. 17/04", "02:00")
    assert u.parse_calendar(page, date(2026, 12, 5)) == u.Fixture(date(2027, 4, 17), None)
    page = calendar_card("Union Saint-Gilloise", "Antwerp", "Sun. 18/04", "18:30")
    assert u.parse_calendar(page, date(2026, 12, 5)) == u.Fixture(date(2027, 4, 18), "18:30")
    # the week before, it's the big "next game" card instead
    page = ('<div class="next-game-card"><div class="next-game-card__head-info"><p>Sunday 18.04</p>'
            '<span>20:45 | Joseph Marien Stadium</span></div><div class="next-game-card__club"><p>Union Saint-Gilloise'
            '</p></div><span>VS</span><div class="next-game-card__club"><p>Antwerp</p></div></div>')
    assert u.parse_calendar(page, date(2027, 4, 10)) == u.Fixture(date(2027, 4, 18), "20:45")


def test_update_baseline_new_and_public():
    at = datetime(2026, 12, 5, 15, 0, tzinfo=TZ)
    us = {}
    gent = u.Product("9809", "RUSG - KAA Gent", "Home Matches", 0, False)
    lyon = u.Product("11325", "Olympique Lyonnais-RUSG", "UEFA Europa League", 0, True)
    assert u.update(us, [gent, lyon], at, baseline=True)[:2] == ([], [])
    antwerp = u.Product("12001", "RUSG - Royal Antwerp FC", "Home Matches", 0, False)
    new, public, history = u.update(us, [gent, antwerp], at)
    assert new == [antwerp] and public == []
    assert [r["kind"] for r in history] == ["union_new", "union_removed"]
    antwerp.public = True
    new, public, history = u.update(us, [gent, antwerp], at)
    assert new == [] and public == [antwerp]
    assert u.update(us, [gent, antwerp], at)[:2] == ([], [])  # once only
    assert u.is_target(antwerp.name) and not u.is_target(gent.name)
    assert u.display(gent.name) == "Union – KAA Gent"
    assert u.known_names({"products": {"1": {"name": "Product 1"}, "2": {"name": "RUSG - X"}}}) == {"2": "RUSG - X"}
