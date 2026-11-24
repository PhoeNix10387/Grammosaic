"""Pinned Qwen3 4B settings shared by independently versioned search profiles."""


def qwen3_4b_v1(identity, instruction):
    return {
        "id": identity,
        "embedding": {
            "model": "Qwen/Qwen3-Embedding-4B",
            "revision": "5cf2132abc99cad020ac570b19d031efec650f2b",
            "dimension": 2560,
            "pooling": "last_nonpadding_token",
            "normalization": "l2_float32",
            "document_prefix": "",
            "query_template": "Instruct: {instruction}\nQuery: {query}",
        },
        "reranker": {
            "model": "Qwen/Qwen3-Reranker-4B",
            "revision": "22e683669bc0f0bd69640a1354a6d0aebcfeede5",
            "scoring": "yes_logit_minus_no_logit",
        },
        "instruction": instruction,
        "max_tokens": 32768,
        "truncation": False,
        "inference_dtype": "bfloat16",
        "storage_dtype": "float32",
        "attention": "sdpa",
        "batch_size": 8,
        "padding_side": "left",
        "device": "cuda",
    }


def snapshot_path(cache, spec):
    path = cache / ("models--" + spec["model"].replace("/", "--")) / "snapshots" / spec["revision"]
    if not path.is_dir():
        raise FileNotFoundError(path)
    return path
