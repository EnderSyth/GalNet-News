"""Historical copy must be based only on the evidence that belongs to the save."""
import json
import unittest
import zlib

import combat
import newsroom
from test_story_updates import loss, NAMES


class SavedCopyTests(unittest.TestCase):
    def setUp(self):
        self.desk = newsroom.Newsroom(":memory:")
        self.db = self.desk.db
        self.addCleanup(self.db.close)
        self.desk.run = "before"
        self.desk.frame = dict(time=2460, playerOrganization=NAMES["player"])

    def events(self, batch):
        self.db.executemany("""INSERT INTO events(run, recorded, game_time, kind, subject, before_value, after_value, pending)
                            VALUES (?, 0, ?, ?, ?, '{}', ?, 2)""",
                            ((self.desk.run, e["time"], e["kind"], e["code"], json.dumps(e)) for e in batch))

    def publish(self, end):
        items = []
        for key, item in combat.advance(self.db, self.desk.run, end, self.desk.loss_credits, NAMES):
            self.desk._store(self.desk.run, item, end, key)
            items.append(item)
        self.db.execute("UPDATE events SET pending=0 WHERE pending=2")
        return items

    def save_fight(self):
        self.events([loss(1, asset="station", name="XEN Wharf"), loss(10)])
        first, = self.publish(60)
        self.assertEqual(first["facts"]["angle"], "station")
        self.events([loss(t, kind="hit") for t in range(180, 2400, 180)])
        self.publish(2340)
        self.events([loss(2401, name="XEN K", shipClass="ship_xl", credits=10_000_000)])
        latest, = self.publish(2460)
        self.assertIn("destroyer", latest["title"])
        self.events([loss(2465, kind="hit")])
        self.desk.remember_save("before", "save", 2470)
        return latest

    def restore(self):
        self.desk.run = "after"
        self.desk.frame["time"] = 2470
        self.desk.restore_save("after", "save", 2470)
        self.desk.restore_save("after", "save", 2470)
        self.publish(2520)
        final, = self.publish(2820)
        self.assertEqual(final["facts"]["lastContact"], 2465)
        return final

    def test_older_save_uses_inherited_lead_but_never_edits_parent(self):
        latest = self.save_fight()
        payload, = self.db.execute("SELECT payload FROM saved_combat").fetchone()
        states, tail = json.loads(zlib.decompress(payload))
        states["Reef"].pop("publishedLead")
        self.db.execute("UPDATE saved_combat SET payload=?", (zlib.compress(json.dumps([states, tail]).encode()),))
        parent = self.db.execute("SELECT original FROM articles WHERE run='before'").fetchone()[0]
        final = self.restore()
        self.assertEqual(final["title"], latest["title"])
        self.assertEqual(final["facts"]["headlineAt"], 2401)
        self.assertEqual(self.db.execute("SELECT original FROM articles WHERE run='before'").fetchone()[0], parent)
        self.assertEqual(self.db.execute("SELECT count(*) FROM edition_articles WHERE run='after'").fetchone()[0], 1)

    def test_legacy_freighter_is_reclassified_only_with_matching_observations(self):
        self.events([loss(10, name="PAR Helios E", owner="paranid", shipClass="ship_l",
                          purpose="trade", credits=7_300_000)])
        self.publish(360)
        self.db.execute("""UPDATE articles SET original=json_set(original, '$.copyVersion', 1, '$.facts.capitals', 1)""")
        shown, = self.desk.edition()["news"]
        self.assertEqual((shown["facts"]["capitals"], shown["importance"]), (0, "Notable"))
        stored = self.db.execute("SELECT original FROM articles").fetchone()[0]
        self.assertEqual(json.loads(stored)["facts"]["capitals"], 1)
        self.desk._archive_copy.clear()
        self.db.execute("DELETE FROM events")
        old, = self.desk.edition()["news"]
        self.assertEqual(old["facts"]["capitals"], 1)

    def test_frozen_lead_survives_a_later_revision_on_an_abandoned_branch(self):
        latest = self.save_fight()
        self.events([loss(2480, asset="station", name="XEN Shipyard")])
        future, = self.publish(2520)
        self.assertNotEqual(future["title"], latest["title"])
        final = self.restore()
        self.assertEqual(final["title"], latest["title"])
        self.assertEqual(final["facts"]["stations"], 1)
        self.assertEqual(self.db.execute("SELECT count(*) FROM inherited").fetchone()[0], 0)

    def legacy(self, rewrite=None, status="original"):
        f = dict(topic="supply/microchips/territory/teladi", stations=3, sectors=["Reef", "Edge"], current=100,
                 target=1300, incoming=200, uncovered=1000, credits=1500000, previousCredits=1000000,
                 previousTime=400, previousSectors=3, region="territory/teladi", ware="microchips",
                 operators=["teladi"], stationName="TEL Factory", trend="worsened")
        item = dict(tag="Shortage", location="Reef", time=600, channels=["teladi"], facts=f,
                    title="Microchips shortage deepens in 2 sectors", body="Old copy.")
        key = self.db.execute("""INSERT INTO articles(run, recorded, original, model, status, rewrite)
                                 VALUES ('old', 600, ?, '', ?, ?)""", (json.dumps(item), status, rewrite)).lastrowid
        self.db.execute("INSERT INTO inherited VALUES (?, 'before')", (key,))
        return item

    def test_old_supply_recomposed_once_from_saved_totals(self):
        original = self.legacy()
        shown, = self.desk.edition()["news"]
        self.assertIn("50%", shown["title"])
        self.assertIn("TEL Factory", shown["body"])
        self.assertEqual(shown["time"], original["time"])
        self.assertEqual(self.desk.edition()["news"], [shown])
        self.assertEqual(json.loads(self.db.execute("SELECT original FROM articles").fetchone()[0]), original)

    def test_imported_and_rewritten_copy_is_preserved(self):
        self.legacy(status="source")
        self.legacy(json.dumps(dict(title="Editor", body="Edited.")), "rewritten")
        edited, imported = self.desk.edition()["news"]
        self.assertEqual(edited["body"], "Edited.")
        self.assertEqual(edited["original"]["body"], "Old copy.")
        self.assertEqual(imported["body"], "Old copy.")

    def test_old_mobilization_and_survival_boilerplate_are_hidden_only_in_the_reader(self):
        notice = dict(tag="Defence", sourceKey="log/1", title="Argon Federation mobilizes in Reef",
                      body="X4 reported a defensive operation by Argon Federation in Reef.",
                      channels=["argon"], time=200, location="Reef")
        saved = dict(tag="Battle", title="Argon Federation and Xenon clash in Reef",
                     body="No losses confirmed.", time=100, location="Reef", channels=["argon", "xenon"],
                     facts=dict(underFireByOwner={"argon": 2}), notes=["At least two Argon ships came under fire "
                         "and survived the reported fighting.", "Crew count unknown."])
        self.db.executemany("INSERT INTO articles(run, recorded, original, status) VALUES ('before', 200, ?, ?)",
                            [(json.dumps(notice), "source"), (json.dumps(saved), "original")])
        shown, = self.desk.edition()["news"]
        self.assertEqual(shown["notes"], ["Crew count unknown."])
        self.assertEqual(shown["facts"]["underFireByOwner"], {"argon": 2})
        self.assertEqual(shown["title"], "Argon and Xenon clash in Reef")
        self.assertEqual([json.loads(s) for s, in self.db.execute("SELECT original FROM articles ORDER BY id")],
                         [notice, saved])

    def test_unverifiable_ledger_does_not_replace_original(self):
        old = dict(tag="Trade", time=100, location="Reef", channels=["teladi"], title="Legacy warning",
                   body="Three ships lost.", facts=dict(start=50, topic="trade/Reef", ships=3, credits=5000000))
        self.db.execute("""INSERT INTO articles(run, recorded, original, model, status)
                           VALUES ('before',100,?,'','original')""", (json.dumps(old),))
        shown, = self.desk.edition()["news"]
        self.assertEqual(shown["body"], old["body"])
