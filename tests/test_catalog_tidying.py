"""Tidying up the shared catalogue must not cost anybody a row: merging at each level carries over
what every account has there, a merge that breaks off changes nothing, and whatever one account still
uses is not deleted. The plain cases are in test_admin_catalog.py."""
import pytest

from conftest import ADMIN, AOT, AOT_DE, AOT_JA, FRIEREN, FRIEREN_DE, SPY, SPY_DE, default_list, login, ophir_mangas, query

ACCOUNT_TABLES = ("collection_entries", "preorders", "watchlist_entries", "price_observations", "volume_reads", "series_reading", "collected_editions")
SPY_1, SPY_2 = 12, 13


def merge(admin, kind, source, target):
    return admin.post("/api/admin/catalog/merge", json={"kind": kind, "source": source, "target": target})


def add_volume(client, edition_id=SPY_DE, **fields):
    return client.post("/api/volumes", json={"edition_id": edition_id, "force": True, **fields}).get_json()["id"]


def add_edition(client, series_id=SPY, **fields):
    return client.post("/api/editions", json={"series_id": series_id, "publisher": "Kazé", "format": "Taschenbuch", "force": True, **fields}).get_json()["id"]


def add_series(client, title="Spy × Family", **fields):
    return client.post("/api/series", json={"title": title, "force": True, **fields}).get_json()["id"]


def contents():
    return {table: query(f"SELECT * FROM {table} ORDER BY 1, 2") for table in ("series", "editions", "volumes", "watchlists", *ACCOUNT_TABLES)}


def orphans():
    return query("PRAGMA foreign_key_check")


# ---- The overview -------------------------------------------------------------------------------

def test_the_overview_points_out_lookalikes_at_each_level(admin, client):
    series = add_series(client, "SPY X FAMILY!")
    edition = add_edition(client, publisher="KAZÉ")
    same_isbn = add_volume(client, AOT_JA, number=40, isbn="9782842910013")
    same_number = add_volume(client, number=2, variant="")
    add_volume(client, number=2, variant="Limited Edition")
    client.post("/api/collection", json={"volume_id": SPY_1})
    admin.post("/api/collection", json={"volume_id": SPY_1, "quantity": 5})
    overview = admin.get("/api/admin/catalog").get_json()
    assert overview["duplicates"] == {"series": [[SPY, series]], "editions": [[SPY_DE, edition]], "volumes": [[SPY_1, same_isbn], [SPY_2, same_number]]}
    assert {row["id"] for row in overview["volumes"]} == {SPY_1, same_isbn, SPY_2, same_number}, "only volumes in question are listed"
    assert {row["id"]: row["owners"] for row in overview["series"]} == {AOT: 0, FRIEREN: 0, SPY: 2, series: 0}
    assert overview["unused"] == {"series": [series], "editions": [edition]}


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="BUG OM-35: eine Ausgabe ohne Bände, die jemand sammelt oder sich wünscht, steht in der Verwaltung unter „Unbenutzt“, das Löschen wird dann abgelehnt")
def test_what_somebody_collects_or_reads_is_not_called_unused(admin, client):
    series = add_series(client, "Neue Reihe")
    edition, wished = add_edition(client, series), add_edition(client, series, publisher="Carlsen")
    client.put(f"/api/editions/{edition}/collecting")
    client.post(f"/api/watchlists/{default_list(client)}/editions", json={"edition_id": wished})
    planned = add_series(client, "Geplante Reihe")
    client.put(f"/api/series/{planned}/reading", json={"status": "planned"})
    assert admin.get("/api/admin/catalog").get_json()["unused"] == {"series": [], "editions": []}


# ---- Merging volumes ----------------------------------------------------------------------------

@pytest.mark.parametrize("differs, status", [
    ({}, 409), ({"publisher": "KAZÉ!"}, 409), ({"publisher": "Crunchyroll"}, 201), ({"format": "Hardcover"}, 201), ({"language": "en"}, 201), ({"label": "Perfect Edition"}, 201),
])
def test_only_an_edition_alike_in_everything_is_taken_for_one_there_is(client, differs, status):
    """A volume in the wrong edition is one nobody misses in the right one."""
    edition = {"series_id": SPY, "publisher": "Kazé", "format": "Taschenbuch", "language": "de", **differs}
    assert client.post("/api/editions", json=edition).status_code == status


