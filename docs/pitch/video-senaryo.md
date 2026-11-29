# Homing yedek video: senaryo

## 1. Özet
Hedef süre 2:30 (üst sınır 3:00). Amaç: canlı demo sahnede çökerse yedek, sonra paylaşılabilir film. Hikâye sırası pitch ile aynı (tek lead), ek olarak Panel var çünkü canlı akış Panel'i atlıyor. Anlatıcı ElevenLabs "Sarah" (Wiro), her bölüm tek çekim.

| # | Bölüm | Başlangıç | Süre |
|---|---|---|---|
| 0 | İçindekiler | 0:00 | 8 sn |
| 1 | Bir evet, bir sipariş | 0:08 | 14 sn |
| 2 | İkiz kurucuyu tanıyor | 0:22 | 22 sn |
| 3 | Tek soru, tek evet | 0:44 | 18 sn |
| 4 | Söz değil, başvuru | 1:02 | 14 sn |
| 5 | Karar veren kod | 1:16 | 20 sn |
| 6 | Tahmin ölçülüyor | 1:36 | 14 sn |
| 7 | Panel: fikir, insan | 1:50 | 26 sn |
| 8 | Maliyet ve kapanış | 2:16 | 14 sn |

## 2. Kapsama tablosu
| Rota | Durum | Neden |
|---|---|---|
| `/` | kısmi | Hero, SaleStory, BudgetCard var. Funnel, AgentConsole, histogram, HandoffList, 3D sahne yok (süre) |
| `/leads` | kısmi | Sadece 2 sn: "tüm lead'ler →" ile girilir, filtre çubuğu görünür |
| `/leads/[id]` | kısmi | Konuşma, inanç çubukları, Son karar, Eşleşme başvurusu var. Devir (devral/bırak) ve Devir brifingi yok |
| `/gate` | tam | Kayıt / Onay / Ret, kurala göre retler, son retler |
| `/calibration` | tam | Brier eğrisi, refit günü, tahmin vs gerçek |
| `/panel` | tam | Fikir, rapor, aranacak 3 kişi (canlı akışta olmayan bölüm) |
| `/api/stage` | yok | JSON besleme rotası, kendi ekranı yok, 3D sahneyi besler |

## 3. Çekim listesi
Geçişler: bir sonraki nesneye itme (push-into). Bölüm başlıkları kelime kelime kinetik yazı. Sayılar sayaçla artar. Küçük yazıda telefon için yakınlaştırma.

**0 İçindekiler (0:00-0:08)**
| # | Zaman | Sayfa | Kayıt | Ekran yazısı | Anlatım | Geçiş |
|---|---|---|---|---|---|---|
| 1 | 0:00-0:08 | Marka kartı | Bölüm listesi satır satır girer | Tabloyla aynı 8 başlık ve süreler, tek satır | "Bir kurucunun hikâyesi üzerinden Homing'in nasıl sattığını sekiz adımda gösteriyoruz." (11) | Hero'ya itme |

**1 Bir evet, bir sipariş (0:08-0:22)**
| # | Zaman | Sayfa | Kayıt | Ekran yazısı | Anlatım | Geçiş |
|---|---|---|---|---|---|---|
| 2 | 0:08-0:15 | `/` | İmleç yok, hero yavaş itilir | Bölüm başlığı | "Yurtdışındaki bir kurucuya biletini tam bir kez sorduk. Evet dedi ve tek bir sipariş oluştu." (16) | Rakamlara yakınlaş |
| 3 | 0:15-0:22 | `/` | Hero rakamlarına zoom | Sayaçlar: {net_kar}, {siparis}, {politika_uyumu} | "Toplamda {siparis} sipariş, {net_kar} net kâr ve senaryo değerlendirmesinde {politika_uyumu} politika uyumu." (13) | "tüm lead'ler →" bağlantısına itme |

