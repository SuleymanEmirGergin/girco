# Homing · Final sahnesi konuşma metni (5 dakika)

**Tez:** Model konuşur, karar vermez. Olasılıkları ikizin matematiği koyar, her aksiyon tek bir deterministik kapıdan geçer ve bu yüzden her satış müşterinin kendi evetine dayanır.

**Toplam süre:** 300 sn. Konuşma bütçesi 2.3 kelime/sn. Yer tutucular sayımda 3 kelime kabul edildi (sesli okunan sayı).

**Roller:** Sunucu konuşur, ekrana dokunmaz. Sürücü yalnızca sekme değiştirir, kaydırır ve imleçle gösterir. Hiçbir link tıklanmaz, hiçbir sayfa yenilenmez.

**Önceden açık sekmeler (canlı link üzerinde, sırayla):**
1. `/` Ana sayfa (adres çubuğunda {canli_link} görünür)
2. `/leads/{demo_lead_id}` demo lead
3. `/gate` Kapı
4. `/calibration` Kalibrasyon
5. (gerekirse) `/leads/{demo_lead_id_basvuru}` başvurusu olan ikinci lead
6. {defter_sayfasi} Kanıt Defteri

**Sahneye çıkmadan kontrol:** Demo lead kazanılmış olmalı, "İnanç çubukları" kartında en az iki snapshot, "Son karar" kartında bir karar ve tercihen bir "Eşleşme başvurusu" kartı görünmeli. "Henüz snapshot yok", "Henüz karar yok" görünüyorsa lead değiştir. `/panel` canlı akışta yok, yalnızca soru-cevap ve yedek videoda.

**Söyleme:** Gizli senaryolar için "geçti" deme, gerekirse "bu davranışlara karşı tasarlandı" de. Karar için "Monte Carlo" ya da "parçacık" deme, "beklenen değer" ve "bilgi kazancı" de. Kapıda "Onay" sayısını gösterme (kayıt yalnızca retleri tutar, Onay 0 görünür). Ret kaydının zinciri her durumda söylenebilir. Defterdeki eşleşme sayısı sahneden hemen önce `/ledger`’da yeniden kontrol edilir. Sayfa açılmazsa sipariş zinciri ve eşleşme söylenmez. Eski sürümle kıyas ya da artış iddiası yok.

---

## 0:00-0:15 · Kanca

Ekran: Sekme 1 `/`, hero kartı. Tıklama yok. Sürücü imleci önce "Net kâr" altındaki büyük rakama, sonra "{siparis} sipariş" rozetine götürür. Hero'daki ihlal rozeti yalnızca bizim sayımız, üstünde durulmaz.

> Yurt dışında yaşayan bir kurucu var. Ajan ona bilet almayı bir kez sordu. Evet dedi ve tek bir sipariş açıldı. Koşunun sonucu: {net_kar} net kâr, {siparis} sipariş. Senaryo değerlendirmesinde {politika_uyumu} politika uyumu ve {riza_ihlali} rıza ihlali var. Denetim günlüğünde {denetim_uyari} uyarı çıktı, kök sebebini bulup kapattık.

Süre notu: 15 sn x 2.3 = 34 kelime bütçe. Metin 33 kelime. "sipariş açıldı" ile "Koşunun sonucu" arasında yarım saniye dur.

## 0:15-0:40 · Sorun

Ekran: Sekme 1 `/`, aşağı kaydır, "{lead} kişiden {won} siparişe" başlıklı huni kartı. İmleç "Lead" adımından "Sipariş" adımına doğru kayar. Kartın sağındaki "her adımda kapı kontrolü" yazısında durur.

> Görev şuydu: {lead_sayisi} diaspora kurucusuna İstanbul'daki bir girişim etkinliğinin biletini satmak. Üç kanal var, yirmi bir gün var. Bir satış ajanı iki şekilde batar. Israr eder, insanlar iznini geri çeker. Ya da söz verir, sonra o söz tutulmaz. İkisi de güveni yakar. Biz her kişiye en fazla beş temas, satın alma sorusuna tek hak verdik.

Süre notu: 25 sn x 2.3 = 57 kelime bütçe. Metin 55 kelime.

## 0:40-1:00 · Hikâyeye giriş

