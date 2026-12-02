"""Construit data/seed.json à partir des relevés de CODEX.md (présélections et catalogue DAB)."""
import json, re, pathlib
root = pathlib.Path(__file__).resolve().parent.parent
text = (root / "CODEX.md").read_text(encoding="utf-8")

def rows(section_start, section_end):
    part = text.split(section_start, 1)[1].split(section_end, 1)[0]
    for line in part.splitlines():
        if line.startswith("| ") and not line.startswith("| ---"):
            yield [c.strip() for c in line.strip().strip("|").split("|")]

presets = {}
for c in rows("#### Parcours des 34 présélections", "Remarques :"):
    if not c[0].isdigit():
        continue
    n, _, stn, enl, frq, qua, lock = c
    presets[f"{int(n):02d}"] = {"name": stn, "ensemble": enl, "freq": frq,
                               "sound": "pas de son" not in lock}

catalogue = []
for c in rows("<summary>Catalogue complet", "</details>"):
    if c[0] == "Service":
        continue
    name, enl, frq, son = c
    catalogue.append({"name": name, "ensemble": enl, "freq": frq.strip("`"),
                      "status": "active" if son == "oui" else "silent",
                      "checked": "2026-12-01"})
fm = []
part = text.split("Stations trouvées par la recherche automatique", 1)[1].split("La station de départ", 1)[0]
for f, name in re.findall(r"(\d+,\d+) \| ([^|]+?) \|", part):
    fm.append({"mhz": float(f.replace(",", ".")), "name": name.strip()})
fm.sort(key=lambda x: x["mhz"])
out = {"presets": presets, "catalogue": catalogue, "fm": fm}
(root / "data" / "seed.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(presets), "présélections,", len(catalogue), "services,",
      sum(s["status"] == "active" for s in catalogue), "actifs,", len(fm), "stations FM")
