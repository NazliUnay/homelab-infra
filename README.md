# homelab-infra

Üç Linux sunucudan oluşan bir altyapıyı kodla kuran, izleyen ve yedekleyen
kişisel bir sistem ve ağ yönetimi projesi.

## Neden?

Elle kurulan sunucular zamanla birbirinden farklılaşır ve bozulduğunda aynı
şekilde geri kurulamaz. Hiç denenmemiş bir yedeğin çalışacağı da bilinemez.

Bu projenin hedefi, altyapıyı tek depodan yeniden kurulabilir hale getirmek ve
her yedeğin gerçekten geri yüklenebildiğini kanıtlamaktır.

## Planlanan mimari

| Sunucu  | IP            | Görev                                 |
| ------- | ------------- | ------------------------------------- |
| edge-01 | 192.168.56.11 | Nginx (TLS), BIND9                    |
| app-01  | 192.168.56.12 | Docker, örnek uygulama, PostgreSQL    |
| mon-01  | 192.168.56.13 | Prometheus, Grafana, geri yükleme testi |

## Yol haritası

- [x] Vagrant ile sanal makineler ve ağ
- [x] Ansible ile güvenlik ayarları
- [ ] DNS ve HTTPS
- [ ] CI ve v1.0
- [ ] İzleme ve alarmlar
- [ ] Yedekleme ve otomatik geri yükleme testi
- [ ] Arıza deneyleri

## Durum

Geliştirme aşamasında.