**2 İkiz kurucuyu tanıyor (0:22-0:44)**
| # | Zaman | Sayfa | Kayıt | Ekran yazısı | Anlatım | Geçiş |
|---|---|---|---|---|---|---|
| 4 | 0:22-0:30 | `/leads` sonra `/leads/{demo_lead_id}` | İmleç bağlantıya, 2 sn filtre çubuğu, lead satırına tık. Sayfa üstü, "Neden şimdi" satırına zoom | "Neden şimdi" | "Bu kurucunun sayfası. Üstte neden şimdi yazdığımız, altta kanal fark etmeden tek akışta konuşmanın tamamı durur." (18) | İnanç çubuklarına itme |
| 5 | 0:30-0:38 | `/leads/{demo_lead_id}` | İmleç çubuklarda gezer, gün farkı oklarına zoom | Önceki güne göre fark | "İkiz her cevaptan sonra inançlarını günceller. Çubuklar güncel olasılığı, oklar dünle farkı gösterir. Olasılığı dil modeli yazmaz, Bayes güncellemesi hesaplar." (21) | Son karara itme |
| 6 | 0:38-0:44 | aynı | "Son karar" kutusuna zoom | Sorma, teklif, bekleme skorları | "Son karar kutusunda sorma, teklif ve bekleme skorları yan yana durur. En yüksek olanla ilerlenir." (15) | Konuşmaya itme |

**3 Tek soru, tek evet (0:44-1:02)**
| # | Zaman | Sayfa | Kayıt | Ekran yazısı | Anlatım | Geçiş |
|---|---|---|---|---|---|---|
| 7 | 0:44-0:52 | aynı, konuşma | Kaydır, alış sorusu mesajı vurgulanır | "Bir kez soruldu" | "Satın alma sorusu bir kurucuya yalnızca bir kez sorulur. Konuşma dökümünde sorunun yerini ve kanalını görürsünüz." (17) | Evet mesajına itme |
| 8 | 0:52-1:02 | aynı | Evet mesajı, ardından sayfa başındaki lead durum rozeti (dökümde sipariş satırı yok) | "Evet" ve "1 sipariş" etiketi | "Müşteri açıkça evet diyor. Sipariş ancak bu evet güvenle okunduysa ve teklifinden yeniyse oluşur. Aynı müşteriye ikinci siparişi veritabanı kabul etmez." (21) | Kartta aşağı itme |

**4 Söz değil, başvuru (1:02-1:16)**
| # | Zaman | Sayfa | Kayıt | Ekran yazısı | Anlatım | Geçiş |
|---|---|---|---|---|---|---|
| 9 | 1:02-1:09 | `/leads/{demo_lead_id_basvuru}` | "Eşleşme başvurusu" kartına scroll | Kart başlığı | "Kurucu yatırımcı görüşmesi isteyince ajan söz vermez. Organizatöre gerçek bir başvuru açar." (13) | Sabit cümleye zoom |
| 10 | 1:09-1:16 | aynı | "Başvurudur, kesinleşmiş görüşme değildir." satırına zoom | Aynı cümle büyük | "Kartta sabit bir cümle var. Başvuru yapıldı, kararı organizatör verir." (10) | `/gate` itme |

**5 Karar veren kod (1:16-1:36)**
| # | Zaman | Sayfa | Kayıt | Ekran yazısı | Anlatım | Geçiş |
|---|---|---|---|---|---|---|
| 11 | 1:16-1:26 | `/gate` | "Ret" kutusuna ve "Zincir sağlam" hapına zoom (Onay kutusu kadraja girmez, log yalnız retleri tutar) | Ret {kapi_ret} sayaç | "Mesajı yazan model, göndermeye karar vermez. Her mesaj önce tek bir kod kapısından geçer." (15) | Retlere itme |
| 12 | 1:26-1:36 | `/gate` | "Kural bazında ret" ve "Son 200 ret" listesinde kaydır | Kural adı vurgusu | "Retler kurala göre ayrılır, her ret bir öncekine zincirlenir. Bir insan devralsa bile aynı kapıdan geçer." (16) | `/calibration` itme |

