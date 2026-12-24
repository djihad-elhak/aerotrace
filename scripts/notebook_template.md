# AeroTrace: answering aviation-regulation questions without inventing anything

**The problem.** An engineer asks: *"What bird weight must a transport airplane survive?"* A language model alone may invent a number. In aviation that is not acceptable.

**The idea.** Do not trust the model. Give it the official text, check every sentence it writes, and refuse when the text has no answer.

## The six steps

1. **Read** the official US aviation regulations (14 CFR).
2. **Cut** them into small passages, each with an exact reference such as § 25.1309(b).
3. **Search** for the 5 best passages for a question.
4. **Refuse** if even the best passage is not relevant enough.
5. **Write** a short answer with Qwen3-8B, using only those passages.
6. **Check** each sentence, and delete the ones the regulation does not support.

At the end, the notebook runs the **final test**: 149 questions that no model has seen, with rules fixed in advance.

## How to run it

1. Right panel: **Accelerator** = GPU T4 x2, **Internet** = On.
2. **Save Version**, then **Save & Run All (Commit)**. You can close the page.
3. When it ends, download `final_test_Qwen3-8B.json` from **Output**.

## 0. Setup

This cell holds every setting. The two thresholds were chosen on separate practice questions, never on test questions.
~~~
import json, re, subprocess, sys, time
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

MODEL = "Qwen/Qwen3-8B"           # the language model, about 16 GB
WORK = Path("/kaggle/working")    # Kaggle keeps the files written here

MAX_WORDS = 200      # maximum size of a passage
N_CANDIDATES = 50    # passages kept by each search method
N_RERANK = 30        # passages read again by the precise model
TOP_K = 5            # passages given to the language model
MIN_SCORE = 0.25     # below this relevance, the system refuses to answer
MIN_SUPPORT = 0.6    # share of a sentence's words that must be in the regulation

subprocess.run([sys.executable, "-m", "pip", "install", "-q",
                "onnxruntime", "accelerate", "transformers>=4.56"], check=True)

import torch
gpus = [torch.cuda.get_device_properties(i) for i in range(torch.cuda.device_count())]
memory = sum(g.total_memory for g in gpus) / 1e9
print([g.name for g in gpus], f"{memory:.0f} GB of GPU memory")
if memory < 24:
    raise RuntimeError("Qwen3-8B needs both GPUs. Right panel > Accelerator > GPU T4 x2.")
~~~
## 1. Read the regulations

The text is public. We download one fixed version from GitHub, so everybody gets the same results. There is one small text file per section.
~~~
CORPUS = Path("/tmp/regulations")
if not CORPUS.exists():
    subprocess.run(["git", "init", "-q", str(CORPUS)], check=True)
    subprocess.run(["git", "-C", str(CORPUS), "fetch", "-q", "--depth", "1",
                    "<<REPO>>", "<<COMMIT>>"], check=True)
    subprocess.run(["git", "-C", str(CORPUS), "checkout", "-q", "FETCH_HEAD"], check=True)

# The parts of the regulations about designing and certifying aircraft
<<PARTS>>

files = [f for part in PART_NAMES for f in sorted((CORPUS / "parts" / f"part-{part}").glob("sec-*.txt"))]
print(len(files), "files. Example, bird strike damage (25.631):\n")
print((CORPUS / "parts/part-25/sec-25.631.txt").read_text()[:900])
~~~
## 2. Cut the text into passages

### 2.1 Find the hierarchy

A regulation is a tree: paragraph **(b)** contains **(1)**, which contains **(i)**, which contains **(A)**. We keep this tree so that every answer can point to one exact paragraph.

**The difficulty:** "(i)" can be the letter after (h) or the Roman number 1. `_levels` decides by looking at the labels before and after it.
~~~
<<PARSE>>


@dataclass
class Section:
    id: str           # "25.1309"
    part: int         # 25
    title: str
    paragraphs: list  # list of Paragraph


