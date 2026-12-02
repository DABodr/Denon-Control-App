"""Construit data/dab_order.json : l'ordre réel des services DAB dans l'ampli, pour les deux
ordres de navigation (DAODR ALP, alphabétique, et DAODR MLT, par multiplex).

Lit les parcours TFANUP/TFANDOWN enregistrés le 01/12/2026 (data/walks/). Chaque pas
donne un couple « service → service suivant ». L'ordre ne suit pas un tri simple
(majuscules, signes), d'où ce relevé. Le serveur le complète à chaque pas observé.
"""
import json, pathlib
root = pathlib.Path(__file__).resolve().parent.parent
seed = json.loads((root / "data" / "seed.json").read_text(encoding="utf-8"))
nxt = {"ALP": {}, "MLT": {}}

def link(order, a, b, way):
    if not a or not b:
        return
    if way == "TFANDOWN":
        a, b = b, a
    if b == "No Service":            # un pas vers « No Service » : bloqué dans ce sens
        nxt[order].setdefault(a, "No Service")
    elif a == "No Service":
        return
    else:
        nxt[order][a] = b

def walk(lines, start_of):
    prev = {}
    for line in lines:
        f = line.rstrip("\n").split("|")
        if len(f) < 4 or not f[2].isdigit():
            continue
        tag, way, i, name = f[0], f[1], int(f[2]), f[3]
        order = "MLT" if tag == "MLT" else "ALP"
        if way == "base":     # une présélection en « No Service » reste à sa place dans la liste
            prev[(tag, "base")] = start_of(tag) if name == "No Service" else name
            continue
        key = (tag, way)
        a = prev.get(key) if i > 1 else prev.get((tag, "base"), start_of(tag))
        link(order, a, name, way)
        prev[key] = name

walks = root / "data" / "walks"
walk(open(walks / "2026-12-01_alp_mlt.txt", encoding="latin-1"), lambda tag: "NOSTALGIE")
walk(open(walks / "2026-12-01_presets.txt", encoding="latin-1"),
     lambda tag: seed["presets"].get(tag[1:], {}).get("name"))
(root / "data" / "dab_order.json").write_text(json.dumps({"next": nxt}, ensure_ascii=False, indent=1), encoding="utf-8")
names = {s["name"] for s in seed["catalogue"]}
linked = {n for o in nxt.values() for pair in o.items() for n in pair}
print(len(nxt["ALP"]), "liens ALP,", len(nxt["MLT"]), "liens MLT ;", len(names - linked), "services du catalogue sans lien :", sorted(names - linked))