**6 Tahmin ölçülüyor (1:36-1:50)**
| # | Zaman | Sayfa | Kayıt | Ekran yazısı | Anlatım | Geçiş |
|---|---|---|---|---|---|---|
| 13 | 1:36-1:44 | `/calibration` | Brier eğrisine zoom, refit gününe imleç | {brier_ilk} sonra {brier_son}, "Düşük = iyi" | A (yalnız {brier_son} < {brier_ilk} ise): "İkiz her mesajdan önce tahmin eder, gerçek cevapla puanlanır. Brier skoru {brier_ilk} değerinden {brier_son} değerine indi." (19) / B: "İkiz her mesajdan önce tahmin eder, gerçek cevapla puanlanır. İşte günlük hata eğrisi." (14) | Dağılıma itme |
| 14 | 1:44-1:50 | aynı | "tahmin vs gerçek" grafiğine zoom | Tahmin ve gerçek yan yana | "Tahmin edilen ve gerçekleşen cevap dağılımı yan yana." (8) | `/panel` itme |

**7 Panel: fikir, insan (1:50-2:16)**
| # | Zaman | Sayfa | Kayıt | Ekran yazısı | Anlatım | Geçiş |
|---|---|---|---|---|---|---|
| 15 | 1:50-1:58 | `/panel` | "Fikir" kutusuna tık, yazı kayıtta yazılır | Başlık altı: "Yüzdeler 1.000 ikizin cevap modelinden hesaplanır" | "Panel, bir fikri 1.000 ikize sorar. Fikri yazıyorsunuz, Panele sor'a basıyorsunuz." (13) | Sonuç anına kes |
| 16 | 1:58-2:04 | `/panel` | "Panel çalışıyor…" 2 sn, sonra rapor (bekleme hız rampasıyla kısalır) | "Hızlandırıldı" etiketi | "Model yalnızca fikri özelliklere çevirir. Yüzdeleri ikizlerin cevap modeli hesaplar." (11) | Rapora itme |
| 17 | 2:04-2:16 | `/panel` | Alır/Belki/Hayır çubukları, İtirazlar, "Aranacak 3 kişi", bir kimliğe tık | Üç yüzde sayaç, en güçlü segment | "İşte ihtimaller, en güçlü segment ve ikizlerin kendi sözleriyle itirazlar. Altta aranacak üç kişi var, birine tıklayıp sayfasına geçiyoruz." (21) | Ana sayfaya itme |

**8 Maliyet ve kapanış (2:16-2:30)**
| # | Zaman | Sayfa | Kayıt | Ekran yazısı | Anlatım | Geçiş |
|---|---|---|---|---|---|---|
| 18 | 2:16-2:23 | `/` | BudgetCard'a zoom | {llm_harcama}, lead başı {lead_basi_maliyet}, tavan | "Lead başı maliyet {lead_basi_maliyet}, sabit tavanın altında. Yüz bin lead için bu hesap ölçüm değil, tahmin." (16) | Hero'ya itme |
| 19 | 2:23-2:30 | `/` | Hero, SaleStory şeridi, alt köşede bağlantı | {canli_link} | "Hiçbir şey vaat edilmedi, soru bir kez soruldu. Sipariş kurucunun kendi evetine dayanıyor." (13) | Müzik biter |

