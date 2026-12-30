from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from gmlq.datahub import (Blocked, encode, fixture,
                          load, replay, revise, seal, trace, validate, verify)
from gmlq.datahub.archive import _inflate, MAX_BLOCK
import zlib


class Archive(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Path(tmp.name)
        self.events = list(fixture(1, 4, 700))
        self.lines = [b"  " + encode(x) + b"\r\n" for x in self.events]
        self.quote = next(e for e in self.events if e["stream"] == "quote")

    def test_roundtrip_exact_trace_idempotency(self):
        m = seal(self.store, iter(self.lines))
        version = m["version"]
        self.assertEqual(m, seal(self.store, self.lines))
        self.assertEqual(verify(self.store, version), m)
        self.assertEqual(len(self.events), m["clean"])
        self.assertEqual(m["isolated"], 0)
        self.assertLess(m["compressed_bytes"], m["raw_bytes"])
        self.assertEqual(list(load(self.store, version)), self.events)
        self.assertEqual(list(replay(load(self.store, version))), list(replay(self.events)))
        for i in (0, 127, 128, len(self.lines)-1):
            x = trace(self.store, version, i)
            self.assertEqual(x["raw"], self.lines[i])
            self.assertEqual(x["sha256"], sha256(self.lines[i]).hexdigest())
            self.assertEqual(x["event"], self.events[i])
        with self.assertRaises(Blocked):
            trace(self.store, version, len(self.lines))
        m2 = seal(self.store, map(encode, self.events))
        self.assertNotEqual(m["source_sha256"], m2["source_sha256"])
        self.assertNotEqual(version, m2["version"])
        self.assertEqual(list(load(self.store, version)), list(load(self.store, m2["version"])))

    def test_strict_cleaning_and_no_partial_leak(self):
        q = self.quote
        broken = [dict(q, source="real"), dict(q, url="no"), dict(q, i=False),
                  dict(q, seq=-1), dict(q, bids=[100]*9),
                  dict(q, bid_px=list(range(10, 20))), dict(q, asks=[True]*10),
                  dict(q, bid_px=list(range(2000, 1990, -1))),
                  dict(q, stamp=1), dict(q, published=999), dict(q, action="UNKNOWN"),
                  dict(q, prev="a"*64), dict(q, received=10**22), dict(q, stream=[])]
        for e in broken:
            with self.assertRaises(Blocked):
                validate(e)
        bad = [b"\xff", b'{"source":"Q.synthetic.v1","source":"X"}', b"[]", b"{"] + [
            encode(x) for x in broken]
        m = seal(self.store, self.lines + bad)
        self.assertEqual(m["isolated"], len(bad))
        self.assertEqual(m["quality"]["DUPLICATE_FIELD"], 1)
        self.assertFalse(m["replayable"])
        self.assertEqual(trace(self.store, m["version"], len(self.lines))["raw"], bad[0])
        with self.assertRaisesRegex(Blocked, "QUARANTINED"):
            next(load(self.store, m["version"]))

    def test_conflicts_duplicates_and_retractions(self):
        q = self.quote
        same = seal(self.store, [encode(q)]*2)
        self.assertEqual(list(load(self.store, same["version"])), [q])
        self.assertEqual(same["quality"]["DUPLICATE"], 1)
        altered = dict(q, asks=[12300]*10)
        bad = seal(self.store, map(encode, [q, altered]))
        self.assertFalse(bad["replayable"])
        tied = seal(self.store, map(encode, [q, dict(altered, seq=141)]))
        self.assertFalse(tied["replayable"])
        self.assertEqual(tied["quality"]["TIE_CONFLICT"], 1)
        correction = revise(q, 1400, 2000, asks=altered["asks"])
        good = seal(self.store, map(encode, [q, correction, revise(correction, 2300, 2400, retract=True)]))
        self.assertEqual(good["quality"]["REVISION"], 2)
        self.assertTrue(good["replayable"])

    def test_late_sorted_by_publication_and_reverse_block(self):
        q = self.quote
        late = dict(q, seq=8888, published=5000, released=5000)
        m = seal(self.store, self.lines + [encode(late)])
        self.assertTrue(m["replayable"])
        self.assertEqual(m["quality"]["LATE"], 1)
        self.assertTrue(trace(self.store, m["version"], len(self.lines))["late"])
        b = seal(self.store, self.lines + [self.lines[0]])
        self.assertFalse(b["replayable"])
        self.assertEqual(b["quality"]["REVERSE"], 1)

    def test_corruption_truncation_and_collision(self):
        m = seal(self.store, self.lines)
        target = self.store/(m["version"] + ".q2")
        content = target.read_bytes()
        self.assertEqual(sha256(content).hexdigest(), m["version"])
        for damaged in (content[:-1], content + b"!", b"!" + content[1:]):
            target.write_bytes(damaged)
            with self.assertRaisesRegex(Blocked, "DIGEST"):
                next(load(self.store, m["version"]))
        with self.assertRaises(Blocked):
            seal(self.store, self.lines)
        self.assertEqual(target.read_bytes(), damaged)

    def test_failed_publish_leaves_previous_version(self):
        previous = seal(self.store, self.lines)
        def interrupted():
            yield from self.lines
            raise RuntimeError("injected")
        with self.assertRaises(RuntimeError):
            seal(self.store, interrupted())
        for lines in ([], [b"x"*8193], [self.quote]):
            with self.assertRaises(Blocked):
                seal(self.store, lines)
        self.assertEqual(verify(self.store, previous["version"]), previous)
        self.assertEqual(len(list(self.store.iterdir())), 1)

    def test_reject_paths_and_decompression_abuse(self):
        for v in ("../../foo", "a"*63, None, "A"*64):
            with self.assertRaises(Blocked):
                verify(self.store, v)
        (self.store/("a"*64 + ".q2")).symlink_to("missing")
        with self.assertRaises(OSError):
            verify(self.store, "a"*64)
        for packet in (b"\x00", zlib.compress(b"a") + b"extra", zlib.compress(b"0"*(MAX_BLOCK+1))):
            with self.assertRaises(Blocked):
                _inflate(packet)