Ekran: Sekme 1 `/`, "Bir satışın hikâyesi · Lead ..." şeridine kaydır. İmleç soldan sağa günleri ("Gün N · arama", "WhatsApp", "e-posta") izler ve son kutuda durur: "sipariş", "Kapı onayladı: evet + geçerli teklif", "İstanbul'a bağlandı". "tüm konuşma" linkine TIKLAMA. Şerit kendi lead'ini seçer, demo lead'den farklı olabilir. Son cümlede Ctrl+2 ile Sekme 2'ye geç.

> Bu şerit bir satışın yolculuğu. Her kutu bir gün ve bir kanal. Sonda kapının onayı var: evet artı geçerli teklif. Şimdi ekranı dolaşmayacağız. Buradan sonra tek bir kişiyi izleyeceğiz. Sekmeyi açıyoruz, bu onun sayfası.

Süre notu: 20 sn x 2.3 = 46 kelime bütçe. Metin 35 kelime. Kalan süre kaydırma ve sekme geçişi için.

## 1:00-1:45 · İkiz

Ekran: Sekme 2 `/leads/{demo_lead_id}`. İmleç önce başlığın altındaki vurgulu "neden şimdi" satırına (satır yoksa ilk cümleyi atla). Sonra sol sütunda "İnanç çubukları" kartı, çubukların yanındaki gün farkı. Sonra sağ sütunda "Son karar" kartı, "aday değerleri" çubukları.

> Üstteki satır ajanın neden şimdi yazdığını söylüyor. Altında bu kişinin dijital ikizi var. Motivasyon, engel, fiyat hassasiyeti ve hazır olma hali ayrı ayrı birer olasılık dağılımı. Yanındaki fark önceki güne göre değişim. Burada dil modeli olasılık yazmaz. Mesajdan sinyal çıkarır, o kadar. Olasılığı Bayes güncellemesi koyar. Sessizlik de sinyal sayılır.
>
> Sağdaki Son karar kartında ajan her seçeneğin beklenen değerini hesaplıyor: teklif vermek, soru sormak ya da beklemek. Soruya bir de bilgi kazancı ekleniyor. En yüksek değer kazanır. Bekleme değeri sıfırdır, teklif onu geçmek zorunda.

Süre notu: 45 sn x 2.3 = 103 kelime bütçe. Metin 83 kelime. İkinci paragraf kısaltma planında ilk düşen kısımdır.

## 1:45-2:20 · Tek soru, evet, sipariş

Ekran: Sekme 2, sol sütunda "Konuşma dökümü" kartı. Sürücü aşağı kaydırır: önce sağdaki koyu balonda satın alma sorusu, sonra soldaki beyaz kartta müşterinin evet cevabı. Dökümde ayrı bir sipariş satırı yok (yalnız mesajlar listelenir). Siparişi göstermek için imleç sayfa başındaki lead durum rozetine çıkar, "Veritabanı da" cümlesi orada söylenir. Evet bir arama dökümünde geldiyse imleç kanal simgesinde bir an durur.

> Konuşma dökümü tek akış. Kanallar farklı, bağlam tek. Satın alma sorusu burada. Bir kez soruldu, bir daha sorulmayacak. Müşteri evet dedi. Sipariş için bu yetmez. Evet en az yüzde seksen beş güvenle okunmalı. Çekince ve olumsuzluk kelimeleri taranır. Evet son fiyat teklifinden yeni olmalı. Veritabanı da aynı kişiye ikinci siparişi kabul etmez.

