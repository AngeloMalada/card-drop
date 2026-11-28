import json

import card_names as c
import paths

DB = {"Pot of Greed": [["MP25-EN050", "2025 Mega-Pack Tin", "Prismatic Secret Rare"],
                       ["MP25-EN050", "2025 Mega-Pack Tin", "Quarter Century Secret Rare"],
                       ["LOB-EN119", "Legend of Blue Eyes White Dragon", "Rare"]],
      "Old Entry": [["SDK-001", "Starter Deck: Kaiba"]]}  # an entry without a rarity still works


def test_cache_file_is_v4():
    assert paths.DB_CACHE.name == "cards_db_v4.json"


def test_download_keeps_rarity(tmp_path, monkeypatch):
    cache = tmp_path / "cards_db_v4.json"
    monkeypatch.setattr(c, "DB_CACHE", cache)
    monkeypatch.setattr(c, "_db", None)
    data = {"data": [{"id": 1, "name": "Pot of Greed", "card_images": [{"id": 55144522}],
                      "card_sets": [{"set_code": "MP25-EN050", "set_name": "2025 Mega-Pack Tin",
                                     "set_rarity": "Prismatic Secret Rare"}]}]}

    class Resp:
        def json(self):
            return data
    monkeypatch.setattr(c.requests, "get", lambda url, timeout: Resp())
    c._load_db()
    assert json.loads(cache.read_text())["sets"]["Pot of Greed"] == [["MP25-EN050", "2025 Mega-Pack Tin",
                                                                      "Prismatic Secret Rare"]]


def test_rarities_for_set_code_any_language(monkeypatch):
    monkeypatch.setattr(c, "_db", DB)
    assert c.rarities_for("Pot of Greed", "MP25-DE050") == ["Prismatic Secret Rare", "Quarter Century Secret Rare"]
    assert c.rarities_for("Pot of Greed", "LOB-EN119") == ["Rare"]
    assert c.rarities_for("Pot of Greed", "") == []
    assert c.rarities_for("Old Entry", "SDK-001") == []


def test_set_lookups_accept_rarity_entries(monkeypatch):
    monkeypatch.setattr(c, "_db", DB)
    monkeypatch.setattr(c, "_by_code", None)
    assert c.find_set("Pot of Greed", [("LOB-EN119", 0, 0, 0)]) == ("Legend of Blue Eyes White Dragon", "LOB-EN119")
    assert c.find_set("Old Entry", []) == ("Starter Deck: Kaiba", "")
    assert ("Pot of Greed", "2025 Mega-Pack Tin", "MP25-EN050") in c.cards_from_code([("MP25-EN050", 0, 0, 0)])
    monkeypatch.setattr(c, "_by_code", None)
