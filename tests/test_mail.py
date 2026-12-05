from datetime import date, datetime

from malaga import mail as m
from malaga import union as u
from malaga.config import TZ
from malaga.main import status_due
from malaga.scrape import Area, Event
from malaga.track import pattern, season_rows, update, upcoming_fixtures

BETIS = Event("2400", "MÁLAGA CF - REAL BETIS", "LAROSALEDA", "21/2/2027 21:00",
              datetime(2027, 2, 21, 21, 0, tzinfo=TZ), "https://entradas.malagacf.com/en/betis", "Purchase tickets",
              [Area("FONDO ALTO", "AVAILABLE", 60.0), Area("TRIBUNA", "SOLD OUT", 90.0)])
NOW = datetime(2027, 2, 8, 10, 5, tzinfo=TZ)


def parts(state):
    return season_rows(state), pattern(state), upcoming_fixtures(state, NOW.date())


def test_target_mail():
    state = {}
    update(state, [BETIS], NOW)
    mail = m.new_events_mail([BETIS], [], *parts(state))
    assert mail.subject.startswith("Betis-kaarten online")
    assert "1 van 2 vakken beschikbaar · vanaf €60,00" in mail.text
    assert 'href="https://entradas.malagacf.com/en/betis"' in mail.html


def test_without_smtp_only_owner_gets_it(monkeypatch):
    for var in ("SMTP_USER", "SMTP_PASSWORD"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("STATUS_TO", "me@example.org")
    sent = {}
    monkeypatch.setattr(m, "_send_resend", lambda mail, to: sent.update(mail=mail, to=to))
    m.send(m.Mail("x").add("<p>hi</p>", "hi"), ["me@example.org", "friend@example.org"])
    assert sent["to"] == ["me@example.org"]
    assert "friend@example.org" in sent["mail"].text


def test_status_due():
    monday_8 = datetime(2026, 11, 2, 8, 0, tzinfo=TZ)
    monday_9 = datetime(2026, 11, 2, 9, 5, tzinfo=TZ)
    tuesday = datetime(2026, 11, 3, 7, 0, tzinfo=TZ)
    assert not status_due({"status_sent": "2026-10-26"}, monday_8)
    assert status_due({"status_sent": "2026-10-26"}, monday_9)
    assert status_due({"status_sent": "2026-10-26"}, tuesday)  # Monday's run was missed
    assert not status_due({"status_sent": "2026-11-02"}, tuesday)


FORWARD_WORDS = ("staat aan", "nieuw online", "betis", "wachtrij", "gestopt")  # the Outlook forwarding rule


def forwarded(subject: str) -> bool:
    return any(w in subject.lower() for w in FORWARD_WORDS)


def test_forwarding_rule_subjects():
    state = {}
    update(state, [BETIS], NOW)
    athletic = Event("2320", "MÁLAGA CF - ATHLETIC CLUB", "LAROSALEDA", "29/11/2026 18:30",
                     datetime(2026, 11, 29, 18, 30, tzinfo=TZ), "https://x", "Purchase tickets", None)
    for mail in (m.welcome_mail([BETIS], *parts(state)), m.new_events_mail([athletic], [], *parts(state)),
                 m.new_events_mail([BETIS], [], *parts(state)), m.new_events_mail([], [(BETIS, ["x"])], *parts(state)),
                 m.queue_mail(), m.finished_mail(*parts(state))):
        assert forwarded(mail.subject), mail.subject
    coverage = {"since": "2027-02-01T09:00+01:00", "checks": 2000, "longest_gap": 12}
    union = {"products": {"9809": {"name": "RUSG - KAA Gent", "category": "Home Matches", "first_seen": NOW.isoformat(),
                                   "baseline": False, "listed": True}}}
    for mail in (m.status_mail(parts(state), (union, None, None), 0, None, coverage), m.failure_mail(6, "x"),
                 m.recovered_mail(6), m.failure_mail(6, "x", "Union"), m.recovered_mail(6, "Union"),
                 m.gap_mail(datetime(2027, 2, 8, 1, 0, tzinfo=TZ), NOW)):
        assert not forwarded(mail.subject), mail.subject


GENT = u.Product("9809", "RUSG - KAA Gent", "Home Matches", 0, False)
ANTWERP = u.Product("12001", "RUSG - Royal Antwerp FC", "Home Matches", 0, True)
FIXTURE = u.Fixture(date(2027, 4, 17), None)


def test_union_mails():
    welcome = m.union_welcome_mail({"products": {"9809": {"listed": True}}}, FIXTURE)
    plain = m.union_new_mail([GENT], [], FIXTURE)
    alarm = m.union_new_mail([GENT, ANTWERP], [], FIXTURE)
    public = m.union_new_mail([], [ANTWERP], u.Fixture(date(2027, 4, 17), "18:30"))
    for mail in (welcome, plain, alarm, public, m.union_finished_mail({}, FIXTURE)):
        assert forwarded(mail.subject), mail.subject
        assert "UNION SG" in mail.html and "ticketing.rusg.brussels" in mail.text
    assert plain.subject == "Nieuw online bij Union: Union – KAA Gent"
    assert alarm.subject == "Antwerp-alarm! Nieuw online bij Union: Union – Royal Antwerp FC (+1)"
    assert public.subject == "Antwerp-alarm! Nieuw online bij Union: Union – Royal Antwerp FC nu zichtbaar voor iedereen"
    assert "zaterdag 17 april 2027. De aftrap is nog niet bekend." in plain.text
    assert "zaterdag 17 april 2027 om 18:30 uur" in public.text
    assert 'href="https://rusg.brussels/en/membership-union-faq"' in plain.html
    assert "entradas.malagacf.com" not in plain.text


def test_union_fixture_mails():
    moved = m.union_fixture_mail(FIXTURE, u.Fixture(date(2027, 4, 18), None))
    kickoff = m.union_fixture_mail(FIXTURE, u.Fixture(date(2027, 4, 17), "20:45"))
    for mail in (moved, kickoff):
        assert forwarded(mail.subject), mail.subject
    assert moved.subject == "Nieuw online bij Union: Antwerp op zondag 18 april 2027"
    assert "Union – Antwerp verplaatst naar zondag 18 april 2027" in moved.text
    assert "Eerst stond de wedstrijd op zaterdag 17 april 2027. De aftrap is nog niet bekend." in moved.text
    assert kickoff.subject == "Nieuw online bij Union: Antwerp op zaterdag 17 april 2027 om 20:45 uur"
    assert "De aftrap is bekend." in kickoff.text


def test_combined_mail():
    state = {}
    update(state, [BETIS], NOW)
    malaga = m.new_events_mail([BETIS], [], *parts(state))
    both = m.combine([malaga, None, m.union_new_mail([GENT], [], FIXTURE)])
    assert both.subject.startswith("Málaga + Union: Betis-kaarten online")
    assert "MÁLAGA + UNION" in both.html
    assert "entradas.malagacf.com" in both.text and "ticketing.rusg.brussels" in both.text
    assert m.combine([malaga, None]) is malaga
    assert m.combine([None]) is None
