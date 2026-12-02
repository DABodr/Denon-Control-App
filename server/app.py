"""Serveur web de la télécommande Denon : sert la page, l'API et le flux d'état en direct.

Lancement : python3 server/app.py [--denon 192.168.1.156] [--port 8095]
Aucune dépendance hors bibliothèque standard.
"""
import argparse
import asyncio
import heapq
import json
import logging
import mimetypes
import pathlib
import time
from urllib.parse import urlsplit

from denon import Denon, volume_command

ROOT = pathlib.Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
DATA = ROOT / "data"
STORE = DATA / "store.json"
SEED = DATA / "seed.json"
ORDER_SEED = DATA / "dab_order.json"
MAX_NAV_STEPS = 40

LIVE_POLL = 5          # s, relecture de DA ? quand quelqu'un utilise la page
LIVE_WINDOW = 600      # s après la dernière action pour garder la relecture rapide
KEEPALIVE_POLL = 30    # s (valeur vérifiée le 01/12), relecture lente qui empêche la veille automatique (STBY15M)

log = logging.getLogger("app")

DEFAULT_SETTINGS = {
    "volume_limit": 60,        # MV60 = -20 dB : plafond des commandes envoyées par l'app
    "keepalive_minutes": 180,  # garder l'ampli allumé sur le tuner, après la dernière action
    "sources": ["TUNER", "TV"],
}


def norm(name):
    """Nom comparable : l'ampli remplace les accents par des espaces."""
    return "".join(c if ord(c) < 128 else " " for c in (name or "")).strip()


class Store:
    """Présélections apprises, catalogue DAB, favoris et réglages (data/store.json)."""

    def __init__(self):
        seed = json.loads(SEED.read_text(encoding="utf-8")) if SEED.exists() else {}
        self.data = json.loads(STORE.read_text(encoding="utf-8")) if STORE.exists() else {}
        for key, default in (("presets", {}), ("catalogue", []), ("fm", [])):
            self.data.setdefault(key, seed.get(key, default))
        order = json.loads(ORDER_SEED.read_text(encoding="utf-8"))["next"] if ORDER_SEED.exists() else {}
        learned = self.data.setdefault("order", {})
        for mode in ("ALP", "MLT"):
            learned[mode] = {**order.get(mode, {}), **learned.get(mode, {})}
        self.data["settings"] = {**DEFAULT_SETTINGS, **self.data.get("settings", {})}
        self.data.setdefault("favorites", [])
        self.save()

    def save(self):
        tmp = STORE.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(STORE)

    def restore_accents(self, text):
        """L'ampli remplace chaque caractère accentué par une espace : « M tropolitain 1 »
        redevient « Métropolitain 1 » si ce nom est connu (relevés, catalogue)."""
        if " " not in text:
            return text
        d = self.data
        known = {s["name"] for s in d["catalogue"]} | {s.get("ensemble", "") for s in d["catalogue"]}
        known |= {p["name"] for p in d["presets"].values()} | {p.get("ensemble", "") for p in d["presets"].values()}
        for k in known:
            if len(k) == len(text) and k != text and all(
                    a == b or (a == " " and ord(b) > 127) for a, b in zip(text, k)):
                return k
        return text

    def link(self, mode, a, b):
        """Pas observé : dans l'ordre `mode`, le service suivant `a` est `b`."""
        a, b = norm(a), norm(b)
        if mode in self.data["order"] and a and b and self.data["order"][mode].get(a) != b:
            self.data["order"][mode][a] = b
            self.save()

    def plan(self, target, current, mode_now):
        """Chemin le plus court vers `target` : liste d'étapes ("preset", n) / ("order", mode) /
        ("step", ±1, nom attendu). Départ : la station en cours ou une présélection."""
        target = norm(target)
        nxt = {m: {norm(a): norm(b) for a, b in o.items()} for m, o in self.data["order"].items()}
        prv = {m: {b: a for a, b in o.items() if b != "No Service"} for m, o in nxt.items()}
        heap, n = [], 0
        def push(cost, node, path):
            nonlocal n
            n += 1
            heapq.heappush(heap, (cost, n, node, path))
        if current:
            push(0, (norm(current), mode_now), [])
        for num, p in self.data["presets"].items():
            push(1, (norm(p["name"]), mode_now), [("preset", num)])
        seen = set()
        while heap:
            cost, _, (name, mode), path = heapq.heappop(heap)
            if (name, mode) in seen or cost > MAX_NAV_STEPS:
                continue
            seen.add((name, mode))
            if name == target:
                return path
            for m in nxt:
                if m != mode:
                    push(cost + 1, (name, m), path + [("order", m)])
            for d, table in ((1, nxt[mode]), (-1, prv[mode])):
                other = table.get(name)
                if other and other != "No Service":
                    push(cost + 1, (other, mode), path + [("step", d, other)])
        return None

    @property
    def settings(self):
        return self.data["settings"]

    def record_station(self, info):
        """Met à jour le catalogue et le vrai nom de la présélection après un calage."""
        name = info["name"]
        if not name or name == "No Service":
            return False
        today = time.strftime("%Y-%m-%d %H:%M")
        entry = next((s for s in self.data["catalogue"] if s["name"] == name), None)
        if entry is None:
            entry = {"name": name}
            self.data["catalogue"].append(entry)
            self.data["catalogue"].sort(key=lambda s: s["name"].lower())
        entry["status"] = info["status"]
        entry["checked"] = today
        if info["status"] == "active":
            entry.update(ensemble=info["ensemble"], freq=info["freq"], quality=info["quality"])
        if info["preset"]:
            self.data["presets"][info["preset"]] = {
                "name": name, "ensemble": info["ensemble"], "freq": info["freq"],
                "sound": info["status"] == "active", "checked": today}
        self.save()
        return True


