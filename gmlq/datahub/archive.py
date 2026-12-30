"""Content-addressed synthetic archives. The only path argument is a trusted local store."""
import base64
from collections import Counter
from hashlib import sha256
from itertools import islice
import json
import os
from pathlib import Path
import re
import stat
from tempfile import NamedTemporaryFile
import zlib

from .schema import ASSETS, SCHEMA, WIDTH, DEPTH, Blocked, encode, require, uint
from .tape import Chain

MAGIC = b"GMLQ2.1\n"
HEADER = MAGIC + encode(dict(schema=SCHEMA, assets=ASSETS, widths=WIDTH,
                             price_scale=100, max_age=6000)) + b"\n"
BATCH = 128
MAX_LINE = 8192
MAX_BLOCK = 4 * 1024 * 1024


def _unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), "DUPLICATE_FIELD")
    return obj


def _decode(raw):
    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
    except Blocked:
        raise
    except (ValueError, RecursionError):
        raise Blocked("PARSE") from None


class _Cleaner:
    def __init__(self):
        self.source = sha256()
        self.chain = Chain()
        self.quality = Counter()
        self.streams = Counter()
        self.rows = self.raw_bytes = 0
        self.watermarks = {}
        self.book_copies = {}

    def block(self, lines):
        raw, clean, isolated = [], [], []
        for line in lines:
            require(type(line) is bytes and len(line) <= MAX_LINE, "ROW_LIMIT")
            n = self.rows
            self.rows += 1
            self.raw_bytes += len(line)
            self.source.update(len(line).to_bytes(4, "big") + line)
            raw.append(base64.b64encode(line).decode("ascii"))
            ref = dict(row=n, sha256=sha256(line).hexdigest())
            try:
                event = _decode(line)
                old, new = self.chain.append(event)
            except Blocked as error:
                reason = str(error)
                self.quality[reason] += 1
                isolated.append(dict(ref, reason=reason))
                continue
            if new is None:
                self.quality["DUPLICATE"] += 1
                isolated.append(dict(ref, reason="DUPLICATE"))
                continue
            i, stream = event["i"], event["stream"]
            last = self.watermarks.get((i, stream), -1)
            late = new.stamp < last
            self.watermarks[i, stream] = max(new.stamp, last)
            if stream == "quote" and not late:
                if new.stamp > last:
                    self.book_copies[i] = {}
                copies = self.book_copies[i]
                if new.action == "RETRACT":
                    copies.pop(event["seq"], None)
                else:
                    copies[event["seq"]] = tuple(tuple(event[x]) for x in DEPTH)
                if len(set(copies.values())) > 1:
                    self.quality["TIE_CONFLICT"] += 1
            self.streams[stream] += 1
            self.quality["LATE"] += int(late)
            self.quality["REVISION"] += int(old is not None)
            clean.append(dict(ref, event=event, code=ASSETS[i], late=late))
        return dict(raw=raw, clean=clean, isolated=isolated)

    def report(self):
        accepted = sum(self.streams.values())
        isolated = self.rows - accepted
        return dict(schema=SCHEMA, rows=self.rows, raw_bytes=self.raw_bytes,
                    source_sha256=self.source.hexdigest(), clean=accepted, isolated=isolated,
                    quality=dict(self.quality), streams=dict(self.streams),
                    replayable=accepted > 0 and isolated == self.quality["DUPLICATE"]
                    and not self.quality["TIE_CONFLICT"])


def _packet(block):
    material = encode(block)
    require(len(material) <= MAX_BLOCK, "BLOCK_LIMIT")
    compressed = zlib.compress(material, level=6)
    require(len(compressed) <= MAX_BLOCK, "BLOCK_LIMIT")
    return len(compressed).to_bytes(4, "big") + compressed


def _inflate(data):
    inflater = zlib.decompressobj()
    try:
        material = inflater.decompress(data, MAX_BLOCK + 1)
    except zlib.error:
        raise Blocked("COMPRESSION") from None
    require(inflater.eof and not inflater.unused_data and len(material) <= MAX_BLOCK, "COMPRESSION")
    return material


