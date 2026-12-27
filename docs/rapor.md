# homelab-infra Proje Detay Raporu

Hazırlayan: Şerife Nazlı Ünay

## 1. Proje Özeti

homelab-infra, dört Linux sunucudan oluşan bir altyapıyı tamamen kodla kuran, izleyen ve yedekleyen açık kaynaklı bir projedir. Sunucular Vagrant ile oluşturulur, Ansible ile yapılandırılır.

Altyapı iç DNS, TLS korumalı web erişimi, metrik izleme ve PostgreSQL yedekleme hizmetlerini içerir. Her yedek otomatik olarak geri yüklenir ve sonucu, süresiyle birlikte dijital imzalı bir kanıt dosyasına kaydedilir.

Proje bireysel olarak yürütüldü. Çıktısı, başka bir bilgisayarda aynı komutlarla yeniden kurulabilen bir GitHub deposudur.

## 2. Problem ve İhtiyaç

Elle kurulan sunucular zamanla birbirinden farklılaşır ve arıza sonrasında aynı biçimde yeniden kurulamaz. Küçük ekiplerde ve öğrenci projelerinde bu durum üç soruna yol açar:

- **Tekrarlanamayan kurulum:** Yapılandırma adımları kişilerin hafızasında kalır.
- **Geç fark edilen arıza:** İzleme olmadığında kesintiyi ilk olarak kullanıcı bildirir.
- **Doğrulanmamış yedek:** Geri yüklenmesi hiç denenmemiş bir yedeğin çalışacağı bilinemez.

## 3. Çözüm

Her sorun, depoda sürüm kontrolü altında tutulan bir bileşenle karşılanır.

| Sorun | Çözüm | Beklenen kazanım |
| --- | --- | --- |
| Tekrarlanamayan kurulum | Vagrant ve Ansible ile kod olarak altyapı | Aynı ortam sıfırdan yeniden kurulur |
| Geç fark edilen arıza | Prometheus ve Alertmanager | Kesinti otomatik alarm üretir |
| Doğrulanmamış yedek | Zamanlanmış yedek ve otomatik geri yükleme testi | Yedeğin çalıştığı düzenli olarak kanıtlanır |

## 4. Yöntem

Altyapı, görevleri ayrılmış dört sanal sunucuda kurulur ve bütün yapılandırma tek depodan uygulanır.

Web ve DNS trafiği, iki edge sunucusunun paylaştığı sanal IP üzerinden girer:

```mermaid
flowchart TB
    tarayici["Tarayıcı<br/>*.lab.internal"]
    ansible["Ansible<br/>Windows üzerinde WSL2"]
    subgraph lab["VirtualBox lab ağı"]
        edge["<b>edge-01 ve edge-02</b><br/>Sanal IP: 192.168.56.10<br/>Nginx, BIND9, Keepalived"]
        app["<b>app-01</b><br/>PostgreSQL<br/>Günlük yedek"]
        mon["<b>mon-01</b><br/>Prometheus, Alertmanager, Grafana<br/>Geri yükleme testi, imza"]
    end
    tarayici -->|HTTPS, DNS| edge
    ansible -.->|SSH, bütün sunuculara| lab
    edge -->|Grafana sayfaları| mon
    app -->|yedek kopyası| mon
    mon -->|metrik toplama| edge
    mon -->|metrik toplama| app
```

Yedekler app-01 üzerinde alınır ve mon-01’e kopyalanır. Böylece tek bir sunucunun kaybı hem veriyi hem yedeği yok etmez.

### Ağ planı

| Sunucu | Yönetim IP’si | Servis IP’si | RAM (GB) |
| --- | --- | --- | --- |
| edge-01 | 192.168.56.11 | 10.10.20.11 | 0,75 |
| edge-02 | 192.168.56.14 | 10.10.20.14 | 0,75 |
| Sanal IP | 192.168.56.10 | | |
| app-01 | 192.168.56.12 | 10.10.20.12 | 1,5 |
| mon-01 | 192.168.56.13 | 10.10.20.13 | 1,5 |

### Teknoloji seçimleri

| Katman | Teknoloji | Seçim gerekçesi |
| --- | --- | --- |
| Sanallaştırma | VirtualBox, Vagrant | Ayrı donanım gerektirmez, ortam kodla tanımlanır |
| İşletim sistemi | Ubuntu Server LTS | Uzun süreli güvenlik desteği sunar |
| Yapılandırma | Ansible, Ansible Vault | Sunuculara ajan kurulmaz, gizli değerler şifrelenir |
| Ağ ve DNS | Netplan, BIND9 | Statik adresleme ve iç alan adı yönetimi sağlar |
| Web erişimi | Nginx, yerel CA | TLS tek noktada sonlanır |
| Belirli bir ana dönüş | WAL arşivi, pg\_basebackup | Yedekten sonra girilen veriler de kurtarılır |
| Yedeklilik | Keepalived (VRRP) | Arızalı sunucunun adresini diğeri kendiliğinden devralır |
| Güvenlik | OpenSSH, UFW, Fail2ban | Yalnızca anahtarla giriş ve en az açık port ilkesi uygulanır |
| İzleme | Prometheus, Grafana, Alertmanager | Metrik, görselleştirme ve alarm birlikte çalışır |
| Yedekleme | pg\_dump, systemd timer | Günlük kaydı tutulur, kaçırılan görev sonradan çalıştırılabilir |
| Kalite denetimi | GitHub Actions, ansible-lint, shellcheck, gitleaks | Hatalar ve sızan sırlar her gönderimde aranır |
| Kanıt kaydı | OpenSSH imzası | Ek yazılım gerektirmez, kayıt başka bir bilgisayarda doğrulanabilir |

