"""What is out, what is missing and how far the reading is (planning.py, listing.summarize, reading.py):
release dates known only to the month or the year, half numbers, editions of every status, and what the
gaps and the wishlist would cost."""
from datetime import date

import pytest

import ophir_mangas
from conftest import ADMIN, AOT_DE, AOT_JA, FRIEREN_DE, FRIEREN_EN, SPY_DE, default_list, login, own, query


@pytest.fixture
def today(monkeypatch):
    """Sets the date the app thinks it is."""
    def set_today(value):
        for module in (ophir_mangas.listing, ophir_mangas.planning, ophir_mangas.reading):
            monkeypatch.setattr(module, "today_iso", lambda: value)
    return set_today


def add(client, number=None, release="", edition_id=SPY_DE, **fields):
    answer = client.post("/api/volumes", json={"edition_id": edition_id, "number": number, "release_date": release, **fields})
    assert answer.status_code == 201, answer.get_json()
    return answer.get_json()["id"]


def shown(client, months=6):
    """The calendar as {month: ids} and the ids of what came out lately."""
    data = client.get(f"/api/calendar?months={months}").get_json()
    return {month["month"]: [volume["id"] for volume in month["volumes"]] for month in data["months"]}, [volume["id"] for volume in data["recent"]]


# ---- The calendar -------------------------------------------------------------------------------

def test_the_calendar_is_in_order_and_reaches_as_far_as_asked(client, today):
    today("2026-12-15")
    client.put(f"/api/editions/{SPY_DE}/collecting")
    ids = {release: add(client, number, release) for number, release in enumerate(("2027-01-07", "2026-12-16", "2026-12-15", "2027-01", "2027-06-30", "2027-07-01", "2026-12"), 3)}
    months, recent = shown(client)
    assert months == {"2026-12": [ids["2026-12"], ids["2026-12-16"]], "2027-01": [ids["2027-01"], ids["2027-01-07"]], "2027-06": [ids["2027-06-30"]]}
    assert recent == [ids["2026-12-15"]], "out today"
    assert list(shown(client, 7)[0]) == ["2026-12", "2027-01", "2027-06", "2027-07"]
    assert shown(client, 0) == shown(client, 1) and list(shown(client, 1)[0]) == ["2026-12", "2027-01"]


@pytest.mark.parametrize("day, start, end", [("2026-01-31", "2025-12", "2026-07"), ("2026-12-01", "2026-11", "2027-06"), ("2024-02-29", "2024-01", "2024-08")])
def test_months_are_counted_over_the_turn_of_the_year(day, start, end):
    month_start = ophir_mangas.planning.month_start
    assert (month_start(date.fromisoformat(day), 1).isoformat()[:7], month_start(date.fromisoformat(day), -6).isoformat()[:7]) == (start, end)


def test_lately_means_the_last_45_days_and_not_owned(client, today):
    today("2026-12-31")
    client.put(f"/api/editions/{SPY_DE}/collecting")
    old, young, owned = add(client, 3, "2026-11-15"), add(client, 4, "2026-11-16"), add(client, 5, "2026-12-01")
    own(client, owned)
    own(login(ADMIN), young)
    assert shown(client) == ({}, [young]) and old


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="BUG OM-38: Bände mit bloßer Monatsangabe fehlen unter „Gerade erschienen“, wenn der Monat gerade vorbei ist")
def test_a_volume_known_to_the_month_came_out_lately(client, today):
    today("2026-12-15")
    client.put(f"/api/editions/{SPY_DE}/collecting")
    volume_id = add(client, 3, "2026-11")
    assert shown(client) == ({}, [volume_id])


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="BUG OM-38: Bände, von denen nur das laufende Jahr bekannt ist, stehen weder im Kalender noch unter „Ohne Termin“")
def test_a_volume_known_to_the_year_is_somewhere(client, today):
    today("2026-12-15")
    client.put(f"/api/editions/{SPY_DE}/collecting")
    before = client.get("/api/calendar").get_json()["undated"]
    volume_id = add(client, 3, "2026")
    data = client.get("/api/calendar").get_json()
    assert volume_id in [volume["id"] for month in data["months"] for volume in month["volumes"]] or data["undated"] == before + 1