def parse_section(raw):
    """Turn one text file into a Section."""
    head = re.search(r"^## § (\d+)\.(\d+[a-z]?)\s*(.*)$", raw, re.M)
    if not head:
        return None
    lines = [ln.strip() for ln in raw[head.end():].splitlines() if ln.strip()]
    if lines and lines[0].startswith("§"):
        lines = lines[1:]                      # the title is written twice
    body = []
    for ln in lines:
        if ln.startswith("Editorial Note") or (ln.startswith("[") and re.search(r"FR|Amdt|Doc\.", ln)):
            break                              # history notes: the rule itself is finished
        if not re.match(r"\(Secs?\. \d", ln):  # legal authority, not a requirement
            body.append(ln)

    split = [_leading_labels(ln) for ln in body]
    stack, paragraphs = [None] * 4, []         # stack = where we are in the tree
    for i, (labels, text) in enumerate(split):
        following = next((s[0][0] for s in split[i + 1:] if s[0]), None)
        for lab, level in zip(labels, _levels(labels, following, stack)):
            stack[level] = lab
            stack[level + 1:] = [None] * (3 - level)
        if text:
            paragraphs.append(Paragraph(tuple(s for s in stack if s is not None), text))
    return Section(f"{head[1]}.{head[2]}", int(head[1]), head[3].strip().rstrip("."), paragraphs)


sections = {}
for f in sorted(files):
    s = parse_section(f.read_text(encoding="utf-8"))
    if s and s.paragraphs and "[Reserved]" not in s.title:
        sections[s.id] = s

print(len(sections), "sections. The tree of 25.1309:\n")
for p in sections["25.1309"].paragraphs[:8]:
    print("    " * len(p.path) + p.label, p.text[:90])
~~~
### 2.2 Make the passages

A section can be too long for the model, so we cut it into passages of at most about 200 words. We cut **between** paragraphs, not in the middle of a sentence, and we repeat the opening line of the parent paragraph so that each passage still makes sense alone.
~~~
<<SPLIT>>


chunks = [c for s in sections.values() for c in chunk_section(s, MAX_WORDS)]
print(len(chunks), "passages. Example:\n")
example = next(c for c in chunks if c.cite.startswith("§ 25.1309(b)"))
print(example.cite, "-", example.title, "\n" + example.text)
~~~
## 3. Search

We use three search methods because each one has a weakness.

| Method | Good at | Weak at |
| --- | --- | --- |
| **Keywords (BM25)** | exact terms, numbers | synonyms |
| **Meaning (embeddings)** | synonyms | exact numbers |
| **Precise reader (cross-encoder)** | judging relevance | slow, so it reads only 30 passages |

### 3.1 Keywords: BM25

**Intuition:** a passage is good if it contains the words of the question, especially the rare ones.

$$\text{score}(q, d) = \sum_{t \in q} \text{idf}(t) \cdot \frac{f(t,d)\,(k_1 + 1)}{f(t,d) + k_1\left(1 - b + b\,\frac{|d|}{L}\right)}$$

- $q$: the question, $d$: a passage, $t$: a word of the question
- $f(t,d)$: how many times $t$ appears in $d$
- $\text{idf}(t)$: large when $t$ is rare in the whole collection
- $|d|$: length of the passage, $L$: average length
- $k_1 = 1.2$, $b = 0.75$: usual constants
~~~
import numpy as np
from scipy import sparse

TOKEN = re.compile(r"\d+\.\d+|[a-z]+|\d+")
STOP = set("""
        <<STOP>>
""".split())  # very common words, ignored


<<BM25>>


def contextual_text(c):
    """Add the title and the aircraft type, so a passage is not indexed alone."""
    return f"{c.title}. {PART_NAMES.get(c.part, '')}. {c.text}"


texts = [contextual_text(c) for c in chunks]
bm25 = BM25(texts)

question = "What bird weight must a transport category airplane survive?"
for i in np.argsort(-bm25.scores(question))[:3]:
    print(f"{bm25.scores(question)[i]:5.1f}  {chunks[i].cite}  {chunks[i].title}")
~~~
### 3.2 Meaning: embeddings, and the precise reader

