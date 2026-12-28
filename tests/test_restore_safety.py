"""Restoring a backup is the one step that rewrites a whole account at once: what comes back is what
was saved, a restore that fails changes nothing, nobody else's rows are touched, and taking it back
really takes it back."""
import copy
import csv
import io
import json
import sqlite3

import pytest

from conftest import ADMIN, AOT, AOT_DE, AOT_JA, FRIEREN, FRIEREN_DE, FRIEREN_EN, SPY, SPY_DE, default_list, login, ophir_mangas, query

WRITTEN_BY_A_RESTORE = ("series", "editions", "volumes", "collection_entries", "preorders", "preorder_events", "watchlists", "watchlist_entries",
                        "volume_reads", "series_reading", "collected_editions", "import_operations")
OWN = ("collection_entries", "preorders", "watchlists", "volume_reads", "series_reading", "collected_editions")   # with a user_id
LIMITED, GUIDE = 6, 14   # Attack on Titan 5 Limited Edition, and a special volume without a number


def contents(tables=WRITTEN_BY_A_RESTORE):
    """Every row of the tables a restore writes to."""
    return {table: query(f"SELECT * FROM {table} ORDER BY 1, 2") for table in tables}


def fill(client):
    """An account with a bit of everything, in the spellings that tend to get lost on the way."""
    client.patch(f"/api/series/{AOT}", json={"description": "Zeile 1\nZeile 2", "source_url": "https://example.test/aot?a=1&b=2", "attributes": {"Anime": "4 Staffeln, 2013"}})
    client.patch(f"/api/editions/{SPY_DE}", json={"label": "Perfect Edition", "description": "Größer – mit Farbseiten", "source_url": "https://example.test/spy"})
    client.patch(f"/api/volumes/{LIMITED}", json={"title": "Schuber", "pages": 194, "description": "mit Postkarten", "attributes": {"Beilage": "3 Karten; 1 Poster"}})
    client.post("/api/collection", json={"volume_id": LIMITED, "quantity": 2, "condition": "reading_marks", "first_printing": True, "extras": "Postkarte, Poster",
                                         "purchase_price": "1.299,99", "purchased_at": "2024-02-29", "shop": 'Laden "Süd"', "location": "Regal $1",
                                         "notes": "Kratzer; links\nSchuber fehlt – 🎀"})
    client.post("/api/collection", json={"volume_id": GUIDE, "purchased_at": "2025"})
    moved = client.post("/api/preorders", json={"volume_id": 11, "shop": "Shop A", "order_number": "A-1", "ordered_at": "2025-11-30", "price": 14,
                                                "shipping": 3.5, "paid": 10, "expected_release": "2099-02", "notes": "Anzahlung überwiesen"}).get_json()
    client.patch(f"/api/preorders/{moved['id']}", json={"expected_release": "2099-05"})
    arrived = client.post("/api/preorders", json={"volume_id": 9, "shop": "Shop B", "ordered_at": "2024-03-01", "quantity": 3, "price": 21}).get_json()
    client.patch(f"/api/preorders/{arrived['id']}", json={"status": "delivered", "delivered_at": "2024-08-15", "tracking": "DE123"})
    client.post("/api/preorders", json={"volume_id": 12, "status": "cancelled", "shop": "Shop C", "ordered_at": "2023-01"})
    client.post(f"/api/watchlists/{default_list(client)}/volumes", json={"volume_id": 8, "target_price": "4,95", "note": "nur neu"})
    grails = client.post("/api/watchlists", json={"name": "Größte Wünsche"}).get_json()["id"]
    client.post(f"/api/watchlists/{grails}/volumes", json={"volume_id": 13})
    client.post(f"/api/watchlists/{grails}/editions", json={"edition_id": FRIEREN_EN, "note": "anfangen"})
    for volume_id, day in ((1, "2024-01-05"), (2, "2024-01-06"), (15, "2025-06-01")):
        client.put(f"/api/volumes/{volume_id}/read", json={"read_at": day})
    client.put(f"/api/series/{FRIEREN}/reading", json={"status": "paused"})
    client.put(f"/api/editions/{AOT_DE}/collecting")
    for table in ("collection_entries", "preorders", "watchlist_entries"):
        query(f"UPDATE {table} SET created_at='2024-01-0' || id || 'T08:00:00+00:00'")   # entered long before the restore
    query("UPDATE series_reading SET updated_at='2024-02-0' || series_id || 'T08:00:00+00:00'")
    query("UPDATE collected_editions SET created_at='2024-03-01T08:00:00+00:00'")
    return client.get("/api/export.json").get_json()


