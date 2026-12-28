"""Turns text into vectors on this computer. No question and no passage is sent to a provider.

The model is BAAI/bge-small-en-v1.5 (MIT licence, 133 MB). `python -m case_assistant.embedding` downloads it once.
"""
from __future__ import annotations

import hashlib
import urllib.request

import numpy as np

from case_assistant.config import EMBEDDING_DIR

REVISION = "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"
SOURCE = f"https://huggingface.co/BAAI/bge-small-en-v1.5/resolve/{REVISION}/"
FILES = {"model.onnx": ("onnx/model.onnx", "828e1496d7fabb79cfa4dcd84fa38625c0d3d21da474a00f08db0f559940cf35"),
         "tokenizer.json": ("tokenizer.json", "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66")}
QUESTION = "Represent this sentence for searching relevant passages: "      # the model was trained with these words


class Embedder:
    def __init__(self):
        import onnxruntime
        from tokenizers import Padding, Tokenizer, Truncation
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = 2
        self.session = onnxruntime.InferenceSession(str(EMBEDDING_DIR / "model.onnx"), options,
                                                    providers=["CPUExecutionProvider"])
        self.inputs = {i.name for i in self.session.get_inputs()}
        self.tokenizer = Tokenizer.from_file(str(EMBEDDING_DIR / "tokenizer.json")).compile()
        self.options = {"padding": Padding(), "truncation": Truncation(max_length=512)}

    @staticmethod
    def available() -> bool:
        return all((EMBEDDING_DIR / name).exists() for name in FILES)

    def question(self, text: str) -> np.ndarray:
        return self._embed([QUESTION + text])[0]

    def passages(self, texts: list[str]) -> np.ndarray:
        order = sorted(range(len(texts)), key=lambda i: len(texts[i]))      # similar lengths together need less padding
        vectors = np.vstack([self._embed([texts[i] for i in order[n:n + 16]]) for n in range(0, len(order), 16)])
        return vectors[np.argsort(order)]

    def _embed(self, texts: list[str]) -> np.ndarray:
        encoded = self.tokenizer.encode_batch(texts, **self.options)
        values = {"input_ids": [e.ids for e in encoded], "attention_mask": [e.attention_mask for e in encoded],
                  "token_type_ids": [e.type_ids for e in encoded]}
        output = self.session.run(None, {k: np.array(v, dtype=np.int64) for k, v in values.items() if k in self.inputs})[0]
        first = output[:, 0]                                                # this model uses the vector of the first token
        return first / np.linalg.norm(first, axis=1, keepdims=True)


def download() -> None:
    EMBEDDING_DIR.mkdir(parents=True, exist_ok=True)
    for name, (path, expected) in FILES.items():
        target = EMBEDDING_DIR / name
        if target.exists() and hashlib.sha256(target.read_bytes()).hexdigest() == expected:
            continue
        with urllib.request.urlopen(SOURCE + path, timeout=120) as response:
            content = response.read()
        if hashlib.sha256(content).hexdigest() != expected:
            raise SystemExit(f"{name} is not the expected file")
        target.write_bytes(content)
        print(f"{name}: {len(content) / 1e6:.0f} MB")


if __name__ == "__main__":
    download()