## 5. Yerlilik ve Özgünlük

Projenin odağı, her yedeğin geri yüklenebildiğini kanıtlamak ve arıza sonrası toparlanma süresini ölçmektir. Böylece yedeğin var olduğu değil, işe yaradığı gösterilir.

### Geri yüklenebilirlik kanıtı

1. Yedek app-01 üzerinde alınır, SHA-256 özeti hesaplanır ve mon-01’e kopyalanır.
2. Yedek mon-01 üzerinde boş bir veritabanına yüklenir, tablo ve satır sayıları kaynakla karşılaştırılır.
3. Yedek özeti, test sonucu, geri yükleme süresi ve altyapı kodunun commit kimliği tek bir kanıt dosyasında toplanır.
4. Kanıt dosyası mon-01 üzerindeki anahtarla dijital olarak imzalanır. Yedeği alan sunucu bu anahtara erişemez.
5. Doğrulama betiği imzayı ve eldeki yedeğin özetini denetler.

### Gelecek çalışma: blokzincir kaydı

Kanıt dosyasının özetini Avalanche Fuji test ağına yazmak zaman kısıtı nedeniyle kapsam dışında bırakıldı. İleride imzalı dosya ile zincir kaydı koruma, ek iş yükü ve bağımlılık açısından karşılaştırılabilir.

Zincir kaydı, denetleyen kişinin sunucu yöneticisine güvenmek istemediği durumda anlam kazanır. Tek yöneticili bir ortamda imzalı dosyanın yeterli olması beklenir.

### Literatür taramasının sonucu

