from __future__ import annotations


def fuse_rrf(
    channels: dict[str, list[tuple[int, float]]],
    rrf_k: int,
) -> list[dict[str, float | int | None]]:
    fused: dict[int, dict[str, float | int | None]] = {}
    for channel, values in channels.items():
        for rank, (row, score) in enumerate(values, start=1):
            item = fused.setdefault(row, {"row": row, "rrf_score": 0.0})
            item["rrf_score"] = float(item["rrf_score"]) + 1.0 / (rrf_k + rank)
            item[f"{channel}_rank"] = rank
            item[f"{channel}_score"] = score
    for item in fused.values():
        for channel in channels:
            item.setdefault(f"{channel}_rank", None)
            item.setdefault(f"{channel}_score", None)
    return sorted(fused.values(), key=lambda item: (-float(item["rrf_score"]), int(item["row"])))
