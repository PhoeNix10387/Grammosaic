"""Apply or export an explicit catalogue classification/parse-eligibility release."""

import argparse
import hashlib
import json
from pathlib import Path

from research_literature.catalog.curation import apply_curation, classifications, parsing_plans


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["apply", "export"])
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--batch-id")
    parser.add_argument("--classifications", type=Path)
    parser.add_argument("--documents", type=Path)
    parser.add_argument("--policy", type=Path)
    parser.add_argument("--expected-batch")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Output must not exist")
    if args.action == "apply":
        if not all((args.batch_id, args.classifications, args.documents, args.policy)):
            parser.error("Apply requires batch-id, classifications, documents and policy")
        paths = [args.classifications, args.documents, args.policy]
        blobs = [p.read_bytes() for p in paths]
        result = apply_curation(
            args.root,
            args.batch_id,
            *[json.loads(b) for b in blobs],
            provenance={
                str(p): hashlib.sha256(b).hexdigest() for p, b in zip(paths, blobs, strict=True)
            },
            expected_batch=args.expected_batch,
        )
    else:
        result = {
            "applied_to_catalogue": True,
            "records": classifications(args.root),
            "parsing_plans": parsing_plans(args.root, include_suppressed=True),
        }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({k: v for k, v in result.items() if k not in {"records", "parsing_plans"}}))


if __name__ == "__main__":
    main()
