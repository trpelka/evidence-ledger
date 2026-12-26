"""Fetch-agnostic ingestion: files, pasted text, URLs (opt-in), JSON bundles.

Nothing is fetched unless --fetch is passed. Any source text works: original HTML,
official API JSON, PDF of tender documents, or text copied from a blocked portal.
"""
from __future__ import annotations

import hashlib
import html
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .model import Claim, Source, utcnow

CACHE_DIR = Path(".proofdesk-cache")
UA = {"User-Agent": "Mozilla/5.0 (compatible; ProofDesk/1.0; public-source verification)"}


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()


def normalise(text: str, kind: str = "text") -> str:
    """Collapse markup into plain text while keeping wording intact for exact quotes."""
    t = text or ""
    if kind == "html":
        try:
            from bs4 import BeautifulSoup
            soup = BeautifulSoup(t, "html.parser")
            for tag in soup(["script", "style", "noscript"]):
                tag.decompose()
            t = soup.get_text(" ", strip=True)
        except ImportError:
            t = re.sub(r"<[^>]+>", " ", t)
    elif kind == "json":
        t = flatten_json(t)
    t = html.unescape(t)
    t = t.replace("\u00a0", " ").replace("\u200b", "")
    t = re.sub(r"[ \t\r\f\v]+", " ", t)
    t = re.sub(r"\s*\n\s*", "\n", t)
    return t.strip()


def flatten_json(raw: str) -> str:
    """Turn JSON into 'key.path: value' lines so quotes carry key context."""
    try:
        obj = json.loads(raw)
    except (ValueError, TypeError):
        return raw
    lines: list[str] = []

    def walk(node: Any, prefix: str = "") -> None:
        if isinstance(node, dict):
            for k, v in node.items():
                walk(v, f"{prefix}.{k}" if prefix else str(k))
        elif isinstance(node, list):
            for i, v in enumerate(node):
                walk(v, f"{prefix}[{i}]")
        elif node is not None and node != "":
            s = re.sub(r"\s+", " ", str(node)).strip()
            # Skip huge base64 / HTML blobs inside API records
            if len(s) < 20000:
                lines.append(f"{prefix}: {s}")

    walk(obj)
    return "\n".join(lines)


def load_document(path: Path, kind: str = "") -> tuple[str, str]:
    """Return (normalised_text, detected_kind) from a local file."""
    ext = path.suffix.lower()
    detected = kind or {".html": "html", ".htm": "html", ".json": "json", ".pdf": "pdf"}.get(ext, "text")
    if detected == "pdf":
        try:
            from pypdf import PdfReader
            raw = "\n".join(p.extract_text() or "" for p in PdfReader(str(path)).pages)
        except ImportError as e:
            raise RuntimeError("pypdf is required to ingest PDF files") from e
    else:
        raw = path.read_text(encoding="utf-8", errors="replace")
    return normalise(raw, detected), detected


def fetch_url(url: str, cache: Path = CACHE_DIR, timeout: int = 30) -> tuple[str, str, str]:
    """Opt-in networked fetch with on-disk cache. Returns (text, kind, retrieved)."""
    import requests

    cache.mkdir(parents=True, exist_ok=True)
    cached = cache / (sha256(url) + ".txt")
    if cached.exists():
        data = json.loads(cached.read_text(encoding="utf-8"))
        return data["text"], data["kind"], data["retrieved"]
    r = requests.get(url, headers=UA, timeout=timeout)
    r.raise_for_status()
    kind = "json" if "json" in r.headers.get("content-type", "").lower() else (
        "pdf" if "pdf" in r.headers.get("content-type", "").lower() else "html")
    if kind == "pdf":
        import io
        from pypdf import PdfReader
        raw = "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(r.content)).pages)
        text, kind = normalise(raw, "text"), "pdf"
    else:
        text = normalise(r.text, kind)
    retrieved = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    cached.write_text(json.dumps({"url": url, "kind": kind, "retrieved": retrieved, "text": text}),
                      encoding="utf-8")
    return text, kind, retrieved


