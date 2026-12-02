"""Simulateur du port 23 du Denon, pour développer sans toucher à l'ampli.

Reproduit les comportements relevés dans CODEX.md : calage DAB en plusieurs blocs,
« No Service » qui bloque TFANUP, TFANUP ignoré pendant un changement de service,
TMANFM ignoré pendant un calage, volume MV30 à l'allumage, réponses diffusées à tous les clients.

    python3 tools/fake_denon.py --port 2323
    python3 server/app.py --denon 127.0.0.1:2323
"""
import argparse
import asyncio
import json
import pathlib
import random

DATA = pathlib.Path(__file__).resolve().parent.parent / "data"
SEED = json.loads((DATA / "seed.json").read_text(encoding="utf-8"))
ORDER = json.loads((DATA / "dab_order.json").read_text(encoding="utf-8"))["next"]


def service_list(nxt, catalogue):
    """Liste de services dans l'ordre réel relevé (chaînes de liens), « No Service » compris."""
    by_name = {s["name"]: s for s in catalogue}
    targets = {b for b in nxt.values()}
    out, placed = [], set()
    for head in [a for a in nxt if a not in targets] + list(nxt):
        cur = head
        while cur and cur not in placed and cur != "No Service":
            out.append(by_name.get(cur, {"name": cur, "status": "active"}))
            placed.add(cur)
            cur = nxt.get(cur)
        if cur == "No Service":
            out.append({"name": "No Service"})
    out += [s for s in catalogue if s["name"] not in placed]
    return out


def ascii_denon(s):
    return "".join(c if ord(c) < 128 else " " for c in s)


