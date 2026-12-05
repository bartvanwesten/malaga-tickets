from datetime import date, datetime, timedelta

import pytest

from malaga import main
from malaga.config import TZ
from malaga.scrape import Event, ScrapeError
from malaga.union import Fixture, Product

AT = datetime(2026, 11, 9, 15, 0, tzinfo=TZ)
ATHLETIC = Event("2466", "MÁLAGA CF - ATHLETIC CLUB", "LAROSALEDA", "Saturday, 28/11/2026 16:15",
                 datetime(2026, 11, 28, 16, 15, tzinfo=TZ), "https://x/athletic", "Purchase tickets", [])


REAL_CHECK_UNION = main.check_union
GENT = Product("9809", "RUSG - KAA Gent", "Home Matches", 0, False)
ANTWERP = Product("12001", "RUSG - Royal Antwerp FC", "Home Matches", 0, False)


@pytest.fixture(autouse=True)
def quiet_union(monkeypatch):
    """The Málaga tests run without the Union watch; the Union tests switch it back on."""
    monkeypatch.setattr(main, "check_union", lambda *a, **k: (None, []))


def union_shop(monkeypatch, products):
    monkeypatch.setattr(main, "check_union", REAL_CHECK_UNION)
    monkeypatch.setattr(main.un, "client", lambda: None)
    monkeypatch.setattr(main.un, "scrape", lambda http, known: list(products))
    monkeypatch.setattr(main.un, "fixture", lambda http, today: Fixture(date(2027, 4, 17), None))


def run(monkeypatch, tmp_path, state, at=AT, events=(ATHLETIC,)):
    """One live check against a fake site; returns (saved state, subjects mailed)."""
    sent = []
    monkeypatch.setattr(main, "STATE_FILE", tmp_path / "state.json")
    monkeypatch.setattr(main, "HISTORY_FILE", tmp_path / "history.jsonl")
    monkeypatch.setattr(main, "COMMIT_FLAG", tmp_path / ".commit-now")
    monkeypatch.setattr(main, "noteworthy", False)
    monkeypatch.setattr(main, "now", lambda: at)
    monkeypatch.setattr(main, "scrape", lambda: list(events))
    monkeypatch.setattr(main.m, "send", lambda mail, to: sent.append(mail.subject))
    monkeypatch.setenv("MAIL_TO", "a@example.org")
    monkeypatch.setenv("STATUS_TO", "a@example.org")
    main.write_json(main.STATE_FILE, state)
    assert main.main([]) == 0
    return main.read_json(main.STATE_FILE), sent


def test_gap_is_mailed_and_new_event_gets_its_window(monkeypatch, tmp_path):
    before = (AT - timedelta(hours=8)).isoformat(timespec="minutes")
    state = {"events": {"1": {"listed": False, "title": "x", "first_seen": before}}, "last_check": before,
             "status_sent": AT.date().isoformat()}
    saved, sent = run(monkeypatch, tmp_path, state)
    assert any(s.startswith("Onderbreking") for s in sent), sent
    assert any("Nieuw online" in s for s in sent), sent
    assert saved["events"]["2466"]["not_before"] == before
    assert saved["last_check"] == AT.isoformat(timespec="minutes")
    assert saved["coverage"]["longest_gap"] == 480
    assert (tmp_path / ".commit-now").exists()


def test_regular_checks_stay_quiet(monkeypatch, tmp_path):
    before = (AT - timedelta(minutes=5)).isoformat(timespec="minutes")
    state = {"events": {"2466": {**ATHLETIC.to_dict(), "first_seen": before, "baseline": False, "listed": True,
                                 "areas": {}}},
             "last_check": before, "status_sent": AT.date().isoformat(),
             "coverage": {"since": before, "checks": 1, "longest_gap": 0}}
    saved, sent = run(monkeypatch, tmp_path, state)
    assert sent == []
    assert saved["coverage"] == {"since": before, "checks": 2, "longest_gap": 5}
    assert not (tmp_path / ".commit-now").exists()


def test_a_crash_counts_as_a_failed_check(monkeypatch, tmp_path):
    def boom():
        raise KeyError("layout")
    monkeypatch.setattr(main, "scrape", boom)
    before = (AT - timedelta(minutes=5)).isoformat(timespec="minutes")
    sent = []
    monkeypatch.setattr(main, "STATE_FILE", tmp_path / "state.json")
    monkeypatch.setattr(main, "HISTORY_FILE", tmp_path / "history.jsonl")
    monkeypatch.setattr(main, "COMMIT_FLAG", tmp_path / ".commit-now")
    monkeypatch.setattr(main, "now", lambda: AT)
    monkeypatch.setattr(main.m, "send", lambda mail, to: sent.append(mail.subject))
    monkeypatch.setenv("STATUS_TO", "a@example.org")
    main.write_json(main.STATE_FILE, {"events": {}, "last_check": before, "failures": main.FAIL_ALERT_AFTER - 1,
                                      "status_sent": AT.date().isoformat()})
    assert main.main([]) == 0
    assert main.read_json(main.STATE_FILE)["failures"] == main.FAIL_ALERT_AFTER
    assert sent == ["Storing Málaga Ticketalert"]