def _open(store, version):
    require(type(version) is str and re.fullmatch("[a-f0-9]{64}", version), "VERSION")
    path = Path(store) / (version + ".q2")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    file = os.fdopen(fd, "rb")
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        file.close()
        raise Blocked("STORE")
    return file


def seal(store, lines):
    """Consume synthetic JSON byte records; atomically publish only a complete new version."""
    root = Path(store)
    root.mkdir(exist_ok=True, parents=True, mode=0o700)
    require(root.is_dir() and not root.is_symlink(), "STORE")
    digest = sha256()
    cleaner = _Cleaner()
    source = iter(lines)
    with NamedTemporaryFile(dir=root, prefix=".staging-") as tmp:
        def write(data):
            tmp.write(data)
            digest.update(data)
        write(HEADER)
        while batch := list(islice(source, BATCH)):
            write(_packet(cleaner.block(batch)))
        require(cleaner.rows, "EMPTY")
        write(b"\0"*4)
        write(_packet(cleaner.report()))
        tmp.flush()
        os.fsync(tmp.fileno())
        version = digest.hexdigest()
        tmp.seek(0)
        info, _ = _check(tmp, version)
        try:
            os.link(tmp.name, root / (version + ".q2"))
        except FileExistsError:
            require(verify(root, version) == info, "COLLISION")
        fd = os.open(root, os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        return info


def _read_packet(f, h):
    size = f.read(4)
    require(len(size) == 4, "TRUNCATED")
    n = int.from_bytes(size, "big")
    require(n <= MAX_BLOCK, "BLOCK_LIMIT")
    payload = f.read(n)
    require(len(payload) == n, "TRUNCATED")
    h.update(size + payload)
    return payload


def _check(f, version):
    # Parse only a byte-verified archive. Recompute lineage and quality before projection.
    h = sha256()
    while chunk := f.read(1024*1024):
        h.update(chunk)
    require(h.hexdigest() == version, "DIGEST")
    f.seek(0)
    h = sha256(HEADER)
    require(f.read(len(HEADER)) == HEADER, "SCHEMA")
    cleaner = _Cleaner()
    blocks = []
    while True:
        offset = f.tell()
        payload = _read_packet(f, h)
        if not payload:
            break
        material = _inflate(payload)
        block = _decode(material)
        require(type(block) is dict and type(block.get("raw")) is list and
                uint(len(block["raw"]), 1, BATCH), "BLOCK")
        try:
            lines = [base64.b64decode(s, validate=True) for s in block["raw"]]
        except (ValueError, TypeError):
            raise Blocked("RAW") from None
        require(encode(cleaner.block(lines)) == material, "LINEAGE")
        blocks.append((offset, len(payload), sha256(payload).digest()))
    report = cleaner.report()
    require(blocks and _inflate(_read_packet(f, h)) == encode(report), "REPORT")
    require(not f.read(1) and h.hexdigest() == version, "DIGEST")
    return dict(report, version=version, compressed_bytes=f.tell()), blocks


def verify(store, version):
    with _open(store, version) as f:
        return _check(f, version)[0]


def _read(f, address):
    start, length, expected = address
    f.seek(start + 4)
    payload = f.read(length)
    require(sha256(payload).digest() == expected, "CHANGED")
    return _decode(_inflate(payload))


def load(store, version):
    """No partial results from a quarantined version."""
    with _open(store, version) as f:
        report, blocks = _check(f, version)
        require(report["replayable"], "QUARANTINED")
        for address in blocks:
            for row in _read(f, address)["clean"]:
                yield row["event"]


def trace(store, version, row):
    """Controller-side only. Recover exact source bytes, normalized record or quarantine."""
    with _open(store, version) as f:
        report, blocks = _check(f, version)
        require(uint(row, 0, report["rows"]-1), "ROW")
        offset = row
        for address in blocks:
            block = _read(f, address)
            if offset < len(block["raw"]):
                ref = next(x for x in block["clean"] + block["isolated"] if x["row"] == row)
                return dict(ref, raw=base64.b64decode(block["raw"][offset]), version=version)
            offset -= len(block["raw"])
    raise Blocked("ROW")