def test_merging_volumes_moves_every_accounts_rows_to_the_one_that_stays(admin, client):
    double = add_volume(client, number=1, variant="doppelt")
    for account, note in ((client, "demo"), (admin, "admin")):
        account.post("/api/collection", json={"volume_id": double, "notes": note, "purchase_price": 7})
        account.post("/api/preorders", json={"volume_id": double, "status": "delivered", "notes": note})
        account.put(f"/api/volumes/{double}/read", json={"read_at": "2024-01-01"})
    client.post("/api/collection", json={"volume_id": SPY_1, "notes": "schon da"})
    client.put(f"/api/volumes/{SPY_1}/read", json={"read_at": "2020-01-01"})
    client.post(f"/api/volumes/{double}/prices", json={"amount": 95})
    entries, preorders = query("SELECT id FROM collection_entries ORDER BY id"), query("SELECT id FROM preorders ORDER BY id")

    assert merge(admin, "volumes", double, SPY_1).get_json() == {"merged": True}
    assert query("SELECT 1 FROM volumes WHERE id=?", (double,)) == [] and orphans() == []
    for table, ids in (("collection_entries", entries), ("preorders", preorders)):
        assert query(f"SELECT id FROM {table} WHERE volume_id=? ORDER BY id", (SPY_1,)) == ids, "every row is still there, now under the one volume"
    assert {row["notes"]: row["user_id"] for row in query("SELECT notes,user_id FROM preorders")} == {"demo": 1, "admin": 2}
    assert query("SELECT user_id,volume_id,read_at FROM volume_reads ORDER BY user_id") == [
        {"user_id": 1, "volume_id": SPY_1, "read_at": "2020-01-01"}, {"user_id": 2, "volume_id": SPY_1, "read_at": "2024-01-01"}]
    assert client.get(f"/api/volumes/{SPY_1}").get_json()["market_value"] == 95, "the market values move along"


def test_merging_volumes_keeps_one_wish_per_list_the_one_of_the_volume_that_stays(admin, client):
    double = add_volume(client, number=1, variant="doppelt")
    both, only_double = default_list(client), client.post("/api/watchlists", json={"name": "Geburtstag"}).get_json()["id"]
    client.post(f"/api/watchlists/{both}/volumes", json={"volume_id": SPY_1, "target_price": 7})
    client.post(f"/api/watchlists/{both}/volumes", json={"volume_id": double, "target_price": 4})
    client.post(f"/api/watchlists/{only_double}/volumes", json={"volume_id": double, "target_price": 5, "note": "neu"})
    assert merge(admin, "volumes", double, SPY_1).status_code == 200
    wishes = query("SELECT list_id,volume_id,target_price,note FROM watchlist_entries ORDER BY list_id")
    assert [tuple(row.values()) for row in wishes] == [(both, SPY_1, 7, ""), (only_double, SPY_1, 5, "neu")]


# ---- Merging editions and series ----------------------------------------------------------------

def test_merging_editions_joins_equal_volumes_and_moves_the_others(admin, client):
    double = add_edition(client, publisher="Crunchyroll")
    first, limited, third, guide = (add_volume(client, double, number=1), add_volume(client, double, number=1, variant="Limited Edition"),
                                    add_volume(client, double, number=3), add_volume(client, double, title="official guide"))
    for volume_id in (first, limited, third, guide):
        client.post("/api/collection", json={"volume_id": volume_id, "notes": str(volume_id)})
    for account in (client, admin):
        account.put(f"/api/editions/{double}/collecting")
        account.post(f"/api/watchlists/{default_list(account)}/editions", json={"edition_id": double, "note": "doppelt"})
    admin.put(f"/api/editions/{SPY_DE}/collecting")
    admin.post(f"/api/watchlists/{default_list(admin)}/editions", json={"edition_id": SPY_DE, "note": "bleibt"})

    assert merge(admin, "editions", double, SPY_DE).status_code == 200
    assert query("SELECT 1 FROM editions WHERE id=?", (double,)) == [] and orphans() == []
    assert {row["notes"]: row["volume_id"] for row in query("SELECT notes,volume_id FROM collection_entries")} == {
        str(first): SPY_1, str(limited): limited, str(third): third, str(guide): 14}
    assert [row["id"] for row in query("SELECT id FROM volumes WHERE edition_id=? ORDER BY id", (SPY_DE,))] == [SPY_1, SPY_2, 14, limited, third]
    assert query("SELECT user_id,edition_id FROM collected_editions ORDER BY user_id") == [{"user_id": 1, "edition_id": SPY_DE}, {"user_id": 2, "edition_id": SPY_DE}]
    assert [(row["edition_id"], row["note"]) for row in query("SELECT edition_id,note FROM watchlist_entries ORDER BY note")] == [(SPY_DE, "bleibt"), (SPY_DE, "doppelt")]


