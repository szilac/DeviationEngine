#!/usr/bin/env python3
"""
One-off carry-over of an existing ground truth index into the index manifest.

Older versions tracked the ground truth index in the `vector_store_index` table of timelines.db.
The index now keeps its own manifest (ground_truth_manifest.json) beside the Chroma store. This
script reads the ground_truth rows of an OLD database (read-only: source MD5s, chunk counts and
the embedding model) and writes the manifest into the given vector-store folder, together with
the current embedding settings. It makes no embedding call and changes nothing else, so an index
that took days to build stays fresh instead of being rebuilt.

Usage:
    python scripts/export_gt_manifest.py --db <old timelines.db> --vector-store <vector_store dir> [--overwrite]

If the old index used another embedding model than the current settings, the app reports the
index as incompatible (it must be rebuilt); nothing is hidden.
"""

import argparse
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from app.services import rag_index  # noqa: E402


def _read_rows(database: Path) -> list[tuple]:
    query = (
        "SELECT content_id, source_hash, chunk_count, embedding_model "
        "FROM vector_store_index WHERE content_type = 'ground_truth' ORDER BY content_id"
    )
    try:
        with closing(sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True)) as db:
            return db.execute(query).fetchall()
    except sqlite3.OperationalError as error:
        if "no such table" in str(error):
            raise
        # A WAL-mode copy that cannot be opened read-only: read the main file as it is
        print(f"Note: opening read-only failed ({error}); reading the file without its WAL.")
        with closing(sqlite3.connect(f"{database.as_uri()}?mode=ro&immutable=1", uri=True)) as db:
            return db.execute(query).fetchall()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write the ground truth manifest from an old timelines.db")
    parser.add_argument("--db", required=True, type=Path, help="old timelines.db (read-only)")
    parser.add_argument("--vector-store", required=True, type=Path, help="vector store folder to write into")
    parser.add_argument("--overwrite", action="store_true", help="replace an existing manifest")
    args = parser.parse_args(argv)
    args.db = args.db.resolve()

    if not args.db.is_file():
        print(f"Database not found: {args.db}")
        return 1
    if not (args.vector_store / "chroma.sqlite3").is_file():
        print(f"No Chroma store in {args.vector_store} (chroma.sqlite3 is missing).")
        return 1
    if rag_index.manifest_path(args.vector_store).exists() and not args.overwrite:
        print(f"{rag_index.manifest_path(args.vector_store)} exists; use --overwrite to replace it.")
        return 1

    try:
        rows = _read_rows(args.db)
    except sqlite3.Error as error:
        print(f"Cannot read {args.db}: {error}")
        return 1
    if not rows:
        print("The database has no ground_truth rows in vector_store_index; nothing to carry over.")
        return 1
    models = {model for _, _, _, model in rows}
    if len(models) > 1:
        print(f"The rows name several embedding models ({', '.join(sorted(models))}); rebuild the index instead.")
        return 1

    manifest = rag_index.new_manifest(
        {content_id: {"md5": md5, "chunks": chunks} for content_id, md5, chunks, _ in rows}
    )
    manifest["embedding_model"] = models.pop()
    rag_index.write_manifest(manifest, args.vector_store)

    print(f"Wrote {rag_index.manifest_path(args.vector_store)}")
    print(f"  {len(rows)} files, {sum(row[2] for row in rows)} chunks, embedding model {manifest['embedding_model']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