- **Embedding model (MiniLM):** turns a text into a vector of 384 numbers. Two texts with a similar meaning get close vectors.
- **Cross-encoder:** reads the question and one passage *together* and gives a relevance score.

Both are small and run on the CPU. We check the SHA-256 fingerprint of each file, so a modified file is rejected.
~~~
import hashlib, urllib.request
import onnxruntime as ort
from tokenizers import Tokenizer

HF = "https://huggingface.co/Xenova"
MINILM = f"{HF}/all-MiniLM-L6-v2/resolve/751bff37182d3f1213fa05d7196b954e230abad9"
RERANKER = f"{HF}/ms-marco-MiniLM-L-6-v2/resolve/main"
SMALL_MODELS = {
    "minilm/model.onnx": (f"{MINILM}/onnx/model.onnx", "759c3cd2b7fe7e93933ad23c4c9181b7396442a2ed746ec7c1d46192c469c46e"),
    "minilm/tokenizer.json": (f"{MINILM}/tokenizer.json", "da0e79933b9ed51798a3ae27893d3c5fa4a201126cef75586296df9b4d2c62a0"),
    "reranker/model.onnx": (f"{RERANKER}/onnx/model.onnx", "c623d0bcb99f4622beb413eaef00cfbe5db20df9f1dd982da4b4f26022881870"),
    "reranker/tokenizer.json": (f"{RERANKER}/tokenizer.json", "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66"),
}
MODELS = Path("/tmp/models")
for name, (url, fingerprint) in SMALL_MODELS.items():
    path = MODELS / name
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        urllib.request.urlretrieve(url, path)
    if hashlib.sha256(path.read_bytes()).hexdigest() != fingerprint:
        raise RuntimeError(f"{name} is not the expected file")


class SmallModel:
    def __init__(self, folder, max_tokens, **truncation):
        self.session = ort.InferenceSession(str(MODELS / folder / "model.onnx"), providers=["CPUExecutionProvider"])
        self.tokenizer = Tokenizer.from_file(str(MODELS / folder / "tokenizer.json"))
        self.tokenizer.enable_truncation(max_tokens, **truncation)
        self.tokenizer.enable_padding()

    def run(self, batch):
        enc = self.tokenizer.encode_batch(batch)
        inputs = {"input_ids": np.array([e.ids for e in enc]),
                  "attention_mask": np.array([e.attention_mask for e in enc]),
                  "token_type_ids": np.array([e.type_ids for e in enc])}
        wanted = {i.name for i in self.session.get_inputs()}
        out = self.session.run(None, {k: v for k, v in inputs.items() if k in wanted})[0]
        return out, inputs["attention_mask"]


embedder = SmallModel("minilm", 256)
reader = SmallModel("reranker", 384, strategy="only_second")


def embed(texts, batch=32):
    """One vector of length 1 per text: the average of its word vectors."""
    out = np.zeros((len(texts), 384), dtype=np.float32)
    order = np.argsort([len(t) for t in texts])          # similar lengths together: faster
    for i in range(0, len(texts), batch):
        idx = order[i:i + batch]
        hidden, mask = embedder.run([texts[j] for j in idx])
        v = (hidden * mask[..., None]).sum(1) / mask.sum(1, keepdims=True)
        out[idx] = v / np.linalg.norm(v, axis=1, keepdims=True)
    return out


def relevance(question, passages, batch=16):
    """One relevance score per passage. Higher is better, 0 is about neutral."""
    out = np.zeros(len(passages))
    order = np.argsort([len(p) for p in passages])
    for i in range(0, len(passages), batch):
        idx = order[i:i + batch]
        out[idx] = reader.run([(question, passages[j]) for j in idx])[0].ravel()
    return out


vectors = embed(texts)    # takes a few minutes on the CPU
print("Embedded:", vectors.shape)
~~~
### 3.3 Put the searches together

1. **Aircraft type.** The same subject has different rules for airplanes, helicopters and engines. If the question names one, search only there.
2. **Abbreviations.** "OEI" becomes "OEI (one engine inoperative)".
3. **Keyword and meaning search**, 50 passages each.
4. **Fusion.** The two scores are not on the same scale, so we combine the *ranks*:

