# /// script
# requires-python = ">=3.11"
# dependencies = ["pymupdf4llm==2.2", "pymupdf==2.2", "pyyaml>=6", "httpx>=0.27"]
# ///
"""D-269: the Meta Ads campaign SOP (PDF) -> structure-aware chunks with metadata -> a Hindsight knowledge bank.

Parse: pymupdf4llm reads the PDF's layout (font sizes become #/##/### headings, ruled tables become markdown tables).
Then: running footers and page numbers are dropped, a table continued on the next page is joined back, a table row
wrapped onto a second line is merged, bold markup and <br> are removed.

Chunk: one chunk per SOP step / sub-heading (the intro of a section with its own body is its own chunk), siblings listed
under ``groups`` in the metadata file are kept as one chunk (the pre-publish checklist). Every chunk is stored as its own
document (stable id: a re-run replaces it, a new version supersedes it) with a breadcrumb header and tags for section,
step, pages, phase, level, topics, governed MCP tools and content kind. Hashes and prev/next go to the manifest file.

    uv run scripts/kb/ingest_campaign_sop.py SOP.pdf --dry-run            # parse + chunk, write the manifest, print
    HINDSIGHT_API_URL=... HINDSIGHT_API_KEY=... uv run scripts/kb/ingest_campaign_sop.py SOP.pdf --bank campaign_creation
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).parent
PASSAGE_TOKENS = 512  # the bank's text_passage_tokens: a chunk over it would be split blindly by the server


def _clean(line: str) -> str:
    return line.replace("**", "").replace("<br>", " ").rstrip()


def _cells(row: str) -> list[str]:
    return [c.strip() for c in row.strip().strip("|").split("|")]


def _is_row(line: str) -> bool:
    return line.lstrip().startswith("|")


def _is_sep(line: str) -> bool:
    return _is_row(line) and all(set(c) <= {"-", ":"} and c for c in _cells(line))


def page_lines(pdf: Path) -> list[tuple[int, str]]:
    """(page, line) in reading order, footers removed, tables mended."""
    import pymupdf4llm

    pages = pymupdf4llm.to_markdown(str(pdf), page_chunks=True, table_strategy="lines_strict", show_progress=False)
    texts = [[_clean(x) for x in p["text"].splitlines()] for p in pages]
    # A running footer: a line among the last lines of most pages, or the bare page number.
    tails = Counter(x.strip() for t in texts for x in [y for y in t if y.strip()][-2:])
    footer = {x for x, n in tails.items() if n >= max(2, len(texts) // 2)}
    out: list[tuple[int, str]] = []
    for n, lines in enumerate(texts, 1):
        for x in lines:
            if x.strip() in footer or x.strip() == str(n):
                continue
            out.append((n, x))
    return _mend_tables(out)


def _mend_tables(lines: list[tuple[int, str]]) -> list[tuple[int, str]]:
    out: list[tuple[int, str]] = []
    header = None  # header row of the last table seen
    i = 0
    while i < len(lines):
        page, x = lines[i]
        nxt = lines[i + 1][1] if i + 1 < len(lines) else ""
        if _is_row(x) and _is_sep(nxt):
            prev = [y for _, y in out if y.strip()]
            if header == _cells(x) and prev and _is_row(prev[-1]):  # same table continued on a new page
                while out and not out[-1][1].strip():
                    out.pop()
                i += 2
                continue
            header = _cells(x)
        elif _is_row(x) and not _is_sep(x) and out and _is_row(out[-1][1]) and not _is_sep(out[-1][1]):
            cells, above = _cells(x), _cells(out[-1][1])
            if len(cells) == len(above) and all(c[:1].islower() for c in cells if c):  # a row wrapped onto a 2nd line
                merged = [f"{a} {c}".strip() for a, c in zip(above, cells)]
                out[-1] = (out[-1][0], "|" + "|".join(merged) + "|")
                i += 1
                continue
        out.append((page, x))
        i += 1
    return out


def _slug(text: str) -> str:
    s = "".join(c if c.isalnum() else "-" for c in text.lower())
    return "-".join(p for p in s.split("-") if p)


def _leaf_id(section_no: str, title: str) -> str:
    head, _, rest = title.partition(".")
    words = head.split()
    if len(words) == 2 and words[0].lower() == "step" and words[1].isdigit():
        return f"{section_no}-step-{int(words[1]):02d}-{_slug(rest)}"
    return f"{section_no}-{_slug(title)}"


def parse(pdf: Path) -> tuple[list[str], list[dict]]:
    """(preamble lines, leaves): each leaf has id, section, heading, pages and body lines."""
    preamble: list[str] = []
    leaves: list[dict] = []
    section = None
    for page, x in page_lines(pdf):
        level = len(x) - len(x.lstrip("#")) if x.startswith("#") else 0
        title = x.lstrip("#").strip()
        if level == 2:
            no, _, name = title.partition(" ")
            section = {"no": no.zfill(2) if no.isdigit() else _slug(no), "title": title, "name": name}
            leaves.append({"id": f"{section['no']}-{_slug(name)}", "section": section, "heading": None,
                           "pages": [page], "body": []})
        elif level == 3 and section is not None:
            leaves.append({"id": _leaf_id(section["no"], title), "section": section, "heading": title,
                           "pages": [page], "body": []})
        elif section is None:
            if level == 0 and x.strip():
                preamble.append(x.strip())
        else:
            leaf = leaves[-1]
            if x.strip() and page not in leaf["pages"]:
                leaf["pages"].append(page)
            leaf["body"].append(x)
    return preamble, [lf for lf in leaves if any(y.strip() for y in lf["body"])]


def _content_kinds(body: str) -> list[str]:
    lines = [x.strip() for x in body.splitlines() if x.strip()]
    kinds = []
    if any(_is_row(x) for x in lines):
        kinds.append("table")
    if any("□" in x for x in lines):
        kinds.append("checklist")
    elif any(x.startswith("- ") for x in lines):
        kinds.append("list")
    if any(not (_is_row(x) or x.startswith(("- ", "#"))) for x in lines):
        kinds.append("prose")
    return kinds


def _tidy(lines: list[str]) -> str:
    out: list[str] = []
    for x in lines:
        if x.strip() or (out and out[-1].strip()):
            out.append(x)
    return "\n".join(out).strip()


def build(pdf: Path, meta: dict) -> list[dict]:
    doc = meta["document"]
    preamble, leaves = parse(pdf)
    by_id = {lf["id"]: lf for lf in leaves}
    grouped: dict[str, str] = {m: g for g, members in (meta.get("groups") or {}).items() for m in members}
    missing = [m for m in grouped if m not in by_id]
    if missing:
        raise SystemExit(f"groups name chunks the PDF does not have: {missing}")

    contents: dict[str, list[str]] = {}
    for lf in leaves:
        contents.setdefault(lf["section"]["title"], []).extend([lf["heading"]] if lf["heading"] else [])
    units: list[dict] = [{"id": "00-overview", "section": None, "heading": "Purpose and contents", "pages": [1],
                          "body": preamble + ["", "Contents:"] + [
                              f"- {s}" + (f": {'; '.join(h)}" if h else "") for s, h in contents.items()]}]
    for lf in leaves:
        gid = grouped.get(lf["id"])
        if gid is None:
            units.append(lf)
            continue
        if units[-1]["id"] != gid:
            units.append({"id": gid, "section": lf["section"], "heading": None, "pages": [], "body": []})
        g = units[-1]
        g["pages"] += [p for p in lf["pages"] if p not in g["pages"]]
        g["body"] += [f"{lf['heading']}:", *lf["body"], ""]  # a "###" line would make the server split the passage

    chunks_meta = meta["chunks"]
    ids = [u["id"] for u in units]
    if set(ids) != set(chunks_meta) or len(ids) != len(set(ids)):
        raise SystemExit("metadata and PDF disagree; review the SOP and the metadata file.\n"
                         f"  chunks without metadata: {sorted(set(ids) - set(chunks_meta))}\n"
                         f"  metadata matching no chunk: {sorted(set(chunks_meta) - set(ids))}\n"
                         f"  duplicate ids: {[k for k, n in Counter(ids).items() if n > 1]}")

    out = []
    for i, u in enumerate(units):
        m = chunks_meta[u["id"]]
        path = [x for x in (u["section"]["title"] if u["section"] else None, u["heading"]) if x]
        pages = sorted(u["pages"])
        body = _tidy(u["body"])
        header = (f"{doc['short']} v{doc['version']} › " + " › ".join(path or ["Purpose and contents"]) + "\n"
                  f"Source: {doc['title']}, version {doc['version']}, effective {doc['effective']}, "
                  f"page{'s' if len(pages) > 1 else ''} {', '.join(map(str, pages))}. "
                  f"Applies to: {', '.join(m['level'])}. "
                  f"Governs: {', '.join(m['tools']) if m['tools'] else 'no write tool (reference)'}.")
        text = f"{header}\n\n{body}\n"
        step = u["id"].split("-step-")[1][:2] if "-step-" in u["id"] else None
        tags = [f"doc:{doc['doc_id']}", f"version:{doc['version']}", f"effective:{doc['effective']}",
                f"brand:{doc['brand_id']}", f"platform:{doc['platform']}", "kind:sop_section",
                f"section:{u['id'][:2]}", *([f"step:{step}"] if step else []),
                *[f"page:{p}" for p in pages], *[f"channel:{c}" for c in doc["channels"]],
                *[f"phase:{x}" for x in m["phase"]], *[f"level:{x}" for x in m["level"]],
                *[f"topic:{x}" for x in m["topics"]], *[f"tool:{x}" for x in m["tools"]],
                *[f"content:{x}" for x in _content_kinds(body)]]
        out.append({"id": u["id"], "document_id": f"{doc['doc_id']}-v{doc['version']}--{u['id']}",
                    "filename": f"{doc['short']} v{doc['version']} - {u['id']}.md",
                    "heading_path": path, "pages": pages, "text": text, "tags": tags,
                    "approx_tokens": len(text) // 4, "sha256": hashlib.sha256(text.encode()).hexdigest(),
                    "prev": ids[i - 1] if i else None, "next": ids[i + 1] if i + 1 < len(ids) else None})
    too_big = [c["id"] for c in out if c["approx_tokens"] > PASSAGE_TOKENS * 0.9]
    if too_big:
        raise SystemExit(f"chunks near or over the bank's {PASSAGE_TOKENS}-token passage size: {too_big}")
    return out


def ingest(chunks: list[dict], meta: dict, bank: str) -> None:
    import httpx

    doc = meta["document"]
    url, key = os.environ["HINDSIGHT_API_URL"].rstrip("/"), os.environ["HINDSIGHT_API_KEY"]
    base = f"/v1/default/knowledge-banks/{bank}"
    with httpx.Client(base_url=url, headers={"Authorization": f"Bearer {key}"}, timeout=300) as c:
        c.get(base).raise_for_status()
        r = c.post(f"{base}/ingest", json={"async": False, "items": [
            {"document_id": ch["document_id"], "filename": ch["filename"], "text": ch["text"], "tags": ch["tags"]}
            for ch in chunks]})
        r.raise_for_status()
        # Remove this SOP's documents the new set no longer has (an older version, a renamed step); nothing else.
        keep = {ch["document_id"] for ch in chunks}
        listed = c.get(f"{base}/documents", params={"limit": 1000}).json()["documents"]
        stale = [d["document_id"] for d in listed
                 if d["document_id"].startswith(f"{doc['doc_id']}-v") and d["document_id"] not in keep]
        for d in stale:
            c.delete(f"{base}/documents/{d}").raise_for_status()
        listed = {d["document_id"]: d for d in c.get(f"{base}/documents", params={"limit": 1000}).json()["documents"]}
        bad = {d: (listed.get(d) or {}).get("status", "missing") for d in keep if (listed.get(d) or {}).get("status") != "ready"}
        split = {d: listed[d]["passage_count"] for d in keep if d in listed and listed[d]["passage_count"] != 1}
        print(json.dumps({"bank": bank, "ingested": len(chunks), "removed_stale": stale, "not_ready": bad,
                          "split_into_several_passages": split}, indent=1))
        if bad or split:
            raise SystemExit(1)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf", type=Path)
    ap.add_argument("--meta", type=Path, default=HERE / "campaign_sop.meta.yaml")
    ap.add_argument("--bank", default="campaign_creation")
    ap.add_argument("--manifest", type=Path, default=None, help="default: <meta file stem>.manifest.json next to it")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    import yaml

    meta = yaml.safe_load(a.meta.read_text())
    chunks = build(a.pdf, meta)
    manifest = a.manifest or a.meta.with_name(a.meta.name.replace(".meta.yaml", ".manifest.json"))
    manifest.write_text(json.dumps({"source_file": a.pdf.name, "source_sha256": hashlib.sha256(a.pdf.read_bytes()).hexdigest(),
                                    "document": meta["document"], "bank": a.bank,
                                    "chunks": [{k: v for k, v in ch.items() if k != "text"} for ch in chunks]},
                                   indent=1, ensure_ascii=False) + "\n")
    if a.dry_run:
        for ch in chunks:
            print(f"===== {ch['document_id']}  ~{ch['approx_tokens']} tok  {ch['tags']}\n{ch['text']}")
        print(f"{len(chunks)} chunks; manifest {manifest}", file=sys.stderr)
        return
    ingest(chunks, meta, a.bank)


if __name__ == "__main__":
    main()
