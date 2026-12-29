"""Product pages as shops really write them (link_import.py): encodings, the ways to state a price,
numbers, people and dates, half-broken markup. What a page does not say ends in an empty field and at
most in a note, never in an error and never in a wrong value."""
import json
import time

import pytest

from conftest import ophir_mangas
from local_web import local_web

SHOP = "https://shop.example.test/manga/titan-5"
JAPANESE = "進撃の巨人"


@pytest.fixture
def read(client, fake_fetch):
    """What the import makes of a page: read(html) -> the answer's JSON, which has to be a 200."""
    def read(html, content_type="text/html", url=SHOP):
        fake_fetch.pages[url] = (content_type, html if isinstance(html, bytes) else html.encode())
        answer = client.post("/api/link-import", json={"url": url})
        assert answer.status_code == 200, answer.get_json()
        return answer.get_json()
    return read


def book(**values):
    """A page whose only statement is this JSON-LD book."""
    return f'<title>Titan 5</title><script type="application/ld+json">{json.dumps({"@type": "Book", "name": "Titan 5", **values})}</script>'


def table(**rows):
    return "<title>Titan 5</title><table>" + "".join(f"<tr><th>{label}</th><td>{value}</td></tr>" for label, value in rows.items()) + "</table>"


def price_of(result):
    return result["volume"].get("list_price"), result["volume"].get("currency")


# ---- encodings -----------------------------------------------------------------------------------

@pytest.mark.parametrize("declared, encoding", [
    ('<meta charset="utf-8">', "utf-8"), ('<meta charset="Shift_JIS">', "shift_jis"), ("", "utf-8"),
    ('<meta http-equiv="Content-Type" content="text/html; charset=EUC-JP">', "euc-jp"), ('<meta charset="no-such-charset">', "utf-8"),
])
def test_a_page_is_read_in_the_encoding_it_names(read, declared, encoding):
    result = read(f"<html><head>{declared}<title>{JAPANESE}（5）</title></head></html>".encode(encoding))
    assert (result["series"]["title"], result["volume"]["number"]) == (JAPANESE, "5")


def test_broken_characters_do_not_stop_the_import(read):
    assert read(b"<title>Titan \xff\xfe Band 5</title>")["volume"]["number"] == "5"


def test_a_page_is_read_in_the_encoding_the_server_names(client, monkeypatch):
    monkeypatch.setattr(ophir_mangas.fetch, "public_address", lambda host: True)
    with local_web() as web:
        web.answers["/titan"] = 200, {"Content-Type": "text/html; charset=Shift_JIS"}, f"<title>{JAPANESE} 5</title>".encode("shift_jis")
        answer = client.post("/api/link-import", json={"url": f"{web.base}/titan"}).get_json()
    assert answer["series"]["title"] == JAPANESE


# ---- prices --------------------------------------------------------------------------------------

@pytest.mark.parametrize("offers, price, currency", [
    ({"price": "7.50", "priceCurrency": "EUR"}, 7.5, "EUR"),
    ({"@type": "AggregateOffer", "lowPrice": 7, "highPrice": 14, "priceCurrency": "usd"}, 7, "USD"),
    ({"priceSpecification": {"price": "1,299.00", "priceCurrency": "EUR"}}, 1299, "EUR"),
    ([{"price": "vergriffen"}, {"price": 12, "priceCurrency": "EUR"}], 12, "EUR"),
    ([{"@type": "Offer", "price": "528", "priceCurrency": "JPY"}, {"@type": "Offer", "price": "480", "priceCurrency": "JPY"}], 528, "JPY"),
])
def test_what_a_shop_asks_for_it(read, offers, price, currency):
    result = read(book(offers=offers))
    assert price_of(result) == (price, currency)
    assert (result["edition"]["list_price"], result["edition"]["currency"]) == (price, currency), "the edition's price is a first guess too"


# As WooCommerce writes it, and as any page may: schema.org allows a list there.
PRICE_LIST = [{"@type": "UnitPriceSpecification", "price": "7.50", "priceCurrency": "EUR", "valueAddedTaxIncluded": True}]


def test_a_price_in_a_list_of_price_specifications(read):
    assert price_of(read(book(offers=[{"@type": "Offer", "priceSpecification": PRICE_LIST}]))) == (7.5, "EUR")


def test_a_price_next_to_a_list_of_price_specifications(read):
    assert price_of(read(book(offers={"price": "7.50", "priceSpecification": PRICE_LIST})))[0] == 7.5


@pytest.mark.parametrize("offers", [None, [], {}, "https://shop.example.test/offer", {"price": None}, {"price": "auf Anfrage"}, {"price": "0.00"}, [None, "x", 5]])
def test_no_price_is_no_price(read, offers):
    assert price_of(read(book(offers=offers))) == (None, None)


