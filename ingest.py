"""Split handbook sections, embed with MiniLM and search a local sqlite-vec index."""
import hashlib
import json
import re
import sqlite3
from contextlib import closing
from functools import cache
from pathlib import Path

import sqlite_vec
import torch
from pypdf import PdfReader
from transformers import AutoModel, AutoTokenizer

PDF = Path(__file__).with_name("handbook.pdf")
DB = PDF.with_name("policies.sqlite")
MODEL = "sentence-transformers/all-MiniLM-L6-v2"


def chunks(path):
    for page, source in enumerate(PdfReader(path).pages, 1):
        text = source.extract_text()
        sections = re.split(r"(?m)^([A-Z]\d+) +\| +(.+)\n", text)[1:]
        if not sections:
            raise ValueError(f"No policies on page {page}")
        for i in range(0, len(sections), 3):
            code, title, content = sections[i:i+3]
            body, meta = content.split("\nScope: ", 1)
            fields = meta.splitlines()[0].split("|")
            options = dict(field.strip().split(": ", 1) for field in fields[1:])
            action = options["Action"]
            days = int(options["Window"].split()[0]) if action == "return" else None
            yield dict(code=code, title=title, page=page, text=" ".join(body.split()),
                       scope=fields[0].split(), action=action, days=days,
                       overrides=options.get("Overrides"))


@cache
def encoder():
    torch.set_num_threads(2)
    try:
        return (AutoTokenizer.from_pretrained(MODEL, local_files_only=True),
                AutoModel.from_pretrained(MODEL, local_files_only=True).eval())
    except OSError:
        return AutoTokenizer.from_pretrained(MODEL), AutoModel.from_pretrained(MODEL).eval()


@torch.inference_mode()
def embed(texts):
    tokenizer, model = encoder()
    batch = tokenizer(texts, padding=True, truncation=True, max_length=256, return_tensors="pt")
    mask = batch.attention_mask.unsqueeze(-1)
    hidden = model(**batch).last_hidden_state
    pooled = (hidden * mask).sum(1) / mask.sum(1)
    return torch.nn.functional.normalize(pooled).numpy()


def connect():
    db = sqlite3.connect(DB)
    db.enable_load_extension(True)
    sqlite_vec.load(db)
    db.enable_load_extension(False)
    return db


def fingerprint():
    return hashlib.sha256(PDF.read_bytes()).hexdigest()


def ingest():
    docs = list(chunks(PDF))
    codes = {d["code"] for d in docs}
    if not docs or len(codes) != len(docs) or any(d["overrides"] and d["overrides"] not in codes for d in docs):
        raise ValueError("Empty handbook, duplicate ID or missing override target")
    vectors = embed([d["title"] + ". " + d["text"] for d in docs])
    with closing(connect()) as db, db:
        db.execute("BEGIN")
        db.execute("DROP TABLE IF EXISTS sections")
        db.execute("CREATE VIRTUAL TABLE sections USING vec0(embedding float[384], +document text)")
        db.executemany("INSERT INTO sections(embedding, document) VALUES (?, ?)",
                       [(v.tobytes(), json.dumps(d)) for v, d in zip(vectors, docs)])
        db.execute("CREATE TABLE IF NOT EXISTS source(hash TEXT)")
        db.execute("DELETE FROM source")
        db.execute("INSERT INTO source VALUES (?)", (fingerprint(),))
    print(f"Indexed {len(docs)} sections from {PDF.name} in {DB.name}")


def search(query, limit=None):
    if not DB.exists():
        raise ValueError("Run python ingest.py first")
    with closing(connect()) as db:
        if db.execute("SELECT hash FROM source").fetchone() != (fingerprint(),):
            raise ValueError("Handbook changed. Run python ingest.py again")
        if limit is None:
            limit = db.execute("SELECT count(*) FROM sections").fetchone()[0]
        rows = db.execute("SELECT document FROM sections WHERE embedding MATCH ? AND k = ? ORDER BY distance",
                          (embed([query])[0].tobytes(), limit))
        return [json.loads(row[0]) for row in rows]


if __name__ == "__main__":
    ingest()
