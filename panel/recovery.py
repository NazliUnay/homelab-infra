"""Finding deleted tables and bringing them back, for the control panel.

Every command below is fixed. The only values that change are moments and table
names, and those are accepted only if the servers reported them first.
"""

import datetime
import json
import os
import re
import subprocess
import tempfile
import threading
import time

from errors import NeedsConfirmation, Refused

SSH = os.environ.get("PANEL_SSH", "ssh")
KEY = "~/.ssh/homelab"
PERIODS = {"1": "1 hour ago", "6": "6 hours ago", "24": "24 hours ago"}
TABLE_NAME = re.compile(r"[a-z_][a-z0-9_]*\.[a-z_][a-z0-9_]*")
DEMO_TABLE = "deneme_siparisler"
DEMO_ROWS = 10000
COUNT_ROWS = ("cd / && sudo -u postgres psql -qAtX -v ON_ERROR_STOP=1 -d homelab "
              "-f /usr/local/share/homelab-row-counts.sql")
KNOWN_PROBLEMS = {
    "are not archived yet": "Bu anın kaydı henüz arşive ulaşmadı. İki dakika sonra tekrar dene.",
    "No base backup is older": "Bu andan eski bir tam kopya yok, bu kadar geriye dönülemiyor.",
    "already exists": "Tablo canlıda zaten var. Üzerine yazılmadı.",
    "Connection timed out": "Sunucuya bağlanılamadı.",
}


def thousands(number):
    return f"{number:,}".replace(",", ".")


def parse_drops(output):
    """Lines look like `2026-12-26 16:01:40.875661+00  base/16384/16393 base/...`."""
    moments = []
    for line in output.splitlines():
        found = re.fullmatch(r"(\d{4}-\d\d-\d\d) (\d\d:\d\d:\d\d\.\d{1,6})\+00\s+(.+)", line.strip())
        if not found:
            continue
        # Temporary tables have names such as t3_16400 and are not worth listing.
        files = [path for path in found.group(3).split() if not re.search(r"/t\d+_\d+$", path)]
        if files:
            moments.append({"id": f"{found.group(1)}T{found.group(2)}Z", "files": len(files)})
    return moments[::-1][:30]


def parse_counts(output):
    counts = {}
    for line in output.splitlines():
        name, tab, rows = line.rpartition("\t")
        if tab and rows.isdigit():
            counts[name] = int(rows)
    return counts


def just_before(moment):
    """One millisecond before the deletion, so that nothing written earlier is lost."""
    value = datetime.datetime.strptime(moment, "%Y-%m-%dT%H:%M:%S.%fZ") - datetime.timedelta(milliseconds=1)
    return value.strftime("%Y-%m-%d %H:%M:%S.%f+00")


