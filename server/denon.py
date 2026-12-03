"""Connexion à l'ampli Denon (port 23) et état du tuner.

Une seule connexion TCP, reconnectée automatiquement. Chaque ligne reçue,
y compris les réponses destinées à d'autres clients (télécommande, app Denon),
met à jour l'état. Les règles appliquées viennent des essais notés dans CODEX.md.
"""
import asyncio
import logging
import re
import time

log = logging.getLogger("denon")

LOCK_TIMEOUT = 25.0      # au-delà, la station est considérée sans son (signal faible)
STEP_TIMEOUT = 4.0       # attente du nouveau DASTN après un TFANUP/TFANDOWN en DAB
FM_SEEK_TIMEOUT = 12.0   # la recherche FM prend 7 à 9 s
SEND_GAP = 0.06          # la spécification demande 50 ms entre commandes

INITIAL_QUERIES = ["PW?", "ZM?", "SI?", "MV?", "MU?", "TMAN?", "TPAN?", "TFAN?",
                   "TFANNAME?", "PSDYNVOL ?", "PSDYNEQ ?", "PSRSTR ?", "MS?",
                   "DAODR ?", "STBY?", "Z2?"]


def volume_value(raw):
    """'45' -> 45.0, '455' -> 45.5"""
    return int(raw[:2]) + (0.5 if len(raw) == 3 else 0.0)


def volume_command(value):
    value = max(0.0, min(98.0, round(value * 2) / 2))
    whole = int(value)
    return f"MV{whole:02d}5" if value - whole else f"MV{whole:02d}"


