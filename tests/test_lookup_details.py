"""What the free services write about a volume and what is made of it (lookup.py): the catalogue records
of the DNB in their variety, half-empty answers, the order of the sources, and where in the catalogue a
proposal belongs. A wrong match would hang a volume on somebody else's edition."""
import json

import pytest

from conftest import AOT, AOT_DE, AOT_JA, FRIEREN, FRIEREN_DE, FRIEREN_EN, SPY, SPY_DE, ophir_mangas, own, query
from local_web import local_web
from ophir_mangas.fetch import FetchError
from ophir_mangas.lookup import ANILIST_URL, DNB_URL, GOOGLE_URL, OPENLIBRARY_URL, language_code, parse_date, volume_label

ISBN = "9783551799067"      # Attack on Titan 6, not in the sample catalogue
OTHER = "9783551799050"


def marc(*fields, control=""):
    """A DNB answer with one record: fields as ("245", {"a": "Titan", "n": "6"}) or with a third entry for ind2."""
    data = "".join(f'<datafield tag="{tag}" ind1=" " ind2="{rest[0] if rest else " "}">'
                   + "".join(f'<subfield code="{code}">{text}</subfield>' for code, texts in codes.items() for text in ([texts] if isinstance(texts, str) else texts))
                   + "</datafield>" for tag, codes, *rest in fields)
    return (f'<?xml version="1.0" encoding="UTF-8"?><searchRetrieveResponse xmlns="http://www.loc.gov/zing/srw/"><records><record><recordData>'
            f'<record xmlns="http://www.loc.gov/MARC21/slim">{control}{data}</record></recordData></record></records></searchRetrieveResponse>').encode()


@pytest.fixture
def lookup(client, fake_fetch):
    """lookup(dnb=..., google=..., openlibrary=...) -> the answer's JSON, which has to be a 200."""
    def lookup(isbn=ISBN, dnb=None, google=None, openlibrary=None):
        for url, answer in ((DNB_URL, dnb), (GOOGLE_URL, google), (OPENLIBRARY_URL, openlibrary)):
            if answer is not None:
                answer = answer if isinstance(answer, (bytes, Exception)) else json.dumps(answer).encode()
                fake_fetch.pages[url.format(isbn=isbn)] = answer if isinstance(answer, Exception) else ("text/plain", answer)
        response = client.get(f"/api/lookup/isbn/{isbn}")
        assert response.status_code == 200, response.get_data(as_text=True)[:300]
        return response.get_json()
    return lookup


def google(**info):
    return {"items": [{"volumeInfo": info}]}


# ---- records of the DNB --------------------------------------------------------------------------

@pytest.mark.parametrize("fields, series, number, title", [
    ([("245", {"a": "Attack on Titan", "n": "6"})], "Attack on Titan", "6", None),
    ([("245", {"a": "Attack on Titan", "n": "Band 6", "p": "Der Fall"})], "Attack on Titan", "6", "Der Fall"),
    ([("245", {"a": "Attack on Titan 6"})], "Attack on Titan", "6", None),
    ([("245", {"a": "Der Fall"}), ("490", {"a": "Attack on Titan", "v": "Band 6"})], "Attack on Titan", "6", "Der Fall"),
    ([("245", {"a": "Der Fall"}), ("800", {"a": "Isayama, Hajime", "t": "Attack on Titan", "v": "6"})], "Attack on Titan", "6", "Der Fall"),
    ([("245", {"a": "Der Fall"}), ("490", {"a": "Carlsen Manga!"}), ("830", {"a": "Attack on Titan ;", "v": "6"})], "Attack on Titan", "6", "Der Fall"),
    ([("245", {"a": "Attack on Titan :", "b": "Inside /"})], "Attack on Titan", None, "Inside"),
    ([("245", {"a": "\u0098Die\u009c Braut des Magiers", "n": "3."})], "Die Braut des Magiers", "3", None),
])
def test_series_number_and_title_from_a_record(lookup, fields, series, number, title):
    result = lookup(dnb=marc(*fields))
    assert (result["series"]["title"], result["volume"].get("number"), result["volume"].get("title")) == (series, number, title)


@pytest.mark.parametrize("fields, control, date", [
    ([("264", {"c": "[2015]"}, "1")], "", "2015"), ([("260", {"c": "©2015"})], "", "2015"), ([], '<controlfield tag="008">140612s2015    gw |</controlfield>', "2015"),
    ([("264", {"c": "2026"}, "1"), ("263", {"a": "202603"})], "", "2026-03"), ([("264", {"c": "2026"}, "1"), ("263", {"a": "20260327"})], "", "2026-03-27"),
    ([("264", {"c": "2015"}, "1"), ("263", {"a": "201412"})], "", "2015"), ([("263", {"a": "202613"})], "", None), ([("264", {"c": "o. J."}, "1")], "", None),
])
def test_the_release_from_a_record(lookup, fields, control, date):
    assert lookup(dnb=marc(("245", {"a": "Titan 6"}), *fields, control=control))["volume"].get("release_date") == date