class Recovery:
    def __init__(self, lab):
        self.lab = lab
        self.lock = threading.Lock()
        self.job = None
        self.moments = None
        self.recovered = None

    def snapshot(self):
        with self.lock:
            return {"job": self.job and dict(self.job), "moments": self.moments, "recovered": self.recovered,
                    "ready": self.ready()}

    def ready(self):
        return all(self.lab.states.get(name) == "on" for name in ("app-01", "mon-01"))

    @property
    def running(self):
        return bool(self.job and self.job["running"])

    # Running commands

    def ssh(self, host, command, *, source=None, target=None, timeout=300, quiet=False):
        arguments = [SSH, "-i", os.path.expanduser(KEY), "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
                     "-o", "StrictHostKeyChecking=accept-new", f"vagrant@{self.lab.servers[host]['ip']}", command]
        try:
            result = subprocess.run(arguments, stdin=source or subprocess.DEVNULL, stdout=target or subprocess.PIPE,
                                    stderr=subprocess.PIPE, text=True, errors="replace", timeout=timeout, check=False)
            problem = None if result.returncode == 0 else result.stderr.strip() or "Komut başarısız oldu."
        except subprocess.TimeoutExpired:
            problem = "Komut çok uzun sürdü."
        except OSError as error:
            problem = str(error)
        if not quiet or problem:
            self.lab.note(f"{host}: {command}", problem is None)
        if problem:
            for text, message in KNOWN_PROBLEMS.items():
                if text in problem:
                    raise Refused(message)
            raise Refused(problem.splitlines()[-1])
        return result.stdout

    def begin(self, title, work):
        with self.lock:
            if self.running:
                raise Refused(f"Önce şu iş bitmeli: {self.job['title']}.")
            if not self.ready():
                raise Refused("Kurtarma için app-01 ve mon-01 açık olmalı.")
            self.job = {"title": title, "text": "Başladı", "running": True, "ok": None}
        threading.Thread(target=self.finish, args=(work,), daemon=True).start()
        return ""

    def finish(self, work):
        try:
            text, passed = work(), True
        except Refused as reason:
            text, passed = str(reason), False
        except Exception as error:  # pylint: disable=broad-except
            text, passed = f"Beklenmeyen hata: {error}", False
        with self.lock:
            self.job.update(text=text, running=False, ok=passed)

    def progress(self, text):
        with self.lock:
            self.job["text"] = text

    # Actions

    def test_backup(self, _name, _confirmed):
        def work():
            self.progress("Yeni bir yedek alınıyor")
            self.ssh("app-01", "sudo systemctl start pg-backup.service")
            self.progress("Yedek boş bir veritabanına yükleniyor")
            failed = None
            try:
                self.ssh("mon-01", "sudo systemctl start pg-restore-test.service", timeout=600)
            except Refused as reason:
                failed = reason
            record = json.loads(self.ssh(
                "mon-01", "cat \"$(ls -t /var/lib/homelab-evidence/*.json | head -n 1)\"", quiet=True))
            if failed or record["result"] != "passed":
                raise Refused("Yedek testi geçemedi. mon-01 üzerinde pg-restore-test günlüğüne bak.")
            seconds = str(record["restore_seconds"]).replace(".", ",")
            return f"Yedek sağlam: {thousands(record['rows'])} satır {seconds} saniyede geri yüklendi."
        return self.begin("Yedek testi", work)

    def read_moments(self, period, quiet=False):
        found = parse_drops(self.ssh("mon-01", f"sudo pg-find-drops '{period}'", quiet=quiet))
        with self.lock:
            self.moments = found
        return found

    def find(self, name, _confirmed):
        if name not in PERIODS:
            raise Refused("Geçersiz süre.")

        def work():
            self.progress("Arşivlenen değişiklikler okunuyor")
            found = self.read_moments(PERIODS[name])
            return f"{len(found)} silme anı bulundu." if found else "Bu sürede silinen tablo bulunamadı."
        return self.begin("Silinenleri bulma", work)

    def demo(self, _name, confirmed):
        if not confirmed:
            raise NeedsConfirmation(
                f"{thousands(DEMO_ROWS)} satırlık {DEMO_TABLE} tablosu oluşturulup silinecek. "
                "Diğer tablolara dokunulmaz.")

        def work():
            self.progress("Deneme tablosu oluşturuluyor ve siliniyor")
            started = self.ssh("mon-01", "date -u +%Y-%m-%dT%H:%M:%S", quiet=True).strip()
            self.ssh("app-01", "cd / && sudo -u postgres psql -qX -v ON_ERROR_STOP=1 -d homelab "
                     f"-c 'CREATE TABLE IF NOT EXISTS {DEMO_TABLE} AS "
                     f"SELECT n AS id, 10 + n % 500 AS tutar FROM generate_series(1, {DEMO_ROWS}) AS n' "
                     f"-c 'SELECT pg_sleep(2)' -c 'DROP TABLE {DEMO_TABLE}' -o /dev/null")
            self.progress("Tablo silindi. Silme kaydının arşive ulaşması bekleniyor, bir iki dakika sürebilir")
            deadline = time.monotonic() + 300
            while time.monotonic() < deadline:
                if any(moment["id"] > started for moment in self.read_moments("10 minutes ago", quiet=True)):
                    return "Deneme kazası hazır. Listedeki en üst satır az önceki silme."
                time.sleep(5)
            raise Refused("Silme kaydı beş dakikada arşive ulaşmadı. WAL arşivini kontrol et.")
        return self.begin("Deneme kazası", work)

    def rewind(self, name, _confirmed):
        if name not in [moment["id"] for moment in self.moments or []]:
            raise Refused("Bu an listede yok. Silinenleri yeniden bul.")

        def work():
            with self.lock:
                self.recovered = None
            self.progress("Veritabanı o andaki haliyle yeniden kuruluyor")
            output = self.ssh("mon-01", f"sudo pg-pitr-restore '{just_before(name)}'", timeout=900)
            took = re.search(r"^RECOVERED in ([\d.]+) seconds$", output, re.M)
            if not took:
                raise Refused("Geri dönüş tamamlanmadı.")
            self.progress("Canlı veritabanıyla karşılaştırılıyor")
            self.compare(name, parse_counts(output))
            missing = sum(table["live"] is None for table in self.recovered["tables"])
            seconds = took.group(1).replace(".", ",")
            return (f"{seconds} saniyede o ana dönüldü. "
                    + (f"Canlıda olmayan {missing} tablo var." if missing else "Bütün tablolar canlıda da var."))
        return self.begin("Geçmişe dönüş", work)

    def compare(self, moment, counts):
        live = parse_counts(self.ssh("app-01", COUNT_ROWS, quiet=True))
        tables = [{"name": table, "rows": rows, "live": live.get(table)} for table, rows in sorted(counts.items())]
        tables.sort(key=lambda table: table["live"] is not None)
        with self.lock:
            self.recovered = {"moment": moment, "tables": tables}

    def put_back(self, name, confirmed):
        table = next((t for t in (self.recovered or {}).get("tables", []) if t["name"] == name), None)
        if not table:
            raise Refused("Bu tablo kurtarılanlar arasında yok.")
        if table["live"] is not None:
            raise Refused(f"{name} canlıda zaten var. Üzerine yazılmaz.")
        if not TABLE_NAME.fullmatch(name):
            raise Refused(f"{name} adı panelden taşımak için uygun değil. Terminalden pg_dump kullan.")
        if not confirmed:
            raise NeedsConfirmation(f"{thousands(table['rows'])} satırlık {name.removeprefix('public.')} canlı veritabanına eklenecek. "
                                    "Diğer tablolar değişmez.")

        def work():
            self.progress(f"{name} canlıya taşınıyor")
            with tempfile.TemporaryFile("w+") as dump:
                # The copy is complete before the live database is touched.
                self.ssh("mon-01", "cd / && sudo -u postgres pg_dump -h /var/lib/homelab-pitr -p 5599 "
                         f"-t {name} homelab", target=dump, timeout=900)
                dump.seek(0)
                self.ssh("app-01", "cd / && sudo -u postgres psql -qX -v ON_ERROR_STOP=1 --single-transaction "
                         "-d homelab -o /dev/null", source=dump, timeout=900)
            self.progress("Satırlar sayılıyor")
            self.compare(self.recovered["moment"], {t["name"]: t["rows"] for t in self.recovered["tables"]})
            live = next(t["live"] for t in self.recovered["tables"] if t["name"] == name)
            if live != table["rows"]:
                raise Refused(f"{name} taşındı ama satır sayısı farklı: {live} / {table['rows']}.")
            return f"{name.removeprefix('public.')} geri geldi: {thousands(live)} satırın hepsi canlıda."
        return self.begin("Canlıya taşıma", work)

    def close(self, _name, _confirmed):
        def work():
            self.ssh("mon-01", "sudo pg-pitr-restore --stop")
            with self.lock:
                self.recovered = None
            return "Kurtarma kopyası kaldırıldı."
        return self.begin("Kopyayı kapatma", work)

    def actions(self):
        return {"test-backup": self.test_backup, "find": self.find, "demo": self.demo,
                "rewind": self.rewind, "put-back": self.put_back, "close": self.close}
