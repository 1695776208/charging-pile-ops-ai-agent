"""Idempotently ingest the 22-document multi-format industrial KB corpus into the
Charging Ops database (and optionally sync active chunks to Milvus/Zilliz Cloud).

Usage:
    cd backend
    python scripts/ingest_kb_corpus.py
    python scripts/ingest_kb_corpus.py --sync-vectors
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import uuid
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from sqlalchemy import select  # noqa: E402

from app.core.database import AsyncSessionLocal, init_db  # noqa: E402
from app.models.entities import AIKnowledgeBase  # noqa: E402
from app.rag.engine import prepare_document_index_fields, rag_engine  # noqa: E402
from app.rag.parser import parse_document_structured  # noqa: E402

CORPUS_DIR = BASE_DIR / "data" / "kb_corpus"


async def ingest_corpus(*, sync_vectors: bool = False) -> dict[str, int]:
    await init_db()
    manifest_path = CORPUS_DIR / "corpus_manifest.json"
    if not manifest_path.exists():
        raise FileNotFoundError(f"Corpus manifest not found: {manifest_path}. Run build_kb_corpus.py first.")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    created = 0
    updated = 0
    total_parents = 0
    total_children = 0

    async with AsyncSessionLocal() as db:
        for item in manifest:
            fpath = CORPUS_DIR / item["file_path"]
            raw = fpath.read_bytes()
            parsed = parse_document_structured(fpath.name, raw)
            fields = prepare_document_index_fields(
                title=item["title"],
                content_markdown=parsed.content_markdown,
                filename=fpath.name,
                raw_bytes=raw,
                parser_engine=parsed.parser_engine,
            )

            existing = (
                await db.execute(
                    select(AIKnowledgeBase).where(AIKnowledgeBase.doc_code == item["doc_code"])
                )
            ).scalar_one_or_none()

            if existing:
                existing.title = item["title"]
                existing.category = item["category"]
                existing.file_type = parsed.file_type
                existing.version = item.get("version", "v2.0")
                existing.status = item.get("status", "active")
                existing.allowed_roles = item.get("allowed_roles") or []
                existing.content_text = fields["content_text"]
                existing.summary = fields["summary"]
                existing.parent_chunks_json = fields["parent_chunks_json"]
                existing.chunks_json = fields["chunks_json"]
                existing.content_hash = fields["content_hash"]
                existing.parser_engine = fields["parser_engine"]
                doc = existing
                updated += 1
            else:
                doc = AIKnowledgeBase(
                    id=str(uuid.uuid5(uuid.NAMESPACE_DNS, f"charging-ops-kb-{item['doc_code']}")),
                    doc_code=item["doc_code"],
                    title=item["title"],
                    category=item["category"],
                    file_type=parsed.file_type,
                    version=item.get("version", "v2.0"),
                    status=item.get("status", "active"),
                    dept_scope="all",
                    allowed_roles=item.get("allowed_roles") or [],
                    content_text=fields["content_text"],
                    summary=fields["summary"],
                    parent_chunks_json=fields["parent_chunks_json"],
                    chunks_json=fields["chunks_json"],
                    content_hash=fields["content_hash"],
                    parser_engine=fields["parser_engine"],
                )
                db.add(doc)
                created += 1

            total_parents += len(fields["parent_chunks_json"])
            total_children += len(fields["chunks_json"])

        await db.commit()

        synced_chunks = 0
        if sync_vectors:
            res = await rag_engine.rebuild_index(db)
            synced_chunks = int(res.get("chunks") or 0)
            print("Vector rebuild result:", json.dumps(res, ensure_ascii=False))

    return {
        "created": created,
        "updated": updated,
        "total_docs": created + updated,
        "total_parents": total_parents,
        "total_children": total_children,
        "synced_chunks": synced_chunks,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest industrial KB corpus into Charging Ops DB")
    parser.add_argument("--sync-vectors", action="store_true", help="Also rebuild Milvus/Zilliz index")
    args = parser.parse_args()
    summary = asyncio.run(ingest_corpus(sync_vectors=args.sync_vectors))
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
