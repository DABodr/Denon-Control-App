"""Serveur web de la télécommande Denon : sert la page, l'API et le flux d'état en direct.

Lancement : python3 server/app.py [--denon 192.168.1.156] [--port 8095] [--data DOSSIER] [--open]
Sans --denon, l'adresse de l'ampli se règle dans la page (avec recherche automatique).
Aucune dépendance hors bibliothèque standard.
"""
import argparse
import asyncio
import heapq
import json
import logging
import os
import pathlib
import sys
import time
import webbrowser
from urllib.parse import urlsplit

from denon import Denon, volume_command
from discover import discover
from version import VERSION

# Avec PyInstaller ou une installation, les fichiers de la page sont à côté du serveur.
ROOT = pathlib.Path(getattr(sys, "_MEIPASS", pathlib.Path(__file__).resolve().parent.parent))
WEB = ROOT / "web"
DATA = ROOT / "data"           # données de départ (seed), présentes seulement dans le dépôt
STORE = DATA / "store.json"

CONTENT_TYPES = {".html": "text/html", ".js": "text/javascript", ".css": "text/css",
                 ".svg": "image/svg+xml", ".png": "image/png", ".json": "application/json",
                 ".ico": "image/x-icon"}   # pas mimetypes : sous Windows le registre peut se tromper


def lan_address():
    """Adresse IP locale de cette machine (aucun paquet n'est envoyé)."""
    import socket
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))
            return s.getsockname()[0]
    except OSError:
        return None


