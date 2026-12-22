"""Targeted, resumable online enrichment; prepare/fetch/propose never mutate the catalogue."""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from pathlib import Path

from research_literature.catalog.bibliography import FIELDS
from research_literature.catalog.enrichment import (
    assess_candidate,
    fill_missing,
    rejected_sources,
)
from research_literature.catalog.metadata_sources import (
    MetadataClient,
    bad_title,
    doi,
    normalize_crossref,
    normalize_datacite,
)
from research_literature.catalog.metadata_sources import save_json as save
from research_literature.commands.paths import default_library
from research_literature.releases import catalog_path


def fingerprint(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def prepare(root, output):
    jobs = []
    with sqlite3.connect(catalog_path(root).as_uri() + "?mode=ro", uri=True) as db:
        rows = db.execute(
            "SELECT w.work_id,w.payload,r.status,r.batch_id,r.issues_json "
            "FROM works w LEFT JOIN metadata_review r USING(work_id)"
        ).fetchall()
        for wid, payload, status, _batch, issues in rows:
            current = json.loads(payload)
            reasons = []
            if status in {"conflict", "pending", "failed", "not_found"}:
                reasons.append(status)
            if (
                not (current.get("authors") or current.get("editors"))
                or not current.get("year")
                or not current.get("doi")
            ):
                reasons.append("core_fields_missing")
            if not reasons:
                continue
            rejected = rejected_sources(db, wid, current)
            identifier = doi(current.get("doi"))
            if identifier in rejected["dois"]:
                identifier = None
            contributors = current.get("authors") or current.get("editors") or []
            query = current.get("title", "") + (" " + contributors[0] if contributors else "")
            job = {
                "work_id": wid,
                "current": current,
                "rejected": rejected,
                "reasons": reasons,
                "lookup_doi": identifier,
                "query": query,
                "prior_review": {"status": status, "issues": json.loads(issues or "[]")},
                "title_usable": not bad_title(current.get("title")),
            }
            job["fingerprint"] = fingerprint(job)
            jobs.append(job)
    # Never silently replace the input to a resumable network run.
    if (output / "jobs.json").exists() and json.loads((output / "jobs.json").read_text()) != jobs:
        raise ValueError("Prepared inputs changed; use a new output directory")
    save(output / "jobs.json", jobs)
    print(f"Targeted works: {len(jobs)}", flush=True)
    return jobs


def fetch(output, retry_failed=False, limit=None):
    jobs = json.loads((output / "jobs.json").read_text())
    path = output / "results.json"
    results = json.loads(path.read_text()) if path.exists() else {}
    client = MetadataClient(output / "responses")
    processed = 0
    for job in jobs:
        wid = job["work_id"]
        prior = results.get(wid)
        if (
            prior
            and prior["fingerprint"] == job["fingerprint"]
            and not (retry_failed and prior["status"] == "error")
        ):
            continue
        responses = []
        if not job["title_usable"]:
            status = "insufficient_identity"
        else:
            identifier = job["lookup_doi"]
            if identifier:
                result = client.crossref_lookup(identifier, retry_failed=retry_failed)
                normalizer = normalize_crossref
                if result["status"] == "not_found":
                    responses.append(result | {"candidates": []})
                    result = client.datacite_lookup(identifier, retry_failed=retry_failed)
                    normalizer = normalize_datacite
                candidates = [normalizer(result["message"])] if result["status"] == "ok" else []
                responses.append(
                    {k: v for k, v in result.items() if k != "message"} | {"candidates": candidates}
                )
            else:
                result = client.crossref_search(job["query"], retry_failed=retry_failed)
                responses.append(
                    {k: v for k, v in result.items() if k != "message"}
                    | {
                        "candidates": [
                            normalize_crossref(c)
                            for c in result.get("message", {}).get("items", [])
                        ]
                    }
                )
            status = result["status"]
        results[wid] = {"fingerprint": job["fingerprint"], "status": status, "responses": responses}
        save(path, results)
        processed += 1
        if processed % 10 == 0:
            print(f"Completed {len(results)}/{len(jobs)}; last status {status}", flush=True)
        if limit and processed >= limit:
            break
    print(f"Recorded {len(results)}/{len(jobs)} targeted works", flush=True)


def propose(output):
    jobs = json.loads((output / "jobs.json").read_text())
    results = json.loads((output / "results.json").read_text())
    proposals, review = [], []
    for job in jobs:
        current, wid = job["current"], job["work_id"]
        result = results.get(wid, {"status": "pending", "responses": []})
        if result.get("fingerprint", job["fingerprint"]) != job["fingerprint"]:
            raise ValueError("Network result belongs to different job input")
        candidates, accepted = [], {}
        for response in result["responses"]:
            for candidate in response.get("candidates", []):
                match = assess_candidate(current, candidate, job["rejected"])
                entry = {
                    "fields": candidate,
                    "match": match,
                    "evidence": {
                        "url": candidate.get("bibliographic_url") or response["url"],
                        "retrieved_from": response["url"],
                        "fetched_at": response["fetched_at"],
                        "reason": "Exact title, contributors, source role and known version facts "
                        "checked; fill-only enrichment",
                        "match": match,
                    },
                }
                candidates.append(entry)
                if match["accepted"]:
                    accepted[fingerprint(candidate)] = entry
        fields, evidence = {}, []
        if len(accepted) == 1:
            chosen = next(iter(accepted.values()))
            fields = fill_missing(current, chosen["fields"])
            evidence = [chosen["evidence"]]
        review.append(
            {
                "work_id": wid,
                "title": current.get("title"),
                "lookup": result["status"],
                "rejected_sources": job["rejected"],
                "candidates": candidates,
                "accepted_candidates": len(accepted),
                "proposed_fields": list(fields),
            }
        )
        # Unresolved network observations do not erase an earlier physical metadata review.
        if fields:
            proposals.append(
                {
                    "work_id": wid,
                    "fields": fields,
                    "evidence": evidence,
                    "expected_fields": {k: current.get(k) for k in FIELDS},
                    "status": "partial",
                    "issues": [
                        {"prior_review": job["prior_review"]},
                        {
                            "enrichment": "Unique conservative match; existing facts retained",
                            "missing": [
                                k
                                for k in ("authors", "editors", "year", "doi")
                                if not (current | fields).get(k)
                            ],
                        },
                    ],
                }
            )
    save(output / "proposals.json", proposals)
    save(output / "review.json", review)
    save(
        output / "policy.json",
        {
            "policy": "physical-identity-fill-only-v1",
            "runner_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "matching_sha256": hashlib.sha256(
                Path(assess_candidate.__code__.co_filename).read_bytes()
            ).hexdigest(),
        },
    )
    print(
        f"{len(proposals)} works with safe additions; {len(review)} outcomes recorded", flush=True
    )
    return proposals


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["prepare", "fetch", "propose"])
    p.add_argument("output", type=Path)
    p.add_argument("--root", type=Path, default=default_library())
    p.add_argument("--retry-failed", action="store_true")
    p.add_argument("--limit", type=int, help="Optional pilot size; omit for all targeted records")
    args = p.parse_args()
    if args.action == "prepare":
        prepare(args.root, args.output)
    elif args.action == "fetch":
        fetch(args.output, args.retry_failed, args.limit)
    else:
        propose(args.output)


if __name__ == "__main__":
    main()
