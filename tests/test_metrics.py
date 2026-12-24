import math
import random

from prometheus_client import REGISTRY

from aerotrace.metrics import Monitor, psi, reason_group, shares


def answer(score, status="answered", rejected=()):
    return {"status": status, "claims": [{}], "rejected": [{"reason": r} for r in rejected],
            "timings": {"retrieval_s": 0.2}, "confidence": score}  # fmt: skip


def test_drift_is_small_for_similar_questions_and_large_for_new_ones():
    m, rng = Monitor(), random.Random(0)
    same = [rng.gauss(5, 2) for _ in range(200)]
    other = [rng.gauss(-6, 2) for _ in range(200)]
    assert shares(same) and math.isclose(sum(shares(same)), 1)
    assert psi(m.reference, same) < 0.25 < psi(m.reference, other)


def test_drift_waits_for_enough_questions():
    m = Monitor()
    for _ in range(49):
        m.observe(answer(-9.0, "refused"))
    before = REGISTRY.get_sample_value("aerotrace_relevance_psi")
    m.observe(answer(-9.0, "refused"))
    after = REGISTRY.get_sample_value("aerotrace_relevance_psi")
    assert (before is None or math.isnan(before)) and after > 0.25


def test_reasons_become_a_fixed_set_of_labels():
    assert reason_group("number not in source: 9") == "number not in source"
    assert reason_group("only 12% of its terms are in the source") == "too few source terms"
    assert reason_group("something new") == "other"
