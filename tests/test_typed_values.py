"""What people type into the money, date and number fields (prices.parse_amount, catalog.normalize_date
and its neighbours) and the fields it ends up in: the usual spellings give the value that was meant,
everything else is a message. A number read wrongly is never noticed, it just stands in the collection."""
import pytest

from conftest import AOT_DE, AOT_JA, SPY_DE, default_list, query
from ophir_mangas.catalog import FieldError, normalize_date, parse_volume_number
from ophir_mangas.prices import PRICE_LIMIT, parse_amount

VOLUME = 5
EURO_FIELDS = {
    "market value": (lambda client, amount: client.post(f"/api/volumes/{VOLUME}/prices", json={"amount": amount}), "SELECT amount v FROM price_observations"),
    "purchase price": (lambda client, amount: client.post("/api/collection", json={"volume_id": VOLUME, "purchase_price": amount}),
                       "SELECT purchase_price v FROM collection_entries"),
    "preorder price": (lambda client, amount: client.post("/api/preorders", json={"volume_id": VOLUME, "price": amount}), "SELECT price v FROM preorders"),
    "target price": (lambda client, amount: client.post(f"/api/watchlists/{default_list(client)}/volumes", json={"volume_id": VOLUME, "target_price": amount}),
                     "SELECT target_price v FROM watchlist_entries"),
}


@pytest.fixture(params=EURO_FIELDS)
def euro_field(request, client):
    """One of the fields that hold euros: type(amount) sends it, stored() is what the database has."""
    send, stored = EURO_FIELDS[request.param]

    class Field:
        type = staticmethod(lambda amount: send(client, amount))
        stored = staticmethod(lambda: [row["v"] for row in query(stored)])
    return Field


# ---- money ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("typed, amount", [
    ("7,50", 7.5), ("7.50", 7.5), ("7,5", 7.5), ("7", 7), (7.5, 7.5), (7, 7), ("0", 0), (0, 0),
    ("1.299,00", 1299), ("1,299.00", 1299), ("1.299", 1299), ("1,299", 1299), ("1 299,00", 1299), ("1\u00a0299,00 €", 1299),
    ("19.800", 19800), ("1.000.000", 1_000_000), ("12.345,67", 12345.67), ("12,345.67", 12345.67),
    ("7,50 €", 7.5), ("€7.50", 7.5), ("EUR 7,50", 7.5), ("7,50 eur", 7.5), ("  45,5  ", 45.5),
    ("9,9999", 10), (0.1 + 0.2, 0.3),                     # cents, not float dust
])
def test_amounts_are_read_as_they_are_written_here_and_elsewhere(typed, amount):
    assert parse_amount(typed) == (amount, None)


@pytest.mark.parametrize("typed", ["teuer", "12,34,56", "1.2.3", "12-15", "ca. 50", "--5", "€", True, [1], {"a": 1}, float("nan"), float("inf"), "nan", "inf"])
def test_what_is_no_number_is_said_so(typed):
    assert parse_amount(typed, "Kaufpreis") == (None, "Kaufpreis ist keine Zahl.")


@pytest.mark.parametrize("typed", [-1, "-5", "-1.299,00", "1.000.000,01", PRICE_LIMIT + 1, "1e9"])
def test_amounts_outside_of_the_range_are_refused(typed):
    amount, error = parse_amount(typed, "Kaufpreis")
    assert amount is None and "außerhalb" in error


def test_an_empty_amount_is_no_amount_and_not_zero(client):
    assert parse_amount("") == (None, None) and parse_amount(None) == (None, None)
    assert parse_amount("", "Marktwert", allow_none=False) == (None, "Marktwert fehlt.")
    entry = client.post("/api/collection", json={"volume_id": VOLUME, "purchase_price": "6,95"}).get_json()
    assert client.patch(f"/api/collection/{entry['id']}", json={"purchase_price": 0}).get_json()["purchase_price"] == 0, "a present"
    assert client.patch(f"/api/collection/{entry['id']}", json={"purchase_price": ""}).get_json()["purchase_price"] is None, "not known"


