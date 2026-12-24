"""The public profile from the visitor's side (public_profile.py): with everything switched on, nothing
private is in what the server sends, pictures follow what the profile shows, and the settings keep
what a request does not mention."""
import io

import pytest

import ophir_mangas
from conftest import ADMIN, AOT_DE, FRIEREN_DE, SPY, SPY_DE, default_list, login, own, png_bytes, query


def share(client, **settings):
    return client.put("/api/account/public-profile", json={"slug": "sammlung", "enabled": True, **settings})


def picture(client, kind, entry_id, colour=(5, 5, 5)):
    client.post(f"/api/{kind}/{entry_id}/image", data={"file": (io.BytesIO(png_bytes(colour)), "bild.png")}, content_type="multipart/form-data")


@pytest.mark.parametrize("shown", [False, True])
def test_no_private_word_reaches_a_visitor(client, anonymous, shown):
    client.patch("/api/account/profile", json={"email": "privat-mail@example.test", "display_name": "Alex"})
    for account, mark in ((client, "privat"), (login(ADMIN), "fremd")):
        own(account, 1, quantity=77, purchase_price=771.17, purchased_at="2001-02-03", shop=f"{mark}-laden", location=f"{mark}-regal", notes=f"{mark}-notiz", extras=f"{mark}-karte",
            condition="damaged")
        account.post("/api/preorders", json={"volume_id": 2, "shop": f"{mark}-vorbestellt", "price": 771.17, "notes": f"{mark}-vormerkung"})
        account.post(f"/api/watchlists/{default_list(account)}/volumes", json={"volume_id": 12, "target_price": 771.17, "note": f"{mark}-wunsch"})
        account.post("/api/watchlists", json={"name": f"{mark}-liste"})
        account.put("/api/volumes/1/read", json={"read_at": "2001-02-04"})
    client.post("/api/volumes/1/prices", json={"amount": 771.17, "note": "privat-schaetzung"})
    share(client, show_wishlist=shown, show_reading=shown)
    for path in ("/api/public/sammlung", "/u/sammlung"):
        text = anonymous.get(path).get_data(as_text=True)
        for secret in ("privat", "fremd", "771", "2001-02", "damaged", ADMIN[0], "\"demo\"", "77,"):
            assert secret not in text, (path, secret)
    data = anonymous.get("/api/public/sammlung").get_json()
    assert [edition["id"] for edition in data["collection"]] == [AOT_DE] and [volume["id"] for volume in data["collection"][0]["volumes"]] == [1]
    assert ("wishlist" in data, "read" in data["stats"], "reading_status" in data["collection"][0]) == (shown, shown, shown)


def test_what_another_account_owns_or_wishes_is_not_on_the_profile(client, anonymous):
    other = login(ADMIN)
    own(other, 8)
    other.post(f"/api/watchlists/{default_list(other)}/editions", json={"edition_id": SPY_DE})
    share(client, show_wishlist=True, show_reading=True)
    data = anonymous.get("/api/public/sammlung").get_json()
    assert (data["collection"], data["wishlist"], data["stats"]) == ([], [], {"editions": 0, "series": 0, "volumes": 0, "read": 0})


def test_pictures_of_wishes_only_with_the_wishlist(client, anonymous):
    picture(client, "volumes", 12)
    picture(client, "volumes", 13, (6, 6, 6))
    client.post(f"/api/watchlists/{default_list(client)}/volumes", json={"volume_id": 12})
    status = lambda volume_id: anonymous.get(f"/u/sammlung/images/volumes/{volume_id}").status_code
    share(client)
    assert (status(12), status(13)) == (404, 404)
    share(client, show_wishlist=True)
    assert (status(12), status(13)) == (200, 404), "the cover of the wished edition, not its other volumes"
    share(client, enabled=False)
    assert status(12) == 404


def test_the_series_picture_stands_in_for_a_missing_cover(client, anonymous):
    picture(client, "series", SPY)
    own(client, 12)
    share(client)
    assert anonymous.get("/api/public/sammlung").get_json()["collection"][0]["cover"]["kind"] == "series"
    assert anonymous.get(f"/u/sammlung/images/series/{SPY}").status_code == 200
    picture(client, "volumes", 12, (7, 7, 7))
    assert anonymous.get(f"/u/sammlung/images/series/{SPY}").status_code == 404, "now the volume's cover is shown"


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="BUG OM-43: jede Bildanfrage eines Besuchers baut den ganzen Katalog neu auf, eine Seite mit 200 Covern also 200-mal")
def test_a_picture_for_a_visitor_does_not_take_the_whole_catalogue(client, anonymous, monkeypatch):
    own(client, 1)
    picture(client, "volumes", 1)
    share(client)
    assert anonymous.get("/u/sammlung/images/volumes/1").status_code == 200
    built, volume_item = [], ophir_mangas.listing.volume_item
    monkeypatch.setattr(ophir_mangas.listing, "volume_item", lambda row, *args: built.append(row["id"]) or volume_item(row, *args))
    assert anonymous.get("/u/sammlung/images/volumes/1").status_code == 200
    assert len(built) < query("SELECT COUNT(*) n FROM volumes")[0]["n"]


def test_settings_keep_what_a_request_does_not_mention(client, anonymous):
    share(client, slug="  Meine-Mangas ", name="N" * 200, show_wishlist=True, theme="dark")
    saved = client.put("/api/account/public-profile", json={"show_reading": True, "theme": "rosa"}).get_json()
    assert (saved["slug"], saved["enabled"], saved["show_wishlist"], saved["show_reading"], saved["theme"]) == ("meine-mangas", True, True, True, "dark")
    assert 0 < len(saved["name"]) < 200 and client.get("/api/account/public-profile").get_json() == saved
    assert anonymous.get("/api/public/MEINE-mangas").status_code == 200, "an address is typed any way"
    assert client.put("/api/account/public-profile", json={"slug": ""}).status_code == 400
    assert client.get("/api/account/public-profile").get_json() == saved


def test_a_profile_that_is_off_keeps_its_address(client):
    share(client)
    share(client, enabled=False)
    refused = login(ADMIN).put("/api/account/public-profile", json={"slug": "sammlung", "enabled": True})
    assert refused.status_code == 400 and "vergeben" in refused.get_json()["error"]


def test_the_sort_of_a_visitor(client, anonymous):
    for volume_id in (12, 8, 1):
        own(client, volume_id)
    share(client)
    order = lambda sort: [edition["id"] for edition in anonymous.get(f"/api/public/sammlung?sort={sort}").get_json()["collection"]]
    assert order("title") == order("gibt-es-nicht") == [AOT_DE, FRIEREN_DE, SPY_DE]
    assert sorted(order("release")) == [AOT_DE, FRIEREN_DE, SPY_DE]
