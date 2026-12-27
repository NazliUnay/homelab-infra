# homelab-infra

<a href="README.md"><img src="docs/images/lang-tr-on.svg" alt="Türkçe" height="28"></a> <a href="README.en.md"><img src="docs/images/lang-en-off.svg" alt="English" height="28"></a>

[![CI](https://github.com/NazliUnay/homelab-infra/actions/workflows/ci.yml/badge.svg)](https://github.com/NazliUnay/homelab-infra/actions/workflows/ci.yml)

Dört Linux sunucudan oluşan bir altyapıyı kodla kuran, izleyen ve yedekleyen
kişisel bir sistem ve ağ yönetimi projesi.

| Ne olursa?                          | Ölçülen sonuç                                            |
| ----------------------------------- | -------------------------------------------------------- |
| Etkin giriş sunucusu aniden kapanır | Yaklaşık 3 saniye kesinti, görevi diğeri devralır        |
| Bir tablo yanlışlıkla silinir       | Üç denemenin hepsinde 10.000 satırın tamamı kurtarıldı   |
| Yedeğin tek baytı bozulur           | Günlük geri yükleme testi reddeder, alarm çalar          |
| Bütün sunucular silinir             | Yalnızca bu depodan 31-35 dakikada yeniden kurulur       |

![Grafana panosu: üç sunucu açık, son yedek geri yüklenebiliyor, aktif alarm yok](docs/images/grafana-healthy.png)

Tasarım kararları, ölçümler ve karşılaşılan sorunlar: **[Proje Detay Raporu](docs/rapor.md)**

## Neden?

Elle kurulan sunucular zamanla birbirinden farklılaşır ve bozulduğunda aynı
şekilde geri kurulamaz. Hiç denenmemiş bir yedeğin çalışacağı da bilinemez.

Bu projenin hedefi, altyapıyı tek depodan yeniden kurulabilir hale getirmek ve
her yedeğin gerçekten geri yüklenebildiğini kanıtlamaktır.

## Mimari

| Sunucu  | Yönetim IP    | Servis IP   | Görev                                                 |
| ------- | ------------- | ----------- | ----------------------------------------------------- |
| edge-01 | 192.168.56.11 | 10.10.20.11 | BIND9, Nginx (TLS), Keepalived                        |
| edge-02 | 192.168.56.14 | 10.10.20.14 | edge-01'in ikizi                                      |
| app-01  | 192.168.56.12 | 10.10.20.12 | PostgreSQL, günlük yedek, WAL arşivi                  |
| mon-01  | 192.168.56.13 | 10.10.20.13 | Prometheus, Alertmanager, Grafana, geri yükleme testi |

- **Sanal IP** (`192.168.56.10`): DNS ve web istekleri bu adrese gelir. Adresi iki
  edge sunucusundan biri tutar, o arızalanırsa diğeri devralır.
- **Yönetim ağı** (`192.168.56.0/24`): SSH ve Ansible bu ağdan bağlanır.
- **Servis ağı** (`10.10.20.0/24`): Yalnızca sunucular arasındadır, ana
  bilgisayardan erişilemez.

## Çalışan hali

`https://app.lab.internal` adresi, projenin kendi DNS sunucusu ve sertifika
otoritesi üzerinden açılıyor:

![edge-01 üzerinden HTTPS ile sunulan örnek sayfa](docs/images/app-https.png)

app-01 bilerek kapatıldığında izleme panosu ve alarm:

![Grafana panosunda app-01 kapalı ve bir aktif alarm](docs/images/grafana-alarm.png)

Yedek dosyasında tek bir bayt bilerek bozulduğunda geri yükleme testi:

![Grafana panosunda son yedeğin geri yüklenemediği görülüyor](docs/images/grafana-restore-failed.png)

## Kontrol paneli

Sunucuları yönetmek ve silinen veriyi kurtarmak için küçük bir yerel panel:

![Kontrol panelinde iki edge sunucusu açık, sanal IP'ye edge-01 cevap veriyor](docs/images/panel.png)

```bash
python3 panel/server.py    # http://localhost:8765
```

- Sanal IP'ye hangi sunucunun cevap verdiğini gösterir.
- Bellek yetmeyecekse veya son çalışan edge kapatılacaksa önce sorar.
- Her düğmenin arkasında çalışan komutu yazar.
- Yalnızca bu bilgisayardan açılır, tanımlı işlemler dışında komut çalıştırmaz.
  İstekler oturum anahtarıyla korunur, başka siteler panele istek gönderemez.

### Silinen tabloyu geri getirmek

Bir tablo silindiğinde terminale girmeden, üç adımda geri gelir.

**1. Silme anını bul.** Panel, tabloların silindiği anları WAL arşivinden okur.

<img src="docs/images/panel-recovery-drop.png" width="700" alt="Panel, 27 Aralık 12:31:37 anındaki silmeyi listeliyor">

⬇️

**2. O andan öncesine dön.** Veritabanı ayrı bir yerde açılır ve canlıyla karşılaştırılır.
Silinen tablonun 10.000 satırı geçmişte var, canlıda yok.

<img src="docs/images/panel-recovery-before.png" width="700" alt="deneme_siparisler tablosu geçmişte 10.000 satır, canlıda yok">

⬇️

**3. Canlıya geri taşı.** Yalnızca kaybolan tablo taşınır, satırları sayılır.

<img src="docs/images/panel-recovery-after.png" width="700" alt="deneme_siparisler tablosunun 10.000 satırı canlıya dönmüş">

Notlar:

- Canlıda var olan bir tablonun üzerine yazmaz.
- Kopya tamamlanmadan canlı veritabanına dokunmaz.
- **Yedeği test et** düğmesi yeni bir yedek alır ve boş bir veritabanına yükler.
- **Deneme kazası yap** düğmesi, denemek için ayrı bir tablo oluşturup siler.

Panel sunucu oluşturmaz, yalnızca var olanları yönetir. Python'un standart
kütüphanesi dışında bir şey gerektirmez. Testleri:
`python3 -m unittest discover -s panel`

## Neler yapılıyor?

| Rol        | Görevi                                                                 |
| ---------- | ---------------------------------------------------------------------- |
| `ssh`      | Parolayla ve root olarak girişi kapatır                                |
| `firewall` | Gelen trafiği varsayılan olarak engeller, SSH'ı yönetim ağlarına açar  |
| `fail2ban` | Üst üste hatalı giriş yapan adresi geçici olarak engeller              |
| `network`  | Netplan dosyalarını yalnızca root'un okumasına izin verir              |
| `dns`      | `lab.internal` adlarını çözer, dış sorguları TLS ile şifreleyip iletir |
| `web`      | Örnek sayfayı ve Grafana'yı HTTPS ve HSTS ile sunar                    |
| `keepalived` | Sanal IP'yi sağlıklı edge sunucusunda tutar                          |
| `node_exporter` | Sunucu metriklerini yalnızca mon-01'e açar                        |
| `docker`   | Docker ve Compose kurar                                                |
| `monitoring` | Prometheus, Alertmanager ve Grafana'yı çalıştırır                    |
| `postgresql` | PostgreSQL ve örnek veriyi kurar                                     |
| `backup`   | Günlük yedek alır, satır sayılarını ve özetini kaydeder                |
| `restore_test` | Yedeği her gün boş veritabanına yükleyip doğrular                  |
| `wal_archive` | Veritabanındaki her değişikliği arşivler, günlük tam kopya alır      |
| `pitr`     | Arşivi dakikada bir çeker, veritabanını seçilen ana döndürür           |

## Doğrulanan davranışlar

| Test                                              | Sonuç                            |
| ------------------------------------------------- | -------------------------------- |
| Dört sunucunun silinip sıfırdan kurulması         | 31-35 dakika                     |
| Etkin edge sunucusunun aniden kapanması           | Ortalama 3 saniye kesinti        |
| Playbook'un tekrar çalıştırılması                 | Dört sunucuda da `changed=0`     |
| Parolayla SSH girişi                              | Üç sunucuda da reddedildi        |
| Üst üste hatalı SSH girişi                        | Kaynak adres engellendi          |
| edge-01'de açık TCP portları (nmap)               | Yalnızca 22, 53, 80, 443         |
| HTTP isteği                                       | 301 ile HTTPS'e yönlendirildi    |
| Kapatılan sunucu için alarm süresi                | Ortalama 89 saniye (3 deneme)    |
| Sonradan değiştirilen test kaydı                  | İmza doğrulaması reddetti        |
| 51.000 satırlık yedeğin geri yüklenmesi           | 0,85 saniye, satırlar eşleşti    |
| Bilerek silinen tablonun kurtarılması             | 10.000 satırın hepsi (3 deneme)  |
| WAL arşivinin sessizce durması                    | 5 dk 27 sn sonra alarm çaldı     |
| Tek baytı bozulmuş yedek                          | Test reddetti, alarm çaldı       |
| DNS bölge aktarımı (AXFR)                         | Reddedildi                       |
| İmzası bozuk alan adı (dnssec-failed.org)         | DNSSEC denetimi reddetti         |

## Yedeğin işe yaradığı nasıl kanıtlanıyor?

1. app-01 her gün yedek alır. Tablo başına satır sayıları, yedekle aynı anlık
   görüntüden hesaplanır.
2. mon-01 yedeği kendisi çeker. Kullandığı anahtar, app-01'de yalnızca yedek
   klasörünü okuyabilir.
3. SHA-256 özeti denetlenir, yedek ağa kapalı ve boş bir PostgreSQL konteynerine
   yüklenir.
4. Satır sayıları karşılaştırılır. Sonuç, süre ve yedeğin yaşı Grafana'da
   görünür. Test başarısızsa veya yedek 36 saatten eskiyse alarm çalar.
5. Sonuç mon-01'deki anahtarla imzalanır. Kayıt, yedek dosyası veya anahtar
   değişirse doğrulama reddeder:

```bash
bash scripts/verify-evidence.sh
```

Bu yaklaşım yeni değildir; örneğin
[SafeGrd](https://www.postgresql.org/about/news/safegrd-postgresql-backups-that-are-restored-and-checked-on-a-schedule-3414/)
aynı işi ürün olarak sunar. Bu proje, yöntemi bütün altyapısıyla birlikte
açık ve yeniden kurulabilir biçimde uygular ve ölçer.

## Silinen veri nasıl geri geliyor?

Günlük yedek tek başına yetmez: yedekten sonra girilen veriler kaybolur. PostgreSQL
her değişikliği WAL adlı bir günlüğe yazar. Bu günlük arşivlenir ve bir tam kopyanın
üzerine istenen ana kadar yeniden oynatılır.

```bash
sudo pg-find-drops "2 hours ago"                    # Silme ne zaman oldu?
sudo pg-pitr-restore "2026-12-26 16:01:40+00"       # O andan öncesine dön
sudo pg-pitr-restore --stop                         # Kurtarma kopyasını kaldır
```

Kurtarılan veritabanı mon-01'de, canlının yanında açılır. Canlıya yalnızca kaybolan
tablo taşınır, silmeden sonra girilen diğer veriler korunur.

`scripts/recovery-experiment.sh` bir tabloyu bilerek siler, saatini WAL'dan bulur ve
tabloyu canlıya geri taşır. Üç denemenin hepsinde 10.000 satırın tamamı kurtarıldı.

| Ölçüm                                               | Ortalama (aralık) |
| --------------------------------------------------- | ----------------- |
| app-01 o an yok olsaydı kaybedilecek veri           | 56 sn (46-73)     |
| Geçmişteki ana dönüş                                | 18 sn (15-21)     |
| Silmeden tablonun canlıya dönmesine kadar toplam    | 64 sn (51-88)     |

Ham veriler: [recovery.csv](docs/experiments/recovery.csv)

## Arıza deneyleri

`scripts/failure-experiments.sh` üç arızayı bilerek çıkarır ve süreleri ölçer.
Her deney üç kez tekrarlandı, süreler saniyedir.

| Arıza                      | Fark etme (aralık) | Toparlanma (aralık) |
| -------------------------- | ------------------ | ------------------- |
| app-01'in aniden kapanması | 89 (87-91)         | 56 (48-60)          |
| app-01 diskinin dolması    | 134 (133-135)      | 15 (15-15)          |
| Yedeğin bozulması          | 14 (13-15)         | 20 (19-21)          |

Toparlanma, onarımın başladığı andan ölçülür ve onarımı betik başlatır. Bozuk
yedekte geri yükleme testi elle hemen başlatıldı; günlük çalışmada bozulma bir
sonraki günlük testte fark edilir. Ham veriler:
[results.csv](docs/experiments/results.csv)

### Edge sunucusu arızalanınca

`scripts/failover-experiment.sh`, sanal IP'yi tutan sunucuyu bozar ve hizmetin
cevap vermediği en uzun süreyi ölçer. Her deney üç kez tekrarlandı.

| Arıza                         | DNS kesintisi (aralık) | HTTPS kesintisi (aralık) |
| ----------------------------- | ---------------------- | ------------------------ |
| Sunucunun aniden kapanması    | 3,0 sn (2,8-3,2)       | 3,0 sn (2,8-3,4)         |
| Yalnızca Nginx'in durması     | 0,8 sn (0,8-0,8)       | 3,7 sn (3,2-4,4)         |

edge-02 (ve test için app-01) kapalıyken izleme panosu edge-01 üzerinden açılıyor:

![Grafana panosunda edge-02 ve app-01 kapalı, edge-01 açık](docs/images/grafana-edge-down.png)

Sorgular 0,2 saniyede bir gönderilir, ölçüm bu hassasiyettedir. Ham veriler:
[failover.csv](docs/experiments/failover.csv)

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
2. Kendi sertifika otoritenizle `app.lab.internal` ve `grafana.lab.internal` için bir
   sertifika üretin.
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

Sanal makineler `vagrant up` bitmeden hazır olmaz; `ansible-playbook` komutunu
ondan sonra çalıştırın. Tam kurulum, Vagrant kutusu önceden indirilmişken 31-35
dakika sürdü. Üç sunuculu v2.0 yaklaşık 24 dakikada kurulmuştu.

Her gönderimde GitHub Actions; `yamllint`, `ansible-lint`, `shellcheck` ve
sözdizimi denetimini ve panelin testlerini çalıştırır, `gitleaks` ile tüm commit geçmişinde sır arar.

Depodaki özel anahtar şifrelidir. Sertifika otoritesinin anahtarı ve Vault
parolası depoda bulunmaz.

## Bilinen sınırlar

- İki edge sunucusu birbirini göremez ama ikisi de çalışırsa sanal IP'yi ikisi
  birden alabilir (split-brain). Bu durum denenmedi.
- İki edge aynı bilgisayarda çalışır. Bilgisayar kapanırsa ikisi birlikte gider.
- İzleme yalnızca mon-01'de çalışır. Bu sunucu çökerse alarm üretilemez.
- Alarmlar panoda görünür, dışarıya bildirim gönderilmez.
- Geri yükleme süresi 51.000 satırlık küçük bir örnek veriyle ölçüldü.
- Belirli bir ana dönüş süresi, son tam kopyadan sonra biriken WAL miktarıyla uzar.
- İmza, kaydın sonradan değiştirilmediğini gösterir. Ele geçirilmiş bir
  mon-01'in baştan yanlış kayıt üretmesini engellemez.

## Yol haritası

- [x] Vagrant ile sanal makineler ve ağ
- [x] Ansible ile güvenlik ayarları
- [x] DNS ve HTTPS
- [x] CI ve v1.0
- [x] İzleme ve alarmlar
- [x] Yedekleme ve otomatik geri yükleme testi
- [x] Arıza deneyleri ve v2.0
- [x] v3.0: Yedekli giriş sunucusu (Keepalived)
- [x] v3.0: Veritabanını belirli bir ana döndürmek (WAL arşivleme)
- [x] v4.0: Kontrol paneli
- [x] v5.0: Panelden veri kurtarma

## Gelecek fikirler

Bunlar henüz planlanmadı, v5.0'dan sonra değerlendirilecek.

- **NetBox:** IP ve sunucu envanterini tek yerde tutmak
- **Loki:** Bütün sunucuların log'larını Grafana'da toplamak
- **step-ca:** Sertifikaları otomatik yenilemek
- **WireGuard:** Yönetim ağına yalnızca VPN üzerinden girmek
- **PowerDNS:** BIND9 ile karşılaştırmak
- **Anomali tespiti:** Öğrenen bir modeli sabit eşikli alarmlarla karşılaştırmak
- **Blokzincir kaydı:** İmzalı kanıtı zincir kaydıyla karşılaştırmak

## Lisans

[MIT](LICENSE)
