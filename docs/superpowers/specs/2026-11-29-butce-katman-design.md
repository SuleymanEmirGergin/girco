# Bütçeye uyan katman (BUDGET_TIER) — tasarım

Tarih: 2026-11-29. Dal: `claude/budget-tier`. Hızlı cevabın (`2026-11-29-hizli-cevap-design.md`) üstüne küçük bir dal.

## 0. Sorun ve hedef

lead_002 (~$450, iki kez), lead_007 (~$180), lead_017 (~$260), lead_015 (~$100) bütçe yazdı, biz uyan katmanı hiç göstermedik, hepsi "şimdilik almayı düşünmüyorum" dedi. Hedef: müşteri bütçe yazdığında ve elindeki fiyat bütçeyi aşıyorsa, soru işaretsiz tek hızlı cevapla bütçeye uyan en iyi katmanın **sunucu teklifini** `{{price}}` ile göstermek; uyan yoksa bunu dürüstçe söylemek. Fiyat hesaplanmaz; yalnızca sunucudan gelen iki sayı `Decimal` ile karşılaştırılır.

## 1. Bayrak

Yeni `BUDGET_TIER: bool = False` (`config.py`, `docker-compose.yml`). Yalnızca `FAST_REPLY=true` iken etkilidir (aynı kanca, aynı kapı kuralı). Kapalıyken her şey bugünkü gibi: `fast_reply_target`, `_tier`, `_fast_reply`, şablonlar değişmeden çalışır.

## 2. Tetikleyici

Bütçe yalnızca **cevaplanacak mesajdan** (`reply_to.text`) okunur: `B = budget_from(text)`. Lead hafızasındaki eski bütçe tetiklemez (her yeni mesajda tekrar ateşlerdi).

`gate.py` (pure, deterministik):

```python
def fast_reply_target(r, budget: bool = False) -> bool:
    # bugünkü koşul  OR  (budget and intent in ("question","maybe","other") and budget_from(r["text"]) is not None)
```

`_act` `ctx.settings.BUDGET_TIER`, kapı `cfg.BUDGET_TIER` geçirir. Yani "?" içermeyen bir bütçe cümlesi de hedef olur. `no`/`refused` (kapalı durum) ve `yes` hedef değildir: "hayır"a baskı yok. Kanca yine yalnızca politika `wait` dediğinde çalışır; lead yeterlilik cevabı bekliyorsa (`waiting`) ve mesaj yalnızca bütçe sayesinde hedefse o tick atlanır (mesaj cevapsız kalır, sonraki tick dener).

`_fast_reply` içinde, fiyat sorusu dalından **önce**:

- `ref` = geçerli son teklif varsa onun `price`'ı; yoksa `_tier`'ın bütçesiz varsayılan katmanının `list_price`'ı.
- `B < ref` → bütçe dalı (§3). Değilse bugünkü dallar. Mesaj normal hedef değilse (yalnızca bütçe cümlesi, `B >= ref`) yazar çağrılmaz: karar `dead`, `deny_reason='fast_reply: no answer'` (temas harcanmaz, mesaj cevaplanmış sayılır).

lead_002 bütçesini ikinci kez yazarsa: ilk cevaptaki teklif artık uyuyor (`B >= ref`) → ikinci teklif/cevap yok.

## 3. Katman seçimi (fiyat hesaplamadan)

Adaylar: `policies.ticket_types` içinde `requires_approval` olmayanlar + `_eligible(lead, tier)` olan onaylı katmanlar.

