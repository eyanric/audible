"""Record rostered counts, baselines and every player's VORP: each pinned board x each league file.
usage: record.py OUT.json   (run on the unchanged code, then again after the fix; diff the two)"""
import json
import sys
from pathlib import Path

from audible.config import load_league
from audible.models import PlayerProjection
from audible.value import assign_starters, compute_vorp, rostered_counts

REPO = Path(__file__).resolve().parents[2]
out = {}
for lp in sorted((REPO / "leagues").glob("*.toml")):
    cfg = load_league(lp)
    for bp in sorted((REPO / "scripts/fixtures").glob("qa-board-*.json")):
        ents = json.loads(bp.read_text())["entries"]
        ps = [
            PlayerProjection(
                player_id=e["player_id"],
                name=e["name"],
                primary_position=e["position"],
                eligible_positions=frozenset(e["eligible_positions"]),
                team=e["team"],
                points=e["points"],
            )
            for e in ents
            if e["position"] in cfg.positions
        ]
        st = assign_starters(ps, cfg)
        ro = rostered_counts(ps, cfg, st)
        entries, lv = compute_vorp(ps, cfg)
        out[f"{cfg.key}|{bp.stem}"] = {
            "n": len(ps),
            "rostered": dict(sorted(ro.items())),
            "baselines": {
                k: [v.points, v.starters_used, v.rostered, v.replacement_rank]
                for k, v in sorted(lv.items())
            },
            "vorp": [[e.projection.player_id, repr(e.vorp), e.is_starter] for e in entries],
        }
Path(sys.argv[1]).write_text(json.dumps(out, indent=0))
for k, v in out.items():
    print(k, v["n"], v["rostered"])