@pytest.mark.parametrize("prices, price", [
    ([{"a": ISBN, "c": "kart. : EUR 7.80 (AT), EUR 7.50 (DE)"}], 7.5), ([{"a": OTHER, "c": "EUR 9.00 (DE)"}, {"a": ISBN, "c": "EUR 7.50 (DE)"}], 7.5),
    ([{"a": OTHER, "c": "EUR 9.00 (DE)"}, {"a": ISBN}], 9), ([{"a": ISBN, "c": "sfr 10.50 (freier Pr.)"}], None), ([{"a": ISBN, "c": "EUR 7.80 (AT)"}], 7.8),
])
def test_the_price_of_this_isbn(lookup, prices, price):
    volume = lookup(dnb=marc(("245", {"a": "Titan 6"}), *(("020", codes) for codes in prices)))["volume"]
    assert (volume.get("list_price"), volume.get("currency")) == (price, "EUR" if price else None)


@pytest.mark.parametrize("statement, variant, label", [
    ("1. Auflage", None, None), ("Deutsche Erstausgabe", None, None), ("2.", None, None), ("Limited Edition", "Limited Edition", None),
    ("1. Auflage, limitierte Ausgabe im Schuber", "1. Auflage, limitierte Ausgabe im Schuber", None), ("Perfect Edition", None, "Perfect Edition"),
])
def test_a_special_edition_is_a_variant_or_an_edition_of_its_own(lookup, statement, variant, label):
    result = lookup(dnb=marc(("245", {"a": "Titan 6"}), ("250", {"a": statement})))
    assert (result["volume"].get("variant"), result["edition"].get("label")) == (variant, label)


@pytest.mark.parametrize("people, authors", [
    ([("100", {"a": "Ohba, Tsugumi", "4": "aut"}), ("700", {"a": "Obata, Takeshi", "4": "http://id.loc.gov/vocabulary/relators/art"}), ("700", {"a": "Peter, Claudia", "4": "trl"})],
     "Tsugumi Ohba, Takeshi Obata"),
    ([("100", {"a": "Oda, Eiichirō, 1975-"}), ("700", {"a": "Schmidt, Antje", "e": "Übersetzer"}), ("700", {"a": "Abe, Tsukasa", "e": "Zeichner"})], "Eiichirō Oda, Tsukasa Abe"),
    ([("100", {"a": "Clamp"}), ("700", {"a": "Clamp"}), ("700", {"4": "aut"})], "Clamp"),
])
def test_authors_and_artists_without_the_translator(lookup, people, authors):
    assert lookup(dnb=marc(("245", {"a": "Titan 6"}), *people))["series"]["authors"] == authors


@pytest.mark.parametrize("extent, pages", [("192 Seiten", 192), ("circa 200 ungezählte Seiten", 200), ("[190] S.", 190), ("1 Band (verschiedene Seitenzählungen)", None), ("256 p.", 256)])
def test_pages_from_the_extent(lookup, extent, pages):
    assert lookup(dnb=marc(("245", {"a": "Titan 6"}), ("300", {"a": extent})))["volume"].get("pages") == pages


def test_of_several_records_the_one_with_the_isbn_counts(lookup):
    record = lambda isbn, title: marc(("020", {"a": isbn}), ("245", {"a": title})).decode().split("<records>")[1].split("</records>")[0]
    page = marc(("245", {"a": "x"})).decode()
    page = page.split("<records>")[0] + "<records>" + record(OTHER, "Falsch 1") + record("978-3-551-79906-7 kart.", "Richtig 6") + "</records></searchRetrieveResponse>"
    assert lookup(dnb=page.encode())["series"]["title"] == "Richtig"


# ---- the other two, and the order ----------------------------------------------------------------

def test_the_first_source_wins_field_by_field_and_a_later_one_fills_the_gaps(lookup):
    result = lookup(dnb=marc(("245", {"a": "Titan", "n": "6"}), ("264", {"b": "Carlsen", "c": "2015"}, "1")),
                    google=google(title="Attack on Titan 7", publisher="Andere", publishedDate="2015-02-03", pageCount=190, language="de"),
                    openlibrary={f"ISBN:{ISBN}": {"title": "Shingeki 8", "publish_date": "2016", "number_of_pages": 300, "publishers": [{"name": "Dritte"}]}})
    assert (result["series"]["title"], result["volume"]["number"], result["edition"]) == ("Titan", "6", {"publisher": "Carlsen", "language": "de"})
    assert (result["volume"]["release_date"], result["volume"]["pages"]) == ("2015-02-03", 190), "a day in the DNB's year is more precise, another year is not"


