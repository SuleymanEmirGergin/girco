# Homing arayüz tasarımı ve kalan iş planı

Tarih: 28.11.2026, 20:20. Bu belge CRM/Panel arayüzünün yeni tasarımını ve teslime kadar kalan bütün işin dalga planını tanımlar. Kaynak taslaklar: `docs/design/home-mockup.html` (ana ekran) ve `docs/design/diaspora-3d.html` (B stili).

## 1. Amaç

Jüri ve seyirci ekranı açtığında ilk saniyede üç şeyi görmeli: ne kadar kazandık, ajan şu an ne düşünüyor, diaspora İstanbul'a nasıl bağlanıyor. Takım arkadaşı aynı arayüzden lead devralabilmeli. Tasarım "sonuç önce" (yatırımcı gibi düşünen jüri), sakin finans düzeni, Apple tipografisi.

**Canlı link:** Arayüz mevcut Coolify sunucusuna dağıtılır, jüri canlı linkten açar (yarışma şartı değil, artı puan için). Jüri adresi parolasız ve salt okunur; operasyon adresi parolalı.

**Minyatür şehir stili:** 3. referans görseldeki izometrik minyatür şehir dili iki yoldan girer. Hemen: bizim paletimizde Wiro illüstrasyonları (ana ekranda İstanbul dioraması, boş durumlar, satış hikâyesinin son durağı, Panel başlığı). 02:00 sonrası ve kesilebilir: sahnede şehre tıklayınca açılan 3B minyatür şehir, eski kule fikri burada döner. Ana harita iletişim odaklı kalır.

**Jüri:** Ajan ürünü kuran YC kurucuları (kurumsal yazılımı ajanlara kullandıran bir S26 şirketi, düzenlemeye tabi sektörlere sesli ajan kuran bir S25 şirketi) ve bir Manus Fellow. Öne çıkacaklar: canlı çalışan ürün ve gerçek sayılar, kapının neden güvenilir olduğu (hash zinciri, opt-out, onaysız sipariş yok), insana devir, sesli kanal.

