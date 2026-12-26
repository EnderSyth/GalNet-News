import re
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

import collection
import history
import industry
import strategy
from newsroom import Newsroom
from test_newsroom import sample


STATION = b'<component class="station" owner="boron"><construction><entry id="[0xA]" index="1"/></construction>'
MODULE = b'<component class="production" construction="[0xA]"><production state="producing"><queue ware="hullparts"/></production></component>'
BEGIN = "resource|begin|1|1|10|10|8|6|6|6"
LINE = "factory|A-1|boron|hullparts|wait|3|refinedmetals,graphene,graphene"


class StationScriptTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = Path(__file__).resolve().parents[1] / "mods/galnet_bridge/md/galnet_watch.xml"
        cls.script = ET.parse(path)
        cls.survey = cls.script.find(".//cue[@name='Survey']/actions")

    def test_rate_roster_uses_complete_station_walk_and_resets_on_load(self):
        scan = self.survey.find(".//find_station[@name='$Stations']")
        self.assertNotIn('known', scan.attrib)
        self.assertEqual(scan.get('space'), '$Sector')
        events = [e.get('param') for e in self.survey.iter("raise_lua_event")
                  if e.get('param', '').startswith("'rates|")]
        self.assertEqual(events, ["'rates|end|%s'.[$RateSites]", "'rates|begin'",
                                 "'rates|site|%s|%s|%s'.[$Station, $Station.idcode, $Station.owner.id]"])
        self.assertIsNotNone(self.script.find(".//cue[@name='OwnershipOnLoad']//remove_value[@name='Watch.$RateSites']"))
        self.assertIsNotNone(self.survey.find(".//set_value[@name='$RateSites'][@exact='0']"))
        self.assertIsNotNone(self.survey.find(".//set_value[@name='$RateSites'][@operation='add']"))

    def test_trade_listener_is_unique_per_sector_and_only_reads_completed_transfers(self):
        guard = self.survey.find(".//do_if[@value='not $MarketSectors.{$SurveySector}?']")
        self.assertEqual(guard.find('signal_cue_instantly').get('cue'), 'FollowMarket')
        self.assertEqual(guard.find('set_value').get('name'), '$MarketSectors.{$SurveySector}')
        events = self.script.findall('.//event_trade_completed')
        self.assertEqual([e.get('space') for e in events], ['$MarketSector'])
        cue = self.script.find(".//cue[@name='MarketDelivery']")
        checks = ' '.join(e.get('value') for e in cue.iter('check_value'))
        for field in ('isorder', 'iswareexchange', 'transferredamount', 'buyer.owner != event.param.seller.owner'):
            self.assertIn(field, checks)
        price = cue.find('./actions/set_value').get('exact')
        for field in ('buyfree', 'sellfree', 'transferredamount * event.param.unitprice'):
            self.assertIn(field, price)

    def test_overflow_only_applies_to_idle_lines_making_a_flagged_product(self):
        report = self.survey.find(".//generate_shortage_reports[@type='class.production']")
        self.assertEqual(report.get("overflow"), "$Surplus")
        self.assertIn("$Full = $Surplus.keys.list", self.survey.find(".//append_to_list[@name='$Lines']").get("exact"))
        # Read the actual priority list in the MD expression. The station's
        # overflow must never override a producing sibling or a pause.
        expr = self.survey.find(".//set_value[@name='$State']").get("exact")
        branches = re.findall(r"if \$Module\.(\w+) then '(\w+)' else ", expr)
        self.assertTrue(expr.endswith("else 'other'"))
        guard = self.survey.find(".//do_if[@value=\"$State == 'other' and not $Module.ispaused\"]")
        products = guard.find("./do_for_each[@name='$Product'][@in='$Module.products.list']")
        match = products.find("./do_if[@value='$Line.$Full.indexof.{$Product}']")
        self.assertEqual(match.find("./set_value[@name='$State']").get('exact'), "'full'")
        for flags, expected in [((), 'full'), (('isproducing',), 'run'), (('iswaitingforresources',), 'wait'),
                                (('ispausedmanually', 'isproducing'), 'paused'), (('ispaused',), 'other'),
                                (('iswaitingforstorage',), 'full')]:
            state = next((s for flag,s in branches if flag in flags), 'other')
            if state == 'other' and 'ispaused' not in flags:
                state = 'full'
            self.assertEqual(state, expected, flags)