def test_another_year_does_not_make_a_date_more_precise(lookup):
    assert lookup(dnb=marc(("245", {"a": "Titan 6"}), ("264", {"c": "2015"}, "1")), google=google(publishedDate="2016-02-03"))["volume"]["release_date"] == "2015"


@pytest.mark.parametrize("info, expected", [
    ({"title": "Attack on Titan", "subtitle": "Band 6"}, ("Attack on Titan", "6")), ({"title": "Attack on Titan", "subtitle": "Der Fall 6"}, ("Attack on Titan", None)),
    ({"title": "Attack on Titan 6", "subtitle": "Band 7"}, ("Attack on Titan", "6")), ({"title": "進撃の巨人(6)"}, ("進撃の巨人", "6")), ({}, (None, None)),
])
def test_title_and_number_at_google(lookup, info, expected):
    result = lookup(google=google(**info))
    assert (result["series"].get("title"), result["volume"].get("number")) == expected


@pytest.mark.parametrize("source, answer", [
    ("google", b"kaputt"), ("google", []), ("google", {"items": "x"}), ("google", {"items": [None]}), ("google", {"items": [{"volumeInfo": "x"}]}), ("google", google(imageLinks="x")),
    ("openlibrary", b"\xff\xfe"), ("openlibrary", [1]), ("openlibrary", {f"ISBN:{ISBN}": {"title": "Titan 6", "cover": "x"}}), ("openlibrary", {f"ISBN:{ISBN}": {"publishers": 5}}),
    ("dnb", b"<html>Wartung"), ("dnb", b""),
])
def test_an_answer_out_of_shape_costs_a_warning_and_nothing_else(lookup, source, answer):
    other = "openlibrary" if source == "google" else "google"
    good = google(title="Titan 6") if other == "google" else {f"ISBN:{ISBN}": {"title": "Titan 6"}}
    result = lookup(**{source: answer, other: good})
    assert result["sources"] == [other] and result["volume"]["number"] == "6"
    assert any("unlesbare Antwort" in warning for warning in result["warnings"])


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="BUG OM-9: bricht eine Quelle mitten in der Antwort ab, endet das Nachschlagen mit Fehler 500, statt mit den übrigen Quellen weiterzumachen")
def test_a_source_that_breaks_off_costs_a_warning_and_nothing_else(client, monkeypatch):
    monkeypatch.setattr(ophir_mangas.fetch, "public_address", lambda host: True)
    with local_web() as web:
        web.answers["/dnb"] = 200, {"Content-Length": "5000"}, b"<record>"
        web.answers["/google"] = 200, {}, json.dumps(google(title="Titan 6")).encode()
        monkeypatch.setattr(ophir_mangas.lookup, "SOURCES", (("dnb", f"{web.base}/dnb", "*/*", ophir_mangas.lookup.parse_dnb),
                                                             ("google", f"{web.base}/google", "*/*", ophir_mangas.lookup.parse_google)))
        answer = client.get(f"/api/lookup/isbn/{ISBN}")
    assert answer.status_code == 200 and answer.get_json()["sources"] == ["google"]


def test_nothing_is_written_by_looking_something_up(client, lookup, fake_fetch):
    tables = ("series", "editions", "volumes", "price_observations", "collection_entries")
    before = {table: query(f"SELECT * FROM {table}") for table in tables}
    lookup(dnb=marc(("245", {"a": "Neue Reihe 1"}), ("264", {"b": "Verlag"}, "1")))
    fake_fetch.posts[ANILIST_URL] = {"data": {"Media": {"id": 5, "title": {"romaji": "Neu"}}}}
    assert client.get("/api/lookup/anilist/5").get_json()["series"] == {"title": "Neu", "anilist_id": 5}
    assert {table: query(f"SELECT * FROM {table}") for table in tables} == before


# ---- reading words -------------------------------------------------------------------------------

@pytest.mark.parametrize("text, date", [("2014-12-02", "2014-12-02"), ("[2014]", "2014"), ("Dec 2, 2014", "2014-12-02"), ("März 2015", "2015-03"), ("©2015.", "2015"),
                                        ("1. Aufl. 2015", "2015"), ("erschienen 2015-13", "2015"), ("20155", ""), ("", ""), (None, "")])
def test_dates_as_services_write_them(text, date):
    assert parse_date(text) == date


@pytest.mark.parametrize("text, code", [("ger", "de"), ("de-DE", "de"), ("Deutsch", "de"), ("JPN", "ja"), ("日本語", "ja"), ("en_US", "en"), ("pt", ""), ("", ""), (None, "")])
def test_languages(text, code):
    assert language_code(text) == code


