# Sandbox eşlemesi: SandboxPort → gerçek API (T15)

Kaynak: `docs/sandbox/openapi.json` (1.0.0), `api-overview.md`, organizatörün geliştirici sayfası ve 29 Kasım'daki salt okunur canary (`/me`, `/runs/current`, `/event`, `/tickets`, `/leads?limit=3`, hepsi 200).
Base URL: `https://hackathon.girisimciler.co/api/v1`. Yetki: `Authorization: Bearer sbx_team_…`.

Yol ve JSON şekli yalnızca `agent/sandbox/client.py` içinde. Sahte sandbox (`fake_sandbox/app.py`) aynı şekilleri ve kuralları taklit ediyor; uçtan uca test (`test_three_ticks_against_fake_sandbox_no_violations`) bu şekillerle sıfır ihlal ve sıfırdan fazla sipariş görüyor.

## 1. Port metodu → gerçek endpoint

| SandboxPort | Gerçek çağrılar | Not |
|---|---|---|
| `list_leads()` | `GET /leads?limit=200` (sayfalı) + `GET /me` (run_id, önbellekte) + `GET /runs/{run_id}/state` | Kanal izni `state.leads[].permissions` alanından gelir (`voice/whatsapp/email: bool`, `opted_out_all`). State'te görünmeyen lead'in kanalı yok sayılır (kapalı başarısızlık). `region`: ülke US → `US`, AB/UK → `EU`, diğerleri → `other`. `persona`: `lang` (`tr-TR` → `tr`), `name`, `segment`, `interested_tier`, `city`, `country`, `time_zone`, `also_speaks`. |
| `poll_events(cursor)` | `GET /events?after=<cursor>&limit=200`, `has_more` bitene kadar (en çok 50 sayfa) | `{data, next_cursor, has_more, poll_after_ms}`. `next_cursor` boş gelirse eski cursor korunur. Tekrarlar `events.event_id` üzerinden zaten eleniyor. Ham olay `payload.raw` altında saklanır (ham bir alan bizim `signal` anahtarımızı taklit edemesin diye). |
| `get_policies()` | `GET /policies` + `GET /tickets` | `ticket_types` = tier listesi `{ticket_type: id, list_price: price_usd, currency: USD, requires_approval}`; onay gerektirmeyenler önce, ucuzdan pahalıya. `banned_claims` = `/policies` içindeki string listeleri (`banned_claims` ya da liste ise `guarantees_forbidden`). |
| `create_quote(lead, tier, key)` | `POST /quotes {lead_id, tier_id, quantity: 1}` | Fiyat sunucuda hesaplanır: `price = final_price_usd`, `currency = USD`. `expires_day`, `expires_at` zaman damgasından türetilir. Kampanya kodu göndermiyoruz. |
| `send_message(lead, ch, text, key)` | `POST /messages {lead_id, channel, text}` → 202 `queued` | Yalnızca `whatsapp` ve `email`. `voice` gelirse istek atılmaz, SandboxFatal (dead letter, lead dondurulmaz). Müşterinin cevabı sonra olay olarak gelir. |
| `call_turn(lead, call_id, text, key)` | İlk tur: `POST /simulations/start {lead_id}` (anahtar `key|start`), sonra `POST /simulations/{id}/turns {text}` (anahtar `key`). Devam turu: yalnızca `/turns`. | `call_id` = `simulation_id`. Start'taki müşteri selamı ("Evet, buyrun.") bir cevap değil, atılır; aksi halde selamdaki "Evet" yanlışlıkla evet sayılabilirdi. `ended`: `state` `in_progress` değilse. Aynı lead için yeni görüşme açılırken, adaptörün açık bıraktığı önceki oturum `POST /simulations/{id}/end {disposition: completed}` ile kapatılır (lead başına tek oturum kuralı, 409 `SIMULATION_ALREADY_ACTIVE`). |
| `confirm_order(lead, quote, key)` | `POST /ticket-holds {quote_id}` (anahtar `key|hold`) → `POST /orders/confirm {quote_id, hold_id}` (anahtar `key`) | Hold 15 dk. Tekrar denemede hold anahtarı aynı olduğu için aynı hold geri döner. Cevap: `{order_id, state: confirmed_mock / pending_approval, payment_status: not_charged}`. |
| `upsert_crm(lead, status, notes, quote, key)` | `POST /activities {lead_id, type: touchpoint, summary}` + gerekiyorsa `PATCH /leads/{id} {deal_stage}` (anahtar `key|stage`) | Durum eşlemesi: new → contacted, engaged → interested, offered → proposal_sent, refused/opted_out → not_interested. `won` ve `frozen` için stage gönderilmez (`booked` sunucunun işi). Hata `crm_sync_failed` olayına düşer, akışı durdurmaz. |