$$\text{RRF}(d) = \sum_{r} \frac{1}{60 + \text{rank}_r(d)}$$

where $\text{rank}_r(d)$ is the position of passage $d$ in search $r$. A passage that both methods like goes up.

5. **Precise reading** of the 30 best, and we keep 5.
~~~
<<ROUTES>>


# The regulation has its own list of abbreviations, in section 1.2
ABBREVIATIONS = dict(EXTRA_ABBREVIATIONS)
for p in sections["1.2"].paragraphs:
    if m := re.match(r"([A-Z][A-Z]{2,7}) means (?:an? )?([^.]+)\.", p.text):
        ABBREVIATIONS.setdefault(m[1], m[2])


def expand(question):
    def full(m):
        return f"{m[0]} ({ABBREVIATIONS[m[1]]})" if m[1] in ABBREVIATIONS else m[0]
    return re.sub(r"\b([A-Z]{2,8})s?\b", full, question)


@dataclass
class Hit:
    chunk: Chunk
    score: float


part_of = np.array([c.part for c in chunks])


def search(question):
    parts = route(question, set(PART_NAMES))
    allowed = np.isin(part_of, list(parts)) if parts else np.ones(len(chunks), dtype=bool)
    question = expand(question)

    fused = {}
    for scores in (bm25.scores(question), vectors @ embed([question])[0]):
        scores = np.where(allowed, scores, -np.inf)
        best = [i for i in np.argsort(-scores, kind="stable")[:N_CANDIDATES] if np.isfinite(scores[i])]
        for rank, i in enumerate(best):
            fused[int(i)] = fused.get(int(i), 0) + 1 / (60 + rank + 1)
    candidates = sorted(fused, key=lambda i: -fused[i])[:N_RERANK]

    # A section number written in the question is always read
    named = set(EXPLICIT_SECTION.findall(question))
    candidates += [i for i, c in enumerate(chunks) if c.section in named and i not in candidates]

    scores = relevance(question, [texts[i] for i in candidates])
    return [Hit(chunks[candidates[j]], float(scores[j])) for j in np.argsort(-scores, kind="stable")[:TOP_K]]


for q in (question, "What is the best restaurant near Toulouse airport?"):
    print(q)
    for h in search(q)[:3]:
        print(f"   {h.score:6.2f}  {h.chunk.cite}  {h.chunk.title}")
    print("   ->", "answer" if search(q)[0].score >= MIN_SCORE else "refuse", "\n")
~~~
## 4. Write an answer with the language model

Qwen3-8B is too big for one T4, so `device_map="auto"` shares it between the two.

We ask for a list of short sentences called **claims**. Each claim must name the passage it comes from (S1 to S5). This is what makes the check in step 5 possible.
~~~
from transformers import AutoModelForCausalLM, AutoTokenizer

tokenizer = AutoTokenizer.from_pretrained(MODEL)
llm = AutoModelForCausalLM.from_pretrained(MODEL, dtype=torch.float16, device_map="auto")
print("Model loaded")
~~~
Now the instructions given to the model, and a first try on one question.
~~~
<<SYSTEM>>
FORMAT = '\nReply with JSON only: {"claims": [{"source": "S1", "text": "..."}]}'


def chat(system, user, max_tokens):
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    inputs = tokenizer.apply_chat_template(messages, add_generation_prompt=True, enable_thinking=False,
                                           return_tensors="pt", return_dict=True).to(llm.device)
    out = llm.generate(**inputs, max_new_tokens=max_tokens, do_sample=False,   # always the same answer
                       temperature=None, top_p=None, top_k=None)
    return tokenizer.decode(out[0, inputs["input_ids"].shape[1]:], skip_special_tokens=True)


def write_claims(question, hits):
    """The model's raw text: claims based on the passages."""
    passages = "\n\n".join(f"[S{i}] {h.chunk.cite} {h.chunk.title}\n{h.chunk.text}" for i, h in enumerate(hits, 1))
    return chat(SYSTEM + FORMAT, f"Passages:\n{passages}\n\nQuestion: {question}\nReturn JSON. /no_think", 256)


