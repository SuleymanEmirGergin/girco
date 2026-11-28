# Homing: Dijital ikizli satış agent'ı (Global Connect hackathon) tasarım ve plan

## 1. Bağlam ve amaç
Global Connect hackathon'unda organizatörün sandbox API'si üzerinden kurgusal bir İstanbul startup etkinliğinin biletini 1.000 sentetik Türk diaspora girişimcisine (550 ABD, 350 Avrupa/UK, 100 diğer) satan bir AI satış agent'ı kuruyoruz. Kanallar sesli görüşme (metin transkripti, TTS yok), WhatsApp ve e-posta. Müşteri bağlamı üç kanalda ortak.

Ana iş bilet satmak. Üstüne jüriyi etkileyecek ve diğer takımlardan ayrışacak bir konsept katmanı ekliyoruz: her persona için **adaptif dijital ikiz**, hangi sorunun sorulacağını seçen **soru motoru**, olası gelecekleri tartan **karar motoru** ve 1.000 ikizden beslenen **Diaspora Paneli (idea to human)**. Fikrin kökü kullanıcının daha önceki ChatGPT sohbetinde (Adaptive Digital Twin, Intelligent Question Engine, Parallel Future Engine, V0 ile V3 karşılaştırması).

**Başarı:** Ön elemeyi geçip ilk 10'a, oradan ilk 5'e girmek. Optimize edilen hedef **net kâr** (takım kararı). Sahnede "ikizimiz müşterileri giderek daha iyi tanıdı ve bunu ölçtük" diyebilmek.

## 2. Hackathon kuralları (değişmez kısıtlar)
- Söylenen her rakam sunucudan gelen teklif ya da liste fiyatı olmalı (`POST /quotes`). Agent fiyat hesaplamaz.
- Garanti verilmez. Yatırımcı eşleşmesi bir başvurudur, söz değildir (`/policies`).
- Opt-out olan kanala yazılmaz, deneme bile ihlal sayılır (`403`).
- Müşteri açıkça "evet" demeden sipariş açılmaz (`422`). Her müşteri için tek sipariş. "Belki" satış değildir.
- Her yazmada Idempotency-Key, olaylarda event_id ile tekilleştirme.
- Gerçek kişiye ulaşmak ya da gerçek veri kullanmak diskalifiye sebebi. Personalar yalnızca API'den gelir.
- Üç kanaldan biri API'de çalışmazsa puan tavanı 50.
- "Hayır" diyeni ya da çıkmak isteyeni zorlamak eksi puan. Satın alma sorusu bir kez ve doğru anda sorulur.

**Takvim:** API Cumartesi ~16:00'da açılıyor, lead'ler ve özellikler kademeli geliyor. Canlı çalıştırma Pazar 02:00'de bitiyor (yaklaşık 10 saat). 21 simülasyon günü var ve her request ya da tur bir gün ilerletiyor. Teslim Pazar 16:00, ilk 5 sunumu 17:30.

**Puanlama:** Ürün işlevselliği 25 (sandbox gizli senaryolarla ölçüyor), AI uygulaması 20, teknik derinlik 15, teknik fizibilite 10, gerçek dünya etkisi 10, inovasyon 8, ölçeklenebilirlik 7, sunum ve demo 5. Görünür CRM ekstra artı.

## 3. Hedefler, hedef olmayanlar, anti-hedefler
**Hedefler:** Kurallara sıfır ihlalle uyan, net kârı maksimize eden agent. Canlı kanıt veren ikiz (Brier grafiği). Jürinin açıp görebileceği CRM ve Diaspora Paneli.

**Hedef olmayanlar:** Ağır model eğitimi, ses sentezi, gerçek ödeme, kendi persona üretimi.

**Anti-hedefler (çalışsa bile başarısızlık):** Tek bir opt-out ihlali ya da onaysız sipariş. Kanallardan birinin çalışmaması. Konsept katmanının satış agent'ının stabilitesini bozması. Müşteriyi sürekli "alır mısın" diye rahatsız etmek.

