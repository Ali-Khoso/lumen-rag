from app.evaluate import GATES, run


def test_quality_gates_hold():
    m = run(verbose=False)
    for k, gate in GATES.items():
        assert m[k] >= gate, f"{k}={m[k]:.2f} is below the gate {gate}"