<<PARSE_CLAIMS>>


raw = write_claims(question, search(question))
print(raw)
if not parse_claims(raw):   # stop now instead of wasting GPU hours
    raise RuntimeError("The model does not follow the JSON format. Look at the text above.")
~~~
## 5. Check every claim

This is the heart of the project. **No AI is used in this cell**, only simple rules, so each decision can be explained. A claim is deleted if:

1. it cites a passage that we did not give,
2. the sentence is not finished,
3. it contains a **number that is not in the passage**,
4. less than 60% of its words come from the passage,
5. it adds a **negation** ("not", "except") that the passage does not have.

**Limit:** these rules do not understand meaning. A sentence can use the right words in the wrong way and still pass.
~~~
<<CHECK>>


source = next(c for c in chunks if c.section == "25.631").text
print("Regulation:", source, "\n")
for claim in ("The empennage must allow continued safe flight and landing after impact with an 8-pound bird.",
              "The empennage must allow continued safe flight and landing after impact with a 9-pound bird.",
              "The pilot should eat a good breakfast."):
    v = check_claim(claim, source, MIN_SUPPORT)
    print("KEPT   " if v.supported else "DELETED", claim, "->", v.reason)
~~~
## 6. The complete system

A claim can be true and still not answer the question. So we add one last check: the precise reader scores the claim against the question.

If no claim survives, we show the regulation itself. The user never sees an unchecked sentence.
~~~
def judge(question, claim, hit):
    """Is this claim supported by its passage, and does it answer the question?"""
    v = check_claim(claim, hit.chunk.text, MIN_SUPPORT)
    if not v.supported:
        return False, v.reason
    text = f"{hit.chunk.title}. {PART_NAMES.get(hit.chunk.part, '')}. {claim}"
    if relevance(expand(question), [text])[0] < MIN_SCORE:
        return False, "true, but does not answer the question"
    return True, "supported"


def valid_claims(raw, hits):
    """(claim, passage) pairs, without the claims that cite a passage that does not exist."""
    pairs = [(text, s) for s, text in parse_claims(raw) if re.fullmatch(r"S\d+", s)]
    return [(text, hits[int(s[1:]) - 1]) for text, s in pairs if 1 <= int(s[1:]) <= len(hits)]


def ask(question):
    print("Q:", question)
    hits = search(question)
    if hits[0].score < MIN_SCORE:
        return print("REFUSED: the regulations do not answer this.\n")
    kept = 0
    for claim, hit in valid_claims(write_claims(question, hits), hits):
        ok, reason = judge(question, claim, hit)
        kept += ok
        print(f"  {'KEPT' if ok else 'DELETED'}: {claim} [{hit.chunk.cite}]" + ("" if ok else f" ({reason})"))
    if not kept:
        print(f"  No sentence survived. Official text {hits[0].chunk.cite}: {hits[0].chunk.text[:300]}")
    print()


ask("What bird weight must a transport category airplane survive?")
ask("How quickly must passengers be able to evacuate a large airplane?")
ask("What is the best restaurant near Toulouse airport?")
# Write your own question here:
# ask("...")
~~~
## 7. The final test

These 149 questions are new. No model has answered them before.

- **89 have an answer** in the regulations. Each line gives the question, the right paragraph, and the facts a correct answer must contain (`|` means "or").
- **60 have no answer** in our text. The right behaviour is to refuse.

**Limit:** an AI wrote and reviewed these questions. No aviation expert has checked them.
~~~
QUESTIONS = [
    # (id, question, right paragraph, facts that a correct answer must contain)
<<QUESTIONS>>
]
print(sum(q[2] is not None for q in QUESTIONS), "with an answer,", sum(q[2] is None for q in QUESTIONS), "without")
~~~
### 7.1 What we compare