def comparable(backup):
    """What a backup says about the account, whatever ids the instance gave the catalogue's entries."""
    series = {item["ref"]: item["title"] for item in backup["series"]}
    editions = {item["ref"]: (series[item["series_ref"]], item["language"], item["publisher"], item["label"]) for item in backup["editions"]}
    volumes = {item["ref"]: (*editions[item["edition_ref"]], item["number"], item["title"], item["variant"]) for item in backup["volumes"]}

    def named(row):
        row = {key: value for key, value in row.items() if key not in ("ref", "market_value")}
        for key, names in (("series_ref", series), ("edition_ref", editions), ("volume_ref", volumes)):
            if row.get(key) is not None:
                row[key] = names[row[key]]
        return row

    def catalogue(part):
        return sorted((named(item) for item in backup[part]), key=lambda item: json.dumps(item, sort_keys=True))
    return {
        **{part: catalogue(part) for part in ("series", "editions", "volumes", "reads", "reading", "collecting")},
        **{part: [named(row) for row in backup[part]] for part in ("collection", "preorders")},
        "watchlists": [{**item, "entries": [named(entry) for entry in item["entries"]]} for item in backup["watchlists"]],
    }


def empty_instance():
    for table in ("collection_entries", "watchlist_entries", "preorders", "volume_reads", "series_reading", "collected_editions", "volumes", "editions", "series"):
        query(f"DELETE FROM {table}")


def apply(client, backup, strategy="add"):
    return client.post("/api/import/json/apply", json={"data": backup, "strategy": strategy})


def undo(client, answer):
    return client.post(f"/api/import/{answer.get_json()['operation_id']}/undo", json={})


def small(series="Neue Reihe", number=1, **parts):
    """A backup with one series, one edition and one volume (ref 1 each)."""
    return {"format": "ophir-mangas-backup", "series": [{"ref": 1, "title": series}], "editions": [{"ref": 1, "series_ref": 1, "publisher": "Carlsen"}],
            "volumes": [{"ref": 1, "edition_ref": 1, "number": number}], **parts}


# ---- complete ------------------------------------------------------------------------------------

# What only this instance knows, or what the backup says in another place.
NOT_IN_A_BACKUP = {"id", "user_id", "series_id", "edition_id", "volume_id", "list_id", "preorder_id", "created_by", "image_key"}


def test_a_backup_holds_every_column_of_every_row(client):
    """A column added later is easily forgotten in the export, and missed only after a restore."""
    backup = fill(client)
    saved = {"series": backup["series"], "editions": backup["editions"], "volumes": backup["volumes"], "collection_entries": backup["collection"],
             "preorders": backup["preorders"], "watchlist_entries": [entry for item in backup["watchlists"] for entry in item["entries"]],
             "volume_reads": backup["reads"], "series_reading": backup["reading"], "collected_editions": backup["collecting"]}
    for table, entries in saved.items():
        rows = query(f"SELECT * FROM {table} ORDER BY 1, 2")
        stamps = {"updated_at"} if table != "series_reading" else set()
        if table in ("series", "editions", "volumes"):
            refs, stamps = {entry["ref"] for entry in entries}, {"created_at", "updated_at"}
            rows = [{**row, **({"attributes": json.loads(row["attributes"])} if "attributes" in row else {})} for row in rows if row["id"] in refs]
        wanted = [{key: value for key, value in row.items() if key not in NOT_IN_A_BACKUP | stamps} for row in rows]
        assert [{key: entry.get(key, "missing") for key in wanted[0]} for entry in entries] == wanted, table