@pytest.mark.parametrize("text, price, currency", [
    ("7,00 € [D]", 7, "EUR"), ("EUR 7,50 (DE), EUR 7,80 (AT)", 7.5, "EUR"), ("528円（税込）", 528, "JPY"), ("US$9.99", 9.99, "USD"), ("CHF 10.90", 10.9, "CHF"),
    ("£8.99", 8.99, "GBP"), ("1 299,00 €", 1299, "EUR"), ("ab 7,00 €*", 7, "EUR"), ("14,800円", 14800, "JPY"), ("14.800 ¥", 14800, "JPY"),
    ("HK$88", 88, "HKD"),
])
def test_the_labelled_price_counts_before_the_shops(read, text, price, currency):
    assert price_of(read(table(Preis=text) + book(offers={"price": 1, "priceCurrency": "CAD"}))) == (price, currency)


def test_the_price_in_the_meta_tags(read):
    page = '<title>Titan 5</title><meta property="product:price:amount" content="7,50"><meta property="product:price:currency" content="eur">'
    assert price_of(read(page)) == (7.5, "EUR")


# ---- title and number ----------------------------------------------------------------------------

@pytest.mark.parametrize("title, site, series, number", [
    ("Attack on Titan 5 | Mangaladen", "Mangaladen", "Attack on Titan", "5"), ("Mangaladen - Attack on Titan 5", "Mangaladen", "Attack on Titan", "5"),
    ("Vorbestellung: Frieren, Band 12", "", "Frieren", "12"), ("Kaufen Frieren 3", "", "Frieren", "3"), ("Buyer's Club 2", "", "Buyer's Club", "2"),
    ("Kaiju No. 8 – Band 3", "", "Kaiju No. 8", "3"), ("Tom &amp; Jerry 4", "", "Tom & Jerry", "4"), ("20th Century Boys", "", "20th Century Boys", None),
    ("Egmont Manga 5 Sekunden", "", "Egmont Manga 5 Sekunden", None),
])
def test_series_and_number_without_what_the_shop_puts_around_them(read, title, site, series, number):
    result = read(f'<title>{title}</title><meta property="og:site_name" content="{site}">')
    assert (result["series"]["title"], result["volume"].get("number")) == (series, number) and "title" not in result["volume"]


def test_the_number_of_the_labelled_series_counts_before_the_one_in_the_name(read):
    result = read(book(name="Attack on Titan 34", isPartOf={"@type": "BookSeries", "name": "Attack on Titan, Band 5"}))
    assert (result["series"]["title"], result["volume"]["number"]) == ("Attack on Titan", "5")


def test_what_the_page_labels_counts_before_the_name(read):
    result = read(table(Reihe="Attack on Titan", Band="5 von 34").replace("<title>Titan 5</title>", "<title>Attack on Titan 6</title>"))
    assert (result["series"]["title"], result["volume"]["number"]) == ("Attack on Titan", "5") and "title" not in result["volume"]


def test_a_book_with_a_name_of_its_own_keeps_it(read):
    result = read(book(name="Before the Fall 3", isPartOf={"@type": "BookSeries", "name": "Attack on Titan"}))
    assert (result["series"]["title"], result["volume"]["title"], result["volume"]["number"]) == ("Attack on Titan", "Before the Fall 3", "3")


# ---- people, format, pages, dates ----------------------------------------------------------------

@pytest.mark.parametrize("label, text, authors", [
    ("Autor", "Hajime Isayama", "Hajime Isayama"), ("Autor(en)", "Tsugumi Ohba / Takeshi Obata", "Tsugumi Ohba, Takeshi Obata"),
    ("Autor", "Kanehito Yamada und Tsukasa Abe", "Kanehito Yamada, Tsukasa Abe"), ("von", "Hajime Isayama (Autor, Zeichner), Claudia Peter (Übersetzer)", "Hajime Isayama"),
    ("著者", "諫山創（著）、山田太郎（翻訳）", "諫山創"), ("Autor", "Max Muster (Redaktion)", None),
])
def test_who_wrote_and_drew_it(read, label, text, authors):
    assert read(table(**{label: text}))["series"].get("authors") == authors


@pytest.mark.parametrize("author, authors", [
    ({"@type": "Person", "name": "Hajime Isayama"}, "Hajime Isayama"), ([{"name": "Ohba"}, {"name": "Obata"}], "Ohba, Obata"), ("Ohba &amp; Obata", "Ohba, Obata"),
    ("https://shop.example.test/autor/1", None), ({"url": "x"}, None), ([None, 5], "5"), ([], None),
])
def test_who_wrote_it_in_the_product_data(read, author, authors):
    assert read(book(author=author))["series"].get("authors") == authors