class Amp:
    def __init__(self):
        self.clients = set()
        self.power, self.zone, self.source = "ON", "ON", "TUNER"
        self.vol, self.mute, self.band, self.fm_mode = 0.0, False, "DAB", "AUTO"
        self.dynvol, self.dyneq, self.rstr = "MED", "ON", "OFF"
        self.lists = {m: service_list(ORDER[m], SEED["catalogue"]) for m in ("ALP", "MLT")}
        self.order = "ALP"
        self.services = self.lists["ALP"]
        self.presets = {n: p["name"] for n, p in SEED["presets"].items()}
        self.idx = next(i for i, s in enumerate(self.services) if s["name"] == "NOSTALGIE")
        self.preset = "01"
        self.da = {"STN": "NOSTALGIE", "PTY": "Oldies Music", "ENL": "M tropolitain 1",
                   "FRQ": "9D:208.064MHz", "QUA": "68", "INF": "STEREO"}
        self.fm, self.fm_name = 9350, "MUSIQUE"
        self.tuning = None   # tâche de calage en cours

    def emit(self, *lines):
        data = "".join(l + "\r" for l in lines).encode("latin-1")
        for w in list(self.clients):
            w.write(data)

    def emit_da(self):
        self.emit(*[f"DA{k} {v}" for k, v in self.da.items()])

    def vol_str(self):
        w = int(self.vol)
        return f"MV{w:02d}5" if self.vol - w else f"MV{w:02d}"

    @property
    def busy(self):
        return self.tuning is not None and not self.tuning.done()

    def tune(self, index):
        self.idx = index % len(self.services)
        if self.tuning and not self.tuning.done():
            self.tuning.cancel()
        self.tuning = asyncio.create_task(self._lock(self.services[self.idx]))

    async def _lock(self, s):
        self.da = {"STN": "", "PTY": "None", "ENL": "", "FRQ": "", "QUA": "100", "INF": ""}
        self.emit_da()
        await asyncio.sleep(0.25)
        if s["name"] == "No Service":
            self.da["STN"] = "No Service"
            self.emit_da()
            return
        self.da.update(STN=ascii_denon(s["name"]), ENL=ascii_denon(s.get("ensemble", "")), FRQ="5B:176.640MHz",
                       QUA=str(random.randint(70, 95)))
        self.emit_da()
        await asyncio.sleep(random.uniform(3, 7))
        if s.get("status") == "active":
            self.da.update(FRQ=s.get("freq", ""), QUA=str(random.randint(40, 100)), INF="STEREO")
            self.emit_da()
            self.emit("SYSDA AAC")

    async def handle(self, cmd):
        c = cmd.strip()
        if c == "PW?":
            self.emit("PW" + self.power)
        elif c == "ZM?":
            self.emit("ZM" + self.zone)
        elif c in ("ZMON", "PWON"):
            self.power = self.zone = "ON"
            self.vol = 30.0
            self.emit("PWON", "ZMON", "MV30", "MVMAX 665")
            await asyncio.sleep(1)
            self.emit("MVMAX 785", f"SI{self.source}")
            self.emit_da()
        elif c in ("ZMOFF", "PWSTANDBY"):
            self.power, self.zone, self.mute = "STANDBY", "OFF", False
            self.emit("PWSTANDBY", "ZMOFF", "MUOFF", "MVMAX 665")
        elif c == "SI?":
            self.emit("SI" + self.source)
        elif c.startswith("SI"):
            self.source = c[2:]
            self.emit("SI" + self.source, f"PSDYNVOL {self.dynvol}", f"PSDYNEQ {self.dyneq}", f"PSRSTR {self.rstr}")
            if self.source == "TUNER":
                self.emit_da()
        elif c == "MV?":
            self.emit(self.vol_str(), "MVMAX 785")
        elif c in ("MVUP", "MVDOWN"):
            self.vol = max(0, min(98, self.vol + (0.5 if c == "MVUP" else -0.5)))
            self.emit(self.vol_str(), "MVMAX 785")
        elif c.startswith("MV") and c[2:].isdigit():
            self.vol = int(c[2:4]) + (0.5 if len(c) == 5 else 0)
            self.emit(self.vol_str(), "MVMAX 785")
        elif c == "MU?":
            self.emit("MUON" if self.mute else "MUOFF")
        elif c in ("MUON", "MUOFF"):
            self.mute = c == "MUON"
            self.emit(c)
        elif c == "TMAN?":
            self.emit("TMAN" + self.band, "TMAN" + self.fm_mode)
            if self.band == "DAB":
                self.emit_da()
        elif c == "TMANFM":
            if self.band == "DAB" and self.busy:
                return                                  # ignoré pendant un calage
            self.band = "FM"
            self.emit("TPANOFF", "TMANFM", "TMANAUTO", "TFANNAME", "TFAN000000")
            await asyncio.sleep(0.7)
            self.emit(f"TFAN{self.fm:06d}", f"TFANNAME {self.fm_name}")
        elif c == "TMANDAB":
            self.band = "DAB"
            self.emit("TMANDAB")
            self.tune(self.idx)
        elif c in ("TMANAUTO", "TMANMANUAL"):
            self.fm_mode = c[4:]
            self.emit(c)
        elif c == "TPAN?":
            self.emit("TPAN" + (self.preset or "OFF"))
        elif c in ("TPANUP", "TPANDOWN"):
            n = int(self.preset or "01") + (1 if c == "TPANUP" else -1)
            n = 1 if n > 34 else 34 if n < 1 else n
            await self.handle(f"TPAN{n:02d}")
        elif c.startswith("TPAN") and c[4:].isdigit():
            n = c[4:]
            if n in self.presets and self.band == "DAB":
                self.preset = n
                self.emit("TPAN" + n)
                idx = next((i for i, s in enumerate(self.services) if s["name"] == self.presets[n]), 0)
                self.tune(idx)
        elif c in ("TFANUP", "TFANDOWN"):
            up = c == "TFANUP"
            if self.band == "DAB":
                if self.da["STN"] == "No Service" or (self.busy and not self.da["STN"]):
                    return                              # ignoré
                self.preset = None
                self.emit("TPANOFF")
                self.tune(self.idx + (1 if up else -1))
            else:
                if self.fm_mode == "MANUAL":
                    self.fm += 5 if up else -5
                    self.emit(f"TFAN{self.fm:06d}", "TFANNAME")
                    return
                stations = [int(f["mhz"] * 100) for f in SEED["fm"]]
                nxt = [f for f in stations if (f > self.fm if up else f < self.fm)]
                target = (min(nxt) if up else max(nxt)) if nxt else (stations[0] if up else stations[-1])
                for f in range(self.fm, target, 50 if target > self.fm else -50)[:8]:
                    self.emit(f"TFAN{f:06d}")
                    await asyncio.sleep(0.4)
                self.fm = target
                self.fm_name = next(f["name"] for f in SEED["fm"] if int(f["mhz"] * 100) == target)
                self.emit(f"TFAN{self.fm:06d}", "TFANNAME", f"TFANNAME {self.fm_name}")
        elif c.startswith("TFAN") and c[4:].isdigit() and self.band == "FM":
            f = int(c[4:])
            if 8750 <= f <= 10800:
                self.fm = f
                name = next((x["name"] for x in SEED["fm"] if int(x["mhz"] * 100) == f), "")
                self.fm_name = name
                self.emit(c, "TFANNAME", f"TFANNAME {name}")
        elif c == "TFAN?" and self.band == "FM":
            self.emit(f"TFAN{self.fm:06d}")
        elif c == "TFANNAME?" and self.band == "FM":
            self.emit(f"TFANNAME {self.fm_name}")
        elif c == "DA ?":
            if self.band == "DAB":
                if self.da.get("INF"):
                    self.da["QUA"] = str(max(0, min(100, int(self.da["QUA"]) + random.randint(-4, 4))))
                self.emit_da()
        elif c.startswith("PSDYNVOL"):
            self.dynvol = c[9:] if c[9:] != "?" else self.dynvol
            self.emit(f"PSDYNVOL {self.dynvol}")
        elif c.startswith("PSDYNEQ"):
            self.dyneq = c[8:] if c[8:] != "?" else self.dyneq
            self.emit(f"PSDYNEQ {self.dyneq}")
        elif c.startswith("PSRSTR"):
            self.rstr = c[7:] if c[7:] != "?" else self.rstr
            self.emit(f"PSRSTR {self.rstr}")
        elif c == "MS?":
            self.emit("MSSTEREO")
        elif c == "DAODR ?":
            self.emit(f"DAODR {self.order}")
        elif c in ("DAODR ALP", "DAODR MLT"):
            name = self.services[self.idx]["name"]
            self.order = c[6:]
            self.services = self.lists[self.order]
            self.idx = next((i for i, x in enumerate(self.services) if x["name"] == name), 0)
            self.emit(c)
        elif c == "STBY?":
            self.emit("STBY15M")
        elif c == "OPTPSTUNER ?":
            self.emit(*[f"OPTPSTUNER{n:02d} {'OFF' if f'{n:02d}' in self.presets else 'ON'}" for n in range(1, 57)])
        elif c == "XSCAN":                         # réservé aux essais : imite une recherche DAB à la télécommande
            self.emit("MNMEN ON")
            await asyncio.sleep(1)
            self.emit("MNMEN OFF")
            if self.tuning and not self.tuning.done():
                self.tuning.cancel()
            self.da = {"STN": "", "PTY": "None", "ENL": "", "FRQ": "", "QUA": "100", "INF": ""}
            self.scanning = True
            for _ in range(13):
                self.emit_da()
                await asyncio.sleep(2)
            self.scanning = False
            self.preset = None
            self.tune(3)
            await asyncio.sleep(0.3)
            self.emit("TPANOFF")
        elif c == "Z2?":
            self.emit("Z2OFF")


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=2323)
    args = ap.parse_args()
    amp = Amp()

    async def client(reader, writer):
        amp.clients.add(writer)
        buf = b""
        try:
            while data := await reader.read(1024):
                buf += data
                *cmds, buf = buf.split(b"\r")
                for c in cmds:
                    asyncio.create_task(amp.handle(c.decode("latin-1")))
        finally:
            amp.clients.discard(writer)

    server = await asyncio.start_server(client, "127.0.0.1", args.port)
    print(f"simulateur Denon sur 127.0.0.1:{args.port}")
    await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main())
