"""Run the real copier grader (grader/copier_expectancy.py) over the fixture tape."""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "grader"))


def grade_world(world, data_dir=None):
    """Writes the fixture tape, registry and RT cache into a private data dir, runs the grader as
    of the world's end time, and returns (rows_by_addr, trust_dict)."""
    data_dir = data_dir or tempfile.mkdtemp(prefix="degenos-fixture-")
    os.environ["DEGENOS_DATA_DIR"] = data_dir
    os.environ.setdefault("COPY_DELAY_MEDIAN_S", "462")
    import copier_expectancy as CE
    out = os.path.join(data_dir, "output")
    os.makedirs(out, exist_ok=True)
    for name in ("REG", "OUT", "TRUST_OUT", "TAPE", "LAG_FILE", "RISK_CACHE"):
        setattr(CE, name, os.path.join(out, os.path.basename(getattr(CE, name))))
    with open(CE.REG, "w") as fh:
        json.dump(world.registry(), fh)
    with open(CE.RISK_CACHE, "w") as fh:
        json.dump(world.risk_cache(), fh)
    with open(CE.TAPE, "w") as fh:
        fh.write("".join(json.dumps(f) + "\n" for f in world.fills))
    rows = CE.build(as_of=world.end, source=CE.TapeSource(CE.TAPE), write=True, sol_usd=180.0)
    with open(CE.TRUST_OUT) as fh:
        trust = json.load(fh)
    by = {r["addr"]: r for r in rows}
    for r in rows:
        r["eligible"] = CE.eligible(r["addr"], r)
        r["quality_block"] = CE.quality_block(r)
    return by, trust, CE