def test_what_has_no_date_is_counted_once(client, today):
    today("2026-12-15")
    list_id = default_list(client)
    undated = add(client, 3)
    assert client.get("/api/calendar").get_json()["undated"] == 0, "nobody waits for it"
    client.post(f"/api/watchlists/{list_id}/volumes", json={"volume_id": undated})
    assert client.get("/api/calendar").get_json()["undated"] == 1
    client.post(f"/api/watchlists/{list_id}/editions", json={"edition_id": SPY_DE})
    expected = query(f"SELECT COUNT(*) n FROM volumes WHERE edition_id={SPY_DE} AND release_date=''")[0]["n"]
    assert client.get("/api/calendar").get_json()["undated"] == expected


def test_the_calendar_is_every_accounts_own(client, today):
    today("2099-01-15")
    client.put(f"/api/editions/{FRIEREN_DE}/collecting")
    assert shown(client)[0] == {"2099-02": [11]} and shown(login(ADMIN)) == ({}, [])


def test_a_wished_edition_is_in_the_calendar_like_a_collected_one(client, today):
    today("2099-01-15")
    client.post(f"/api/watchlists/{default_list(client)}/editions", json={"edition_id": FRIEREN_DE})
    assert shown(client)[0] == {"2099-02": [11]}


# ---- Gaps ---------------------------------------------------------------------------------------

def gaps_of(client, edition_id):
    found = [edition for edition in client.get("/api/gaps").get_json()["editions"] if edition["id"] == edition_id]
    return [gap["number_label"] for gap in found[0]["gaps"]] if found else []


@pytest.mark.parametrize("status, count, gaps", [("ongoing", None, ["1", "2.5", "3"]), ("ongoing", 9, ["1", "2.5", "3"]), ("completed", None, ["1", "2.5", "3"]),
                                                 ("completed", 5, ["1", "2.5", "3", "4", "5"]), ("completed", 2, ["1", "2.5", "3"]), ("cancelled", 5, ["1", "2.5", "3"])])
def test_gaps_reach_as_far_as_the_edition_is_out(client, today, status, count, gaps):
    """Out are 1, 2, 2.5 and 3 (4 is announced); only a completed edition says how many there are."""
    today("2026-12-15")
    add(client, 2.5, "2026-01-01")
    add(client, 3, "2026-02-01")
    add(client, 4, "2027-02-01")
    own(client, 13)
    client.patch(f"/api/editions/{SPY_DE}", json={"status": status, "volume_count": count})
    client.put(f"/api/editions/{SPY_DE}/collecting")
    assert gaps_of(client, SPY_DE) == gaps


def test_a_gap_closes_with_any_variant_and_opens_again(client):
    client.put(f"/api/editions/{AOT_DE}/collecting")
    limited = own(client, 6)
    assert "5" not in gaps_of(client, AOT_DE)
    client.delete(f"/api/collection/{limited['id']}")
    assert "5" in gaps_of(client, AOT_DE)
    own(login(ADMIN), 5)
    assert "5" in gaps_of(client, AOT_DE), "another account's copy closes nothing"


def test_the_edition_with_the_most_gaps_comes_first(client):
    own(client, 12)
    for edition_id in (SPY_DE, FRIEREN_DE, AOT_DE):
        client.put(f"/api/editions/{edition_id}/collecting")
    assert [(edition["id"], edition["gap_count"]) for edition in client.get("/api/gaps").get_json()["editions"]] == [(AOT_DE, 34), (FRIEREN_DE, 3), (SPY_DE, 1)]


def test_the_gaps_cost_what_is_priced_in_euros(client):
    client.put(f"/api/editions/{AOT_JA}/collecting")
    client.put(f"/api/editions/{FRIEREN_EN}/collecting")
    stats = client.get("/api/gaps").get_json()["stats"]
    assert (stats["gaps"], stats["estimate"]) == (35, 0), "yen and dollars are no euros"
    client.put(f"/api/editions/{SPY_DE}/collecting")
    client.patch("/api/volumes/12", json={"list_price": 9, "currency": "EUR"})
    client.patch("/api/volumes/13", json={"list_price": 8.5, "currency": "EUR"})
    assert client.get("/api/gaps").get_json()["stats"]["estimate"] == 17.5


