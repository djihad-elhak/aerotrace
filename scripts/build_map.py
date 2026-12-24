"""The reference graph for the website's aircraft map: every section, and who cites whom.

python scripts/build_map.py
"""

import json
from pathlib import Path

from aerotrace.config import Settings
from aerotrace.impact import ImpactAnalyzer
from aerotrace.parsing import load_corpus

sections = load_corpus(Settings().corpus_dir)
analyzer = ImpactAnalyzer(sections)
index = {s: i for i, s in enumerate(sections)}
links = set()
for s in sections:
    for d in analyzer.analyze(s)["direct"]:
        other = d["citation"].replace("§ ", "").split("(")[0]
        if other != s and other in index:
            links.add((index[other], index[s]))  # other cites s
out = {"sections": [[s, x.title] for s, x in sections.items()], "links": sorted(links)}
path = Path(__file__).parents[1] / "lab" / "web" / "src" / "map.json"
path.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), "utf-8")
print(len(sections), "sections,", len(links), "links,", path.stat().st_size // 1024, "KB")