Yedeği düzenli olarak geri yükleyip sonucunu imzalama fikri yeni değildir. [SafeGrd](https://www.postgresql.org/about/news/safegrd-postgresql-backups-that-are-restored-and-checked-on-a-schedule-3414/), PostgreSQL yedeklerini zamanlanmış olarak geri yükler, satır sayılarını denetler ve [imzalı kayıt üretir](https://www.postgresql.org/message-id/179266138279.369661.14178242300796345811%40wrigleys.postgresql.org). Yedek özetini blokzincire yazmanın örnekleri ise [Acronis Notary](https://www.acronis.com/en/blog/posts/proving-backup-authenticity-acronis-notarytm-and-blockchain/) ve [US 12,306,722 B2](https://patentsgazette.uspto.gov/week20/OG/html/1534-3/US12306722-20250520.html) patentidir.

Bu nedenle proje yeni bir yöntem iddiasında bulunmaz. Katkısı, yöntemi küçük bir altyapının tamamıyla birlikte açık kaynaklı ve yeniden kurulabilir biçimde uygulaması, sonuçlarını arıza deneyleriyle ölçmesidir.

İmzalı kanıtın sınırı şudur: Kanıtın sonradan değiştirildiği anlaşılır, ancak ele geçirilmiş bir sunucunun baştan yanlış kanıt üretmesi engellenmez. Silinen bir yedek de geri getirilemez.

### Ölçülen arıza deneyleri

Üç arıza bilerek oluşturulur: sunucunun kapanması, diskin dolması ve yedeğin bozulması. Her deneyde arızayı fark etme ve hizmeti geri getirme süreleri ölçülerek raporlanır.

### Gelecek çalışma: yapay zekâ ile anomali tespiti

Prometheus metriklerinden normal davranışı öğrenen küçük bir model, aynı arıza deneylerinde sabit eşikli alarmlarla karşılaştırılabilir. Ölçülecek iki değer, arızayı fark etme süresi ve yanlış alarm sayısıdır.

Bu çalışma, modelin öğrenmesi için yeterli metrik birikmediğinden kapsam dışında bırakıldı.

### Destekleyici yönler

- **Türkçe dokümantasyon:** Kurulum ve tasarım kararları Türkçe açıklanır.
- **Lisans bağımsızlığı:** Çalışan sistem, ücretli bir yazılım lisansı gerektirmez.

## 6. İş Paketleri

v2.0 dokuz iş paketinden oluşur, v3.0 iki, v4.0 ve v5.0 birer paket daha ekler. İlk dört paket tamamlandığında tek başına kullanılabilen v1.0 sürümü yayımlanır.

| İş paketi | Yapılacak işler | Çıktı ve tamamlanma ölçütü | Durum |
| --- | --- | --- | --- |
| İP1 Altyapı ve ağ | Depo iskeleti, Vagrantfile, Netplan | `vagrant up` ile üç sunucu açılır ve birbirine erişir | Tamamlandı |
| İP2 Otomasyon ve güvenlik | Kullanıcı, SSH, UFW ve Fail2ban rolleri | Playbook ikinci çalıştırmada `changed=0` verir | Tamamlandı |
| İP3 DNS ve web | BIND9 bölgesi, yerel CA, Nginx | Örnek sayfa iç alan adıyla HTTPS üzerinden açılır | Tamamlandı |
| İP4 CI ve ilk sürüm | Lint denetimleri, gitleaks, README | CI yeşildir ve v1.0 etiketi yayımlanır | Tamamlandı |
| İP5 İzleme ve alarm | Exporter’lar, panolar, alarm kuralları | Kapatılan sunucu için alarm gelir | Tamamlandı |
| İP6 Yedekleme | pg\_dump betiği, timer, saklama süresi, geri yükleme testi | Yedek boş veritabanına otomatik yüklenir ve doğrulanır | Tamamlandı |
| İP7 Kanıt ve arıza testi | Literatür taraması, kanıt imzalama, doğrulama betiği, üç arıza deneyi | Değiştirilen yedek doğrulamada reddedilir, deney süreleri raporlanır | Tamamlandı |
| İP8 Yayın ve tanıtım | Temiz kurulum denemesi, lisans, v2.0 sürümü ve proje README’si | Temiz kurulum testi geçer, v2.0 etiketi yayımlanır | Tamamlandı |
| İP9 Raporlama | Proje günlüğü, test sonuçları, ekran görüntüleri | Rapor proje bitiminde eksiksizdir | Tamamlandı |
| İP10 Yedekli giriş sunucusu | İkinci edge sunucusu, Keepalived, geçiş deneyi | İkinci sunucu ortak IP’yi devralır, kesinti süresi ölçülür | Tamamlandı |
| İP11 Belirli bir ana dönüş | WAL arşivi, tam kopya, geri dönüş betiği, kurtarma deneyi | Veritabanı seçilen bir ana döndürülür, veri kaybı ölçülür | Tamamlandı |
| İP12 Kontrol paneli | Sunucuları açıp kapatan ve bağlanan yerel web sayfası | Riskli işlem öncesinde sorar, otomatik testler geçer | Tamamlandı |
| İP13 Panelden veri kurtarma | Yedek testi, silme anını bulma, geçmişe dönme ve tabloyu geri taşıma düğmeleri | Bilerek silinen tablo yalnızca panel kullanılarak eksiksiz geri gelir | Tamamlandı |

### Sürümler

v1.0 ilk dört paketi, v2.0 dokuz paketi kapsar. İP10 ve İP11 v3.0’a, İP12 v4.0’a, İP13 v5.0’a aittir. Yeni paketler tabloya satır eklenerek işlenir.

## 7. Test ve Başarı Ölçütleri

v2.0, aşağıdaki dokuz testin tamamı geçtiğinde başarılı sayılır. Dokuz testin tamamı geçti. Sıfırdan kurulum v1.0 kapsamında 11 dakika 35 saniye, v2.0 kapsamında yaklaşık 24 dakika sürdü.

v3.0 için dört sunucu silinip yeniden kuruldu. `vagrant up` yaklaşık 8 dakika, kurulumun tamamı 31-35 dakika sürdü. Bitiş anı kaydedilmediği için süre aralık olarak verildi. Üç sunucu için konan 30 dakikalık hedef, dört sunucuyla aşıldı. Kurulum elle müdahale gerektirmedi, ikinci çalıştırmada dört sunucuda da `changed=0` alındı.

| Test | Yöntem | Hedef | Sonuç |
| --- | --- | --- | --- |
| Sıfırdan kurulum | `vagrant destroy` sonrası yeniden kurulum | En fazla 30 dakika, elle müdahale yok | Geçti |
| Tekrarlanabilirlik | Playbook’u art arda iki kez çalıştırmak | İkincide `changed=0` | Geçti |
| SSH güvenliği | Parolayla giriş denemesi | Giriş reddedilir | Geçti |
| Açık port denetimi | Her sunucuya nmap taraması | Yalnızca planlanan portlar açık | Geçti |
| HTTPS ve HSTS | `curl -I` ile başlık denetimi | HSTS başlığı gelir, HTTP yönlendirilir | Geçti |
| Alarm süresi | app-01’i kapatmak | En fazla 5 dakikada alarm | Geçti |
| Geri yükleme | Yedeği boş veritabanına yüklemek | Tablo ve satır sayıları eşleşir | Geçti |
| Kurcalama tespiti | Yedek dosyasında bir baytı değiştirip doğrulamak | Doğrulama betiği yedeği reddeder | Geçti |
| Arıza deneyleri | Üç senaryonun her birini üç kez tekrarlamak | Fark etme ve geri getirme süreleri kaydedilir | Geçti |

### Arıza deneylerinin sonuçları

Üç arızanın üçü de her denemede iki buçuk dakikadan kısa sürede fark edildi. Her deney üç kez tekrarlandı, süreler saniyedir.

| Arıza | Fark etme, ortalama (aralık) | Toparlanma, ortalama (aralık) | Toparlanma ne zaman tamam sayıldı? |
| --- | --- | --- | --- |
| app-01’in aniden kapanması | 89 (87-91) | 56 (48-60) | Sunucu ve PostgreSQL yeniden yanıt verdiğinde |
| app-01 diskinin dolması | 134 (133-135) | 15 (15-15) | Yer açıldıktan sonra alarm kapandığında |
| Yedeğin bozulması | 14 (13-15) | 20 (19-21) | Yeni yedek geri yükleme testini geçtiğinde |

Toparlanma süresi, onarımın başladığı andan ölçüldü ve onarımı betik başlattı. Gerçek bir arızada kişinin tepki süresi buna eklenir.

Bozuk yedekte geri yükleme testi elle hemen başlatıldı. Günlük çalışmada bozulma, en geç bir sonraki günlük testte fark edilir. Disk deneyinde disk, yüzde 8 boş alan kalana kadar dolduruldu.

### Edge geçişinin sonuçları

Sanal IP’yi tutan sunucu aniden kapandığında hizmet ortalama 3 saniye kesildi. Her deney üç kez tekrarlandı, süreler saniyedir.

| Arıza | DNS kesintisi, ortalama (aralık) | HTTPS kesintisi, ortalama (aralık) |
| --- | --- | --- |
| Etkin sunucunun aniden kapanması | 3,0 (2,8-3,2) | 3,0 (2,8-3,4) |
| Etkin sunucuda yalnızca Nginx’in durması | 0,8 (0,8-0,8) | 3,7 (3,2-4,4) |

Nginx durduğunda HTTPS kesintisi daha uzundur, çünkü denetim iki saniyede bir çalışır ve arızayı üst üste iki başarısız sonuçtan sonra kabul eder. DNS bu sırada cevap vermeye devam eder, yalnızca adres taşınırken kesilir.

Kesinti, iki başarılı cevap arasındaki en uzun süredir. Sorgular 0,2 saniyede bir gönderilir, ölçüm bu hassasiyettedir.

### Silinen verinin kurtarılması

Bir tablo bilerek silindi, silme anı WAL’dan bulundu ve tablo canlı veritabanına geri taşındı. Üç denemenin hepsinde 10.000 satırın tamamı kurtarıldı.

| Ölçüm | Ortalama (aralık), saniye |
| --- | --- |
| Veritabanı sunucusu o an yok olsaydı kaybedilecek veri | 56 (46-73) |
| Silme kaydının izleme sunucusuna ulaşması | 45 (34-66) |
| Geçmişteki ana dönüş | 18 (15-21) |
| Silmeden tablonun canlıya dönmesine kadar toplam | 64 (51-88) |

Günlük yedekle bu kayıp 24 saate kadar çıkabilirdi. Toplam süre, silmenin hemen fark edildiği durumu gösterir, çünkü kurtarmayı betik başlatır. Gerçekte buna fark etme süresi eklenir.

WAL arşivinin gecikme alarmı da denendi. Arşivi çeken zamanlayıcı sessizce durduruldu, alarm 5 dakika 27 saniye sonra çaldı. Zamanlayıcı açıldıktan 18 saniye sonra alarm kapandı. Bu deneme bir kez yapıldı.

## 8. Maliyet ve Uygulanabilirlik

Yazılım maliyeti 0 TL’dir, çünkü bütün bileşenler ücretsiz kullanılabilir. Sanal makineler mevcut kişisel bilgisayarda çalışır.

| Kalem | İhtiyaç | Tahmini maliyet |
| --- | --- | --- |
| Bilgisayar | Mevcut Windows bilgisayar | 0 TL |
| Sanal makineler | Toplam 4,5 GB RAM (2 × 0,75 + 2 × 1,5) | 0 TL |
| Yazılım | Bölüm 4’teki araçlar | 0 TL |
| Kod barındırma ve CI | Herkese açık GitHub deposu | 0 TL |

Bilgisayarda 16 GB RAM vardır ve başlangıçtaki ölçümde 7,6 GB kullanılabilir durumdaydı. WSL2 ve Windows için pay bırakmak üzere sanal makineler v2.0’da toplam 4 GB ile sınırlandırıldı. İkinci edge eklenirken her edge’in belleği 0,75 GB’a düşürüldü.

## 9. Hedef Kitle ve Yaygınlaştırma

Birincil hedef kitle, sistem ve ağ yönetimini uygulayarak öğrenmek isteyen öğrencilerdir. Küçük ekipler de depoyu kendi test ortamları için başlangıç noktası olarak kullanabilir.

Proje açık kaynak lisansıyla GitHub’da yayımlanır. Ticari ürün hedefi yoktur.

## 10. Riskler ve B Planları

En yüksek öncelikli risk, gizli bilginin herkese açık depoya girmesidir.

| Risk | Olasılık | Etki | Önlem | B planı |
| --- | --- | --- | --- | --- |
| Parola veya anahtarın depoya girmesi | Orta | Yüksek | Ansible Vault, gitleaks | Anahtarı hemen iptal edip yenilemek, geçmişi temizlemek |
| Staj ve ders yoğunluğu | Yüksek | Orta | Küçük iş paketleri | v1.0 kapsamını koruyup İP5 ve İP6’yı ertelemek |
| RAM yetersizliği | Orta | Orta | Düşük bellekli sanal makineler | İzlemeyi app-01 üzerine taşıyıp iki sunucuyla çalışmak |
| VirtualBox ve WSL2’nin birlikte yavaş çalışması | Orta | Orta | Proje başında uyumluluk denemesi | Ansible’ı ayrı bir yönetim sanal makinesinden çalıştırmak |
| SSH ayarı sonrası erişimin kaybolması | Orta | Düşük | Yeniden başlatmadan önce `sshd -t` denetimi | VirtualBox konsolundan düzeltmek veya makineyi yeniden kurmak |

## 11. Proje Günlüğü

Her iş paketinde yapılan iş, karşılaşılan sorun ve kanıt olan commit numaraları aşağıdadır. Yeni iş paketleri aynı düzende sona eklenir.

### Hazırlık

**Yapılanlar:** Kapsam, mimari ve iş paketleri belirlendi. Git 2.50.1 ve WSL2 üzerinde Ubuntu 24.04 doğrulandı. VirtualBox 7.0.20 doğrulandı. Mevcut altı host-only ağ incelendi, 192.168.56.0/24 ile çakışma bulunmadı.

**Sorun ve çözüm:** 5 GB sanal makine belleği 7,6 GB boş RAM için fazlaydı, 4 GB’a düşürüldü. Vagrant kurulu değildi, winget ile 2.4.9 sürümü kuruldu.

### İP1 Altyapı ve ağ

**Yapılanlar:** Depo açıldı. edge-01 Vagrant ile kuruldu, 192.168.56.11 adresini aldı. Windows’tan edge-01’e ve edge-01’den internete ping kayıpsız. app-01 ve mon-01 eklendi, edge-01 yönetim ağından ikisine de kayıpsız erişti. Vagrant kutu sürümü 202510.26.0 olarak sabitlendi. 10.10.20.0/24 servis ağı eklendi: edge-01 diğer iki sunucuya kayıpsız erişti, Windows’tan app-01’in servis adresine erişim beklendiği gibi başarısız oldu (4 paketin 4’ü kayıp). WSL2’den edge-01’e ping kayıpsız, Ansible için ayrı yönetim makinesine şimdilik gerek yok.

**Sorun ve çözüm:** edge-01’den Windows’a ping yanıtsız. Olası neden Windows Güvenlik Duvarı. Ters yön çalıştığı ve gerekli olmadığı için kural değiştirilmedi.

**Kanıt:** İlk commit: 7c237ea. edge-01: cc88136. Üç sunucu: db5a772. Sürüm sabitleme: cce8953. Servis ağı: 5c7c6a9 Depo: [NazliUnay/homelab-infra](https://github.com/NazliUnay/homelab-infra)

### İP2 Otomasyon ve güvenlik

**Yapılanlar:** WSL2 üzerine Ansible 14.7.0 kuruldu. Ansible için ed25519 anahtarı üretildi ve açık anahtar Vagrant ile üç sunucuya dağıtıldı. Üçüne de anahtarla giriş doğrulandı. SSH sıkılaştırma rolü yazıldı, tekrar çalıştırmada changed=0 alındı. UFW rolü yazıldı: gelen trafik varsayılan olarak kapalı, SSH yalnızca 192.168.56.0/24 ve 10.0.2.0/24 ağlarından açık. edge-01’in servis ağından app-01’in 22 numaralı portuna erişimi önce başarılıydı, kuraldan sonra zaman aşımına uğradı. Fail2ban rolü üç sunucuya uygulandı, sshd koruması etkin. Üç rol birlikte tekrar çalıştırıldığında ok=8, changed=0. mon-01’e sekiz geçersiz giriş denendi, sekizi de sayıldı. Sınır aşılınca 192.168.56.1 bir saniyeden kısa sürede engellendi. Engel, muaf tutulan NAT ağı üzerinden bağlanılarak elle kaldırıldı. Yönetim ağından yapılan nmap taramasında her sunucuda 65.535 TCP portundan yalnızca 22 açık bulundu. Tarama, yeni servisler eklendikçe tekrarlanacak. Netplan dosyaları yalnızca root tarafından okunur hale getirildi. Dört rol birlikte tekrar çalıştırıldığında ok=10, changed=0.

**Sorun ve çözüm:** WSL2 proje klasörünü herkese yazılabilir gösteriyordu, Ansible bu durumda ansible.cfg dosyasını yok sayar. wsl.conf dosyasına metadata ve umask=022 eklenerek çözüldü. İlk playbook hatasız bitti, ancak parola denemesi girişin hâlâ açık olduğunu gösterdi. Neden: görev dosyası kaydedilmemişti ve rol boş çalışmıştı (ok=1). Dosya düzeltildi, üç sunucu da parolayı reddetti.

**Kanıt:** Ansible yapılandırması: 3e038ff. SSH: 34d0d91. UFW: 1ec26b4. Fail2ban: 1d3cd94. Netplan izinleri: c25a3f3

### İP3 DNS ve web

**Yapılanlar:** edge-01 üzerine BIND9 kuruldu. lab.internal adları doğru çözüldü, olmayan ad için NXDOMAIN döndü, bölge aktarımı (AXFR) reddedildi. Dış adlar şifreli yoldan çözüldü, imzalı yanıt doğrulandı (ad bayrağı), imzası bozuk dnssec-failed.org reddedildi. Yalnızca lab.internal adları için sınırlandırılmış yerel bir CA kuruldu ve Nginx sertifikası imzalandı. Özel anahtar Ansible Vault ile şifrelendi. app.lab.internal HTTP isteğini 301 ile HTTPS’e yönlendirdi, HTTPS yanıtı 200 ve HSTS başlığıyla geldi. Örnek sayfa tarayıcıda açıldı. Tekrarlanan nmap taramasında edge-01’de yalnızca planlanan 22, 53, 80 ve 443 numaralı TCP portları açık bulundu. Tüm roller tekrar çalıştırıldığında üç sunucuda da changed=0 alındı.

**Sorun ve çözüm:** Dış adlar SERVFAIL verdi, DNSSEC doğrulaması kapatılınca çözüldü. Kayıtlarda kök sunucu yanıtlarında imza olmadığı görüldü. DNS sunucusu bulunmayan 192.0.2.1 adresine yapılan sorguya yanıt gelmesi, 53 numaralı port trafiğine yolda müdahale edildiğini gösterdi. Aynı sorgu düz DNS ile 0, TLS üzerinden 1 imza getirdi. Çözüm: dış sorgular systemd-resolved üzerinden TLS ile gönderildi, DNSSEC doğrulaması BIND9’da açık bırakıldı. İlk uygulamada servis yeniden başlatılmadığı için eski ayarla kaldı. Zincir adım adım test edilerek bulundu, ansible.cfg dosyasına force\_handlers eklendi.

**Kanıt:** DNS: f12cfdd. Handler düzeltmesi: 0dbca82. HTTPS: e12cc77

### İP4 CI ve ilk sürüm

**Yapılanlar:** GitHub Actions ile CI kuruldu. Her gönderimde yamllint, ansible-lint ve playbook sözdizimi denetimi çalışıyor, gitleaks tüm commit geçmişini tarıyor. İlk çalışma başarılı. Üç sunucu silinip sıfırdan kuruldu. Toplam süre 11 dakika 35 saniye: sanal makineler 5 dakika 12 saniye, kalanı Ansible ve komutlar arası bekleme. Vagrant kutusu önceden indirilmişti. Sunucularda elle düzeltme yapılmadı. Ardından DNS, DNSSEC, HTTPS ve parola reddi testleri geçti, tekrar çalıştırmada changed=0 alındı.

**Sorun ve çözüm:** README’de önceki birleştirmeden kalan çakışma işaretleri, üç YAML dosyasında satır sonu hataları bulundu ve düzeltildi. Gerçek Vault parolası CI ortamına verilmedi.

**Kanıt:** README: 5a9cd34. Biçim: 39a70d8. CI: 054696a. SSH kimlik ayarı: c481ab0. v1.0 etiketi: 14ca84b

### İP5 İzleme ve alarm

**Yapılanlar:** Üç sunucuya node\_exporter, mon-01’e Docker Compose ile Prometheus, Alertmanager ve Grafana kuruldu. Pano grafana.lab.internal adresinden HTTPS ile açılıyor. app-01 aniden kapatıldı: izleme 21:30:41’de başladı, kesinti 21:31:03’te görüldü, alarm 21:32:09’da geldi. Kapatmadan alarma geçen süre en fazla 88 saniye.

**Sorun ve çözüm:** Sınır: tüm izleme mon-01 üzerinde çalışıyor, bu sunucu çökerse alarm üretilemez. Alarmlar şimdilik yalnızca panoda görünüyor, dışarıya bildirim gönderilmiyor.

**Kanıt:** İzleme: 1e7408e. README ve pano görüntüsü: b32dbcd

### İP6 Yedekleme

**Yapılanlar:** app-01 üzerine PostgreSQL ve 51.000 satırlık örnek veri kuruldu. Yedek, satır sayılarıyla aynı anlık görüntüden alınıyor. mon-01 yedeği salt okunur bir anahtarla kendisi çekiyor ve ağa kapalı, boş bir veritabanına yüklüyor. İlk testte 51.000 satırın tamamı 0,85 saniyede geri yüklendi ve satır sayıları eşleşti.

**Sorun ve çözüm:** Yedek dosyasında tek bir bayt bilerek bozuldu. Geri yükleme testi yedeği reddetti, panoda “HAYIR” göründü ve alarm çaldı. Sınır: geri yükleme süresi küçük örnek veriyle ölçüldü, büyük veritabanları için geçerli değildir.

**Kanıt:** Yedekleme: 4240619. README: bfd1e9e

### İP7 Kanıt ve arıza testi

**Yapılanlar:** Her geri yükleme testinin sonucu mon-01 üzerindeki anahtarla imzalanıyor. Doğrulama betiği ayrı bir bilgisayarda çalıştı: gerçek kayıt kabul edildi, satır sayısı 51000 yerine 99999 yapılan kayıt reddedildi. Literatür taraması tamamlandı. Üç arıza deneyi üçer kez tekrarlandı, sonuçlar Bölüm 7’ye eklendi.

**Sorun ve çözüm:** Tarama, aynı yaklaşımı kullanan SafeGrd ürününü ortaya çıkardı. Özgünlük iddiası buna göre düzeltildi.

**Kanıt:** İmzalı kanıt ve deney betiği: e91f36a. Sonuçlar: a6a8e81

### İP8 Yayın ve tanıtım

**Yapılanlar:** İzleme, yedekleme ve kanıt imzalama dahil bütün sistem silinip sıfırdan kuruldu. Toplam süre yaklaşık 24 dakika, hedef en fazla 30 dakikaydı. Ardından alınan yeni yedek geri yüklendi ve yeni sunucunun imzası doğrulandı. MIT lisansı ve CI’a shellcheck eklendi.

**Sorun ve çözüm:** Playbook, sanal makineler hazır olmadan başlatıldığı için iki sunucuya ulaşamadı. Aynı komut yeniden çalıştırılınca eksik işler tamamlandı. Bu deneme ve beklemeler toplam süreye dahildir.

**Kanıt:** Lisans: 65b2ea3. shellcheck: a2da9f4. v2.0 etiketi: 2fb564d

### İP9 Raporlama

**Yapılanlar:** Rapor gözden geçirildi ve Markdown olarak depoya eklendi. Yeni iş paketleri aynı tablolara satır eklenerek işlenecek.

**Sorun ve çözüm:** Mimari çizimi ilk plandaki web uygulamasını gösteriyordu. Çizim kurulan sisteme göre düzeltildi.

**Kanıt:** docs/rapor.md

### İP10 Yedekli giriş sunucusu

**Yapılanlar:** edge-01’in ikizi olan edge-02 kuruldu. İki sunucu Keepalived ile 192.168.56.10 adresini paylaşıyor. Denetim betiği DNS ve web cevabını iki saniyede bir sınıyor. Etkin sunucu öldürüldüğünde diğeri adresi devraldı, tarayıcı aynı adresten sayfayı almaya devam etti. Geri gelen sunucu adresi geri almadı, böylece ikinci bir kesinti olmadı. Grafana panosu iki edge üzerinden de ayrı ayrı açıldı.

**Sorun ve çözüm:** BIND9 ayarında edge-01’in adresleri sabit yazılıydı. edge-02’ye aynı dosya gitseydi kurulum hatasız biterdi, ama sunucu ağdan gelen sorgulara cevap vermezdi. Dosya, her sunucunun kendi adresini yazan bir şablona dönüştürüldü. İlk kurulumda iki Keepalived aynı anda yeniden yüklendi ve ikisi de kısa süre arızalı göründü. Playbook’a serial: 1 eklenerek sunucuların sırayla güncellenmesi sağlandı. Ölçüm betiğinin ilk hali, HTTPS’e hiç ulaşamadığında kesintiyi 0 ms yazıyordu. Betik artık geçerli cevap almadan ölçüm kaydetmiyor.

**Sınır:** İki edge birbirini göremez ama ikisi de çalışırsa adresi ikisi birden alabilir (split-brain). Bu durum denenmedi. Yedeklilik tek arızaya karşı korur: test sırasında iki edge birden kapatıldığında hizmet tamamen kesildi. Gerçek bir ortamda iki sunucu ayrı fiziksel makinelerde olmalıdır.

**Kanıt:** DNS şablonu: 15e36b7. edge-02: bbaa9e9. Keepalived: a8b04d7. Ölçümler: docs/experiments/failover.csv

### İP11 Belirli bir ana dönüş

**Yapılanlar:** app-01 her WAL dosyasını arşivliyor ve günde bir tam kopya alıyor. mon-01 arşivi dakikada bir çekiyor. Geri dönüş betiği veritabanını seçilen andaki haliyle canlının yanında açıyor. İlk denemede 50.500 satırlık sipariş tablosu silindi, günlük yedekte bulunmayan 500 yeni siparişle birlikte 5,2 saniyede geri geldi ve canlıya taşındı. Deney ayrı bir tabloyla üç kez otomatik tekrarlandı.

**Sorun ve çözüm:** Mevcut pg\_dump yedeğinin üzerine WAL oynatılamaz, çünkü WAL veritabanı dosyalarındaki değişiklikleri anlatır. Bu nedenle pg\_basebackup ile ayrı bir tam kopya eklendi. Veri değişmediğinde WAL üretilmediği için sakin bir arşiv bozuk olandan ayırt edilemiyordu. 30 saniyede bir yazılan küçük bir işaret ve gecikme alarmı eklendi. İlk denemede silme saati not edilmemişti. Saat WAL’dan bulundu ve bu yöntem pg-find-drops betiğine dönüştürüldü.

**Sınır:** Geri dönüş süresi, son tam kopyadan sonra biriken WAL ile uzar. pg-find-drops silinen dosyaların yolunu gösterir, tablo adını göstermez.

**Kanıt:** Arşivleme: f6fa21a. Geri dönüş: aa3e6ff. Silme anını bulma: 06b4140. Ölçümler: docs/experiments/recovery.csv

### v3.0 son kontrolü

**Yapılanlar:** Dört sunucu silinip yalnızca depodan yeniden kuruldu. DNS sanal IP üzerinden cevap verdi, sanal IP tek sunucuda görüldü, WAL arşivi kendiliğinden akmaya başladı. Yeni sistemde alınan 51.000 satırlık yedek 1,09 saniyede geri yüklendi, imzası doğrulandı.

**Kanıt:** Test edilen kod: b391cf5

### İP12 Kontrol paneli

**Yapılanlar:** Sunucuları tarayıcıdan açan, kapatan ve terminal bağlantısı kuran yerel bir panel yazıldı. Panel sunucu listesini Vagrantfile’dan okur, boş belleği ve sanal IP’ye cevap veren sunucuyu gösterir. Son çalışan edge kapatılmadan veya bellek yetmeden önce sorar. Bu kurallar, çalışma sırasında yaşanan iki olaydan çıktı: iki edge’in yanlışlıkla birlikte kapatılması ve dört sunucuya belleğin yetmemesi.

**Güvenlik:** Panel yalnızca yerel bilgisayarda dinler. Tanımlı işlemler dışında komut çalıştırmaz, başka alan adıyla gelen istekleri reddeder ve her işlemde oturum anahtarı ister.

**Sorun ve çözüm:** VirtualBox bir sunucuyu açarken birkaç saniye bekletiyor, panel bu sırada eski durumu gösteriyordu. İkinci kez basıldığında anlaşılmaz bir hata çıkıyordu. Yeni durum artık komut bitmeden gösteriliyor ve hata nedenini söylüyor.

**Kanıt:** 17 otomatik test. Kod: panel/

### İP13 Panelden veri kurtarma

**Yapılanlar:** İP11’deki kurtarma adımları panele taşındı. Panel silme anlarını listeler, seçilen andan öncesine döner, sonucu canlı veritabanıyla karşılaştırır ve yalnızca kaybolan tabloyu geri taşır. Gerçek sunucularda bir kez denendi: 10.000 satırlık deneme tablosu silindi, 11,8 saniyede silinmeden önceki ana dönüldü ve satırların hepsi canlıya geldi. Aynı oturumda 51.000 satırlık yedek 0,42 saniyede geri yüklendi.

**Güvenlik:** Panel yalnızca sunucuların bildirdiği silme anlarını ve tablo adlarını kabul eder. Canlıda var olan tablonun üzerine yazmaz. Kopya önce geçici bir dosyada tamamlanır, yarıda kalırsa canlıya hiç dokunulmaz.

**Sınır:** Silinen tabloya bağlı başka tabloların yabancı anahtarları silmeyle birlikte kalktıysa geri kurulmaz. Yalnızca silinen tablolar bulunur, tek tek silinen satırlar listelenmez.

**Kanıt:** 30 otomatik test. Kod: panel/recovery.py

## 12. Kaynaklar

1. TEKNOFEST, [Çevre ve Enerji Teknolojileri Yarışması Şartnamesi](https://cdn.teknofest.org/media/upload/userFormUpload/%C3%87EVRE_VE_ENERJ%C4%B0_TEKNOLOJ%C4%B0LER%C4%B0_YARI%C5%9EMA_%C5%9EARTNAMES%C4%B0__MMqXB.pdf), V1.1, 2024 yarışma dönemi. Rapor bölümleri bu şartnamedeki Proje Detay Raporu başlıklarından uyarlanmıştır.
2. Acronis, [Proving Backup Authenticity with Acronis Notary and Blockchain](https://www.acronis.com/en/blog/posts/proving-backup-authenticity-acronis-notarytm-and-blockchain/).
3. USPTO, [US 12,306,722 B2](https://patentsgazette.uspto.gov/week20/OG/html/1534-3/US12306722-20250520.html).