def test_a_backup_put_on_an_empty_instance_comes_out_the_same(client):
    backup = fill(client)
    empty_instance()
    other = login(ADMIN)
    assert apply(other, backup).status_code == 200
    assert comparable(other.get("/api/export.json").get_json()) == comparable(backup)


def test_replacing_with_the_own_backup_ends_where_it_started_however_often(client):
    backup, catalogue = fill(client), contents(("series", "editions", "volumes"))
    for _ in range(2):
        assert apply(client, backup, "replace").status_code == 200
    assert comparable(client.get("/api/export.json").get_json()) == comparable(backup)
    assert contents(("series", "editions", "volumes")) == catalogue, "nothing is created or changed in the catalogue"


def test_what_is_only_read_followed_or_collected_is_saved_with_its_entries(client):
    """None of it is owned, ordered or wished for, and nothing else in the backup names it."""
    client.put("/api/volumes/8/read", json={"read_at": "2024-01-05"})
    client.put(f"/api/series/{SPY}/reading", json={"status": "planned"})
    client.put(f"/api/editions/{AOT_JA}/collecting")
    backup = client.get("/api/export.json").get_json()
    assert {item["ref"] for item in backup["series"]} == {AOT, FRIEREN, SPY} and {item["ref"] for item in backup["editions"]} == {AOT_JA, FRIEREN_DE}
    empty_instance()
    assert apply(client, backup).status_code == 200
    assert comparable(client.get("/api/export.json").get_json()) == comparable(backup)


def test_a_volume_known_by_its_isbn_is_not_added_again(client):
    """The backup calls its edition something else; the ISBN says that it is the same book."""
    backup = small("Titan", 5, collection=[{"volume_ref": 1}])
    backup["volumes"][0]["isbn"] = "9783551799050"
    assert apply(client, backup).get_json()["volumes_created"] == 0
    assert query("SELECT volume_id FROM collection_entries") == [{"volume_id": 5}]


def test_a_new_series_does_not_end_up_in_another_ones_edition(client):
    """Nearly every series at Carlsen has a German paperback edition with a volume 1."""
    backup = small(collection=[{"volume_ref": 1}])
    backup["editions"][0].update(language="de", format="Taschenbuch")
    assert apply(client, backup).status_code == 200
    assert query("""SELECT s.title FROM collection_entries c JOIN volumes v ON v.id=c.volume_id JOIN editions e ON e.id=v.edition_id
                    JOIN series s ON s.id=e.series_id""") == [{"title": "Neue Reihe"}]


def test_a_hand_made_backup_restores_with_the_defaults(client):
    answer = apply(client, small(collection=[{"volume_ref": 1}], preorders=[{"volume_ref": 1, "shop": "Shop A"}]))
    assert answer.status_code == 200, answer.get_json()
    edition = query("SELECT * FROM editions WHERE id > 5")[0]
    assert (edition["language"], edition["currency"], edition["list_price"], edition["created_by"]) == ("de", "EUR", None, 1)
    assert [(row["quantity"], row["condition"], row["first_printing"], row["purchase_price"]) for row in query("SELECT * FROM collection_entries")] == [(1, "new", 0, None)]
    assert [(row["status"], row["quantity"], row["paid"], row["price"]) for row in query("SELECT * FROM preorders")] == [("ordered", 1, 0, None)]


# ---- all or nothing ------------------------------------------------------------------------------

def with_extra(backup, part, row):
    broken = copy.deepcopy(backup)
    broken["series"].append({"ref": "neu", "title": "Neue Reihe"})
    broken["editions"].append({"ref": "neu", "series_ref": "neu", "publisher": "Carlsen"})
    broken["volumes"].append({"ref": "neu", "edition_ref": "neu", "number": 1})
    (broken["watchlists"][-1]["entries"] if part == "watchlists" else broken[part]).append(row)
    return broken