1. `fit` = `list_price <= B` olan adaylar. Boşsa → **uyan yok** (§5), sunucuya hiç teklif yazılmaz.
2. `base` = `fit` içinde `list_price`'ı en yüksek olan (gelir). Sunucu son fiyatı liste fiyatını aşamaz, kesin uyar.
3. Yoklama (en fazla 1): `APPLY_CAMPAIGNS` açıksa, `list_price > B` olan en ucuz aday `probe`'tur; ancak (a) lead'in geçerli son teklifinin katmanı değilse (o fiyatın `> B` olduğunu zaten biliyoruz) ve (b) `quotes` tablosunda o katman için herhangi bir lead'e ait süresi geçmemiş `price <= B` teklif varsa (kampanyayla sığabildiğinin sunucu kanıtı; yalnızca ipucu). İpucu yoksa yoklama yok.
4. Sıra **önce yoklama, sonra base**: `create_quote(probe)`; `price <= B` ise seçilen odur, base hiç istenmez. Sığmazsa yerel `quotes`'a **yazılmaz** (kararın `values`'ına not), ardından `create_quote(base)`.
5. Base `TIER_SOLD_OUT`/`ELIGIBILITY_NOT_MET` dönerse `fit` içindeki bir alt katman denenir. Mesaj başına en fazla 3 `create_quote` (1 yoklama + 2 base). 403/422 bugünkü gibi lead'i dondurur.
6. Her dönen teklif `price <= B` diye kontrol edilir (yalnızca yoklama değil: sunucu son fiyatı açılıştaki `list_price`'ı aşabilir). Aşan teklif saklanmaz, kararın `values.budget_over` listesine yazılır, sıradaki `fit` katmanı denenir. Hiçbiri uymazsa (hepsi tükendi ya da bütçeyi aştı) sonuç **uyan yok** (§5, `budget_none`).
7. Bütçe dalına girildiyse (`B < ref`) mesaj üç sonuçtan biriyle kapanır: `price <= B` saklı teklifle cevap, `budget_none`, ya da `dead` + `'fast_reply: no answer'` (teklif yeniden denemeler sonunda başarısız, ya da kapıdan sonra teklif değişti `budget_quote_replaced`). Fiyat sorusu dalına hiç düşmez, sonraki tick aynı mesaj için sunucuya yeniden teklif yazmaz. Lead yeterlilik cevabı bekliyorsa ve mesajda bütçe varsa (fiyat sorusu olsa da) o tick atlanır.

`_new_quote` kopyalanmaz: isteğe bağlı `tier` (verilirse `_tier` ve `alt` atlanır, anahtar `…|b:{tier}`) ve `store=False` (insert'i çağıran yapar) parametreleri alır; yeniden deneme/dondurma mantığı tek yerde kalır.

Risk: sığmayan yoklama teklifi sunucuda kullanılmadan kalır ve süresi dolar. Fake sandbox'ta teklif stok tutmaz (stok `ticket-holds` ile tutulur); gerçek sunucuda tutuyorsa mesaj başına en fazla bir teklif, TTL kadar.

## 4. Hangi teklif "son teklif" olur

Doğrulandı: `_confirm` ve `gate_context` aynı `db.latest_quote`'u kullanır (`created_at desc, quote_id desc`); `{{price}}` kapı anındaki `ctx.latest_quote`'un dondurulmuş kopyası `a.quote` ile dolar; sipariş `a.quote.quote_id` + o teklife ait `approval_for` ile gider; `last_inbound` yalnızca son tekliften sonraki cevapları sayar. Bağlantılar autocommit, yani her insert kendi `created_at`'ini alır.

- Yerelde yalnızca seçilen teklif saklanır → sığmayan yoklama `latest_quote` olamaz.
- Sunucu onayı lead'in **en yeni sunucu teklifine** yazar (`record_approval`). "Önce yoklama, sonra base" sırası ve `create_quote` içindeki "liste, sonra kampanya" sırası sayesinde sunucudaki en yeni teklif = müşterinin gördüğü teklif. Bu yüzden `fit` boşken yoklama yapılmaz (aksi halde sunucunun en yenisi görülmemiş teklif olurdu).
- Kapıdan sonra tek satır koruma: `a.quote.quote_id != seçilen.quote_id` ise gönderme (`dead` + incident).
- Sonraki açık "evet": sunucu `customer.approval_recorded` (yeni `quote_id`) → `yes_leads` → `_confirm` → kapı ORDER kuralları → sipariş. Yeni kod yok. Eski teklife verilmiş eski bir "evet" yeni teklifi onaylayamaz (zaten böyle).

Sonraki teklifin (`offer`) pahalı katmana dönmemesi için `_tier` bütçeyi bilir (yalnızca bayrak açıkken): lead'in son gelen mesajlarındaki en yeni bütçe `B` (hafızadaki `budget_usd` ile aynı tarama) varsayılan katmanın `list_price`'ından küçükse → geçerli son teklif `price <= B` ise onun katmanı, değilse `fit`'in en yükseği, o da yoksa varsayılan. Yoklama yalnızca hızlı cevapta yapılır.

## 5. Yazar ve şablonlar

Karar `goal`'ü `fast_reply` kalır (kapı ve SQL'ler değişmez); yazar hedefi:

- `fast_reply:budget` — `lead_ctx["budget_tier"]` = katmanın `name`'i. Yazar "bu seçenek bütçenize uyuyor" der, fiyatı dil bölümü başına bir kez `{{price}}` olarak yazar, o katmanın facts metnindeki `includes` satırından **tek** kısa cümle ekler (facts boşsa cümle yok). Müşterinin tutarını tekrar etmez (rakam yasak).
- `fast_reply:budget_none` — şu an bu bütçeye uyan bilet seçeneği olmadığını açıkça söyler; fiyat yok, placeholder yok, başka teklif yok, ısrar yok. En ucuz katmanın fiyatı gösterilmez: `{{price}}` tek kapılı tekliften dolar ve bütçeyi aşan bir fiyatı "gördüğü teklif" yapmak istemiyoruz.

`FAST_REPLY_RULES`'a bu iki hedef için birer cümle eklenir. `_text`: placeholder beklenen hedefler `("fast_reply:price", "fast_reply:budget")`. "Şablon = cevap yok → dead" kuralı yalnızca düz `fast_reply` hedefinde kalır; `budget_none` şablonu gerçek bir cevaptır ve gönderilir.

Yedek şablonlar (`templates.py`, `_kind`'a iki hedef; "mixed" bugünkü gibi TR + EN):

- budget TR: "Merhaba, belirttiğiniz bütçeye uyan bir seçeneğimiz var: {tier}, güncel fiyatı {{price}}. Aklınıza takılan konuları buradan yazabilirsiniz."
- budget EN: "Hi, there is an option within the budget you mentioned: {tier}, currently {{price}}. Feel free to write here about anything else."
- budget_none TR: "Merhaba, bütçenizi paylaştığınız için teşekkürler. Açık söylemek gerekirse şu an bu bütçeye uyan bir bilet seçeneğimiz yok. Durum değişirse buradan yazabilirsiniz."
- budget_none EN: "Hi, thanks for sharing your budget. To be honest, we have no ticket option within it right now. Feel free to write here if that changes."

`{tier}` `_text`'ten sonra `_fast_reply` içinde katman adıyla değiştirilir (yazar metninde yoktur, etkisiz).

## 6. Kapı (ek koruma)

`_violation`, `fast` bloğunda: `cfg.BUDGET_TIER` açık, metinde `{{price}}` var ve `budget_from(reply_to.text)` bir `B` veriyorsa `Decimal(str(q.price)) > Decimal(str(B))` → `FAST_REPLY`, "quote price above the stated budget". Bütçe yazan müşteriye bütçesini aşan fiyat hiçbir yoldan gitmez (fiyat sorusu dalı dahil). `gate.py` `budget_from`'u `agent.memory`'den alır (döngü yok: memory → twin.beliefs → contracts).

## 7. Testler (fake sandbox: student 49*, community 149, founder 289 / EARLY20 → 231.2, investor 690*; * onaylı)

Canlı karşılıkları parantez içinde (169 / 289→231.2 / 549 / 89).

| Bütçe | Kurulum | Beklenen |
|---|---|---|
| 450 | investor uygun, geçerli teklif investor 690 | yoklama yok (investor = mevcut katman); founder 231.2 (kampanya kapalı: 289); 1 `create_quote` |
| 450 | geçerli teklif founder 231.2 | tetiklenmez; yeni teklif yok, temas yok |
| 180 | geçerli teklif founder 231.2 | community 149 (canlı 169); yoklama yok |
| 260 | teklif yok, ilgi founder, başka lead'de founder 231.2 teklifi var | yoklama founder → 231.2 sığar; community hiç istenmez |
| 260 | aynı, `APPLY_CAMPAIGNS=false` (veya ipucu yok) | community 149 |
| 260 | ipucu var ama yoklama 289 döner | yoklama saklanmaz; community 149 son teklif (yerelde ve sunucuda) |
| 100 | student uygun değil | uyan yok: 0 teklif, rakamsız `budget_none` cevabı |
| 100 | student uygun | student 49 (canlı 89) |

- Kapı: bütçe cümlesi ("?" yok, `other`/`maybe`) bayrak açıkken hedef, kapalıyken değil; `no` hedef değil; metinde "?" → BUY_ASK_ONCE; fiyat > bütçe → FAST_REPLY reddi; rıza yok / son temas ayrılmış → bugünkü redler.
- Loop: bütçe cevabı → müşteri "evet" + sunucu onayı → sipariş **yeni** bütçe teklifinin `quote_id`'siyle; eski teklife onay sipariş vermez. Bütçe cevabından sonraki `offer` aynı katmanı fiyatlar.
- Bayrak kapalı: bütçe cümlesi hızlı cevap doğurmaz, `_tier` eski sonucu verir, mevcut `test_fast_reply.py` aynen geçer.

## 8. Dosyalar

- `agent/config.py`, `docker-compose.yml`: `BUDGET_TIER` (varsayılan false).
- `agent/safety/gate.py`: `fast_reply_target(r, budget)`; `_violation`'da bayrak geçişi ve §6 kuralı.
- `agent/loop.py`: `_act` (bayrak, `waiting` atlaması); `_fast_reply` bütçe dalı + `_budget_quote` yardımcı; `_new_quote(tier=, store=)`; `_tier` bütçe farkındalığı; `_text` placeholder kümesi; `_lead_ctx`'e `budget_tier`.
- `agent/llm/write.py`, `agent/llm/templates.py`: iki hedefin kuralı ve şablonları.
- `agent/db.py`, `agent/memory.py`, şema, `web/`: değişiklik yok.
- `tests/test_budget_tier.py` (yeni), `tests/safety/` kapı testleri.

## 9. Bilinen sınırlar

- Bütçe ve "almayacağım" aynı mesajdaysa (`no`) hiçbir şey gönderilmez.
- "Uyan yok" cevabından sonra politika yine varsayılan katmanı teklif edebilir (eski davranış).
- Politika o tick'te `ask`/`follow_up`/arama seçerse bütçe mesajı cevaplanmış sayılır, bütçe cevabı gitmez; `offer` seçerse teklif `_tier` üzerinden bütçeye uyan katmanla (yoklamasız) gider.
- En ucuz katmana kampanya gelirse ve bütçe liste fiyatının altındaysa yoklanmaz (§4).
- `budget_from` yalnızca USD okur; başka para birimi bu dalı tetiklemez.
- Bütçeyi aşan ya da `budget_none` öncesi istenmiş teklifler sunucuda en yeni teklif olarak kalabilir; yerelde saklanmadıkları için sonraki bir "evet" onları sipariş edemez (`_confirm` yerel son teklife bakar).