Yedek anlatımlar: MATCHMAKING kapalıysa çekim 9-10 yerine `/gate` içinde reddedilen "görüşme onaylandı" tipi ifade satırı: "Kapı, görüşme sözü veren cümleleri reddeder." Kapı bölümünde Kanıt Defteri yalnızca canlıysa ek 6 sn (çekim 12'ye eklenir, anlatımda yalnız ekranda gerçekten görünen söylenir). Defter yoksa anlatımda "hash" ve "satır satır eşleşme" geçmez. "Sıfır ihlal" denmez. Denetim günlüğündeki {denetim_uyari} uyarı sorulursa açıkça söylenir. Gizli senaryolar için "geçti" denmez.

## 4. Sahne-pitch eşleme
| Pitch beat | Pitch sn | Video (plan) | Yer tutucu |
|---|---|---|---|
| Kanca | 0-15 | 0:08 | {video_ts_kanca} |
| Problem | 15-40 | 0:15 (yalnız sayaçlar, funnel yok) | {video_ts_problem} |
| Hikâyeye giriş | 40-60 | 0:22 | {video_ts_hikaye} |
| İkiz | 60-105 | 0:30 | {video_ts_ikiz} |
| Soru, evet, sipariş | 105-140 | 0:44 | {video_ts_siparis} |
| Söz değil, başvuru | 140-165 | 1:02 | {video_ts_basvuru} |
| Kapı | 165-200 | 1:16 | {video_ts_kapi} |
| Defter (koşullu) | 200-225 | 1:26 | {video_ts_defter} |
| İkiz kanıtı | 225-255 | 1:36 | {video_ts_kalibrasyon} |
| Ölçek ve maliyet | 255-280 | 2:16 | {video_ts_maliyet} |
| Kapanış | 280-300 | 2:23 | {video_ts_kapanis} |
| Panel (soru-cevap) | - | 1:50 | {video_ts_panel} |

## 5. Kayıt öncesi kontrol
- Demo dondurma yapıldı, sonrasında veri ve kod değişmiyor.
- {demo_lead_id}: kazanılmış, en az 2 snapshot, karar satırı var. Başvuru kartı için {demo_lead_id_basvuru} (matchmaking isteği olan lead).
- Boş ekran yok: "Henüz snapshot yok", "Henüz karar yok", "Brifing henüz üretilmedi" görünüyorsa o lead kullanılmaz.
- Panel yalnızca yazılabilir kopyada çekilir. Salt okunur demoda fikir kutusu gizli ("Demo · salt okunur").
- Panel fikri (kurgusal): "Berlin'de kurucular için 1 günlük ürün-pazar uyumu atölyesi, bilet 10 gün önceden." Panel sayfası bu sürümde ayrı bir devir brifingi göstermiyor, anlatımda söylenmez.
- Rakamlar canlı koşudan doldurulur: {net_kar} {siparis} {politika_uyumu} {riza_ihlali} {denetim_uyari} {kapi_kayit} {kapi_ret} {brier_ilk} {brier_son} {llm_harcama} {lead_basi_maliyet} {canli_link}. Hangi bayrağın açık olduğu (LEAD_MEMORY, CRM_FIELDS, CALL_HANDOFF, MATCHMAKING) koordinatörden teyit edilir.
- Metin-ekran kontrolü: her anlatım cümlesi canlı ekranla satır satır karşılaştırılır, uyuşmayan cümle düzeltilir. Ücretli TTS bundan sonra çalışır. Sadece kurgusal isimler.

## 6. Teslimatlar
1080p müziksiz ve müzikli, bölüm klipleri (8 dosya), `.srt`, kapak png, `bolumler.txt` (başlangıçlar m:ss), `paylasim-mesaji.txt`, `sahne-sayfa.md` (bölüm, çekim ve gösterilen rota tablosu, site değişirse hangi çekimin yeniden kaydedileceği buradan bulunur), `wiro-harcama.md`. Ses: -16 LUFS, tepe ≤ -1 dBTP, konuşma altında müzik -21 dB, boşlukta -13 dB. Wiro maliyet tahmini: {wiro_tahmin}. Ses denetimi earshot ile yapılır (kesik, LUFS, tepe, müzik seviyesi). Render ve kayıt demo dondurmasından sonra koordinatörde.

---
Yer tutucular: {net_kar} {siparis} {politika_uyumu} {riza_ihlali} {denetim_uyari} {kapi_kayit} {kapi_ret} {brier_ilk} {brier_son} {llm_harcama} {lead_basi_maliyet} {canli_link} {demo_lead_id} {demo_lead_id_basvuru} {wiro_tahmin} {video_ts_kanca} {video_ts_problem} {video_ts_hikaye} {video_ts_ikiz} {video_ts_siparis} {video_ts_basvuru} {video_ts_kapi} {video_ts_defter} {video_ts_kalibrasyon} {video_ts_maliyet} {video_ts_kapanis} {video_ts_panel}