@pytest.mark.parametrize("part, row", [
    ("preorders", {"volume_ref": "neu", "status": "verschollen"}),
    ("preorders", {"volume_ref": "neu", "ordered_at": "gestern"}),
    ("collection", {"volume_ref": "neu", "quantity": 0}),
    ("collection", {"volume_ref": "fehlt"}),
    ("reads", {"volume_ref": "fehlt"}),
    ("reading", {"series_ref": "fehlt", "status": "reading"}),
    ("collecting", {"edition_ref": "fehlt"}),
    ("watchlists", {"volume_ref": "fehlt"}),
    ("watchlists", {"edition_ref": "fehlt"}),
])
def test_one_wrong_row_at_the_end_leaves_the_account_as_it_was(client, part, row):
    backup = fill(client)
    before = contents()
    answer = apply(client, with_extra(backup, part, row), "replace")
    assert answer.status_code == 400 and answer.get_json()["error"]
    assert contents() == before


def test_a_disk_that_fills_up_during_a_restore_costs_nothing(client, monkeypatch):
    """SQLite itself gives up in the middle: the old collection is already deleted by then, but only
    inside the transaction. With room again, the same restore goes through."""
    backup = fill(client)
    backup["collection"] += [{"volume_ref": 1, "notes": "x" * 2000} for _ in range(400)]
    before, connect = contents(), sqlite3.connect

    def connect_without_room(*args, **kwargs):
        connection = connect(*args, **kwargs)
        connection.execute("PRAGMA max_page_count=1")   # never less than the file has: it cannot grow any more
        return connection
    with monkeypatch.context() as patch:
        patch.setattr(sqlite3, "connect", connect_without_room)
        assert apply(client, backup, "replace").status_code == 500
    assert contents() == before
    assert apply(client, backup, "replace").get_json()["collection"] == len(backup["collection"])


# ---- next to what is there ----------------------------------------------------------------------

def test_a_restore_changes_nothing_the_account_has_already(client):
    """Reading statuses, read marks, collected editions and wishes: the current ones stay."""
    backup = fill(client)
    client.put(f"/api/series/{FRIEREN}/reading", json={"status": "dropped"})
    client.patch(f"/api/watchlists/{default_list(client)}/volumes/8", json={"target_price": 3, "note": "gebraucht reicht"})
    query("UPDATE volume_reads SET read_at='2020-01-01'")
    query("UPDATE collected_editions SET created_at='2020-01-01T08:00:00+00:00'")
    tables = ("watchlist_entries", "volume_reads", "series_reading", "collected_editions")
    before = contents(tables)
    answer = apply(client, backup)
    assert contents(tables) == before
    assert undo(client, answer).status_code == 200
    assert contents(tables) == before, "and they stay when the restore is taken back"


def test_orders_of_the_same_day_are_told_apart_by_their_number(client):
    for number in ("A-1", "A-2"):
        client.post("/api/preorders", json={"volume_id": 12, "shop": "Shop A", "ordered_at": "2025-11-30", "order_number": number})
    apply(login(ADMIN), client.get("/api/export.json").get_json())
    assert [row["order_number"] for row in query("SELECT order_number FROM preorders WHERE user_id=2 ORDER BY id")] == ["A-1", "A-2"]