class App:
    def __init__(self, address):
        self.store = Store()
        self.clients = set()
        self.last_action = time.time()
        host, _, port = address.partition(":")
        self.denon = Denon(host, int(port or 23), on_change=self.broadcast_state, on_station=self.station_locked)
        self.denon.fix_text = self.store.restore_accents
        self.denon.on_step = self.store.link
        self.nav_task = None

    # ------------------------------------------------------------ flux en direct
    def push(self, event, payload):
        msg = f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n".encode()
        for q in list(self.clients):
            if q.qsize() < 200:
                q.put_nowait(msg)

    def broadcast_state(self, changed):
        self.push("state", changed)

    def station_locked(self, info):
        if self.store.record_station(info):
            self.push("library", self.library())

    def library(self):
        d = self.store.data
        return {"presets": d["presets"], "catalogue": d["catalogue"], "fm": d["fm"],
                "favorites": d["favorites"], "settings": d["settings"]}

    # ------------------------------------------------------------ relecture
    async def poller(self):
        last_live = last_keep = 0.0
        while True:
            await asyncio.sleep(1)
            self.denon.check_lock_timeout()
            st = self.denon.state
            if not self.denon.connected or st["power"] != "ON" or st["source"] != "TUNER":
                continue
            now = time.time()
            idle = now - self.last_action
            query = "DA ?" if st["band"] == "DAB" else "TFANNAME?"
            searching = st["lock"] == "searching"
            live = self.clients and idle < LIVE_WINDOW
            keep = idle < self.store.settings["keepalive_minutes"] * 60
            if (live and now - last_live >= (2 if searching else LIVE_POLL)) or \
               (keep and now - last_keep >= KEEPALIVE_POLL):
                last_live = last_keep = now
                try:
                    await self.denon.send(query)
                except ConnectionError:
                    pass

    # ------------------------------------------------------------ actions
    async def ensure_tuner(self):
        """Un clic sur une station depuis une autre source passe d'abord sur le tuner."""
        st = self.denon.state
        if st["power"] != "ON" or st["zone"] != "ON":
            raise ValueError("l'ampli est éteint : allumez-le d'abord")
        if st["source"] == "TUNER":
            return
        await self.denon.send("SITUNER")
        for _ in range(40):                 # la bascule envoie ~70 lignes en 1 à 2 s
            await asyncio.sleep(0.1)
            if st["source"] == "TUNER":
                break
        else:
            raise ValueError("l'ampli n'est pas passé sur le tuner")
        await asyncio.sleep(1.5)

    async def navigate(self, target):
        """Joue un service du catalogue qui n'est pas en présélection : rappel de la présélection
        la plus proche, puis pas TFANUP/TFANDOWN vérifiés un à un (et changement d'ordre si besoin)."""
        d, st = self.denon, self.denon.state
        order_before = st["order"] or "ALP"
        try:
            for attempt in range(3):
                here = st["dab"]["name"] if st["band"] == "DAB" and st["lock"] != "noservice" else None
                if here and norm(here) == norm(target):
                    return
                path = self.store.plan(target, here, st["order"] or "ALP")
                if path is None:
                    raise ValueError("chemin inconnu vers ce service : il faudra le chercher avec ◀◀ ▶▶")
                total = sum(1 for p in path if p[0] == "step")
                done = 0
                d._set(nav={"target": target, "step": 0, "total": total})
                replan = False
                for step in path:
                    if step[0] == "preset":
                        name = self.store.data["presets"][step[1]]["name"]
                        await d.send(f"TPAN{step[1]}")
                        for _ in range(40):
                            await asyncio.sleep(0.1)
                            if st["preset"] == step[1] and norm(st["dab"]["name"]) == norm(name):
                                break
                        await asyncio.sleep(0.5)
                    elif step[0] == "order":
                        await d.send(f"DAODR {step[1]}")
                        for _ in range(20):
                            await asyncio.sleep(0.1)
                            if st["order"] == step[1]:
                                break
                    else:
                        got = await d.dab_step(step[1])
                        done += 1
                        d._set(nav={"target": target, "step": done, "total": total})
                        if got is None:
                            got = await d.dab_step(step[1])     # ignoré pendant un calage : un essai de plus
                        if got and norm(got) == norm(target):
                            return
                        if norm(got) != step[2]:
                            if not got or got == "No Service":
                                raise ValueError(f"bloqué sur « {got or 'aucune réponse'} » en chemin")
                            replan = True                       # la liste a changé : nouveau chemin
                            break
                if not replan:
                    return
            raise ValueError("service introuvable : la liste de l'ampli a changé")
        finally:
            d._set(nav=None)
            if st["order"] and st["order"] != order_before:
                await d.send(f"DAODR {order_before}")

    async def _nav_run(self, target):
        try:
            await self.navigate(target)
        except ValueError as e:
            self.push("notice", {"message": str(e)})
        except asyncio.CancelledError:
            raise
        except ConnectionError:
            self.push("notice", {"message": "ampli injoignable"})

    async def action(self, a):
        self.last_action = time.time()
        if self.nav_task and not self.nav_task.done() and a.get("action") not in ("volume", "volume_step", "mute", "favorites", "settings"):
            self.nav_task.cancel()                      # une autre action interrompt la navigation
        d, st, kind = self.denon, self.denon.state, a.get("action")
        limit = float(self.store.settings["volume_limit"])
        if kind == "power":
            await d.send("ZMON" if a["on"] else "ZMOFF")
        elif kind == "source":
            src = a["source"]
            if src not in self.store.settings["sources"]:
                raise ValueError("source non autorisée")
            await d.send("SI" + src)
        elif kind == "volume":
            await d.send(volume_command(min(float(a["value"]), limit)))
        elif kind == "volume_step":
            cur = st["volume"] or 0
            if a["dir"] > 0 and cur + 0.5 > limit:
                raise ValueError(f"plafond de volume atteint ({limit - 80:g} dB)")
            await d.send("MVUP" if a["dir"] > 0 else "MVDOWN")
        elif kind == "mute":
            await d.send("MUON" if a["on"] else "MUOFF")
        elif kind == "preset":
            n = int(a["n"])
            if not 1 <= n <= 56:
                raise ValueError("présélection hors limites")
            await self.ensure_tuner()
            if st["band"] != "DAB" and not await d.set_band("DAB"):
                raise ValueError("l'ampli n'a pas accepté le retour en DAB")
            await d.send(f"TPAN{n:02d}")
        elif kind == "play_service":
            name = str(a["name"])
            preset = next((n for n, p in self.store.data["presets"].items() if norm(p["name"]) == norm(name)), None)
            await self.ensure_tuner()
            if st["band"] != "DAB" and not await d.set_band("DAB"):
                raise ValueError("l'ampli n'a pas accepté le retour en DAB")
            if preset:
                await d.send(f"TPAN{preset}")
            else:
                self.nav_task = asyncio.create_task(self._nav_run(name))
        elif kind == "preset_step":
            await d.send("TPANUP" if a["dir"] > 0 else "TPANDOWN")
        elif kind == "step":
            d.queue_step(1 if a["dir"] > 0 else -1)
        elif kind == "band":
            if a["band"] not in ("DAB", "FM"):
                raise ValueError("bande inconnue")
            if not await d.set_band(a["band"]):
                raise ValueError("l'ampli n'a pas changé de bande")
        elif kind == "fm_freq":
            mhz = float(a["mhz"])
            if not 87.5 <= mhz <= 108.0:
                raise ValueError("fréquence hors bande FM (87,5 à 108 MHz)")
            await self.ensure_tuner()
            if st["band"] != "FM" and not await d.set_band("FM"):
                raise ValueError("l'ampli n'est pas passé en FM")
            await d.send(f"TFAN{round(mhz * 20) * 5:06d}")
        elif kind == "fm_mode":
            await d.send("TMANAUTO" if a["mode"] == "AUTO" else "TMANMANUAL")
        elif kind == "dynvol" and a["value"] in ("OFF", "LIT", "MED", "HEV"):
            await d.send(f"PSDYNVOL {a['value']}")
        elif kind == "dyneq" and a["value"] in ("ON", "OFF"):
            await d.send(f"PSDYNEQ {a['value']}")
        elif kind == "restorer" and a["value"] in ("OFF", "MODE1", "MODE2", "MODE3"):
            await d.send(f"PSRSTR {a['value']}")
        elif kind == "refresh":
            await d.query_all()
        elif kind == "favorites":
            self.store.data["favorites"] = clean_favorites(a["favorites"])
            self.store.save()
            self.push("library", self.library())
        elif kind == "settings":
            s = self.store.settings
            if "volume_limit" in a:
                s["volume_limit"] = max(0.0, min(80.0, float(a["volume_limit"])))
            if "keepalive_minutes" in a:
                s["keepalive_minutes"] = max(0, min(720, int(a["keepalive_minutes"])))
            self.store.save()
            self.push("library", self.library())
        else:
            raise ValueError("action inconnue")

    # ------------------------------------------------------------ HTTP
    async def handle(self, reader, writer):
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 15)
            request_line, *header_lines = head.decode("latin-1").split("\r\n")
            method, target, _ = request_line.split(" ", 2)
            headers = {k.strip().lower(): v.strip() for k, v in
                       (h.split(":", 1) for h in header_lines if ":" in h)}
            path = urlsplit(target).path
            body = b""
            if int(headers.get("content-length", 0)):
                body = await reader.readexactly(min(int(headers["content-length"]), 65536))

            if path == "/api/events" and method == "GET":
                return await self.events(writer)
            if path == "/api/state" and method == "GET":
                return await respond(writer, 200, {"state": self.denon.state, **self.library()})
            if path == "/api/action" and method == "POST":
                try:
                    await self.action(json.loads(body or b"{}"))
                    return await respond(writer, 200, {"ok": True})
                except (ValueError, KeyError, TypeError) as e:
                    return await respond(writer, 400, {"ok": False, "error": str(e)})
                except ConnectionError as e:
                    return await respond(writer, 503, {"ok": False, "error": str(e)})
            if method == "GET":
                return await self.static(writer, path)
            await respond(writer, 405, {"error": "méthode non prise en charge"})
        except (asyncio.IncompleteReadError, asyncio.TimeoutError, ConnectionError, ValueError):
            pass
        finally:
            writer.close()

    async def events(self, writer):
        q = asyncio.Queue()
        self.clients.add(q)
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n"
                     b"Cache-Control: no-cache\r\nConnection: keep-alive\r\n\r\n")
        q.put_nowait(f"event: hello\ndata: {json.dumps({'state': self.denon.state, **self.library()}, ensure_ascii=False)}\n\n".encode())
        try:
            while True:
                try:
                    msg = await asyncio.wait_for(q.get(), 20)
                except asyncio.TimeoutError:
                    msg = b": ping\n\n"
                writer.write(msg)
                await writer.drain()
        finally:
            self.clients.discard(q)

    async def static(self, writer, path):
        rel = "index.html" if path in ("/", "") else path.lstrip("/")
        file = (WEB / rel).resolve()
        if WEB not in file.parents or not file.is_file():
            return await respond(writer, 404, {"error": "introuvable"})
        ctype = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype.endswith("javascript"):
            ctype += "; charset=utf-8"
        await respond(writer, 200, file.read_bytes(), ctype)