def test_an_edition_is_complete_with_its_last_volume(client):
    client.patch(f"/api/editions/{SPY_DE}", json={"status": "completed", "volume_count": 2})
    complete = lambda: SPY_DE in [edition["id"] for edition in client.get("/api/editions?mode=complete").get_json()["editions"]]
    own(client, 12)
    assert not complete()
    own(client, 13)
    assert complete(), "the guide without a number is not needed"
    client.patch(f"/api/editions/{SPY_DE}", json={"status": "ongoing"})
    assert not complete(), "there may be more to come"


def test_gaps_are_for_what_the_account_collects(client):
    """Whoever has the third volume only does not want to read that two are missing."""
    own(client, 3)
    edition = client.get(f"/api/editions/{AOT_DE}").get_json()
    assert (edition["gaps"], edition["gap_count"]) == ([], 0) and client.get("/api/gaps").get_json()["editions"] == []
    client.put(f"/api/editions/{AOT_DE}/collecting")
    assert client.get(f"/api/editions/{AOT_DE}").get_json()["gap_count"] == 33
    editions = client.get("/api/gaps").get_json()["editions"]
    assert [item["id"] for item in editions] == [AOT_DE]
    offered = {gap["number_label"]: gap["volume"] and gap["volume"]["id"] for gap in editions[0]["gaps"]}
    assert (offered["4"], offered["5"], offered["6"]) == (4, 5, None), "the plain volume 5, not its limited edition; 6 is not in the catalogue"


def test_an_edition_shows_its_volumes_in_order_and_the_first_plain_one_as_its_picture(client):
    """The limited edition of a volume comes after the volume, whatever they are called."""
    client.patch("/api/volumes/12", json={"title": "Operation Strix"})
    early = add(client, 1, variant="Aktionsausgabe")
    guide = add(client, title="Artbook")
    assert [item["id"] for item in client.get(f"/api/editions/{SPY_DE}").get_json()["volumes"]] == [12, early, 13, guide, 14]
    query("UPDATE volumes SET image_url='https://shop.example/bild.png' WHERE id IN (?,13)", (early,))
    assert client.get(f"/api/editions/{SPY_DE}").get_json()["cover"]["id"] == 13


# ---- What the copies are worth ------------------------------------------------------------------

@pytest.mark.parametrize("volume_id, paid, market, worth", [
    (12, None, None, 7), (12, 5, None, 5), (12, 5, 20, 20), (12, None, 20, 20), (12, 0, None, 0), (12, 5, 0, 0),
    (7, None, None, 0), (7, 4, None, 4),   # a list price in yen says nothing in euros
])
def test_a_copy_is_worth_its_market_value_else_what_it_cost_else_the_list_price(client, volume_id, paid, market, worth):
    own(client, volume_id, quantity=2, purchase_price=paid)
    if market is not None:
        client.post(f"/api/volumes/{volume_id}/prices", json={"amount": market})
    stats = client.get("/api/collection").get_json()["stats"]
    assert (stats["value"], stats["spent"]) == (2 * worth, 2 * (paid or 0))


# ---- What the wishes would cost -----------------------------------------------------------------

def test_a_wish_costs_its_market_value_else_the_target_else_the_list_price(client):
    list_id = default_list(client)
    for volume_id, target in ((8, None), (9, 5), (10, 5), (1, 1)):
        client.post(f"/api/watchlists/{list_id}/volumes", json={"volume_id": volume_id, "target_price": target})
    client.patch("/api/volumes/8", json={"list_price": 7, "currency": "EUR"})
    client.post("/api/volumes/10/prices", json={"amount": 20})
    own(client, 1)
    stats = client.get(f"/api/watchlists/{list_id}/entries").get_json()["list_stats"]
    assert (stats["estimate"], stats["owned"], stats["volumes"]) == (32, 1, 4), "7 + 5 + 20, and nothing for the one that is there already"


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="BUG OM-39: die Schätzung der Wunschliste zählt Yen und Dollar als Euro, 429 Yen werden zu 429 Euro")
def test_a_list_price_in_yen_is_not_counted_as_euros(client):
    list_id = default_list(client)
    client.post(f"/api/watchlists/{list_id}/volumes", json={"volume_id": 7})
    assert query("SELECT list_price, currency FROM volumes WHERE id=7") == [{"list_price": 429, "currency": "JPY"}]
    assert client.get(f"/api/watchlists/{list_id}/entries").get_json()["list_stats"]["estimate"] < 100