def test_wishes_that_are_there_already_keep_their_target_and_outlast_the_undo(client):
    own = default_list(client)
    client.patch(f"/api/watchlists/{own}", json={"name": "Meine Wünsche"})
    client.post(f"/api/watchlists/{own}/volumes", json={"volume_id": 1, "target_price": 5, "note": "gebraucht"})
    client.post(f"/api/watchlists/{own}/volumes", json={"volume_id": 8})
    client.post(f"/api/watchlists/{own}/editions", json={"edition_id": SPY_DE, "note": "später"})
    client.post("/api/collection", json={"volume_id": 12})
    before = contents()
    backup = client.get("/api/export.json").get_json()
    [wishes] = backup["watchlists"]
    wishes["name"] = "Wunschliste"
    wishes["entries"] = [{"volume_ref": 1, "target_price": 4}, {"volume_ref": 8, "target_price": 2}, {"edition_ref": SPY_DE, "note": "jetzt"},
                         {"volume_ref": 12, "target_price": 3}]
    answer = apply(client, backup)
    assert [(item["id"], item["name"], item["count"]) for item in client.get("/api/watchlists").get_json()] == [(own, "Meine Wünsche", 4)], "one default list"
    assert [(row["volume_id"], row["edition_id"], row["target_price"], row["note"]) for row in query("SELECT * FROM watchlist_entries ORDER BY id")] == [
        (1, None, 5, "gebraucht"), (8, None, None, ""), (None, SPY_DE, None, "später"), (12, None, 3, "")]
    assert undo(client, answer).status_code == 200
    after = contents()
    assert {table: after[table] for table in after if table != "import_operations"} == {table: before[table] for table in before if table != "import_operations"}


def test_a_restore_that_is_taken_back_leaves_no_trace(client):
    backup = fill(client)
    empty = login(ADMIN)
    before = {table: rows for table, rows in contents().items() if table != "import_operations"}
    extended = with_extra(backup, "collection", {"volume_ref": "neu"})
    extended["reading"].append({"series_ref": "neu", "status": "planned"})
    extended["collecting"].append({"edition_ref": "neu"})
    answer = apply(empty, extended)
    assert query("SELECT title FROM series ORDER BY id DESC LIMIT 1") == [{"title": "Neue Reihe"}]
    assert undo(empty, answer).status_code == 200
    assert {table: rows for table, rows in contents().items() if table != "import_operations"} == before


# ---- accounts ------------------------------------------------------------------------------------

def test_restore_and_undo_leave_every_other_account_alone(client, admin):
    backup = fill(client)
    apply(admin, backup)

    def others():
        return [query(f"SELECT * FROM {table} WHERE user_id=2 ORDER BY 1, 2") for table in OWN]
    before = others()
    assert all(before)
    client.delete("/api/volumes/1/read")
    client.put(f"/api/series/{FRIEREN}/reading", json={"status": ""})
    client.delete(f"/api/editions/{AOT_DE}/collecting")
    answer = apply(client, {**backup, "collection": []}, "replace")
    assert others() == before
    assert undo(client, answer).status_code == 200
    assert others() == before


def test_a_restore_is_taken_back_once_and_only_by_its_account(client, admin):
    answer = apply(client, fill(client), "replace")
    before = contents()
    assert undo(admin, answer).status_code == 404
    assert contents() == before
    assert undo(client, answer).status_code == 200
    after = contents()
    assert undo(client, answer).status_code == 400
    assert contents() == after, "a second undo must not put the old copies back twice"


def test_restores_are_taken_back_from_the_newest_on(client, admin):
    """The older one's rows may be what the newer one found there."""
    first, second = apply(client, small("Reihe 1")), apply(client, small("Reihe 2"))
    apply(admin, small("Reihe 3"))
    before = contents()
    assert undo(client, first).status_code == 400
    assert contents() == before
    assert [undo(client, answer).status_code for answer in (second, first)] == [200, 200], "another account's restore is not in the way"
    assert [row["title"] for row in query("SELECT title FROM series WHERE title LIKE 'Reihe %'")] == ["Reihe 3"]