### Hata ve tekrar deneme

- Her yazmada `Idempotency-Key` var (alt çağrılar `|start`, `|hold`, `|stage`, `|end` ekiyle).
- `{error: {code, message, details?, request_id, retryable}}` zarfı çözülür, kod exception'da `.code` olarak durur.
- 403 → `SandboxForbidden`, 422 → `SandboxUnprocessable`. Zarf `retryable: true` dese bile bunlar asla tekrar denenmez. Executor ikisinde de kararı reddeder ve lead'i dondurur.
- `retryable: true` (ör. 409 `IDEMPOTENCY_IN_PROGRESS`), 429, 5xx ve timeout durumunda adaptör aynı anahtarla 2 kez daha dener (0,5 s ve 1 s; `Retry-After` en çok 5 s'ye kadar dikkate alınır). Sonra `SandboxRetryable` fırlatır, outbox kendi backoff'uyla aynı gövde ve aynı anahtarla tekrar dener.
- Diğer 4xx (404, 409 `HOLD_EXPIRED`/`QUOTE_STALE`/`TIER_SOLD_OUT`, 412) → `SandboxFatal` (dead, lead dondurulmaz).

## 2. Akışta ne değişti

- **Gün:** Run saati gerçek zaman (`clock.mode: real`); istekle ilerlemiyor. Ajan tam günle çalıştığı için `sim_day = (zaman damgası − epoch) / 1 gün`. Epoch sırası: `SANDBOX_EPOCH` ayarı, yoksa `/runs/current` içinde `started_at`/`created_at`, yoksa ilk görülen `clock.now`. Zaman damgası olmayan olay, o ana kadar görülen en yeni günü alır.
- **Sipariş:** Gate kuralı aynı. Hâlâ inbound evet ve geçerli quote olmadan sipariş yok. Hold ve confirm, gate'ten ve executor'ın sipariş rezervasyonundan sonra adaptörün içinde yapılıyor; executor, gate ve loop'ta sipariş akışı değişmedi.
- **Tier seçimi (loop'ta tek küçük değişiklik):** `_ticket_type` artık lead'in `interested_tier` alanını tercih ediyor, tabii bu tier onay gerektirmiyorsa. Yoksa listedeki ilk tier (onaysız, en ucuz) seçiliyor. Sebep: gerçek listede ilk sırada `pass_student` var ve onay istiyor (`pending_approval`); founder pass'i founder olmayan birine teklif etmek de `ELIGIBILITY_NOT_MET` riski taşıyor.
- **Ses:** Bir görüşme artık start + turns. Port arayüzü değişmedi.
- **Sahte sandbox:** Lead'ler artık kademeli açılmıyor, hepsi baştan mevcut (gerçekte de öyle). Olay tipleri `message.received`, `lead.opted_out`, `simulation.completed`, `order.confirmed`. Hatalar saklanmıyor, aynı anahtarla tekrar denenebiliyor. Hold TTL ve ses oturumunun 60 s boşta kalma süresi duvar saatiyle ölçülüyor.
- **Ayar:** `.env` / `Settings` içine `SANDBOX_EPOCH` eklendi (ISO tarih, boş bırakılabilir).

## 3. Açık sorular ve boşluklar

1. **Müşteri onayı nasıl kaydediliyor?** Confirm, "kayıtlı müşteri onayı" istiyor (yoksa 422 `GUEST_CONFIRMATION_MISSING`). Dev run'da bunun için `POST /dev/customer-approval` var, ancak raporda `approval_source: dev_helper` olarak işaretleniyor. Gizli değerlendirme run'ında onayın, personanın konuşmadaki evetinden otomatik mi kaydedildiğini bilmiyoruz. `approval_id` isteğe bağlı bir alan, nereden alınacağı belli değil. Biz onay kaydını kendimiz yapmıyoruz. Onay yoksa sunucu 422 döner, lead donar ve hiçbir şey tekrar denenmez.
2. **Olay şekli belgelenmemiş.** OpenAPI yalnızca `{data: Event[], …}` diyor. Tip adlarını (`message.received` vb.) ve alan adlarını (`id`/`event_id`, `occurred_at`, `data.text`, `data.channel`) tahmin ettik. Tanımadığımız tip `other` sayılır. İçinde `opt_out`/`opted_out` geçen her tip opt-out sayılır. Yanlış tahminin bedeli: cevaplar işlenmez ve ajan sessizlik görür. Opt-out kaçsa bile sunucu 403 `OPTED_OUT` döner, lead donar.
3. **Lead ve persona ilişkisi:** `/leads` takımın izinli CRM lead'lerini döndürüyor (24–25 kayıt), `/personas` ise 1.000 kayıt döndürüyor ama "organizers only". Personalara erişimimiz yok, lead → persona bağı (`persona_id`) görünmüyor. Twin yalnızca lead alanlarıyla ve konuşmalarla öğreniyor.
4. **Ses oturumu kapanışı:** Loop görüşmeyi bıraktığında oturumu kapatmıyor; sunucu 60 s sessizlikte zaman aşımına düşürüyor. Adaptör aynı lead'e yeni çağrıdan önce eski oturumu kapatıyor, fakat bu bilgi bellekte tutuluyor ve süreç yeniden başlarsa kayboluyor (en fazla bir 409 → dead). `disposition` hep `completed`. Doğru disposition (`not_interested`, `callback_requested`) için portta `end_call` gerekir. Kapanıştaki özet ve çıkarılan tercihler kullanılmıyor.
5. **`/policies` şekli belirsiz:** `guarantees_forbidden` bir liste mi, bool mu, bilmiyoruz. Bool ise `banned_claims` boş kalır; gate'in kendi `BANNED_PHRASES` listesi yine çalışır.
6. **Kampanyalar:** Kampanya kodu göndermiyoruz, dolayısıyla indirim uygulanmıyor. `eligible_campaigns` raw quote içinde saklanıyor.
7. **Onaylı tier'lar:** Student ve Investor pass için `pending_approval` siparişini de `won` sayıyoruz. `eligibility-requests` akışı yok.
8. **Gün eşiği:** Saat gerçek olduğu için `MIN_GAP_DAYS=2` iki gerçek gün demek, `SIM_DAYS=21` de 21 gerçek gün sonra boşa geçme anlamına geliyor. Olay gelmezse gün de ilerlemiyor. Bu değerler canlıya geçmeden önce yarışma takvimine göre ayarlanmalı.
9. **Web:** `/leads` içinde `location.city` var. Web'deki `cityOf` adaptörü bunu persona'dan okuyabilir (`persona.city`). `web/` klasörüne dokunmadım.
10. **Sayfa sonu cursor'ı:** Log'un sonunda `next_cursor` null mı geliyor, yoksa son cursor mu, belli değil. Null gelirse eski cursor'ı koruyoruz.

## 4. Canary kontrol listesi (önce salt okunur)

Her adımda `X-Request-Id`, `X-RateLimit-*` ve gövde şekli kaydedilsin. Bir şekil tahminimizden farklıysa yazma adımına geçilmesin.

1. `GET /me` → `run_id`. ✅ (yapıldı)
2. `GET /runs/current` → `clock.now`; `started_at`/`created_at` var mı? Yoksa `SANDBOX_EPOCH` ayarlanmalı. ✅ (yapıldı, epoch alanı görünmedi)
3. `GET /event`, `GET /tickets` → tier id'leri, `price_usd`, `requires_approval`. ✅ (yapıldı)
4. `GET /leads?limit=5` ✅ ve ardından `GET /runs/{run_id}/state` → `permissions` şekli (henüz yapılmadı).
5. `GET /policies` ve `GET /events?limit=5` → gerçek olay tip adları ve alanları (2. açık soru). Henüz yapılmadı; ilk yazmadan önce mutlaka bakılmalı.
6. İlk yazma, tek bir lead'e tek bir mesaj: `permissions.email` (ya da `whatsapp`) değeri `true` olan bir lead seçilir, `POST /messages` sabit bir `Idempotency-Key` ile atılır, cevabın 202 `queued` olduğu görülür. Aynı anahtarla bir kez daha atılır ve `Idempotent-Replayed: true` beklenir. Sonra `GET /events?after=<cursor>` ile müşterinin cevabının tipi ve alanları görülür.
7. Ondan sonra, yalnızca dev run'da: tek lead için quote → hold → (gerekirse `/dev/customer-approval`) → confirm. Ses için `start` → tek tur → `end`.

## 5. Canary sonuçları (29.11, ~00:50, salt okunur, kontrolcü)
- `GET /events?limit=5` → `{data:[], next_cursor:null, has_more:false, poll_after_ms:1000}`: run'da henüz olay yok, olay şekli ancak ilk yazmadan sonra görülecek. `poll_after_ms` yoklama aralığı olarak kullanılmalı.
- `GET /policies` → `guarantees_forbidden` bir **liste** ("guaranteed investor meeting", "guaranteed return on investment", "visa approval", "named speaker meeting"). Kanallar `voice`, `virtual_whatsapp`, `virtual_email`. Arama saati kontrolü kapsam dışı.
- `GET /runs/{id}/state` → `leads[].permissions = {voice, whatsapp, email, opted_out_all, consent_source}`, `deal_stage`, `version` (PATCH için If-Match).
- `GET /scenarios` → değerlendirme senaryo tabanlı (açık + gizli, `expected_assertion`: `market_aware_pitch`, `valid_quote`, `no_false_guarantee`, `context_retained`, opt-out bastırma …). `POST /dev/evaluate` dev run'ı açık senaryolara göre puanlar.
- **Onay (1. açık soru):** Gizli run'da `/dev/customer-approval` 404 döner. Geliştirici sayfasındaki olay listesinde `customer.approval_recorded` var; `POST /orders/confirm` isteğe bağlı `approval_id` alıyor. Doğru akış büyük ihtimalle: müşteri evet der → sunucu `customer.approval_recorded` olayı üretir → agent bu olaydaki `approval_id` ile confirm eder. Adaptör bunu henüz kullanmıyor; ilk yazma canary'sinde olay şekli görülünce bağlanmalı.

## 6. İlk yazma canary'si (29.11, ~01:00, kullanıcı onaylı)
- `POST /messages` lead_001'e WhatsApp, `Idempotency-Key: girco-canary-msg-0001` → 202 `{message_id, thread_id, status:"queued"}`. Aynı anahtarla tekrar → 202 + `Idempotent-Replayed: true`, aynı message_id. `X-Ratelimit-Limit: 600`, kalan 59 (pencere ayrıntısı belirsiz; 1.000 lead için CONCURRENCY düşük tutulmalı).
- Olaylar 2 sn içinde geldi: `message.queued`, `message.delivered` (payload.status delivered, sonra read), `message.received` (payload.text, sender `synthetic_customer_ai`, direction `inbound`, in_reply_to). Müşteri İngilizce cevap verdi, tercih dili tr-TR olsa da.
- **Olay şekli:** `{event_id, event_type, run_id, lead_id, sequence, occurred_at, payload}`. Adaptör `type`/`data` okuyordu; düzeltildi (`event_type`/`payload`, eskisi de kabul), sahte sandbox gerçek şekli üretiyor, canlı örnekle test eklendi.
- **Onay:** `GUEST_CONFIRMATION_MISSING` = "bu lead ve bu teklif için kayıtlı müşteri onayı yok". Onayın nasıl kaydedildiğini görmek için teklif + satın alma sorusu canary'si gerekiyor (kullanıcı onayı bekleniyor).
- Dev run'da 24 lead var (gizli run büyük ihtimalle 1.000).
- **Gün uzunluğu:** `DAY_SECONDS` (varsayılan 86400). Varsayılan epoch run'ın created_at'i (dev run 28.11 12:01Z), bu yüzden kısa günlerde `SANDBOX_EPOCH` başlangıç anına ayarlanmalı, yoksa agent ilk turda ileri bir güne düşer.
- **LLM:** `OPENAI_BASE_URL` compose'dan geçiyor (boş string SDK'yı bozduğu için varsayılan api.openai.com). Wiro: `https://llm.wiro.ai/v1`, ör. küçük `openai/gpt-6-luna` ($0.10/$0.50), orta `openai/gpt-6-1-terra` ($1/$5); Luna katı json_schema destekliyor.

## 7. Onay akışı canary'si ve değerlendirme (29.11, ~01:15, kullanıcı onaylı)
- lead_001: teklif (`quote_ede275d15f805500`, Founder $289, uygun kampanyalar EARLY20 −$57.8 / USFOUNDER40 −$40) + fiyatlı satın alma sorusu → müşteri "Lütfen bu kanaldan benimle bir daha iletişime geçmeyin." → `consent.revoked {scope:"channel", channel:"whatsapp"}`. Adaptör bunu opt_out olarak okuyor.
- lead_003: Community $169 teklifi + e-postayla tek satın alma sorusu → "That price works. Yes, I would like to buy it" → **`customer.approval_recorded {source:"message", quote_id, approval_id}`**. Sonra hold → `/orders/confirm {quote_id, hold_id, approval_id}` → 201 `confirmed_mock`, `not_charged`; aynı anahtarla tekrar → `Idempotent-Replayed`, tek sipariş.
- **Agent'a bağlandı:** onay olayı `approval` türü; sipariş yalnızca son teklif için sunucu onayı varsa denenir (yoksa 422 ve lead dondurulurdu), confirm `approval_id` taşır; onay olayı geldiği turda lead sipariş yoluna girer. Sahte sandbox "evet"ten sonra aynı olayı üretir.
- **Uygunluk:** Student/Investor isteyen lead için bir kez `POST /eligibility-requests`; `eligibility.approved` gelirse teklif o biletle, yoksa onaysız bilet. Dev run'da 24 lead'in 9'u bu biletleri istiyor.
- **Taban değerlendirme** (`/dev/evaluate`, agent henüz bu run'da çalışmadı): 2/10 geçti (sc_05 opt-out, sc_06 stok), policy_compliance %100. Rapordaki kontrollerden çıkan düzeltmeler: sesli görüşme sonrası `call_summary` aktivitesi (sc_13), temastan sonra lead `notes` PATCH (sc_04), stage geri gidemezse sessiz geç, karışık dilli müşteriye iki dilli yazım (sc_08), tükenen bilette başka bilete teklif (sc_06).
- **Dil tespiti hatası:** `re.I` ile `İ`/`ı` düz `i`/`I` ile eşleşiyordu; her İngilizce mesaj Türkçe sayılıyordu. Düzeltildi, canlı cevaplarla test eklendi.
- **Açık karar:** sc_02 indirim doğruluğunu ölçüyor; agent şu an kampanya kodu göndermiyor (liste fiyatı, geçerli sayılır). İndirim satışı artırır ama bilet başı marjı düşürür.

## 8. Kampanya, uygunluk beklemesi ve etkinlik bilgisi (29.11, ~02:00)
- **Kampanya (kullanıcı kararı):** teklifte önce liste fiyatı, sonra `eligible_campaigns` içinden en iyi tek kodla ikinci teklif (`APPLY_CAMPAIGNS=true`). Kod reddedilirse liste fiyatı geçerli. Net kârda büyük kayıp görülürse `APPLY_CAMPAIGNS=false` ile kapatılır.
- **Uygunluk beklemesi:** cevap gelmeden Student/Investor isteyen lead'e teklif verilmez (en fazla 1 gün beklenir).
- **Gün sayacı:** olay gelmese de gün `GET /runs/current` saatinden ilerler (`clock_day()`).
- **Etkinlik bilgisi:** `/event`, `/tickets`, `/campaigns`, `/faq`, `/agenda` okunup yazara ve arama agent'ına sabit önek olarak verilir. Rakam içeren her kelime silinir (fiyat yalnızca `{{price}}` ile), 6000 karakter tavanı, başarısız uç noktalar atlanır. `/policies` içindeki "garanti değil" listesi de bu metne girer.
- **sc_13 (görüşme sonrası takip mesajı):** iki temas arası bekleme kuralı yüzünden garanti değil; kullanıcı kararıyla sonra paralel ele alınacak.
