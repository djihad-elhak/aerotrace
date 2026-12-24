"""Lexical (BM25) and dense (ONNX sentence encoder) indexes. CPU only, no network."""

from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path

import numpy as np
import onnxruntime as ort
from scipy import sparse
from tokenizers import Tokenizer

from .config import PART_NAMES
from .parsing import Chunk

ort.set_default_logger_severity(3)
ort.disable_telemetry_events()  # on-premise tool: nothing about its use may leave the machine

TOKEN = re.compile(r"\d+\.\d+|[a-z]+|\d+")
STOP = frozenset(
    [
        "a",
        "an",
        "and",
        "any",
        "are",
        "as",
        "at",
        "be",
        "been",
        "but",
        "by",
        "can",
        "do",
        "does",
        "for",
        "from",
        "has",
        "have",
        "how",
        "if",
        "in",
        "into",
        "is",
        "it",
        "its",
        "may",
        "must",
        "no",
        "not",
        "of",
        "on",
        "or",
        "other",
        "shall",
        "should",
        "so",
        "such",
        "than",
        "that",
        "the",
        "their",
        "them",
        "then",
        "there",
        "these",
        "they",
        "this",
        "those",
        "to",
        "under",
        "was",
        "were",
        "what",
        "when",
        "where",
        "which",
        "while",
        "who",
        "will",
        "with",
        "would",
        "each",
        "except",
        "following",
        "section",
        "paragraph",
        "part",
        "chapter",
    ]
)


def stem(w: str) -> str:
    """Very light suffix stripping: enough for plurals and verb forms, easy to explain."""
    for suf, rep in (("ies", "y"), ("ing", ""), ("ed", ""), ("es", ""), ("s", "")):
        if w.endswith(suf) and len(w) - len(suf) >= 4 and not w.endswith("ss"):
            return w[: len(w) - len(suf)] + rep
    return w


def tokenize(text: str) -> list[str]:
    return [stem(t) for t in TOKEN.findall(text.lower()) if t not in STOP]


def contextual_text(c: Chunk) -> str:
    """A chunk is indexed with its section title and product type, not alone."""
    return f"{c.title}. {PART_NAMES.get(c.part, '')}. {c.text}"


class BM25:
    def __init__(self, texts: list[str], k1: float = 1.2, b: float = 0.75):
        self.vocab: dict[str, int] = {}
        rows, cols, lengths = [], [], []
        for i, t in enumerate(texts):
            toks = tokenize(t)
            lengths.append(len(toks))
            for tok in toks:
                rows.append(i)
                cols.append(self.vocab.setdefault(tok, len(self.vocab)))
        n = len(texts)
        tf = sparse.csr_matrix((np.ones(len(rows)), (rows, cols)), shape=(n, len(self.vocab)))
        tf.sum_duplicates()
        df = np.bincount(tf.indices, minlength=len(self.vocab))
        idf = np.log(1 + (n - df + 0.5) / (df + 0.5))
        norm = k1 * (1 - b + b * np.array(lengths) / max(np.mean(lengths), 1))
        coo = tf.tocoo()
        data = idf[coo.col] * coo.data * (k1 + 1) / (coo.data + norm[coo.row])
        self.weights = sparse.csc_matrix((data, (coo.row, coo.col)), shape=tf.shape)

    def scores(self, query: str) -> np.ndarray:
        ids = [self.vocab[t] for t in tokenize(query) if t in self.vocab]
        if not ids:
            return np.zeros(self.weights.shape[0])
        return np.asarray(self.weights[:, ids].sum(axis=1)).ravel()


def _session(path: Path) -> ort.InferenceSession:
    opts = ort.SessionOptions()
    opts.log_severity_level = 3
    opts.intra_op_num_threads = os.cpu_count() or 1
    return ort.InferenceSession(str(path), opts, providers=["CPUExecutionProvider"])


def _run(sess: ort.InferenceSession, encodings) -> np.ndarray:
    feed = {
        "input_ids": np.array([e.ids for e in encodings], dtype=np.int64),
        "attention_mask": np.array([e.attention_mask for e in encodings], dtype=np.int64),
        "token_type_ids": np.array([e.type_ids for e in encodings], dtype=np.int64),
    }
    names = {i.name for i in sess.get_inputs()}
    return sess.run(None, {k: v for k, v in feed.items() if k in names})[0]


class Encoder:
    """Mean-pooled, L2-normalised sentence embeddings."""

    def __init__(self, model_dir: Path, max_tokens: int = 256):
        self.sess = _session(model_dir / "model.onnx")
        self.tok = Tokenizer.from_file(str(model_dir / "tokenizer.json"))
        self.tok.enable_truncation(max_tokens)
        self.tok.enable_padding()

    def encode(self, texts: list[str], batch: int = 32) -> np.ndarray:
        order = np.argsort([len(t) for t in texts])
        out = np.zeros((len(texts), 384), dtype=np.float32)
        for i in range(0, len(texts), batch):
            idx = order[i : i + batch]
            enc = self.tok.encode_batch([texts[j] for j in idx])
            hidden = _run(self.sess, enc)
            mask = np.array([e.attention_mask for e in enc])[..., None]
            v = (hidden * mask).sum(1) / mask.sum(1)
            out[idx] = v / np.linalg.norm(v, axis=1, keepdims=True)
        return out


class CrossEncoder:
    """Reads query and passage together and returns one relevance logit per pair."""

    def __init__(self, model_dir: Path, max_tokens: int = 384):
        self.sess = _session(model_dir / "model.onnx")
        self.tok = Tokenizer.from_file(str(model_dir / "tokenizer.json"))
        self.tok.enable_truncation(max_tokens, strategy="only_second")
        self.tok.enable_padding()

    def score(self, query: str, passages: list[str], batch: int = 16) -> np.ndarray:
        order = np.argsort([len(p) for p in passages])
        out = np.zeros(len(passages))
        for i in range(0, len(passages), batch):
            idx = order[i : i + batch]
            enc = self.tok.encode_batch([(query, passages[j]) for j in idx])
            out[idx] = _run(self.sess, enc).ravel()
        return out


def cached_embeddings(encoder: Encoder, texts: list[str], cache_dir: Path) -> np.ndarray:
    key = hashlib.sha256("\x00".join(texts).encode()).hexdigest()[:16]
    path = cache_dir / f"emb-{key}.npy"
    if path.exists():
        return np.load(path)
    vectors = encoder.encode(texts)
    cache_dir.mkdir(parents=True, exist_ok=True)
    np.save(path, vectors)
    return vectors