@pytest.mark.parametrize("use", [
    lambda admin, ids: admin.post("/api/collection", json={"volume_id": ids["volumes"]}),
    lambda admin, ids: admin.put(f"/api/volumes/{ids['volumes']}/read", json={}),
    lambda admin, ids: admin.put(f"/api/editions/{ids['editions']}/collecting"),
    lambda admin, ids: admin.put(f"/api/series/{ids['series']}/reading", json={"status": "planned"}),
    lambda admin, ids: admin.post(f"/api/editions/{ids['editions']}/volumes", json={"from": 2, "to": 2}),
], ids=["copy", "read mark", "collected", "reading status", "another volume"])
def test_restored_catalogue_entries_somebody_else_uses_by_now_stay(client, admin, use):
    answer = apply(client, small(collection=[{"volume_ref": 1}]))
    ids = {table: query(f"SELECT MAX(id) id FROM {table}")[0]["id"] for table in ("series", "editions", "volumes")}
    assert use(admin, ids).status_code in (200, 201)
    others = {table: query(f"SELECT * FROM {table} WHERE user_id=2") for table in OWN}
    assert undo(client, answer).status_code == 200
    assert {table: query(f"SELECT * FROM {table} WHERE user_id=2") for table in OWN} == others
    assert query("SELECT COUNT(*) n FROM series WHERE title='Neue Reihe'") == [{"n": 1}]
    assert query("PRAGMA foreign_key_check") == []


def test_copies_come_back_without_a_preorder_deleted_in_the_meantime(client):
    preorder = client.post("/api/preorders", json={"volume_id": 12, "status": "delivered"}).get_json()
    answer = apply(client, {"format": "ophir-mangas-backup"}, "replace")
    client.delete(f"/api/preorders/{preorder['id']}")
    assert undo(client, answer).status_code == 200
    assert [(row["volume_id"], row["preorder_id"]) for row in query("SELECT * FROM collection_entries")] == [(12, None)]


# ---- what a restore still gets wrong -------------------------------------------------------------

def test_two_alike_preorders_both_come_back(client):
    client.post("/api/preorders", json={"volume_id": 12, "status": "delivered", "ordered_at": "", "price": 7, "notes": "Erstauflage"})
    client.post("/api/preorders", json={"volume_id": 12, "status": "paid", "ordered_at": "", "price": 8, "notes": "Nachdruck"})
    other = login(ADMIN)
    apply(other, client.get("/api/export.json").get_json())
    assert [row["notes"] for row in query("SELECT notes FROM preorders WHERE user_id=2 ORDER BY id")] == ["Erstauflage", "Nachdruck"]


def test_the_one_of_two_alike_preorders_that_is_still_there_is_not_added_again(client):
    first, _ = [client.post("/api/preorders", json={"volume_id": 12, "price": price, "notes": notes}).get_json()["id"] for price, notes in ((7, "Erstauflage"), (8, "Nachdruck"))]
    backup = client.get("/api/export.json").get_json()
    client.delete(f"/api/preorders/{first}")
    assert apply(client, backup).get_json()["preorders_skipped"] == 1
    assert sorted(row["notes"] for row in query("SELECT notes FROM preorders")) == ["Erstauflage", "Nachdruck"]
    assert apply(client, backup).get_json()["preorders_skipped"] == 2, "restored again, both are found"


def test_copies_of_lookalikes_stay_with_their_own_volume(client):
    bonus = client.post("/api/volumes", json={"edition_id": AOT_DE, "number": 1, "variant": "Messe-Ausgabe", "isbn": "9783551799012", "force": True}).get_json()["id"]
    client.post("/api/collection", json={"volume_id": 1, "notes": "Standard"})
    client.post("/api/collection", json={"volume_id": bonus, "notes": "Messe"})
    apply(client, client.get("/api/export.json").get_json(), "replace")
    assert {row["notes"]: row["volume_id"] for row in query("SELECT * FROM collection_entries")} == {"Standard": 1, "Messe": bonus}


def test_a_copy_goes_to_the_lookalike_with_the_same_details(client):
    def create(variant):
        return client.post("/api/volumes", json={"edition_id": AOT_DE, "number": 5, "variant": variant, "isbn": "9783551799050", "force": True}).get_json()["id"]
    create("Schuber")
    signed = create("Signiert")
    client.post("/api/collection", json={"volume_id": signed, "notes": "teuer"})
    apply(client, client.get("/api/export.json").get_json(), "replace")
    assert [row["volume_id"] for row in query("SELECT volume_id FROM collection_entries")] == [signed]


