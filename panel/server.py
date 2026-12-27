#!/usr/bin/env python3
"""Local control panel for the homelab servers.

Run it inside WSL with `python3 panel/server.py` and open http://localhost:8765.
It uses only the Python standard library, listens on this computer only and can
run nothing except the actions defined in this file.
"""

import collections
import concurrent.futures
import errno
import http.client
import http.server
import json
import os
import pathlib
import re
import secrets
import socket
import ssl
import subprocess
import threading
import time

from errors import NeedsConfirmation, Refused
from recovery import Recovery

ROOT = pathlib.Path(__file__).resolve().parent.parent
PORT = 8765
VIP = "192.168.56.10"
VBOX = os.environ.get("PANEL_VBOX", "/mnt/c/Program Files/Oracle/VirtualBox/VBoxManage.exe")
KEY = "~/.ssh/homelab"
RESERVE_MB = 512  # Memory left to Windows when a server is started.
PENDING_SECONDS = 180
SSH_MISSES = 4  # A busy server may miss a few checks before it stops counting as ready.

STATE_WORDS = {
    "on": "zaten açık", "off": "zaten kapalı", "starting": "şu an açılıyor, biraz bekle",
    "stopping": "şu an kapanıyor, biraz bekle", "missing": "henüz kurulmamış",
    "unknown": "henüz okunmadı, biraz bekle",
}

ROLES = {
    "edge-01": ("edge", "DNS ve web"),
    "edge-02": ("edge", "DNS ve web, ikiz"),
    "app-01": ("back", "Veritabanı"),
    "mon-01": ("back", "İzleme ve yedek testi"),
}


def read_servers(path=ROOT / "Vagrantfile"):
    """Names, addresses and memory come from the Vagrantfile, the single source."""
    pattern = re.compile(r'"([\w-]+)"\s*=>\s*\{\s*ip:\s*"([\d.]+)".*?memory:\s*(\d+)')
    servers = {}
    for name, address, memory in pattern.findall(path.read_text(encoding="utf-8")):
        zone, role = ROLES.get(name, ("back", ""))
        servers[name] = {"ip": address, "memory": int(memory), "zone": zone, "role": role}
    if not servers:
        raise SystemExit(f"No servers found in {path}")
    return servers


def run(command, timeout=60):
    return subprocess.run(command, capture_output=True, text=True, errors="replace",
                          timeout=timeout, check=False, stdin=subprocess.DEVNULL)


def vm_names(kind):
    result = run([VBOX, "list", kind])
    if result.returncode != 0:
        raise OSError(result.stderr.strip() or "VBoxManage failed")
    return {name.removeprefix("homelab-") for name in re.findall(r'^"(.+)" \{', result.stdout, re.M)}


def ssh_ready(address):
    try:
        with socket.create_connection((address, 22), timeout=1):
            return True
    except OSError:
        return False


def vip_holder():
    """Asks the sample page through the virtual IP which server is answering."""
    context = ssl.create_default_context(cafile=ROOT / "ansible/roles/web/files/server.crt")
    # The project certificate itself is trusted, the CA is not needed here.
    context.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
    try:
        with socket.create_connection((VIP, 443), timeout=1) as raw:
            with context.wrap_socket(raw, server_hostname="app.lab.internal") as secure:
                connection = http.client.HTTPConnection("app.lab.internal", timeout=1)
                connection.sock = secure
                connection.request("GET", "/")
                page = connection.getresponse().read(4096).decode("utf-8", "replace")
    except (OSError, http.client.HTTPException):
        return None
    found = re.search(r"\bedge-\d+\b", page)
    return found.group() if found else None


def free_memory_mb():
    """Free memory of Windows, not of WSL."""
    try:
        result = run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                      "(Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory"], timeout=20)
        return int(result.stdout.strip()) // 1024
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


