# homelab-infra

[![CI](https://github.com/NazliUnay/homelab-infra/actions/workflows/ci.yml/badge.svg)](https://github.com/NazliUnay/homelab-infra/actions/workflows/ci.yml)

Üç Linux sunucudan oluşan bir altyapıyı kodla kuran, izleyen ve yedekleyen
kişisel bir sistem ve ağ yönetimi projesi.

> **Durum:** v1.0. Ağ, güvenlik ayarları, DNS, HTTPS ve CI çalışıyor. İzleme ve
> yedekleme henüz eklenmedi.

## Neden?

Elle kurulan sunucular zamanla birbirinden farklılaşır ve bozulduğunda aynı
şekilde geri kurulamaz. Hiç denenmemiş bir yedeğin çalışacağı da bilinemez.

Bu projenin hedefi, altyapıyı tek depodan yeniden kurulabilir hale getirmek ve
her yedeğin gerçekten geri yüklenebildiğini kanıtlamaktır.

## Mimari

| Sunucu  | Yönetim IP    | Servis IP   | Çalışan                    | Planlanan                                   |
| ------- | ------------- | ----------- | -------------------------- | ------------------------------------------- |
| edge-01 | 192.168.56.11 | 10.10.20.11 | BIND9, Nginx (TLS)         | -                                           |
| app-01  | 192.168.56.12 | 10.10.20.12 | Temel güvenlik ayarları    | Docker, örnek uygulama, PostgreSQL          |
| mon-01  | 192.168.56.13 | 10.10.20.13 | Temel güvenlik ayarları    | Prometheus, Grafana, geri yükleme testi     |

- **Yönetim ağı** (`192.168.56.0/24`): SSH ve Ansible bu ağdan bağlanır.
- **Servis ağı** (`10.10.20.0/24`): Yalnızca sunucular arasındadır, ana
  bilgisayardan erişilemez.

## Çalışan hali

`https://app.lab.internal` adresi, projenin kendi DNS sunucusu ve sertifika
otoritesi üzerinden açılıyor:

![edge-01 üzerinden HTTPS ile sunulan örnek sayfa](docs/images/app-https.png)

## Neler yapılıyor?

| Rol        | Görevi                                                                 |
| ---------- | ---------------------------------------------------------------------- |
| `ssh`      | Parolayla ve root olarak girişi kapatır                                |
| `firewall` | Gelen trafiği varsayılan olarak engeller, SSH'ı yönetim ağlarına açar  |
| `fail2ban` | Üst üste hatalı giriş yapan adresi geçici olarak engeller              |
| `network`  | Netplan dosyalarını yalnızca root'un okumasına izin verir              |
| `dns`      | `lab.internal` adlarını çözer, dış sorguları TLS ile şifreleyip iletir |
| `web`      | Örnek sayfayı HTTPS ve HSTS ile sunar                                  |

## Doğrulanan davranışlar

| Test                                              | Sonuç                            |
| ------------------------------------------------- | -------------------------------- |
| Üç sunucunun silinip sıfırdan kurulması           | 11 dakika 35 saniye              |
| Playbook'un tekrar çalıştırılması                 | Üç sunucuda da `changed=0`       |
| Parolayla SSH girişi                              | Üç sunucuda da reddedildi        |
| Üst üste hatalı SSH girişi                        | Kaynak adres engellendi          |
| edge-01'de açık TCP portları (nmap)               | Yalnızca 22, 53, 80, 443         |
| HTTP isteği                                       | 301 ile HTTPS'e yönlendirildi    |
| DNS bölge aktarımı (AXFR)                         | Reddedildi                       |
| İmzası bozuk alan adı (dnssec-failed.org)         | DNSSEC denetimi reddetti         |

## Karşılaşılan bir sorun

BIND9 dış alan adlarını `SERVFAIL` ile reddediyordu. DNSSEC doğrulaması atlanınca
sorgu çalışıyordu, ancak doğrulamayı kapatmak yerine neden araştırıldı.

DNS sunucusu bulunmayan `192.0.2.1` adresine yapılan sorguya yanıt gelmesi, 53
numaralı port trafiğine yolda müdahale edildiğini gösterdi. Dış sorgular
systemd-resolved üzerinden TLS ile gönderilerek sorun çözüldü, DNSSEC doğrulaması
açık kaldı.

## Kurulum

Gerekenler: VirtualBox, Vagrant ve Ansible (Windows'ta WSL2 içinde).

1. Ansible için `~/.ssh/homelab` SSH anahtar çiftini oluşturun. Açık anahtar,
   Vagrant'ın çalıştığı sistemde de `~/.ssh/homelab.pub` olarak bulunmalıdır.
2. Kendi sertifika otoritenizle `app.lab.internal` için bir sertifika üretin.
   Sertifikayı `ansible/roles/web/files/server.crt`, Ansible Vault ile
   şifrelenmiş özel anahtarı `ansible/roles/web/files/server-key.vault` olarak
   kaydedin.
3. Vault parolasını `~/.homelab_vault_pass` dosyasına yazın.
4. Sunucuları açıp yapılandırın:

```bash
vagrant up
ansible-playbook ansible/site.yml
```

Sunucuları silip yeniden kurduysanız eski SSH kimliklerini `ssh-keygen -R <IP>`
ile kaldırın.

Her gönderimde GitHub Actions; `yamllint`, `ansible-lint` ve sözdizimi
denetimini çalıştırır, `gitleaks` ile tüm commit geçmişinde sır arar.

Depodaki özel anahtar şifrelidir. Sertifika otoritesinin anahtarı ve Vault
parolası depoda bulunmaz.

## Yol haritası

- [x] Vagrant ile sanal makineler ve ağ
- [x] Ansible ile güvenlik ayarları
- [x] DNS ve HTTPS
- [x] CI ve v1.0
- [ ] İzleme ve alarmlar
- [ ] Yedekleme ve otomatik geri yükleme testi
- [ ] Arıza deneyleri

## Gelecek fikirler

Bunlar planlanan kapsamın dışındadır, temel sürüm bittikten sonra
değerlendirilecek.

- **NetBox:** IP ve sunucu envanterini tek yerde tutmak
- **HAProxy + Keepalived:** Giriş sunucusu düşünce trafiği yedeğine geçirmek
- **Loki:** Bütün sunucuların log'larını Grafana'da toplamak
- **WAL arşivleme (PITR):** Veritabanını belirli bir ana döndürmek
- **step-ca:** Sertifikaları otomatik yenilemek
- **WireGuard:** Yönetim ağına yalnızca VPN üzerinden girmek
- **PowerDNS:** BIND9 ile karşılaştırmak
