# homelab-infra

<a href="README.md"><img src="docs/images/lang-tr-off.svg" alt="Türkçe" height="28"></a> <a href="README.en.md"><img src="docs/images/lang-en-on.svg" alt="English" height="28"></a>

[![CI](https://github.com/NazliUnay/homelab-infra/actions/workflows/ci.yml/badge.svg)](https://github.com/NazliUnay/homelab-infra/actions/workflows/ci.yml)

Four Linux servers built, monitored and backed up entirely from code. A personal
systems and network administration project.

| What happens?                       | Measured result                                         |
| ----------------------------------- | ------------------------------------------------------- |
| The active entry server loses power | About 3 seconds of downtime, the other one takes over   |
| A table is dropped by mistake       | All 10,000 rows recovered in each of 3 runs             |
| A single byte of a backup changes   | The daily restore test rejects it and an alert fires    |
| All servers are deleted             | Rebuilt from this repository in 31-35 minutes           |

![Grafana dashboard: three servers up, the latest backup can be restored, no active alerts](docs/images/grafana-healthy.png)

The dashboard and the control panel are in Turkish, so each screenshot is explained
in its caption. Design decisions and the problems met along the way are in the
[project report](docs/rapor.md) (Turkish).

## Why?

Servers set up by hand drift apart over time and cannot be rebuilt the same way
after a failure. A backup that has never been restored may not work at all.

The goal is to rebuild the whole infrastructure from one repository and to prove
that every backup can really be restored.

## Architecture

| Server  | Management IP | Service IP  | Role                                            |
| ------- | ------------- | ----------- | ----------------------------------------------- |
| edge-01 | 192.168.56.11 | 10.10.20.11 | BIND9, Nginx (TLS), Keepalived                  |
| edge-02 | 192.168.56.14 | 10.10.20.14 | Twin of edge-01                                 |
| app-01  | 192.168.56.12 | 10.10.20.12 | PostgreSQL, daily backup, WAL archive           |
| mon-01  | 192.168.56.13 | 10.10.20.13 | Prometheus, Alertmanager, Grafana, restore test |

- **Virtual IP** (`192.168.56.10`): DNS and web requests go to this address. One of
  the two edge servers holds it, and the other takes over if that server fails.
- **Management network** (`192.168.56.0/24`): used by SSH and Ansible.
- **Service network** (`10.10.20.0/24`): exists only between the servers and cannot
  be reached from the host computer.

**Tools:** Vagrant, Ansible, BIND9, Nginx, Keepalived, PostgreSQL 16, Prometheus,
Alertmanager, Grafana, Docker Compose, GitHub Actions, Python

## Control panel

A small local web page to manage the servers and recover deleted data:

![The control panel: both edge servers are on and edge-01 answers on the virtual IP](docs/images/panel.png)

```bash
python3 panel/server.py    # http://localhost:8765
```

- Shows which server currently answers on the virtual IP.
- Asks first when memory is short or when the last running edge would be shut down.
- Shows the command behind every button.
- Listens on this computer only and runs nothing except its predefined actions.
  Requests need a session token, so other websites cannot use the panel.

It manages existing servers and does not create them. It needs only the Python
standard library.

### Bringing back a dropped table

**1. Find the moment.** The panel reads the WAL archive and lists when tables were dropped.

<img src="docs/images/panel-recovery-drop.png" width="700" alt="The panel lists one drop, on 27 December at 12:31:37">

⬇️

**2. Go back to just before it.** The database is rebuilt next to the live one and compared
with it. The dropped table had 10,000 rows then and does not exist now (*yok* = missing).

<img src="docs/images/panel-recovery-before.png" width="700" alt="The table deneme_siparisler has 10,000 rows in the past and is missing from the live database">

⬇️

**3. Put it back.** Only the missing table is copied to the live database, and its rows
are counted.

<img src="docs/images/panel-recovery-after.png" width="700" alt="All 10,000 rows of deneme_siparisler are back in the live database">

The panel never overwrites a table that exists, and it does not touch the live database
until the copy is complete.

## How is a backup proven to work?

1. app-01 takes a backup every day. The row count of each table comes from the same
   snapshot as the backup.
2. mon-01 fetches the backup itself, with a key that can only read the backup directory.
3. The SHA-256 checksum is verified, and the backup is restored into an empty
   PostgreSQL container without network access.
4. The row counts are compared. An alert fires if the test fails or if the tested
   backup is older than 36 hours.
5. The result is signed with a key on mon-01. Verification fails if the record, the
   backup file or the key changes:

```bash
bash scripts/verify-evidence.sh
```

With one byte of the backup changed on purpose, the test fails and the alert fires:

![Grafana dashboard: the latest backup cannot be restored](docs/images/grafana-restore-failed.png)

The idea is not new. [SafeGrd](https://www.postgresql.org/about/news/safegrd-postgresql-backups-that-are-restored-and-checked-on-a-schedule-3414/),
for example, offers it as a product. This project applies the method in the open,
together with the infrastructure around it, and measures the results.

## Point-in-time recovery

A daily backup alone loses everything written after it. PostgreSQL first writes every
change to a log called the WAL. Here the WAL is archived and replayed on top of a full
copy, up to the chosen moment.

```bash
sudo pg-find-drops "2 hours ago"                    # When was something dropped?
sudo pg-pitr-restore "2026-12-26 16:01:40+00"       # Go back to that moment
sudo pg-pitr-restore --stop                         # Remove the recovered copy
```

`scripts/recovery-experiment.sh` drops a table on purpose, finds the moment in the WAL
and puts the table back. Results of three runs:

| Measurement                                       | Mean (range) |
| ------------------------------------------------- | ------------ |
| Data lost if app-01 had disappeared at that point | 56 s (46-73) |
| Going back to the chosen moment                   | 18 s (15-21) |
| From the drop until the table was live again      | 64 s (51-88) |

Raw data: [recovery.csv](docs/experiments/recovery.csv)

## Failure experiments

Each failure was caused on purpose three times.

**Active edge server** (`scripts/failover-experiment.sh`): the longest time without an
answer on the virtual IP.

| Failure                     | DNS outage (range) | HTTPS outage (range) |
| --------------------------- | ------------------ | -------------------- |
| The server loses power      | 3.0 s (2.8-3.2)    | 3.0 s (2.8-3.4)      |
| Only Nginx stops            | 0.8 s (0.8-0.8)    | 3.7 s (3.2-4.4)      |

**Other failures** (`scripts/failure-experiments.sh`), in seconds:

| Failure                     | Detection (range) | Recovery (range) |
| --------------------------- | ----------------- | ---------------- |
| app-01 loses power          | 89 (87-91)        | 56 (48-60)       |
| The disk of app-01 fills up | 134 (133-135)     | 15 (15-15)       |
| The backup is corrupted     | 14 (13-15)        | 20 (19-21)       |

Recovery is measured from the start of the repair, which the script starts itself. For
the corrupted backup the restore test was started right away. In daily use the problem
would be found by the next daily test.

Raw data: [failover.csv](docs/experiments/failover.csv),
[results.csv](docs/experiments/results.csv)

## Other verified behavior

| Test                                              | Result                               |
| ------------------------------------------------- | ------------------------------------ |
| Running the playbook a second time                | `changed=0` on all four servers      |
| SSH login with a password                         | Refused on the three servers tested  |
| Repeated failed SSH logins                        | The source address was banned        |
| Open TCP ports on edge-01 (nmap)                  | Only 22, 53, 80 and 443              |
| The WAL archive stops silently                    | Alert after 5 min 27 s (1 run)       |
| Test record edited afterwards                     | Rejected by signature verification   |
| DNS zone transfer (AXFR)                          | Refused                              |
| Domain with a broken signature (dnssec-failed.org) | Rejected by DNSSEC validation       |

## A problem worth telling

BIND9 answered queries for outside domains with `SERVFAIL`. They worked when DNSSEC
validation was skipped, but instead of turning validation off, the cause was
investigated.

A query to `192.0.2.1`, an address with no DNS server, still got an answer. This showed
that traffic on port 53 was being intercepted on the way. Outside queries now go through
systemd-resolved over TLS, and DNSSEC validation stayed on.

## Setup

You need VirtualBox, Vagrant and Ansible (inside WSL2 on Windows).

1. Create the SSH key pair `~/.ssh/homelab` for Ansible. The public key must also exist
   as `~/.ssh/homelab.pub` on the system that runs Vagrant.
2. Issue a certificate for `app.lab.internal` and `grafana.lab.internal` with your own
   certificate authority. Save it as `ansible/roles/web/files/server.crt`, and its
   private key, encrypted with Ansible Vault, as `ansible/roles/web/files/server-key.vault`.
3. Write the Vault password to `~/.homelab_vault_pass`.
4. Create the servers, wait for `vagrant up` to finish, then configure them:

```bash
vagrant up
ansible-playbook ansible/site.yml
```

If you rebuild the servers, remove their old SSH identities with `ssh-keygen -R <IP>`.
A full setup took 31-35 minutes with the Vagrant box already downloaded.

On every push, GitHub Actions runs `yamllint`, `ansible-lint`, `shellcheck`, a syntax
check and the panel tests, and `gitleaks` searches the whole commit history for secrets.

The private key in the repository is encrypted. The key of the certificate authority and
the Vault password are not in the repository.

## Known limits

- If the edge servers cannot see each other while both are running, both may take the
  virtual IP (split-brain). This case was not tested.
- Both edge servers run on the same computer, so they fail together if it does.
- Monitoring runs only on mon-01. If that server fails, no alerts are raised.
- Alerts appear on the dashboard and are not sent anywhere else.
- Restore times were measured with a small sample of 51,000 rows.
- Point-in-time recovery takes longer as WAL builds up after the last full copy.
- The signature shows that a record was not changed later. It cannot stop a compromised
  mon-01 from writing a false record in the first place.

## License

[MIT](LICENSE)