def make_source(text: str, source_id: str, lead_id: str, **kw: Any) -> Source:
    norm = normalise(text, kw.get("kind", "text"))
    return Source(
        id=source_id,
        lead_id=lead_id,
        text=norm,
        label=kw.get("label", ""),
        url=kw.get("url", ""),
        kind=kw.get("kind", "text"),
        grade=kw.get("grade", "A2"),
        retrieved=kw.get("retrieved", "") or datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        sha256=sha256(norm),
    )


def load_bundle(path: Path, fetch: bool = False) -> tuple[list[Source], list[Claim], dict[str, Any]]:
    """Load the canonical JSON bundle: sources[], claims[], rows[], report{}."""
    data = json.loads(path.read_text(encoding="utf-8"))
    sources: list[Source] = []
    for s in data.get("sources", []):
        if s.get("text"):
            src = make_source(s["text"], s["id"], s.get("lead_id", s["id"]),
                              label=s.get("label", ""), url=s.get("url", ""),
                              kind=s.get("kind", "text"), grade=s.get("grade", "A2"),
                              retrieved=s.get("retrieved", ""))
        elif s.get("file"):
            text, kind = load_document(path.parent / s["file"], s.get("kind", ""))
            src = make_source(text, s["id"], s.get("lead_id", s["id"]),
                              label=s.get("label", ""), url=s.get("url", ""),
                              kind=kind, grade=s.get("grade", "A2"),
                              retrieved=s.get("retrieved", ""))
        elif s.get("url") and fetch:
            text, kind, retrieved = fetch_url(s["url"])
            src = make_source(text, s["id"], s.get("lead_id", s["id"]),
                              label=s.get("label", ""), url=s["url"], kind=kind,
                              grade=s.get("grade", "A2"), retrieved=retrieved)
        else:
            src = Source(id=s["id"], lead_id=s.get("lead_id", s["id"]), text="",
                         label=s.get("label", ""), url=s.get("url", ""),
                         grade=s.get("grade", "A2"), retrieved=s.get("retrieved", ""))
        sources.append(src)
    claims = [Claim.from_dict(c) for c in data.get("claims", [])]
    meta = {k: v for k, v in data.items() if k not in ("sources", "claims")}
    return sources, claims, meta


def save_bundle(path: Path, sources: list[Source], claims: list[Claim],
                meta: dict[str, Any] | None = None) -> None:
    data = dict(meta or {})
    data["sources"] = [s.to_dict() for s in sources]
    data["claims"] = [vars(c) for c in claims]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def single_source(path: Path, lead_id: str, source_id: str, grade: str,
                  url: str, kind: str) -> Source:
    text, detected = load_document(path, kind)
    return make_source(text, source_id, lead_id, label=path.name, url=url,
                       kind=detected, grade=grade)


def seed_from_csv(path: Path, client: str = "Research", title: str = "") -> dict[str, Any]:
    """Turn any candidate CSV (e.g. any candidate CSV) into a bundle skeleton.

    No source text is present, so every lead grades A3/HOLD until verified text is supplied.
    """
    import csv
    from .model import PACK_KEYS, lead_id_of

    with path.open("r", encoding="utf-8-sig", newline="") as f:
        raw = list(csv.DictReader(f))
    rows, sources = [], []
    for r in raw:
        row = {k: (r.get(k) or "").strip() for k in PACK_KEYS}
        if not row["id"]:
            continue
        lid = lead_id_of(row["id"])
        row.setdefault("value", "Not stated")
        rows.append(row)
        sources.append({
            "id": lid, "lead_id": lid, "kind": "unfetched", "grade": "A3",
            "label": row.get("organisation", ""), "url": row.get("original_url", ""),
            "text": "",
        })
    return {
        "report": {"client": client, "title": title or f"{client} — Verification Bundle",
                   "subtitle": f"Seeded from {path.name} · candidate leads require source verification",
                   "scope": [], "sections": []},
        "rows": rows, "claims": [], "sources": sources,
    }