@pytest.mark.parametrize("text, label", [("Band 5", "5"), ("5 von 34", "5"), ("Vol. 10.5", "10.5"), ("10,5", "10.5"), ("Bd. 007", "7"), ("Sonderband", ""), (None, "")])
def test_volume_labels(text, label):
    assert volume_label(text) == label


# ---- where it belongs ----------------------------------------------------------------------------

def match(lookup, series, number="6", isbn=ISBN, **edition):
    info = {"title": f"{series} {number}".strip(), "publisher": edition.get("publisher"), "language": edition.get("language")}
    found = lookup(isbn=isbn, google=google(**{key: value for key, value in info.items() if value}))["match"]
    return found["series_id"], found["edition_id"], found["volume_id"]


def test_a_known_isbn_counts_more_than_what_the_services_call_it(client, lookup):
    client.patch("/api/volumes/5", json={"isbn": ISBN})
    assert match(lookup, "Spy x Family", publisher="Kazé") == (AOT, AOT_DE, 5)


@pytest.mark.parametrize("title, publisher, language, expected", [
    ("ATTACK ON TITAN", "Carlsen Verlag GmbH", "de", (AOT, AOT_DE, None)), ("Shingeki no Kyojin", "Kodansha Ltd.", "ja", (AOT, AOT_JA, None)),
    ("進撃の巨人", "Carlsen", "ja", (AOT, None, None)), ("Attack on Titan", "Tokyopop", "de", (AOT, None, None)), ("Attack on Titan", None, "de", (AOT, None, None)),
    ("Attack", "Carlsen", "de", (None, None, None)), ("Attack on Titan Before the Fall", "Carlsen", "de", (None, None, None)),
])
def test_series_by_any_of_its_titles_and_the_edition_by_publisher_and_language(lookup, title, publisher, language, expected):
    assert match(lookup, title, publisher=publisher, language=language) == expected


def test_a_volume_without_isbn_is_the_one_and_one_with_another_isbn_is_not(client, lookup):
    client.patch("/api/volumes/3", json={"isbn": ""})
    client.patch("/api/volumes/4", json={"isbn": OTHER, "force": True})
    assert match(lookup, "Attack on Titan", "3", publisher="Carlsen") == (AOT, AOT_DE, 3)
    assert match(lookup, "Attack on Titan", "4", publisher="Carlsen") == (AOT, AOT_DE, None)


def test_what_the_proposal_leaves_open_matches_nothing(client, lookup):
    """No publisher is not the edition without one, no number not the guide without one."""
    client.patch("/api/volumes/14", json={"isbn": ""})
    assert match(lookup, "Spy x Family", "", publisher="Kazé") == (SPY, SPY_DE, None)
    client.patch(f"/api/editions/{SPY_DE}", json={"publisher": ""})
    assert match(lookup, "Spy x Family", "1") == (SPY, None, None)


def test_several_editions_of_a_publisher_are_told_apart_or_left_open(client, lookup, fake_fetch):
    perfect = client.post("/api/editions", json={"series_id": SPY, "publisher": "Kazé", "label": "Perfect Edition", "format": "Hardcover", "language": "de"}).get_json()["id"]
    by_label = lambda label: lookup(dnb=marc(("245", {"a": "Spy x Family", "n": "6"}), ("264", {"b": "Kazé"}, "1"), ("041", {"a": "ger"}), ("250", {"a": label})))["match"]["edition_id"]
    assert (by_label("1. Auflage"), by_label("Perfect Edition")) == (SPY_DE, perfect), "no label is the standard edition"
    client.patch(f"/api/editions/{perfect}", json={"label": ""})
    assert by_label("1. Auflage") is None, "two that fit are for the user to choose from"
    assert {row["id"] for row in lookup()["match"]["editions"]} == {SPY_DE, perfect}


def test_the_language_decides_between_editions(client, lookup):
    client.patch(f"/api/editions/{FRIEREN_EN}", json={"publisher": "Egmont Manga"})
    title = query(f"SELECT title FROM series WHERE id={FRIEREN}")[0]["title"]
    assert match(lookup, title, publisher="Egmont", language="de")[1] == FRIEREN_DE
    assert match(lookup, title, publisher="Egmont", language="en")[1] == FRIEREN_EN
    assert match(lookup, title, publisher="Egmont")[1] is None


def test_an_unknown_book_belongs_nowhere(client, lookup):
    own(client, 1)
    result = lookup(dnb=FetchError("Die Seite antwortet nicht (Timeout)."))
    assert result["found"] is False and result["match"] == {"volume_id": None, "edition_id": None, "series_id": None, "editions": []}
    assert result["volume"] == {"isbn": ISBN} and any("Timeout" in warning for warning in result["warnings"])