def clean_favorites(favs):
    out = []
    for f in favs[:100]:
        if f.get("type") == "preset" and 1 <= int(f["n"]) <= 56:
            out.append({"type": "preset", "n": f"{int(f['n']):02d}", "label": str(f.get("label", ""))[:40]})
        elif f.get("type") == "fm" and 87.5 <= float(f["mhz"]) <= 108:
            out.append({"type": "fm", "mhz": round(float(f["mhz"]), 2), "label": str(f.get("label", ""))[:40]})
    return out


async def respond(writer, status, body, ctype="application/json; charset=utf-8"):
    if not isinstance(body, bytes):
        body = json.dumps(body, ensure_ascii=False).encode()
    reason = {200: "OK", 400: "Bad Request", 404: "Not Found", 405: "Method Not Allowed",
              503: "Service Unavailable"}[status]
    writer.write(f"HTTP/1.1 {status} {reason}\r\nContent-Type: {ctype}\r\n"
                 f"Content-Length: {len(body)}\r\nCache-Control: no-cache\r\n"
                 f"Connection: close\r\n\r\n".encode() + body)
    await writer.drain()


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--denon", default="192.168.1.156", help="adresse de l'ampli, avec :port si besoin")
    ap.add_argument("--port", type=int, default=8095)
    ap.add_argument("--bind", default="0.0.0.0")
    ap.add_argument("--data", help="dossier des données (store.json)")
    ap.add_argument("--debug", action="store_true")
    args = ap.parse_args()
    logging.basicConfig(level=logging.DEBUG if args.debug else logging.INFO,
                        format="%(asctime)s %(name)s %(message)s")
    global STORE
    if args.data:
        STORE = pathlib.Path(args.data) / "store.json"
        STORE.parent.mkdir(parents=True, exist_ok=True)
    app = App(args.denon)
    server = await asyncio.start_server(app.handle, args.bind, args.port)
    log.info("page de contrôle sur http://%s:%s/", args.bind, args.port)
    await asyncio.gather(server.serve_forever(), app.denon.run(), app.poller())


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