class Lab:
    def __init__(self, servers):
        self.servers = servers
        self.lock = threading.RLock()
        self.states = {name: "unknown" for name in servers}
        self.pending = {}
        self.misses = collections.Counter()
        self.version = 0  # Changes with every action, so that older readings are dropped.
        self.vip = None
        self.memory = None
        self.error = None
        self.log = collections.deque(maxlen=20)
        self.recovery = Recovery(self)

    # Watching

    def refresh(self):
        version = self.version
        try:
            known, running = vm_names("vms"), vm_names("runningvms")
        except (OSError, subprocess.TimeoutExpired) as error:
            with self.lock:
                self.error = f"VirtualBox'a ulaşılamıyor: {error}"
            return
        active = [name for name in self.servers if name in running]
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            ready = dict(zip(active, pool.map(lambda n: ssh_ready(self.servers[n]["ip"]), active)))
        holder = vip_holder() if any(self.servers[n]["zone"] == "edge" for n in active) else None
        with self.lock:
            self.error = None
            if version != self.version:
                return
            self.vip = holder
            for name in self.servers:
                self.states[name] = self.state_of(name, known, running, ready.get(name, False))

    def state_of(self, name, known, running, ready):
        action, deadline = self.pending.get(name, (None, 0))
        if action and time.monotonic() > deadline:
            self.pending.pop(name)
            action = None
        if name not in known:
            return "missing"
        if name in running:
            if action == "stopping":
                return "stopping"
            self.misses[name] = 0 if ready else self.misses[name] + 1
            if not ready:
                settled = self.states[name] == "on" and self.misses[name] < SSH_MISSES
                return "on" if settled else "starting"
            if action == "starting":
                self.pending.pop(name)
            return "on"
        if action == "starting":
            return "starting"
        self.pending.pop(name, None)
        return "off"

    def watch(self):
        checked = 0
        while True:
            if time.monotonic() - checked > 10 or not checked:
                memory = free_memory_mb()
                with self.lock:
                    self.memory = memory
                checked = time.monotonic()
            self.refresh()
            time.sleep(3)

    def snapshot(self):
        recovery = self.recovery.snapshot()
        with self.lock:
            # A server that was just switched off cannot be the one answering.
            holder = self.vip if self.states.get(self.vip) in ("on", "stopping") else None
            return {
                "servers": [{"name": name, "state": self.states[name], **details}
                            for name, details in self.servers.items()],
                "vip": VIP, "holder": holder, "memory": self.memory,
                "error": self.error, "log": list(self.log), "recovery": recovery,
            }

    # Acting

    def note(self, command, passed):
        self.log.appendleft({"time": time.strftime("%H:%M:%S"), "command": command, "ok": passed})

    def execute(self, command, shown=None):
        shown = shown or " ".join(["VBoxManage", *command[1:]])
        try:
            result = run(command)
            failure = None if result.returncode == 0 else (result.stderr.strip().splitlines() or ["hata"])[0]
        except (OSError, subprocess.TimeoutExpired) as error:
            failure = str(error)
        self.note(shown, failure is None)
        if failure:
            raise Refused(failure)

    def require(self, name, *states):
        if self.states[name] not in states:
            raise Refused(f"{name} {STATE_WORDS[self.states[name]]}.")

    def mark(self, name, state):
        """Shows the new state at once, VirtualBox may need several seconds."""
        self.version += 1
        self.states[name] = state
        if state in ("starting", "stopping"):
            self.pending[name] = (state, time.monotonic() + PENDING_SECONDS)
        else:
            self.pending.pop(name, None)

    def switch(self, names, state, arguments):
        """Runs without the lock, so that the page keeps updating meanwhile."""
        for position, name in enumerate(names):
            try:
                self.execute([VBOX, arguments[0], f"homelab-{name}", *arguments[1:]])
            except Refused:
                with self.lock:
                    for left in names[position:]:
                        self.mark(left, state)
                raise

    def check_memory(self, names):
        if self.memory is None:
            return
        # Servers that are still starting have not taken all of their memory yet.
        starting = [n for n, state in self.states.items() if state == "starting"]
        needed = sum(self.servers[n]["memory"] for n in {*names, *starting}) + RESERVE_MB
        if needed > self.memory:
            free, wanted = (f"{value / 1024:.1f}".replace(".", ",") for value in (self.memory, needed))
            raise NeedsConfirmation(f"Boş bellek {free} GB, rahat çalışmak için en az {wanted} GB gerekiyor. "
                                    "Devam edersen bilgisayar yavaşlayabilir.")

    def check_job(self, names):
        if self.recovery.running and {"app-01", "mon-01"} & set(names):
            raise NeedsConfirmation(f"Şu iş sürüyor: {self.recovery.job['title']}. Kapatırsan yarıda kalır.")

    def check_last_edge(self, name):
        if self.servers[name]["zone"] != "edge":
            return
        others = [n for n, state in self.states.items()
                  if n != name and self.servers[n]["zone"] == "edge" and state == "on"]
        if not others:
            raise NeedsConfirmation(
                f"{name} çalışan son giriş sunucusu. Kapanırsa lab adresleri ve sayfaları açılmaz.")

    def start(self, name, confirmed):
        with self.lock:
            self.require(name, "off")
            if not confirmed:
                self.check_memory([name])
            self.mark(name, "starting")
        self.switch([name], "off", ["startvm", "--type", "headless"])
        return f"{name} açılıyor."

    def start_all(self, confirmed):
        with self.lock:
            names = [n for n, state in self.states.items() if state == "off"]
            if not names:
                raise Refused("Açılacak kapalı sunucu yok.")
            if not confirmed:
                self.check_memory(names)
            for name in names:
                self.mark(name, "starting")
        self.switch(names, "off", ["startvm", "--type", "headless"])
        return f"{len(names)} sunucu açılıyor."

    def stop(self, name, confirmed):
        with self.lock:
            self.require(name, "on")
            if not confirmed:
                self.check_job([name])
                self.check_last_edge(name)
            self.mark(name, "stopping")
        self.switch([name], "on", ["controlvm", "acpipowerbutton"])
        return f"{name} kapanıyor."

    def stop_all(self, confirmed):
        with self.lock:
            names = [n for n, state in self.states.items() if state == "on"]
            if not names:
                raise Refused("Kapatılacak açık sunucu yok.")
            if not confirmed:
                self.check_job(names)
                raise NeedsConfirmation(f"{len(names)} sunucu düzgünce kapatılacak. Veriler silinmez.")
            for name in names:
                self.mark(name, "stopping")
        self.switch(names, "on", ["controlvm", "acpipowerbutton"])
        return f"{len(names)} sunucu kapanıyor."

    def unplug(self, name, confirmed):
        with self.lock:
            self.require(name, "on", "starting", "stopping")
            before = self.states[name]
            if not confirmed:
                text = f"{name} fişi çekilmiş gibi aniden kapanacak. Bunu yalnızca arıza denemek için kullan."
                try:
                    self.check_last_edge(name)
                except NeedsConfirmation as warning:
                    text = f"{text} {warning}"
                raise NeedsConfirmation(text)
            self.mark(name, "stopping")
        self.switch([name], before, ["controlvm", "poweroff"])
        with self.lock:
            self.mark(name, "off")
        return f"{name} aniden kapatıldı."

    def connect(self, name, _confirmed):
        self.require(name, "on")
        address = self.servers[name]["ip"]
        shown = f"ssh -i {KEY} vagrant@{address}"
        command = ["wt.exe", "-w", "0", "new-tab", "--title", name, "wsl.exe"]
        if os.environ.get("WSL_DISTRO_NAME"):
            command += ["-d", os.environ["WSL_DISTRO_NAME"]]
        command += ["--", "ssh", "-i", os.path.expanduser(KEY), f"vagrant@{address}"]
        self.execute(command, shown)
        return f"{name} için terminal açıldı."

    def act(self, action, name, confirmed):
        whole = {"start-all": self.start_all, "stop-all": self.stop_all}
        single = {"start": self.start, "stop": self.stop, "unplug": self.unplug, "connect": self.connect}
        if action in whole:
            return whole[action](confirmed)
        if action in single and name in self.servers:
            return single[action](name, confirmed)
        if action in self.recovery.actions():
            return self.recovery.actions()[action](name, confirmed)
        raise Refused("Bilinmeyen işlem.")