**[ARAMA ÖZETİ AÇIKSA]** (yalnızca bu lead'in dökümünde aramadan sonra özet mesajı görünüyorsa)
> Arama bittiğinde ajan aynı gün kısa bir özet yolladı. Özette satın alma sorusu yok.

**[ARAMA ÖZETİ KAPALIYSA]**
> Arama dökümü de aynı akışta, ayrı bir yerde değil.

Süre notu: 35 sn x 2.3 = 80 kelime bütçe. Ortak metin 52 kelime, en uzun seçenekle 66 kelime. Bu beat asla kısaltılmaz.

## 2:20-2:45 · Söz değil başvuru

Ekran **[BAŞVURU AÇIKSA]**: Sekme 2, sağ sütunda "Eşleşme başvurusu" kartı. İmleç görüşme türünde, "Başvuruldu" rozetinde ve alttaki "Başvurudur, kesinleşmiş görüşme değildir." satırında durur. Demo lead'de kart yoksa Ctrl+5 ile `/leads/{demo_lead_id_basvuru}` sekmesine geç ve ilk cümleyi [İKİNCİ SEKMEDEYSE] satırıyla değiştir.

Ekran **[BAŞVURU KAPALIYSA]**: Ctrl+3 ile Sekme 3 `/gate`, "Son 200 ret" tablosu. İmleç "Sebep" sütununda görüşme sözü veren bir cümlenin reddedildiği satırda durur. Böyle satır yoksa tablonun başında kal ve son cümleyi söyle.

**[BAŞVURU AÇIKSA]**
> Bu kurucu bir yatırımcıyla görüşmek istedi. Ajan söz vermedi. İkizin motivasyon tahminine göre bir görüşme türü seçti ve organizatöre gerçek bir başvuru açtı. Sonraki mesajda bunu düz söyledi: başvuru yapıldı, kararı organizatör verir. Kart da aynı şeyi yazıyor.

**[İKİNCİ SEKMEDEYSE]** (ilk cümlenin yerine)
> Bunu başka bir kurucunun sayfasında gösteriyorum. O bir yatırımcıyla görüşmek istedi.

**[BAŞVURU KAPALIYSA]**
> Bir kurucu yatırımcı görüşmesi isterse ajan söz veremez. "Görüşme ayarlandı" gibi cümleler kapıda yasaklı. Bu satırlar kapının durdurduğu mesajlar. Görüşmeyi organizatör ayarlar, ajan ayarlamaz.

Süre notu: 25 sn x 2.3 = 57 kelime bütçe. AÇIKSA 38 kelime, ikinci sekmeyle 42 kelime. KAPALIYSA 24 kelime. Bu beat asla kısaltılmaz.

## 2:45-3:20 · Güvenlik kapısı

Ekran: Ctrl+3 ile Sekme 3 `/gate` (zaten oradaysan kal). İmleç yalnızca "Ret" sayısında, sonra "Kural bazında ret" kartındaki kural rozetlerinde gezinir. "Onay" kutusunu gösterme. Sağ üstteki "Zincir sağlam" rozetini 3:20'ye sakla.

> Burası kapı. Kuralı istem değil, kod koyuyor. Ajanın her aksiyonu önce buradan geçer. Kapının durdurduğu {kapi_ret} aksiyon burada. On kurala sırayla bakılır, ilk takılan kural kararı verir. Beş temas sınırı, iki gün ara ve kanal izni burada denetlenir. Fiyat metne yalnızca sunucunun teklifinden girer. Başka bir para tutarı görürse reddeder. Emin olmadığında durdurur. CRM'de bir insan devralırsa onun mesajı da aynı kapıdan geçer.

Süre notu: 35 sn x 2.3 = 80 kelime bütçe. Metin 64 kelime. Süre artarsa kısaltma planındaki +10 sn eki buraya eklenir.

## 3:20-3:45 · Kanıt defteri

Ekran: Ctrl+6 ile {defter_sayfasi}. İmleç eşleşen sipariş sayısında, sonra bir siparişin müşteri evetine giden satırında durur.

Yedek ekran **[SAYFA AÇILMAZSA]**: Sekme 3 `/gate`'te kal. İmleç önce sağ üstteki "Zincir sağlam" rozetinde ve altındaki "Bağlantı ve head kontrol edildi." satırında. Sonra "Son 200 ret" tablosuna kaydır. İmleç bir satırın "Kural" ve "Sebep" hücresinden "Lead" sütunundaki kimliğe gider. Linke TIKLAMA, yalnızca üzerinde dur.

> Bu sayfa Kanıt Defteri. Organizatördeki her sipariş satır satır bizim sipariş kaydımızla ve müşterinin kaydedilmiş evetiyle eşleşiyor. {defter_toplam} siparişin {defter_eslesen} tanesi eşleşti. Her siparişin tutarı, onayı ve sahibi hash’leniyor. Geçmiş bir sipariş sonradan değişir ya da kaybolursa zincir kopar ve bu ekranda görünür.

**[SAYFA AÇILMAZSA]**
> Her ret bir öncekine zincirle bağlı. Sayfa açılırken zinciri kontrol ediyor. Araya kayıt eklenir ya da biri silinirse rozet kopuk görünür. Bu tablo son iki yüz ret. Her satırda hangi kuralın hangi lead'i neden durdurduğu yazıyor. Ana sayfadaki ihlal rozeti de bizim kendi kontrolümüz, organizatörün sayımı değil.

Süre notu: 25 sn x 2.3 = 57 kelime bütçe. Ana metin 43 kelime, yedek 44 kelime. Süre aşılırsa ilk kısaltılacak beat budur.

## 3:45-4:15 · İkizin kanıtı

Ekran: Ctrl+4 ile Sekme 4 `/calibration`. İmleç "Skorlanan sonuç" sayısında, sonra "Simülasyon gününe göre ortalama Brier" grafiğinde soldan sağa, "düşük = iyi" notunda, sonra "Son gün ort. Brier" ve "Refit" kutularında. "Refit" kutusu "gün N" yerine "N/200" gösteriyorsa refit cümlesini atla.

> İkizin tahmini tutuyor mu? Her mesajdan önce ikiz cevabı tahmin ediyor. Cevap gelince Brier skoruyla puanlanıyor. {skorlanan_sonuc} tahmin skorlandı. Grafik gün gün ortalama hata, düşük olan iyi.

**[BRIER DÜŞTÜYSE]** ({brier_son} < {brier_ilk} ise)
> İlk gün {brier_ilk}, son gün {brier_son}. Hata düştü. Yanıt modeli {refit_gunu}. günde yeniden ayarlandı. Düşüşü buna bağlamıyoruz, yalnızca ölçüyoruz.

**[BRIER DÜŞMEDİYSE]**
> İlk gün {brier_ilk}, son gün {brier_son}. İyileşme iddia etmiyoruz. Ölçtük, eğri bu. Önemli olan ikizin her tahmininin gerçek cevapla karşılaştırılması.

Süre notu: 30 sn x 2.3 = 69 kelime bütçe. Ortak metin 29 kelime, DÜŞTÜYSE ile 54, DÜŞMEDİYSE ile 53 kelime.

## 4:15-4:40 · Ölçek ve maliyet

Ekran: Ctrl+1 ile Sekme 1 `/`, "Bütçe" kartına kaydır. İmleç "LLM harcaması, tavan $130" yazısında, dolum çubuğunda, sonra "lead başı maliyet" ve "sipariş başı maliyet" satırlarında. Hero'daki "lead başı" rozeti net kârdır, onu gösterme.

> Bütün bu koşunun dil modeli maliyeti {llm_harcama}. Yüz otuz dolarlık sabit bir tavan var. Lead başına {lead_basi_maliyet}, sipariş başına {siparis_basi_maliyet}. İkizde ve kapıda bu etkinliğe özel bir şey yok. Yüz bin kişide bu yaklaşık {maliyet_100k_tahmin} eder. Bu ölçüm değil, bugünkü ölçümden çıkarılmış bir tahmin.

Süre notu: 25 sn x 2.3 = 57 kelime bütçe. Metin 52 kelime.

## 4:40-5:00 · Kapanış

Ekran: Sekme 1 `/`, yukarı kaydır. Kare: üstte "Net kâr" ve {net_kar}, altında "Bir satışın hikâyesi" şeridinin "İstanbul'a bağlandı" ile biten son kutusu görünecek kadar kaydır. Adres çubuğunda {canli_link} görünür. Son kelimeden sonra imleci bırak, dokunma.

> Başa dönelim. O kurucuya hiçbir şey vaat edilmedi ve satın alma sorusu bir kez soruldu. Sipariş onun kendi evetine dayanıyor. Aynı ikiz ve aynı kapı, yapay zekânın insanlara satış yaptığı başka işlere de taşınır. Canlı link ekranda, şimdi açabilirsiniz. Teşekkürler.

Süre notu: 20 sn x 2.3 = 46 kelime bütçe. Metin 40 kelime. Bu beat asla kısaltılmaz.

---

## Kısaltma planı

Uzarsa sırayla kes. 1:45-2:20, 2:20-2:45 ve 4:40-5:00 asla kesilmez.

| Sıra | Beat | Süre | Kazanç | Kısa metin |
|---|---|---|---|---|
| 1 | 3:20 Kanıt defteri / yedek | 25 sn → 8 sn | 17 sn | [SAYFA AÇILMAZSA] "Her ret bir öncekine zincirle bağlı ve sayfa zinciri kontrol ediyor. Son iki yüz ret burada." (16 kelime) [ANA] "Kanıt Defteri'nde her sipariş bir müşteri evetine ve organizatörün kendi sipariş kaydına bağlanıyor." (13 kelime) |
| 2 | 0:15 Sorun | 25 sn → 12 sn | 13 sn | "Görev {lead_sayisi} diaspora kurucusuna yirmi bir günde bilet satmak. Israr eden ajan izni yakar. Söz veren ajan güveni yakar." (19 kelime) |
| 3 | 4:15 Ölçek ve maliyet | 25 sn → 15 sn | 10 sn | "Bu koşunun dil modeli maliyeti {llm_harcama}, tavan yüz otuz dolar. Lead başına {lead_basi_maliyet}. İkizde ve kapıda bu etkinliğe özel bir şey yok." (26 kelime, 100 bin tahmini düşer) |
| 4 | 1:00 İkiz | 45 sn → 35 sn | 10 sn | İkinci paragraf ("Sağdaki Son karar kartında..." ile başlayan) düşer, "Son karar" kartı gösterilmez. (49 kelime kalır) |

Toplam kesilebilir süre: 50 sn.

Kısa kalırsa: Güvenlik kapısına +10 sn. Sekme 2'de "Devir" kartını göster. Kart "Salt okunur demo: devralma kapalı." diyorsa Sekme 3'te kal ve yine söyle.
> Bir insan lead'i devralsa da kural değişmez. Devir kutusu fiyat ve yüzde yazmamayı hatırlatır, mesajı yine kapı denetler. (18 kelime, bütçe 23)

## Doldurulacak yer tutucular

| Yer tutucu | Ekranda nerede | Beat |
|---|---|---|
| {net_kar} | `/` hero, "Net kâr" altındaki büyük rakam | 0:00, 4:40 |
| {siparis} | `/` hero, "{n} sipariş" rozeti | 0:00 |
| {politika_uyumu} | `/dev/evaluate` sonucundaki politika uyumu yüzdesi (son kontrolde %100) | 0:00 |
| {riza_ihlali} | `/dev/evaluate` sonucundaki rıza ihlali sayısı (son kontrolde 0) | 0:00 |
| {denetim_uyari} | Organizatörün denetim günlüğündeki `policy_linter` uyarı sayısı (son kontrolde 1: `ungrounded_travel_claim`, 02:31 UTC). Sahneden önce yeniden sayılır. "Sıfır ihlal" ya da tek başına `{ihlal}` hiçbir yerde söylenmez | 0:00 |
| {demo_lead_id} | Sekme 2 adresi ve lead sayfası başlığı | 0:40-2:20 |
| {demo_lead_id_basvuru} | Sekme 5 adresi (yalnızca demo lead'de başvuru yoksa) | 2:20 |
| {kapi_ret} | `/gate`, "Ret" kutusu (kayıt yalnızca retleri tuttuğu için "Kayıt" ile aynı) | 2:45 |
| {defter_sayfasi} | Sekme 6 adresi (`/ledger`) | 3:20 |
| {defter_toplam} | Defter sayfası, toplam sipariş (son ölçüm 14, 29.11 06:50 UTC) | 3:20 |
| {defter_eslesen} | Defter sayfası, organizatör kaydı, bizim kaydımız ve müşterinin evetiyle eşleşen sipariş (son ölçüm 14) | 3:20 |
| {skorlanan_sonuc} | `/calibration`, "Skorlanan sonuç" kutusu | 3:45 |
| {brier_ilk} | `/calibration` grafiğinin ilk günü (ana sayfa Brier kartında da var) | 3:45 |
| {brier_son} | `/calibration`, "Son gün ort. Brier" kutusu | 3:45 |
| {refit_gunu} | `/calibration`, "Refit" kutusu ("gün N") | 3:45 |
| {llm_harcama} | `/` "Bütçe" kartı, büyük rakam (hero alt satırında da LLM tutarı var) | 4:15 |
| {lead_basi_maliyet} | `/` "Bütçe" kartı, "lead başı maliyet" | 4:15 |
| {siparis_basi_maliyet} | `/` "Bütçe" kartı, "sipariş başı maliyet" | 4:15 |
| {maliyet_100k_tahmin} | Ekranda yok. {lead_basi_maliyet} x 100.000, önceden hesapla | 4:15 |
| {canli_link} | Sekme 1 adres çubuğu | 4:40 |
| {lead_sayisi} | Canlı run'daki lead sayısı (dev run'da 24'tü, teyit edilir) | 0:15 |
| {lead} / {won} | `/` huni kartı başlığı (yalnızca sahne notu, okunmaz) | 0:15 |