@pytest.mark.parametrize("market, reached", [(4.99, 1), (5, 1), (5.01, 0)])
def test_a_wish_is_reached_at_its_target(client, market, reached):
    list_id = default_list(client)
    client.post(f"/api/watchlists/{list_id}/volumes", json={"volume_id": 9, "target_price": 5})
    client.post("/api/volumes/9/prices", json={"amount": market})
    assert client.get(f"/api/watchlists/{list_id}/entries").get_json()["list_stats"]["target_reached"] == reached


def test_a_wish_taken_off_one_list_stays_on_the_other(client):
    lists = default_list(client), client.post("/api/watchlists", json={"name": "Geburtstag"}).get_json()["id"]
    for kind, field in (("volumes", "volume_id"), ("editions", "edition_id")):
        for list_id in lists:
            client.post(f"/api/watchlists/{list_id}/{kind}", json={field: 5})
        assert client.delete(f"/api/watchlists/{lists[0]}/{kind}/5").status_code == 200
        assert query(f"SELECT list_id FROM watchlist_entries WHERE {field}=5") == [{"list_id": lists[1]}]


# ---- Reading ------------------------------------------------------------------------------------

def status_of(client, series_id):
    return next((item["status"] for item in client.get("/api/reading").get_json()["series"] if item["series_id"] == series_id), None)


@pytest.mark.parametrize("before, after", [("", "reading"), ("planned", "reading"), ("reading", "reading"), ("paused", "paused"), ("dropped", "dropped"), ("finished", "finished")])
def test_a_read_volume_changes_only_a_series_not_begun_yet(client, before, after):
    client.put("/api/series/2/reading", json={"status": before})
    assert client.put("/api/volumes/8/read").get_json()["reading_status"] == after
    assert status_of(client, 2) == after


def test_reading_is_finished_with_every_number_of_a_completed_edition(client):
    client.patch(f"/api/editions/{SPY_DE}", json={"status": "completed", "volume_count": 3})
    third = add(client, 3)
    client.put("/api/volumes/12/read")
    client.put(f"/api/volumes/{third}/read")
    assert status_of(client, 3) == "reading", "2 is missing"
    assert client.post(f"/api/editions/{SPY_DE}/read", json={"through": 3}).get_json()["reading_status"] == "finished"


def test_a_series_still_coming_out_is_not_finished_with_the_last_volume_so_far(client):
    client.patch(f"/api/editions/{SPY_DE}", json={"volume_count": 2})
    assert client.post(f"/api/editions/{SPY_DE}/read", json={"through": 2}).get_json()["reading_status"] == "reading"


def test_a_status_can_be_taken_back(client):
    client.put("/api/series/2/reading", json={"status": "dropped"})
    client.put("/api/series/3/reading", json={"status": "planned"})
    client.put("/api/series/2/reading", json={"status": ""})
    assert query("SELECT series_id FROM series_reading") == [{"series_id": 3}]


def test_what_was_read_is_marked_for_its_account_only(client):
    """In the lists as in the pile of unread volumes, which holds only what is there to be read."""
    own(client, 8)
    login(ADMIN).put("/api/volumes/8/read")
    edition = lambda: next(item for item in client.get("/api/editions").get_json()["editions"] if item["id"] == FRIEREN_DE)
    assert (edition()["read"], edition()["unread_owned"]) == (0, 1)
    client.put("/api/volumes/8/read")
    assert (edition()["read"], edition()["unread_owned"]) == (1, 0)


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="BUG OM-40: ein Zwischenband (2.5) zählt als Band 2, die Reihe gilt als fertig gelesen, obwohl Band 2 fehlt")
def test_a_half_number_does_not_stand_in_for_the_whole_one(client):
    client.patch(f"/api/editions/{SPY_DE}", json={"status": "completed", "volume_count": 3})
    for volume_id in (12, add(client, 2.5), add(client, 3)):
        client.put(f"/api/volumes/{volume_id}/read")
    assert status_of(client, 3) == "reading"