def test_every_money_field_reads_the_same_spellings(euro_field):
    assert euro_field.type("1.299,90 €").status_code in (200, 201)
    assert euro_field.stored() == [1299.9]


def test_a_wrong_amount_leaves_nothing_behind(euro_field):
    for typed in ("teuer", "-3", "2.000.000"):
        assert euro_field.type(typed).status_code == 400, typed
    assert euro_field.stored() == []


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="BUG OM-19: ¥ und $ werden still gestrichen, Yen und Dollar stehen danach als ebenso viele Euro da")
def test_an_amount_in_another_currency_is_not_taken_for_euros(euro_field):
    taken = [typed for typed in ("¥528", "528 JPY", "$9.99", "£45") if euro_field.type(typed).status_code != 400]
    assert (taken, euro_field.stored()) == ([], [])


def test_the_list_price_may_carry_its_currency(client):
    for path, price, currency, stored in ((f"/api/editions/{AOT_JA}", "¥528", "jpy", (528, "JPY")), (f"/api/volumes/{VOLUME}", "$9.99", "USD", (9.99, "USD")),
                                          (f"/api/volumes/{VOLUME}", "", "", (None, "EUR"))):
        saved = client.patch(path, json={"list_price": price, "currency": currency}).get_json()
        assert (saved["list_price"], saved["currency"]) == stored
    assert client.patch(f"/api/volumes/{VOLUME}", json={"list_price": 7, "currency": "Euro"}).status_code == 400
    assert query(f"SELECT list_price, currency FROM volumes WHERE id={VOLUME}") == [{"list_price": None, "currency": "EUR"}]


# ---- dates ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("typed, date", [
    ("2025-3-5", "2025-03-05"), ("2025.03.14", "2025-03-14"), ("5.3.2025", "2025-03-05"), ("3.2025", "2025-03"), ("2025年", "2025"), ("2025年3月14日", "2025-03-14"),
    ("Sept. 2025", "2025-09"), ("MÄRZ 2025", "2025-03"), ("dezember 2025", "2025-12"), ("4. Februar 2025", "2025-02-04"), ("29.02.2024", "2024-02-29"),
    (2025, "2025"), ("  2025-03 ", "2025-03"), (None, ""),
])
def test_spellings_of_dates(typed, date):
    assert normalize_date(typed) == (date, None)


@pytest.mark.parametrize("typed", ["31.02.2025", "29.02.2025", "2025-13", "13/2025", "14/03/2025", "14.03.25", "1899", "2201", "0000", "bald",
                                   "Ende 2025", "Q3 2025", "2025-03-14T10:00", "2025-03-14 bis 2025-04-01"])
def test_what_is_no_date_is_said_so(typed):
    date, error = normalize_date(typed, "Kaufdatum")
    assert date is None and error.startswith(f"Kaufdatum „{typed}“ ist kein Datum")


def test_a_wrong_date_changes_nothing_of_the_row(client):
    entry = client.post("/api/collection", json={"volume_id": VOLUME, "shop": "Thalia", "purchased_at": "2025-03"}).get_json()
    refused = client.patch(f"/api/collection/{entry['id']}", json={"shop": "Hugendubel", "purchased_at": "31.02.2025"})
    assert refused.status_code == 400 and "31.02.2025" in refused.get_json()["error"]
    assert query("SELECT shop, purchased_at FROM collection_entries") == [{"shop": "Thalia", "purchased_at": "2025-03"}]


# ---- volume numbers, counts ----------------------------------------------------------------------

@pytest.mark.parametrize("typed, number", [("0", 0), (0, 0), ("Band 5,5", 5.5), ("bd. 07", 7), ("Nr. 12", 12), ("#3", 3), ("10.25", 10.25), (5.5, 5.5), ("９", 9),
                                           ("9999", 9999), ("  ", None), (None, None)])
def test_spellings_of_volume_numbers(typed, number):
    assert parse_volume_number(typed) == number