class SavedFactories(unittest.TestCase):
    def test_each_recycler_is_one_line_even_when_it_makes_two_products(self):
        reader = industry.Factories()
        for model, products in [('gen', ('hullparts','claytronics')), ('ter', ('siliconcarbide','computronicsubstrate'))]:
            queue = ''.join(f'<item ware="{ware}" method="recycling"/>' for ware in products)
            reader.feed(STATION + MODULE.replace(b' construction=', f' macro="prod_{model}_scrap_recycler_macro" construction='.encode())
                        .replace(b'<queue ware="hullparts"/>', queue.encode()))
        products = reader.owners['boron']['products']
        self.assertEqual(set(products), {'scraprecycler','terranscraprecycler'})
        self.assertEqual([p['counts'] for p in products.values()], [[1,0,0,0,0]] * 2)

    def test_choosing_item_needs_overflow_and_cannot_override_a_pause(self):
        idle = MODULE.replace(b'producing', b'choosingitem')
        full = idle.replace(b'</production>', b'<overflow><ware ware="hullparts"/></overflow></production>')
        reader = industry.Factories()
        reader.feed(STATION + full + idle + full.replace(b'choosingitem"', b'choosingitem" paused="1"')
                    + full.replace(b'choosingitem', b'producing'))
        self.assertEqual(reader.owners['boron']['products']['hullparts']['counts'], [1,0,1,1,1])

    def test_stream_boundaries(self):
        record = STATION + MODULE + b'</component>'
        for n in range(1, len(record)):
            reader = industry.Factories()
            for offset in range(0, len(record), n):
                reader.feed(record[offset:offset+n])
            self.assertEqual(reader.owners['boron']['products']['hullparts']['counts'], [1,0,0,0,0], n)

    def test_pause_precedes_old_state_and_only_owned_built_modules_count(self):
        reader = industry.Factories()
        reader.feed(STATION + MODULE.replace(b'producing"', b'producing" paused="1"')
                    + MODULE.replace(b'production"', b'production" state="wreck"')
                    + MODULE.replace(b'production"', b'production" state="construction"')
                    + MODULE.replace(b'[0xA]', b'[0xB]')
                    + MODULE.replace(b'producing', b'waitingforstorage')
                    + MODULE.replace(b'producing', b'waitingforresources').replace(
                        b'</production>', b'<insufficient><ware ware="water"/></insufficient></production>')
                    + STATION.replace(b'boron', b'ownerless') + MODULE)
        self.assertEqual(reader.owners, {'boron': {'sites': 1, 'products': {
            'hullparts': {'counts': [0,1,1,1,0], 'missing': {'water': 1}}}}})

    def test_load_only_and_multiple_products(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "save.xml"
            path.write_bytes(b'<savegame><game guid="a" time="1"/>' + STATION +
                             MODULE.replace(b'<queue', b'<item ware="ore"/><item') +
                             b'</component><log></log></savegame>')
            self.assertIn("multi", history.read_save(path).factories["boron"]["products"])
            self.assertIsNone(history.read_save(path, time_range=(0, 10)).factories)


class SurveyTests(unittest.TestCase):
    def setUp(self):
        self.desk = Newsroom(":memory:")
        self.addCleanup(self.desk.db.close)
        self.board = strategy.Board()
        self.seq = 0
        self.frame = None

    def send(self, t, *payload, feed="on", missed=0, session="a"):
        if session != "a":
            self.seq = 0
        self.seq += len(payload)+missed
        frame = sample(t, session=session)
        frame.update(resourceFeed=feed, collection=dict(available=True, through=self.seq))
        self.assertTrue(self.desk.observe(frame, samples=[(t,m) if m else None for m in payload]))
        self.frame = self.desk.frame
        return self.frame["collection"]

    def read(self):
        return self.board.read(self.desk, (1,), {1: dict(traffic=dict(ready=False, sectors={}), groups=[])})[1]

    def rates(self, t, value=12, stations=2, skipped=0):
        self.send(t, BEGIN, f"resource|row|argon|{stations}|{value}|1|2|3|4|5|6|7",
                  f"resource|end|1|{stations}|{skipped}")

    def test_attach_halfway_bad_row_and_missing_end(self):
        self.send(100, LINE, "factory|end", "factory|begin", LINE)
        self.assertIsNone(self.read()["factories"])
        self.send(110, None, "factory|end")
        self.assertIsNone(self.read()["factories"])
        info = self.send(120, "factory|begin", LINE, LINE.replace("wait", "mystery"), "factory|end")
        self.assertEqual(info["invalid"], 1)
        self.assertIsNone(self.read()["factories"])
        self.send(130, "factory|begin", LINE, "factory|A-1|boron|water|paused|1|", "factory|end")
        f = self.read()["factories"]["owners"]["boron"]
        self.assertEqual(f["sites"], 1)
        self.assertEqual(f["products"]["hullparts"]["missing"], dict(refinedmetals=3, graphene=3))
        self.assertEqual(f["products"]["water"]["counts"], [0,0,0,1,0])
        self.send(300, "factory|begin", LINE, "factory|end")
        self.assertEqual(self.desk.db.execute("SELECT count(*) FROM collection_history WHERE kind='factories'").fetchone()[0], 1)
        self.assertNotIn("water", self.read()["factories"]["owners"]["boron"]["products"])

    def test_trade_messages_cannot_interrupt_station_surveys(self):
        sale = "sale|scavenger|argon|2.5e+03|100|energycells"
        stats = self.send(100, "factory|begin", LINE, BEGIN, sale, sale, "sale|bad",
                          sale.replace("2.5e+03", "nan"), sale.replace("scavenger", "argon"),
                          "sale|argon|boron|0|10|ore", "factory|end",
                          "resource|row|argon|1|1|1|2|3|4|5|6|7", "resource|end|1|1|0")
        self.assertEqual((stats["invalid"], stats["resourceTime"], stats["factoryTime"]), (2, 100, 100))
        sales = self.read()["market"]["sales"]
        self.assertTrue(sales["gap"])
        self.assertEqual(sales["first"],100)
        self.assertEqual(sales["pairs"], [["argon","boron",1,10 * 50,0],["scavenger","argon",2,200 * 16,0]])

    def test_balance_values_existing_free_and_paid_deliveries_at_the_same_ware_averages(self):
        db = self.desk.db
        trades = [('old', 10, 'terran', 'boron', 0, 9200, 'energycells'),
                  ('old', 10, 'terran', 'boron', 400, 10, 'energycells'),
                  ('old', 11, 'terran', 'boron', 1, 4, 'computronicsubstrate'),
                  ('old', 12, 'boron', 'terran', 0, 3, 'bofu')]
        db.executemany("INSERT INTO trade_sale VALUES(?,?,?,?,?,?,?)", trades)
        sales = strategy.sales(db, [('old', 12)], (1,))[1]
        self.assertEqual(sales["pairs"], [['boron', 'terran', 1, 3 * 101, 0],
                                          ['terran', 'boron', 3, 9210 * 16 + 4 * 8280, 0]])
        self.assertEqual([tuple(row) for row in db.execute("SELECT * FROM trade_sale ORDER BY rowid")], trades)

    def test_raw_scrap_deliveries_have_value_even_without_the_economy_tag(self):
        self.send(100, "sale|teladi|scavenger|0|1000|rawscrap", "sale|scavenger|teladi|0|2|rawkhaakscrap")
        self.assertEqual(self.read()["market"]["sales"]["pairs"],
                         [["scavenger", "teladi", 1, 80, 0], ["teladi", "scavenger", 1, 180000, 0]])

    def test_balance_excludes_only_missing_average_prices_even_if_the_order_had_a_payment(self):
        self.send(100, "sale|argon|boron|500|20|custom_ware", "sale|argon|boron|0|2|ore",
                  "sale|boron|teladi|0|4|custom_ware")
        sales = self.read()["market"]["sales"]
        self.assertFalse(sales["gap"])
        self.assertEqual(sales["pairs"], [["argon","boron",1,100,1],["boron","teladi",0,0,1]])

    def test_trade_windows_exclude_old_gaps_and_sales_after_the_save_boundary(self):
        db = self.desk.db
        db.executemany("INSERT INTO trade_sale VALUES(?,?,?,?,?,?,?)",
                       [(run,t,'boron','argon',100,5,'ore') for run,t in
                        [('old',0),('old',14400),('old',21600),('old',23000),('old',23001),
                         ('now',25200),('now',28801),('other',27000)]])
        db.execute("INSERT INTO trade_gap VALUES('old',14400)")
        windows = strategy.sales(db, [('now',28800), ('old',23000)], (8, 1, 4, 2))
        self.assertEqual(windows[1], dict(first=None,through=28800,gap=False,pairs=[]))
        self.assertEqual(windows[2], dict(first=23000,through=28800,gap=False,pairs=[['boron','argon',2,500,0]]))
        self.assertEqual(windows[4], dict(first=21600,through=28800,gap=False,pairs=[['boron','argon',3,750,0]]))
        self.assertEqual(windows[8], dict(first=14400,through=28800,gap=True,pairs=[['boron','argon',4,1000,0]]))

    def test_save_is_replaced_only_by_a_complete_survey_for_this_load(self):
        self.send(100, "factory|begin", LINE)
        self.desk.factories = dict(run=self.desk.run, time=90, owners={}, source="save")
        self.assertEqual(self.read()["factories"]["source"], "save")
        self.send(110, "factory|end")
        self.assertEqual(self.read()["factories"]["source"], "survey")
        self.send(40, "factory|end", session="b")
        self.assertIsNone(self.read()["factories"])

    def test_torn_invalid_and_unavailable_rates_never_mean_zero(self):
        self.rates(100)
        self.assertEqual(self.read()["resources"]["owners"]["argon"]["produced"], 7)
        self.send(120, BEGIN, None, "resource|end|0|0|0")
        self.assertEqual(self.read()["resources"]["state"], "waiting")
        self.assertEqual(self.send(125, BEGIN, "resource|row|argon|1|nan|1|1|1|1|1|1|1")["invalid"], 1)
        self.assertEqual(self.send(128, BEGIN, "resource|end|1|2|0")["invalid"], 2)
        self.rates(140)
        self.send(141, missed=1)
        self.assertFalse(self.read()["resources"]["owners"])
        self.rates(150)
        self.send(751)
        self.assertEqual(self.read()["resources"]["state"], "stale")
        for t, feed in enumerate(("unsupported", "off"), 752):
            self.send(t, feed=feed)
            self.assertEqual(self.read()["resources"]["state"], feed)
            self.assertFalse(self.read()["resources"]["owners"])

    def test_stock_stays_with_operator_with_or_without_rates(self):
        self.rates(100, skipped=1)
        gaps = [dict(owner="boron", other="ore", name="Mineral", uncovered=42),
                dict(owner="boron", other="ore", name="Mineral", uncovered=0)]
        r = industry.Industry().read(self.desk, (1,), gaps, [])[1]
        self.assertEqual(r["names"]["ore"], "Mineral")
        self.assertEqual(r["owners"]["boron"]["gaps"][1], [1,42])
        self.assertIsNone(r["owners"]["boron"]["rates"])
        self.assertEqual(r["skipped"], 1)
        self.assertEqual(r["owners"]["argon"]["rates"], [12,1,2,3,4,5,6])

    def test_two_complete_game_time_windows_and_a_gap(self):
        for t in range(100, 7301, 240):
            self.rates(t, 100 if t < 3700 else 200)
            if t == 3700:
                self.assertIsNone(self.read()["resources"]["owners"]["argon"]["previous"])
        r = self.read()["resources"]["owners"]["argon"]
        self.assertAlmostEqual(r["previous"][0], 100)
        self.assertAlmostEqual(r["rates"][0], 200)
        self.send(7310, "resource|gap")
        self.rates(7400)
        self.assertIsNone(self.read()["resources"]["owners"]["argon"]["previous"])

    def test_recycling_consumption_does_not_include_power_generation_or_old_readings(self):
        self.rates(50)
        old = self.read()["resources"]
        self.assertNotIn("scrapmetal", old["wares"])
        self.assertEqual(old["owners"]["argon"]["produced"], 7)
        begin = BEGIN.replace("begin|1", "begin|3") + "|10"
        for t in range(100, 7301, 240):
            self.send(t, begin, "resource|row|scavenger|17|837000|0|0|0|0|0|0|20250|1811940|0",
                      "resource|end|1|17|0")
        gaps = [dict(owner="scavenger", other="scrapmetal", name="Scrap Metal", uncovered=123)]
        result = industry.Industry().read(self.desk, (1,), gaps, [])[1]
        row = result["owners"]["scavenger"]
        self.assertEqual(result["wares"][-1], "scrapmetal")
        self.assertEqual(row["rates"][1:7], [0]*6)
        self.assertAlmostEqual(row["rates"][-1], 20250)
        self.assertAlmostEqual(row["previous"][-1], 20250)
        self.assertAlmostEqual(row["produced"], 1811940)
        self.assertEqual(row["gaps"][-1], [1,123])
        self.send(7350, begin, "resource|row|scavenger|17|837000|0|0|0|0|0|0|1811940|0", "resource|end|1|17|0")
        self.assertEqual(self.read()["resources"]["state"], "waiting")

    def test_skipped_site_only_blocks_its_own_operators_comparison(self):
        begin = BEGIN.replace("begin|1", "begin|2")
        for t in range(100, 7301, 240):
            self.send(t, begin, "resource|row|argon|2|100|1|2|3|4|5|6|7|0",
                      "resource|row|boron|3|200|1|2|3|4|5|6|7|1", "resource|end|2|5|1")
        rows = self.read()["resources"]["owners"]
        self.assertAlmostEqual(rows["argon"]["previous"][0], 100)
        self.assertEqual(rows["boron"]["skipped"], 1)
        self.assertIsNone(rows["boron"]["previous"])
        self.assertEqual(rows["boron"]["rates"][0], 200)

    def test_changes_in_coverage_and_volume_break_the_comparison(self):
        for t in range(100, 7301, 240):
            self.rates(t, stations=1 if t == 2500 else 2)
        self.assertIsNone(self.read()["resources"]["owners"]["argon"]["previous"])
        self.rates(7540, skipped=1)
        self.assertIsNone(self.read()["resources"]["owners"]["argon"]["previous"])
        self.send(7600, BEGIN.replace("10", "0"), "resource|row|argon|2|5|1|2|3|4|5|6|7", "resource|end|1|2|0")
        r = self.read()["resources"]
        self.assertTrue(r["defaults"])
        self.assertEqual(r["volumes"], industry.VOLUMES[:7])
        self.assertIsNone(r["owners"]["argon"]["previous"])