def test_merging_series_joins_equal_editions_and_keeps_the_reading_status(admin, client):
    double = add_series(client)
    same, other = add_edition(client, double), add_edition(client, double, publisher="Shueisha", language="ja")
    one, two = add_volume(client, same, number=1), add_volume(client, other, number=1)
    for volume_id in (one, two):
        client.post("/api/collection", json={"volume_id": volume_id})
    for account, own, theirs in ((client, "paused", "finished"), (admin, "", "dropped")):
        account.put(f"/api/series/{SPY}/reading", json={"status": own})
        account.put(f"/api/series/{double}/reading", json={"status": theirs})

    assert merge(admin, "series", double, SPY).status_code == 200
    assert [row["id"] for row in query("SELECT id FROM series ORDER BY id")] == [AOT, FRIEREN, SPY] and orphans() == []
    assert [row["id"] for row in query("SELECT id FROM editions WHERE series_id=? ORDER BY id", (SPY,))] == [SPY_DE, other]
    assert [row["volume_id"] for row in query("SELECT volume_id FROM collection_entries ORDER BY id")] == [SPY_1, two]
    assert query("SELECT user_id,series_id,status FROM series_reading ORDER BY user_id") == [
        {"user_id": 1, "series_id": SPY, "status": "paused"}, {"user_id": 2, "series_id": SPY, "status": "dropped"}]


@pytest.mark.parametrize("payload, status", [
    ({"kind": "volumes", "source": 1, "target": 1}, 400), ({"kind": "volumes", "source": 1}, 400), ({"kind": "volumes", "source": "viele", "target": 2}, 400),
    ({"kind": "volumes", "source": 1, "target": 999}, 404), ({"kind": "volumes", "source": 999, "target": 1}, 404),
    ({"kind": "editions", "source": 999, "target": 1}, 404), ({"kind": "series", "source": 1, "target": 999}, 404),
    ({"kind": "users", "source": 1, "target": 2}, 400), ({"source": 1, "target": 2}, 400),
])
def test_a_merge_that_cannot_be_right_changes_nothing(admin, client, payload, status):
    client.post("/api/collection", json={"volume_id": 1})
    before = contents()
    assert admin.post("/api/admin/catalog/merge", json=payload).status_code == status
    assert contents() == before


def test_a_merge_that_breaks_off_leaves_everything_where_it_was(admin, client):
    """The database refuses the last step; what was already moved goes back."""
    double = add_series(client)
    volume = add_volume(client, add_edition(client, double), number=1)
    client.post("/api/collection", json={"volume_id": volume})
    client.post(f"/api/watchlists/{default_list(client)}/volumes", json={"volume_id": volume})
    client.put(f"/api/series/{double}/reading", json={"status": "planned"})
    before = contents()
    query("CREATE TRIGGER keep BEFORE DELETE ON series BEGIN SELECT RAISE(ABORT, 'refused'); END")
    try:
        assert merge(admin, "series", double, SPY).status_code == 400
        assert contents() == before
    finally:
        query("DROP TRIGGER keep")


# ---- Deleting -----------------------------------------------------------------------------------