def default_data_dir():
    """Dépôt git : data/ (installation de développement). Sinon le dossier standard du système."""
    if (ROOT / ".git").exists():
        return DATA
    if os.name == "nt":
        return pathlib.Path(os.environ.get("LOCALAPPDATA", pathlib.Path.home())) / "DenonControl"
    base = os.environ.get("XDG_DATA_HOME") or pathlib.Path.home() / ".local" / "share"
    return pathlib.Path(base) / "denon-control"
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
        if "order" not in self.data:      # ordre relevé le 01/12, remplacé ensuite par les parcours de l'app
            seed_order = json.loads(ORDER_SEED.read_text(encoding="utf-8"))["next"] if ORDER_SEED.exists() else {}
            self.data["order"] = seed_order
        for mode in ("ALP", "MLT"):
            links = self.data["order"].get(mode, {})
            self.data["order"][mode] = {a: b for a, b in links.items() if a != b}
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

    def apply_walk(self, mode, sequence, details, complete):
        """Résultat d'un parcours de la liste dans l'ordre `mode` : `sequence` est la suite des
        services rencontrés (TFANUP), `details` les infos relevées par nom."""
        today = time.strftime("%Y-%m-%d %H:%M")
        order = self.data["order"].setdefault(mode, {})
        if complete:
            order.clear()
            if mode == "ALP":                    # l'ordre alphabétique suffit : l'ancien ordre MLT est périmé
                self.data["order"]["MLT"] = {}
        links = list(zip(sequence, sequence[1:]))
        if complete and len(sequence) > 1:
            links.append((sequence[-1], sequence[0]))   # la liste boucle : le dernier mène au premier
        for a, b in links:
            if norm(a) != norm(b):
                order[norm(a)] = norm(b)
        cat = self.data["catalogue"]
        by_name = {norm(e["name"]): e for e in cat}
        new = 0
        for name, info in details.items():
            e = by_name.get(norm(name))
            if e is None:
                new += 1
                e = {"name": name, "status": "unknown"}
                cat.append(e)
                by_name[norm(name)] = e
            e["listed"] = today
            if info.get("ensemble") and (not e.get("ensemble") or info.get("status")):
                e["ensemble"] = info["ensemble"]
            if info.get("status"):
                e["status"] = info["status"]
                e["checked"] = today
                if info["status"] == "active":
                    e.update(freq=info.get("freq", e.get("freq")), quality=info.get("quality"))
            elif e.get("status") == "absent":
                e["status"] = "unknown"
        if complete:
            seen = {norm(n) for n in details}
            for e in cat:
                if norm(e["name"]) not in seen:
                    e["status"] = "absent"
        cat.sort(key=lambda e: e["name"].lower())
        self.save()
        return new

    def link(self, mode, a, b):
        """Pas observé : dans l'ordre `mode`, le service suivant `a` est `b`."""
        a, b = norm(a), norm(b)
        if mode in self.data["order"] and a and b and a != b and self.data["order"][mode].get(a) != b:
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
        if info["status"] == "active" or entry.get("status") != "active" or info.get("verified"):
            entry["status"] = info["status"]      # une observation au passage ne déclasse pas un service actif
        else:
            entry["weak_seen"] = today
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
        address = address or self.store.settings.get("denon_host", "")
        host, _, port = address.partition(":")
        self.denon = Denon(host, int(port or 23), on_change=self.broadcast_state, on_station=self.station_locked)
        self.denon.fix_text = self.store.restore_accents
        self.denon.on_step = self.store.link
        self.nav_task = None
        self.walk_task = None
        self.scan_task = None
        self.scanning = False
        self.empty_since = None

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
                "favorites": d["favorites"], "settings": d["settings"], "version": VERSION}

    # ------------------------------------------------------------ relecture
    async def poller(self):
        last_live = last_keep = 0.0
        while True:
            await asyncio.sleep(1)
            self.denon.check_lock_timeout()
            self.watch_scan(time.time())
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

    async def set_order(self, mode):
        """DAODR, en attendant la confirmation de l'ampli."""
        st = self.denon.state
        if st["order"] == mode:
            return
        await self.denon.send(f"DAODR {mode}")
        for _ in range(30):
            await asyncio.sleep(0.1)
            if st["order"] == mode:
                return

    async def navigate(self, target, restore_order=None):
        """Joue un service du catalogue qui n'est pas en présélection : rappel de la présélection
        la plus proche, puis pas TFANUP/TFANDOWN vérifiés un à un (et changement d'ordre si besoin)."""
        d, st = self.denon, self.denon.state
        order_before = restore_order or st["order"] or "ALP"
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
                        await self.set_order(step[1])
                    else:
                        got = await d.dab_step(step[1])
                        done += 1
                        d._set(nav={"target": target, "step": done, "total": total})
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
            await self.set_order(order_before)

    def _capture(self):
        st = self.denon.state
        return {"name": st["dab"]["name"], "preset": st["preset"], "mute": st["mute"],
                "order": st["order"] or "ALP"}

    async def _restore(self, start, interrupted):
        """Remet l'ordre, la station (sauf si l'utilisateur en a choisi une autre) et la sourdine."""
        d = self.denon
        d._set(walk=None)
        await self.set_order(start["order"])
        try:
            if interrupted:
                pass
            elif start["preset"]:
                await d.send(f"TPAN{start['preset']}")
            elif start["name"] and start["name"] != "No Service":
                await self.navigate(start["name"], restore_order=start["order"])
        finally:
            if not start["mute"]:
                await d.send("MUOFF")

    async def walk(self, check, start=None):
        """Parcourt toute la liste DAB de l'ampli dans l'ordre alphabétique, sous sourdine, et remet
        ensuite la station, la sourdine et l'ordre d'origine (sauf si `start` est fourni : c'est
        alors l'appelant qui rétablit). Renvoie (services relevés, nouveaux services).

        L'ordre par multiplex n'est pas parcouru : il ne forme pas une seule boucle (le 02/12, il
        tournait en rond dans les services d'un multiplex). Après une recherche complète, l'ordre
        alphabétique fait le tour de toute la liste et suffit à atteindre chaque service."""
        d, st = self.denon, self.denon.state
        own = start is None
        start = start or self._capture()
        if not start["mute"] and not st["mute"]:
            await d.send("MUON")
        interrupted = False
        try:
            mode = "ALP"
            await self.set_order(mode)
            if st["lock"] == "noservice" or not st["dab"]["name"]:
                await d.send("TPAN01")
                await asyncio.sleep(1.5)
            first = st["dab"]["name"]
            details, sequence, complete = {}, [first], False
            details[first] = await self._walk_info(check)
            for direction in (1, -1):
                for _ in range(250):
                    d._set(walk={"mode": mode, "count": len(details), "name": st["dab"]["name"], "check": check})
                    got = await d.dab_step(direction)
                    if not got or got == "No Service":
                        break
                    if direction > 0 and norm(got) == norm(first):
                        complete = True             # tour complet de la liste
                        break
                    if got in details and direction < 0:
                        break
                    details[got] = await self._walk_info(check)
                    if direction > 0:
                        sequence.append(got)
                    else:
                        sequence.insert(0, got)
                if complete:
                    break
                # bloqué vers l'avant (No Service) : repartir du premier service vers l'arrière
                await self._goto_name(first)
            new = self.store.apply_walk(mode, sequence, details, complete)
            log.info("parcours %s : %d services, %d nouveaux, tour complet : %s", mode, len(details), new, complete)
            self.push("library", self.library())
            if own:
                self.push("notice", {"message": f"Liste actualisée : {len(details)} services, {new} nouveaux", "ok": True})
            return len(details), new
        except asyncio.CancelledError:
            interrupted = True          # l'utilisateur a choisi une autre station : on la laisse
            if own:
                self.push("notice", {"message": "Parcours interrompu", "ok": True})
            raise
        finally:
            if own:
                await self._restore(start, interrupted)

    async def refresh_presets(self, start=None):
        """Rappelle chaque présélection utilisée (OPTPSTUNER… OFF) pour noter le vrai nom du service."""
        d, st = self.denon, self.denon.state
        own = start is None
        start = start or self._capture()
        if not start["mute"] and not st["mute"]:
            await d.send("MUON")
        interrupted = False
        try:
            d.preset_skip = {}
            await d.send("OPTPSTUNER ?")
            for _ in range(30):
                await asyncio.sleep(0.1)
                if len(d.preset_skip) >= 56:
                    break
            used = sorted(n for n, skip in d.preset_skip.items() if not skip)
            if not d.preset_skip:
                raise ValueError("l'ampli n'a pas donné la liste des présélections")
            found = {}
            for i, n in enumerate(used):
                d._set(walk={"mode": "presets", "count": i, "total": len(used), "name": st["dab"]["name"]})
                before = d.name_events
                await d.send(f"TPAN{n}")
                end = time.monotonic() + 5
                while time.monotonic() < end and not (d.name_events > before and st["preset"] == n
                                                      and st["dab"]["name"] not in ("",)):
                    await asyncio.sleep(0.1)
                name = st["dab"]["name"]
                if st["preset"] == n and name and name != "No Service":
                    found[n] = {"name": name, "ensemble": st["dab"]["ensemble"],
                                "checked": time.strftime("%Y-%m-%d %H:%M")}
                    old = self.store.data["presets"].get(n, {})
                    if norm(old.get("name")) == norm(name) and "sound" in old:
                        found[n]["sound"] = old["sound"]
                elif name == "No Service":
                    found[n] = {"name": "No Service", "ensemble": "", "sound": False}
                await asyncio.sleep(0.3)
            self.store.data["presets"] = found
            self.store.save()
            self.push("library", self.library())
            if own:
                self.push("notice", {"message": f"Présélections relues : {len(found)}", "ok": True})
            return len(found)
        except asyncio.CancelledError:
            interrupted = True
            raise
        finally:
            if own:
                await self._restore(start, interrupted)

    async def after_scan(self):
        """Fin d'une recherche DAB faite à l'ampli : actualise la liste puis relit les présélections."""
        d = self.denon
        await asyncio.sleep(3)                       # laisser l'ampli se caler sur le premier service
        start = self._capture()
        interrupted = False
        try:
            d._set(banner={"kind": "busy", "text": "Nouvelle liste DAB détectée : actualisation en cours…"})
            count, new = await self.walk(False, start=start)
            d._set(banner={"kind": "busy", "text": f"Liste actualisée ({count} services, {new} nouveaux). Relecture des présélections…"})
            presets = await self.refresh_presets(start=start)
            d._set(banner={"kind": "done", "text": f"Liste DAB actualisée : {count} services dont {new} nouveaux, {presets} présélections relues."})
        except asyncio.CancelledError:
            interrupted = True
            d._set(banner={"kind": "done", "text": "Actualisation interrompue. Touchez « Actualiser la liste » pour la reprendre."})
            raise
        except (ValueError, ConnectionError) as e:
            d._set(banner={"kind": "done", "text": f"Actualisation impossible : {e}"})
        finally:
            await self._restore(start, interrupted)

    def watch_scan(self, now):
        """Recherche DAB lancée à la télécommande (relevé du 02/12) : menu ouvert, puis plus de
        20 s sans nom de service ; elle est finie quand un service réapparaît."""
        d, st = self.denon, self.denon.state
        busy = any(t and not t.done() for t in (self.nav_task, self.walk_task, self.scan_task))
        tuner = st["power"] == "ON" and st["source"] == "TUNER" and st["band"] == "DAB"
        if not tuner or busy:
            self.empty_since = None
            return
        if not st["dab"]["name"]:
            self.empty_since = self.empty_since or now
            menu_recent = time.monotonic() - d.menu_time < 600
            if not self.scanning and menu_recent and now - self.empty_since > 20:
                self.scanning = True
                log.info("recherche DAB détectée sur l'ampli")
                d._set(banner={"kind": "busy", "text": "Recherche DAB en cours sur l'ampli…"})
        else:
            self.empty_since = None
            if self.scanning:
                self.scanning = False
                log.info("fin de la recherche DAB : actualisation automatique")
                self.scan_task = asyncio.create_task(self.after_scan())

    async def _walk_info(self, check):
        st = self.denon.state
        if check:
            end = time.monotonic() + 12
            while time.monotonic() < end and st["lock"] == "searching":
                await asyncio.sleep(0.2)
        dab = st["dab"]
        info = {"ensemble": dab["ensemble"]}
        if check:
            info["status"] = "active" if st["lock"] == "locked" else "silent"
            info.update(freq=dab["freq"], quality=dab["quality"])
        return info

    async def _goto_name(self, name):
        p = next((n for n, x in self.store.data["presets"].items() if norm(x["name"]) == norm(name)), None)
        if p:
            await self.denon.send(f"TPAN{p}")
            await asyncio.sleep(1.5)
        else:
            await self.navigate(name)

    async def _walk_run(self, check):
        await self._task_run(self.walk(check))

    async def _task_run(self, coro):
        try:
            await coro
        except ValueError as e:
            self.push("notice", {"message": str(e)})
        except ConnectionError:
            self.push("notice", {"message": "ampli injoignable"})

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
        if a.get("action") not in ("volume", "volume_step", "mute", "favorites", "settings", "refresh",
                                   "banner_close", "discover"):
            for task in (self.nav_task, self.walk_task, self.scan_task):   # une autre action interrompt navigation et parcours
                if task and not task.done():
                    task.cancel()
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
        elif kind == "walk":
            await self.ensure_tuner()
            if st["band"] != "DAB" and not await d.set_band("DAB"):
                raise ValueError("l'ampli n'a pas accepté le retour en DAB")
            self.walk_task = asyncio.create_task(self._walk_run(bool(a.get("check"))))
        elif kind == "presets_refresh":
            await self.ensure_tuner()
            if st["band"] != "DAB" and not await d.set_band("DAB"):
                raise ValueError("l'ampli n'a pas accepté le retour en DAB")
            self.walk_task = asyncio.create_task(self._task_run(self.refresh_presets()))
        elif kind == "banner_close":
            d._set(banner=None)
        elif kind == "discover":
            return {"devices": await asyncio.to_thread(discover)}
        elif kind == "stop":
            pass                                        # l'arrêt se fait par l'annulation ci-dessus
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
            if "denon_host" in a:
                host = str(a["denon_host"]).strip()
                if host and not all(c.isalnum() or c in ".-:" for c in host):
                    raise ValueError("adresse d'ampli invalide")
                s["denon_host"] = host
                s["denon_name"] = str(a.get("denon_name", ""))[:60]
                h, _, port = host.partition(":")
                d.set_host(h, int(port or 23))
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
                    result = await self.action(json.loads(body or b"{}"))
                    return await respond(writer, 200, {"ok": True, **(result or {})})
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
        ctype = CONTENT_TYPES.get(file.suffix.lower(), "application/octet-stream")
        if ctype.startswith("text/") or ctype.endswith("javascript"):
            ctype += "; charset=utf-8"
        await respond(writer, 200, file.read_bytes(), ctype)