**Başarı:** Sunumda canlı veriyle çalışan, tek ekranda wow etkisi veren, takılmayan bir arayüz. Canlı çalıştırmanın (02:00'ye kadar) hiçbir adımını yavaşlatmaması.

**Anti-hedef:** Arayüz işi yüzünden canlı geçişin (T15) gecikmesi. Arayüzün agent'ın kurallarını (opt-out, onaysız sipariş) aşan bir yol açması. Gerçek kişi görseli.

## 2. Kararlar (kullanıcı)

- Yön: sonuç odaklı, sol "sakin finans" düzeni.
- Vurgu rengi `#FFE45C`; zemin `#F5F5F2`, mürekkep `#0B0B0C`, gece sahnesi `#0B0B0C`. Sitenin her yerinde aynı.
- Apple tasarım dili bütün sitede: `-apple-system, "SF Pro Text", "SF Pro Display", Inter` yığını (SF gömülmez, lisans), mono `ui-monospace, "SF Mono", "JetBrains Mono"`. HIG harf aralığı tablosu: 13px −0.08, 14px −0.15, 17px −0.43, 20px −0.45, 24px +0.07, ≥80px 0. İnce font ağırlığı yok.
- Diaspora sahnesi: **B stili (Şehir sütunları)**, sütun tipi **cam tüp** (hedefe doğru dolan). Işık ve sarmal denemeleri ürüne girmez.
- **Sahnenin odağı iletişim, binalar değil.** Her şehirden İstanbul'a sürekli bir kanal çizgisi ve üstünde akan trafik noktaları. Ajanın giden mesajı İstanbul'dan lead'e soluk beyaz iz, cevap geri dönen sıcak beyaz iz, satış kuyruklu parlak sarı yay olarak İstanbul'a düşer ve şehrin kanalını bir an sarıya boyar, İstanbul'da tek halka. Cam tüpler hacimli ve **her şehirde farklı boyda** kalır (boy = hedef, kalınlık = kurucu havuzu), haritaya derinlik verir; ama rengi sıcak gri, ana nesne değil. Satışta kısa bir an sarı parlar. Referans değerler `docs/design/diaspora-3d.html` B bölümünde (U .017, r .026 × `0.8 + √(kurucu/120)·0.7`, cam opaklığı .1, dudak .3, dolgu `#8C8672` .8).
- **Güncelleme (28.11, 23:5x):** Sahne gece kalır (açık temalı sitede tek koyu vitrin bölümü). Cam tüplerin yerine her şehirde izometrik minyatür bina kümesi gelir (4–10 bina, boy = potansiyel, koyu sıcak gri gövde, hedefe ulaşma oranı kadar sıcak gri pencere yanar, satışta pencere ve çatılar kısa bir an sarı). Açık "oyuncak dünya" denemesi (`docs/design/toy-world.html`) ana sahne için elendi: sarı açık zeminde sinyal olarak okunmuyor, altıgen doku odağı iletişimden alıyor. Bu açık stil şehre tıklayınca açılan diorama ve illüstrasyonlarda kullanılır.
- B sahnesi tam etkileşimli: sürükle döndür, tekerlekle imlece yakınlaş, sağ tık kaydır, şehre gel (bilgi kartı), tıkla odaklan, çift tık / ⟲ başa dön, +/− düğmeleri.
- Avatarlar: Wiro ile üretilmiş, açıkça illüstrasyon, gerçek kişi değil (`docs/design/avatars/a1..a5.png`).
- İkon seti sitenin tamamı için önceden kararlaştırıldı: Tabler Icons outline (24px ızgara, 2px çizgi), WhatsApp için Simple Icons logosu yeşil zeminde. 55 ikon, her birinin nerede kullanılacağı `docs/design/icons.html`'de; bileşen `web/components/ui/Icon.tsx` (`Icon`, `WhatsAppMark`, yollar gömülü, ikon bağımlılığı yok). Bu setin dışında ikon ve emoji kullanılmaz; yeni ihtiyaç önce sete eklenir.
- Oyunlaştırma jüriye yönelik: temiz seri (0 ihlal), "hayır"a saygı sayacı, seviye (tahmin isabeti), 10 siparişte bir kilometre taşı. XP satıştan değil kalibrasyondan.

## 3. Sayfalar

| Sayfa | İçerik | Veri |
|---|---|---|
| Genel bakış `/` | Net kâr kahramanı + 21 günlük histogram (bugün dolan çubuk), Brier kartı, ajan konsolu (paralel gelecekler yelpazesi, Sor/Teklif/Bekle skorları, akış), Diaspora → İstanbul B sahnesi, huni, "Şimdi bir insan konuşsun" devir listesi, Kapı ve Bütçe kartları, bir satışın hikâyesi | `getMetrics`, yeni günlük seriler, son kararlar, şehir/bölge özetleri |
| Lead listesi `/leads` | Filtreler, durum çipleri, p(yes), avatar/baş harf | `getLeads` |
| Lead detay `/leads/[id]` | İnanç çubukları, karar skorları, kanal ikonlu konuşma dökümü, devral/bırak, insan mesajı | `getLead` + mevcut aksiyonlar |
| Kapı `/gate` | Reddedilen aksiyonlar, kural bazında sayılar, zincir doğrulama | `getGate` |
| Kalibrasyon `/calibration` | Brier serisi, yeniden eğitim işaretleri, sonuç dağılımı | `getBrierSeries`, `getOutcomeDist` |
| Panel `/panel` | Fikir gir, segment yüzdeleri, itirazlar, aranacak 3 kişi | `getPanelQueries` + aksiyon |

Bütün sayfalar aynı kabuğu kullanır: logo, hap şeklinde gezinme, "Canlı · gün N/21" hapı.

## 4. Diaspora sahnesi (B) teknik notlar

- `three` npm paketi, istemci bileşeni, `OrbitControls` (zoomToCursor, zemin düzleminde kaydırma, kutup açısı sınırı).
- Veri: sunucu rotası şehir başına {kurucu, bilet, hedef}, son siparişleri ve son giden/gelen mesajları verir; bileşen 5 sn'de bir çeker. Yeni sipariş → şehirden İstanbul'a sarı yay, varınca tüp dolar. Yeni giden mesaj → İstanbul'dan şehre beyaz iz; yeni gelen mesaj → şehirden İstanbul'a iz. Bir poll'da çok olay gelirse 5 sn'ye yayılarak oynatılır, iz sayısı tavanlı.
- **Şehir bilgisi:** sahte sandbox personalarında şehir alanı yok, canlı şema bilinmiyor. `cityOf(persona)` adaptörü: `persona.city` / `location` varsa onu kullanır, yoksa bölgeden belirlenimci (lead_id hash'i) temsili şehir atar ve lig başlığı "bölge" olur. Canlı doküman gelince T15'te tek bu fonksiyon değişir.
- Hedef = şehrin kurucu sayısının %30'u (gösterim amaçlı, bilgi kartında yazar).
- Performans: kara noktaları tek `Points`, sürekli çizim yalnız sahne görünürken (IntersectionObserver), `prefers-reduced-motion` desteği.
- Bilinen kusur: varsayılan açıda İstanbul etiketi şehir ligi panelinin altında kalıyor; panel küçültülür veya kamera kaydırılır.

## 5. Kesilebilir ekler (sırayla ilk kesilenler)

1. Ses (satışta hafif çan).
2. Sahne modu (projeksiyon için tam ekran).
3. "21 günü 30 saniyede izle" tekrar oynatma kaydırıcısı.
4. Lead başına avatar havuzu.

## 6. Yaklaşımlar

| Yaklaşım | Artı | Eksi | Karar |
|---|---|---|---|
| Mevcut Next.js sayfalarını tasarım sistemiyle yeniden giydirmek | Veri katmanı ve aksiyonlar hazır, en az risk | Ana ekran ve 3B sahne yeni yazılır | **Seçildi** |
| Taslak HTML'leri statik sayfa olarak koymak | En hızlı | Canlı veri yok, devir çalışmaz | Elendi |
| Ayrı bir sunum uygulaması | Sahne özgür | İki arayüz, bakım ikiye katlanır | Elendi |

## 7. Builder'a bırakılanlar

Bileşen sınırları, sorgu ayrıntıları, animasyon süreleri (taslaklardaki değerler başlangıçtır), boş/yükleniyor durumları, mobil kırılımlar (masaüstü öncelikli, 1280px ve üstü).