@pytest.mark.parametrize("typed", ["1-3", "fünf", "Band", "-1", -1, "12345", 10000, "5.555", "5 von 34", True, float("nan"), float("inf")])
def test_what_is_no_volume_number_is_refused(typed):
    with pytest.raises(FieldError):
        parse_volume_number(typed)


@pytest.mark.parametrize("path, key, low, high", [(f"/api/volumes/{VOLUME}", "pages", 1, 9999), (f"/api/editions/{AOT_DE}", "volume_count", 1, 9999),
                                                  ("/api/series/1", "original_volumes", 1, 9999), ("/api/series/1", "start_year", 1900, 2200)])
def test_whole_numbers_within_their_range(client, path, key, low, high):
    for typed, stored in ((str(low), low), (f" {high} ", high), (high - 1, high - 1)):
        assert client.patch(path, json={key: typed}).get_json()[key] == stored
    for typed in (low - 1, high + 1, "192 Seiten", "12.5", "-5", True):
        refused = client.patch(path, json={key: typed})
        assert refused.status_code == 400 and f"von {low} bis {high}" in refused.get_json()["error"], typed
        assert client.get(path).get_json()[key] == high - 1, "the value before stays"
    assert client.patch(path, json={key: ""}).get_json()[key] is None


def test_volume_zero_is_a_number_like_any_other(client):
    """Prologue volumes are numbered 0."""
    volume = client.post("/api/volumes", json={"edition_id": SPY_DE, "number": 0}).get_json()
    assert (volume["number"], volume["number_label"], volume["next_id"]) == (0, "0", 12)


@pytest.mark.parametrize("last, status", [(200, 201), (201, 400)])
def test_a_run_has_two_hundred_volumes_at_most(client, last, status):
    assert client.post(f"/api/editions/{SPY_DE}/volumes", json={"from": 1, "to": last}).status_code == status
    assert query(f"SELECT COUNT(*) n FROM volumes WHERE edition_id={SPY_DE}")[0]["n"] == (201 if status == 201 else 3), "all of them or none, next to the guide"


@pytest.mark.parametrize("edition_id, typed, price, currency", [
    (AOT_JA, {}, 429, "JPY"), (AOT_JA, {"list_price": 500}, 500, "JPY"), (AOT_JA, {"list_price": 5, "currency": "EUR"}, 5, "EUR"),
    (AOT_JA, {"currency": "EUR"}, None, "EUR"), (AOT_DE, {"currency": "JPY"}, None, "JPY"),
])
def test_a_new_volume_takes_the_editions_price_only_together_with_its_currency(client, edition_id, typed, price, currency):
    volume = client.post("/api/volumes", json={"edition_id": edition_id, "number": 30, **typed}).get_json()
    assert (volume["list_price"], volume["currency"]) == (price, currency)


@pytest.mark.parametrize("typed, prices", [("0", [0]), ("12,50", [12.5]), ("", []), (None, [])])
def test_a_market_value_given_with_a_new_volume(client, typed, prices):
    client.post("/api/volumes", json={"edition_id": SPY_DE, "number": 9, "market_value": typed})
    assert [row["amount"] for row in query("SELECT amount FROM price_observations")] == prices


def test_a_field_that_is_refused_stops_the_whole_save(client):
    before = query("SELECT * FROM volumes ORDER BY id"), query("SELECT * FROM editions ORDER BY id"), query("SELECT * FROM series ORDER BY id")
    for path, payload in ((f"/api/volumes/{VOLUME}", {"title": "Neu", "isbn": "123"}), (f"/api/volumes/{VOLUME}", {"title": "Neu", "source_url": "javascript:alert(1)"}),
                          (f"/api/editions/{SPY_DE}", {"publisher": "Neu", "language": "Deutsch"}), (f"/api/editions/{SPY_DE}", {"publisher": "Neu", "status": "tot"}),
                          ("/api/series/1", {"authors": "Neu", "title": " "}), ("/api/series/1", {"title": "x" * 301})):
        assert client.patch(path, json=payload).status_code == 400, payload
    assert (query("SELECT * FROM volumes ORDER BY id"), query("SELECT * FROM editions ORDER BY id"), query("SELECT * FROM series ORDER BY id")) == before