def make_handler(lab, token, port):
    page = (pathlib.Path(__file__).parent / "index.html").read_text(encoding="utf-8")

    class Handler(http.server.BaseHTTPRequestHandler):
        server_version = "homelab-panel"
        sys_version = ""
        timeout = 10

        def reply(self, status, body, content_type="application/json; charset=utf-8", policy="default-src 'none'"):
            data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", f"{policy}; frame-ancestors 'none'; base-uri 'none'")
            self.end_headers()
            self.wfile.write(data)

        def local(self):
            # Stops other sites from reaching the panel through a DNS name of their own.
            if self.headers.get("Host") in {f"localhost:{port}", f"127.0.0.1:{port}"}:
                return True
            self.reply(403, {"error": "Geçersiz adres."})
            return False

        def do_GET(self):  # pylint: disable=invalid-name
            if not self.local():
                return
            if self.path == "/":
                nonce = secrets.token_urlsafe(16)
                body = page.replace("__NONCE__", nonce).replace("__TOKEN__", token).encode()
                self.reply(200, body, "text/html; charset=utf-8",
                           f"default-src 'none'; style-src 'nonce-{nonce}'; "
                           f"script-src 'nonce-{nonce}'; connect-src 'self'; img-src data:")
            elif self.path == "/api/state":
                self.reply(200, lab.snapshot())
            else:
                self.reply(404, {"error": "Bulunamadı."})

        def do_POST(self):  # pylint: disable=invalid-name
            if not self.local():
                return
            if not secrets.compare_digest(self.headers.get("X-Panel-Token", "").encode(), token.encode()):
                self.reply(403, {"error": "Sayfayı yenile, oturum anahtarı değişmiş."})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if self.path != "/api/act" or not 0 < length <= 1024:
                    raise ValueError
                request = json.loads(self.rfile.read(length))
                action, name = str(request["action"]), str(request.get("name", ""))
                confirmed = request.get("confirmed") is True
            except (ValueError, KeyError, TypeError, AttributeError):
                self.reply(400, {"error": "Geçersiz istek."})
                return
            try:
                self.reply(200, {"message": lab.act(action, name, confirmed)})
            except NeedsConfirmation as warning:
                self.reply(409, {"confirm": str(warning)})
            except Refused as reason:
                self.reply(422, {"error": str(reason)})

        def log_message(self, format, *args):  # pylint: disable=redefined-builtin
            pass

    return Handler


def main():
    lab = Lab(read_servers())
    try:
        server = http.server.ThreadingHTTPServer(
            ("127.0.0.1", PORT), make_handler(lab, secrets.token_urlsafe(32), PORT))
    except OSError as error:
        if error.errno != errno.EADDRINUSE:
            raise
        raise SystemExit("Panel zaten başka bir pencerede çalışıyor. "
                         "Kapatmak için: pkill -f panel/server.py") from None
    server.daemon_threads = True
    threading.Thread(target=lab.watch, daemon=True).start()
    print(f"Panel hazır: http://localhost:{PORT}  (durdurmak için Ctrl+C)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nPanel durdu. Sunucular olduğu gibi kaldı.")


if __name__ == "__main__":
    main()