def test_a_lookalike_the_catalogue_does_not_have_is_created(client):
    client.post("/api/collection", json={"volume_id": LIMITED, "notes": "Limitiert"})
    client.post("/api/collection", json={"volume_id": 5, "notes": "Standard"})
    query("UPDATE volumes SET isbn='9783551799050' WHERE id=?", (LIMITED,))
    backup = client.get("/api/export.json").get_json()
    query("DELETE FROM collection_entries")
    query("DELETE FROM volumes WHERE id=?", (LIMITED,))
    assert client.post("/api/import/json/preview", json={"data": backup}).get_json()["volumes_new"] == 1
    assert apply(client, backup).get_json()["volumes_created"] == 1
    owned = {row["notes"]: row for row in query("SELECT c.notes,c.volume_id,v.variant FROM collection_entries c JOIN volumes v ON v.id=c.volume_id")}
    assert owned["Standard"]["volume_id"] == 5 and owned["Limitiert"]["variant"] == "Limited Edition"
    assert apply(client, backup).get_json()["volumes_created"] == 0, "restored again, both are found"


def test_two_series_of_the_same_title_keep_their_own_volumes(client):
    second = client.post("/api/series", json={"title": "Spy x Family", "authors": "Jemand anderes", "force": True}).get_json()["id"]
    edition = client.post("/api/editions", json={"series_id": second, "publisher": "Kazé", "language": "de", "format": "Taschenbuch"}).get_json()["id"]
    volume = client.post("/api/volumes", json={"edition_id": edition, "number": 1}).get_json()["id"]
    client.post("/api/collection", json={"volume_id": volume, "notes": "zweite"})
    client.post("/api/collection", json={"volume_id": 12, "notes": "erste"})
    answer = apply(client, client.get("/api/export.json").get_json(), "replace").get_json()
    assert (answer["series_created"], answer["editions_created"], answer["volumes_created"]) == (0, 0, 0)
    assert {row["notes"]: row["volume_id"] for row in query("SELECT * FROM collection_entries")} == {"zweite": volume, "erste": 12}


def test_replaced_copies_of_a_merged_volume_come_back_to_the_other(client, admin):
    double = client.post("/api/volumes", json={"edition_id": SPY_DE, "number": 9}).get_json()["id"]
    client.post("/api/collection", json={"volume_id": double, "notes": "wertvoll"})
    answer = apply(client, {"format": "ophir-mangas-backup", "series": [], "editions": [], "volumes": [], "collection": []}, "replace")
    assert admin.post("/api/admin/catalog/merge", json={"kind": "volumes", "source": double, "target": 12}).status_code == 200
    assert "skipped" not in undo(client, answer).get_json()
    assert query("SELECT volume_id,notes FROM collection_entries") == [{"volume_id": 12, "notes": "wertvoll"}]


def test_the_rest_of_a_replaced_collection_comes_back_when_a_volume_is_gone(client):
    gone = client.post("/api/volumes", json={"edition_id": AOT_DE, "number": 99}).get_json()["id"]
    client.post("/api/collection", json={"volume_id": gone})
    client.post("/api/collection", json={"volume_id": 1, "notes": "wertvoll"})
    answer = apply(client, {"format": "ophir-mangas-backup"}, "replace")
    client.delete(f"/api/volumes/{gone}")
    taken_back = undo(client, answer)
    assert taken_back.status_code == 200 and taken_back.get_json()["skipped"] == 1
    assert "wertvoll" in [row["notes"] for row in query("SELECT notes FROM collection_entries")]


def test_two_replacing_restores_are_taken_back_one_after_the_other(client):
    client.post("/api/collection", json={"volume_id": 1, "notes": "ursprünglich"})
    answers = [apply(client, small("Spy x Family", collection=[{"volume_ref": 1, "notes": note}]), "replace") for note in ("Sicherung 1", "Sicherung 2")]
    for answer in reversed(answers):
        assert undo(client, answer).status_code == 200
    assert [row["notes"] for row in query("SELECT notes FROM collection_entries")] == ["ursprünglich"]