@pytest.mark.parametrize("through, read", [(0, []), (2, [1, 2]), ("2,5", [1, 2, 3]), (4, [1, 2, 3, 4, 7]), (99, [1, 2, 3, 4, 5, 7])])
def test_read_through_marks_up_to_the_number_and_clears_the_rest(client, through, read):
    """Volumes 1, 2, 2.5, 3 and 5, the 3 also as a variant, and a guide without a number."""
    order = [12, 13, add(client, 2.5), add(client, 3), add(client, 5), 14, add(client, 3, variant="Limited Edition")]
    client.put("/api/volumes/14/read")
    client.put(f"/api/volumes/{order[4]}/read")
    assert client.post(f"/api/editions/{SPY_DE}/read", json={"through": through}).status_code == 200
    marked = {row["volume_id"] for row in query("SELECT volume_id FROM volume_reads")}
    assert marked == {order[position - 1] for position in read} | {14}, "the guide keeps its mark"


def test_the_day_a_volume_was_read_stays_and_through_needs_a_number(client):
    for volume_id, day in ((12, "2020-01-01"), (13, "2020-02-02")):
        client.put(f"/api/volumes/{volume_id}/read", json={"read_at": day})
    client.post(f"/api/editions/{SPY_DE}/read", json={"through": 2})
    client.put("/api/volumes/12/read")
    assert [row["read_at"] for row in query("SELECT read_at FROM volume_reads ORDER BY volume_id")] == ["2020-01-01", "2020-02-02"]
    for through in ("alle", None, ""):
        assert client.post(f"/api/editions/{SPY_DE}/read", json={"through": through}).status_code == 400
    assert len(query("SELECT * FROM volume_reads")) == 2


# ---- The quick search ---------------------------------------------------------------------------

@pytest.mark.parametrize("typed, found", [("", 0), ("f", 0), (" f ", 0), ("fr", 2)])
def test_the_quick_search_begins_with_the_second_letter(client, typed, found):
    assert len(client.get("/api/search", query_string={"q": typed}).get_json()["editions"]) == found


@pytest.mark.parametrize("typed, volumes", [("9783551799012", [1]), ("9783551799099", []), ("Titan 34", [])])
def test_a_number_is_never_taken_for_a_typo_of_another(client, typed, volumes):
    assert [item["id"] for item in client.get("/api/volumes", query_string={"q": typed}).get_json()["volumes"]] == volumes


@pytest.mark.parametrize("typed", ["[", "Titan [5", "*", "a{2,1}", "\\", "(?P<x", "Titan (5"])
def test_what_is_no_regular_expression_is_searched_as_typed(client, typed):
    for path in ("/api/volumes", "/api/editions", "/api/search"):
        assert client.get(path, query_string={"q": typed + " "}).status_code == 200



@pytest.mark.xfail(strict=True, raises=AssertionError, reason="BUG OM-41: eine Bandnummer in der Schnellsuche gilt als Ende einer ISBN, statt „Frieren 2“ kommen fremde Bände")
def test_a_title_with_a_number_finds_that_volume(client):
    client.patch("/api/volumes/12", json={"isbn": "9783551799012", "force": True})
    query("UPDATE volumes SET isbn='9780000000002' WHERE id=12")
    found = [volume["id"] for volume in client.get("/api/search?q=Frieren 2").get_json()["volumes"]]
    assert found and found[0] == 9 and 12 not in found


@pytest.mark.parametrize("typed", ["9783551799050", "978-3-551-79905-0", "3-551-79905-9", "ISBN 978-3-551-79905-0", pytest.param("3551799059", marks=pytest.mark.xfail(
    strict=True, raises=AssertionError, reason="BUG OM-42: eine zehnstellige ISBN findet nichts, weil ihre Prüfziffer eine andere ist"))])
def test_a_whole_isbn_finds_its_volume_only(client, typed):
    query("UPDATE volumes SET isbn='9783551799050' WHERE id=5")
    assert [volume["id"] for volume in client.get("/api/search", query_string={"q": typed}).get_json()["volumes"]] == [5]