def clean_favorites(favs):
    out = []
    for f in favs[:100]:
        if f.get("type") == "preset" and 1 <= int(f["n"]) <= 56:
            out.append({"type": "preset", "n": f"{int(f['n']):02d}", "label": str(f.get("label", ""))[:40]})
        elif f.get("type") == "service" and str(f.get("name", "")).strip():
            out.append({"type": "service", "name": str(f["name"])[:64], "label": str(f.get("label", ""))[:40]})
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
    ap = argparse.ArgumentParser(description=f"Télécommande web du tuner Denon {VERSION}")
    ap.add_argument("--denon", help="adresse de l'ampli, avec :port si besoin (sinon réglée dans la page)")
    ap.add_argument("--port", type=int, default=int(os.environ.get("DENON_CONTROL_PORT", 8095)))
    ap.add_argument("--bind", default="0.0.0.0")
    ap.add_argument("--data", default=os.environ.get("DENON_CONTROL_DATA"), help="dossier des données (store.json)")
    ap.add_argument("--open", action="store_true", help="ouvrir la page dans le navigateur au démarrage")
    ap.add_argument("--debug", action="store_true")
    args = ap.parse_args()
    logging.basicConfig(level=logging.DEBUG if args.debug else logging.INFO,
                        format="%(asctime)s %(name)s %(message)s")
    global STORE
    data_dir = pathlib.Path(args.data) if args.data else default_data_dir()
    data_dir.mkdir(parents=True, exist_ok=True)
    STORE = data_dir / "store.json"
    app = App(args.denon or os.environ.get("DENON_HOST") or "")
    server = await asyncio.start_server(app.handle, args.bind, args.port)
    log.info("Denon Control %s : page sur http://localhost:%s/ (données : %s)", VERSION, args.port, data_dir)
    lan = lan_address()
    if lan:
        log.info("depuis un autre appareil (iPhone, PC) : http://%s:%s/", lan, args.port)
    if not app.denon.host:
        log.info("aucun ampli configuré : ouvrez la page, onglet Réglages")
    if args.open:
        webbrowser.open(f"http://localhost:{args.port}/")
    await asyncio.gather(server.serve_forever(), app.denon.run(), app.poller())


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