| System | What it does |
| --- | --- |
| **plain_rag** | The model with the passages. It is **told** that it may refuse. No check |
| **rule_a** | AeroTrace today: refuse when the best passage scores below 0.25 |
| **rule_b** | AeroTrace, new idea: answer if at least one checked claim survives, even below 0.25 |
| **rule_c** | AeroTrace, stricter idea: answer **only** if at least one checked claim survives |
| **extractive** | No language model: show the best passage |

**What we already know.** The search step does not need the language model, so it was measured first. The threshold of rule A lets 17 of the 60 impossible questions through. Rule C was added for that reason, before the model answered any of these questions.

**Rules written before the run** (`eval/PROTOCOL_V2.md`):

- Rule C replaces rule A if it gives fewer false answers (corrected $p < 0.05$) **and** loses at most 5 correct answers out of 89.
- Otherwise, rule B replaces rule A if it gives more correct answers **and** at most 2 more false answers out of 60.

For each question the model writes two texts: one for plain RAG, one for AeroTrace. Each is saved at once, so finished questions are not run again if the files are still there.
~~~
MAY_REFUSE = ' If the passages do not answer the question, reply {"claims": []}.'


def write_plain(question, hits):
    """Plain RAG: the same prompt, plus the permission to refuse."""
    passages = "\n\n".join(f"[S{i}] {h.chunk.cite} {h.chunk.title}\n{h.chunk.text}" for i, h in enumerate(hits, 1))
    return chat(SYSTEM + FORMAT + MAY_REFUSE, f"Passages:\n{passages}\n\nQuestion: {question}\nReturn JSON. /no_think", 256)


raw_file = WORK / "final_outputs_Qwen3-8B.jsonl"
saved = {}
if raw_file.exists():
    saved = {r["id"]: r for r in map(json.loads, raw_file.read_text("utf-8").splitlines())}

for n, (qid, q, gold, facts) in enumerate(QUESTIONS, 1):
    if qid not in saved:
        hits, start = search(q), time.perf_counter()
        aerotrace = write_claims(q, hits)
        seconds = time.perf_counter() - start
        saved[qid] = {"id": qid, "model": MODEL, "aerotrace": aerotrace, "plain": write_plain(q, hits), "generation_s": seconds}
        with raw_file.open("a", encoding="utf-8") as f:
            f.write(json.dumps(saved[qid], ensure_ascii=False) + "\n")
    print(f"{n}/{len(QUESTIONS)}  {qid}  {saved[qid]['generation_s']:.0f}s", flush=True)
~~~
### 7.2 Score

An answer is **correct** when it contains all the expected facts. For a question without an answer, any answer is a **false answer**.
~~~
def has_facts(answer, facts):
    return all(re.search(f, normalize(answer)) for f in facts)


rows = []
for qid, q, gold, facts in QUESTIONS:
    start = time.perf_counter()
    raw, hits = saved[qid], search(q)
    search_seconds = time.perf_counter() - start
    claims = []
    for text, hit in valid_claims(raw["aerotrace"], hits):
        ok, reason = judge(q, text, hit)
        claims.append({"text": text, "cite": hit.chunk.cite, "section": hit.chunk.section, "ok": ok, "reason": reason})
    kept = " ".join(c["text"] for c in claims if c["ok"])
    best, relevant = hits[0].chunk.text, hits[0].score >= MIN_SCORE

    answers = {   # None = the system refuses
        "plain_rag": " ".join(text for text, _ in valid_claims(raw["plain"], hits)) or None,
        "rule_a": (kept or best) if relevant else None,
        "rule_b": kept or (best if relevant else None),
        "rule_c": kept or None,
        "extractive": best if relevant else None,
    }
    rows.append({"id": qid, "question": q, "gold": gold, "score": round(hits[0].score, 2), "claims": claims,
                 "retrieval_s": search_seconds, "generation_s": raw["generation_s"],
                 "systems": {name: {"answered": a is not None, "correct": bool(a and gold and has_facts(a, facts)), "answer": a}
                             for name, a in answers.items()}})
print("Scored", len(rows), "questions")
~~~
### 7.3 Results

