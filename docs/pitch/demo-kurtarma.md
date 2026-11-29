# Demo Kurtarma Kılavuzu (5 dk canlı sahne)

Kural: Panik yok. Cümleyi söyle, 10 saniyede çöz, çözülmediyse bir sonraki adıma geç.

## Sitenin davranışı (kodda doğrulandı)

- Ana sayfa `/` her 10 sn kendini yeniler. Konuşurken rakamlar değişebilir.
- Panel sorgusu çalışırken `/panel` her 2 sn yenilenir. Sorgu bitince durur.
- 3D harita `/api/stage` yoklar. Hata olursa son veriyi gösterir, bekleme 5 sn'den 60 sn'ye uzar. Harita donarsa bu normaldir.
- Hata sayfası şunu yazar: "Veriye şu an ulaşılamadı." Altında **Yeniden dene** düğmesi var.
- `DEMO_READONLY=1` ise üst bantta "Demo · salt okunur" yazar. Her POST 405 döner, Panel'de fikir kutusu görünmez.

## 1. Demo öncesi kontrol listesi

**T-30 dk**
- [ ] {canli_link} sahne laptopunda açılıyor.
- [ ] Telefon hotspot'u hazır, laptop ona bir kez bağlanıp test edildi.
- [ ] Yedek video {yedek_video} laptopa indirildi (akış değil, yerel dosya).
- [ ] Ekran görüntüleri klasörü {ekran_goruntuleri} yerelde.
- [ ] İkinci cihazda (telefon/tablet) da yedek video var.