def test_market_values_come_back_with_the_volumes(client):
    client.post("/api/collection", json={"volume_id": LIMITED})
    client.post(f"/api/volumes/{LIMITED}/prices", json={"amount": 60})
    backup = client.get("/api/export.json").get_json()
    query("DELETE FROM price_observations")
    empty_instance()
    apply(client, backup)
    assert [row["amount"] for row in query("SELECT amount FROM price_observations")] == [60]


def test_a_market_value_the_catalogue_has_is_not_replaced(client):
    client.post("/api/collection", json={"volume_id": LIMITED})
    client.post(f"/api/volumes/{LIMITED}/prices", json={"amount": 60})
    backup = client.get("/api/export.json").get_json()
    client.post(f"/api/volumes/{LIMITED}/prices", json={"amount": 70})
    apply(client, backup)
    assert [row["amount"] for row in query("SELECT amount FROM price_observations ORDER BY id")] == [60, 70]


# ---- tables --------------------------------------------------------------------------------------

def rows_of(client, table="export.csv"):
    header, *rows = csv.reader(io.StringIO(client.get(f"/api/{table}").data.decode("utf-8-sig"), newline=""), delimiter=";")
    assert all(len(row) == len(header) for row in rows)
    return [dict(zip(header, row)) for row in rows]


def test_csv_cells_keep_separators_quotes_and_line_breaks(client):
    fill(client)
    rows = rows_of(client)
    assert len(rows) == 3
    limited = next(row for row in rows if row["Variante"] == "Limited Edition")
    assert (limited["Shop"], limited["Notizen"], limited["Kaufpreis (EUR)"], limited["Marktwert (EUR)"], limited["Anzahl"], limited["Zustand"], limited["Extras"]) == \
        ('Laden "Süd"', "Kratzer; links\nSchuber fehlt – 🎀", "1299,99", "", "2", "Mit Lesespuren", "Postkarte, Poster")
    special = next(row for row in rows if row["Titel"] == "Official Guide")
    assert (special["Band"], special["Ausgabe"], special["Erstauflage"], special["Gelesen"]) == ("", "Spy x Family – Perfect Edition", "", "")
    assert [(row["Status"], row["Preis (EUR)"], row["Versand (EUR)"], row["Bezahlt (EUR)"], row["Angekommen"]) for row in rows_of(client, "export/preorders.csv")] == [
        ("Storniert", "7,00", "", "0,00", ""), ("Angekommen", "21,00", "", "0,00", "2024-08-15"), ("Bestellt", "14,00", "3,50", "10,00", "")]


def test_a_gift_costs_nothing_and_an_unknown_price_is_empty(client):
    for price in (0, None):
        client.post("/api/collection", json={"volume_id": 1, "purchase_price": price})
    assert [row["Kaufpreis (EUR)"] for row in rows_of(client)] == ["0,00", ""]


@pytest.mark.parametrize("table", ["export.csv", "export/preorders.csv"])
def test_csv_cells_are_never_formulas(client, table):
    for number, text in enumerate(("=1+1", "+49 123", "-2+3", "@SUM(A1)")):
        volume = client.post("/api/volumes", json={"edition_id": AOT_DE, "number": 90 + number, "variant": text}).get_json()["id"]
        client.post("/api/collection", json={"volume_id": volume, "notes": text})
        client.post("/api/preorders", json={"volume_id": volume, "notes": text})
    rows = rows_of(client, table)
    assert len(rows) == 4
    assert [cell for row in rows for cell in row.values() if cell.startswith(("=", "+", "-", "@"))] == []


def test_the_download_is_a_json_file_in_plain_utf_8(client):
    fill(client)
    answer = client.get("/api/export.json")
    assert "attachment; filename=ophir-mangas-backup-" in answer.headers["Content-Disposition"]
    assert "Größte Wünsche" in answer.data.decode("utf-8"), "readable, not escaped"
    assert json.loads(answer.data)["watchlists"][1]["name"] == "Größte Wünsche"