- The brackets are a **95% confidence interval** (bootstrap: we draw the questions again at random 5,000 times).
- The **McNemar test** compares two systems on the same questions. It looks only at the questions where one is right and the other is wrong.
- We run six tests, so we correct the $p$-values with **Holm's method**. $p$ is the probability of a gap at least this large if the two systems were equally good. Below 0.05, we call the difference real.
~~~
import pandas as pd
from scipy.stats import binomtest
pd.set_option("display.width", 200)

with_answer = [r for r in rows if r["gold"]]
without_answer = [r for r in rows if not r["gold"]]


def rate(rows, system, key):
    """Share of the questions where `key` is true, with its 95% interval."""
    v = np.array([r["systems"][system][key] for r in rows], dtype=float)
    draws = np.random.default_rng(0).choice(v, (5000, len(v))).mean(1)
    return float(v.mean()), float(np.percentile(draws, 2.5)), float(np.percentile(draws, 97.5))


def show(x):
    return f"{x[0]:.0%}  [{x[1]:.0%}, {x[2]:.0%}]"


summary = {s: {"correct": rate(with_answer, s, "correct"), "false_answers": rate(without_answer, s, "answered")}
           for s in rows[0]["systems"]}
print(pd.DataFrame({s: {f"correct ({len(with_answer)})": show(m["correct"]),
                        f"false answers ({len(without_answer)})": show(m["false_answers"])}
                    for s, m in summary.items()}).T.to_string())

tests = []
for new, old in (("rule_c", "rule_a"), ("rule_b", "rule_a"), ("rule_a", "plain_rag")):
    for name, group, key in (("correct", with_answer, "correct"), ("false answers", without_answer, "answered")):
        more = sum(r["systems"][new][key] and not r["systems"][old][key] for r in group)
        less = sum(r["systems"][old][key] and not r["systems"][new][key] for r in group)
        p = binomtest(more, more + less).pvalue if more + less else 1.0
        tests.append({"comparison": f"{new} vs {old}", "measure": name, "more": more, "less": less, "p": p})
running = 0.0
for rank, t in enumerate(sorted(tests, key=lambda t: t["p"])):   # Holm's correction
    running = max(running, min(1.0, t["p"] * (len(tests) - rank)))
    t["p_corrected"] = running
print("\n" + pd.DataFrame(tests).round(4).to_string(index=False))

counts = {s: (sum(r["systems"][s]["correct"] for r in with_answer), sum(r["systems"][s]["answered"] for r in without_answer))
          for s in summary}
p_c = next(t["p_corrected"] for t in tests if t["comparison"] == "rule_c vs rule_a" and t["measure"] == "false answers")
(a_ok, a_bad), (b_ok, b_bad), (c_ok, c_bad) = (counts[r] for r in ("rule_a", "rule_b", "rule_c"))
if c_bad < a_bad and p_c < 0.05 and a_ok - c_ok <= 5:
    decision = "rule_c"
elif b_ok > a_ok and b_bad - a_bad <= 2:
    decision = "rule_b"
else:
    decision = "rule_a"
print("\nDecision, by the rules fixed in advance:", decision)

result = {"test": "final", "model": MODEL, "n_answerable": len(with_answer), "n_unanswerable": len(without_answer),
          "systems": summary, "tests": tests, "decision": decision, "rows": rows}
out = WORK / "final_test_Qwen3-8B.json"
out.write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
print("\nDownload this file from Output:", out.name)
~~~
### 7.4 The mistakes

Read them one by one. They teach more than the percentages.
~~~
print("System:", decision)
for r in rows:
    a = r["systems"][decision]
    if (r["gold"] and not a["correct"]) or (not r["gold"] and a["answered"]):
        print(f"\n{r['id']} {r['question']}  (right paragraph: {r['gold'] or 'none, must refuse'}, relevance {r['score']})")
        print("   answer:", (a["answer"] or "REFUSED")[:300].replace("\n", " "))
~~~
## Before you use these numbers

- Report both results: correct answers **and** false answers.
- Say that an AI wrote and reviewed the questions.
- The rules check words and numbers, not meaning. A human must still read the official text.