def test_a_page_without_match_list_is_kept(monkeypatch, tmp_path):
    from malaga.scrape import parse_listing
    monkeypatch.setattr(main, "MISSING_LIST_FILE", tmp_path / "missing-list.html")
    def holding_page():
        return parse_listing("<html><body><h1>Próximamente</h1></body></html>")
    monkeypatch.setattr(main, "scrape", holding_page)
    monkeypatch.setattr(main, "STATE_FILE", tmp_path / "state.json")
    monkeypatch.setattr(main, "HISTORY_FILE", tmp_path / "history.jsonl")
    monkeypatch.setattr(main, "COMMIT_FLAG", tmp_path / ".commit-now")
    monkeypatch.setattr(main, "now", lambda: AT)
    main.write_json(main.STATE_FILE, {"events": {}, "last_check": AT.isoformat(timespec="minutes"),
                                      "status_sent": AT.date().isoformat()})
    assert main.main([]) == 0
    page = (tmp_path / "missing-list.html").read_text(encoding="utf-8")
    assert "event grid not found" in page and "Próximamente" in page
    assert (tmp_path / ".commit-now").exists()


def quiet_state(at=AT, **extra):
    before = (at - timedelta(minutes=5)).isoformat(timespec="minutes")
    return {"events": {"2466": {**ATHLETIC.to_dict(), "first_seen": before, "baseline": False, "listed": True,
                                "areas": {}}},
            "last_check": before, "status_sent": at.date().isoformat(), **extra}


def test_union_first_run_welcomes_then_mails_new_matches(monkeypatch, tmp_path):
    union_shop(monkeypatch, [GENT])
    saved, sent = run(monkeypatch, tmp_path, quiet_state())
    assert sent == ["Union Ticketalert staat aan"]
    assert saved["union"]["products"]["9809"]["baseline"] is True
    assert saved["union"]["fixture"] == {"day": "2027-04-17", "kickoff": None}

    union_shop(monkeypatch, [GENT, ANTWERP])
    saved, sent = run(monkeypatch, tmp_path, {**quiet_state(), "union": saved["union"]})
    assert sent == ["Antwerp-alarm! Nieuw online bij Union: Union – Royal Antwerp FC"]
    assert saved["union"]["products"]["12001"]["baseline"] is False
    assert (tmp_path / ".commit-now").exists()


def test_both_clubs_in_one_mail(monkeypatch, tmp_path):
    union_shop(monkeypatch, [GENT])
    union = {"products": {}, "fixture": {"day": "2027-04-17", "kickoff": None},
             "fixture_checked": AT.isoformat(timespec="minutes")}
    state = {**quiet_state(), "union": union}
    del state["events"]["2466"]
    state["events"]["1"] = {"listed": False, "title": "x", "first_seen": state["last_check"]}
    saved, sent = run(monkeypatch, tmp_path, state)
    assert len(sent) == 1, sent
    assert sent[0].startswith("Málaga + Union: Nieuw online: Málaga CF – Athletic Club")
    assert "Nieuw online bij Union: Union – KAA Gent" in sent[0]


def test_union_mails_when_antwerp_is_rescheduled(monkeypatch, tmp_path):
    union_shop(monkeypatch, [GENT])
    union = {"products": {"9809": {"name": GENT.name, "category": GENT.category, "first_seen": "2026-12-05T13:30",
                                   "baseline": True, "listed": True}},
             "fixture": {"day": "2027-04-17", "kickoff": None}}
    saved, sent = run(monkeypatch, tmp_path, quiet_state(union=union))
    assert sent == []  # same day, no kick-off yet: nothing to say

    monkeypatch.setattr(main.un, "fixture", lambda http, today: Fixture(date(2027, 4, 18), "18:30"))
    saved, sent = run(monkeypatch, tmp_path, quiet_state(union={**saved["union"], "fixture_checked": None}))
    assert sent == ["Nieuw online bij Union: Antwerp op zondag 18 april 2027 om 18:30 uur"]
    assert saved["union"]["fixture"] == {"day": "2027-04-18", "kickoff": "18:30"}

    saved, sent = run(monkeypatch, tmp_path, quiet_state(union={**saved["union"], "fixture_checked": None}))
    assert sent == []  # once only


def test_a_union_failure_leaves_malaga_alone(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "check_union", REAL_CHECK_UNION)
    monkeypatch.setattr(main.un, "client", lambda: None)
    def down(http, known):
        raise ScrapeError("Union: HTTP 503")
    monkeypatch.setattr(main.un, "scrape", down)
    state = quiet_state(union={"products": {}, "failures": main.FAIL_ALERT_AFTER - 1})
    state["events"] = {"1": {"listed": False, "title": "x", "first_seen": state["last_check"]}}
    saved, sent = run(monkeypatch, tmp_path, state)
    assert sent == ["Storing Union Ticketalert", "Nieuw online: Málaga CF – Athletic Club · za 28 nov 16:15"]
    assert saved["union"]["failures"] == main.FAIL_ALERT_AFTER
    assert saved["failures"] == 0


def test_malaga_stops_after_its_weekend_and_union_goes_on(monkeypatch, tmp_path):
    at = datetime(2027, 3, 1, 10, 0, tzinfo=TZ)
    union_shop(monkeypatch, [GENT])
    state = quiet_state(at, union={"products": {}, "fixture_checked": at.isoformat(timespec="minutes")})
    saved, sent = run(monkeypatch, tmp_path, state, at=at, events=())
    assert len(sent) == 1 and sent[0].startswith("Málaga + Union: Málaga Ticketalert gestopt"), sent
    assert "Nieuw online bij Union: Union – KAA Gent" in sent[0]
    assert saved["finished"]

    at = datetime(2027, 4, 19, 10, 0, tzinfo=TZ)
    saved, sent = run(monkeypatch, tmp_path, {**saved, "last_check": (at - timedelta(minutes=5)).isoformat()}, at=at)
    assert sent == ["Union Ticketalert gestopt"]
    saved, sent = run(monkeypatch, tmp_path, saved, at=at + timedelta(minutes=5))
    assert sent == []