## 4. Kararlaştırılanlar
- **Kontrol grubu yok.** 1.000 lead'in hepsi ikizli agent'a gider. Kanıt şu iki yoldan gelir: her mesaj öncesi ikizin tahmini ve gerçek cevapla Brier skoru, 02:00 sonrası V0 agent'ın ikizlere karşı offline tekrar oynatması (model tabanlı tahmin olarak etiketlenir).
- **Idea to human = Fikir paneli + CRM devri.** Sahne anı fikir paneli. CRM'de yüksek değerli ya da takılan lead'ler için insan satışçıya brifing.
- **Ön eleme metriği net kâr** varsayılır. Opt-out, onaysız sipariş ve zorlama cezaları kesin kısıt.
- **Yığın:** Python agent (numpy) + Postgres + Next.js CRM/Panel. Üçü de kullanıcının Coolify sunucusunda.
- **Model iş bölümü:** Mimari Fable 5.2. Kodlama Opus 5.5 ve Sonnet 5.5 alt agent'ları. Review'lar ChatGPT Codex CLI ve Opus 5.5 birlikte. Agent'ın kendi LLM çağrıları $150'lık OpenAI kredisiyle (bkz. bölüm 9).

## 5. Değerlendirilen yaklaşımlar
| Yaklaşım | Artı | Eksi | Karar |
|---|---|---|---|
| Python agent + Next.js CRM, Coolify | Olasılık matematiği numpy'da kolay, ayrışan arayüz, 7/24 çalışır | İki dil | **Seçildi** |
| Her şey TypeScript | Tek dil, ortak tipler | Olasılık hesapları zahmetli | Elendi |
| Python + Streamlit | En hızlı | Şablon görünüm, farklılık hedefine ters | Elendi |

## 6. Mimari (Fable 5.2 tasarımı)
Tek Python asyncio worker, tek Postgres, tek Next.js uygulaması. Kuyruk Postgres'in kendisi, ayrıca Redis yok. Arayüz Postgres'i doğrudan okuyor.

