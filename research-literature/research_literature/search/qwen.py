"""Offline, explicitly provisioned CUDA models for source-bound retrieval."""

from contextlib import contextmanager
from pathlib import Path

import numpy as np

from research_literature.errors import RetrievalDeviceError, SemanticRetrievalUnavailable
from research_literature.search.profile import PROFILE
from research_literature.search.qwen_profile import snapshot_path


@contextmanager
def _device_memory(torch):
    """A full device prevents semantic retrieval but does not invalidate the library."""
    try:
        yield
    except torch.OutOfMemoryError as error:
        raise SemanticRetrievalUnavailable(
            "The configured GPU has insufficient memory for semantic retrieval."
        ) from error


def _verify_transfer(torch):
    """Probe once at model load. Corrupt transfers can still yield finite scores."""
    sample = np.random.default_rng(0).integers(256, size=16 << 20, dtype=np.uint8)
    with _device_memory(torch):
        returned = torch.from_numpy(sample).to("cuda").cpu().numpy()
    if not np.array_equal(sample, returned):
        raise RetrievalDeviceError("GPU transfer mismatch. Semantic retrieval is unavailable.")


class QwenEncoder:
    def __init__(
        self, cache: Path, *, reranker=False, on_stage=None, instruction=None, profile=PROFILE
    ):
        self.profile = profile
        self.instruction = self.profile["instruction"] if instruction is None else instruction
        report = on_stage if on_stage is not None else lambda stage: None
        report("导入模型依赖")
        try:
            import torch
        except ModuleNotFoundError as exc:
            if exc.name != "torch":
                raise
            raise SemanticRetrievalUnavailable(
                "The semantic retrieval runtime is not installed."
            ) from exc

        report("检查 GPU 配置")
        if not torch.cuda.is_available() or torch.cuda.device_count() != 1:
            raise SemanticRetrievalUnavailable(
                "Semantic retrieval requires one configured CUDA device."
            )
        _verify_transfer(torch)
        try:
            snapshot = snapshot_path(cache, self.profile["reranker" if reranker else "embedding"])
        except FileNotFoundError as exc:
            raise SemanticRetrievalUnavailable(
                "The selected retrieval model weights are not installed."
            ) from exc
        try:
            from transformers import AutoModel, AutoModelForCausalLM, AutoTokenizer
        except ModuleNotFoundError as exc:
            if exc.name != "transformers":
                raise
            raise SemanticRetrievalUnavailable(
                "The semantic retrieval runtime is not installed."
            ) from exc
        torch.set_num_threads(8)
        self.torch = torch
        self.reranker = reranker
        report("读取分词器")
        self.tokenizer = AutoTokenizer.from_pretrained(
            snapshot, local_files_only=True, padding_side=profile["padding_side"]
        )
        factory = AutoModelForCausalLM if reranker else AutoModel
        report("加载本地模型权重")
        self.model = factory.from_pretrained(
            snapshot,
            local_files_only=True,
            dtype=getattr(torch, profile["inference_dtype"]),
            attn_implementation=profile["attention"],
        )
        report("将模型传入 GPU")
        with _device_memory(torch):
            self.model = self.model.to("cuda").eval()
        report("模型已就绪")

    def warmup(self):
        """Run one public query to initialize inference kernels. Keep no result."""
        if self.reranker:
            self.score("Language", ["Language"])
        else:
            self.encode("Language")

    def _batch(self, texts, *, special=True):
        batch = self.tokenizer(
            texts,
            padding=True,
            truncation=False,
            add_special_tokens=special,
            return_tensors="pt",
        )
        if batch.input_ids.shape[1] > self.profile["max_tokens"]:
            raise ValueError("Input exceeds pinned model limit; no silent truncation")
        return batch.to("cuda")

    def documents(self, texts):
        if self.reranker:
            raise ValueError("Reranker cannot create embeddings")
        with _device_memory(self.torch), self.torch.inference_mode():
            hidden = self.model(**self._batch(texts), use_cache=False).last_hidden_state[:, -1]
            vectors = self.torch.nn.functional.normalize(hidden.float(), dim=1).cpu().numpy()
        if not np.isfinite(vectors).all() or not np.allclose(
            np.linalg.norm(vectors, axis=1), 1, atol=2e-4
        ):
            raise SemanticRetrievalUnavailable("The embedding model returned an invalid vector.")
        return vectors

    def encode(self, query, *, instruction=None):
        if not query.strip():
            raise ValueError("Empty query")
        return self.documents(
            [
                self.profile["embedding"]["query_template"].format(
                    instruction=self.instruction if instruction is None else instruction,
                    query=query,
                )
            ]
        )[0]

    def score(self, query, documents, *, instruction=None):
        if not self.reranker:
            raise ValueError("Embedding model cannot rerank")
        prefix = (
            "<|im_start|>system\nJudge whether the Document meets the requirements based on "
            'the Query and the Instruct provided. Note that the answer can only be "yes" or '
            '"no".<|im_end|>\n<|im_start|>user\n'
        )
        suffix = "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"
        task_instruction = self.instruction if instruction is None else instruction
        texts = [
            prefix + f"<Instruct>: {task_instruction}\n<Query>: {query}\n"
            f"<Document>: {document}" + suffix
            for document in documents
        ]
        if not texts:
            return []
        lengths = [
            len(ids)
            for ids in self.tokenizer(texts, truncation=False, add_special_tokens=False)[
                "input_ids"
            ]
        ]
        if max(lengths) > self.profile["max_tokens"]:
            raise ValueError("Input exceeds pinned model limit; no silent truncation")
        # Similar lengths reduce padding; the token budget also bounds long
        # literature batches while retaining complete individual documents.
        ordered = sorted(range(len(texts)), key=lambda i: (lengths[i], i))
        batches, batch = [], []
        for i in ordered:
            if batch and (
                len(batch) >= self.profile["batch_size"]
                or lengths[i] * (len(batch) + 1) > self.profile["max_tokens"]
            ):
                batches.append(batch)
                batch = []
            batch.append(i)
        if batch:
            batches.append(batch)
        results = [0.0] * len(texts)
        yes = self.tokenizer.convert_tokens_to_ids("yes")
        no = self.tokenizer.convert_tokens_to_ids("no")
        for batch in batches:
            with _device_memory(self.torch), self.torch.inference_mode():
                logits = (
                    self.model(
                        **self._batch([texts[i] for i in batch], special=False),
                        logits_to_keep=1,
                        use_cache=False,
                    )
                    .logits[:, -1]
                    .float()
                )
                values = (logits[:, yes] - logits[:, no]).cpu().tolist()
                if not np.isfinite(values).all():
                    raise SemanticRetrievalUnavailable("The reranker returned a non-finite score.")
                for i, value in zip(batch, values, strict=True):
                    results[i] = float(value)
        return results
