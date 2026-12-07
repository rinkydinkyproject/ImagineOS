#!/usr/bin/env python3
"""Zero-dependency BEP-19 BitTorrent (.torrent + HTTP WebSeeds + Magnet) builder for ImagineOS ISOs."""
import argparse
import hashlib
import os
import sys
import time
import urllib.parse
from pathlib import Path

DEFAULT_TRACKERS = [
    "udp://tracker.opentrackr.org:1337/announce",
    "udp://open.stealth.si:80/announce",
    "udp://tracker.torrent.eu.org:451/announce",
    "https://tracker.tamersunion.org:443/announce",
    "udp://exodus.desync.com:6969/announce",
]


def bencode(obj) -> bytes:
    if isinstance(obj, bool):
        return bencode(int(obj))
    if isinstance(obj, int):
        return f"i{obj}e".encode("ascii")
    if isinstance(obj, bytes):
        return f"{len(obj)}:".encode("ascii") + obj
    if isinstance(obj, str):
        raw = obj.encode("utf-8")
        return f"{len(raw)}:".encode("ascii") + raw
    if isinstance(obj, (list, tuple)):
        return b"l" + b"".join(bencode(x) for x in obj) + b"e"
    if isinstance(obj, dict):
        items = sorted(
            ((k.encode("utf-8") if isinstance(k, str) else k), v)
            for k, v in obj.items()
        )
        return b"d" + b"".join(bencode(k) + bencode(v) for k, v in items) + b"e"
    raise TypeError(f"Unsupported bencode type: {type(obj).__name__}")


def build_torrent(
    iso_path: Path,
    out_path: Path,
    piece_length: int,
    trackers: list[str],
    webseeds: list[str],
    comment: str,
) -> tuple[str, str]:
    size = iso_path.stat().st_size
    pieces = bytearray()
    with iso_path.open("rb") as fh:
        while True:
            chunk = fh.read(piece_length)
            if not chunk:
                break
            pieces.extend(hashlib.sha1(chunk).digest())

    info = {
        "length": size,
        "name": iso_path.name,
        "piece length": piece_length,
        "pieces": bytes(pieces),
    }
    info_bencoded = bencode(info)
    info_hash = hashlib.sha1(info_bencoded).hexdigest()

    meta: dict = {
        "announce": trackers[0],
        "announce-list": [[t] for t in trackers],
        "comment": comment,
        "created by": "ImagineOS Release Builder (BEP-19 WebSeed)",
        "creation date": int(time.time()),
        "info": info,
    }
    clean_seeds = [u.strip() for u in webseeds if u and u.strip()]
    if clean_seeds:
        meta["url-list"] = clean_seeds if len(clean_seeds) > 1 else clean_seeds[0]

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(bencode(meta))

    q = [f"xt=urn:btih:{info_hash}", f"dn={urllib.parse.quote(iso_path.name)}"]
    for t in trackers:
        q.append(f"tr={urllib.parse.quote(t, safe='')}")
    for ws in clean_seeds:
        q.append(f"ws={urllib.parse.quote(ws, safe='')}")
    magnet = "magnet:?" + "&".join(q)
    return info_hash, magnet


def main() -> int:
    ap = argparse.ArgumentParser(description="Build BEP-19 .torrent with HTTP WebSeeds")
    ap.add_argument("input_file", help="Path to ISO file")
    ap.add_argument("-o", "--output", required=True, help="Output .torrent path")
    ap.add_argument("--piece-mb", type=int, default=4, help="Piece size in MiB (default: 4)")
    ap.add_argument("--tracker", action="append", default=[], help="Tracker announce URL (repeatable)")
    ap.add_argument("--webseed", action="append", default=[], help="HTTP WebSeed URL (repeatable)")
    ap.add_argument("--comment", default="Official ImagineOS ISO release with HTTP WebSeeds", help="Torrent comment")
    ap.add_argument("--magnet-out", help="Optional path to write magnet URI")
    args = ap.parse_args()

    iso_path = Path(args.input_file)
    if not iso_path.is_file():
        print(f"ERROR: input file not found: {iso_path}", file=sys.stderr)
        return 1

    trackers = args.tracker if args.tracker else list(DEFAULT_TRACKERS)
    info_hash, magnet = build_torrent(
        iso_path=iso_path,
        out_path=Path(args.output),
        piece_length=args.piece_mb * 1024 * 1024,
        trackers=trackers,
        webseeds=args.webseed,
        comment=args.comment,
    )
    if args.magnet_out:
        Path(args.magnet_out).write_text(magnet + "\n", encoding="utf-8")
    print(f"INFOHASH={info_hash}")
    print(f"TORRENT={args.output}")
    print(f"MAGNET={magnet}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