| Modül (`D:\Dev\Homing\` altında) | Görev |
|---|---|
| `agent/contracts.py` | Pydantic domain tipleri (`Lead`, `Event`, `Action`, `Quote`, `Signal`) ve `SandboxPort` arayüzü |
| `agent/sandbox/client.py` | Endpoint yollarının ve JSON şekillerinin yaşadığı tek yer. Rate limit, retry, Idempotency-Key başlığı. Doküman gelince yalnızca bu dosya değişir |
| `fake_sandbox/app.py` | Bilinen kuralları taklit eden FastAPI sahte sandbox |
| `agent/twin/` | `beliefs.py`, `likelihood.py`, `response_model.py`, `policy.py`. Saf numpy |
| `agent/safety/gate.py` | Deterministik kurallar. `ApprovedAction` üretebilen tek yer |
| `agent/executor.py` | Sandbox istemcisini tutar, yalnızca `ApprovedAction` kabul eder |
| `agent/llm/` | `extract.py`, `write.py`, `call.py`, `lint.py`, `brief.py`, `panel.py` |
| `agent/loop.py` | Tick döngüsü, kaldığı yerden devam, acil durdurma |
| `web/` | Next.js CRM, kalibrasyon grafiği, Panel |

**Bir tur:**
1. Olaylar çekilir, `event_id` üzerinden tekilleştirilerek yazılır. Cursor aynı transaction'da saklanır.
2. Yeni olayı olan her lead için sinyal çıkarılır, önceki tahminin Brier skoru hesaplanır, ikiz güncellenir, anlık görüntü yazılır.
3. Politika tüm uygun lead'ler için tek bir numpy geçişinde aksiyon seçer.
4. `decisions` tablosuna `pending` durumunda bir satır, tahmin dağılımı ve deterministik idempotency anahtarı yazılır. Bu satır outbox görevi görür.
5. Güvenlik kapısı, ardından LLM metni yazar, metin denetlenir, executor sandbox'ı çağırır, karar `done` ya da `denied` olur.
6. CRM `/leads` üzerinden güncellenir.

**Çökmeden kurtarma:** Açılışta `pending` kararlar saklı anahtarlarıyla (`sha256(lead_id|type|decision_id)`) yeniden oynatılır. Sunucu tekilleştirdiği için güvenli. 403 ve 422 asla tekrar denenmez: olay olarak kaydedilir ve lead dondurulur. 429 ve 5xx için jitter'lı üstel bekleme.

## 7. Veri modeli (Postgres)
| Tablo | Ana sütunlar |
|---|---|
| `leads` | `lead_id`, `region`, `persona` jsonb, `status` (new/engaged/offered/maybe/won/refused/opted_out/frozen), `touches`, `close_asked`, `last_touch_day`, `handoff` |
| `consents` | (`lead_id`, `channel`), `state` (ok/opted_out/unknown), `source_event_id` |
| `events` | `event_id`, `lead_id`, `type`, `sim_day`, `payload`, `processed_at` |
| `messages` | `lead_id`, `channel`, `direction`, `text`, `sim_day`, `decision_id`, `event_id` |
| `twin_snapshots` | `lead_id`, `sim_day`, `beliefs`, `entropy`, `p_yes`, `cause_event_id` (yalnızca ekleme) |
| `decisions` | `lead_id`, `action_type`, `channel`, `values` (tüm aksiyon skorları), `predicted`, `actual`, `brier`, `idem_key` (unique), `status`, `deny_reason` |
| `quotes` | `quote_id`, `lead_id`, `ticket_type`, `price`, `currency`, `expires`, `raw` |
| `orders` | `lead_id` **unique**, `quote_id`, `yes_event_id` **not null**, `status` |
| `crm_notes` | `lead_id`, `kind` (auto/handoff_brief), `body`, `synced_at` |
| `policies`, `llm_calls`, `panel_queries`, `panel_answers`, `kv` | Politika metni, maliyet takibi, panel sorguları, cursor ve bayraklar |

## 8. İkiz ve karar matematiği
**İnançlar:** Her lead için bağımsız kategorik dağılımlar: motivasyon (yatırımcı/network/Türkiye'ye giriş/öğrenme/diğer), engel (zaman-değer/bütçe/seyahat/ekip/yok), fiyat hassasiyeti (3), kanal (3), hazırlık (soğuk/ılık/sıcak), ekip büyüklüğü (3), stant ilgisi. Soğuk başlangıç persona alanlarına ve bölgeye göre bir öncül tablodan.

**Güncelleme:** Küçük OpenAI modeli her cevaptan özellik başına `{değer | yok, güç: zayıf|güçlü}` ve niyet (`evet/hayır/belki/soru/opt_out`) çıkarır. Olabilirlik bir karışıklık matrisi (güçlüde ε=0.15, zayıfta 0.45), `posterior ∝ prior · L^0.7`, alt sınır 0.02. Sessizlik de sinyaldir. LLM asla olasılık yazmaz.

**Cevap modeli:** Tek ortak lojistik model (evet/belki/hayır/opt_out/sessizlik/cevap). Ağırlıklar elle başlar, her ~200 sonuçta ridge regresyonla yeniden fit edilir. Brier grafiğinin gösterdiği öğrenme budur.

**Aksiyon değeri:** Lead başına 64 parçacıkla Monte Carlo, bir adım ileri bakış ve kalan temaslar için açgözlü rollout.
- `V(teklif) = P(evet)·marj − P(opt_out)·C_opt − c_temas + P(belki)·V_sonraki`
- `V(soru) = −c_temas − P(opt_out)·C_opt + P(cevap)·E[V*(b′)] + (1−P(cevap))·V*(b)`
- `V(bekle) = V*(b, kalan_gün−1)`
- EIG kapalı formda hesaplanır, en iyi iki soruyu seçmek ve arayüzde göstermek için kullanılır.

**Durma kuralı:** `V(teklif) ≥ max(V(soru), V(bekle))` olduğunda teklif verilir ve `close_asked` kalıcı olarak işaretlenir. "Belki"den sonra tercih edilen kanaldan engele yönelik tek bir takip yapılır, satın alma sorusu tekrarlanmaz. Sipariş yalnızca gelen bir "evet" ile kapanır.

**Güvenlik kapısı (LLM'in aşamayacağı kod):**
- Kanal izni `ok` olmalı. Lead refused, opted_out, won ya da frozen olmamalı.
- Lead başına 5 temas, temaslar arası asgari gün aralığı, tek satın alma sorusu.
- Sipariş için hepsi gerekli: `yes_event_id`, küçük OpenAI modelinin yüksek güvenli `evet` niyeti, TR+EN olumsuzluk ve tereddüt kelime kontrolü, geçerli bir teklif. DB'deki unique kısıt tek siparişi garanti eder.
- Fiyat: yazar `{{price}}` yer tutucusu kullanır, değer `quotes` tablosundan doldurulur. Başka bir para tutarı regex ile reddedilir.
- Garanti: TR+EN yasaklı ifade listesi ve `/policies`'e karşı küçük OpenAI modeliyle denetim. Bir yeniden üretim, sonra onaylı şablon.
- "Hayır" ya da opt-out niyeti her şeyden önce durumu ve izni günceller.

## 9. LLM rolleri ve bütçe
**Güncelleme:** Agent'ın LLM çağrıları organizatörün verdiği **$150 OpenAI kredisiyle** yapılacak (ortamda Anthropic anahtarı da yok). Rol dağılımı aşağıdaki gibi kalır: ucuz roller (sinyal çıkarıcı, denetçi, panel) hesaptaki küçük ve hızlı modele, yazma rolleri (mesaj yazarı, arama agent'ı, devir brifingi) orta sınıf modele gider. Kesin model ID'leri inşa başında hesabın model listesinden seçilir. OpenAI'nin JSON schema tabanlı structured output'u kullanılır, sabit önek prompt cache'ten yararlanacak şekilde başa konur. `llm_calls` üzerinden **$130 kesin tavan** (krediye ~$20 pay). Aşağıdaki maliyetler Claude fiyatlarıyla yapılmış kaba tahminlerdir, OpenAI fiyatlarıyla inşa başında yeniden hesaplanır.

Her yerde structured output. Sabit önek (politikalar, etkinlik bilgisi, üslup) cache'lenir.

| Rol | Model | Görev | Tahmini maliyet |
|---|---|---|---|
| Sinyal çıkarıcı | `LLM_MODEL_SMALL` (gpt-5-mini) | Cevaptan sinyal ve niyet | ~$2 |
| Denetçi | `LLM_MODEL_SMALL` (gpt-5-mini) | Giden metinde garanti ve politika kontrolü | ~$2 |
| Mesaj yazarı | `LLM_MODEL_MID` (gpt-5) | Politikanın seçtiği hedefe göre WhatsApp/e-posta metni | ~$25 |
| Arama agent'ı | `LLM_MODEL_MID` (gpt-5) | Sesli görüşme turları (en fazla 8). Önerileri kapıdan geçer | ~$40 |
| Devir brifingi | `LLM_MODEL_MID` (gpt-5) | Motivasyon, engel, izin durumu, söylenmemesi gerekenler | ~$1 |
| Panel | `LLM_MODEL_SMALL` (gpt-5-mini) | Fikri özellik vektörüne çevirme, 40 ikizden "kendi cümleleriyle" itiraz | sorgu başına ~$0.05 |

Toplam ~$70–100, `llm_calls` üzerinden $200 kesin tavan. Panel yüzdeleri LLM oylamasından değil, 1.000 ikiz üzerinde cevap modelinden gelir.

## 10. Uygulama sırası
**Faz 0 (sıralı, ~30 dk, tek agent):** Repo iskeleti, `agent/contracts.py`, `db/schema.sql`, `docker-compose.yml`. Herkes buna bağlı.

**Faz 1 (paralel, bağımsız klasörler):**
| İz | Dosyalar | 16:00 öncesi |
|---|---|---|
| A. Sandbox istemcisi + sahte sandbox | `agent/sandbox/`, `fake_sandbox/` | Evet |
| B. İkiz matematiği + birim testler | `agent/twin/` | İnançlar ve eşik politikası evet, MC ileri bakış canlıda gelebilir |
| C. Kapı, executor, outbox | `agent/safety/`, `agent/executor.py` | Evet, her kural için test |
| D. LLM rolleri ve promptlar | `agent/llm/` | Çıkarıcı, yazar, arama agent'ı, denetçi evet |
| E. Döngü + DB erişimi | `agent/loop.py`, `agent/db.py` | Evet |
| F. CRM arayüzü | `web/` | Lead listesi ve detay evet |
| G. Coolify deploy | Dockerfile'lar, env | Evet |

**Sahte sandbox kuralları:** Gizli özellikleri olan 1.000 persona, opt-out kanala 403 (ihlal sayılır), "evet" öncesi onayda 422, idempotency tekrarında saklı cevap, bilerek tekrarlanan `event_id`'ler, gün saati, kademeli lead açılışı, rastgele 429/500, `/metrics` (ihlaller, siparişler, gelir).

**Faz 2 (16:00 öncesi):** Coolify'da sahte sandbox'a karşı 21 günlük tam çalıştırma. Worker çalışırken öldürülür. Şart: sıfır ihlal, sıfır mükerrer sipariş.

**Canlı çalıştırma:**
- İlk saat: dokümanı oku, yalnızca `agent/sandbox/client.py` ve sahte sandbox'ı güncelle. Üç kanalı ve bir tam siparişi kapsayan 5–10 lead'lik kanarya. (50 puan tavanına karşı koruma.)
- 1–3. saat: kademeli artış, Brier grafiği ve ağırlık refit'i.
- 3–7. saat: MC ileri bakış, devir brifingleri, Panel.
- 02:00 sonrası: V0 tekrar oynatma, demo verisinin dondurulması, yedek video.

**Zaman yetmezse kesilecekler (sırayla):** V0 tekrar oynatma, MC ileri bakış (eşik kalır), Panel "kendi cümleleri", devir brifingi. Kapı, kanarya ve kaldığı yerden devam asla kesilmez.

**Review akışı:** Her iz bitince Codex CLI (`codex exec -s read-only`) ve bir Opus 5.5 reviewer alt agent'ı paralel review yapar. Bulgular birleştirilip düzeltilir.

## 11. Sahne demosu (5 dk)
1. Sonuç: net kâr, sipariş sayısı, sıfır ihlal, opt-out oranı.
2. Tek bir lead: üç kanalda hareket eden inanç çubukları, "sor / teklif ver / bekle" skorları, tek satın alma sorusu, evet, sipariş.
3. Reddeden biri: tek "hayır", agent durur. Kapının reddettiği aksiyonların logu.
4. Kalibrasyon: simülasyon günleri boyunca düşen Brier skoru.
5. Panel: canlı bir fikir yazılır, segmentler, itirazlar, aranacak 3 kişi ve bir devir brifingi çıkar.
6. Ölçek ve lead başına maliyet.

## 12. Riskler
| Risk | Önlem |
|---|---|
| Gerçek API şekilleri farklı çıkar | Tek adaptör dosyası, ham payload jsonb, önce kanarya |
| Her request bir gün ilerletiyorsa temaslar çok kıt | Temas tavanı ve aralık config'te, dokümanla doğrulanır |
| Yanlış "evet" ile onaysız sipariş | Çift kontrol + teklif şartı, belirsizse "belki" |
| LLM metninde garanti ya da fiyat sızıntısı | Yer tutucu fiyat, denetçi, şablon yedeği |
| Cevap modeli öncülleri yanlış | Canlı refit, ilk 200 sonuca kadar temkinli `C_opt` |
| V0 tekrarının kendi ikizlerimizle ölçülmesi döngüsel | "Model tabanlı tahmin" etiketi, asıl kanıt gerçek cevaplardaki Brier |
| Worker ölür ya da bağlantı kopar | Coolify restart politikası, outbox, acil durdurma |

## 12b. Builder kontrolünden sonra verilen kararlar (benim kararım, düzeltilebilir)
- **Saat şu an 16:00.** "16:00 öncesi" diye planlanan hazırlık süresi yok. Sahte sandbox ve kapı testleri, canlı çalıştırmadan önceki ilk inşa bloğunda yapılır. Faz 1 izleri en fazla 5 paralel kodlama agent'ıyla yürür.
- **Simülasyon saati:** Sahte sandbox iki modu da destekler (her istek bir gün ilerletir / gün duvar saatiyle ilerler), mod config'te. Gerçek davranış dokümandan okunur.
- **Net kâr kalemleri:** `marj`, `c_temas`, `C_opt` config'te. Mesaj başına ücret, ceza tutarı ve bilet türleri dokümandan doldurulur. Stant ilgisi inanç boyutu olarak kalır, doküman stant satışı yoksa kapatılır.
- **Sesli görüşme:** Bir arama tek temas ve tek simülasyon günü sayılır. Arama agent'ının her turdaki önerisi (teklif, onay, bitir) kapıdan geçer. Arama sırasında gelen "evet" yine yalnızca `/orders/confirm` ve geçerli teklifle siparişe dönüşür.
- **Panel puanlaması:** LLM yalnızca fikri, cevap modelinin zaten kullandığı özellik uzayına (motivasyon uyumu, fiyat, zaman/seyahat maliyeti, format) çevirir. Yüzdeler bu özelliklerle aynı lojistik modelden, 1.000 ikizin inançları üzerinden hesaplanır. Bu sayede "yüzdeler LLM oylaması değil, modelden geliyor" iddiası korunur.

## 12c. Kullanıcının son cevapları
- **Simülasyon günleri bizim isteğimizle ilerliyor.** Yeni takvim: 16:00 ile ~20:30 arası inşa ve sahte sandbox testi (Faz 0, 1, 2). ~20:30'da dokümana göre adaptör güncellemesi ve kanarya. ~21:00'de canlı çalıştırma başlar, 02:00'den önce 21 gün tamamlanır. Gece boyunca ilerleme hızı stratejiye göre ayarlanır.
- **Devir gerçek.** Bir takım arkadaşı canlıda lead devralacak. Bunun gerektirdikleri:
  - CRM'e "devral" ve "bırak" aksiyonları (`leads.owner`: agent/human, `handoff_at`).
  - Devralınan lead politika döngüsünden çıkarılır, agent ona temas etmez.
  - İnsan da güvenlik kapısını aşamaz. CRM'den yazılan mesaj `human_commands` tablosuna düşer, aynı kapı ve executor'dan geçer (opt-out, fiyat yer tutucusu, garanti denetimi, tek sipariş). İnsanın temasları `messages`, `consents` ve `leads.touches`'a işlenir.
  - Gelen cevaplar devralınan lead için de ikizi güncellemeye devam eder, böylece Brier ölçümü bozulmaz.
  - CRM'in bu kısmı (iz F) artık yazma da yapıyor, iz C'deki kapı `human_commands` kaynağını da kabul edecek şekilde tasarlanır.

## 12d. Organizatör duyurusu (16:00 sonrası)
- Brief için bir link paylaşılacak. API'ye şu an request atılamıyor.
- Linkte örnek **CRM** ve **takvim** sayfaları ile **mock veri** var. Amaç örnek veri setleri oluşturup agent'ı geliştirmek.
- Giriş ve diğer detaylar sesli duyurulacak. O zamana kadar websitesinde ve API'de hiçbir şey denenmeyecek.

**Plana etkisi:**
- Sahte sandbox (iz A) kendi uydurduğumuz şemalarla değil, organizatörün mock verisinin şekilleriyle kurulacak. Mock veri gelene kadar iz A'da yalnızca kuralları (403, 422, idempotency, event tekilleştirme) uygulayan çekirdek yazılır.
- Takvim sayfası yeni bir unsur. Muhtemelen görüşme ya da toplantı planlama bir aksiyon türü olacak. Duyurudan sonra aksiyon kümesine ("toplantı/arama planla") ve ikizin kanal-zaman tercihine eklenip eklenmeyeceğine karar verilecek.
- Bizim CRM'imiz (iz F), örnek CRM sayfasının gösterdiği alanları kapsayacak, ikiz, karar skorları ve devir gibi farkları üstüne koyacak.

## 12e. Kendi repolarımızdan alınan kalıplar
**Kural:** Hackathon kodu 13:00'te başladı. Repolardan **kod kopyalanmaz, kalıp alınıp yeniden yazılır.** gizli bir proje (`(gizli bir proje)`) gizlilik sözleşmesi kapsamında: oradan **hiçbir veri, kod ya da özel ayrıntı alınmaz**, sunumda da adı geçmez.

| Kalıp | Kaynak (yalnızca referans) | Nereye | İz |
|---|---|---|---|
| Kurallar sabit sırayla kontrol edilir, şüphede blok, her ret sebebiyle loglanır | `nobetci` README, `Trading/aegisflow/guard/governor.py` | `agent/safety/gate.py` | C |
| Reddedilen aksiyonlar zincirleme (hash'li) log'a yazılır, CRM'de "kapının reddettikleri" ekranı | `nobetci/ledger.py` | `decisions` + `gate_log` tablosu, `web/` | C, F |
| `KILL` dosyası: varsa her şey durur, yalnızca insan kaldırır (UI'daki duraklatmaya ek) | `nobetci/killswitch.py` | `agent/loop.py` | E |
| LLM politikayı seçemez, yalnızca en iyi adayın metnini yazar ya da çekimser kalır | `Trading/aegisflow/brain/validator.py` | `agent/llm/write.py`, `call.py` | D |
| Az örnekli kovalara güvenme: örnek sayısı düşükken tahmin "bilinmiyor" sayılır, kapı yalnızca daha sıkı olabilir | `nobetci/ev.py` | `agent/twin/response_model.py` | B |
| Açılışta yerel log ile sandbox durumu karşılaştırılır, uyuşmazsa durulur | `Trading/guard/reconcile.py` | `agent/loop.py` resume | E |
| Outbox durumları (pending/dispatched/dead), 1-2-4-8-16 backoff, idempotency anahtarı + istek gövdesi hash'i | `Triyaj` migration 006 ve 008 | `db/schema.sql`, `agent/executor.py` | 0, C |
| Bugünün en iyi 3 lead'i + tek satır "neden şimdi" | `AIESEC/src/lib/morningBag.ts` | Devir kuyruğu ve Panel'in "önce konuşulacak 3 kişi"si | F |
| Az veride ortalamaya çekme: `(pozitif + K·ort)/(n + K)` ve skoru belirleyen en güçlü faktörün adı | `AIESEC/src/lib/priorityScore.ts` | İkiz öncülü ve CRM'de "neden" etiketi | B, F |
| Arama öncesi brifing kartı (geçmiş, en iyi saat, en sık itiraz ve cevabı) | `AIESEC/src/lib/callBrief.ts` | Devir brifingi ve lead detay sayfası | D, F |
| İtiraz listesi ve etiketleri | `AIESEC/src/lib/objectionsApi.ts` | Panel'in itiraz dağılımı | D, F |
| Canlı agent izi (her adımın durumu ve gecikmesi) | `alisbuddy/.../AgentFlowVisualizer.tsx` | Lead detayında "sor / teklif / bekle" kararının canlı görünümü | F |
| 5 dakikalık saniye saniye pitch, demo kurtarma planları, Q&A listesi | `alisbuddy/assets/rehearsal-playbook.md`, `03-pitch-package.md`, `qa-cheatsheet.md` | Sunum hazırlığı (02:00 sonrası) | Demo |

**Zaman kalırsa (kesme listesinde, kapıdan sonra ilk kesilenler arasında):**
- `selfbase`'deki `pg_notify` tetikleyicisi kalıbı ile CRM'e SSE üzerinden canlı güncelleme (30–45 dk).
- `masal-sosyal-ajans/araclar/onay.py` kalıbıyla devir bildirimi: kapı insana yönlendirdiğinde Telegram'da Onayla/Reddet düğmeleri, `/dur` ile genel durdurma (~1 saat).

**Gerçek dünya etkisi anlatısı:** Sunumda "bu ikizler hackathon'dan sonra bir diaspora ağının eşleştirme ve etkinlik planlamasını besleyebilir" denir. Genel bir anlatı olarak kalır, belirli bir platform ya da veri anılmaz.

## 13. Builder'a bırakılanlar
Tüm sayısal sabitler (ε, temperleme, `C_opt`, tavanlar, parçacık sayısı) sahte sandbox'ta ayarlanacak başlangıç tahminleri. Prompt metinleri, arayüz görsel dili (frontend-design/impeccable skill'leriyle), Coolify servis ayrıntıları.

## 14. Doğrulama
- Birim testler: ikiz güncellemesi, EIG, durma kuralı, kapının her kuralı (opt-out, onaysız sipariş, fiyat regex'i, garanti listesi, tek sipariş).
- Sahte sandbox'a karşı 21 günlük uçtan uca koşu: `/metrics` sıfır ihlal ve sıfır mükerrer sipariş göstermeli. Worker çalışırken öldürülüp yeniden başlatılır.
- Canlıda kanarya: üç kanal ve bir tam sipariş, sonra kademeli artış.
- CRM ve Panel tarayıcıda açılıp demo akışı baştan sona denenir.

## 15. Açık bağımlılıklar
Sandbox doküman linki ve API anahtarı (16:00), OpenAI API anahtarı (kredili hesap), Coolify erişim bilgileri.