**T-10 dk**
- [ ] Sekmeler bu sırayla, her biri ayrı sekmede açık: `/`, `/leads/{demo_lead_id}`, (başvuru kartı bu lead'de yoksa) `/leads/{demo_lead_id_basvuru}`, `/gate`, varsa Kanıt Defteri {defter_url}, `/calibration`. `/panel` en sonda, yalnız soru-cevap için.
- [ ] Sahnede hiçbir sekme yenilenmez. Sayfalar her yüklemede veritabanına gider, ana sayfada 3D harita da var.
- [ ] Her sekme bir kez yüklendi, boş veya hatalı sekme yok.
- [ ] Ajan duraklatıldı ya da demo dondurma durumunda. Rakam cümlenin ortasında değişmemeli.
- [ ] Demo lead'inde inanç çubukları, "Son karar" ve (bayrak açıksa) "Eşleşme başvurusu" kartı dolu. "Henüz snapshot yok" ya da "Henüz karar yok" görünüyorsa lead değiştirilir.
- [ ] Panel'de önceden çalıştırılmış sonuç ekranda hazır, ekran görüntüsü de alındı.
- [ ] Yedek video oynatıcıda açık, duraklatılmış, ilk karede.

**T-1 dk**
- [ ] Tarayıcı yakınlaştırması %100-125, projektörde son sıra okuyabiliyor mu bak.
- [ ] Bildirimler kapalı (Rahatsız Etme). Şarj takılı, pil %50 üstü.
- [ ] Panel için hayali fikir metni panoda (kopyalı).
- [ ] İlk sekme `/` önde. Fare imleci görünür.

## 2. Arıza tablosu

| Belirti | Ne söylersin (tek sakin cümle) | 10 sn içinde ne yaparsın | Yedek |
|---|---|---|---|
| Site açılmıyor / 5xx / hata sayfası | "Canlı sunucu şu an yanıt vermiyor, aynı ekranı kayıttan gösteriyorum." | Bir kez **Yeniden dene** veya F5. | Olmadıysa ekran görüntülerine, sonra videoya geç. |
| İnternet yok | "Bağlantı koptu, kayda geçiyorum." | Telefon hotspot'a bağlan. | Olmazsa açık sekmelerde son yüklenen hâli göster, sonra video. |
| Bir sayfa yavaş veya boş | "Bu ekranın kaydı bende, oradan gösteriyorum." | Sonraki sekmeye geç, bekleme. | O sayfanın ekran görüntüsünü göster. |
| Harita (3D) donuk | Söyleme. Anlatıya devam et. | Hiçbir şey yapma. | Gerekirse sayfayı bir kez yenile. |
| Soru-cevapta Panel sorgusu yavaş veya LLM bütçesi doldu | "Bu sorguyu önceden çalıştırdım, sonucu gösteriyorum." | Önceden çalışmış sonuca in. | Sonuç ekran görüntüsü. Panel `failed` yazarsa hata metnini okuma. |
| Rakamlar senaryodan farklı | "Ekranda şu an şunu görüyorsunuz: ..." | Ekrandaki rakamı oku. | Senaryodaki rakamı asla söyleme. |
| Kanıt Defteri yok / yüklenmiyor | Söyleme. Senaryodaki `[DEFTER YOKSA]` satırını oku. | `/gate`'te kal, son 200 ret listesini kaydır. | Kanıt Defteri'ne hiç değinme. |
| Eşleşme başvurusu kartı görünmüyor | "Bu müşterinin başvurusunu diğer sekmede gösteriyorum." | `/leads/{demo_lead_id_basvuru}` sekmesine geç. | Bayrak kapalıysa senaryodaki `[BAŞVURU KAPALIYSA]` satırı: kapının reddettiği görüşme sözleri `/gate`'te. |
| Projektör / çözünürlük sorunu | "Ekranı bir saniye ayarlıyorum." | Ctrl + artı/eksi ile yakınlaştır. Ekran yansıtmayı yeniden seç (Win + P). | Çalışmazsa videoyu tam ekran oynat. |
| Laptop kapandı | "Kayıt üzerinden devam ediyorum." | İkinci cihazı al, videoyu o anki bölümün zamanından aç (aşağıdaki tablo). | Sürücü anlatır, cihaz sadece oynatır. |
| Süre yetmiyor | Yok. Sessizce atla. | Aşağıdaki kurala bak. | |

**Süre kuralı: ortadan at, kapanışı asla.** Kısaltma sırası `pitch.md` ile aynı: önce Kanıt Defteri bölümü tek cümleye iner, sonra Sorun, sonra Ölçek, sonra ikizdeki karar skorları. Evet ve sipariş, başvuru ve kapanış hiç atlanmaz. Kapanış cümlesi her koşulda söylenir.

## 3. Videoya geçiş

**Geçiş cümlesi (aynen):** "Canlı bağlantı şu an bizi yarı yolda bıraktı. Aynı akışı kayıttan gösteriyorum, kayıt demo dondurmasından sonra alındı."

Sürücü videoyu başlatır. Sunucu, o anda videoda hangi bölümdeyse oradan devam eder.

| Pitch bölümü | Videoda zaman |
|---|---|
| Kanca ve Sorun, Ana sayfa `/` | {video_ts_giris} |
| Tek müşterinin hikâyesi `/leads/{demo_lead_id}` | {video_ts_lead} |
| Güvenlik Kapısı `/gate` | {video_ts_kapi} |
| Kalibrasyon `/calibration` | {video_ts_kalibrasyon} |
| Kanıt Defteri (varsa) | {video_ts_defter} |
| Panel `/panel` (canlıda yok, soru-cevap için) | {video_ts_panel} |
| Kapanış | {video_ts_son_bolum} |

**Canlıya dönüş:** Video durdurulur, canlı sekme yenilenir. Sayfa açılıyorsa: "Canlı sistem geri geldi." ve kaldığın bölümden devam et. Açılmıyorsa videoyla bitir. İkinci kez geçiş denemesi yok.

## 4. Rol dağılımı

- **Sunucu (konuşan):** Yalnızca anlatır. Elini klavyeye koymaz. Ekrandaki rakamı okur.
- **Sürücü (tıklayan):** Sekmeleri değiştirir, videoyu başlatır, ekran görüntüsü açar. Sunucuya rakam söylemez.

**El işaretleri**
- Düz avuç aşağı: dur, bekle.
- Bir parmak: sonraki sekme.
- İki parmak: ekran görüntüsüne geç.
- Yumruk: videoya geç.
- Başparmak yukarı: tamam, devam.
- Saati göster: süre az, ortadan atla.

## 5. Sert kurallar

1. **Ekranda olmayan rakamı asla söyleme.** Senaryodaki rakam yerine ekrandakini oku. Emin değilsen rakamı atla.
2. **Garanti verme.** "Kesin", "garanti", "%100" yok. Eşleşme için: "Başvurudur, kesinleşmiş görüşme değildir."
3. **Sahnede yazma veya ajan eylemi yok.** Devral, mesaj gönder, ajanı başlat/durdur: dokunma.
4. **Tek istisna Panel sorgusu.** Kodda doğrulandı: Panel gönderimi veritabanına `panel_queries` satırı yazar (`status='new'`), arka plandaki panel işçisi bunu alır ve LLM harcaması yapar. Hiçbir müşteriye mesaj gitmez, hiçbir müşteri kaydı değişmez. Yani salt okunur değil, yalnızca "güvenli yazma". Panel 5 dakikalık akışta yok. Soru-cevapta sorulursa varsayılan olarak **önceden çalıştırılmış sonucu göster.** Canlı sorgu ancak sürücü hazırsa ve süre varsa.
5. `DEMO_READONLY=1` canlı linkte açıksa Panel'de fikir kutusu zaten yoktur ve gönderim reddedilir (405). Bu bir arıza değil: önceden çalışmış sonuca in.
6. Tüm sahne boyunca: özür döngüsüne girme. Tek cümle, geç.

---
**Kullanılan yer tutucular:** {canli_link}, {demo_lead_id}, {demo_lead_id_basvuru}, {defter_url}, {yedek_video}, {ekran_goruntuleri}, {video_ts_giris}, {video_ts_lead}, {video_ts_kapi}, {video_ts_kalibrasyon}, {video_ts_panel}, {video_ts_defter}, {video_ts_son_bolum}