USES = {
    "a copy": lambda client: client.post("/api/collection", json={"volume_id": SPY_1}),
    "a cancelled preorder": lambda client: client.post("/api/preorders", json={"volume_id": SPY_1, "status": "cancelled"}),
    "a wished volume": lambda client: client.post(f"/api/watchlists/{default_list(client)}/volumes", json={"volume_id": SPY_1}),
    "a read mark": lambda client: client.put(f"/api/volumes/{SPY_1}/read", json={}),
    "a collected edition": lambda client: client.put(f"/api/editions/{SPY_DE}/collecting"),
    "a wished edition": lambda client: client.post(f"/api/watchlists/{default_list(client)}/editions", json={"edition_id": SPY_DE}),
    "a reading status": lambda client: client.put(f"/api/series/{SPY}/reading", json={"status": "planned"}),
}
IN_THE_WAY = {"volumes": ("a copy", "a cancelled preorder", "a wished volume", "a read mark")}
IN_THE_WAY["editions"] = (*IN_THE_WAY["volumes"], "a collected edition", "a wished edition")
IN_THE_WAY["series"] = (*IN_THE_WAY["editions"], "a reading status")
ENTRY = {"volumes": SPY_1, "editions": SPY_DE, "series": SPY}


@pytest.mark.parametrize("path", ["/api/admin/catalog/{}/{}", "/api/{}/{}"], ids=["overview", "dialog"])
@pytest.mark.parametrize("kind, use", [(kind, use) for kind, uses in IN_THE_WAY.items() for use in uses])
def test_what_any_account_uses_is_not_deleted(admin, client, kind, use, path):
    assert USES[use](client).status_code in (200, 201)
    before = contents()
    assert admin.delete(path.format(kind, ENTRY[kind])).status_code == 409
    assert contents() == before


@pytest.mark.parametrize("path", ["/api/admin/catalog/{}/{}", "/api/{}/{}"], ids=["overview", "dialog"])
@pytest.mark.parametrize("kind, left", [
    ("volumes", ([AOT, FRIEREN, SPY], 5, 14)), ("editions", ([AOT, FRIEREN, SPY], 4, 12)), ("series", ([AOT, FRIEREN], 4, 12)),
])
def test_an_unused_entry_goes_with_what_is_under_it_and_nothing_else(admin, client, kind, left, path):
    client.post("/api/collection", json={"volume_id": 8})
    client.post(f"/api/volumes/{SPY_1}/prices", json={"amount": 9})
    client.post("/api/volumes/8/prices", json={"amount": 8})
    assert admin.delete(path.format(kind, ENTRY[kind])).get_json() == {"deleted": True}
    assert admin.delete(path.format(kind, ENTRY[kind])).status_code == 404
    assert ([row["id"] for row in query("SELECT id FROM series ORDER BY id")], query("SELECT COUNT(*) n FROM editions")[0]["n"],
            query("SELECT COUNT(*) n FROM volumes")[0]["n"]) == left
    assert [row["volume_id"] for row in query("SELECT volume_id FROM price_observations")] == [8] and orphans() == []


def test_tidying_up_is_for_admins(client):
    before = contents()
    assert merge(client, "volumes", SPY_1, SPY_2).status_code == 403
    for kind, entry_id in ENTRY.items():
        assert client.delete(f"/api/admin/catalog/{kind}/{entry_id}").status_code == 403
        assert client.delete(f"/api/{kind}/{entry_id}").status_code == 403, "somebody else entered it"
    assert contents() == before


def test_the_sso_secret_never_leaves_the_server_and_survives_a_save_without_it(admin):
    settings = {"enabled": True, "client_id": "ophir", "client_secret": "sehr-geheim", "discovery_url": "https://idp.example.test/.well-known", "account_matching": "manual"}
    assert admin.post("/api/admin/oauth", json=settings).status_code == 200
    shown = admin.get("/api/admin/oauth")
    assert "sehr-geheim" not in shown.get_data(as_text=True) and shown.get_json()["client_secret_set"] is True
    assert admin.post("/api/admin/oauth", json={**settings, "client_secret": "", "provider_name": "Anmeldung"}).status_code == 200
    with ophir_mangas.app.app_context():
        stored = ophir_mangas.auth.resolve_oauth_config()
    assert (stored["client_secret"], stored["provider_name"]) == ("sehr-geheim", "Anmeldung")
    assert admin.post("/api/admin/oauth", json={**settings, "account_matching": "irgendwie"}).status_code == 400
    assert login(ADMIN).get("/api/admin/oauth").get_json()["account_matching"] == "manual"