@pytest.mark.parametrize("rows, form, pages", [
    ({"Einband": "Broschiert", "Umfang": "192 S."}, "Taschenbuch", 192), ({"Taschenbuch": "200 Seiten"}, "Taschenbuch", 200),
    ({"Gebundene Ausgabe": "256 Seiten"}, "Hardcover", 256), ({"Produktform": "E-Book"}, "Digital", None), ({"Einband": "Klappenbroschur"}, "Klappenbroschur", None),
    ({"Taschenbuch": "7,00 €"}, "Taschenbuch", None),
])
def test_binding_and_pages(read, rows, form, pages):
    result = read(table(**rows))
    assert (result["edition"].get("format"), result["volume"].get("pages")) == (form, pages)


@pytest.mark.parametrize("kind, form", [("https://schema.org/Paperback", "Taschenbuch"), ("Hardcover", "Hardcover"), ("https://schema.org/EBook", "Digital"),
                                        ("https://schema.org/GraphicNovel", None), ("AudiobookFormat", None)])
def test_the_format_in_the_product_data(read, kind, form):
    assert read(book(bookFormat=kind))["edition"].get("format") == form


def test_the_printed_book_is_often_an_example_of_the_work(read):
    result = read(book(workExample=[{"@type": "Book", "isbn": "9783551799067", "bookFormat": "https://schema.org/Paperback", "numberOfPages": 192, "inLanguage": "de-DE"}]))
    assert (result["volume"]["isbn"], result["volume"]["pages"], result["edition"]) == ("9783551799067", 192, {"language": "de", "format": "Taschenbuch"})


def test_the_page_count_written_as_text(read):
    assert read(book(numberOfPages="192"))["volume"].get("pages") == 192


@pytest.mark.parametrize("text, date", [
    ("2026-03-27", "2026-03-27"), ("27.03.2026", "2026-03-27"), ("März 2026", "2026-03"), ("03/2026", "2026-03"), ("2026年3月27日", "2026-03-27"),
    ("2026年3月", "2026-03"), ("Erscheint voraussichtlich 2026", "2026"), ("demnächst", None),
])
def test_the_release_as_the_page_says_it(read, text, date):
    assert read(table(Erscheinungsdatum=text))["volume"].get("release_date") == date


@pytest.mark.parametrize("text", ["2. Dezember 2026", "2 December 2026", "December 2, 2026"])
def test_the_day_of_a_date_written_out(read, text):
    assert read(table(Erscheinungstermin=text))["volume"].get("release_date") == "2026-12-02"


@pytest.mark.parametrize("label, value, isbn", [
    ("ISBN", "978-3-551-79906-7", "9783551799067"), ("ISBN-10", "3-551-79905-9", "9783551799050"), ("EAN", "9783551799067", "9783551799067"),
    ("ISBN/EAN", "ISBN 978-3-551-79906-7 (kartoniert)", "9783551799067"), ("ISBN", "978-3-551-79906-1", None), ("Artikelnummer", "9783551799067", None),
    ("ISBN", "Artikel 9783551799061 / 9783551799067", "9783551799067"),
])
def test_the_isbn_and_only_a_valid_one(read, label, value, isbn):
    assert read(table(**{label: value}))["volume"].get("isbn") == isbn


# ---- links and markup ----------------------------------------------------------------------------

@pytest.mark.parametrize("canonical, source", [
    ("/manga/titan-5-neu", "https://shop.example.test/manga/titan-5-neu"), ("https://shop.example.test/p/1", "https://shop.example.test/p/1"),
    ("javascript:alert(1)", SHOP), ("", SHOP),
])
def test_links_are_complete_and_lead_to_the_page(read, canonical, source):
    volume = read(f'<title>Titan 5</title><link rel="canonical" href="{canonical}"><meta property="og:image" content="../files/titan.jpg">')["volume"]
    assert volume["source_url"] == source and volume["image_url"] == "https://shop.example.test/files/titan.jpg"


@pytest.mark.parametrize("jsonld", [
    "{kaputt", "null", "[]", '"Book"', "[[{}]]", '{"@type": null}', '{"@type": "Book"}', '{"@type": ["Thing", "Product"], "name": ["Rem", "Ram"]}',
    '{"@graph": {"@type": "Book", "name": {"@value": "Rem"}}}', '{"@type": "Book", "name": 5, "publisher": [], "image": {"url": [null, {"contentUrl": "/a.jpg"}]}}',
    '{"@type": "Book", "isbn": 9783551799067, "datePublished": 2025, "publisher": {"logo": "x"}, "description": {"name": null}, "workExample": "x", "isPartOf": 7}',
    '{"mainEntity": [{"item": {"@type": "product", "name": "Rem"}}]}',
])
def test_odd_product_data_never_stops_the_import(read, jsonld):
    result = read(f'<title>Titel</title><script type="application/ld+json">{jsonld}</script>')
    assert result["volume"].get("title", result["series"]["title"]) in ("Titel", "Rem", "5")


