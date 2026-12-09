import sqlite3
import unittest
from datetime import datetime
from fleet_report import BKK
from fleet_notify import slot,queue,incidents
class FleetNotifyTests(unittest.TestCase):
    def test_slots(self):
        self.assertEqual(slot(datetime(2026,12,9,7,59,tzinfo=BKK)),"20261208-20")
        self.assertEqual(slot(datetime(2026,12,9,8,0,tzinfo=BKK)),"20261209-08")
        self.assertEqual(slot(datetime(2026,12,9,20,0,tzinfo=BKK)),"20261209-20")
    def test_digest_and_incident_dedup(self):
        with sqlite3.connect(":memory:") as c:
            now=datetime(2026,12,9,8,1,tzinfo=BKK)
            queue(c,"test",[],[(1,"LOCAL_RECORD_UNAVAILABLE")],now)
            queue(c,"test",[],[(1,"LOCAL_RECORD_UNAVAILABLE"),(2,"LOCAL_RECORD_UNAVAILABLE")],now)
            self.assertEqual(c.execute("SELECT count(*) FROM flop_mail").fetchone()[0],2)
            queue(c,"test",[],[],now)
            queue(c,"test",[],[(1,"LOCAL_RECORD_UNAVAILABLE")],now)
            self.assertEqual(c.execute("SELECT count(*) FROM flop_mail").fetchone()[0],3)
