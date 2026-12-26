"""Where the copies stand and how the collection is narrowed down by it, and copies that are taken
out and put back: what the lists say has to be what was entered."""
import pytest

from conftest import ADMIN, login, own, query


@pytest.fixture
def places(client):
    """places() -> the places on offer with their volumes; places("Regal") -> the volumes there."""
    def places(location=None):
        args = {"level": "volumes", "sort": "title"} | ({"location": location} if location else {})
        data = client.get("/api/collection", query_string=args).get_json()
        return data["facets"]["location"] if location is None else [volume["id"] for volume in data["volumes"]]
    return places


def test_a_volume_is_found_at_every_place_one_of_its_copies_stands(client, places):
    for volume_id, place in ((1, "Vitrine"), (1, "Regal"), (1, "Regal"), (2, " Regal "), (8, "Regal 2"), (9, "")):
        own(client, volume_id, location=place)
    assert places() == [["Regal", 2], ["Regal 2", 1], ["Vitrine", 1]], "volumes are counted, not copies, and spaces around do not matter"
    assert places("Regal") == [1, 2] and places("Regal 2") == [8]
    assert places("Vitrine") == [1] and places("Keller") == []


def test_places_with_umlauts_and_signs(client, places):
    for volume_id, place in ((1, "Büro – Fach 3/4"), (2, "Kiste „A“ & B"), (3, "100 % sicher")):
        own(client, volume_id, location=place)
        assert places(place) == [volume_id], place


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="BUG OM-31: Orte werden mit Komma zusammengefügt und wieder daran getrennt, „Regal 2, Fach 3“ wird zu zwei Orten")
def test_a_place_with_a_comma_is_one_place(client, places):
    own(client, 1, location="Regal 2, Fach 3")
    assert places() == [["Regal 2, Fach 3", 1]] and places("Regal 2, Fach 3") == [1]


def test_place_and_condition_narrow_the_list_and_leave_the_totals(client):
    own(client, 1, location="Vitrine", quantity=2, purchase_price=10)
    own(client, 2, location="Regal", purchase_price=4.5, condition="damaged")
    own(client, 3, location="Regal", purchase_price=3)
    data = client.get("/api/collection", query_string={"level": "volumes", "location": "Regal", "condition": "damaged"}).get_json()
    assert [volume["id"] for volume in data["volumes"]] == [2]
    assert (data["shown"], data["shown_stats"]["spent"]) == (1, 4.5) and (data["total"], data["stats"]["spent"]) == (3, 27.5)


def test_another_accounts_places_are_not_shown(client, places):
    own(client, 1, location="Vitrine")
    own(login(ADMIN), 2, location="Tresor")
    assert places() == [["Vitrine", 1]] and places("Tresor") == []


def test_a_deleted_copy_comes_back_with_everything_it_said(client):
    entry = own(client, 5, quantity=3, condition="reading_marks", purchase_price="1.299,95", purchased_at="2024-02-29", shop='Laden "Süd"', location="Vitrine",
                notes="Knick\nim Rücken", first_printing=True, extras="Postkarte, Sticker")
    fields = ("volume_id", "quantity", "condition", "purchase_price", "purchased_at", "shop", "location", "notes", "first_printing", "extras")
    deleted = client.delete(f"/api/collection/{entry['id']}").get_json()["deleted"]
    assert client.post("/api/collection", json={key: deleted[key] for key in fields}).status_code == 201
    [back] = query("SELECT * FROM collection_entries")
    assert {key: back[key] for key in fields} == {key: entry[key] for key in fields}


def test_taking_out_one_copy_leaves_the_others(client):
    first, second = own(client, 1, location="Vitrine"), own(client, 1, location="Regal")
    client.delete(f"/api/collection/{first['id']}")
    assert [row["id"] for row in query("SELECT id FROM collection_entries")] == [second["id"]]
    assert client.get("/api/volumes/1").get_json()["owned"] == 1


def test_a_run_that_cannot_be_added_whole_is_not_added_at_all(client):
    for volume_ids, status in (([1, 2, 999], 404), ([], 400), ([1, "zwei"], 400), (list(range(1, 502)), 400)):
        assert client.post("/api/collection", json={"volume_ids": volume_ids, "purchase_price": 5}).status_code == status, volume_ids[:4]
    assert query("SELECT * FROM collection_entries") == []