def test_the_first_of_two_statements_counts_and_only_a_label_with_its_value_is_one(read):
    """Shops repeat the table for the volumes they recommend, and compare them in wider ones."""
    page = table(Verlag="Carlsen", Sprache="Deutsch") + table(Verlag="Egmont").removeprefix("<title>Titan 5</title>")
    assert read(page)["edition"] == {"publisher": "Carlsen", "language": "de"}
    assert read("<title>Titan 5</title><table><tr><td>Verlag</td><td>Egmont</td><td>Carlsen</td></tr></table>")["edition"] == {}


@pytest.mark.parametrize("kind", ["Product", "ProductGroup", "IndividualProduct", "ProductModel", ["Thing", "Product"]])
def test_a_shop_may_call_the_book_a_product_of_any_kind(read, kind):
    result = read(f'<title>Laden</title><script type="application/ld+json">{json.dumps({"@type": kind, "name": "Titan 5", "gtin13": "9783551799067"})}</script>')
    assert (result["series"]["title"], result["volume"]["isbn"]) == ("Titan", "9783551799067")


def test_the_book_counts_before_the_product(read):
    blocks = [{"@type": "Product", "name": "Gutschein", "isbn": "9783551799050"}, {"@graph": [{"@type": ["Book", "Product"], "name": "Titan 5", "isbn": "9783551799067"}]}]
    page = "<title>x</title>" + "".join(f'<script type="application/ld+json">{json.dumps(block)}</script>' for block in blocks)
    result = read(page)
    assert (result["series"]["title"], result["volume"]["isbn"]) == ("Titan", "9783551799067")


@pytest.mark.parametrize("snapshot", [
    {}, {"url": None, "title": 5, "meta": [], "jsonld": {}, "fields": "x"}, {"meta": {"og:title": None}, "fields": {"Reihe": ["a"]}, "jsonld": [None, 1, []]},
    {"title": "x" * 100_000, "fields": {str(number): "y" * 1000 for number in range(1000)}, "meta": {str(number): "z" for number in range(1000)}},
])
def test_a_snapshot_of_any_shape_is_cut_down_to_size(client, snapshot):
    answer = client.post("/api/link-import", json={"snapshot": snapshot})
    assert answer.status_code == 200 and len(answer.data) < 40_000


@pytest.mark.parametrize("blocks_before, title", [(29, "Rem"), (30, "Titel")])
def test_a_snapshot_has_thirty_blocks_of_data_at_most(client, blocks_before, title):
    snapshot = {"title": "Titel", "jsonld": [{}] * blocks_before + [{"@type": "Book", "name": "Rem"}]}
    assert client.post("/api/link-import", json={"snapshot": snapshot}).get_json()["series"]["title"] == title


# ---- large pages ---------------------------------------------------------------------------------

@pytest.mark.parametrize("html", [
    "<dl>" + "<dt></dt>" * 100_000, "<dl>" + "<dt>a</dt><dd>" * 50_000, "<div>" * 100_000 + "</p>" * 100_000,
    "<div class=data-field>" * 50_000, "<table><tr><td></td><td>" * 30_000, "<h1>" * 100_000,
    '<title>Miku</title><meta name="description" content="' + "a" * 1_000_000 + '">',
    f'<script type="application/ld+json">{json.dumps({"@type": ["Product", "Book"], "releaseDate": "a" * 1_000_000, "datePublished": "a" * 1_000_000, "author": ["(, " * 100_000]})}</script>',
], ids=["dt", "dt and dd", "end tags", "data fields", "rows", "headings", "description", "json-ld"])
def test_a_large_page_is_read_in_reasonable_time(read, html):
    started = time.monotonic()
    read(html)
    assert time.monotonic() - started < 10


def test_label_and_value_belong_together_wherever_they_stand():
    page = "<dl><dt>A<dd>1<dt>B</dt><dd>2</dd><dt>C</dt><dt>D</dt><dd>4</dd></dl><dt>E</dt> <dd>5</dd></p><table><tr><th>F</th><td>6<br>7</td></tr></table>"
    fields = ophir_mangas.link_import.snapshot_from_html(page, SHOP)["fields"]
    assert {label: fields.get(label) for label in "BCDEF"} == {"B": "2", "C": None, "D": "4", "E": "5", "F": "6 7"}


@pytest.mark.parametrize("currency", ["EURO", "E", "<b>", 5, ["EUR"], None])
def test_a_currency_is_a_code_of_three_letters(currency):
    offer = ophir_mangas.link_import.offer_of({"offers": {"price": 5, "priceCurrency": currency}})
    assert offer == {"price": 5, "currency": ""}