class Denon:
    def __init__(self, host, port=23, on_change=None, on_station=None, on_step=None):
        self.host, self.port = host or None, port
        self.on_change = on_change or (lambda changed: None)
        self.on_station = on_station or (lambda info: None)
        self.on_step = on_step or (lambda order, before, after: None)   # pas TFANUP observé
        self.reader = self.writer = None
        self.connected = False
        self.send_lock = asyncio.Lock()
        self.last_send = 0.0
        self.step_queue = 0          # TFANUP (+) / TFANDOWN (-) en attente
        self.step_event = asyncio.Event()
        self.step_task = None
        self.fm_moved = 0.0
        self.preset_skip = {}               # réponse à OPTPSTUNER ? : n° -> True si sautée
        self.name_events = 0                # nombre de DASTN non vides reçus
        self.menu_time = 0.0                # dernier MNMEN ON (menu de l'ampli ouvert)
        self.fix_text = lambda text: text   # rétablit les accents (remplacés par des espaces par l'ampli)
        self.state = {
            "connected": False, "host": host or None, "power": None, "zone": None, "source": None,
            "volume": None, "volume_max": None, "mute": None,
            "band": None, "fm_mode": None, "preset": None,
            "fm_freq": None, "fm_name": "",
            "dab": {"name": "", "pty": "", "ensemble": "", "freq": "", "quality": None, "info": ""},
            "lock": "idle",          # idle | searching | locked | weak | noservice
            "lock_since": None,
            "sysda": None, "dynvol": None, "dyneq": None, "restorer": None,
            "sound_mode": None, "order": None, "standby": None, "zone2": None,
            "pending_steps": 0, "nav": None, "walk": None, "banner": None, "menu": False, "last_preset": None, "last_event": None,
        }

    # ------------------------------------------------------------ connexion
    def set_host(self, host, port=23):
        """Change d'ampli : la connexion en cours est fermée, la boucle se reconnecte."""
        self.host, self.port = host or None, port
        self._set(host=self.host)
        if self.writer:
            self.writer.close()

    async def run(self):
        delay = 1
        while True:
            if not self.host:                    # aucun ampli configuré : attendre le réglage
                await asyncio.sleep(1)
                continue
            try:
                self.reader, self.writer = await asyncio.wait_for(
                    asyncio.open_connection(self.host, self.port), timeout=5)
                self.connected = True
                self._set(connected=True)
                log.info("connecté à %s:%s", self.host, self.port)
                delay = 1
                asyncio.create_task(self.query_all())
                await self._read_loop()
            except (OSError, asyncio.TimeoutError) as e:
                log.warning("connexion à l'ampli impossible ou perdue : %s", e)
            finally:
                self.connected = False
                self._set(connected=False)
                if self.writer:
                    self.writer.close()
                self.writer = None
            await asyncio.sleep(delay)
            delay = min(delay * 2, 30)

    async def _read_loop(self):
        buf = b""
        while True:
            data = await self.reader.read(4096)
            if not data:
                raise ConnectionError("connexion fermée par l'ampli")
            buf += data
            *lines, buf = buf.split(b"\r")
            for raw in lines:
                if raw:
                    self.handle_line(raw.decode("latin-1"))

    async def send(self, *commands):
        if not self.connected:
            raise ConnectionError("ampli non connecté")
        async with self.send_lock:
            for c in commands:
                wait = self.last_send + SEND_GAP - time.monotonic()
                if wait > 0:
                    await asyncio.sleep(wait)
                log.debug("> %s", c)
                self.writer.write((c + "\r").encode("ascii"))
                await self.writer.drain()
                self.last_send = time.monotonic()

    async def query_all(self):
        await self.send(*INITIAL_QUERIES)
        await asyncio.sleep(0.5)
        await self.send("DA ?")

    # ------------------------------------------------------------ analyse
    def _set(self, **kw):
        changed = {k: v for k, v in kw.items() if self.state.get(k) != v}
        if changed:
            self.state.update(changed)
            self.on_change(changed)

    def _set_dab(self, field, value):
        dab = dict(self.state["dab"])
        if dab.get(field) != value:
            dab[field] = value
            self._set(dab=dab)

    def handle_line(self, line):
        log.debug("< %r", line)
        self.state["last_event"] = time.time()
        s = line.rstrip()
        if s in ("PWON", "PWSTANDBY"):
            self._set(power=s[2:])
            if s == "PWSTANDBY":
                self._set(zone="OFF")
        elif s in ("ZMON", "ZMOFF"):
            self._set(zone=s[2:])
        elif s.startswith("SI") and not s.startswith("SIGNAL"):
            self._set(source=s[2:])
        elif s.startswith("MVMAX"):
            self._set(volume_max=s[5:].strip())
        elif re.fullmatch(r"MV\d{2,3}", s):
            self._set(volume=volume_value(s[2:]))
        elif s in ("MUON", "MUOFF"):
            self._set(mute=(s == "MUON"))
        elif s in ("TMANDAB", "TMANFM"):
            self._set(band=s[4:])
            if s == "TMANFM":
                self._set(lock="idle")
        elif s in ("TMANAUTO", "TMANMANUAL"):
            self._set(fm_mode=s[4:])
        elif s.startswith("TPAN"):
            v = s[4:]
            self._set(preset=None if v == "OFF" else v)
            if v.isdigit():
                self._set(last_preset=v)
        elif s.startswith("TFANNAME"):
            self._set(fm_name=line[8:].strip())
        elif re.fullmatch(r"TFAN\d{6}", s):
            if s != "TFAN000000":     # envoyé à la bascule en FM, avant la vraie fréquence
                self._set(fm_freq=int(s[4:]) / 100, band="FM")
            self.fm_moved = time.monotonic()
        elif s.startswith("DA") and len(s) >= 5 and s[2:5] in ("STN", "PTY", "ENL", "FRQ", "QUA", "INF"):
            self._handle_da(s[2:5], line[5:].strip())
        elif s.startswith("DAODR"):
            self._set(order=s[5:].strip())
        elif s.startswith("SYSDA"):
            self._set(sysda=s[5:].strip())
            if s[5:].strip() == "AAC" and self.state["lock"] == "searching" and self.state["dab"]["name"]:
                self._lock("locked")
        elif s.startswith("PSDYNVOL"):
            self._set(dynvol=s[8:].strip())
        elif s.startswith("PSDYNEQ"):
            self._set(dyneq=s[7:].strip())
        elif s.startswith("PSRSTR"):
            self._set(restorer=s[6:].strip())
        elif s.startswith("MS") and not s.startswith("MSQUICK"):
            self._set(sound_mode=s[2:])
        elif s.startswith("STBY"):
            self._set(standby=s[4:])
        elif s.startswith("MNMEN"):
            if s.endswith("ON"):
                self.menu_time = time.monotonic()
            self._set(menu=s.endswith("ON"))
        elif re.fullmatch(r"OPTPSTUNER\d{2} (ON|OFF)", s):
            self.preset_skip[s[10:12]] = s.endswith("ON")
        elif s in ("Z2ON", "Z2OFF"):
            self._set(zone2=s[2:])

    def _handle_da(self, field, value):
        key = {"STN": "name", "PTY": "pty", "ENL": "ensemble", "FRQ": "freq",
               "QUA": "quality", "INF": "info"}[field]
        if key == "quality":
            value = int(value) if value.isdigit() else None
        elif key in ("name", "ensemble") and value:
            value = self.fix_text(value)
        old_name = self.state["dab"]["name"]
        self._set_dab(key, value)
        if self.state["band"] is None:
            self._set(band="DAB")
        if key == "name":
            if value:
                self.name_events += 1
            if value == "No Service":
                self._lock("noservice")
                self._step_done()
            elif value and value != old_name:
                self._lock("searching")
                self._step_done()
            elif not value:
                self._lock("searching")
        elif key == "info":
            if value and self.state["dab"]["name"] not in ("", "No Service"):
                self._lock("locked")

    def _lock(self, status):
        if self.state["lock"] != status:
            self._set(lock=status, lock_since=time.time())
            if status == "locked":
                self.on_station(self.station_info())

    def station_info(self):
        d = self.state["dab"]
        return {"name": d["name"], "ensemble": d["ensemble"], "freq": d["freq"],
                "quality": d["quality"], "preset": self.state["preset"],
                "status": {"locked": "active", "weak": "silent"}.get(self.state["lock"], "?")}

    def check_lock_timeout(self):
        """Appelée régulièrement : une station qui ne se cale pas passe en « signal faible »."""
        st = self.state
        if (st["band"] == "DAB" and st["lock"] == "searching" and st["lock_since"]
                and time.time() - st["lock_since"] > LOCK_TIMEOUT and st["dab"]["name"]):
            self._lock("weak")
            self.on_station(self.station_info())

    # ------------------------------------------------------------ commandes
    def _step_done(self):
        self.step_event.set()

    def queue_step(self, direction):
        """Clics sur station suivante / précédente : un seul TFANUP à la fois."""
        self.step_queue += direction
        self._set(pending_steps=self.step_queue)
        if not self.step_task or self.step_task.done():
            self.step_task = asyncio.create_task(self._run_steps())

    async def _run_steps(self):
        while self.step_queue:
            direction = 1 if self.step_queue > 0 else -1
            if self.state["band"] == "DAB" and self.state["lock"] == "noservice":
                # TFANUP est ignoré depuis « No Service » : seul un rappel de présélection en sort.
                await self.send(f"TPAN{self.state.get('last_preset') or '01'}")
                self.step_queue = 0
                break
            command = "TFANUP" if direction > 0 else "TFANDOWN"
            if self.state["band"] == "FM":
                await self._fm_step(command)
            else:
                await self.dab_step(direction)
            self.step_queue -= direction
            self._set(pending_steps=self.step_queue)
        self._set(pending_steps=0)

    async def dab_step(self, direction):
        """Un pas TFANUP (+1) ou TFANDOWN (-1) en DAB. Renvoie le nouveau nom, ou None si
        l'ampli a ignoré la commande. Le pas observé est transmis à on_step (ordre appris).

        L'ampli ignore TFANUP pendant un calage, puis renvoie parfois le même nom : seul un nom
        différent compte comme un pas. Sinon, on attend la fin du calage et on réessaie une fois."""
        before = self.state["dab"]["name"]
        command = "TFANUP" if direction > 0 else "TFANDOWN"
        after = None
        for attempt in range(2):
            self.step_event.clear()
            await self.send(command)
            after = await self._wait_new_name(before, STEP_TIMEOUT if attempt else 2.5)
            if after:
                break
            log.info("%s ignoré (calage en cours ?), nouvel essai après le calage", command)
            await self._wait_lock(12)
        if not after:
            return None
        if before and before != "No Service" and after != before and self.state["order"]:
            a, b = (before, after) if direction > 0 else (after, before)
            if direction > 0 or after != "No Service":
                self.on_step(self.state["order"], a, b)
        await asyncio.sleep(0.3)
        return after

    async def _wait_new_name(self, before, timeout):
        end = time.monotonic() + timeout
        while (left := end - time.monotonic()) > 0:
            try:
                await asyncio.wait_for(self.step_event.wait(), left)
            except asyncio.TimeoutError:
                return None
            self.step_event.clear()
            name = self.state["dab"]["name"]
            if name and name != before:
                return name
        return None

    async def _wait_lock(self, timeout):
        end = time.monotonic() + timeout
        while time.monotonic() < end and self.state["lock"] == "searching":
            await asyncio.sleep(0.2)

    async def _fm_step(self, command):
        """En FM, la recherche envoie une série de TFAN… : elle est finie quand ils cessent."""
        start = time.monotonic()
        self.fm_moved = 0.0
        await self.send(command)
        while time.monotonic() - start < FM_SEEK_TIMEOUT:
            await asyncio.sleep(0.2)
            if self.fm_moved and time.monotonic() - self.fm_moved > 1.2:
                return

    async def set_band(self, band):
        """TMANFM est ignoré pendant un calage DAB : on attend la fin du calage et on réessaie."""
        for attempt in range(2):
            await self.send(f"TMAN{band}")
            for _ in range(20):
                await asyncio.sleep(0.25)
                if self.state["band"] == band:
                    return True
            if attempt == 0 and self.state["lock"] == "searching":
                for _ in range(100):
                    await asyncio.sleep(0.25)
                    if self.state["lock"] != "searching":
                        break
        return self.state["band"] == band
